"""增量批次与最终报告的跨日活跃时段回归测试。"""

import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from src.application.services.incremental_analysis_service import (
    IncrementalAnalysisService,
)
from src.application.services.task_guard import TaskGuard
from src.domain.entities.incremental_state import IncrementalBatch, IncrementalState
from src.domain.services.analysis_domain_service import AnalysisDomainService
from src.domain.services.incremental_merge_service import IncrementalMergeService
from src.domain.services.statistics_service import StatisticsService
from src.domain.value_objects import MessageContent, MessageContentType, UnifiedMessage
from src.domain.value_objects.activity_timeline import ActivityTimeline
from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.visualization.activity_charts import ActivityVisualizer
from src.shared.trace_context import TraceContext


def _message(at: datetime) -> UnifiedMessage:
    """构造指定本地时间的群消息。"""
    return UnifiedMessage(
        message_id=at.isoformat(),
        sender_id="u",
        sender_name="群友",
        group_id="g",
        timestamp=int(at.timestamp()),
        text_content="测试",
        contents=(MessageContent(MessageContentType.TEXT, text="测试"),),
    )


@pytest.mark.asyncio
async def test_batch_reuses_timeline_and_preserves_it_through_json() -> None:
    """同一批次中不同日期的同钟点消息在持久化后仍应分开。"""
    yesterday = datetime.now().replace(hour=22, minute=10) - timedelta(days=1)
    messages = [_message(yesterday - timedelta(days=1)), _message(yesterday)]
    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(messages)
    timeline = stats.activity_visualization.timeline
    assert timeline is not None
    adapter = Mock(
        bot_self_ids=[],
        get_group_info=AsyncMock(return_value=None),
        is_group_muted=AsyncMock(return_value=False),
        fetch_messages=AsyncMock(return_value=messages),
    )
    store = Mock(
        get_last_analyzed_cursor=AsyncMock(return_value=(0, set())),
        save_batch=AsyncMock(return_value=True),
        update_last_analyzed_cursor=AsyncMock(),
    )
    service = IncrementalAnalysisService(
        config_manager=ConfigManager(
            {
                "basic": {"analysis_days": 3},
                "incremental": {"incremental_min_messages": 2},
                "analysis_features": {
                    "topic_analysis_enabled": False,
                    "golden_quote_analysis_enabled": False,
                },
            }
        ),
        bot_manager=Mock(
            resolve_platform_id=Mock(return_value="onebot"),
            get_adapter=Mock(return_value=adapter),
            get_adapter_platform_id=Mock(return_value="onebot"),
        ),
        history_manager=Mock(),
        llm_analyzer=Mock(),
        statistics_service=Mock(calculate_group_statistics=Mock(return_value=stats)),
        analysis_domain_service=AnalysisDomainService(),
        task_guard=TaskGuard(),
        incremental_store=Mock(for_session=AsyncMock(return_value=store)),
    )
    async with TraceContext(group_id="g"):
        result = await service.execute_incremental_analysis("g", "onebot")
    assert result["success"] is True
    batch = store.save_batch.await_args.args[0]
    assert isinstance(batch, IncrementalBatch)
    assert batch.hourly_msg_counts == {"22": 2}
    payload = json.loads(json.dumps(batch.to_dict()))
    assert payload.get("timeline") == timeline.to_dict()
    assert batch.timeline is timeline
    assert IncrementalBatch.from_dict(payload).timeline == timeline


def _batch(*times: datetime) -> IncrementalBatch:
    """用真实消息时间构造同时携带钟点和分日期统计的批次。"""
    messages = [_message(at) for at in times]
    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(messages)
    chart = stats.activity_visualization
    return IncrementalBatch(
        group_id="g",
        messages_count=len(messages),
        hourly_msg_counts={str(k): v for k, v in chart.hourly_activity.items()},
        timeline=chart.timeline,
    )


