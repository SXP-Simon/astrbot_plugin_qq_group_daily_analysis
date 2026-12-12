import asyncio
import json
import logging

import httpx
from time import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from lark_oapi.api.contact.v3 import User
from lark_oapi import Client
from lark_oapi.api.im.v1 import Message

from src.application.handlers.comic_command_handler import ComicCommandHandler
from src.application.services.analysis_application_service import (
    AnalysisApplicationService,
)
from src.application.services.report_query_service import ReportQueryService
from src.domain.services.analysis_domain_service import AnalysisDomainService
from src.domain.value_objects.unified_message import MessageContentType
from src.domain.services.message_cleaner_service import MessageCleanerService
from src.infrastructure.analysis.utils.analysis_messages import (
    extract_analysis_messages,
)
from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.platform.adapters.lark_adapter import LarkAdapter
from src.infrastructure.platform.bot_manager import BotManager
from src.infrastructure.reporting.avatar_service import AvatarService
from src.infrastructure.reporting.report_identity import report_identity
from src.shared.trace_context import TraceContext


def response(**data):
    """构造带业务数据的飞书成功回执。"""
    return SimpleNamespace(success=lambda: True, data=SimpleNamespace(**data))


def test_lark_allowlist_and_report_lookup_keep_the_full_chat_id():
    """独立会话、原始群号和完整会话标识都必须定位到同一个群。"""
    group = "oc_0123456789abcdef"
    session = f"feishu-bot:GroupMessage:ou_alice%{group}"
    matches = ConfigManager({})._is_group_match
    assert matches(session, group) and matches(group, session)
    assert not matches(session, "oc_abcdef0123456789")
    assert not matches(session, "oc")
    assert not matches(session, f"other-bot:GroupMessage:{group}")
    query = ReportQueryService(None, None, None, None)
    for target in (group, session):
        assert query.resolve_target_group(target)[0] == group


@pytest.mark.asyncio
async def test_bot_discovery_uses_feishu_http_client():
    """自动发现时选择 HTTP 客户端，避免用长连接实例读取历史。"""
    http = Mock(spec=Client)
    websocket = object()
    host = SimpleNamespace(
        meta=lambda: SimpleNamespace(name="lark", id="feishu-bot"),
        get_client=lambda: websocket,
        lark_api=http,
    )
    manager = BotManager(Mock())
    manager.set_context(
        SimpleNamespace(platform_manager=SimpleNamespace(get_insts=lambda: [host]))
    )
    await manager.auto_discover_bot_instances()

    adapter = manager.get_adapter("feishu-bot")
    assert isinstance(adapter, LarkAdapter)
    assert adapter.bot is http
    assert adapter.get_capabilities().can_analyze()


@pytest.mark.asyncio
async def test_reads_paginated_history_in_time_order():
    """验证分页游标、页容量、成员昵称及最终时间顺序。"""
    now = int(time())
    newer = Message(
        {
            "message_id": "om_new",
            "parent_id": "om_old",
            "create_time": str(now * 1000),
            "msg_type": "post",
            "sender": {"id": "ou_alice", "sender_type": "user"},
            "body": {"content": '{"content":[[{"tag":"text","text":"晚些"}]]}'},
        }
    )
    deleted = Message({"message_id": "om_deleted", "deleted": True})
    older = Message(
        {
            "message_id": "om_old",
            "create_time": str((now - 30) * 1000),
            "msg_type": "text",
            "sender": {"id": "ou_alice", "sender_type": "user"},
            "body": {"content": '{"text":"早些"}'},
        }
    )
    history = AsyncMock(
        side_effect=[
            response(items=[newer, deleted], has_more=True, page_token="next"),
            response(items=[older], has_more=False, page_token=None),
        ]
    )
    members = AsyncMock(
        return_value=response(
            items=[SimpleNamespace(member_id="ou_alice", name="小林")],
            has_more=False,
            page_token=None,
        )
    )
    adapter = LarkAdapter(
        SimpleNamespace(
            im=SimpleNamespace(
                v1=SimpleNamespace(
                    message=SimpleNamespace(alist=history),
                    chat_members=SimpleNamespace(aget=members),
                )
            )
        )
    )

    messages = await adapter.fetch_messages("oc_group", max_count=2, since_ts=now - 60)

    assert [(m.message_id, m.sender_name, m.text_content) for m in messages] == [
        ("om_old", "小林", "早些"),
        ("om_new", "小林", "晚些"),
    ]
    assert messages[1].reply_to_id == "om_old"
    assert AnalysisDomainService().analyze_user_activity(messages)["ou_alice"]["reply_count"] == 1
    requests = [call.args[0] for call in history.await_args_list]
    assert requests[0].container_id == "oc_group"
    assert requests[0].start_time == str(now - 60)
    assert requests[1].page_token == "next"
    assert requests[1].page_size == 50


