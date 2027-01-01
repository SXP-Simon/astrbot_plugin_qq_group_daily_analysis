"""群目录的会话隔离、授权与 QQ 接收设置。"""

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
    query.return_value = {"allow_proactive_msg": True}
    with pytest.raises(RuntimeError):
        await adapter.get_group_receive_setting("gid")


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
    other = NS(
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
    assert (await run("remove"))["status_code"] == 200
    history.side_effect = TimeoutError
    data = (await routes.list_groups())["data"]["data"]
    assert data["warnings"] and len(data["groups"]) == 1
    assert data["groups"][0]["today"] is None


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
