"""Telegram 适配器「图片以文件形式发送」行为测试。"""

import asyncio
import base64
from io import BytesIO
from unittest.mock import AsyncMock, Mock

from src.entrypoints.plugin_host import PluginHostProtocol
from src.infrastructure.platform.adapters.telegram_adapter import TelegramAdapter

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8"
    "z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 24


def _make_mock_plugin(send_as_file: bool) -> Mock:
    """构造带配置管理器的插件宿主 Mock。"""
    config_manager = Mock()
    config_manager.get_telegram_send_image_as_file.return_value = send_as_file
    plugin = Mock(spec=PluginHostProtocol)
    plugin.config_manager = config_manager
    return plugin


def _make_adapter(
    send_as_file: bool, *, with_plugin: bool = True
) -> tuple[TelegramAdapter, Mock]:
    """构造注入了假客户端的 Telegram 适配器。"""
    config: dict[str, object] = {"platform_id": "telegram_main"}
    if with_plugin:
        config["plugin_instance"] = _make_mock_plugin(send_as_file)
    adapter = TelegramAdapter(bot_instance=Mock(), config=config)
    client = Mock()
    client.send_photo = AsyncMock(return_value=Mock(message_id=1))
    client.send_document = AsyncMock(return_value=Mock(message_id=1))
    adapter._cached_client = client  # type: ignore[assignment]
    return adapter, client


def _encode_payload(data: bytes) -> str:
    """把图片字节编码成适配器接受的 base64:// 载荷。"""
    return "base64://" + base64.b64encode(data).decode()


def test_send_image_defaults_to_photo_message():
    adapter, client = _make_adapter(send_as_file=False)

    sent = asyncio.run(
        adapter.send_image("-100123456", _encode_payload(PNG_BYTES), caption="报告")
    )

    assert sent is True
    client.send_photo.assert_awaited_once()
    client.send_document.assert_not_awaited()
    assert client.send_photo.call_args.kwargs["caption"] == "报告"


def test_send_image_as_document_when_enabled():
    adapter, client = _make_adapter(send_as_file=True)

    sent = asyncio.run(
        adapter.send_image("-100123456", _encode_payload(PNG_BYTES), caption="报告")
    )

    assert sent is True
    client.send_photo.assert_not_awaited()
    client.send_document.assert_awaited_once()
    kwargs = client.send_document.call_args.kwargs
    assert kwargs["chat_id"] == "-100123456"
    assert kwargs["caption"] == "报告"
    assert isinstance(kwargs["document"], BytesIO)
    assert kwargs["filename"].startswith("analysis_report_-100123456_")
    assert kwargs["filename"].endswith(".png")


def test_send_image_as_document_keeps_jpeg_suffix():
    adapter, client = _make_adapter(send_as_file=True)

    sent = asyncio.run(adapter.send_image("-100", _encode_payload(JPEG_BYTES)))

    assert sent is True
    assert client.send_document.call_args.kwargs["filename"].endswith(".jpg")


def test_send_image_as_document_falls_back_to_photo():
    adapter, client = _make_adapter(send_as_file=True)
    received = []

    def reject_document(*, document: BytesIO, **kwargs):
        # Telegram 在发出请求之前就会读取整个文件，网络失败时指针已在末尾。
        document.read()
        raise RuntimeError("document send failed")

    def capture_photo(*, photo: BytesIO, **kwargs):
        received.append(photo.read())

    client.send_document.side_effect = reject_document
    client.send_photo.side_effect = capture_photo

    sent = asyncio.run(adapter.send_image("-100", _encode_payload(PNG_BYTES)))

    assert sent is True
    client.send_document.assert_awaited_once()
    client.send_photo.assert_awaited_once()
    assert received == [PNG_BYTES]


def test_send_image_without_plugin_instance_uses_photo():
    adapter, client = _make_adapter(send_as_file=True, with_plugin=False)

    sent = asyncio.run(adapter.send_image("-100", _encode_payload(PNG_BYTES)))

    assert sent is True
    client.send_photo.assert_awaited_once()
    client.send_document.assert_not_awaited()


def test_send_file_passes_caption_to_document(tmp_path):
    adapter, client = _make_adapter(send_as_file=False)
    report_file = tmp_path / "report.html"
    report_file.write_text("<html></html>", encoding="utf-8")

    sent = asyncio.run(
        adapter.send_file("-100", str(report_file), filename="report.html", caption="说明")
    )

    assert sent is True
    kwargs = client.send_document.call_args.kwargs
    assert kwargs["caption"] == "说明"
    assert kwargs["filename"] == "report.html"
