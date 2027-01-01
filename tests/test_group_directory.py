"""群目录的会话隔离、授权与 QQ 接收设置。"""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import pytest

from src.infrastructure.platform.adapters.qq_official_adapter import QQOfficialAdapter
from src.infrastructure.webui.routes import group_directory_routes as directory


@pytest.mark.asyncio
async def test_qq_state_is_explicit_and_unknown_is_not_all():
    query = AsyncMock(return_value={"data": {"recv_msg_setting": "only_mention"}})
    adapter = QQOfficialAdapter(NS(platform=None, groups=NS(bot_state=query)))
    assert await adapter.get_group_receive_setting("gid") == "only_mention"
    query.assert_awaited_once_with(group_openid="gid")
    for setting in ("all", "mention_and_context"):
        query.return_value = {"recv_msg_setting": setting}
        assert await adapter.get_group_receive_setting("gid") == setting

    # QQ 的 bot_state 约定字符串枚举，主动发消息的权限也不能说明接收范围。
    for value in (None, 0, 1, 2, True, "1", "future_mode"):
        query.return_value = {"allow_proactive_msg": True, "recv_msg_setting": value}
        with pytest.raises(RuntimeError):
            await adapter.get_group_receive_setting("gid")

    query.return_value = {"allow_proactive_msg": True}
    with pytest.raises(RuntimeError):
        await adapter.get_group_receive_setting("gid")

    class SequenceNumberError(RuntimeError):
        """旧版 botpy 用此类型表示 HTTP 429，没有 status 属性。"""

    query.side_effect = SequenceNumberError("rate limit")
    assert await adapter.check_group_access("gid") == "rate_limited"


@pytest.mark.asyncio
async def test_manual_entry_never_becomes_a_discovery_or_schedule():
    kv = {}
    plugin = NS(
        get_kv_data=AsyncMock(side_effect=kv.get),
        put_kv_data=AsyncMock(side_effect=kv.__setitem__),
    )
    qq = QQOfficialAdapter(
        NS(
            platform=None,
            groups=NS(
                bot_state=AsyncMock(return_value={"recv_msg_setting": "all"}),
                get=AsyncMock(return_value={}),
            ),
        )
    )
    qq.get_directory_groups = AsyncMock(return_value=[])
    other = NS(
        check_group_access=AsyncMock(return_value="privacy_on"),
        get_platform_name=lambda: "telegram",
        get_directory_groups=AsyncMock(return_value=["shared"]),
    )
    manager = NS(
        plugin_instance=plugin,
        get_all_adapters=lambda: {"qq": qq, "tg": other},
        is_plugin_enabled=lambda *a, **kw: True,
    )
    service = NS(
        bot_manager=manager,
        is_target_allowed=lambda gid, pid: gid != "blocked",
        config_manager=NS(should_save_group_history=lambda *a: True),
    )
    store = NS(
        get_distinct_groups=lambda **kw: [
            {"group_id": "shared", "group_name": "技术群", "platform": "tg"}
        ]
    )
    history = AsyncMock(return_value=[NS(created_at=datetime.now(UTC))] * 201)
    plans = NS(
        loaded=True,
        load_error=None,
        resolve=lambda *a, **kw: NS(
            allowed=True, auto=True, paused=False, times=["20:00"], volume=False
        ),
    )
    routes = directory.GroupDirectoryRoutes(
        NS(plans=plans),
        NS(message_history_manager=NS(get=history)),
        NS(analysis_service=service, trace_store=store),
    )

    async def run(action, platform="qq", gid="shared"):
        with patch.object(directory, "request") as req:
            req.json = AsyncMock(
                return_value={"action": action, "platform": platform, "group_id": gid}
            )
            return await routes.manage()

    assert (await run("register", gid="12345678"))["status_code"] == 400
    assert (await run("register", gid="blocked"))["status_code"] == 403
    assert (await run("register", "tg"))["status_code"] == 400
    assert (await run("check", "tg", "unseen"))["status_code"] == 400
    assert (await run("check", "tg", "blocked"))["status_code"] == 403
    other.check_group_access.assert_not_awaited()
    assert (await run("check", "tg"))["data"]["data"]["setting"] == "privacy_on"
    assert (await run("check"))["status_code"] == 400
    assert (await run("register"))["status_code"] == 200
    assert (await run("check"))["data"]["data"]["setting"] == "all"
    manual, discovered = (await routes.list_groups())["data"]["data"]["groups"]
    assert manual["manual"] and not manual["discovered"] and not manual["auto"]
    assert manual["today"] is None and manual["group_name"] == "shared"
    assert (
        discovered["today"] == 201
        and discovered["auto"]
        and discovered["group_name"] == "技术群"
    )
    history.assert_awaited_once()
    manager.is_plugin_enabled = lambda *a, **kw: False
    service.is_target_allowed = lambda *a: False
    disabled = (await routes.list_groups())["data"]["data"]["groups"]
    assert len(disabled) == 2
    for row in disabled:
        assert row["plugin_enabled"] is False and not row["allowed"]
        assert row["auto"] is False and not row["saving"]
        assert row["group_name"] == row["group_id"]
        assert row["today"] is None and row["last_at"] is None
    history.assert_awaited_once()
    other.check_group_access.reset_mock()
    assert (await run("check", "tg"))["status_code"] == 403
    other.check_group_access.assert_not_awaited()
    assert (await run("register"))["status_code"] == 403
    assert (await run("remove"))["status_code"] == 200
    manager.is_plugin_enabled = lambda *a, **kw: True
    service.is_target_allowed = lambda *a: True
    history.side_effect = TimeoutError
    data = (await routes.list_groups())["data"]["data"]
    assert data["warnings"] and len(data["groups"]) == 1
    assert data["groups"][0]["today"] is None


