import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from src.infrastructure.reporting.dispatcher import ReportDispatcher
from src.infrastructure.scheduler.auto_scheduler import AutoScheduler
from src.shared.trace_context import TraceContext


def test_dispatch_returns_false_when_no_report_format_is_sent():
    async def scenario():
        config_manager = SimpleNamespace(get_output_format=Mock(return_value=["text"]))
        dispatcher = ReportDispatcher(config_manager, None, None)
        dispatcher._dispatch_text = AsyncMock(return_value=False)

        assert await dispatcher.dispatch("123456", {}, "onebot-main") is False

        dispatcher._dispatch_text.return_value = True
        assert await dispatcher.dispatch("123456", {}, "onebot-main") is True

    asyncio.run(scenario())


def test_dispatch_resumes_only_unconfirmed_formats(monkeypatch):
    """重放已确认的文本及未确认的图片时，只补发图片并保存完整确认。"""
    async def scenario():
        config = Mock()
        config.get_output_format.return_value = ["text", "image"]
        dispatcher = ReportDispatcher(config, None, None)
        dispatcher._dispatch_text = AsyncMock(return_value=True)
        dispatcher._dispatch_image = AsyncMock(return_value=True)
        trace = TraceContext(group_id="123", platform="one")
        trace.metadata["confirmed_report_formats"] = ["text"]
        persist = AsyncMock()
        monkeypatch.setattr(TraceContext, "current", lambda: trace)
        monkeypatch.setattr(TraceContext, "persist_snapshot_async", persist)
        assert await dispatcher.dispatch("123", {}, "one")
        dispatcher._dispatch_text.assert_not_awaited()
        dispatcher._dispatch_image.assert_awaited_once()
        persist.assert_awaited_once()
        assert trace.metadata["confirmed_report_formats"] == ["image", "text"]
        assert trace.metadata["report_delivery_complete"] is True
        assert await dispatcher.dispatch("123", {}, "two")
        dispatcher._dispatch_text.assert_awaited_once()

    asyncio.run(scenario())


def test_traditional_analysis_is_failed_when_report_delivery_fails():
    async def scenario():
        mock_comic_handler = SimpleNamespace(try_trigger_comic_generation=Mock())

        async def failing_dispatch(*_args):
            assert mock_comic_handler.try_trigger_comic_generation.called
            return False

        scheduler = object.__new__(AutoScheduler)
        scheduler._terminating = False
        scheduler._get_group_name_safe = AsyncMock(return_value="测试群")
        scheduler.bot_manager = SimpleNamespace(
            is_ready_for_auto_analysis=Mock(return_value=True)
        )
        scheduler.analysis_service = SimpleNamespace(
            execute_daily_analysis=AsyncMock(
                return_value={
                    "success": True,
                    "analysis_result": {},
                    "adapter": SimpleNamespace(platform_id="onebot-main"),
                }
            )
        )
        scheduler.report_dispatcher = SimpleNamespace(
            dispatch=AsyncMock(side_effect=failing_dispatch)
        )
        scheduler.plugin_instance = SimpleNamespace(
            comic_command_handler=mock_comic_handler
        )

        result = await scheduler.perform_auto_analysis_for_group(
            "123456", "onebot-main"
        )

        assert result["analysis_success"] is True
        assert result["report_sent"] is False
        assert result["success"] is False
        assert result["reason"] == "report_delivery_failed"
        mock_comic_handler.try_trigger_comic_generation.assert_called_once_with(
            "123456", "onebot-main", {}
        )

        scheduler.analysis_service.execute_daily_analysis.return_value = {
            "success": True,
            "analysis_result": {},
            "adapter": SimpleNamespace(platform_id="onebot-main"),
        }
        scheduler.report_dispatcher.dispatch.side_effect = None
        scheduler.report_dispatcher.dispatch.return_value = True
        result = await scheduler.perform_auto_analysis_for_group(
            "123456", "onebot-main"
        )

        assert result["analysis_success"] is True
        assert result["report_sent"] is True
        assert result["success"] is True
        assert mock_comic_handler.try_trigger_comic_generation.call_count == 2
        mock_comic_handler.try_trigger_comic_generation.assert_called_with(
            "123456", "onebot-main", {}
        )

    asyncio.run(scenario())


