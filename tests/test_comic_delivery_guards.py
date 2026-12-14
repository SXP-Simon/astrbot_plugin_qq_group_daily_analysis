"""漫画交付的 URL 兜底及相册上传门槛应保持一致。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.application.handlers.comic_command_handler import ComicCommandHandler
from src.application.services import pipeline_context
from src.application.services.analysis_application_service import AnalysisApplicationService
from src.application.services.stop_request import StopRequest
from src.domain.value_objects import TokenUsage
from src.domain.value_objects.group_session import GroupSession
from src.domain.value_objects.unified_message import MessageContent, MessageContentType, UnifiedMessage
from src.infrastructure.webui.active_task_manager import ActiveTaskManager
from src.shared import trace_context
from src.shared.trace_context import TraceContext


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["fallback", "send_failure", "success"])
async def test_comic_delivery_preserves_fallback_and_album_gate(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(TraceContext, "current", staticmethod(lambda: None))
    adapter = SimpleNamespace(send_image=AsyncMock(return_value=mode == "success"))
    output = (None, "https://example.com/comic.png") if mode == "fallback" else (b"comic", None)
    generate_comic = AsyncMock(return_value=output)
    handler = ComicCommandHandler(
        SimpleNamespace(get_t2i_max_concurrent=lambda: 1, get_show_report_caption=lambda: False),
        SimpleNamespace(
            get_adapter=Mock(return_value=adapter),
            resolve_platform_id=Mock(return_value="platform-instance"),
        ),
        SimpleNamespace(generate_comic=generate_comic),
        None,
        plugin_data_dir=tmp_path,
    )
    handler.try_upload_image = AsyncMock()
    await handler.trigger_comic_generation([], "123", "platform", "umo")
    generate_comic.assert_awaited_once_with(
        [], "123", "umo", GroupSession("platform-instance", "123"), None
    )
    adapter.send_image.assert_awaited_once()
    if mode == "fallback":
        assert adapter.send_image.await_args.args == ("123", "https://example.com/comic.png")
        assert not (tmp_path / "reports").exists()
    else:
        assert len(list((tmp_path / "reports").iterdir())) == 1
    assert handler.try_upload_image.await_count == (1 if mode == "success" else 0)


@pytest.fixture
def task_manager(monkeypatch):
    manager = ActiveTaskManager()
    monkeypatch.setattr(trace_context, "_global_active_task_manager", manager)
    monkeypatch.setattr(trace_context, "_global_trace_store", None)
    monkeypatch.setattr(trace_context, "_global_task_lifecycle_service", None)
    monkeypatch.setattr(trace_context, "_active_traces", {})
    return manager


@pytest.mark.asyncio
@pytest.mark.parametrize(("error", "expected"), [
    ("504 <html>nginx</html>", "HTTP 504"),
    ("Server error '504 Gateway Time-out'", "HTTP 504"),
    ("HTTP 504", "HTTP 504"),
    ("Server error '504' for url", "HTTP 504"),
    ("Error code: 504", "HTTP 504"),
    ("provider unavailable", "模型调用失败"),
    ("request 1504 failed after 504 seconds", "模型调用失败"),
    ("skipped", "模型调用失败"),
    ("unavailable", "模型调用失败"),
    ("empty", "未提取到"),
    (None, "未提取到"),
])
async def test_manual_comic_topic_trace(monkeypatch, task_manager, error, expected):
    config = Mock()
    config.get_llm_max_concurrent.return_value = 1
    config.get_bot_self_ids.return_value = []
    config.get_filter_bot_messages.return_value = False
    config.get_max_messages.return_value = 100
    bots = Mock()
    bots.resolve_platform_id.return_value = "default"
    adapter = bots.get_adapter.return_value
    adapter.bot_self_ids = []
    adapter.get_group_info = AsyncMock(return_value=None)
    content = MessageContent(MessageContentType.TEXT, text="今天去公园")
    adapter.fetch_messages = AsyncMock(
        return_value=[UnifiedMessage("m", "user", "name", "123", content.text, (content,))]
    )
    tick = asyncio.Event()
    refreshed = asyncio.Event()

    async def sleep(delay):
        await tick.wait()
        tick.clear()
        refreshed.set()

    monkeypatch.setattr(pipeline_context, "asyncio", SimpleNamespace(
        sleep=sleep, get_running_loop=asyncio.get_running_loop,
        CancelledError=asyncio.CancelledError, gather=asyncio.gather,
    ))

    async def check_heartbeat(stage):
        info = task_manager._tasks[TraceContext.current().trace_id]
        assert info.current_stage == stage
        refreshed.clear()
        info.last_heartbeat = 0
        tick.set()
        await asyncio.wait_for(refreshed.wait(), timeout=2)
        assert info.last_heartbeat > 0

    async def is_muted(group_id):
        await check_heartbeat("FETCH_MESSAGES")
        return False

    adapter.is_group_muted = is_muted

    async def analyze_topics(messages, origin):
        await check_heartbeat("LLM_ANALYSIS")
        trace = TraceContext.current()
        if error == "unavailable":
            trace.metadata["llm_prompts"] = {"话题": {"prompt": "topic"}}
        elif error:
            status = {"skipped": "skipped", "empty": "success"}.get(error, "failed")
            trace.spans[-1]["payload"]["llm_attempts"] = [{"status": status, "error": error}]
        return [], TokenUsage()

    analyzer = SimpleNamespace(analyze_topics=analyze_topics)
    service = AnalysisApplicationService(config, bots, Mock(), Mock(), analyzer, Mock(), Mock())
    handler = ComicCommandHandler(config, bots, Mock(), service, task_manager)
    event = Mock(unified_msg_origin="default:GroupMessage:123")
    event.get_group_id.return_value = "123"
    event.get_platform_id.return_value = "default"
    event.plain_result.side_effect = str
    replies = [msg async for msg in handler.handle_group_comic(event, days=1)]
    trace = TraceContext.current()
    assert [s["stage_name"] for s in trace.spans] == ["FETCH_MESSAGES", "CLEAN_MESSAGES", "LLM_ANALYSIS"]
    empty = error in (None, "empty")
    assert trace.status == ("warning" if empty else "failed")
    if empty:
        assert not trace.error_stage
    else:
        assert trace.error_stage == "LLM_ANALYSIS"
    assert trace.spans[-1]["status"] == trace.status
    assert expected in trace.error_message
    assert expected in replies[-1]
    assert error in (None, "HTTP 504") or error not in replies[-1]
    assert not task_manager.get_active_tasks()


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "status"), [
    ("success", "succeeded"), ("failed", "failed"), ("cancel", "aborted"), ("scheduled", "running"),
])
async def test_background_comic_trace_ownership(task_manager, mode, status):
    trigger = "scheduled" if mode == "scheduled" else "comic_manual"
    trace = await TraceContext.set_async("comic-test", trigger_type=trigger)
    await task_manager.register_task(trace.trace_id, "123", trigger_type=trigger)
    started = asyncio.Event()

    async def generate(*args):
        started.set()
        if mode == "cancel":
            await asyncio.Event().wait()
        return None, "https://example.com/comic.png"

    bots = Mock()
    bots.resolve_platform_id.return_value = "default"
    bots.get_adapter.return_value.send_image = AsyncMock(return_value=mode != "failed")
    handler = ComicCommandHandler(Mock(), bots, SimpleNamespace(generate_comic=generate), None, task_manager)
    worker = asyncio.create_task(handler.trigger_comic_generation([], "123", "default", "umo", trace=trace))
    if mode == "cancel":
        await asyncio.wait_for(started.wait(), timeout=2)
        assert task_manager._tasks[trace.trace_id].asyncio_task is worker
        assert await task_manager.cancel_task(trace.trace_id)
        with pytest.raises(asyncio.CancelledError):
            await worker
    else:
        await worker
    assert trace.status == status
    if mode == "failed":
        assert trace.error_stage == "DISPATCH_REPORT"
        assert trace.spans[-1]["status"] == "failed"
    assert bool(task_manager.get_active_tasks()) == (mode == "scheduled")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["before_handoff", "ignores_cancel", "shutdown", "stop", "no_output"])
async def test_manual_comic_stops_before_delivery(task_manager, mode):
    trace = await TraceContext.set_async("comic-stop", trigger_type="comic_manual")
    await task_manager.register_task(trace.trace_id, "123", trigger_type="comic_manual")
    stop = StopRequest()
    started = asyncio.Event()

    async def generate(*args):
        started.set()
        if mode == "ignores_cancel":
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                pass
        elif mode == "stop":
            stop.request()
        elif mode == "no_output":
            async with trace.span_async("COMIC_STORYBOARD"):
                pass
            return None, None
        return None, "https://example.com/late.png"

    service = SimpleNamespace(generate_comic=AsyncMock(side_effect=generate))
    bots = Mock()
    bots.resolve_platform_id.return_value = "default"
    bots.get_adapter.return_value.send_image = AsyncMock(return_value=True)
    handler = ComicCommandHandler(Mock(), bots, service, None, task_manager)
    handler.terminating = mode == "shutdown"
    worker = asyncio.create_task(handler.trigger_comic_generation(
        [], "123", "default", "umo", trace=trace, stop_request=stop
    ))
    if mode == "ignores_cancel":
        await asyncio.wait_for(started.wait(), timeout=2)
    if mode in ("before_handoff", "ignores_cancel"):
        assert await task_manager.cancel_task(trace.trace_id)
    if mode == "no_output":
        await worker
        assert trace.status == "failed"
        assert trace.error_stage == "COMIC_GENERATION"
    else:
        with pytest.raises(asyncio.CancelledError):
            await worker
        assert trace.status == "aborted"
        if trace.spans:
            assert trace.spans[0]["status"] == "aborted"
    if mode in ("before_handoff", "shutdown"):
        service.generate_comic.assert_not_awaited()
    bots.get_adapter.return_value.send_image.assert_not_awaited()
    assert not task_manager.get_active_tasks()