def test_batch_rejects_mismatched_hours_even_when_total_matches() -> None:
    """消息总量不变时，分桶与旧钟点计数冲突也要回退。"""
    start = datetime(2026, 12, 13, 22)
    payload = _batch(
        start, start + timedelta(minutes=1), start + timedelta(hours=1)
    ).to_dict()
    payload["timeline"]["counts"] = {
        start.astimezone().isoformat(): 1,
        (start + timedelta(hours=1)).astimezone().isoformat(): 2,
    }

    restored = IncrementalBatch.from_dict(payload)
    assert restored.hourly_msg_counts == {"22": 2, "23": 1}
    assert restored.timeline is None


def test_peak_hours_honors_top_n_for_tied_hours_across_midnight() -> None:
    """跨午夜并列时按实际时间升序，默认取三项，也能取到第四项。"""
    start = datetime(2026, 12, 13, 22)
    batch = _batch(*(start + timedelta(hours=i) for i in reversed(range(4))))
    state = IncrementalState(timeline=batch.timeline)

    assert state.get_peak_hours() == [22, 23, 0]
    assert state.get_peak_hours(4) == [22, 23, 0, 1]


@pytest.mark.parametrize("starts_late", [False, True])
def test_merged_peak_uses_real_hours_and_keeps_all_selected_messages(
    starts_late: bool,
) -> None:
    """两端 22 点不能合并；选中批次越界时也不裁掉首条消息。"""
    first = datetime(2026, 12, 13, 22, 40)
    peak = datetime(2026, 12, 13, 23, 1)
    last = datetime(2026, 12, 14, 22, 5)
    minute = timedelta(minutes=1)
    a = _batch(first, first + minute, peak)
    b = _batch(peak + minute, peak + 2 * minute, last - minute, last)
    start = datetime(2026, 12, 13, 22, 50 if starts_late else 30)
    end = start + timedelta(days=1)
    service = IncrementalMergeService()
    state = service.merge_batches([a, b], start.timestamp(), end.timestamp())
    stats = service.build_final_statistics(state)
    chart = stats.activity_visualization
    assert stats.most_active_period == "23:00-00:00"
    assert stats.message_count == 7
    assert chart.hourly_activity[22] == 4
    assert state.get_peak_hours() == [23, 22, 22]
    assert chart.peak_hours == [
        {"hour": 23, "count": 3},
        {"hour": 22, "count": 2},
        {"hour": 22, "count": 2},
    ]
    timeline = chart.timeline
    assert isinstance(timeline, ActivityTimeline)
    assert timeline.first == first.astimezone()
    assert timeline.last == last.astimezone()
    assert timeline.window_start == (None if starts_late else start.astimezone())
    assert timeline.window_end == (None if starts_late else end.astimezone())
    assert timeline.counts == {
        at.replace(minute=0).astimezone().isoformat(): count
        for at, count in [(first, 2), (peak, 3), (last, 2)]
    }


@pytest.mark.parametrize("partial_timeline", [False, True])
def test_legacy_or_incomplete_batches_fall_back_to_clock_hours(
    partial_timeline: bool,
) -> None:
    """不能从批次创建时间、游标或部分分桶推断整批消息的日期。"""
    start = datetime(2026, 12, 13, 22, 30)
    end = start + timedelta(days=1)
    legacy = IncrementalBatch.from_dict(
        {
            "timestamp": end.timestamp(),
            "last_message_timestamp": int((start + timedelta(hours=1)).timestamp()),
            "messages_count": 4,
            "hourly_msg_counts": {"23": 4},
        }
    )
    assert "timeline" not in legacy.to_dict()
    if partial_timeline:
        legacy.timeline = _batch(start + timedelta(hours=1)).timeline
    current = _batch(end - timedelta(minutes=1), end)
    service = IncrementalMergeService()
    state = service.merge_batches([legacy, current], start.timestamp(), end.timestamp())
    stats = service.build_final_statistics(state)
    chart = stats.activity_visualization
    assert chart.timeline is None
    assert stats.message_count == 6
    assert chart.hourly_activity[23] == 4
    assert chart.hourly_activity[22] == 2
    assert chart.peak_hours == [23, 22]
    assert stats.most_active_period == "23:00-00:00"
