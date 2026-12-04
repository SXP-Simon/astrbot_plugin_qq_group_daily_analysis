"""Tests for strict multi-platform adapter matching and scheduler isolation."""

from __future__ import annotations

import importlib
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.infrastructure.platform.adapters.onebot_adapter import OneBotAdapter
from src.infrastructure.platform.bot_manager import BotManager
from src.infrastructure.platform.factory import PlatformAdapterFactory
from src.infrastructure.scheduler.auto_scheduler import AutoScheduler


class FakeConfigManager:
    """Mock ConfigManager for testing scheduler and bot manager."""

    def __init__(self, whitelist: list[str] | None = None) -> None:
        self.whitelist = whitelist or ["*"]

    def get_filter_bot_messages(self) -> bool:
        return False

    def get_bot_self_ids(self) -> list[str]:
        return ["12345678"]

    def is_auto_analysis_enabled(self) -> bool:
        return True

    def is_scheduled_group_allowed(self, umo: str) -> bool:
        if "*" in self.whitelist:
            return True
        parts = umo.split(":")
        group_id = parts[-1] if len(parts) >= 3 else umo
        return umo in self.whitelist or group_id in self.whitelist

    def is_incremental_group_allowed(self, umo: str) -> bool:
        return False

    def get_incremental_enabled(self) -> bool:
        return False

    def get_max_concurrent_tasks(self) -> int:
        return 2

    def get_stagger_seconds(self) -> int:
        return 0

    def get_llm_max_concurrent(self) -> int:
        return 1

    def get_analysis_days(self) -> int:
        return 1


class FakePlatformMetadata:
    def __init__(self, platform_id: str, platform_type: str) -> None:
        self.id = platform_id
        self.type = platform_type
        self.name = platform_type


class FakePlatform:
    def __init__(self, platform_id: str, platform_type: str, client: Any) -> None:
        self.metadata = FakePlatformMetadata(platform_id, platform_type)
        self.client = client
        self.config = {"plugin_set": ["*"]}

    def get_client(self) -> Any:
        return self.client


def test_get_adapter_exact_and_case_insensitive_match():
    """Verify get_adapter precisely matches registered platform instance IDs."""
    config_mgr = FakeConfigManager()
    bot_mgr = BotManager(config_mgr)

    mock_onebot_client = MagicMock()
    mock_onebot_client.call_action = AsyncMock()
    bot_mgr.set_bot_instance(
        mock_onebot_client, platform_id="onebot_main", platform_name="aiocqhttp"
    )

    # 1. Exact match
    adapter = bot_mgr.get_adapter("onebot_main")
    assert adapter is not None
    assert isinstance(adapter, OneBotAdapter)
    assert bot_mgr.get_adapter_platform_id(adapter) == "onebot_main"

    # 2. Case-insensitive and trimmed whitespace match
    adapter_ci = bot_mgr.get_adapter("  ONEBOT_MAIN  ")
    assert adapter_ci is adapter

    # 3. Supports platform ID named 'default'
    bot_mgr.set_bot_instance(
        mock_onebot_client, platform_id="default", platform_name="aiocqhttp"
    )
    adapter_default = bot_mgr.get_adapter("default")
    assert adapter_default is not None
    assert bot_mgr.get_adapter_platform_id(adapter_default) == "default"


def test_get_adapter_protocol_type_match():
    """Verify get_adapter matches registered adapters by supported protocol type name."""
    config_mgr = FakeConfigManager()
    bot_mgr = BotManager(config_mgr)

    mock_onebot_client = MagicMock()
    mock_onebot_client.call_action = AsyncMock()
    bot_mgr.set_bot_instance(
        mock_onebot_client, platform_id="custom_qq_bot", platform_name="aiocqhttp"
    )

    # Matches by standard protocol names
    adapter_aiocq = bot_mgr.get_adapter("aiocqhttp")
    assert adapter_aiocq is not None
    assert isinstance(adapter_aiocq, OneBotAdapter)

    adapter_onebot = bot_mgr.get_adapter("onebot")
    assert adapter_onebot is adapter_aiocq


