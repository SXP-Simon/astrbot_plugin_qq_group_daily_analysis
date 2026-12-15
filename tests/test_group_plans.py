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
    Profile,
    Options,
    State,
    Rule,
    Scope,
    Temporary,
)
from src.infrastructure.config.config_manager import ConfigManager
from src.shared.profile_context import profile_run, current_profile
from src.infrastructure.reporting.dispatcher import ReportDispatcher
from src.infrastructure.scheduler.auto_scheduler import AutoScheduler
from src.infrastructure.webui.routes.group_plan_routes import GroupPlanRoutes

A = "one:GroupMessage:123"
B = "two:GroupMessage:123"
C = "one:GroupMessage:456"


def setup_scheduler():
    config = Mock()
    config.is_group_allowed.return_value = True
    config.group_profiles = {}
    config.should_save_group_history.return_value = True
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
        routes.tasks.enqueue_trial.assert_awaited_once()
        args = routes.tasks.enqueue_trial.await_args
        assert args.args == ({C: "456"},) and not args.kwargs["send"]
        assert args.kwargs["snapshots"][C].sid == C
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


def profile_book():
    """两个同刻模块和一份独立晚报共用会话。"""
    return Book(
        scopes={"a": Scope(name="技术",members=[A]),"b":Scope(name="开发",members=[A,C])},
        profiles=[
            Profile(id="q",name="金句",scopes=["a","b"],rule=Rule(times=["21:00"],auto=True,mode="traditional"),
                options=Options(golden_quote_analysis_enabled=True,topic_analysis_enabled=False,llm_provider_id="q",llm_retries=0)),
            Profile(id="t",name="话题",scopes=["a"],rule=Rule(times=["21:00"],auto=True),
                options=Options(golden_quote_analysis_enabled=False,topic_analysis_enabled=True,llm_provider_id="t",llm_retries=3,max_topics=5)),
            Profile(id="late",name="晚报",scopes=["a"],rule=Rule(times=["23:15"],mode="incremental",auto=True,batch=457),
                options=Options(llm_provider_id="late",topic_analysis_enabled=False)),
        ],
    )


def test_profile_preview_dispatch_and_kv():
    """同刻合并，异刻隔离，重复范围不会重复投递。"""
    async def scenario():
        scheduler,routes=setup_scheduler()
        plans=scheduler.plans
        await plans.save(State(book=profile_book()))
        await plans.load()
        assert plans.schedule_times()==["21:00","23:00","23:15"]
        at=datetime.now().replace(hour=21,minute=0)
        response=await routes.execute(PlanRequest(action="preview", revision=plans.state.revision,at=at.isoformat(timespec="minutes")))
        decision=next(row.effective for row in response.rows if row.sid==A)
        assert decision.profiles==["金句","话题"]
        assert decision.due and decision.times==["21:00","23:15"]
        assert decision.options.topic_analysis_enabled and decision.options.golden_quote_analysis_enabled
        assert decision.options.topic_provider_id=="t" and decision.options.golden_quote_provider_id=="q"
        assert decision.options.llm_retries==0 and decision.options.max_topics==5
        assert decision.sources["topic_analysis_enabled"]=="话题"
        assert plans.resolve(A,at,for_volume=True).batch==457
        assert plans.resolve(A,at,for_volume=True).volume
        targets=scheduler.target_resolver
        assert await targets.get_scheduled_targets(at=at)==[("123","one","traditional"),("456","one","traditional")]
        late=at.replace(hour=23,minute=15)
        assert await targets.get_scheduled_targets(at=late)==[("123","one","incremental")]
        assert plans.resolve(A,late).options.llm_provider_id=="late"
        assert plans.resolve(A,late).options.golden_quote_analysis_enabled is None
        book=profile_book()
        book.profiles[2].enabled=False
        book.scopes["b"].enabled=False
        await plans.save(State(book=book))
        assert await targets.get_scheduled_targets(at=late)==[]
        assert await targets.get_scheduled_targets(at=at)==[("123","one","traditional")]
        scheduler.config_manager.is_group_allowed.return_value=False
        assert await targets.get_scheduled_targets(at=at)==[]
    asyncio.run(scenario())


