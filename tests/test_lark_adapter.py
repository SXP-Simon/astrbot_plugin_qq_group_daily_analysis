import json
from time import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from lark_oapi.api.im.v1 import Message

from src.application.handlers.comic_command_handler import ComicCommandHandler
from src.application.services.report_query_service import ReportQueryService
from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.platform.adapters.lark_adapter import LarkAdapter
from src.infrastructure.platform.bot_manager import BotManager
from src.shared.trace_context import TraceContext


def response(**data):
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
    http = SimpleNamespace(im=SimpleNamespace())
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
    now = int(time())
    newer = Message(
        {
            "message_id": "om_new",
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
    requests = [call.args[0] for call in history.await_args_list]
    assert requests[0].container_id == "oc_group"
    assert requests[0].start_time == str(now - 60)
    assert requests[1].page_token == "next"
    assert requests[1].page_size == 1


@pytest.mark.asyncio
async def test_reports_feishu_history_denial():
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
    send = AsyncMock(return_value=response(message_id="om_report"))
    upload = AsyncMock(return_value=response(file_key="file_report"))
    upload_image = AsyncMock(return_value=response(image_key="img_report"))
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
    assert json.loads(requests[1].request_body.content) == {"file_key": "file_report"}
    assert json.loads(requests[2].request_body.content) == {"image_key": "img_report"}

    send.return_value = SimpleNamespace(success=lambda: False, code=1, msg="denied")
    assert not await adapter.send_text("oc_group", "报告")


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
        assert request.request_body.image.read() == image_bytes
        return response(image_key="img_comic")

    send = AsyncMock(return_value=response(message_id="om_comic"))
    client = SimpleNamespace(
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
        )
    )
    manager = BotManager(Mock())
    event = SimpleNamespace(
        bot=client,
        platform_meta=SimpleNamespace(name="lark", id=platform),
        get_group_id=lambda: group,
        get_platform_id=lambda: platform,
        get_self_id=lambda: "ou_bot",
        should_call_llm=Mock(),
        plain_result=str,
        unified_msg_origin=f"{platform}:GroupMessage:ou_alice%{group}",
    )

    async def topics(group_id, platform_id, days):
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
    assert history.await_args.args[0].container_id == group
    send.assert_awaited_once()
    request = send.await_args.args[0]
    assert request.request_body.receive_id == group
    assert request.request_body.msg_type == "image"
    assert json.loads(request.request_body.content) == {"image_key": "img_comic"}
