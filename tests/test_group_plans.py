"""群计划的准入、时间、增量计数和静默试跑回归。"""

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pydantic import ValidationError

from src.domain.value_objects.group_plan import (
    Binding,
    Book,
    Plan,
    PlanRequest,
    Rule,
    Scope,
    Temporary,
)
from src.infrastructure.reporting.dispatcher import ReportDispatcher
from src.infrastructure.scheduler.auto_scheduler import AutoScheduler
from src.infrastructure.webui.routes.group_plan_routes import GroupPlanRoutes

A = "one:GroupMessage:123"
B = "two:GroupMessage:123"
C = "one:GroupMessage:456"


def setup_scheduler():
    config = Mock()
    config.is_group_allowed.return_value = True
    config.is_auto_analysis_enabled.return_value = True
    config.is_scheduled_group_allowed.side_effect = lambda sid: sid != C
    config.is_incremental_group_allowed.return_value = False
    config.get_auto_analysis_time.return_value = ["23:00", "23：00"]
    config.get_incremental_min_messages.return_value = 300
    config.get_incremental_enabled.return_value = False
    config.get_incremental_report_immediately.return_value = False
    config.get_group_list.return_value = []
    config.get_scheduled_group_list.return_value = []
    config.get_incremental_group_list.return_value = []
    bots = Mock()
    bots.is_plugin_enabled.return_value = True
    kv = {}
    host = Mock(
        get_kv_data=AsyncMock(side_effect=kv.get),
        put_kv_data=AsyncMock(side_effect=kv.__setitem__),
    )
    scheduler = AutoScheduler(config, Mock(), bots, plugin_instance=host)
    scheduler.target_resolver.get_all_groups = AsyncMock(
        return_value=[("one", "123"), ("two", "123"), ("one", "456"), ("one", "123")]
    )
    scheduler.target_resolver.get_group_name_safe = AsyncMock(return_value="群聊")
    scheduler.plans.state.book = Book(
        scopes={"test": Scope(name="测试", members=[C])},
        plans={
            "daily": Plan(
                name="技术日报",
                rule=Rule(auto=True, mode="incremental", times=["21:30"]),
            )
        },
        bindings={
            A: Binding(plan="daily"),
            B: Binding(plan="daily", rule=Rule(times=["22:00"])),
        },
    )
    tasks = Mock(enqueue_trial=AsyncMock(return_value=["trace"]))
    tasks.active_task_manager.get_active_tasks.return_value = []
    return scheduler, GroupPlanRoutes(scheduler, Mock(), tasks)


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (21, 30, [("123", "one", "incremental")]),
        (22, 0, [("123", "two", "incremental")]),
        (23, 0, [("456", "one", "traditional")]),
    ],
)
def test_preview_matches_target_selection(hour, minute, expected):
    async def scenario():
        scheduler, routes = setup_scheduler()
        # 第三个群沿用默认时间，验证计划没有抢走未绑定群的定时任务。
        scheduler.config_manager.is_scheduled_group_allowed.side_effect = None
        scheduler.config_manager.is_scheduled_group_allowed.return_value = True
        at = datetime.now().replace(hour=hour, minute=minute)
        result = await routes.execute(
            PlanRequest(action="preview", at=at.isoformat(timespec="minutes"))
        )
        with patch("src.infrastructure.scheduler.target_resolver.datetime") as clock:
            clock.now.return_value = at
            targets = await scheduler._get_scheduled_targets()
        assert targets == expected
        assert {r.sid for r in result.rows if r.effective.due} == {
            f"{pid}:GroupMessage:{gid}" for gid, pid, _ in targets
        }
        assert scheduler.plans.schedule_times() == ["21:30", "22:00", "23:00"]
        routes.tasks.enqueue_trial.assert_not_awaited()
        scheduler.plugin_instance.put_kv_data.assert_not_awaited()

    asyncio.run(scenario())


def test_empty_allowlist_can_find_group_names_without_authorizing_analysis():
    """管理员可按名称选群，但读取名称不会授予执行权限。"""

    async def scenario():
        scheduler, routes = setup_scheduler()
        scheduler.config_manager.is_group_allowed.return_value = False
        result = await routes.execute(PlanRequest(action="load"))
        assert {row.sid for row in result.rows if row.name == "群聊"} == {A, B, C}
        assert not any(
            row.effective.allowed or row.effective.volume for row in result.rows
        )
        with pytest.raises(ValueError, match="无权限"):
            await routes.execute(
                PlanRequest(action="trial", kind="trial", scope="test")
            )
        routes.tasks.enqueue_trial.assert_not_awaited()
        scheduler.plugin_instance.put_kv_data.assert_not_awaited()

    asyncio.run(scenario())


def test_inherit_and_clear_have_distinct_meanings():
    scheduler, _ = setup_scheduler()
    plans = scheduler.plans
    at = datetime.now().replace(hour=21, minute=30)
    rule = plans.state.book.bindings[B].rule
    rule.times = []
    assert not plans.resolve(B, at).due and plans.resolve(B, at).volume
    rule.times = None
    assert plans.resolve(B, at).due
    assert plans.resolve(B, at).sources["times"] == "技术日报"
    rule.auto = False
    assert not plans.resolve(B, at).volume
    assert not plans.resolve(B, at).due
    with pytest.raises(ValidationError):
        Scope(name="测试", members=["123"])
    with pytest.raises(ValidationError):
        Rule(times=["27:00"])