def test_profile_lists_and_context():
    """按实例隔离名单和任务，空值、零值与取消覆盖可区分。"""
    cfg=ConfigManager.__new__(ConfigManager)
    cfg.config={"basic":{"group_list_mode":"whitelist"},"auto_analysis":{"scheduled_group_list_mode":"inherit"},"incremental":{"incremental_group_list_mode":"whitelist"}}
    book=profile_book()
    book.profiles[0].include=["basic","incremental"]
    cfg.group_profiles=book.active_profiles()
    assert cfg.is_group_allowed(A) and not cfg.is_group_allowed(B)
    assert cfg.is_auto_analysis_enabled() and cfg.is_scheduled_group_allowed(A)
    assert cfg.is_incremental_group_allowed(A) and cfg.get_incremental_enabled()
    cfg.config["basic"]["group_list_mode"]="blacklist"
    assert not cfg.is_group_allowed(A) and cfg.is_group_allowed(B)
    async def run(sid,options):
        with profile_run(sid,options):
            await asyncio.sleep(0)
            return cfg.get_llm_provider_id(),cfg.get_llm_retries(),cfg.get_topic_analysis_enabled()
    async def scenario():
        assert await asyncio.gather(run(A,None),run(A, Options(llm_provider_id="late",topic_analysis_enabled=False)),run(B,None))==[("q",0,True),("late",2,False),("",2,True)]
        assert current_profile.get() is None
    asyncio.run(scenario())


def test_invalid_profiles():
    """拒绝悬空引用、重名和越界的配置。"""
    book=profile_book()
    with pytest.raises(ValidationError):
        Book(profiles=book.profiles)
    with pytest.raises(ValidationError):
        Book(scopes=book.scopes,profiles=book.profiles*2)
    with pytest.raises(ValidationError):
        Options(analysis_days=0)


def test_profile_dispatch_runs_one_task_with_both_modules():
    """调度任务真正接收到同一时刻的配置快照，退出后不残留上下文。"""
    async def scenario():
        scheduler,_=setup_scheduler()
        scheduler._terminating=False
        scheduler.incremental_trigger=None
        scheduler.config_manager.get_max_concurrent_tasks.return_value=1
        scheduler.target_resolver.get_all_groups=AsyncMock(return_value=[("one","123"),("one","123")])
        await scheduler.plans.save(State(book=profile_book()))
        executed=[]

        async def dispatch(gid,pid):
            run=current_profile.get()
            executed.append((gid,pid,run.options.topic_provider_id,run.options.golden_quote_provider_id))
            return {"success": True}

        scheduler._perform_auto_analysis_for_group_with_timeout=dispatch
        with patch("src.infrastructure.scheduler.auto_scheduler.datetime") as clock:
            clock.now.return_value=datetime.now().replace(hour=21,minute=0)
            await scheduler._run_scheduled_report()
        assert executed==[("123","one","t","q")]
        assert current_profile.get() is None

    asyncio.run(scenario())


@pytest.mark.asyncio
async def test_older_editor_preserves_unseen_profiles():
    """老页面可改范围，不能无意删除新配置组或让已有组引用失效。"""
    scheduler, routes = setup_scheduler()
    plans = scheduler.plans
    scheduler.schedule_jobs = Mock()
    await plans.save(State(book=profile_book()))
    old = plans.state.book.model_dump(exclude={"profiles"})
    old["scopes"]["a"]["name"] = "更新群名"
    await routes.execute(PlanRequest(action="save", revision=1, book=Book.model_validate(old)))
    assert plans.state.book.profiles == profile_book().profiles
    assert plans.state.book.scopes["a"].name == "更新群名"
    del old["scopes"]["a"]
    with pytest.raises(ValueError, match="配置组引用"):
        await routes.execute(PlanRequest(action="save", revision=2, book=Book.model_validate(old)))
    assert plans.state.revision == 2
    await routes.execute(PlanRequest(action="save", revision=2, book=Book(profiles=[])))
    assert plans.profiles == {}
    await scheduler.incremental_trigger.close()