def test_get_adapter_rejects_unsupported_and_unknown_platforms():
    """Verify get_adapter strictly returns None for unsupported/unknown platforms without falling back."""
    config_mgr = FakeConfigManager()
    bot_mgr = BotManager(config_mgr)

    mock_onebot_client = MagicMock()
    mock_onebot_client.call_action = AsyncMock()
    bot_mgr.set_bot_instance(
        mock_onebot_client, platform_id="onebot_main", platform_name="aiocqhttp"
    )

    # Single OneBot adapter is active; querying other platforms MUST return None
    assert bot_mgr.get_adapter("lark-main") is None
    assert bot_mgr.get_adapter("lark") is None
    assert bot_mgr.get_adapter("feishu") is None
    assert bot_mgr.get_adapter("webchat") is None
    assert bot_mgr.get_adapter("slack") is None
    assert bot_mgr.get_adapter("non_existent_platform_id") is None


def test_get_adapter_rejects_empty_and_wildcard_placeholders():
    """Verify get_adapter strictly rejects empty or wildcard IDs (precise matching rule)."""
    config_mgr = FakeConfigManager()
    bot_mgr = BotManager(config_mgr)

    mock_onebot_client = MagicMock()
    mock_onebot_client.call_action = AsyncMock()
    bot_mgr.set_bot_instance(
        mock_onebot_client, platform_id="onebot_main", platform_name="aiocqhttp"
    )

    assert bot_mgr.get_adapter(None) is None
    assert bot_mgr.get_adapter("") is None
    assert bot_mgr.get_adapter("   ") is None
    assert bot_mgr.get_adapter("none") is None
    assert bot_mgr.get_adapter("null") is None
    assert bot_mgr.get_adapter("unknown_platform_id") is None


@pytest.mark.asyncio
async def test_auto_scheduler_multi_platform_scanning_isolation():
    """Verify AutoScheduler scans only supported platforms and prevents duplicate targets (#223)."""
    config_mgr = FakeConfigManager(whitelist=["10001", "10002", "10003"])
    bot_mgr = BotManager(config_mgr)

    # 1. Simulate AstrBot with OneBot and an unsupported WebChat platform.
    onebot_client = MagicMock()
    onebot_client.call_action = AsyncMock()
    webchat_client = object()

    onebot_platform = FakePlatform("onebot_main", "aiocqhttp", onebot_client)
    webchat_platform = FakePlatform("webchat_main", "webchat", webchat_client)

    fake_context = MagicMock()
    fake_context.platform_manager = MagicMock()
    fake_context.platform_manager.get_insts.return_value = [
        onebot_platform,
        webchat_platform,
    ]

    bot_mgr.set_context(fake_context)
    await bot_mgr.auto_discover_bot_instances()

    # Verify adapter creation status
    assert "onebot_main" in bot_mgr._adapters
    assert "webchat_main" not in bot_mgr._adapters

    # Mock OneBotAdapter get_group_list
    onebot_adapter = bot_mgr.get_adapter("onebot_main")
    assert onebot_adapter is not None
    onebot_adapter.get_group_list = AsyncMock(
        return_value=["10001", "10002", "10003", "10004"]
    )

    # 2. Instantiate AutoScheduler and scan groups
    scheduler = AutoScheduler(
        config_manager=config_mgr,
        analysis_service=MagicMock(),
        bot_manager=bot_mgr,
    )

    all_groups = await scheduler._get_all_groups()

    # Verify that only OneBot groups are present
    assert len(all_groups) == 4
    for pid, gid in all_groups:
        assert pid == "onebot_main"

    # 3. Resolve scheduled targets
    scheduled_targets = await scheduler._get_scheduled_targets()

    # Only 3 groups match the whitelist (10001, 10002, 10003), each should appear exactly once
    assert len(scheduled_targets) == 3
    target_groups = [t[0] for t in scheduled_targets]
    target_platforms = [t[1] for t in scheduled_targets]

    assert sorted(target_groups) == ["10001", "10002", "10003"]
    assert set(target_platforms) == {"onebot_main"}


