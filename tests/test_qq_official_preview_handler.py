"""QQ 官方预览的请求协议、按钮语义与权限回退。"""

import sys
import logging
import asyncio
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.infrastructure.platform.template_preview.qq_official_preview_handler import (
    QQOfficialTemplatePreviewHandler,
)


class Result:
    def __init__(self, kind, value):
        self.kind, self.value = kind, value
        self.markdown = self.t2i = None

    def use_markdown(self, enabled):
        self.markdown = enabled
        return self

    def use_t2i(self, enabled):
        self.t2i = enabled
        return self


@pytest.fixture
def preview(monkeypatch):
    # 先加载真实 SDK，避免临时传输桩影响后续异常类的导入。
    import botpy.errors

    http = ModuleType("botpy.http")
    http.Route = lambda method, path, **params: SimpleNamespace(
        method=method, path=path, params=params
    )
    messages = ModuleType("botpy.types.message")
    messages.KeyboardPayload = dict
    messages.MarkdownPayload = dict
    monkeypatch.setitem(sys.modules, "botpy.http", http)
    monkeypatch.setitem(sys.modules, "botpy.types.message", messages)
    config = Mock()
    config.get_report_template.return_value = "scrapbook"
    service = Mock()
    service.resolve_template_preview_source.return_value = "demo.webp"
    cache = SimpleNamespace(get_jpeg=AsyncMock(return_value="/cache/demo.jpg"))
    handler = QQOfficialTemplatePreviewHandler(config, service, cache)
    handler.ensure_callback_handlers_registered(
        SimpleNamespace(get_config=Mock(return_value={"wake_prefix": ["/"]}))
    )
    request = AsyncMock(return_value={"id": "reply"})
    event = SimpleNamespace(
        unified_msg_origin="qq:GroupMessage:group",
        get_platform_name=lambda: "qq_official",
        get_sender_id=lambda: "requester",
        message_obj=SimpleNamespace(
            message_id="incoming", raw_message=SimpleNamespace(group_openid="group")
        ),
        bot=SimpleNamespace(
            api=SimpleNamespace(_http=SimpleNamespace(request=request))
        ),
        plain_result=lambda text: Result("plain", text),
        image_result=lambda path: Result("image", path),
    )
    event.sent = []
    event.send = AsyncMock(side_effect=lambda result: event.sent.append(result))
    return handler, event, request


@pytest.fixture
def inline_preview(preview, tmp_path):
    from PIL import Image

    handler, event, request = preview
    jpeg = tmp_path / "cached.jpg"
    Image.new("RGB", (160, 900), "white").save(jpeg)
    handler.image_cache.get_jpeg.return_value = str(jpeg)
    handler.template_service.plugin_root = str(tmp_path)
    handler.template_service.resolve_template_preview_source.return_value = (
        "https://cdn.example.test/gh/repo/assets/scrapbook-demo.webp"
    )
    return handler, event, request