@pytest.mark.parametrize("encoding", ["dict", "bytes", "str"])
@pytest.mark.asyncio
async def test_legacy_book_before_first_message(encoding):
    """第一条消息先恢复旧计划，再检查并续接原有计数。"""
    scheduler, _ = setup_scheduler()
    plans = scheduler.plans
    host = scheduler.plugin_instance
    state = State(revision=7, book=plans.state.book)
    omit = {"book": {"profiles"}}
    raw = state.model_dump_json(exclude=omit)
    if encoding == "bytes":
        raw = raw.encode()
    if encoding == "dict":
        raw = state.model_dump(exclude=omit)
    await host.put_kv_data(plans.KEY, raw)
    await host.put_kv_data("incremental_trigger_states_v1", {
        "version": 1, "states": {A: {"platform_id": "one", "group_id": "123", "count": 33}},
    })
    plans.state = State()
    trigger = scheduler.incremental_trigger
    assert await trigger.record_message("one", "123", A)
    assert plans.state.revision == 7
    assert not plans.profiles
    assert trigger._states[A]["count"] == 34
    await trigger.close()
    assert await host.get_kv_data(plans.KEY) == raw


@pytest.mark.asyncio
async def test_unreadable_plan_keeps_storage_and_pauses_automation():
    """存储损坏时不能用默认规则派发，也不能用空配置覆盖旧值。"""
    scheduler, routes = setup_scheduler()
    host = scheduler.plugin_instance
    await host.put_kv_data(scheduler.plans.KEY, "{")
    host.put_kv_data.reset_mock()
    with pytest.raises(ValueError, match="群计划读取失败"):
        await routes.execute(PlanRequest(action="save", book=Book()))
    context = Mock()
    scheduler.schedule_jobs(context)
    context.cron_manager.scheduler.add_job.assert_not_called()
    await scheduler.start_incremental_trigger()
    assert not await scheduler.incremental_trigger.record_message("one", "123", A)
    await scheduler.incremental_trigger.close()
    host.put_kv_data.assert_not_awaited()


def test_legacy_daily_times_register_once():
    """没有计划时也按小时和分钟去重。"""
    scheduler, _ = setup_scheduler()
    scheduler.plans.state = State()
    scheduler.config_manager.get_auto_analysis_time.return_value = ["9:00", "09：00", "09:00", "21:00"]
    cron = Mock()
    scheduler._schedule_report_time_jobs(cron)
    assert cron.add_job.call_count == 2


@pytest.mark.asyncio
async def test_trial_freezes_requested_minute_without_other_reports():
    """试跑在异步排队前固定指定分钟的模块。"""
    scheduler, routes = setup_scheduler()
    book = profile_book()
    book.profiles[1].rule.times = ["22:00"]
    await scheduler.plans.save(State(book=book))
    await routes.execute(PlanRequest(action="trial", kind="trial", scope="a",
        at="2026-12-14T21:00", revision=scheduler.plans.state.revision))
    snapshot = routes.tasks.enqueue_trial.await_args.kwargs["snapshots"][A]
    assert snapshot.profiles == ["金句"]
    assert snapshot.options.llm_retries == 0
    assert snapshot.options.topic_analysis_enabled is False