@pytest.mark.asyncio
async def test_compact_directory_checks_access_again_and_isolates_retry():
    tg = NS(
        get_platform_name=lambda: "telegram",
        get_directory_groups=AsyncMock(return_value=["-1#7", "-2"]),
    )
    ob = NS(
        get_platform_name=lambda: "onebot",
        get_directory_groups=AsyncMock(side_effect=TimeoutError),
    )
    manager = NS(
        get_all_adapters=lambda: {"tg": tg, "ob": ob},
        is_plugin_enabled=lambda *a, **kw: True,
    )
    service = NS(
        bot_manager=manager,
        is_target_allowed=lambda *a: True,
        config_manager=NS(should_save_group_history=lambda *a: True),
    )
    history = AsyncMock(side_effect=TimeoutError)
    routes = directory.GroupDirectoryRoutes(
        None,
        NS(message_history_manager=NS(get=history)),
        NS(
            analysis_service=service,
            trace_store=NS(get_distinct_groups=lambda **kw: []),
        ),
    )
    with patch.object(directory, "request") as req:
        req.query = {"view": "compact"}
        data = (await routes.list_groups())["data"]["data"]
        assert data["issues"][0]["code"] == "timeout"
        assert all(row["history_status"] == "pending" for row in data["groups"])
        history.assert_not_awaited()
        req.query["platform"] = "ob"
        ob.get_directory_groups.side_effect = None
        ob.get_directory_groups.return_value = ["-1#7"]
        assert not (await routes.list_groups())["data"]["data"]["issues"]
        tg.get_directory_groups.assert_awaited_once()
        service.is_target_allowed = lambda gid, pid: gid != "-2"
        targets = [
            {"platform": pid, "group_id": gid}
            for pid, gid in (
                ("tg", "-1#7"),
                ("tg", "-2"),
                ("ob", "-1#7"),
                ("tg", "unseen"),
            )
        ]
        req.json = AsyncMock(return_value={"targets": targets})
        rows = (await routes.history())["data"]["data"]["groups"]
        assert [r["history_status"] for r in rows] == [
            "timeout",
            "unavailable",
            "unavailable",
            "unavailable",
        ]
        history.assert_awaited_once_with(
            platform_id="tg", user_id="-1#7", page=1, page_size=201
        )
        # 两个会话都先通过校验。第一个正在读取、第二个仍在排队时停用插件。
        started = asyncio.Event()
        resume = asyncio.Event()

        async def read_history(**kwargs):
            started.set()
            await resume.wait()
            return [NS(created_at=datetime.now(UTC))]

        routes._reads = asyncio.Semaphore(1)
        history.reset_mock()
        history.side_effect = read_history
        service.is_target_allowed = lambda *a: True
        req.json.return_value = {"targets": targets[:2]}
        task = asyncio.create_task(routes.history())
        await asyncio.wait_for(started.wait(), timeout=2)
        service.is_target_allowed = lambda *a: False
        resume.set()
        denied = (await task)["data"]["data"]["groups"]
        assert history.await_count == 1
        assert all(row["history_status"] == "unavailable" for row in denied)
        assert all(row["today"] is None and row["last_at"] is None for row in denied)

        req.json.return_value = {"targets": targets * 2}
        assert (await routes.history())["status_code"] == 400