@pytest.mark.asyncio
async def test_get_platform_id_for_group_validates_adapter_presence():
    """Verify get_platform_id_for_group precisely validates group existence via adapter."""
    config_mgr = FakeConfigManager()
    bot_mgr = BotManager(config_mgr)

    onebot_client = MagicMock()
    onebot_client.call_action = AsyncMock()
    bot_mgr.set_bot_instance(
        onebot_client, platform_id="onebot_main", platform_name="aiocqhttp"
    )

    adapter = bot_mgr.get_adapter("onebot_main")
    assert adapter is not None

    async def fake_get_group_info(group_id: str):
        if group_id == "valid_group":
            info = MagicMock()
            info.group_name = "Valid Group"
            return info
        return None

    adapter.get_group_info = AsyncMock(side_effect=fake_get_group_info)

    scheduler = AutoScheduler(
        config_manager=config_mgr,
        analysis_service=MagicMock(),
        bot_manager=bot_mgr,
    )

    # Valid group returns the verified platform ID
    pid = await scheduler.get_platform_id_for_group("valid_group")
    assert pid == "onebot_main"

    # Non-existent group returns None (no blind return of the 0th platform)
    unknown_pid = await scheduler.get_platform_id_for_group("non_existent_group")
    assert unknown_pid is None


@pytest.mark.asyncio
async def test_multiple_supported_platforms_scanning_and_routing():
    """Verify multiple supported platforms (e.g. 2 OneBot accounts) scan and route independently."""
    config_mgr = FakeConfigManager(whitelist=["*"])
    bot_mgr = BotManager(config_mgr)

    bot1_client = MagicMock()
    bot1_client.call_action = AsyncMock()
    bot2_client = MagicMock()
    bot2_client.call_action = AsyncMock()

    bot1_platform = FakePlatform("onebot_account_1", "aiocqhttp", bot1_client)
    bot2_platform = FakePlatform("onebot_account_2", "aiocqhttp", bot2_client)

    fake_context = MagicMock()
    fake_context.platform_manager = MagicMock()
    fake_context.platform_manager.get_insts.return_value = [
        bot1_platform,
        bot2_platform,
    ]

    bot_mgr.set_context(fake_context)
    await bot_mgr.auto_discover_bot_instances()

    adapter1 = bot_mgr.get_adapter("onebot_account_1")
    adapter2 = bot_mgr.get_adapter("onebot_account_2")

    assert adapter1 is not None
    assert adapter2 is not None
    assert adapter1 is not adapter2

    adapter1.get_group_list = AsyncMock(return_value=["101", "102"])
    adapter2.get_group_list = AsyncMock(return_value=["201", "202"])

    scheduler = AutoScheduler(
        config_manager=config_mgr,
        analysis_service=MagicMock(),
        bot_manager=bot_mgr,
    )

    all_groups = await scheduler._get_all_groups()
    assert len(all_groups) == 4
    assert ("onebot_account_1", "101") in all_groups
    assert ("onebot_account_1", "102") in all_groups
    assert ("onebot_account_2", "201") in all_groups
    assert ("onebot_account_2", "202") in all_groups


@pytest.mark.asyncio
async def test_onebot_and_lark_scanning_and_routing():
    """验证 OneBot 与飞书分别发现群聊，并由对应实例投递。"""
    config_mgr = FakeConfigManager(whitelist=["*"])
    bot_mgr = BotManager(config_mgr)

    bot1_client = MagicMock()
    bot1_client.call_action = AsyncMock()
    from lark_oapi import Client

    bot2_client = MagicMock(spec=Client)

    bot1_platform = FakePlatform("onebot_account_1", "aiocqhttp", bot1_client)
    bot2_platform = FakePlatform("lark_main", "lark", bot2_client)
    bot2_platform.lark_api = bot2_client

    fake_context = MagicMock()
    fake_context.platform_manager = MagicMock()
    fake_context.platform_manager.get_insts.return_value = [
        bot1_platform,
        bot2_platform,
    ]

    bot_mgr.set_context(fake_context)
    await bot_mgr.auto_discover_bot_instances()

    adapter1 = bot_mgr.get_adapter("onebot_account_1")
    adapter2 = bot_mgr.get_adapter("lark_main")

    assert adapter1 is not None
    assert adapter2 is not None
    assert adapter1 is not adapter2

    adapter1.get_group_list = AsyncMock(return_value=["101", "102"])
    adapter2.get_group_list = AsyncMock(return_value=["oc_group_1", "oc_group_2"])

    scheduler = AutoScheduler(
        config_manager=config_mgr,
        analysis_service=MagicMock(),
        bot_manager=bot_mgr,
    )

    all_groups = await scheduler._get_all_groups()
    assert len(all_groups) == 4
    assert ("onebot_account_1", "101") in all_groups
    assert ("onebot_account_1", "102") in all_groups
    assert ("lark_main", "oc_group_1") in all_groups
    assert ("lark_main", "oc_group_2") in all_groups