def test_incremental_final_report_requires_successful_delivery():
    async def scenario():
        mock_comic_handler = SimpleNamespace(try_trigger_comic_generation=Mock())

        async def failing_dispatch(*_args):
            assert mock_comic_handler.try_trigger_comic_generation.called
            return False

        scheduler = object.__new__(AutoScheduler)
        scheduler._terminating = False
        scheduler._get_group_name_safe = AsyncMock(return_value="测试群")
        scheduler.bot_manager = SimpleNamespace(
            is_ready_for_auto_analysis=Mock(return_value=True)
        )
        scheduler.analysis_service = SimpleNamespace(
            execute_incremental_final_report=AsyncMock(
                return_value={
                    "success": True,
                    "analysis_result": {},
                    "adapter": SimpleNamespace(platform_id="onebot-main"),
                }
            ),
            incremental_store=None,
        )
        scheduler.report_dispatcher = SimpleNamespace(
            dispatch=AsyncMock(side_effect=failing_dispatch)
        )
        scheduler.config_manager = SimpleNamespace(
            get_analysis_days=Mock(return_value=1)
        )
        scheduler.plugin_instance = SimpleNamespace(
            comic_command_handler=mock_comic_handler
        )

        result = await scheduler._perform_incremental_final_report_for_group(
            "123456", "onebot-main"
        )

        assert result["analysis_success"] is True
        assert result["report_sent"] is False
        assert result["success"] is False
        assert result["reason"] == "report_delivery_failed"
        mock_comic_handler.try_trigger_comic_generation.assert_called_once_with(
            "123456", "onebot-main", {}
        )

        scheduler.analysis_service.execute_incremental_final_report.return_value = {
            "success": True,
            "analysis_result": {},
            "adapter": SimpleNamespace(platform_id="onebot-main"),
        }
        scheduler.report_dispatcher.dispatch.side_effect = None
        scheduler.report_dispatcher.dispatch.return_value = True
        scoped_store = SimpleNamespace(cleanup_old_batches=AsyncMock(return_value=0))
        root_store = SimpleNamespace(for_session=AsyncMock(return_value=scoped_store))
        scheduler.analysis_service.incremental_store = root_store
        result = await scheduler._perform_incremental_final_report_for_group(
            "123456", "onebot-main"
        )

        assert result["analysis_success"] is True
        assert result["report_sent"] is True
        assert result["success"] is True
        root_store.for_session.assert_awaited_once_with("123456", "onebot-main")
        scoped_store.cleanup_old_batches.assert_awaited_once()
        assert scoped_store.cleanup_old_batches.call_args.args[0] == "123456"
        assert mock_comic_handler.try_trigger_comic_generation.call_count == 2
        mock_comic_handler.try_trigger_comic_generation.assert_called_with(
            "123456", "onebot-main", {}
        )

    asyncio.run(scenario())


def test_scheduled_traditional_reports_observe_and_release_dispatch_slot():
    """定时普通全量分析应通过调度槽位串行控制并在结束后释放。"""
    active = 0
    peak_active = 0
    calls = []

    async def run_group(group_id, platform_id):
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        calls.append((group_id, platform_id))
        await asyncio.sleep(0)
        active -= 1
        return {"success": True}

    async def scenario():
        scheduler = object.__new__(AutoScheduler)
        scheduler._terminating = False
        scheduler.incremental_trigger = None
        scheduler.config_manager = SimpleNamespace(
            get_max_concurrent_tasks=Mock(return_value=1),
            get_stagger_seconds=Mock(return_value=0),
        )
        scheduler.plans = SimpleNamespace(configured=False)
        scheduler.config_manager.get_group = Mock(return_value={})
        scheduler._get_scheduled_targets = AsyncMock(
            return_value=[
                ("group-a", "onebot-main", "traditional"),
                ("group-b", "onebot-main", "traditional"),
            ]
        )
        scheduler._perform_auto_analysis_for_group_with_timeout = run_group

        await scheduler._run_scheduled_report()

        assert calls == [
            ("group-a", "onebot-main"),
            ("group-b", "onebot-main"),
        ]
        assert peak_active == 1

    asyncio.run(scenario())