@pytest.mark.asyncio
async def test_remote_channels_do_not_read_or_count_local_history():
    from src.infrastructure.platform.adapters.discord_adapter import DiscordAdapter

    adapter = DiscordAdapter(NS())
    history = AsyncMock()
    manager = NS(
        get_all_adapters=lambda: {"dc": adapter},
        is_plugin_enabled=lambda *a, **kw: True,
    )
    routes = directory.GroupDirectoryRoutes(
        None,
        NS(message_history_manager=NS(get=history)),
        NS(
            analysis_service=NS(bot_manager=manager, is_target_allowed=lambda *a: True),
            trace_store=NS(get_distinct_groups=lambda **kw: []),
        ),
    )
    with patch.object(
        adapter, "get_directory_groups", AsyncMock(return_value=["channel"])
    ):
        data = (await routes.list_groups())["data"]["data"]
    assert data["groups"][0]["platform_type"] == "discord"
    assert data["groups"][0]["today"] is None and not data["warnings"]
    history.assert_not_awaited()


@pytest.mark.asyncio
async def test_telegram_directory_reports_corrupt_registry_without_losing_scheduler_fallback():
    from src.infrastructure.persistence.platform_group_registry import (
        PlatformGroupRegistry,
    )
    from src.infrastructure.platform.adapters.telegram_adapter import TelegramAdapter

    kv = {}
    registry = PlatformGroupRegistry(NS(get_kv_data=AsyncMock(side_effect=kv.get)))
    adapter = TelegramAdapter(
        NS(),
        {"platform_id": "tg", "plugin_instance": NS(platform_group_registry=registry)},
    )
    manager = NS(
        get_all_adapters=lambda: {"tg": adapter},
        is_plugin_enabled=lambda *a, **kw: True,
    )
    service = NS(
        bot_manager=manager,
        is_target_allowed=lambda *a: True,
        config_manager=NS(should_save_group_history=lambda *a: True),
    )
    routes = directory.GroupDirectoryRoutes(
        None,
        NS(message_history_manager=NS(get=AsyncMock(return_value=[]))),
        NS(
            analysis_service=service,
            trace_store=NS(get_distinct_groups=lambda **kw: []),
        ),
    )
    assert await adapter.get_directory_groups() == []
    kv["telegram_seen_groups_v1"] = {"platforms": {"tg": {"-100#42": {}}}}
    kv["platform_seen_groups_v1"] = {"platforms": {"other": [], "tg": {"-200": {}}}}
    assert sorted(await adapter.get_directory_groups()) == ["-100#42", "-200"]
    for broken in ([], {}, {"platforms": []}, {"platforms": {"tg": None}}):
        kv["platform_seen_groups_v1"] = broken
        result = (await routes.list_groups())["data"]["data"]
        assert result["failed_platforms"] == ["tg"] and result["warnings"]
        assert await adapter.get_group_list() == ["-100#42"]
    kv.clear()
    kv["telegram_seen_groups_v1"] = {"platforms": "invalid"}
    with pytest.raises(ValueError):
        await adapter.get_directory_groups()


@pytest.mark.asyncio
async def test_directory_distinguishes_empty_group_list_from_adapter_failure():
    from src.infrastructure.platform.adapters.onebot_adapter import OneBotAdapter

    query = AsyncMock(return_value={"data": {"group_list": []}})
    adapter = OneBotAdapter(NS(call_action=query))
    manager = NS(get_all_adapters=lambda: {"ob": adapter})
    routes = directory.GroupDirectoryRoutes(
        None,
        NS(),
        NS(
            analysis_service=NS(bot_manager=manager),
            trace_store=NS(get_distinct_groups=lambda **kw: []),
        ),
    )
    assert not (await routes.list_groups())["data"]["data"]["warnings"]
    query.return_value = {"status": "failed", "data": []}
    assert (await routes.list_groups())["data"]["data"]["failed_platforms"] == ["ob"]
    query.side_effect = TimeoutError
    assert "超时" in (await routes.list_groups())["data"]["data"]["warnings"][0]
    assert await adapter.get_group_list() == []