@pytest.mark.asyncio
async def test_comic_preview_uses_native_image_and_read_only_navigation(inline_preview):
    handler, event, request = inline_preview
    handler.config_manager.get_template_assets_base_url.return_value = (
        "https://cdn.example.test/gh/repo/assets"
    )
    handler.comic_preview_cache = SimpleNamespace(
        get_preview=AsyncMock(return_value=handler.image_cache.get_jpeg.return_value)
    )
    handled, results = await handler.handle_view_templates(
        event, "qq", ["classic", "pixel_rpg", "scrapbook_diary"], "classic", comic=True
    )
    assert handled and results == []
    event.send.assert_not_called()
    payload = request.call_args.kwargs["json"]
    assert "原版漫画" in payload["markdown"]["content"]
    assert "/comic_previews/classic/preview.webp" in payload["markdown"]["content"]
    buttons = payload["keyboard"]["content"]["rows"][0]["buttons"]
    assert [button["action"]["data"] for button in buttons] == [
        "/查看漫画风格 3",
        "/查看漫画风格 2",
    ]
    handler.config_manager.set_report_template.assert_not_called()
    handler.template_service.resolve_template_preview_source.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw", "path", "params", "v2"),
    [
        (
            {"group_openid": "group"},
            "/v2/groups/{group_openid}/messages",
            {"group_openid": "group"},
            True,
        ),
        ({}, "/v2/users/{openid}/messages", {"openid": "requester"}, True),
        (
            {"channel_id": "channel"},
            "/channels/{channel_id}/messages",
            {"channel_id": "channel"},
            False,
        ),
        (
            {"channel_id": "channel", "guild_id": "guild", "direct_message": True},
            "/dms/{guild_id}/messages",
            {"guild_id": "guild"},
            False,
        ),
    ],
)
async def test_native_routes_and_command_buttons(preview, raw, path, params, v2):
    handler, event, request = preview
    event.message_obj.raw_message = SimpleNamespace(**raw)
    handled, results = await handler.handle_view_templates(
        event, "qq", ["scrapbook", "ATRI"], "ATRI"
    )
    assert handled and results == []
    results = event.sent
    assert len(results) == 1
    assert (results[0].kind, results[0].value) == ("image", "/cache/demo.jpg")
    assert results[0].markdown is False and results[0].t2i is False
    route = request.call_args.args[0]
    payload = request.call_args.kwargs["json"]
    assert route.method == "POST" and route.path == path and route.params == params
    assert payload["msg_id"] == "incoming"
    assert ("msg_type" in payload) is v2
    assert ("msg_seq" in payload) is v2
    if v2:
        assert payload["msg_type"] == 2 and payload["msg_seq"] > 10000
    assert "ATRI" in payload["markdown"]["content"]
    buttons = payload["keyboard"]["content"]["rows"][0]["buttons"]
    assert [b["action"]["data"] for b in buttons] == [
        "/查看模板 1",
        "/查看模板 1",
        "/设置模板 2",
    ]
    for button in buttons:
        action = button["action"]
        assert action["type"] == 2
        assert action["permission"]["specify_user_ids"] == ["requester"]
        assert not action.get("enter", False)
    handler.config_manager.set_report_template.assert_not_called()
    handler.template_service.resolve_template_preview_source.assert_called_once_with(
        "ATRI"
    )
    handler.image_cache.get_jpeg.assert_awaited_once_with("demo.webp")


@pytest.mark.asyncio
@pytest.mark.parametrize(("raw", "method", "target"), [
    ({"group_openid": "group"}, "send_group", "group"),
    ({}, "send_c2c", "requester"),
    ({"channel_id": "channel", "guild_id": "guild"}, "send_channel", "channel"),
    ({"name": "DIRECT_MESSAGE_CREATE", "channel_id": "channel", "guild_id": "dm"}, "send_dm", "dm"),
])
async def test_native_preview_without_botpy(preview, monkeypatch, raw, method, target):
    handler, event, _ = preview
    monkeypatch.setitem(sys.modules, "botpy.http", None)
    monkeypatch.setitem(sys.modules, "botpy.types.message", None)
    send = AsyncMock(return_value={"id": "reply"})
    event.bot = SimpleNamespace(messages=SimpleNamespace(**{method: send}))
    event.message_obj.raw_message = SimpleNamespace(**raw)
    chat = method in {"send_group", "send_c2c"}
    image = "![原图](https://example.org/image.png)" if chat else ""
    assert await handler._send_native_preview(event, "示例", 0, 2, 7, image, comic=chat)
    assert send.await_count == 1 and send.await_args.args == (target,)
    payload = send.await_args.kwargs
    assert payload["msg_id"] == "incoming"
    if chat:
        assert payload["msg_seq"] == 7 and payload["msg_type"] == 2
        assert payload["markdown"]["force_verify_image_resource"]
    else:
        assert "msg_seq" not in payload and "msg_type" not in payload
    buttons = payload["keyboard"]["content"]["rows"][0]["buttons"]
    assert len(buttons) == (2 if chat else 3)
    assert all(b["action"]["permission"]["specify_user_ids"] == ["requester"] for b in buttons)


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [304023, 304024])
async def test_pending_channel_audit_does_not_resend_or_fall_back(preview, code):
    handler, event, _ = preview
    send = AsyncMock(return_value={"code": code, "data": {"audit_id": "pending"}})
    event.bot = SimpleNamespace(messages=SimpleNamespace(send_channel=send))
    event.message_obj.raw_message = SimpleNamespace(channel_id="channel")
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    send.assert_awaited_once()
    assert [item.kind for item in event.sent] == ["image"]