@pytest.mark.asyncio
async def test_missing_lark_sdk_does_not_interrupt_other_platform_discovery(monkeypatch):
    """飞书适配器加载失败时仍发现并使用后续平台，手动事件也会安全返回。"""
    manager = BotManager(FakeConfigManager())
    mock_client = MagicMock()
    lark = FakePlatform("feishu", "lark", mock_client)
    onebot = FakePlatform("qq", "aiocqhttp", MagicMock())
    context = MagicMock()
    context.platform_manager.get_insts.return_value = [lark, onebot]
    manager.set_context(context)
    real_import = importlib.import_module

    def import_module(name, package=None):
        if name == ".adapters.lark_adapter":
            raise ImportError("lark_oapi unavailable")
        return real_import(name, package)

    monkeypatch.delitem(PlatformAdapterFactory._adapters, "lark", raising=False)
    monkeypatch.setattr(importlib, "import_module", import_module)

    discovered = await manager.auto_discover_bot_instances()
    assert discovered["feishu"] is lark
    assert manager.get_adapter("feishu") is None
    assert isinstance(manager.get_adapter("qq"), OneBotAdapter)
    event = SimpleNamespace(platform_meta=lark.metadata, bot=mock_client)
    assert manager.update_from_event(event) is False


@pytest.mark.asyncio
async def test_analysis_service_rejects_unmatched_platform():
    """Verify AnalysisApplicationService raises ValueError when an unconfigured platform_id is passed."""
    from src.application.services.analysis_application_service import (
        AnalysisApplicationService,
    )

    config_mgr = FakeConfigManager()
    bot_mgr = BotManager(config_mgr)

    onebot_client = MagicMock()
    onebot_client.call_action = AsyncMock()
    bot_mgr.set_bot_instance(
        onebot_client, platform_id="onebot_main", platform_name="aiocqhttp"
    )

    service = AnalysisApplicationService(
        config_manager=config_mgr,
        bot_manager=bot_mgr,
        history_manager=MagicMock(),
        report_generator=None,
        llm_analyzer=MagicMock(),
        statistics_service=MagicMock(),
        analysis_domain_service=MagicMock(),
    )

    with pytest.raises(ValueError, match="未找到平台 lark_main 的适配器"):
        await service.execute_daily_analysis("10001", platform_id="lark_main")