@pytest.mark.asyncio
async def test_execution_profile_survives_edits_restart_and_rejects_other_instance(tmp_path, monkeypatch):
    """同号不同平台并发隔离，历史任务沿用触发时配置且不保存认证信息。"""
    from src.infrastructure.persistence.trace_sqlite_store import TraceSQLiteStore
    from src.shared import trace_context
    from src.shared.trace_context import TraceContext
    path = tmp_path / "traces.db"
    store = TraceSQLiteStore(path)
    monkeypatch.setattr(trace_context, "_global_trace_store", store)
    cfg = ConfigManager.__new__(ConfigManager)
    cfg.config = {"llm":{"llm_provider_id":"base","llm_retries":1,"api_key":"secret"}}
    cfg.group_profiles = profile_book().active_profiles()
    snapshots = [cfg.capture_profile(sid) for sid in [A, B]]
    cfg.config["llm"]["llm_provider_id"] = "new"
    cfg.group_profiles.clear()

    async def execute(snapshot):
        platform = snapshot.sid.split(":")[0]
        with profile_run(snapshot.sid, snapshot=snapshot):
            trace = await TraceContext.set_async("run-"+platform, group_id="123", platform=platform)
            trace.metadata.update(override_provider_id="once", selected_report_template="ATRI")
            await trace.persist_snapshot_async()
            await asyncio.sleep(0)
            return cfg.get_llm_provider_id(), cfg.get_llm_retries()
    assert await asyncio.gather(*(execute(item) for item in snapshots)) == [("q",0),("base",1)]
    assert "secret" not in str(store.get_trace("run-one"))
    monkeypatch.setattr(trace_context, "_global_trace_store", TraceSQLiteStore(path))
    restored = await TraceContext.archived_profile("run-one", A)
    assert restored.profiles == ["金句","话题","晚报"]
    with TraceContext.isolated():
        trace = TraceContext.get_or_create("resume","123",platform="one", auto_bind=True)
        trace.metadata["override_provider_id"] = "explicit"
        trace.bind_profile(restored)
        assert cfg.get_llm_provider_id() == "q"
        assert trace.metadata["override_template_name"] == "ATRI"
        assert trace.metadata["override_provider_id"] == "explicit"
    with pytest.raises(ValueError, match="不匹配"):
        await TraceContext.archived_profile("run-one", B)
    assert await TraceContext.archived_profile("old", A) is None
    assert cfg.get_llm_provider_id() == "new"


@pytest.mark.asyncio
async def test_layered_options_and_preview_keep_running_book_unchanged():
    """验证计划、同刻配置组、单群和临时覆盖的结果与来源。"""
    scheduler, routes = setup_scheduler()
    plans = scheduler.plans
    book = profile_book()
    book.plans["base"] = Plan(name="日报",rule=Rule(),options=Options(
        report_template="ATRI", output_format=["image"], report_language="ja", show_report_caption=False))
    book.bindings[A] = Binding(plan="base",options=Options(report_language="zh-Hans"))
    book.profiles[0].options.report_language = "en"
    book.profiles[1].options.report_language = "ja"
    book.profiles[1].options.output_format = ["html"]
    book.profiles[0].options.report_template = "scrapbook"
    book.profiles[1].options.report_template_pool = ["ATRI"]
    await plans.save(State(book=book))
    at = datetime(2026,12,14,21)
    row = plans.resolve(A,at)
    assert row.options.output_format == ["html"] and row.sources["output_format"] == "话题"
    assert row.options.report_language == "zh-Hans"
    assert row.conflicts["report_language"] == ["话题","日报","金句"]
    assert row.options.show_report_caption is False
    assert row.options.report_template == "scrapbook"
    assert row.options.report_template_pool == []
    assert row.sources["report_template_pool"] == "金句"
    assert row.conflicts["report_template_pool"] == ["话题"]
    before = plans.state.model_copy(deep=True)
    draft = book.model_copy(deep=True)
    draft.profiles[1].enabled = False
    preview = await routes.execute(PlanRequest(action="preview",book=draft,revision=before.revision,at="2026-12-14T21:00"))
    entry = next(r for r in preview.rows if r.sid == A)
    assert entry.effective.options.output_format == ["image"]
    assert entry.regular.options.output_format == ["html"]
    assert plans.state == before and plans.resolve(A,at) == row
    slot = Temporary(name="调试", members=[A],slot="2026-12-14T21:00",until=int(at.timestamp())+60,options=Options(report_language="en"))
    candidate = State(book=book,temporary=slot)
    assert plans.resolve(A,at,state=candidate).options.report_language == "en"
    assert plans.resolve(A,at+timedelta(minutes=1),state=candidate).options.report_language == "zh-Hans"
    assert plans.resolve(A,at,state=candidate,trial=Options(report_language="auto")).options.report_language == "auto"