@pytest.mark.asyncio
async def test_button_permission_failure_retries_only_markdown(preview):
    handler, event, request = preview
    request.side_effect = [RuntimeError("没有按钮权限"), {"id": "reply"}]
    _, results = await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert results == []
    results = event.sent
    assert len(results) == 1 and results[0].kind == "image"
    first, second = [call.kwargs["json"] for call in request.call_args_list]
    assert "keyboard" in first and "keyboard" not in second
    assert second["msg_seq"] == first["msg_seq"] + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["permission", "no_bot", "old_sdk"])
async def test_native_unavailable_keeps_plain_and_jpeg(preview, monkeypatch, failure):
    handler, event, request = preview
    if failure == "permission":
        request.side_effect = RuntimeError("不允许发送原生 markdown")
    elif failure == "no_bot":
        event.bot = None
    else:
        monkeypatch.setitem(
            sys.modules, "botpy.types.message", ModuleType("botpy.types.message")
        )
    _, results = await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert results == []
    results = event.sent
    assert [result.kind for result in results] == ["image", "plain"]
    assert "/设置模板 1" in results[1].value
    assert all(result.markdown is False and result.t2i is False for result in results)
    assert request.call_count == (2 if failure == "permission" else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [False, True])
async def test_image_unavailable_does_not_prevent_selection(preview, missing):
    handler, event, _ = preview
    if missing:
        handler.template_service.resolve_template_preview_source.return_value = None
    else:
        handler.image_cache.get_jpeg.side_effect = ValueError("不是图片")
    handled, results = await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert handled and results == []
    results = event.sent
    assert handled and results[0].kind == "plain"
    assert "预览图" in results[0].value
    handler.config_manager.set_report_template.assert_not_called()


@pytest.mark.asyncio
async def test_webhook_empty_list_and_other_platform(preview):
    handler, event, request = preview
    event.get_platform_name = lambda: "qq_official_webhook"
    assert handler.supports(event)
    handled, results = await handler.handle_view_templates(event, "qq", [])
    assert handled and results[0].t2i is False
    request.assert_not_called()
    event.get_platform_name = lambda: "aiocqhttp"
    assert await handler.handle_view_templates(event, "qq", ["scrapbook"]) == (
        False,
        [],
    )


@pytest.mark.asyncio
async def test_success_waits_for_image_send_and_only_logs_debug(preview, caplog):
    caplog.set_level(logging.DEBUG, logger="astrbot-test")
    handler, event, _ = preview
    assert await handler.handle_view_templates(event, "qq", ["scrapbook"]) == (True, [])
    event.send.assert_awaited_once()
    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert "QQ 原生发送开始" in messages
    assert "QQ 原生接口返回成功" in messages
    assert "QQ 宿主发送调用完成（非送达回执）" in messages
    assert not [record for record in caplog.records if record.levelno >= logging.INFO]


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["native", "prepare", "image", "plain"])
async def test_failures_are_warnings_without_sensitive_error_body(
    preview, caplog, stage
):
    caplog.set_level(logging.DEBUG, logger="astrbot-test")
    handler, event, request = preview
    secret = (
        "Bearer private-token https://user:pass@example.test/private-path?token=secret"
    )
    if stage == "native":
        request.side_effect = RuntimeError(secret)
    elif stage == "prepare":
        handler.image_cache.get_jpeg.side_effect = ValueError(secret)
    elif stage == "image":
        event.send.side_effect = RuntimeError(secret)
    else:
        event.bot = None
        event.send.side_effect = [None, RuntimeError(secret)]
    assert await handler.handle_view_templates(event, "qq", ["scrapbook"]) == (True, [])
    messages = "\n".join(record.getMessage() for record in caplog.records)
    warnings = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
    )
    assert warnings
    if stage == "native":
        assert "将使用普通文字和图片" in warnings
    elif stage == "prepare":
        assert "图片准备失败" in warnings
    else:
        assert f"kind={stage}" in warnings
        assert "QQ 发送失败" in warnings
    assert not [record for record in caplog.records if record.levelno == logging.INFO]
    for sensitive in ["private-token", "user:pass", "private-path", "token=secret"]:
        assert sensitive not in messages