@pytest.mark.asyncio
async def test_reports_feishu_history_denial():
    """验证群历史无权限时返回带飞书错误码的异常。"""
    history = AsyncMock(
        return_value=SimpleNamespace(
            success=lambda: False,
            code=99991672,
            msg="permission denied",
            data=None,
        )
    )
    adapter = LarkAdapter(
        SimpleNamespace(
            im=SimpleNamespace(
                v1=SimpleNamespace(
                    message=SimpleNamespace(alist=history),
                )
            )
        )
    )
    with pytest.raises(RuntimeError, match="99991672"):
        await adapter.fetch_messages("oc_group")


@pytest.mark.asyncio
async def test_history_cursor_preserves_same_millisecond_messages_and_group_boundary():
    """游标同毫秒的早期消息仍可读，其他群的游标不能用于当前群。"""
    now = int(time()) * 1000
    page = [
        Message(
            {
                "message_id": mid,
                "chat_id": "oc_group",
                "create_time": now,
                "msg_type": "text",
                "sender": {"id": "ou_user"},
                "body": {"content": '{"text":"同一毫秒"}'},
            }
        )
        for mid in ("om_after", "om_anchor", "om_before")
    ]
    history = AsyncMock(return_value=response(items=page, has_more=False))
    client = SimpleNamespace(
        im=SimpleNamespace(
            v1=SimpleNamespace(
                message=SimpleNamespace(
                    aget=AsyncMock(return_value=response(items=page[1:2])),
                    alist=history,
                ),
                chat_members=SimpleNamespace(
                    aget=AsyncMock(
                        return_value=SimpleNamespace(
                            success=lambda: False,
                            data=None,
                            code=99991672,
                            msg="permission denied",
                        )
                    )
                ),
            )
        )
    )
    adapter = LarkAdapter(client)
    messages = await adapter.fetch_messages("oc_group", before_id="om_anchor")
    assert [(m.message_id, m.sender_name) for m in messages] == [
        ("om_before", "ou_user")
    ]
    with pytest.raises(RuntimeError, match="不在当前群"):
        await adapter.fetch_messages("oc_other", before_id="om_anchor")
    history.assert_awaited_once()


@pytest.mark.asyncio
async def test_sends_report_to_group_and_checks_receipt(tmp_path, monkeypatch):
    """验证文本、文件、图片和带说明图片的真实 SDK 请求及失败回执。"""
    send = AsyncMock(return_value=response(message_id="om_report"))

    async def upload(request):
        """在 SDK 读取文件流时校验类型、文件名和原始内容。"""
        body = request.request_body
        assert (body.file_type, body.file_name, body.file.read()) == (
            "stream",
            "report.pdf",
            b"%PDF",
        )
        return response(file_key="file_report")

    async def upload_image(request):
        """校验上传的是可作为群消息投递的图片。"""
        body = request.request_body
        assert (body.image_type, body.image.read()) == ("message", b"PNG")
        return response(image_key="img_report")

    adapter = LarkAdapter(
        SimpleNamespace(
            im=SimpleNamespace(
                v1=SimpleNamespace(
                    message=SimpleNamespace(acreate=send),
                    file=SimpleNamespace(acreate=upload),
                    image=SimpleNamespace(acreate=upload_image),
                )
            )
        )
    )

    report = tmp_path / "report.pdf"
    report.write_bytes(b"%PDF")
    image = tmp_path / "report.png"
    image.write_bytes(b"PNG")
    monkeypatch.setattr(
        "src.infrastructure.platform.adapters.lark_adapter.Image",
        lambda **_: SimpleNamespace(
            convert_to_file_path=AsyncMock(return_value=str(image))
        ),
    )
    assert await adapter.send_text("oc_group", "报告")
    assert await adapter.send_file("oc_group", str(report))
    assert await adapter.send_image("oc_group", str(image))
    requests = [call.args[0] for call in send.await_args_list]
    assert [r.receive_id_type for r in requests] == ["chat_id"] * 3
    assert [r.request_body.receive_id for r in requests] == ["oc_group"] * 3
    assert [r.request_body.msg_type for r in requests] == ["text", "file", "image"]
    assert json.loads(requests[0].request_body.content) == {"text": "报告"}
    assert json.loads(requests[1].request_body.content) == {"file_key": "file_report"}
    assert json.loads(requests[2].request_body.content) == {"image_key": "img_report"}

    send.reset_mock()
    assert await adapter.send_image("oc_group", str(image), caption="本期群报")
    send.assert_awaited_once()
    post = send.await_args.args[0].request_body
    assert post.msg_type == "post"
    assert json.loads(post.content)["zh_cn"]["content"] == [
        [{"tag": "img", "image_key": "img_report"}],
        [{"tag": "text", "text": "本期群报"}],
    ]
    send.return_value = SimpleNamespace(success=lambda: False, code=1, msg="denied")
    assert not await adapter.send_text("oc_group", "报告")
    assert not await adapter.send_image("oc_group", str(image), caption="本期群报")


