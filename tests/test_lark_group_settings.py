"""飞书不同管理员和机器人实例的群名单设置。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.application.handlers.settings_command_handler import SettingsCommandHandler
from src.infrastructure.config.config_manager import ConfigManager


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,add,remove",
    [
        ("whitelist", "_handle_settings_enable", "_handle_settings_disable"),
        ("blacklist", "_handle_settings_disable", "_handle_settings_enable"),
    ],
)
async def test_group_settings_apply_across_admins_but_not_bots(mode, add, remove):
    config = ConfigManager({"basic": {"group_list_mode": mode}})
    config.save_config = Mock()
    handler = SettingsCommandHandler(config, None, None, None)
    handler.refresh_incremental_target_states = AsyncMock()

    def event(user):
        return SimpleNamespace(
            unified_msg_origin=f"one:GroupMessage:{user}%oc_group",
            plain_result=lambda text: text,
        )

    async def run(action, user):
        return [msg async for msg in getattr(handler, action)(event(user), "oc_group")]

    await run(add, "ou_alice")
    assert config.get_group_list() == ["one:GroupMessage:oc_group"]
    config.set_group_list(
        config.get_group_list()
        + ["one:GroupMessage:ou_old%oc_group", "oc_group", "two:GroupMessage:oc_group"]
    )
    await run(remove, "ou_bob")
    assert config.get_group_list() == ["two:GroupMessage:oc_group"]
    await run(remove, "ou_bob")
    assert handler.refresh_incremental_target_states.await_count == 2