@pytest.mark.asyncio
async def test_empty_native_response_is_observable_and_falls_back(preview, caplog):
    caplog.set_level(logging.DEBUG, logger="astrbot-test")
    handler, event, request = preview
    request.return_value = None
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert event.send.await_count == 2
    assert any(
        record.levelno == logging.WARNING and "QQ 接口未返回结果" in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.asyncio
async def test_permission_rejection_has_actionable_warning_without_sdk_body(
    preview, caplog
):
    class ForbiddenError(RuntimeError):
        pass

    caplog.set_level(logging.DEBUG, logger="astrbot-test")
    handler, event, request = preview
    request.side_effect = ForbiddenError("Authorization: Bearer secret-response-token")
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    warnings = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
    )
    assert "QQ 接口拒绝访问，请检查消息及按钮权限" in warnings
    assert "secret-response-token" not in caplog.text
    assert [result.kind for result in event.sent] == ["image", "plain"]


@pytest.mark.asyncio
async def test_sdk_reason_reaches_plugin_buffer_without_sdk_logging(
    preview, monkeypatch, caplog
):
    from botpy.errors import ServerError

    from src.infrastructure.logging.plugin_log_buffer import PluginLogBuffer
    from src.utils import logger as logger_module

    caplog.set_level(logging.INFO, logger="test.qq_error_host")
    buffer = PluginLogBuffer()
    monkeypatch.setattr(logger_module, "global_log_buffer", buffer)
    monkeypatch.setattr(
        logger_module, "astrbot_logger", logging.getLogger("test.qq_error_host")
    )
    sdk_logger = logging.getLogger("botpy")
    sdk_state = (sdk_logger.level, sdk_logger.propagate, list(sdk_logger.handlers))
    handler, event, request = preview
    request.side_effect = ServerError(
        msg="markdown image check failed at https://user:pass@example.test/private-file?token=private-token"
    )
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    items, _ = buffer.query(limit=100)
    warnings = [item["message"] for item in items if item["level"] == "WARNING"]
    assert any("markdown image check failed" in message for message in warnings)
    assert any(
        item["level"] == "DEBUG" and "QQ 原生发送失败" in item["message"]
        for item in items
    )
    assert not any(item["level"] == "INFO" for item in items)
    messages = "\n".join(item["message"] for item in items)
    for sensitive in ["user:pass", "private-file", "private-token"]:
        assert sensitive not in messages
    assert (
        sdk_logger.level,
        sdk_logger.propagate,
        list(sdk_logger.handlers),
    ) == sdk_state
    assert [result.kind for result in event.sent] == ["image", "plain"]


@pytest.mark.asyncio
@pytest.mark.parametrize("native_fails", [False, True])
async def test_settings_to_real_qq_router_awaits_cached_image(
    preview, tmp_path, caplog, native_fails
):
    from PIL import Image

    from src.application.handlers.settings_command_handler import SettingsCommandHandler
    from src.infrastructure.platform.template_preview.image_cache import (
        PreviewImageCache,
    )
    from src.infrastructure.platform.template_preview.router import (
        TemplatePreviewRouter,
    )

    caplog.set_level(logging.DEBUG, logger="astrbot-test")
    qq, event, request = preview
    source = tmp_path / "demo.webp"
    Image.new("RGB", (20, 16), "green").save(source)
    qq.template_service.resolve_template_preview_source.return_value = str(source)
    qq.template_service.list_available_templates.return_value = ["scrapbook"]
    qq.image_cache = PreviewImageCache(tmp_path / "cache")
    if native_fails:
        request.side_effect = RuntimeError("private SDK response")
    event.should_call_llm = Mock()
    router = TemplatePreviewRouter([qq], qq.template_service, qq.image_cache)
    settings = SettingsCommandHandler(
        qq.config_manager, qq.template_service, router, Mock(), context=Mock()
    )
    assert [
        result async for result in settings.handle_view_templates(event, "qq")
    ] == []
    assert event.send.await_count == (2 if native_fails else 1)
    image = event.sent[0]
    assert image.kind == "image"
    with Image.open(image.value) as decoded:
        assert decoded.format == "JPEG" and decoded.size == (20, 16)
    qq.template_service.build_template_preview_nodes.assert_not_called()
    assert any(
        "handler=QQOfficialTemplatePreviewHandler supported=True" in record.getMessage()
        for record in caplog.records
    )
    assert not [record for record in caplog.records if record.levelno == logging.INFO]