def test_platform_adapter_time_window_calculation_boundaries():
    """Verify PlatformAdapter base calculation methods enforce strict [now - days, now] bounds."""
    from datetime import datetime, timezone
    from src.infrastructure.platform.base import PlatformAdapter

    base_now = datetime(2026, 9, 23, 12, 0, 0, tzinfo=timezone.utc)
    base_ts = int(base_now.timestamp())
    one_day_ago_ts = base_ts - 86400
    three_days_ago_ts = base_ts - 86400 * 3
    six_hours_ago_ts = base_ts - 3600 * 6

    # 1. No since_ts: returns exactly 1 day ago
    assert (
        PlatformAdapter.calculate_effective_start_timestamp(
            days=1, since_ts=None, now=base_now
        )
        == one_day_ago_ts
    )

    # 2. since_ts is 0 or negative: ignored, returns 1 day ago
    assert (
        PlatformAdapter.calculate_effective_start_timestamp(
            days=1, since_ts=0, now=base_now
        )
        == one_day_ago_ts
    )
    assert (
        PlatformAdapter.calculate_effective_start_timestamp(
            days=1, since_ts=-100, now=base_now
        )
        == one_day_ago_ts
    )

    # 3. since_ts is 3 days ago (stale cursor): clamped to 1 day ago
    assert (
        PlatformAdapter.calculate_effective_start_timestamp(
            days=1, since_ts=three_days_ago_ts, now=base_now
        )
        == one_day_ago_ts
    )

    # 4. since_ts is 6 hours ago (fresh cursor): respected
    assert (
        PlatformAdapter.calculate_effective_start_timestamp(
            days=1, since_ts=six_hours_ago_ts, now=base_now
        )
        == six_hours_ago_ts
    )

    # 5. Multi-day window (days=3): stale cursor of 3 days ago is respected
    assert (
        PlatformAdapter.calculate_effective_start_timestamp(
            days=3, since_ts=three_days_ago_ts, now=base_now
        )
        == three_days_ago_ts
    )

    # 6. calculate_effective_cutoff_datetime with UTC and naive
    dt_utc = PlatformAdapter.calculate_effective_cutoff_datetime(
        days=1, since_ts=six_hours_ago_ts, tz=timezone.utc, now=base_now
    )
    assert dt_utc.tzinfo == timezone.utc
    assert int(dt_utc.timestamp()) == six_hours_ago_ts

    dt_naive = PlatformAdapter.calculate_effective_cutoff_datetime(
        days=1, since_ts=three_days_ago_ts, tz=None, now=base_now
    )
    assert dt_naive.tzinfo is None
    assert int(dt_naive.timestamp()) == one_day_ago_ts


@pytest.mark.asyncio
async def test_multi_bot_profile_isolation_scheduled_and_incremental():
    """验证同群多 QQ 机器人下，未开启插件的 Bot 配置文件（如亚托莉2号）不会触发定时群分析。"""
    config_mgr = FakeConfigManager(whitelist=["*"])
    bot_mgr = BotManager(config_mgr)

    # 1. 模拟两个 QQ 机器人（例如账号1和亚托莉2号）
    bot1_client = MagicMock()
    bot1_client.call_action = AsyncMock()
    bot2_client = MagicMock()
    bot2_client.call_action = AsyncMock()

    bot1_platform = FakePlatform("aiocqhttp_bot1", "aiocqhttp", bot1_client)
    bot2_platform = FakePlatform("aiocqhttp_bot2_atri2", "aiocqhttp", bot2_client)

    # 2. 模拟 AstrBotConfigManager (ACM)，bot1 使用 default 开启插件，bot2 使用 atri2 配置文件未开启
    class FakeACM:
        def __init__(self):
            self.confs = {
                "default": {"plugin_set": ["*"]},
                "atri2_profile": {"plugin_set": ["astrbot_plugin_other"]},
            }

        def get_conf(self, umo: str | None) -> dict:
            if not umo:
                return self.confs["default"]
            if umo.startswith("aiocqhttp_bot2_atri2:"):
                return self.confs["atri2_profile"]
            return self.confs["default"]

    fake_context = MagicMock()
    fake_context.platform_manager = MagicMock()
    fake_context.platform_manager.get_insts.return_value = [
        bot1_platform,
        bot2_platform,
    ]
    fake_context.astrbot_config_mgr = FakeACM()

    bot_mgr.set_context(fake_context)
    await bot_mgr.auto_discover_bot_instances()

    adapter1 = bot_mgr.get_adapter("aiocqhttp_bot1")
    adapter2 = bot_mgr.get_adapter("aiocqhttp_bot2_atri2")
    assert adapter1 is not None
    assert adapter2 is not None

    # 两个 Bot 都在群 888111 和 888222 中
    adapter1.get_group_list = AsyncMock(return_value=["888111", "888222"])
    adapter2.get_group_list = AsyncMock(return_value=["888111", "888222"])

    scheduler = AutoScheduler(
        config_manager=config_mgr,
        analysis_service=MagicMock(),
        bot_manager=bot_mgr,
    )

    # 3. 验证 _get_all_groups 严格跳过了未开启插件的 Bot2
    all_groups = await scheduler._get_all_groups()
    assert len(all_groups) == 2
    assert ("aiocqhttp_bot1", "888111") in all_groups
    assert ("aiocqhttp_bot1", "888222") in all_groups
    # bot2 绝对不能被扫描进来
    assert ("aiocqhttp_bot2_atri2", "888111") not in all_groups
    assert ("aiocqhttp_bot2_atri2", "888222") not in all_groups

    # 4. 验证计划分析调度目标 target 列表
    targets = await scheduler._get_scheduled_targets()
    assert len(targets) == 2
    assert ("888111", "aiocqhttp_bot1", "traditional") in targets
    assert ("888222", "aiocqhttp_bot1", "traditional") in targets

    # 5. 验证增量消息记录：Bot2 的消息被忽略，Bot1 的消息被正常记录
    event_bot2 = MagicMock()
    event_bot2.get_platform_id.return_value = "aiocqhttp_bot2_atri2"
    event_bot2.get_group_id.return_value = "888111"
    event_bot2.get_sender_id.return_value = "user_1"
    event_bot2.get_self_id.return_value = "bot_2"
    event_bot2.unified_msg_origin = "aiocqhttp_bot2_atri2:GroupMessage:888111"

    scheduler.incremental_trigger = MagicMock()
    scheduler.incremental_trigger.record_message = AsyncMock(return_value=True)

    result_bot2 = await scheduler.record_incremental_message(event_bot2)
    assert result_bot2 is False
    scheduler.incremental_trigger.record_message.assert_not_called()

    event_bot1 = MagicMock()
    event_bot1.get_platform_id.return_value = "aiocqhttp_bot1"
    event_bot1.get_group_id.return_value = "888111"
    event_bot1.get_sender_id.return_value = "user_1"
    event_bot1.get_self_id.return_value = "bot_1"
    event_bot1.unified_msg_origin = "aiocqhttp_bot1:GroupMessage:888111"

    result_bot1 = await scheduler.record_incremental_message(event_bot1)
    assert result_bot1 is True
    scheduler.incremental_trigger.record_message.assert_called_once()


