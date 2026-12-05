from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.application.handlers.analysis_command_handler import AnalysisCommandHandler
from src.domain.value_objects.group_session import GroupSession
from src.domain.value_objects.report_destination import (
    ReportDestination,
    parse_report_routes,
)
from src.domain.value_objects.task_event import TaskEvent
from src.infrastructure.messaging.message_sender import MessageSender
from src.infrastructure.platform.adapters.onebot_adapter import OneBotAdapter
from src.infrastructure.reporting.dispatcher import ReportDispatcher
from src.shared.trace_context import TraceContext


def test_report_routes_use_platform_instance_and_validate_duplicates():
    rule = "qq-a:GroupMessage:123456 => qq-b:GroupMessage:654321"
    routes = parse_report_routes([rule])
    assert routes[GroupSession("qq-a", "123456")] == ReportDestination(
        "qq-b", "654321", False
    )
    assert GroupSession("qq-b", "123456") not in routes
    with pytest.raises(ValueError, match="重复"):
        parse_report_routes([rule, rule])
    with pytest.raises(ValueError, match="无效"):
        parse_report_routes(
            ["qq-a:FriendMessage:123456 => qq-b:GroupMessage:654321"]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("accepted", [True, False])
async def test_configured_text_only_sends_to_recipient(accepted):
    source = SimpleNamespace(platform_id="qq-a", send_text=AsyncMock())
    recipient = SimpleNamespace(
        platform_id="qq-b", send_text=AsyncMock(return_value=accepted)
    )
    manager = SimpleNamespace(get_adapter={"qq-a": source, "qq-b": recipient}.get)
    configuration = SimpleNamespace(get_output_format=lambda: ["html", "text"])
    generator = SimpleNamespace(generate_text_report=Mock(return_value="A 群摘要"))
    routes = parse_report_routes(
        ["qq-a:GroupMessage:123456 => qq-b:GroupMessage:654321"]
    )
    dispatcher = ReportDispatcher(
        configuration,
        generator,
        MessageSender(manager, configuration),
        resolve_destination=lambda group, platform: routes.get(
            GroupSession(platform, group)
        ),
    )
    assert await dispatcher.dispatch("123456", {}, "qq-a") is accepted
    recipient.send_text.assert_awaited_once_with(
        "654321", "📊 群 123456 的每日群聊分析报告\n\nA 群摘要"
    )
    source.send_text.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("formats", "text_sent", "warning"),
    [
        (["image"], True, "图片报告发送失败，已降级发送文本报告"),
        (["image", "text"], False, "图片报告发送失败，文本报告回退也失败"),
        (["text", "image"], True, None),
    ],
)
async def test_failed_routed_image_reuses_text_fallback_and_keeps_source_identity(
    formats, text_sent, warning, monkeypatch
):
    trace = TraceContext(trace_id="routed-fallback", group_id="123456")
    monkeypatch.setattr(TraceContext, "current", staticmethod(lambda: trace))
    destination = ReportDestination("qq-b", "654321", False)
    config = SimpleNamespace(
        get_output_format=lambda: formats,
        select_report_template=Mock(return_value="simple"),
    )
    sender = SimpleNamespace(send_report=AsyncMock(return_value=text_sent))
    generator = SimpleNamespace(generate_text_report=Mock(return_value="A 群摘要"))
    dispatcher = ReportDispatcher(
        config, generator, sender, resolve_destination=lambda *_: destination
    )
    dispatcher._dispatch_image = AsyncMock(return_value=False)

    assert await dispatcher.dispatch("123456", {}, "qq-a") is text_sent
    assert trace.spans[0]["payload"].get("fallback_result") == warning
    trace.finish(event=TaskEvent.SUCCEED if text_sent else TaskEvent.FAIL)
    assert trace.status == ("succeeded" if text_sent else "failed")
    dispatcher._dispatch_image.assert_awaited_once_with(
        "123456", {}, "qq-a", template_theme="simple", destination=destination
    )
    sender.send_report.assert_awaited_once_with(
        destination, text="📊 群 123456 的每日群聊分析报告\n\nA 群摘要"
    )


@pytest.mark.asyncio
async def test_onebot_private_report_calls_private_action():
    bot = SimpleNamespace(call_action=AsyncMock())
    adapter = OneBotAdapter(bot)
    assert await adapter.send_private_report("987654321", "A 群摘要") is True
    bot.call_action.assert_awaited_once_with(
        "send_private_msg",
        user_id=987654321,
        message=[{"type": "text", "data": {"text": "A 群摘要"}}],
    )
    assert await adapter.send_private_report("invalid", "A 群摘要") is False
    assert bot.call_action.await_count == 1


@pytest.mark.asyncio
async def test_outbound_policy_rejection_does_not_send_to_source(caplog):
    blocked = RuntimeError("QQ 发送名单阻止了向此目标发送消息。")
    bot = SimpleNamespace(call_action=AsyncMock(side_effect=blocked))
    adapter = OneBotAdapter(bot, {"platform_id": "qq"})
    manager = SimpleNamespace(get_adapter=lambda _: adapter)
    config = SimpleNamespace(get_output_format=lambda: ["text"])
    destination = ReportDestination("qq", "654321", False)
    dispatcher = ReportDispatcher(
        config,
        SimpleNamespace(generate_text_report=lambda _: "A 群摘要"),
        MessageSender(manager, config),
        resolve_destination=lambda *_: destination,
    )

    assert await dispatcher.dispatch("123456", {}, "qq") is False
    bot.call_action.assert_awaited_once()
    assert bot.call_action.await_args.args == ("send_group_msg",)
    assert bot.call_action.await_args.kwargs["group_id"] == 654321
    assert str(blocked) in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("sent", [True, False])
async def test_manual_analysis_does_not_fall_back_to_source_for_configured_route(sent):
    routed = SimpleNamespace(dispatch_configured=AsyncMock(return_value=sent))
    source = SimpleNamespace(send_text_report=AsyncMock(), send_image=AsyncMock())
    config = SimpleNamespace(get_output_format=Mock(return_value=["image"]))
    handler = AnalysisCommandHandler(
        config, Mock(), Mock(), Mock(), AsyncMock(), report_dispatcher=routed
    )
    result = {
        "group_id": "123456",
        "platform_id": "qq",
        "analysis_result": {},
        "adapter": source,
    }

    if sent:
        assert [
            message async for message in handler.send_analysis_report(Mock(), result)
        ] == []
    else:
        with pytest.raises(RuntimeError, match="投递失败"):
            await anext(handler.send_analysis_report(Mock(), result))
    routed.dispatch_configured.assert_awaited_once_with("123456", {}, "qq")
    config.get_output_format.assert_not_called()
    source.send_text_report.assert_not_awaited()
    source.send_image.assert_not_awaited()