@pytest.mark.asyncio
async def test_public_preview_is_one_compact_verified_card(inline_preview):
    handler, event, request = inline_preview
    assert await handler.handle_view_templates(event, "qq", ["scrapbook", "ATRI"]) == (
        True,
        [],
    )
    payload = request.call_args.kwargs["json"]
    assert request.await_count == 1 and payload["msg_type"] == 2
    assert payload["markdown"]["force_verify_image_resource"] is True
    content = payload["markdown"]["content"]
    assert "scrapbook · 1/2" in content and "当前正在使用" in content
    assert (
        "![img#160px #900px](https://cdn.example.test/gh/repo/assets/scrapbook-demo.webp)"
        in content
    )
    assert "ATRI" not in content and "可用报告模板列表" not in content
    assert "keyboard" in payload
    event.send.assert_not_called()
    handler.config_manager.set_report_template.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["rejected", "empty", "missing_id"])
async def test_inline_failure_falls_back_image_before_compact_card(
    inline_preview, failure
):
    handler, event, request = inline_preview
    order = []

    async def native(_route, *, json):
        if "force_verify_image_resource" in json["markdown"]:
            order.append("inline")
            if failure == "rejected":
                raise RuntimeError("image transfer failed")
            if failure == "missing_id":
                return {}
            return None
        order.append("caption")
        return {"id": "caption"}

    request.side_effect = native
    event.send.side_effect = lambda result: order.append(result.kind)
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert order == ["inline", "image", "caption"]
    assert event.send.await_count == 1
    first, second = [call.kwargs["json"] for call in request.call_args_list]
    assert second["msg_seq"] == first["msg_seq"] + 1
    assert "![img" not in second["markdown"]["content"]
    assert "force_verify_image_resource" not in second["markdown"]


@pytest.mark.asyncio
async def test_prepare_blocks_all_sends_and_local_fallback_sends_image_first(preview):
    handler, event, request = preview
    preparing, release = asyncio.Event(), asyncio.Event()
    order = []

    async def prepare(_source):
        preparing.set()
        await release.wait()
        order.append("prepared")
        return "/cache/demo.jpg"

    async def native(*_args, **_kwargs):
        order.append("caption")
        return {"id": "reply"}

    handler.image_cache.get_jpeg.side_effect = prepare
    event.send.side_effect = lambda result: order.append(result.kind)
    request.side_effect = native
    task = asyncio.create_task(
        handler.handle_view_templates(event, "qq", ["scrapbook"])
    )
    try:
        await asyncio.wait_for(preparing.wait(), 2)
        event.send.assert_not_called()
        request.assert_not_called()
    finally:
        release.set()
        await task
    assert order == ["prepared", "image", "caption"]


@pytest.mark.asyncio
@pytest.mark.parametrize("filename", ["preview.png", "scrapbook-demo.webp"])
async def test_local_custom_image_is_not_replaced_with_builtin_cdn(
    inline_preview, tmp_path, filename
):
    handler, event, request = inline_preview
    custom = tmp_path / "custom" / filename
    handler.template_service.resolve_template_preview_source.return_value = str(custom)
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert request.await_count == 1 and event.send.await_count == 1
    assert (
        "force_verify_image_resource"
        not in request.call_args.kwargs["json"]["markdown"]
    )
    handler.config_manager.get_template_assets_base_url.assert_not_called()


@pytest.mark.asyncio
async def test_local_builtin_preview_uses_configured_cdn_for_inline_card(
    inline_preview, tmp_path
):
    handler, event, request = inline_preview
    source = tmp_path / "assets" / "scrapbook-demo.webp"
    handler.template_service.resolve_template_preview_source.return_value = str(source)
    handler.config_manager.get_template_assets_base_url.return_value = (
        "https://mirror.example.test/gh/repo@preview/assets"
    )
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert (
        "https://mirror.example.test/gh/repo@preview/assets/scrapbook-demo.webp"
        in request.call_args.kwargs["json"]["markdown"]["content"]
    )
    event.send.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("suffix", ["?token=private-token", "#private-token"])
async def test_signed_or_private_source_is_not_sent_to_qq_for_transfer(
    inline_preview, suffix
):
    handler, event, request = inline_preview
    handler.template_service.resolve_template_preview_source.return_value += suffix
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert "private-token" not in str(request.call_args.kwargs["json"])
    assert event.send.await_count == 1