@pytest.mark.asyncio
async def test_group_comic_reads_and_sends_via_the_originating_lark_bot(
    tmp_path, monkeypatch
):
    """首次群指令即能发现机器人；后台任务读取群历史并将生成的图片发回原群。"""
    group = "oc_test"
    platform = "feishu-bot"
    history = AsyncMock(
        return_value=response(
            items=[
                Message(
                    {
                        "message_id": "om_topic",
                        "create_time": int(time()) * 1000,
                        "msg_type": "text",
                        "sender": {"id": "ou_alice"},
                        "mentions": [
                            {"key": "@_user_1", "name": "甲"},
                            {"key": "@_user_10", "name": "乙"},
                        ],
                        "body": {
                            "content": json.dumps(
                                {"text": "@_user_10 和 @_user_1 讨论布展"}
                            )
                        },
                    }
                )
            ],
            has_more=False,
        )
    )
    image_bytes = b"\x89PNG\r\n\x1a\ncomic"

    async def upload(request):
        """在后台漫画上传时验证群消息图片的用途与字节。"""
        assert request.request_body.image_type == "message"
        assert request.request_body.image.read() == image_bytes
        return response(image_key="img_comic")

    send = AsyncMock(return_value=response(message_id="om_comic"))
    client = Mock(
        spec=Client,
        im=SimpleNamespace(
            v1=SimpleNamespace(
                message=SimpleNamespace(alist=history, acreate=send),
                chat=SimpleNamespace(
                    aget=AsyncMock(
                        return_value=response(
                            name="测试群", owner_id=None, description=None
                        )
                    )
                ),
                chat_members=SimpleNamespace(
                    aget=AsyncMock(return_value=response(items=[], has_more=False))
                ),
                image=SimpleNamespace(acreate=upload),
            )
        ),
    )
    manager = BotManager(Mock())
    manager.set_context(
        SimpleNamespace(
            get_platform_inst=lambda instance_id: (
                SimpleNamespace(lark_api=client) if instance_id == platform else None
            ),
        )
    )
    event = SimpleNamespace(
        bot=object(),
        platform_meta=SimpleNamespace(name="lark", id=platform),
        get_group_id=lambda: group,
        get_platform_id=lambda: platform,
        get_self_id=lambda: "ou_bot",
        get_sender_id=lambda: "ou_alice",
        is_admin=lambda: True,
        should_call_llm=Mock(),
        plain_result=str,
        unified_msg_origin=f"{platform}:GroupMessage:ou_alice%{group}",
    )

    async def topics(group_id, platform_id, days):
        """从命令对应的机器人读取群历史，作为漫画分镜输入。"""
        messages = await manager.get_adapter(platform_id).fetch_messages(
            group_id, days=days
        )
        assert [m.text_content for m in messages] == ["@乙 和 @甲 讨论布展"]
        return {"success": True, "topics": [{"topic": messages[0].text_content}]}

    config = Mock()
    config.get_show_report_caption.return_value = False
    config.get_enable_comic_album_upload.return_value = False
    handler = ComicCommandHandler(
        config,
        manager,
        SimpleNamespace(generate_comic=AsyncMock(return_value=(image_bytes, None))),
        SimpleNamespace(execute_comic_topic_analysis=topics),
        plugin_data_dir=tmp_path,
    )
    monkeypatch.setattr(TraceContext, "set_async", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "src.infrastructure.platform.adapters.lark_adapter.Image",
        lambda file: SimpleNamespace(convert_to_file_path=AsyncMock(return_value=file)),
    )
    replies = [item async for item in handler.handle_group_comic(event, 1)]
    assert "任务已启动" in replies[-1]
    await handler.comic_group_tasks[f"{platform}:{group}"]
    assert handler.comic_service.generate_comic.await_args.args[4] == {
        "unified_msg_origin": event.unified_msg_origin,
        "sender_id": "ou_alice",
        "group_id": group,
        "is_admin": True,
        "caller_type": "user",
    }
    assert history.await_args.args[0].container_id == group
    send.assert_awaited_once()
    request = send.await_args.args[0]
    assert request.request_body.receive_id == group
    assert request.request_body.msg_type == "image"
    assert json.loads(request.request_body.content) == {"image_key": "img_comic"}


def test_event_accepts_direct_sdk_client_and_rejects_websocket():
    """首次群事件可直接提供 HTTP 客户端，错误对象不能替换可用的适配器。"""
    manager = BotManager(Mock())
    client = Mock(spec=Client)
    event = SimpleNamespace(
        bot=client,
        platform_meta=SimpleNamespace(name="lark", id="feishu-bot"),
        get_self_id=lambda: "ou_bot",
    )
    assert manager.update_from_event(event)
    event.bot = object()
    assert not manager.update_from_event(event)
    assert manager.get_adapter("feishu-bot").bot is client


@pytest.mark.asyncio
@pytest.mark.parametrize("second_page", ["denied", "stalled"])
async def test_group_scan_does_not_report_partial_pages(second_page):
    """第二页被拒或游标停滞时，定时扫描必须能区分失败与完整群列表。"""
    page = response(
        items=[SimpleNamespace(chat_id="oc_one")], has_more=True, page_token="next"
    )
    denied = SimpleNamespace(success=lambda: False, code=403, msg="denied")
    listing = AsyncMock(side_effect=[page, denied if second_page == "denied" else page])
    adapter = LarkAdapter(
        SimpleNamespace(
            im=SimpleNamespace(v1=SimpleNamespace(chat=SimpleNamespace(alist=listing)))
        )
    )
    with pytest.raises(RuntimeError, match="群列表"):
        await adapter.get_group_list()
    assert listing.await_args.args[0].page_token == "next"


