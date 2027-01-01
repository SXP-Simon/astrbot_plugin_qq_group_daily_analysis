"""不同报告格式共享的自然日活跃度数据。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, TypedDict

from ...domain.value_objects import GroupStatistics


class PeakSummary(Protocol):
    """旧版文本摘要可能只保存了峰值文字，没有可视化数据。"""

    most_active_period: str


class ActivityRow(TypedDict):
    """连续的小时序列；同名钟点可以来自不同日期，不能作为唯一键。"""

    caption: str
    labels: list[str]
    counts: list[int]
    periods: list[str]
    date: str
    dates: list[str]


@dataclass(frozen=True)
class ActivityReport:
    """区分实际查询窗口、首末消息和无日期的旧统计。"""

    date: datetime
    period: str
    peak_date: str
    peak_period: str
    peak: str
    rows: list[ActivityRow]
    maximum: int

    @classmethod
    def from_stats(
        cls,
        stats: PeakSummary,
        legacy_counts: list[int] | None = None,
        *,
        language: str | None = None,
    ) -> ActivityReport:
        """准备按日期排列、共用同一比例尺的活跃度行。

        Args:
            stats: 当前分析结果或历史统计。
            legacy_counts: 已从旧格式解析的钟点数组。
            language: 模板的报告语言。

        Returns:
            时间标签及按自然小时统计的各行数据。
        """
        window, observed, summary = {
            "en": ("Analysis window", "Messages", "By hour of day"),
            "ja": ("集計期間", "発言範囲", "時間帯別集計"),
            "zh-Hant": ("統計視窗", "訊息範圍", "按鐘點彙總"),
        }.get(language or "", ("统计窗口", "消息范围", "按钟点汇总"))
        timeline = (
            stats.activity_visualization.timeline
            if isinstance(stats, GroupStatistics)
            else None
        )
        labels = [f"{h:02d}" for h in range(24)]
        if not timeline:
            if legacy_counts is None:
                hourly: dict[int, int] = (
                    stats.activity_visualization.hourly_activity
                    if isinstance(stats, GroupStatistics)
                    else {}
                )
                legacy_counts = [max(0, hourly.get(h, 0)) for h in range(24)]
            return cls(
                datetime.now(),
                summary,
                "",
                stats.most_active_period,
                stats.most_active_period,
                [
                    ActivityRow(
                        caption="",
                        date="",
                        dates=[""] * 24,
                        labels=labels,
                        counts=legacy_counts,
                        periods=[
                            f"{h:02d}:00-{(h + 1) % 24:02d}:00" for h in range(24)
                        ],
                    )
                ],
                max(1, *legacy_counts),
            )

        start = timeline.window_start or timeline.first
        end = timeline.window_end or timeline.last
        kind = window if timeline.window_start else observed
        if timeline.truncated:
            kind = {
                "en": "Fetched (limit reached)",
                "ja": "取得上限に到達",
                "zh-Hant": "已達拉取上限，實際範圍",
            }.get(language or "", "已达拉取上限，实际范围")
        # 沿用快照里的本地偏移，历史重绘不依赖当前服务器的时区。
        buckets = {datetime.fromisoformat(key): n for key, n in timeline.counts.items()}
        offsets = {moment.utcoffset() for moment in (*buckets, start, end)}
        period_format = "%Y-%m-%d %H:%M"
        if end - start < timedelta(minutes=1):
            period_format += ":%S"
        if len(offsets) > 1:
            period_format += " UTC%z"
        period = f"{kind} {start:{period_format}} – {end:{period_format}}"
        rows: list[ActivityRow] = []
        hours = sorted(buckets)
        if len(offsets) == 1:
            first_hour = start.replace(minute=0, second=0, microsecond=0)
            # 整点截止不额外画一个小时；若平台确实返回边界那一秒的消息，则保留它。
            last_hour = max(
                hours[-1],
                (end - timedelta(microseconds=1)).replace(
                    minute=0, second=0, microsecond=0
                ),
            )
            # 超长回溯不按用户输入分配任意长度的空数组，仅展开有消息的日期。
            if last_hour - first_hour <= timedelta(days=31):
                hours = [
                    first_hour + timedelta(hours=h)
                    for h in range((last_hour - first_hour) // timedelta(hours=1) + 1)
                ]
            else:
                days = sorted({h.replace(hour=0) for h in hours})
                hours = [
                    day + timedelta(hours=h)
                    for day in days
                    for h in range(24)
                    if first_hour <= day + timedelta(hours=h) <= last_hour
                ]
        # 偏移改变时只画已知的小时，不臆测偏移切换的时刻。
        # 日报跨午夜仍是一条连续时间轴，非整点开始时有两个不同的半小时段。
        # 更长的回溯保留逐日排版，避免把数十个小时挤在同一行。
        continuous = end - start <= timedelta(days=1) and len(offsets) == 1
        for hour in hours:
            date = hour.date().isoformat()
            if len(offsets) > 1:
                date += hour.strftime(" UTC%z")
            if not rows or (not continuous and rows[-1]["date"] != date):
                rows.append(
                    ActivityRow(
                        date=date,
                        dates=[],
                        caption=date,
                        counts=[],
                        labels=[],
                        periods=[],
                    )
                )
            row = rows[-1]
            row["dates"].append(date)
            row["counts"].append(buckets.get(hour, 0))
            row["labels"].append(f"{hour:%H}")
            row["periods"].append(timeline.period_for(hour))
        for row in rows:
            if len(rows) == 1 and len(offsets) == 1:
                # 单行无需重复标注日期，除非要区分回拨前后的同名钟点。
                row["caption"] = ""
                continue
            if timeline.window_start is None:
                continue
            if (
                len(row["counts"]) < 24
                or row["periods"][0] != "00:00-01:00"
                or row["periods"][-1] != "23:00-00:00"
            ):
                left = row["periods"][0].split("-")[0]
                right = row["periods"][-1].split("-")[-1]
                if right == "00:00":
                    right = "24:00"
                row["caption"] = (
                    f"{row['date']} · {left}–{right}"
                    if left != right
                    else f"{row['date']} · {left}"
                )
        peak = timeline.peak
        peak_date = peak.date().isoformat()
        if len(offsets) > 1:
            peak_date += peak.strftime(" UTC%z")
        # 取最后覆盖的日期；窗口在午夜截止且该秒无消息时仍属前一天。
        report_date = end if timeline.last == end else end - timedelta(microseconds=1)
        return cls(
            report_date,
            period,
            peak_date,
            timeline.peak_period,
            f"{peak_date} {timeline.peak_period}",
            rows,
            max(timeline.counts.values()),
        )