def test_incremental_final_report_does_not_send_after_target_is_removed():
    async def scenario():
        scheduler = object.__new__(AutoScheduler)
        scheduler._terminating = False
        scheduler._get_group_name_safe = AsyncMock(return_value="测试群")
        scheduler.bot_manager = SimpleNamespace(
            is_ready_for_auto_analysis=Mock(return_value=True)
        )
        scheduler.analysis_service = SimpleNamespace(
            execute_incremental_final_report=AsyncMock(
                return_value={
                    "success": True,
                    "analysis_result": {},
                    "adapter": SimpleNamespace(platform_id="onebot-main"),
                }
            ),
            incremental_store=None,
        )
        scheduler.report_dispatcher = SimpleNamespace(dispatch=AsyncMock())
        scheduler.config_manager = SimpleNamespace(
            get_analysis_days=Mock(return_value=1)
        )
        scheduler.incremental_trigger = SimpleNamespace(
            is_target_group=Mock(side_effect=[True, False])
        )

        result = await scheduler._perform_incremental_final_report_for_group(
            "123456", "onebot-main"
        )

        scheduler.analysis_service.execute_incremental_final_report.assert_awaited_once()
        scheduler.report_dispatcher.dispatch.assert_not_awaited()
        assert result["success"] is False
        assert result["analysis_success"] is True
        assert result["report_sent"] is False
        assert result["reason"] == "target_removed"

    asyncio.run(scenario())


def test_immediate_incremental_reports_are_coalesced_per_group():
    started = asyncio.Event()
    release = asyncio.Event()
    calls = []

    async def report(group_id, platform_id):
        calls.append((group_id, platform_id))
        started.set()
        await release.wait()
        return {"success": True}

    async def scenario():
        scheduler = AutoScheduler(Mock(), Mock(), Mock())
        scheduler._terminating = False
        scheduler.config_manager = SimpleNamespace(
            get_group=Mock(return_value={}),
            get_incremental_report_immediately=Mock(return_value=True)
        )
        scheduler._immediate_report_tasks = {}
        scheduler._immediate_report_versions = {}
        scheduler._perform_incremental_final_report_for_group_with_timeout = report

        scheduler._request_immediate_incremental_report("123456", "onebot-main")
        await started.wait()
        scheduler._request_immediate_incremental_report("123456", "onebot-main")
        scheduler._request_immediate_incremental_report("123456", "onebot-main")

        release.set()
        for _ in range(100):
            if not scheduler._immediate_report_tasks:
                break
            await asyncio.sleep(0)

        assert calls == [
            ("123456", "onebot-main"),
            ("123456", "onebot-main"),
        ]
        assert scheduler._immediate_report_versions == {}

    asyncio.run(scenario())


def test_fallback_does_not_mask_failed_report_delivery():
    async def scenario():
        scheduler = object.__new__(AutoScheduler)
        scheduler._perform_auto_analysis_for_group_with_timeout = AsyncMock(
            return_value={
                "success": False,
                "analysis_success": True,
                "report_sent": False,
                "reason": "report_delivery_failed",
            }
        )

        result = await scheduler._fallback_to_traditional("123456", "onebot-main")

        assert result["success"] is False
        assert result["fallback"] is True
        assert result["report_sent"] is False

    asyncio.run(scenario())


def test_delivery_records_intent_before_network_and_clears_on_ack(monkeypatch):
    """调用平台前必须已写下未决状态，确认后用成功格式替换。"""
    async def scenario():
        trace = TraceContext(group_id="123", platform="one")
        snapshots = []
        async def persist(self):
            snapshots.append(dict(self.metadata))
        monkeypatch.setattr(TraceContext, "current", lambda: trace)
        monkeypatch.setattr(TraceContext, "persist_snapshot_async", persist)
        config, sender, generator = Mock(), Mock(), Mock()
        config.get_output_format.return_value = ["text"]
        adapter = sender.bot_manager.get_adapter.return_value
        adapter.get_platform_name.return_value = "aiocqhttp"
        async def send(group_id, text):
            assert snapshots[-1]["pending_report_format"] == "text"
            return True
        adapter.send_text_report = AsyncMock(side_effect=send)
        dispatcher = ReportDispatcher(config, generator, sender)
        assert await dispatcher.dispatch("123", {}, "one")
        adapter.send_text_report.assert_awaited_once()
        assert "pending_report_format" not in snapshots[-1]
        assert snapshots[-1]["confirmed_report_formats"] == ["text"]

    asyncio.run(scenario())
