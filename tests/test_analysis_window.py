"""普通分析查询窗口及快照恢复的一致性。"""

import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.application.services import analysis_application_service as app
from src.application.services.analysis_recovery_service import AnalysisRecoveryService
from src.application.services.analysis_serializer import AnalysisResultSerializer
from src.domain.services.statistics_service import StatisticsService
from src.domain.value_objects.unified_message import (
    MessageContent,
    MessageContentType,
    UnifiedMessage,
)
from src.infrastructure.visualization.activity_charts import ActivityVisualizer
from src.shared.trace_context import TraceContext


REQUESTED_AT = datetime(2026, 12, 15, 23, 59, 57)
WINDOW_END = int(REQUESTED_AT.timestamp())


def _message(timestamp: int) -> UnifiedMessage:
    """生成可通过清洗的普通文本消息。"""
    return UnifiedMessage(
        group_id="g",
        sender_id="u",
        sender_name="成员",
        message_id=str(timestamp),
        text_content="测试消息",
        contents=(MessageContent(type=MessageContentType.TEXT, text="测试消息"),),
        timestamp=timestamp,
    )


@pytest.fixture
def daily_service(monkeypatch):
    """模拟禁言检查耗时跨午夜的适配器，使用真实清洗与统计服务。"""
    clock = Mock()
    clock.now.return_value = REQUESTED_AT
    monkeypatch.setattr(app, "dt", SimpleNamespace(datetime=clock))

    async def check_mute(group_id: str) -> bool:
        clock.now.return_value = datetime(2026, 12, 16, 0, 1)
        return False

    config = Mock()
    config.get_llm_max_concurrent.return_value = 1
    config.get_analysis_days.return_value = 1
    config.get_max_messages.return_value = 1000
    config.get_min_messages_threshold.return_value = 1
    config.get_bot_self_ids.return_value = []
    adapter = SimpleNamespace(
        platform_id="p",
        bot_self_ids=[],
        get_group_info=AsyncMock(return_value=None),
        is_group_muted=AsyncMock(side_effect=check_mute),
        fetch_messages=AsyncMock(),
    )
    bots = Mock()
    bots.resolve_platform_id.return_value = "p"
    bots.get_adapter.return_value = adapter
    bots.get_adapter_platform_id.return_value = "p"
    domain = Mock()
    domain.analyze_user_activity.return_value = {}
    domain.get_top_users.return_value = []
    store = Mock()
    history = AsyncMock()
    service = app.AnalysisApplicationService(
        config,
        bots,
        history,
        None,
        None,
        StatisticsService(ActivityVisualizer()),
        domain,
        checkpoint_store=store,
    )
    return service, adapter, history, store


@pytest.mark.asyncio
@pytest.mark.parametrize("days,limit", [(None, 1000), (2, 1000), (1, 1)])
async def test_daily_window_survives_clean_and_final_checkpoints(
    daily_service, days, limit
):
    """消息稀疏时仍保存查询边界，禁言检查跨午夜不改变检索键。"""
    service, adapter, history, store = daily_service
    start = WINDOW_END - (days or 1) * 86400
    service.config_manager.get_max_messages.return_value = limit
    adapter.fetch_messages.return_value = [_message(WINDOW_END - 3600)]
    with TraceContext(trace_id="daily-window"):
        result = await service.execute_daily_analysis(
            "g", "p", manual=days is not None, days=days, analysis_sections=["stats"]
        )
    stats = result["analysis_result"]["statistics"]
    timeline = stats.activity_visualization.timeline
    assert timeline.first.timestamp() == timeline.last.timestamp() == WINDOW_END - 3600
    if limit == 1:
        assert timeline.window_start == timeline.first
        assert timeline.truncated
    else:
        assert timeline.window_start == datetime.fromtimestamp(start).astimezone()
    assert timeline.window_end == REQUESTED_AT.astimezone()
    assert adapter.fetch_messages.await_args.kwargs["since_ts"] == start
    assert history.save_analysis.await_args.kwargs["date_str"] == "2026-12-15"
    assert {
        call.kwargs["date_str"] for call in store.save_checkpoint.call_args_list
    } == {"2026-12-15"}
    snapshots = {
        call.kwargs["stage_name"]: json.loads(json.dumps(call.kwargs["data"]))
        for call in store.save_checkpoint.call_args_list
    }
    clean, _, _ = AnalysisRecoveryService._restore_clean_checkpoint(
        snapshots["CLEAN_MESSAGES"], "g"
    )
    final = AnalysisResultSerializer.deserialize(snapshots["LLM_ANALYSIS"])
    memory, _, _ = AnalysisRecoveryService._restore_clean_checkpoint(
        {"statistics": stats}, "g"
    )
    assert memory["statistics"] is not stats
    for restored in (clean, final, memory):
        assert restored["statistics"].activity_visualization.timeline == timeline


@pytest.mark.asyncio
async def test_daily_skips_when_all_messages_arrived_after_request(daily_service):
    """仅拉到请求之后的消息时，即使手动分析也不做清洗或保存。"""
    service, adapter, history, store = daily_service
    adapter.fetch_messages.return_value = [_message(WINDOW_END + 1)]
    with TraceContext(trace_id="daily-empty") as trace:
        result = await service.execute_daily_analysis(
            "g", "p", manual=True, analysis_sections=["stats"]
        )
    assert result["success"] is False
    assert result["reason"] == "no_messages"
    assert trace.context_metrics is None
    history.save_analysis.assert_not_awaited()
    store.save_checkpoint.assert_not_called()


@pytest.mark.asyncio
async def test_daily_limit_counts_messages_received_during_fetch(daily_service):
    """拉取时新增的消息占用平台名额，但只统计触发当秒及之前的发言。"""
    service, adapter, _, _ = daily_service
    service.config_manager.get_max_messages.return_value = 3
    adapter.fetch_messages.return_value = [
        _message(WINDOW_END + 1),
        _message(WINDOW_END),
        _message(WINDOW_END - 65),
    ]
    with TraceContext(trace_id="daily-limit"):
        result = await service.execute_daily_analysis(
            "g", "p", manual=True, analysis_sections=["stats"]
        )
    stats = result["analysis_result"]["statistics"]
    assert stats.message_count == 2
    timeline = stats.activity_visualization.timeline
    assert timeline.truncated
    assert timeline.window_start == timeline.first
    assert timeline.window_end == timeline.last == REQUESTED_AT.astimezone()


@pytest.mark.asyncio
async def test_daily_excludes_outside_messages_before_threshold(daily_service):
    """平台返回重叠的历史记录时，窗口外的发言不能凑够定时分析阈值。"""
    service, adapter, history, _ = daily_service
    service.config_manager.get_min_messages_threshold.return_value = 2
    start = WINDOW_END - 86400
    adapter.fetch_messages.return_value = [_message(start - 1), _message(start)]
    with TraceContext(trace_id="daily-boundary"):
        result = await service.execute_daily_analysis(
            "g", "p", analysis_sections=["stats"]
        )
    assert result["reason"] == "below_threshold"
    assert result["cleaned_count"] == 1
    history.save_analysis.assert_not_awaited()