@pytest.mark.asyncio
async def test_history_probe_requires_actual_records_and_never_returns_content():
    from src.infrastructure.platform.adapters.onebot_adapter import OneBotAdapter
    from src.infrastructure.platform.adapters.satori_adapter import SatoriAdapter
    from src.infrastructure.platform.adapters.lark_adapter import LarkAdapter

    query = AsyncMock(return_value={"messages": []})
    one = OneBotAdapter(NS(call_action=query))
    one._driver_detected = True
    assert await one.check_group_access("123") == "history_empty"
    query.return_value = {"messages": [{"message_id": 1, "message": "私密内容"}]}
    assert await one.check_group_access("123") == "history_available"
    query.return_value = {"status": "failed", "messages": []}
    assert await one.check_group_access("123") == "unknown"
    satori = SatoriAdapter(NS())
    assert await satori.check_group_access("channel") == "unsupported"
    satori.bot.send_http_request = AsyncMock(
        return_value={"data": [{"id": "a", "content": "私密内容"}]}
    )
    assert await satori.check_group_access("channel") == "history_available"
    history = AsyncMock(return_value=NS(code=99991672))
    lark = LarkAdapter(NS(im=NS(v1=NS(message=NS(alist=history)))))
    assert await lark.check_group_access("oc_test") == "denied"


@pytest.mark.asyncio
async def test_membership_and_channel_checks_do_not_claim_delivery():
    from src.infrastructure.platform.adapters.discord_adapter import DiscordAdapter
    from src.infrastructure.platform.adapters.telegram_adapter import TelegramAdapter

    tg = TelegramAdapter(NS())
    tg._cached_client = NS(
        get_me=AsyncMock(return_value=NS(id=1)),
        get_chat_member=AsyncMock(return_value=NS(status="member")),
    )
    assert await tg.check_group_access("-10") == "unknown"
    tg._cached_client.get_me.return_value.can_read_all_group_messages = False
    assert await tg.check_group_access("-10") == "privacy_on"
    tg._cached_client.get_chat_member.return_value.status = "administrator"
    assert await tg.check_group_access("-10#42") == "administrator"
    tg._cached_client.get_chat_member.assert_awaited_with(chat_id=-10, user_id=1)
    permission = NS(view_channel=True, read_message_history=False)
    channel = NS(guild=NS(me=NS()), permissions_for=lambda _: permission)
    dc = DiscordAdapter(NS(get_channel=lambda _: channel, user=None))
    assert await dc.check_group_access("55") == "denied"
    permission.read_message_history = True
    assert await dc.check_group_access("55") == "channel_allowed"


@pytest.mark.asyncio
async def test_discord_directory_waits_for_client_cache_and_supports_legacy_client():
    from src.infrastructure.platform.adapters import discord_adapter

    guild = NS(text_channels=[NS(id=1001), NS(id=1002)])
    client = NS(user=None, guilds=[guild], is_ready=lambda: False)
    adapter = discord_adapter.DiscordAdapter(client)
    with patch.object(discord_adapter, "discord", NS()):
        with pytest.raises(RuntimeError, match="首次连接"):
            await adapter.get_directory_groups()
        del client.is_ready
        assert await adapter.get_directory_groups() == ["1001", "1002"]


@pytest.mark.asyncio
async def test_legacy_quart_request_is_scoped_and_never_overrides_native_proxy():
    from src.infrastructure.webui import web_compat

    quart = pytest.importorskip("quart")
    app = quart.Quart(__name__)
    payload = {"platform": "tg", "group_id": "-100#42", "action": "check"}
    async with app.test_request_context(
        "/?qq_platform_id=bot",
        method="POST",
        json=payload,
        headers={"Accept-Encoding": "gzip"},
    ):
        with patch.object(web_compat, "_real_request", None):
            assert web_compat.request.query["qq_platform_id"] == "bot"
            assert await web_compat.request.json() == payload
            large = {"text": "x" * 70000}
            with patch.object(web_compat, "_real_json_response", None):
                response = await app.make_response(
                    web_compat.json_response(large, compress=True)
                )
                assert (await response.get_json())["data"] == large
        with patch.object(
            web_compat, "_real_request", NS(query={"qq_platform_id": "native"})
        ):
            assert web_compat.request.query["qq_platform_id"] == "native"
    with patch.object(web_compat, "_real_request", None):
        assert web_compat.request.query == {}