@pytest.mark.asyncio
async def test_command_filter_and_rich_post_reach_analysis_with_text_boundaries():
    """用历史消息经过实际清洗和提示词入口，验证命令过滤与富文本分隔。"""
    rows = [
        ("cmd", "text", {"text": "@_user_1 /群分析"}),
        (
            "postcmd",
            "post",
            {
                "content": [
                    [
                        {"tag": "at", "user_id": "@_user_1"},
                        {"tag": "text", "text": " /群漫画"},
                    ]
                ]
            },
        ),
        ("chat", "text", {"text": "@_user_1 看 /群分析 的说明"}),
        ("code", "post", {"content": [[{"tag": "code_block", "text": "a = 1\nb = 2"}]]}),
        (
            "post",
            "post",
            {
                "title": "Meeting notes",
                "content": [
                    [{"tag": "text", "text": "hello "}, {"tag": "a", "text": "world"}],
                    [{"tag": "text", "text": "next line"}],
                    [{"tag": "code_block", "text": "return value"}],
                ],
            },
        ),
    ]
    now = int(time()) * 1000
    items = [
        Message(
            {
                "message_id": mid,
                "create_time": str(now),
                "msg_type": kind,
                "sender": {"id": "ou_alice"},
                "body": {"content": json.dumps(body)},
                "mentions": [
                    {"key": "@_user_1", "id": "ou_bot", "name": "测试 机器人"}
                ],
            }
        )
        for mid, kind, body in reversed(rows)
    ]
    history = AsyncMock(return_value=response(items=items, has_more=False))
    im = SimpleNamespace(
        message=SimpleNamespace(alist=history),
        chat_members=SimpleNamespace(
            aget=AsyncMock(return_value=response(items=[], has_more=False))
        ),
    )
    messages = await LarkAdapter(
        SimpleNamespace(im=SimpleNamespace(v1=im))
    ).fetch_messages("oc_group")
    cleaner = MessageCleanerService()
    assert len(cleaner.clean_messages(messages, filter_commands=False)) == len(rows)
    cleaned = cleaner.clean_messages(messages, bot_self_ids=["ou_bot"])
    assert [(m.message_id, m.text_content) for m in cleaned] == [
        ("chat", "@测试 机器人 看 /群分析 的说明"),
        ("code", "a = 1\nb = 2"),
        ("post", "Meeting notes\nhello world\nnext line\nreturn value"),
    ]
    assert [
        m["content"]
        for m in extract_analysis_messages(cleaned, use_card=False, bot_self_ids=[])
    ] == [
        "@测试 机器人 看 /群分析 的说明", "a = 1 b = 2",
        "Meeting notes hello world next line return value",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("tokens", [[None], ["a", "a"], ["a", "b", "a"]])
async def test_incomplete_lark_history_is_reported(tokens, monkeypatch):
    """还有下一页却没有新游标时，不将部分历史作为完整报告的输入。"""
    client = Client.builder().app_id("cli_test").app_secret("test").build()
    history = AsyncMock(
        side_effect=[response(items=[], has_more=True, page_token=t) for t in tokens]
    )
    monkeypatch.setattr(client.im.v1.message, "alist", history)
    with pytest.raises(RuntimeError, match="消息记录不完整"):
        await LarkAdapter(client).fetch_messages("oc_group")
    assert history.await_count == len(tokens)


@pytest.mark.asyncio
async def test_member_and_group_avatars_use_their_respective_apis(monkeypatch):
    """通讯录按尺寸返回成员头像，缺少权限只影响该成员；群头像来自群资料。"""
    client = Client.builder().app_id("cli_test").app_secret("test").build()
    adapter = LarkAdapter(client)
    avatar = {
        "avatar_72": "https://example.test/small",
        "avatar_640": "https://example.test/large",
    }
    visible = User({"avatar": avatar})
    denied = SimpleNamespace(success=lambda: False, code=41050, msg="no user authority", data=None)

    async def get_user(request):
        assert request.user_id_type == "open_id"
        return response(user=visible) if request.user_id == "ou_visible" else denied

    lookup = AsyncMock(side_effect=get_user)
    monkeypatch.setattr(client.contact.v3.user, "aget", lookup)
    assert await adapter.batch_get_avatar_urls(
        ["ou_visible", "ou_external", "ou_visible", "cli_app"], 40
    ) == {
        "ou_visible": avatar["avatar_72"],
        "ou_external": None,
        "cli_app": None,
    }
    assert lookup.await_count == 2
    assert await adapter.get_user_avatar_url("ou_visible", 240) == avatar["avatar_640"]
    assert await adapter.get_user_avatar_url("ou_visible", 1024) == avatar["avatar_640"]
    visible.avatar = None
    assert await adapter.get_user_avatar_url("ou_visible") is None

    group = AsyncMock(
        side_effect=[response(avatar="https://example.test/group"), denied]
    )
    monkeypatch.setattr(client.im.v1.chat, "aget", group)
    assert (
        await adapter.get_group_avatar_url("oc_group") == "https://example.test/group"
    )
    assert group.await_args.args[0].chat_id == "oc_group"
    assert await adapter.get_group_avatar_url("oc_hidden") is None


@pytest.mark.asyncio
async def test_avatar_scope_warning_is_per_instance_and_expires(monkeypatch, caplog):
    """同批成员缺权只提示一次；其他机器人和五分钟后的诊断独立。"""
    caplog.set_level(logging.DEBUG)
    clock = [10.0]
    monkeypatch.setattr(
        "src.infrastructure.platform.adapters.lark_adapter.monotonic", lambda: clock[0]
    )
    client = Client.builder().app_id("cli_test").app_secret("test").build()
    denied = SimpleNamespace(
        success=lambda: False, code=99991672, msg="scope required", data=None
    )
    lookup = AsyncMock(return_value=denied)
    monkeypatch.setattr(client.contact.v3.user, "aget", lookup)
    first = LarkAdapter(client, {"platform_id": "first"})
    second = LarkAdapter(client, {"platform_id": "second"})
    await first.batch_get_avatar_urls(["ou_a", "ou_b", "ou_c"])
    await second.get_user_avatar_url("ou_a")
    clock[0] += 301
    await first.get_user_avatar_url("ou_a")
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert [("first" in msg, "second" in msg) for msg in warnings] == [
        (True, False),
        (False, True),
        (True, False),
    ]
    assert all("99991672" in msg and "scope required" in msg for msg in warnings)
    assert lookup.await_count == 5


@pytest.mark.asyncio
async def test_report_avatar_logs_lookup_field_and_download_separately(
    tmp_path, monkeypatch, caplog
):
    """从报告实际使用的头像入口验证默认图、日志等级和签名地址脱敏。"""
    caplog.set_level(logging.DEBUG)
    client = Client.builder().app_id("cli_test").app_secret("test").build()
    adapter = LarkAdapter(client)
    identity = report_identity(adapter, "oc_group", "test-bot")
    service = AvatarService(tmp_path)
    app = web.Application()

    async def reject_download(request):
        return web.Response(status=403)

    app.router.add_get("/avatar", reject_download)
    async with TestServer(app) as server:
        url = str(server.make_url("/avatar?signature=private-example"))
        lookup = AsyncMock(
            side_effect=[
                SimpleNamespace(
                    success=lambda: False, code=41050, msg="no user authority"
                ),
                response(user=User({})),
                response(user=User({"avatar": {}})),
                response(user=User({"avatar": {"avatar_72": url}})),
            ]
        )
        monkeypatch.setattr(client.contact.v3.user, "aget", lookup)
        try:
            for uid, reason in [
                ("ou_hidden", "41050"),
                ("ou_missing", "接口未返回头像字段"),
                ("ou_empty", "图片地址均为空"),
                ("ou_download", "HTTP 403"),
            ]:
                caplog.clear()
                image = await service.get_user_avatar(
                    uid,
                    identity["avatar_url_getter"],
                    identity["avatar_cache_namespace"],
                )
                assert image == service.get_default_avatar_base64()
                assert any(
                    reason in r.getMessage() and r.levelno == logging.DEBUG
                    for r in caplog.records
                )
                assert not any(r.levelno >= logging.WARNING for r in caplog.records)
                assert all(
                    "private-example" not in r.getMessage()
                    for r in caplog.records
                    if "[群分析插件]" in r.getMessage()
                )
        finally:
            await service.close()


@pytest.mark.asyncio
async def test_avatar_data_uses_image_response_without_bot_credentials(monkeypatch):
    """下载飞书返回的图片并保留类型，非图片响应不作为头像使用。"""
    client = Client.builder().app_id("cli_test").app_secret("test").build()
    adapter = LarkAdapter(client)
    types = iter(["image/png", "text/html"])
    connections = []

    async def download(request):
        connections.append(request.transport)
        assert "Authorization" not in request.headers
        return web.Response(body=b"png", content_type=next(types))

    app = web.Application()
    app.router.add_get("/avatar", download)
    async with TestServer(app) as server:
        url = str(server.make_url("/avatar"))
        monkeypatch.setattr(adapter, "get_user_avatar_url", AsyncMock(return_value=url))
        assert (
            await adapter.get_user_avatar_data("ou_member")
            == "data:image/png;base64,cG5n"
        )
        assert await adapter.get_user_avatar_data("ou_member") is None
        assert connections[0] is connections[1]
        session = adapter.avatar_downloads.session()
        await adapter.avatar_downloads.close()
        assert session.closed


def test_bot_events_keep_each_accounts_own_ids():
    """QQ 与飞书交替收消息、重读配置和更换账号时，身份都留在相应实例。"""
    manager = BotManager(Mock())
    qq = SimpleNamespace(self_id="12345")
    lark = Client.builder().app_id("cli_first").app_secret("test").build()
    qq_event = SimpleNamespace(
        bot=qq,
        platform_meta=SimpleNamespace(name="aiocqhttp", id="qq"),
        get_self_id=lambda: "12345",
    )
    lark_event = SimpleNamespace(
        bot=lark,
        platform_meta=SimpleNamespace(name="lark", id="feishu"),
        get_self_id=lambda: "astrbot",
    )
    for event in (qq_event, lark_event, qq_event):
        assert manager.update_from_event(event)
    assert manager.get_adapter("qq").bot_self_ids == ["12345"]
    assert manager.get_adapter("feishu").bot_self_ids == ["cli_first"]
    manager.set_bot_self_ids(["configured"])
    assert manager.get_adapter("qq").bot_self_ids == ["12345", "configured"]
    assert manager.get_adapter("feishu").bot_self_ids == ["cli_first", "configured"]

    lark_event.bot = Client.builder().app_id("cli_second").app_secret("test").build()
    assert manager.update_from_event(lark_event)
    assert manager.get_adapter("feishu").bot_self_ids == ["cli_second", "configured"]
    assert not manager.should_filter_bot_message("cli_first")


@pytest.mark.asyncio
@pytest.mark.parametrize("with_open_id", [False, True])
async def test_lark_history_filters_only_the_current_bot(with_open_id, monkeypatch):
    """定时发现后，不同版本的发送者格式均能区分本机器人、群友和其他机器人。"""
    client = Client.builder().app_id("cli_own").app_secret("test").build()
    host = SimpleNamespace(
        meta=lambda: SimpleNamespace(name="lark", id="feishu"), lark_api=client
    )
    config = ConfigManager({})
    manager = BotManager(config)
    manager.set_context(
        SimpleNamespace(platform_manager=SimpleNamespace(get_insts=lambda: [host]))
    )
    await manager.auto_discover_bot_instances()
    messages = []
    for msg_id, sender_type, sender_id in [
        ("own", "app", "cli_own"),
        ("human", "user", "ou_human"),
        ("other", "app", "cli_other"),
    ]:
        sender = {"id": sender_id, "sender_type": sender_type}
        if with_open_id and sender_type == "app":
            sender["open_bot_id"] = f"ou_{msg_id}"
        messages.append(
            Message(
                {
                    "message_id": msg_id,
                    "msg_type": "text",
                    "sender": sender,
                    "create_time": str(int(time()) * 1000),
                    "body": {"content": '{"text":"群消息"}'},
                }
            )
        )
    monkeypatch.setattr(
        client.im.v1.message,
        "alist",
        AsyncMock(return_value=response(items=messages, has_more=False)),
    )
    monkeypatch.setattr(
        client.im.v1.chat_members,
        "aget",
        AsyncMock(return_value=response(items=[], has_more=False)),
    )
    analyzer = Mock()
    analyzer.analyze_topics = AsyncMock(return_value=(["话题"], None))
    service = AnalysisApplicationService(
        config, manager, Mock(), Mock(), analyzer, Mock(), Mock()
    )
    for enabled, expected in [
        (True, {"human", "other"}),
        (False, {"own", "human", "other"}),
    ]:
        config.ensure_group("basic")["filter_bot_messages"] = enabled
        result = await service.execute_comic_topic_analysis(
            "oc_group", "feishu", days=1
        )
        assert result["success"]
        sent_to_analyzer = analyzer.analyze_topics.await_args.args[0]
        assert {msg.message_id for msg in sent_to_analyzer} == expected


def sdk_adapter(**services):
    return LarkAdapter(
        SimpleNamespace(im=SimpleNamespace(v1=SimpleNamespace(**services)))
    )


@pytest.mark.asyncio
async def test_empty_posts_mentions_and_media_are_counted_at_the_history_boundary():
    rows = [
        ("empty", [[], [{"tag": "hr"}], [{"tag": "text", "text": " "}]]),
        ("media", [[{"tag": "emotion", "emoji_type": "OK"}, {"tag": "media"}]]),
        ("mention", [[{"tag": "at", "user_id": "@_user_5"}], [{"tag": "hr"}]]),
    ]
    items = [
        Message(
            {
                "message_id": mid,
                "msg_type": "post",
                "sender": {"id": "ou_member"},
                "create_time": str(int(time()) * 1000),
                "body": {"content": json.dumps({"content": content})},
            }
        )
        for mid, content in rows
    ]
    adapter = sdk_adapter(
        message=SimpleNamespace(
            alist=AsyncMock(return_value=response(items=items, has_more=False))
        ),
        chat_members=SimpleNamespace(
            aget=AsyncMock(side_effect=httpx.ConnectError("offline"))
        ),
    )
    messages = await adapter.fetch_messages("oc_group")
    assert [m.message_id for m in messages] == ["mention", "media"]
    assert messages[0].text_content == "@_user_5"
    assert [p.type for p in messages[1].contents] == [
        MessageContentType.EMOJI,
        MessageContentType.VIDEO,
    ]
    stats = AnalysisDomainService().analyze_user_activity(messages)["ou_member"]
    assert (stats["emoji_count"], stats["char_count"]) == (1, 0)


@pytest.mark.asyncio
async def test_member_snapshot_retries_partial_pages_then_shares_complete_index(
    monkeypatch,
):
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(
        "src.infrastructure.platform.adapters.lark_adapter.monotonic", clock
    )
    member = SimpleNamespace(member_id="ou_member", name="小林")
    page = lambda token: response(items=[member], has_more=True, page_token=token)
    query = AsyncMock(
        side_effect=[
            page("a"),
            page("b"),
            page("a"),
            httpx.ReadTimeout("offline"),
            response(items=[member], has_more=False),
        ]
    )
    adapter = sdk_adapter(chat_members=SimpleNamespace(aget=query))
    assert (await adapter.get_member_info("oc_group", "ou_member")).nickname == "小林"
    assert await adapter.get_member_info("oc_group", "ou_absent") is None
    assert query.await_count == 3
    clock.return_value += 6
    assert await adapter.get_member_info("oc_group", "ou_member") is None
    clock.return_value += 6
    members = await asyncio.gather(
        *(adapter.get_member_info("oc_group", "ou_member") for _ in range(8))
    )
    assert [m.nickname for m in members] == ["小林"] * 8
    assert await adapter.get_member_info("oc_group", "ou_absent") is None
    assert query.await_count == 5


@pytest.mark.asyncio
async def test_security_limit_uses_partial_member_cache(monkeypatch, caplog):
    """群安全策略返回的部分名单按短缓存处理，并记录原因。"""
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(
        "src.infrastructure.platform.adapters.lark_adapter.monotonic", clock
    )
    member = SimpleNamespace(member_id="ou_visible", name="可见成员")
    hidden = SimpleNamespace(member_id="ou_other", name="另一位成员")
    query = AsyncMock(side_effect=[
        response(items=[member], has_more=False, trigger_security_conf_limit=True),
        response(items=[member, hidden], has_more=False),
    ])
    adapter = sdk_adapter(chat_members=SimpleNamespace(aget=query))

    with caplog.at_level(logging.DEBUG):
        assert [item.user_id for item in await adapter.get_member_list("oc_group")] == [
            "ou_visible"
        ]
        assert await adapter.get_member_info("oc_group", "ou_other") is None
    assert "飞书群成员名单受群安全策略限制" in caplog.text
    assert query.await_count == 1

    clock.return_value += 6
    assert (await adapter.get_member_info("oc_group", "ou_other")).nickname == "另一位成员"
    assert query.await_count == 2


@pytest.mark.asyncio
async def test_history_before_window_and_cyclic_chat_list():
    stamp = int(time()) - 3600
    history = AsyncMock()
    adapter = sdk_adapter(
        message=SimpleNamespace(
            aget=AsyncMock(
                return_value=response(
                    items=[
                        SimpleNamespace(
                            chat_id="oc_group", create_time=str(stamp * 1000)
                        )
                    ]
                )
            ),
            alist=history,
        ),
        chat=SimpleNamespace(
            alist=AsyncMock(
                side_effect=[
                    response(items=[], has_more=True, page_token=token)
                    for token in ("a", "b", "a")
                ]
            ),
            aget=AsyncMock(side_effect=httpx.ReadTimeout("offline")),
        ),
    )
    assert (
        await adapter.fetch_messages("oc_group", since_ts=stamp + 1, before_id="anchor")
        == []
    )
    history.assert_not_awaited()
    with pytest.raises(RuntimeError, match="分页"):
        await adapter.get_group_list()
    assert await adapter.get_group_info("oc_group") is None


@pytest.mark.asyncio
async def test_report_keeps_paragraphs_and_splits_only_at_feishu_byte_limit():
    create = AsyncMock(return_value=response())
    adapter = sdk_adapter(message=SimpleNamespace(acreate=create))
    text = "第一段\\n\\n第二段"
    assert await adapter.send_text_report("oc_group", text)

    def chunks():
        return [
            json.loads(c.args[0].request_body.content)["text"]
            for c in create.await_args_list
        ]

    assert chunks() == [text]
    create.reset_mock()
    large = text + "\\n" + '中😀"\\\\' * 15000
    assert await adapter.send_text_report("oc_group", large)
    assert "".join(chunks()) == large and len(chunks()) > 1
    for call in create.await_args_list:
        body = call.args[0].request_body
        assert (
            len(
                json.dumps(
                    {
                        "receive_id": body.receive_id,
                        "msg_type": body.msg_type,
                        "content": body.content,
                    }
                ).encode()
            )
            < 150_000
        )
    create.side_effect = httpx.ReadTimeout("offline")
    assert not await adapter.send_text_report("oc_group", text)


@pytest.mark.asyncio
async def test_avatar_batch_deduplicates_and_limits_parallel_requests(monkeypatch):
    adapter = sdk_adapter()
    pending = peak = 0

    async def lookup(uid, size):
        nonlocal pending, peak
        pending += 1
        peak = max(peak, pending)
        await asyncio.sleep(0)
        pending -= 1
        return uid

    query = AsyncMock(side_effect=lookup)
    monkeypatch.setattr(adapter, "get_user_avatar_url", query)
    ids = [f"ou_{n}" for n in range(9)] * 2
    assert await adapter.batch_get_avatar_urls(ids) == {uid: uid for uid in ids}
    assert query.await_count == 9 and 1 < peak <= 4


@pytest.mark.asyncio
async def test_reply_mentions_filter_only_commands_for_the_current_bot(monkeypatch):
    client = Client.builder().app_id("cli_own").app_secret("test").build()
    adapter = LarkAdapter(client, {"bot_self_ids": ["configured"]})
    assert set(adapter.bot_self_ids) == {"configured", "cli_own"}
    assert BotManager(Mock()).detect_platform_name(client) == "lark"
    rows = [
        Message(
            {
                "message_id": uid,
                "parent_id": "om_parent",
                "msg_type": "text",
                "sender": {"id": "ou_sender"},
                "create_time": str(int(time()) * 1000),
                "mentions": [{"key": "@_user_1", "id": uid, "name": uid}],
                "body": {"content": '{"text":"@_user_1 /路径"}'},
            }
        )
        for uid in ("ou_bot", "ou_peer")
    ]
    monkeypatch.setattr(
        client.im.v1.message,
        "alist",
        AsyncMock(return_value=response(items=rows, has_more=False)),
    )
    monkeypatch.setattr(
        client.im.v1.chat_members,
        "aget",
        AsyncMock(return_value=response(items=[], has_more=False)),
    )
    info = AsyncMock(
        return_value=SimpleNamespace(
            success=lambda: True,
            raw=SimpleNamespace(content=b'{"bot":{"open_id":"ou_bot"}}'),
        )
    )
    monkeypatch.setattr(client, "arequest", info)
    for _ in range(2):
        messages = await adapter.fetch_messages("oc_group")
        cleaned = MessageCleanerService().clean_messages(
            messages, adapter.bot_self_ids, filter_bot_messages=False
        )
        assert [m.message_id for m in cleaned] == ["ou_peer"]
        row, = extract_analysis_messages(cleaned, use_card=False, bot_self_ids=[])
        assert row["reply_to_id"] == "om_parent"
        assert row["content"] == "@ou_peer /路径"
    info.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["history", "text"])