def test_temporary_restart_restore_and_revision():
    async def scenario():
        scheduler, routes = setup_scheduler()
        now = datetime.now()
        until = now + timedelta(minutes=30)
        coordinator = scheduler.incremental_trigger
        for _ in range(280):
            assert await coordinator.record_message("one", "123", A)
        await routes.execute(
            PlanRequest(
                action="activate",
                kind="duration",
                scope="test",
                pause=True,
                exclusive=True,
                until=until.isoformat(timespec="minutes"),
                rule=Rule(mode="incremental", batch=10, immediate=True, times=[]),
            )
        )
        assert not coordinator.is_target_group(A)
        assert coordinator.threshold(C) == 10 and coordinator.is_target_group(C)
        with patch.object(coordinator, "_schedule_analysis") as schedule:
            for _ in range(9):
                assert await coordinator.record_message("one", "456", C)
            schedule.assert_not_called()
            assert await coordinator.record_message("one", "456", C)
            schedule.assert_called_once_with(C)
        assert not scheduler.plans.resolve(A, now).immediate
        assert scheduler.plans.resolve(C, now).immediate
        assert coordinator._states[A]["count"] == 280
        with pytest.raises(ValueError, match="重新载入"):
            await routes.execute(PlanRequest(action="restore"))
        book = scheduler.plans.state.book.model_copy(deep=True)
        book.plans["daily"].rule.times = ["20:00"]
        await routes.execute(PlanRequest(action="save", revision=1, book=book))
        scheduler.plans.state.temporary = None
        await scheduler.plans.load()
        assert scheduler.plans.resolve(C, now).volume
        assert not scheduler.plans.resolve(C, until).volume
        assert scheduler.plans.resolve(A, until).volume
        await routes.execute(PlanRequest(action="restore", revision=2))
        assert coordinator.is_target_group(A) and not coordinator.is_target_group(C)
        assert coordinator._states[A]["count"] == 280
        assert scheduler.plans.resolve(A, now).times == ["20:00"]
        await coordinator.close()

    asyncio.run(scenario())


def test_slot_replaces_only_one_minute():
    async def scenario():
        scheduler, routes = setup_scheduler()
        slot = (datetime.now() + timedelta(days=1)).replace(hour=21, minute=30)
        del scheduler.plans.state.book.bindings[B]
        await routes.execute(
            PlanRequest(
                action="activate",
                kind="slot",
                scope="test",
                at=slot.isoformat(timespec="minutes"),
            )
        )
        assert scheduler.plans.resolve(C, slot).due
        assert not scheduler.plans.resolve(A, slot).due
        assert scheduler.plans.resolve(A, slot).volume
        assert scheduler.plans.resolve(B, slot.replace(hour=23, minute=0)).due
        assert scheduler.plans.resolve(A, slot + timedelta(days=1)).due
        scheduler.unschedule_jobs(routes.context)

    asyncio.run(scenario())


def test_trial_requires_both_permissions_and_explicit_delivery():
    async def scenario():
        scheduler, routes = setup_scheduler()
        cmd = PlanRequest(action="trial", kind="trial", scope="test")
        for guard in (
            scheduler.bot_manager.is_plugin_enabled,
            scheduler.config_manager.is_group_allowed,
        ):
            guard.return_value = False
            with pytest.raises(ValueError, match="无权限"):
                await routes.execute(cmd)
            assert not scheduler.plans.resolve(A, datetime.now()).volume
            guard.return_value = True
        routes.tasks.enqueue_trial.assert_not_awaited()
        await routes.execute(cmd)
        routes.tasks.enqueue_trial.assert_awaited_once_with({C: "456"}, send=False)
        assert scheduler.plans.state.revision == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("success", [False, True])
def test_preview_never_falls_back_to_group_messages(tmp_path, success):
    report = tmp_path / "report.html"
    report.write_text("日报", encoding="utf8")
    generator = Mock(
        generate_html_report=AsyncMock(return_value=(report if success else None, None))
    )
    sender = Mock()
    sender.bot_manager.get_adapter.return_value = None
    dispatcher = ReportDispatcher(Mock(), generator, sender)
    dispatcher._dispatch_text = AsyncMock()
    assert asyncio.run(dispatcher.preview_html("123", {}, "one")) is success
    dispatcher._dispatch_text.assert_not_awaited()
    assert all("send" not in call[0] for call in sender.mock_calls)


def test_standalone_schema_matches_models():
    """前端独立导出的契约与实际请求和响应模型保持一致。"""
    from src.domain.value_objects.group_plan import PlanResponse
    from src.infrastructure.webui.group_plan_spec import GROUP_SCHEMAS

    def without_titles(value):
        if isinstance(value, dict):
            return {
                k: without_titles(v)
                for k, v in value.items()
                if k not in ("title", "description")
            }
        if isinstance(value, list):
            return [without_titles(v) for v in value]
        return value

    generated = {}
    for model in (PlanRequest, PlanResponse):
        schema = model.model_json_schema(
            ref_template="#/components/schemas/Group{model}"
        )
        for key, value in schema.pop("$defs", {}).items():
            generated["Group" + key] = value
        generated["Group" + model.__name__] = schema
    assert without_titles(generated) == GROUP_SCHEMAS