@pytest.mark.asyncio
async def test_guild_does_not_claim_unsupported_image_verification(inline_preview):
    handler, event, request = inline_preview
    event.message_obj.raw_message = SimpleNamespace(channel_id="channel")
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert request.await_count == 1 and event.send.await_count == 1
    assert (
        "force_verify_image_resource"
        not in request.call_args.kwargs["json"]["markdown"]
    )


@pytest.mark.asyncio
async def test_inline_and_permission_fallback_use_distinct_sequences(inline_preview):
    handler, event, request = inline_preview
    request.side_effect = [
        RuntimeError("image transfer failed"),
        RuntimeError("keyboard unavailable"),
        {"id": "caption"},
    ]
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    payloads = [call.kwargs["json"] for call in request.call_args_list]
    assert len(payloads) == 3
    assert [payload["msg_seq"] for payload in payloads] == list(
        range(payloads[0]["msg_seq"], payloads[0]["msg_seq"] + 3)
    )
    assert "keyboard" not in payloads[-1]
    assert event.send.await_count == 1


@pytest.mark.asyncio
async def test_image_preparation_failure_never_attempts_inline(inline_preview):
    handler, event, request = inline_preview
    handler.image_cache.get_jpeg.side_effect = ValueError("not an image")
    await handler.handle_view_templates(event, "qq", ["scrapbook"])
    assert request.await_count == 1
    assert (
        "force_verify_image_resource"
        not in request.call_args.kwargs["json"]["markdown"]
    )
    assert all(result.kind == "plain" for result in event.sent)
    assert "暂时无法获取" in event.sent[0].value


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "prefixes, expected",
    [(["!", "/"], "!"), (["", "/"], ""), (["/", ""], "/"), (["分析 ", "!"], "分析 ")],
)
async def test_buttons_and_plain_fallback_share_session_prefix(
    preview, prefixes, expected
):
    handler, event, request = preview
    context = SimpleNamespace(get_config=Mock(return_value={"wake_prefix": prefixes}))
    handler.ensure_callback_handlers_registered(context)
    await handler.handle_view_templates(event, "qq", ["scrapbook", "ATRI"])
    buttons = request.call_args.kwargs["json"]["keyboard"]["content"]["rows"][0][
        "buttons"
    ]
    assert [button["action"]["data"] for button in buttons] == [
        f"{expected}查看模板 2",
        f"{expected}查看模板 2",
        f"{expected}设置模板 1",
    ]
    assert all(
        button["action"]["permission"]["specify_user_ids"] == ["requester"]
        for button in buttons
    )
    context.get_config.assert_called_with(umo=event.unified_msg_origin)
    request.side_effect = RuntimeError("没有权限")
    event.sent.clear()
    await handler.handle_view_templates(event, "qq", ["scrapbook", "ATRI"])
    plain = next(result.value for result in event.sent if result.kind == "plain")
    assert f"查看：{expected}查看模板 序号或名称" in plain
    assert f"使用此模板：{expected}设置模板 1" in plain
    handler.config_manager.set_report_template.assert_not_called()


@pytest.mark.asyncio
async def test_buttons_refresh_prefix_for_each_bound_session(preview):
    handler, event, request = preview
    profiles = {
        "qq:GroupMessage:group": {"wake_prefix": ["!"]},
        "qq:GroupMessage:other": {"wake_prefix": [""]},
    }
    context = SimpleNamespace(get_config=Mock(side_effect=lambda *, umo: profiles[umo]))
    handler.ensure_callback_handlers_registered(context)
    for umo, prefix in [
        ("qq:GroupMessage:group", "!"),
        ("qq:GroupMessage:other", ""),
        ("qq:GroupMessage:group", "#"),
    ]:
        event.unified_msg_origin = umo
        profiles[umo]["wake_prefix"] = [prefix]
        await handler.handle_view_templates(event, "qq", ["scrapbook"])
        buttons = request.call_args.kwargs["json"]["keyboard"]["content"]["rows"][0][
            "buttons"
        ]
        assert buttons[2]["action"]["data"] == f"{prefix}设置模板 1"
    assert all(call.kwargs.get("umo") for call in context.get_config.call_args_list)