async def test_permission_denial_reaches_manual_task_failure(caplog, failure):
    """历史拒绝或最终投递失败均记为任务错误，并能找到对应的飞书回执。"""
    from frontend_stop_support import (
        CaptionConfig,
        FastSuccessService,
        HostEvent,
        StubTaskManager,
        make_handler,
    )

    denied = SimpleNamespace(
        success=lambda: False, code=99991672, msg="scope required", data=None
    )
    adapter = sdk_adapter(
        message=SimpleNamespace(
            alist=AsyncMock(return_value=denied),
            acreate=AsyncMock(return_value=denied),
        )
    )
    service = FastSuccessService()

    async def analyze(**_):
        if failure == "history":
            await adapter.fetch_messages("oc_group")
        return {
            "success": True,
            "adapter": adapter,
            "group_id": "oc_group",
            "analysis_result": {},
        }

    service.execute_daily_analysis = analyze
    config = CaptionConfig()
    config.get_output_format = lambda: ["text"]
    handler = make_handler(
        service,
        StubTaskManager(),
        SimpleNamespace(generate_text_report=lambda _: "报告"),
        config,
    )
    event = HostEvent()
    messages = [result.text async for result in handler.handle_daily_analysis(event)]
    reason = "历史读取失败" if failure == "history" else "文本报告投递失败"
    assert reason in messages[-1]
    assert any(
        r.levelno == logging.ERROR and reason in r.getMessage() for r in caplog.records
    )
    assert any(
        "99991672" in r.getMessage() and "scope required" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["file", "upload", "post"])
