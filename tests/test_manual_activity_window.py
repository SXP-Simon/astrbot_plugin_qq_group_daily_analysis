"""手动分析必须按触发时刻输出真实时间轴，不能把未覆盖小时画为零。"""

from datetime import datetime, timedelta

import pytest

from src.domain.services.statistics_service import StatisticsService
from src.domain.value_objects import GroupStatistics, UnifiedMessage
from src.infrastructure.reporting.activity_report import ActivityReport
from src.infrastructure.visualization.activity_charts import ActivityVisualizer


def window_stats(start, end, times):
    messages = [
        UnifiedMessage(
            group_id="g",
            message_id=str(i),
            sender_id="u",
            sender_name="甲",
            text_content="消息",
            timestamp=int(at.timestamp()),
        )
        for i, at in enumerate(times)
    ]
    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(messages)
    viz = stats.activity_visualization
    viz.timeline = viz.timeline.with_window(start.timestamp(), end.timestamp())
    return GroupStatistics.from_dict(stats.to_dict())


@pytest.mark.parametrize("hour,minute", [(14, 12), (17, 46), (22, 30), (0, 0), (9, 0)])
def test_manual_run_has_its_own_axis_and_boundary_hours(hour, minute):
    end = datetime(2026, 12, 19, hour, minute)
    start = end - timedelta(days=1)
    stats = window_stats(
        start, end, [start, end - timedelta(seconds=1), end - timedelta(seconds=2)]
    )
    report = ActivityReport.from_stats(stats)
    assert len(report.rows) == 1
    row = report.rows[0]
    assert row["dates"][0] == "2026-12-18"
    assert row["dates"][-1] == ("2026-12-19" if hour or minute else "2026-12-18")
    assert row["counts"][0] == 1 and row["counts"][-1] == 2
    labels = row["labels"]
    assert labels == [f"{(hour + i) % 24:02d}" for i in range(24 + bool(minute))]
    assert sum(sum(r["counts"]) for r in report.rows) == 3
    assert (
        report.rows[0]["periods"][0]
        == f"{hour:02d}:{minute:02d}-{(hour + 1) % 24:02d}:00"
    )
    assert report.rows[-1]["counts"][-1] == 2
    assert report.rows[-1]["periods"][-1] == (
        f"{hour:02d}:00-{hour:02d}:{minute:02d}"
        if minute
        else f"{(hour - 1) % 24:02d}:00-{hour:02d}:00"
    )
    assert (
        report.peak
        == f"{(end - timedelta(seconds=1)):%Y-%m-%d} {report.rows[-1]['periods'][-1]}"
    )


def test_three_days_keep_quiet_hours_and_midnight_boundary():
    end = datetime(2026, 12, 19, 14, 12)
    start = end - timedelta(days=3)
    stats = window_stats(
        start, end, [start, start + timedelta(minutes=1), end - timedelta(minutes=5)]
    )
    report = ActivityReport.from_stats(stats)
    assert [len(r["counts"]) for r in report.rows] == [10, 24, 24, 15]
    assert [sum(r["counts"]) for r in report.rows] == [2, 0, 0, 1]
    assert report.peak == "2026-12-16 14:12-15:00"
    assert report.rows[0]["periods"][-1] == "23:00-00:00"


@pytest.mark.parametrize("after_fallback", [False, True])
def test_fallback_window_keeps_offsets_in_title_and_row_captions(after_fallback: bool):
    """回拨后的小时即使没有消息，标题与唯一一行仍需区分偏移。"""
    start = "2026-11-01T01:50:00-04:00"
    end = "2026-11-01T01:10:00-05:00"
    counts = {"2026-11-01T01:00:00-04:00": 1}
    if after_fallback:
        counts["2026-11-01T01:00:00-05:00"] = 1
    stats = GroupStatistics.from_dict(
        {
            "message_count": len(counts),
            "activity_visualization": {
                "hourly_activity": {1: len(counts)},
                "timeline": {
                    "first": start,
                    "last": end if after_fallback else start,
                    "counts": counts,
                    "window_start": start,
                    "window_end": end,
                },
            },
        }
    )
    report = ActivityReport.from_stats(stats)
    assert len(report.rows) == len(counts)
    assert "UTC-0400" in report.rows[0]["caption"]
    if after_fallback:
        assert "UTC-0500" in report.rows[1]["caption"]
    assert (
        report.period
        == "统计窗口 2026-11-01 01:50 UTC-0400 – 2026-11-01 01:10 UTC-0500"
    )


@pytest.mark.parametrize("minute,expected_day", [(0, 18), (5, 19)])
def test_report_date_uses_last_covered_day_even_when_quiet(minute, expected_day):
    """安静时段也在窗口内，整点午夜截止时则不凭空多算一天。"""
    end = datetime(2026, 12, 19, 0, minute)
    stats = window_stats(end - timedelta(days=1), end, [datetime(2026, 12, 18, 18)])
    assert ActivityReport.from_stats(stats).date.day == expected_day


def test_short_window_displays_seconds():
    """不足一分钟的起止时间不能缩写成相同的分钟。"""
    start = datetime(2026, 12, 19, 12, 0, 5)
    end = start + timedelta(seconds=25)
    report = ActivityReport.from_stats(window_stats(start, end, [start, end]))
    assert report.period == "统计窗口 2026-12-19 12:00:05 – 2026-12-19 12:00:30"