@pytest.mark.asyncio
async def test_draft_checks_volume_even_during_temporary_pause():
    """保存前比较常规消息量规则，不能因临时暂停漏报计数变化。"""
    scheduler, routes = setup_scheduler()
    plans = scheduler.plans
    book = profile_book()
    await plans.save(State(
        book=book,
        temporary=Temporary(name="暂停", members=[B], pause=True, until=int(datetime.now().timestamp())+600),
    ))
    draft = book.model_copy(deep=True)
    draft.profiles[2].enabled = False
    preview = await routes.execute(PlanRequest(action="preview", book=draft, revision=plans.state.revision))
    row = next(r for r in preview.rows if r.sid == A)
    assert row.regular.volume and row.regular.batch == 457
    assert not row.effective.volume and row.effective.times == ["21:00"]
    assert plans.state.book == book and plans.state.active(datetime.now())


def test_per_group_report_comic_prompts_and_delivery():
    """检查配置组按名称复用全局方案，未选中的群保留默认值。"""
    cfg = ConfigManager.__new__(ConfigManager)
    cfg.config = {
        "basic":{"output_format":"image","report_template_pool":["ATRI"],"report_language":"auto"},
        "prompts":{"topic_analysis_prompts":{"topic_prompt":"原文","topic_prompt_schemes":[{"name":"简报","text":"简短总结"}]}},
        "daily_comic":{"comic_characters":[{"name":"默认","enable":True},{"name":"小明","enable":True}],
            "comic_styles":[{"preset_id":"custom","name":"黑白","prompt_override":"黑白分镜"}]},
        "html":{"html_base_url":"https://example.org"},
    }
    with profile_run(A,Options(report_template="scrapbook",report_template_pool=[],report_language="en",
            output_format=["html","text"],html_only_url=True,enable_group_file_upload=True,
            topic_prompt_scheme="简报", comic_character_name="小明", comic_style_name="黑白",
            group_album_strict_mode=False,incremental_fallback_enabled=False)):
        assert cfg.get_report_language() == "en" and cfg.get_output_format() == ["html","text"]
        assert cfg.select_report_template(["html"]) == "scrapbook"
        assert cfg.get_html_only_url() and cfg.get_enable_group_file_upload()
        assert not cfg.get_group_album_strict_mode() and not cfg.get_incremental_fallback_enabled()
        assert cfg.get_selected_comic_character()["name"] == "小明"
        assert cfg.get_comic_character_storyboard_prompt(None) == "黑白分镜"
        assert cfg.get_topic_analysis_prompt() == "简短总结"
    assert cfg.get_topic_analysis_prompt() == "原文" and cfg.get_output_format() == ["image"]
    for invalid in ({"report_template":"../secret"},{"report_template_pool":[".."]},{"html_base_url":"other"},{"output_format":["text","text"]}):
        with pytest.raises(ValidationError):
            Options.model_validate(invalid)


def test_profile_freezes_selected_resources_without_archiving_bodies():
    """保存方案后，已排队的任务仍使用原始正文，归档只记录引用。"""
    cfg=ConfigManager.__new__(ConfigManager)
    cfg.config={"prompts":{"topic_analysis_prompts":{"topic_prompt":"正文","topic_prompt_schemes":[{"name":"短","text":"旧方案"}]}},
                "daily_comic":{"comic_characters":[{"enable":True,"name":"原始角色"}]}}
    cfg.group_profiles=profile_book().active_profiles()
    cfg.group_profiles[A][0].options.topic_prompt_scheme="短"
    frozen=cfg.capture_profile(A)
    cfg.config["prompts"]["topic_analysis_prompts"]["topic_prompt_schemes"][0]["text"]="新方案"
    cfg.config["daily_comic"]["comic_characters"][0]["name"]="新角色"
    with profile_run(A,snapshot=frozen):
        assert cfg.get_topic_analysis_prompt()=="旧方案"
        assert cfg.get_selected_comic_character()["name"]=="原始角色"
        assert "旧方案" not in frozen.model_dump_json()
    assert cfg.get_topic_analysis_prompt()=="正文"