async def test_manual_image_failure_delivers_plain_report_once(
    tmp_path, monkeypatch, failure
):
    from frontend_stop_support import (
        CaptionConfig,
        HostEvent,
        StubTaskManager,
        make_handler,
    )

    path = tmp_path / "image.png"
    if failure != "file":
        path.write_bytes(b"test")
    monkeypatch.setattr(
        "src.infrastructure.platform.adapters.lark_adapter.Image",
        lambda **_: SimpleNamespace(
            convert_to_file_path=AsyncMock(return_value=str(path))
        ),
    )
    upload = AsyncMock(return_value=response(image_key="key"))
    if failure == "upload":
        upload.side_effect = httpx.ConnectError("offline")
    create = AsyncMock(
        side_effect=[httpx.ReadTimeout("offline"), response()]
        if failure == "post"
        else [response()]
    )
    adapter = sdk_adapter(
        image=SimpleNamespace(acreate=upload), message=SimpleNamespace(acreate=create)
    )
    report = "日报\\n\\n第一节\\n\\n第二节"
    generator = SimpleNamespace(
        generate_image_report=AsyncMock(return_value=(str(path), None)),
        generate_text_report=lambda _: report,
    )
    handler = make_handler(object(), StubTaskManager(), generator, CaptionConfig())
    handler.save_report_to_history = Mock()
    result = {
        "group_id": "oc_group",
        "platform_id": "feishu",
        "analysis_result": {},
        "adapter": adapter,
    }
    async for _ in handler.send_analysis_report(HostEvent(), result):
        pass
    texts = [
        json.loads(c.args[0].request_body.content)["text"]
        for c in create.await_args_list
        if c.args[0].request_body.msg_type == "text"
    ]
    assert texts == [report]
    assert not await adapter.send_file("oc_group", str(tmp_path / "missing"))
