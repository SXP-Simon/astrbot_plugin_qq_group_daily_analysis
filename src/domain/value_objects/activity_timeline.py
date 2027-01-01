"""按真实日期保存活跃小时，独立于兼容旧模板的钟点合计。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, TypedDict

from ...shared.type_guards import is_string_mapping

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from .unified_message import UnifiedMessage


class ActivityTimelinePayload(TypedDict):
    """持久化的分时统计，不含任何消息正文或身份信息。"""

    first: str
    last: str
    counts: dict[str, int]
    window_start: str | None
    window_end: str | None
    truncated: bool


@dataclass(frozen=True)
class ActivityTimeline:
    """按本地自然小时统计的消息时间轴。

    Attributes:
        first: 首条消息时间。
        last: 末条消息时间。
        counts: 带时区偏移的 ISO 整点字符串到消息数的映射。
        window_start: 查询窗口起点，未知时为空。
        window_end: 查询窗口终点，未知时为空。
        truncated: 是否因拉取上限而缩短统计范围。
    """

    first: datetime
    last: datetime
    counts: dict[str, int]
    window_start: datetime | None = None
    window_end: datetime | None = None
    truncated: bool = False

    @classmethod
    def from_messages(
        cls, messages: Iterable[UnifiedMessage]
    ) -> ActivityTimeline | None:
        """按消息所在的本地自然小时分桶，保留跨日及夏令时回拨时的不同偏移。

        Args:
            messages: 无需预先排序的消息序列。

        Returns:
            包含首末发言时间的时间轴；没有消息时返回 None。
        """
        counts: Counter[str] = Counter()
        first = last = None
        for msg in messages:
            moment = datetime.fromtimestamp(msg.timestamp).astimezone()
            first = moment if first is None else min(first, moment)
            last = moment if last is None else max(last, moment)
            counts[moment.replace(minute=0, second=0, microsecond=0).isoformat()] += 1
        if first is None or last is None:
            return None
        return cls(first, last, dict(counts))

    @classmethod
    def merge(cls, timelines: Iterable[ActivityTimeline]) -> ActivityTimeline | None:
        """累加各批次同一自然小时的消息数。

        Args:
            timelines: 待合并的批次时间轴。

        Returns:
            未设置查询窗口的合并时间轴；没有批次时返回 None。
        """
        counts: Counter[str] = Counter()
        first = last = None
        for item in timelines:
            counts.update(item.counts)
            first = item.first if first is None else min(first, item.first)
            last = item.last if last is None else max(last, item.last)
        if first is None or last is None:
            return None
        return cls(first, last, dict(counts))

    def with_window(
        self, start: float, end: float, *, truncated: bool = False
    ) -> ActivityTimeline:
        """仅在查询窗口覆盖全部消息时记录边界。

        Args:
            start: 窗口起始时间戳，单位为秒。
            end: 窗口结束时间戳，单位为秒。
            truncated: 是否达到消息拉取上限。

        Returns:
            标注窗口后的新时间轴；若消息越界则返回原时间轴。
        """
        if start <= self.first.timestamp() <= self.last.timestamp() <= end:
            return replace(
                self,
                window_start=datetime.fromtimestamp(start).astimezone(),
                window_end=datetime.fromtimestamp(end).astimezone(),
                truncated=truncated,
            )
        return self

    def ranked_hours(self, top_n: int = 3) -> list[tuple[datetime, int]]:
        """按消息数降序排列自然小时，并列时按时间升序排列。

        Args:
            top_n: 返回的小时数，默认取前三项。

        Returns:
            小时起点和对应消息数的列表。
        """
        return sorted(
            ((datetime.fromisoformat(k), v) for k, v in self.counts.items()),
            key=lambda pair: (-pair[1], pair[0]),
        )[:top_n]

    @property
    def peak(self) -> datetime:
        """返回实际高峰的起始整点，包含日期与偏移。"""
        return self.ranked_hours()[0][0]

    def period_for(self, hour: datetime) -> str:
        """将自然小时裁到查询区间，首尾不足一小时也使用实际时刻。

        Args:
            hour: 保存了时区偏移的小时起点。

        Returns:
            例如 14:12-15:00；不足一分钟时补足秒，避免两端显示相同。
        """
        left = max(hour, self.window_start or hour)
        right = hour + timedelta(hours=1)
        if self.window_end is not None:
            right = min(right, self.window_end)
        if left == right:
            return f"{left:%H:%M:%S}"
        if right - left < timedelta(minutes=1):
            return f"{left:%H:%M:%S}-{right:%H:%M:%S}"
        return f"{left:%H:%M}-{right:%H:%M}"

    @property
    def peak_period(self) -> str:
        """返回高峰与实际查询窗口的交集。"""
        return self.period_for(self.peak)

    def to_dict(self) -> ActivityTimelinePayload:
        """序列化时间轴，保留消息所在的时区偏移。

        Returns:
            可直接写入快照的时间范围和小时计数。
        """
        return {
            "truncated": self.truncated,
            "first": self.first.isoformat(),
            "last": self.last.isoformat(),
            "counts": dict(self.counts),
            "window_start": self.window_start.isoformat()
            if self.window_start
            else None,
            "window_end": self.window_end.isoformat() if self.window_end else None,
        }

    @classmethod
    def from_dict(
        cls,
        data: object,
        *,
        hourly_counts: Mapping[int, int] | Mapping[str, int] | None = None,
    ) -> ActivityTimeline | None:
        """还原时间轴并按快照中的本地钟点核对分桶。

        Args:
            data: 持久化的时间轴数据。
            hourly_counts: 旧版钟点合计，可包含补零的小时。

        Returns:
            有效时间轴；缺失、损坏或计数不符时返回 None，沿用钟点汇总。
        """
        if not is_string_mapping(data):
            return None
        raw = data.get("counts")
        if not is_string_mapping(raw) or not raw:
            return None
        try:
            first = datetime.fromisoformat(str(data.get("first")))
            last = datetime.fromisoformat(str(data.get("last")))
            if first.tzinfo is None or last.tzinfo is None or first > last:
                return None
            counts: dict[str, int] = {}
            by_hour: Counter[int] = Counter()
            for key, count in raw.items():
                start = datetime.fromisoformat(key)
                if (
                    start.tzinfo is None
                    or start.minute
                    or start.second
                    or start.microsecond
                    or start > last
                    or start + timedelta(hours=1) <= first
                    or not isinstance(count, int)
                    or isinstance(count, bool)
                    or count <= 0
                ):
                    return None
                bucket = start.isoformat()
                if bucket in counts:
                    return None
                counts[bucket] = count
                by_hour[start.hour] += count
            if hourly_counts is not None and by_hour != {
                int(hour): count for hour, count in hourly_counts.items() if count
            }:
                return None
            if any(
                t.replace(minute=0, second=0, microsecond=0).isoformat() not in counts
                for t in (first, last)
            ):
                return None
            if data.get("window_start") and data.get("window_end"):
                left = datetime.fromisoformat(str(data["window_start"]))
                right = datetime.fromisoformat(str(data["window_end"]))
                if left.tzinfo and right.tzinfo and left <= first <= last <= right:
                    return cls(
                        first, last, counts, left, right, data.get("truncated") is True
                    )
            return cls(first, last, counts)
        except (ValueError, OverflowError):
            return None
