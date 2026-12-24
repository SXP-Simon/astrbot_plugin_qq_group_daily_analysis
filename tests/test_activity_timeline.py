"""跨日活动图、高峰和旧快照的回归用例。"""

import json
from datetime import datetime

from src.application.services.analysis_serializer import AnalysisResultSerializer
from src.domain.services.statistics_service import StatisticsService
from src.domain.value_objects import UnifiedMessage
from src.infrastructure.visualization.activity_charts import ActivityVisualizer


def messages():
    """两端的 22 点各两条，单个真实小时的高峰是第一天 23 点。"""
    return [
        UnifiedMessage(
            message_id=str(i),
            sender_id="u",
            sender_name="群友",
            group_id="g",
            text_content="测试",
            platform="onebot",
            timestamp=int(datetime(2026, 12, day, hour, minute).timestamp()),
        )
        for i, (day, hour, minute) in enumerate(
            [
                (13, 22, 40),
                (13, 22, 41),
                (13, 23, 1),
                (13, 23, 2),
                (13, 23, 3),
                (14, 22, 4),
                (14, 22, 5),
            ]
        )
    ]


def test_cross_midnight_peak_and_timeline_survive_snapshot():
    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(
        list(reversed(messages()))
    )
    assert stats.most_active_period == "23:00-00:00"
    data = json.loads(
        json.dumps(AnalysisResultSerializer.serialize({"statistics": stats}))
    )
    saved = AnalysisResultSerializer.deserialize(data)["statistics"]
    assert saved.to_dict() == stats.to_dict()
    assert saved.activity_visualization.hourly_activity == {22: 4, 23: 3}
    timeline = saved.activity_visualization.timeline
    assert timeline is not None
    assert timeline.peak.strftime("%Y-%m-%d %H") == "2026-12-13 23"
    assert sum(timeline.counts.values()) == 7
    assert saved.activity_visualization.peak_hours[0] == {"hour": 23, "count": 3}
    assert sorted(timeline.counts.values()) == [2, 2, 3]


def test_snapshot_missing_middle_hour_falls_back_to_clock_hours() -> None:
    """即使首尾小时仍在，丢失中间分桶也应回退到完整的钟点汇总。"""
    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(
        messages()
    )
    data = json.loads(
        json.dumps(AnalysisResultSerializer.serialize({"statistics": stats}))
    )
    counts = data["statistics"]["activity_visualization"]["timeline"]["counts"]
    del counts[datetime(2026, 12, 13, 23).astimezone().isoformat()]

    saved = AnalysisResultSerializer.deserialize(data)["statistics"]
    assert saved.message_count == 7
    assert saved.activity_visualization.hourly_activity == {22: 4, 23: 3}
    assert saved.activity_visualization.timeline is None


def test_dated_batches_merge_by_instant_and_retain_query_bounds():
    from src.domain.value_objects.activity_timeline import ActivityTimeline

    rows = messages()
    a = ActivityTimeline.from_messages(rows[:3])
    b = ActivityTimeline.from_messages(rows[3:])
    assert a and b
    timeline = ActivityTimeline.merge([b, a])
    assert timeline is not None
    assert [n for _, n in timeline.ranked_hours()] == [3, 2, 2]
    assert timeline.peak_period == "23:00-00:00"
    first = datetime(2026, 12, 13, 22, 30)
    last = datetime(2026, 12, 14, 22, 30)
    bounded = timeline.with_window(first.timestamp(), last.timestamp())
    assert bounded.window_start == first.astimezone()
    assert bounded.window_end == last.astimezone()
    assert bounded.first != bounded.window_start
    assert bounded.last != bounded.window_end
    assert ActivityTimeline.from_dict(bounded.to_dict()) == bounded
    assert ActivityTimeline.merge([]) is None
    assert ActivityTimeline.from_dict({"counts": {"22": 3}}) is None
    assert (
        ActivityTimeline.from_dict({**bounded.to_dict(), "counts": {"bad": 1}}) is None
    )
    assert ActivityTimeline.from_dict({**bounded.to_dict(), "counts": {}}) is None
    assert ActivityTimeline.from_messages([]) is None


def test_report_rows_keep_distinct_days_and_legacy_summary():
    from src.infrastructure.reporting.markdown_report_generator import (
        MarkdownReportGenerator,
    )

    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(
        messages()
    )
    lines = MarkdownReportGenerator.build_activity_chart(stats)
    assert "2026-12-13" in lines and "2026-12-14" in lines
    assert sum(line.startswith("- 22:00") and line.endswith("2") for line in lines) == 2
    from src.infrastructure.reporting.activity_report import ActivityReport

    report = ActivityReport.from_stats(stats)
    assert report.maximum == 3
    assert report.peak == "2026-12-13 23:00-00:00"
    assert report.period == "消息范围 2026-12-13 22:40 – 2026-12-14 22:05"
    stats.activity_visualization.timeline = None
    legacy = ActivityReport.from_stats(stats)
    assert legacy.period == "按钟点汇总"
    assert legacy.rows[0]["counts"][22] == 4
    assert not legacy.peak_date


def test_activity_period_follows_report_language():
    from src.infrastructure.reporting.activity_report import ActivityReport

    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(
        messages()
    )
    assert ActivityReport.from_stats(stats, language="en").period.startswith(
        "Messages "
    )
    assert ActivityReport.from_stats(stats, language="ja").period.startswith(
        "発言範囲 "
    )
    stats.activity_visualization.timeline = None
    assert ActivityReport.from_stats(stats, language="zh-Hant").period == "按鐘點彙總"