@pytest.mark.asyncio
async def test_legacy_partial_options_survive_and_explicit_null_clears():
    """旧版局部编辑保留新字段，新版显式清空才恢复继承。"""
    scheduler, routes=setup_scheduler()
    book=profile_book()
    book.profiles[0].options.report_language="en"
    book.plans["p"]=Plan(name="方案",rule=Rule(),options=Options(html_only_url=True))
    book.bindings[A]=Binding(plan="p",options=Options(max_topics=8))
    await scheduler.plans.save(State(book=book))
    old=book.model_dump()
    old["profiles"][0]["options"].pop("report_language")
    old["plans"]["p"].pop("options")
    old["bindings"][A].pop("options")
    for expected in ("en",None):
        response=await routes.execute(PlanRequest(action="save",revision=scheduler.plans.state.revision,book=Book.model_validate(old)))
        saved=response.state.book
        assert saved.profiles[0].options.report_language == expected
        assert saved.plans["p"].options.html_only_url and saved.bindings[A].options.max_topics==8
        old["profiles"][0]["options"]["report_language"]=None



@pytest.mark.parametrize(
    ("mode", "key", "included"),
    [
        ("extra", "history_extra_groups", True),
        ("whitelist", "history_only_groups", True),
        ("blacklist", "history_excluded_groups", False),
    ],
)
@pytest.mark.asyncio
async def test_history_profile_preview_and_restore(mode, key, included):
    """未获分析权限的群也可独立预览，范围变动只影响对应名单。"""
    scheduler, routes = setup_scheduler()
    plans = scheduler.plans
    cfg = ConfigManager.__new__(ConfigManager)
    basic = {"group_list_mode": "whitelist", "history_save_mode": mode, key: [C]}
    cfg.config = {"basic": basic}
    plans.config = scheduler.config_manager = cfg
    plans.install(State())
    book = Book(
        scopes={"a": Scope(name="技术", members=[A, C])},
        profiles=[Profile(id="local", name="记录", scopes=["a"], include=[key])],
    )
    response = await routes.execute(PlanRequest(action="preview", book=book))
    rows = {row.sid: row for row in response.rows}
    assert not rows[A].effective.allowed and not rows[A].effective.due
    assert rows[A].regular.save_history is not included
    assert rows[A].effective.save_history is included
    assert rows[B].effective.save_history is not included
    assert rows[C].regular.save_history is rows[C].effective.save_history is included
    check = cfg.should_save_group_history
    assert check(A, "123") is not included
    await plans.save(State(book=book))
    plans.install(State())
    await plans.load()
    assert not plans.configured and not plans.profiles
    assert check(A, "123") is included
    assert check(A + ":topic", "123") is included
    assert check(B, "123") is not included
    assert not cfg.is_group_allowed(A)
    for other, expected in [
        ("allowed", False), ("all", True), ("none", False),
        ("blacklist" if included else "whitelist", included),
    ]:
        basic["history_save_mode"] = other
        assert check(A, "123") is expected
    basic["history_save_mode"] = mode
    book.scopes["a"].members = [B]
    plans.install(State(book=book))
    assert check(A, "123") is not included and check(B, "123") is included
    book.scopes["a"].enabled = False
    plans.install(State(book=book))
    assert check(B, "123") is not included
    book.scopes["a"].enabled = True
    book.profiles[0].enabled = False
    plans.install(State(book=book))
    assert check(B, "123") is not included and check(C, "456") is included


@pytest.mark.asyncio
async def test_unreadable_history_exclusions_fail_closed():
    """配置组加载失败时不把排除名单视为空名单。"""
    scheduler, _ = setup_scheduler()
    plans = scheduler.plans
    cfg = ConfigManager.__new__(ConfigManager)
    cfg.config = {"basic": {"history_save_mode": "blacklist"}}
    plans.config = cfg
    await scheduler.plugin_instance.put_kv_data(plans.KEY, "{")
    await plans.load()
    assert not cfg.should_save_group_history(A, "123")
    await scheduler.plugin_instance.put_kv_data(plans.KEY, State().model_dump_json())
    await plans.load()
    assert cfg.should_save_group_history(A, "123")