@pytest.mark.asyncio
async def test_group_level_profile_override_when_platform_disabled():
    """Verify group-level Profile enables analysis even if platform default is disabled."""
    config_mgr = FakeConfigManager()
    bot_mgr = BotManager(config_mgr)

    mock_acm = MagicMock()

    # 模拟路由：
    # aiocqhttp_bot:GroupMessage:1001 -> 启用插件
    # aiocqhttp_bot:GroupMessage:1002 -> 继承平台默认 (未启用)
    # aiocqhttp_bot:: -> 未启用插件
    def acm_router(umo: str | None = None):
        if umo == "aiocqhttp_bot:GroupMessage:1001":
            return {"plugin_set": ["astrbot_plugin_qq_group_daily_analysis"]}
        elif umo == "aiocqhttp_bot:GroupMessage:1002":
            return {"plugin_set": []}
        elif umo == "aiocqhttp_bot::":
            return {"plugin_set": []}
        return {"plugin_set": []}

    mock_acm.get_conf.side_effect = acm_router

    mock_client = MagicMock()
    mock_client.call_action = AsyncMock()

    fake_platform = FakePlatform("aiocqhttp_bot", "aiocqhttp", mock_client)
    mock_platform_manager = MagicMock()
    mock_platform_manager.get_insts.return_value = [fake_platform]

    fake_context = MagicMock()
    fake_context.platform_manager = mock_platform_manager
    fake_context.astrbot_config_mgr = mock_acm

    bot_mgr.set_context(fake_context)
    await bot_mgr.auto_discover_bot_instances()

    adapter = bot_mgr.get_adapter("aiocqhttp_bot")
    assert adapter is not None
    adapter.get_group_list = AsyncMock(return_value=["1001", "1002"])

    scheduler = AutoScheduler(
        config_manager=config_mgr,
        analysis_service=MagicMock(),
        bot_manager=bot_mgr,
    )

    # 1. 扫描群聊：只有 1001 被包含进来，1002 被跳过
    all_groups = await scheduler._get_all_groups()
    assert len(all_groups) == 1
    assert ("aiocqhttp_bot", "1001") in all_groups
    assert ("aiocqhttp_bot", "1002") not in all_groups

    # 2. 定时分析目标：只有 1001 生成目标
    targets = await scheduler._get_scheduled_targets()
    assert len(targets) == 1
    assert targets[0] == ("1001", "aiocqhttp_bot", "traditional")


