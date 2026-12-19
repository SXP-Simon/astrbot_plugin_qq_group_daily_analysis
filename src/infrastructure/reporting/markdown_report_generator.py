"""多平台通用 Markdown 报告生成器 (Markdown Report Generator)

负责根据领域层分析结果载荷，格式化并生成结构化 Markdown 文本报告。
支持不同平台的提及渲染风格（如 QQ 官方的 <@user_id> 真提及与 Telegram/Discord 等的昵称降级展示）。
"""

from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING

from ...shared.trace_context import TraceContext
from ...shared.type_guards import is_object_mapping, is_string_mapping
from ...utils.logger import logger
from .activity_report import ActivityReport
from .render_trace import render_span
from .summary_dashboard import SummaryBar, SummaryMetric, render_native_summary

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from pathlib import Path

    from ...domain.value_objects import AnalysisResultPayload, GroupStatistics
    from ..config.config_manager import ConfigManager
    from ..config.rendering_config import RenderingStrategyOptions
    from .templates import HTMLTemplates


MENTION_STYLE_QQ = "qq"
"""QQ 官方机器人：身份以 <@user_id> 真提及展示。"""

MENTION_STYLE_NAME = "name"
"""跨平台标准模式（Telegram / Discord 等无 @ 提及能力）：身份降级为昵称文本。"""


class MarkdownReportGenerator:
    """多平台 Markdown 报告生成器。

    支持根据不同平台的消息能力输出结构化 Markdown 报告或降级文本。
    """

    def __init__(
        self,
        config_manager: ConfigManager,
        html_templates: HTMLTemplates | None = None,
        render_semaphore: asyncio.Semaphore | None = None,
        data_dir: Path | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.html_templates = html_templates
        self.render_semaphore = render_semaphore
        self.data_dir = data_dir

    async def generate_markdown_report(
        self,
        analysis_result: AnalysisResultPayload,
        html_render_func: Callable[..., Awaitable[str | bytes | None]] | None = None,
        mention_style: str = MENTION_STYLE_NAME,
        summary_image_uploader: Callable[[bytes], Awaitable[str | None]] | None = None,
    ) -> tuple[str, str]:
        """生成结构化 Markdown 报告（含可选概览图）与备选降级报告。

        Args:
            analysis_result: 分析结果载荷。
            html_render_func: HTML 异步渲染函数。
            mention_style: 提及展示风格（'name' 为昵称文本，'qq' 为 QQ 官方真提及）。
            summary_image_uploader: 本地概览图的素材上传回调，返回同条 Markdown 可用的引用。

        Returns:
            tuple[str, str]: (主报告内容, 降级报告内容)
        """
        fallback_report = self._generate_markdown_report(
            analysis_result, mention_style=mention_style
        )
        if mention_style != MENTION_STYLE_QQ:
            return fallback_report, fallback_report

        enabled = self.config_manager.get_qq_official_t2i_summary_dashboard_enabled()
        if not enabled:
            return fallback_report, fallback_report

        dashboard = await self._generate_summary_dashboard(
            analysis_result, html_render_func, summary_image_uploader
        )
        if not dashboard:
            return fallback_report, fallback_report
        return (
            self._generate_markdown_report(
                analysis_result,
                summary_dashboard_url=dashboard,
                mention_style=mention_style,
            ),
            fallback_report,
        )

    async def _generate_summary_dashboard(
        self,
        analysis_result: AnalysisResultPayload,
        html_render_func: Callable[..., Awaitable[str | bytes | None]] | None,
        summary_image_uploader: Callable[[bytes], Awaitable[str | None]] | None,
    ) -> str | None:
        """准备概览图，失败时保留对应的文字统计。

        Args:
            analysis_result: 报告统计与正文。
            html_render_func: 原有 HTML 图片服务的渲染回调。
            summary_image_uploader: 原生 PNG 对应的 QQ 素材上传回调。

        Returns:
            HTML 服务的图片 URL 或 QQ 素材引用，失败返回 None。
        """
        stats = analysis_result["statistics"]
        activity = ActivityReport.from_stats(stats, self.get_hourly_counts(stats))
        # 日报整段显示，只有多日长报告的固定尺寸概览才单独选取高峰所在行。
        row = next(
            (r for r in activity.rows if activity.peak_date in r["dates"]),
            activity.rows[0],
        )
        chart_caption = (
            f"活跃图 · {row['caption']}" if row["caption"] else activity.period
        )
        hourly_counts = row["counts"]
        max_count = max(hourly_counts, default=0)
        chart_data: list[SummaryBar] = [
            {
                "hour": row["labels"][hour],
                "count": count,
                "height": (
                    max(2, round(count / max_count * 100))
                    if count > 0 and max_count > 0
                    else 0
                ),
            }
            for hour, count in enumerate(hourly_counts)
        ]
        metrics: list[SummaryMetric] = [
            {"value": self.format_metric(stats.message_count), "label": "消息"},
            {"value": self.format_metric(stats.participant_count), "label": "参与"},
            {"value": self.format_metric(stats.total_characters), "label": "字符"},
            {"value": self.format_metric(stats.emoji_count), "label": "表情"},
            {
                "value": self.format_peak_period(activity.peak_period),
                "label": "高峰",
            },
        ]
        if self.data_dir is not None:
            strategy = self.config_manager.get_t2i_rendering_strategies()[0]
            if strategy.get("render_service") == "typst":
                if summary_image_uploader is None:
                    return None
                return await self._upload_native_summary(
                    metrics, chart_data, strategy, summary_image_uploader, chart_caption
                )

        if not callable(html_render_func) or self.html_templates is None:
            return None
        html_content = self.html_templates.render_platform_template(
            "qq_official",
            "summary_dashboard.html",
            report_title="群聊日常分析",
            report_date=chart_caption,
            metrics=metrics,
            chart_data=chart_data,
        )
        if not html_content:
            return None

        options = {
            "type": "png",
            "omit_background": True,
            "full_page": False,
            "clip": {"x": 0, "y": 0, "width": 800, "height": 360},
            "animations": "disabled",
            "caret": "hide",
            "scale": "device",
            "device_scale_factor_level": "high",
            "timeout": 30000,
        }

        async def render() -> str | None:
            result = await html_render_func(html_content, {}, True, options)
            url = str(result or "").strip()
            if url.startswith(("http://", "https://")):
                return url
            logger.warning("[MarkdownReport] T2I 概览图未返回可公开访问的 URL")
            return None

        try:
            if self.render_semaphore is None:
                return await render()
            async with self.render_semaphore:
                return await render()
        except Exception as exc:
            logger.warning("[MarkdownReport] T2I 群聊概览图生成失败: %s", exc)
            return None

    async def _upload_native_summary(
        self,
        metrics: list[SummaryMetric],
        chart: list[SummaryBar],
        strategy: RenderingStrategyOptions,
        uploader: Callable[[bytes], Awaitable[str | None]],
        chart_caption: str,
    ) -> str | None:
        """生成原生概览图并上传为同条 Markdown 可引用的素材。

        Args:
            metrics: 五项格式化统计指标。
            chart: 当前统计窗口或高峰所在日的直方图数据。
            strategy: 优先级最高的原生渲染方案。
            chart_caption: 活跃图对应的日期或汇总说明。
            uploader: 平台素材上传回调，未返回引用时保留完整报告。

        Returns:
            QQ 素材引用，上传失败时返回 None。
        """
        data_dir = self.data_dir
        if data_dir is None:
            return None
        try:
            # 排队和编译共用时限，素材上传另设超时，避免阻塞文字报告。
            async with asyncio.timeout(strategy.get("timeout", 30000) / 1000):
                async with self.render_semaphore or asyncio.Semaphore(1):
                    image = await render_native_summary(
                        data_dir,
                        chart_caption,
                        metrics,
                        chart,
                        strategy.get("timeout", 30000) / 1000,
                    )
            async with render_span(
                "DISPATCH_REPORT", {"kind": "qq_summary_upload", "format": "image"}
            ) as span:
                async with asyncio.timeout(30):
                    reference = await uploader(image)
                valid = isinstance(reference, str) and bool(
                    re.fullmatch(r"qqbot-media://image/v1/[A-Za-z0-9_-]+", reference)
                )
                if span:
                    span["payload"]["success"] = valid
                    if not valid:
                        span["status"] = "warning"
                        span["payload"]["warning"] = (
                            "概览图上传失败，已保留完整文字报告"
                        )
                if not valid and (trace := TraceContext.current()):
                    trace.metadata["has_warnings"] = True
                return reference if valid else None
        except Exception as exc:
            if trace := TraceContext.current():
                trace.metadata["has_warnings"] = True
            logger.warning(
                "[MarkdownReport] Typst 概览图不可用，已保留完整文字报告: %s",
                type(exc).__name__,
            )
            return None

    def _collect_identity_names(
        self, analysis_result: AnalysisResultPayload
    ) -> dict[str, str]:
        """收集 user_id -> 展示昵称映射，供无 @ 能力的平台降级展示身份。"""
        names: dict[str, str] = {}

        def remember(user_id: object, name: object) -> None:
            normalized_id = str(user_id or "").strip().strip("[]")
            normalized_name = str(name or "").strip()
            if normalized_id and normalized_name and normalized_name != normalized_id:
                names.setdefault(normalized_id, normalized_name)

        user_analysis = analysis_result.get("user_analysis") or {}
        for user_id, user_data in user_analysis.items():
            if is_string_mapping(user_data):
                for key in ("nickname", "name", "card"):
                    if user_data.get(key):
                        remember(user_id, user_data.get(key))
                        break

        for title in analysis_result.get("user_titles", []) or []:
            remember(getattr(title, "user_id", None), getattr(title, "name", None))

        stats = analysis_result.get("statistics")
        for golden_quote in stats.golden_quotes:
            remember(
                getattr(golden_quote, "user_id", None),
                getattr(golden_quote, "sender", None),
            )

        return names

    # 平台用户 ID 的长度下限：QQ(6~11 位) / Telegram(≤10 位) 等平台的 ID 都是 6 位以上数字，
    # 用它把「裸数字身份引用」与正文里的普通统计数字（如消息总数 1234）区分开。
    _MIN_BARE_ID_LENGTH = 6

    # 身份引用匹配：显式形式 [id] / <@id>，以及裸数字 ID（长度下限见 _MIN_BARE_ID_LENGTH）。
    _IDENTITY_REF_RE = re.compile(
        r"\[([^\[\]]+)\]|<@([^<>]+)>|(?<![A-Za-z0-9_[<])(\d+)(?![A-Za-z0-9_>])"
    )

    @classmethod
    def _render_identity_names(cls, text: str | None, names: dict[str, str]) -> str:
        """把文本里的用户引用替换为昵称。

        支持两类明确的引用：`[id]`、`<@id>` 形式，以及长度 >= _MIN_BARE_ID_LENGTH 的
        纯数字裸 ID。单次遍历原文完成替换，避免二次替换与误替换。
        """

        def replace(match: re.Match[str]) -> str:
            explicit = match.group(1) or match.group(2)
            user_id = explicit or match.group(3)
            if user_id not in names:
                return match.group(0)
            if explicit is None and len(user_id) < cls._MIN_BARE_ID_LENGTH:
                return match.group(0)
            return names[user_id]

        return cls._IDENTITY_REF_RE.sub(replace, str(text or "")).strip()

    def _generate_markdown_report(
        self,
        analysis_result: AnalysisResultPayload,
        summary_dashboard_url: str | None = None,
        mention_style: str = MENTION_STYLE_QQ,
    ) -> str:
        """生成 Markdown 报告主体内容。"""
        stats = analysis_result["statistics"]
        topics = analysis_result["topics"]
        user_titles = analysis_result["user_titles"]

        plain_names = mention_style == MENTION_STYLE_NAME
        identity_names = (
            self._collect_identity_names(analysis_result) if plain_names else {}
        )

        def render_mention(user_id: str | int | None) -> str:
            if not plain_names:
                return self.mention(user_id)
            normalized = str(user_id or "").strip().strip("[]")
            return identity_names.get(normalized, normalized) if normalized else ""

        def render_mentions(user_ids: Sequence[str | int | None]) -> str:
            if not plain_names:
                return self.mentions(user_ids)
            rendered = [render_mention(user_id) for user_id in user_ids]
            return "、".join(dict.fromkeys(name for name in rendered if name))

        def render_text(text: str | None) -> str:
            if not plain_names:
                return self.render_identity_text(text or "", analysis_result)
            return self._render_identity_names(text, identity_names)

        activity = ActivityReport.from_stats(stats, self.get_hourly_counts(stats))
        if summary_dashboard_url:
            width, height = (
                (940, 423)
                if summary_dashboard_url.startswith("qqbot-media://")
                else (800, 360)
            )
            lines = [
                f"![群聊分析概览 #{width}px #{height}px]({summary_dashboard_url})",
                activity.period,
                "",
            ]
        else:
            lines = [
                "# 🎯 群聊日常分析报告",
                f"📅 {activity.period}",
                "",
                "## 📊 基础统计",
                f"- **消息总数**：{stats.message_count}",
                f"- **参与人数**：{stats.participant_count}",
                f"- **总字符数**：{stats.total_characters}",
                f"- **表情数量**：{stats.emoji_count}",
                f"- **最活跃时段**：{activity.peak}",
                "",
            ]
            activity_chart = self.build_activity_chart(stats)
            if activity_chart:
                lines.extend(activity_chart)
                lines.append("")

        topics = topics[: self.config_manager.get_max_topics()]
        if topics:
            lines.append("## 💬 热门话题")
        for index, topic in enumerate(topics, 1):
            topic_name = render_text(topic.topic)
            lines.append(f"### {index}. {topic_name}")
            contributor_ids = list(topic.contributor_ids or [])
            mentions = render_mentions(contributor_ids)
            if mentions:
                lines.append(f"**参与者**：{mentions}")
            detail = render_text(topic.detail)
            if detail:
                lines.append(detail)
            lines.append("")

        user_titles = user_titles[: self.config_manager.get_max_user_titles()]
        if user_titles:
            lines.append("## 🏆 群友称号")
        for title in user_titles:
            mention = render_mention(title.user_id)
            title_text = render_text(title.title)
            mbti = f" · {title.mbti}" if title.mbti else ""
            prefix = f"{mention} — " if mention else ""
            lines.append(f"- {prefix}**{title_text}**{mbti}")
            reason = render_text(title.reason)
            if reason:
                lines.append(f"  > {reason}")
        if user_titles:
            lines.append("")

        quotes = stats.golden_quotes[: self.config_manager.get_max_golden_quotes()]
        if quotes:
            lines.append("## 💬 群圣经")
        for index, golden_quote in enumerate(quotes, 1):
            quote_content = render_text(golden_quote.content)
            mention = render_mention(golden_quote.user_id)
            attribution = f" — {mention}" if mention else ""
            lines.append(f"- **{index}. {quote_content}**{attribution}")
            reason = render_text(golden_quote.reason)
            if reason:
                lines.append(f"  > {reason}")
            lines.append("")

        return "\n".join(lines).strip()

    @staticmethod
    def format_metric(value: int | float | str | bytes | bytearray | None) -> str:
        """格式化数字指标，支持 K/M 紧凑展示。"""
        try:
            if isinstance(value, (int, float, str, bytes, bytearray)):
                number = max(0, int(value))
            else:
                number = 0
        except (TypeError, ValueError):
            return "0"
        if number >= 1_000_000:
            formatted = f"{number / 1_000_000:.1f}".rstrip("0").rstrip(".")
            return f"{formatted}M"
        if number >= 10_000:
            formatted = f"{number / 1_000:.1f}".rstrip("0").rstrip(".")
            return f"{formatted}K"
        return f"{number:,}"

    @staticmethod
    def format_peak_period(value: str | None) -> str:
        """格式化高峰时间段。"""
        text = str(value or "").strip()
        match = re.fullmatch(r"(\d{1,2}):00\s*[-~—至]\s*(\d{1,2}):00", text)
        if match:
            return f"{int(match.group(1)):02d}–{int(match.group(2)):02d}"
        return text or "—"

    @classmethod
    def build_activity_chart(
        cls, stats: GroupStatistics | None, bar_width: int = 12
    ) -> list[str]:
        """按每行实际钟点构建字符柱状图。"""
        if stats is None:
            return []
        activity = ActivityReport.from_stats(stats, cls.get_hourly_counts(stats))
        max_count = activity.maximum
        if not any(any(row["counts"]) for row in activity.rows):
            return []

        effective_width = max(1, int(bar_width))
        lines = ["## ⏰ 活跃时间分布"]
        for row in activity.rows:
            if row["caption"]:
                lines.extend(("", row["caption"], ""))
            for hour, count in enumerate(row["counts"]):
                if (
                    not row["caption"]
                    and row["dates"][hour]
                    and (hour == 0 or row["dates"][hour] != row["dates"][hour - 1])
                ):
                    lines.extend(("", row["dates"][hour], ""))
                blocks = (count * effective_width + max_count - 1) // max_count
                bar = "█" * blocks if count else "—"
                start = row["periods"][hour].split("-")[0]
                lines.append(f"- {start}　{bar}　{count}")
        return lines

    @staticmethod
    def get_hourly_counts(stats: GroupStatistics | None) -> list[int]:
        """从统计对象中解析 24 小时活跃度数组。"""
        if stats is None:
            return [0] * 24
        activity_viz = getattr(stats, "activity_visualization", None)
        if activity_viz is None:
            return [0] * 24
        raw_activity = getattr(activity_viz, "hourly_activity", None)
        if not is_object_mapping(raw_activity):
            return [0] * 24

        hourly_counts: list[int] = []
        for hour in range(24):
            raw_count = raw_activity.get(hour, raw_activity.get(str(hour), 0))
            try:
                count = max(0, int(str(raw_count or 0)))
            except (TypeError, ValueError):
                count = 0
            hourly_counts.append(count)
        return hourly_counts

    @staticmethod
    def mention(user_id: str | int | None) -> str:
        """生成 QQ 官方提及标签 <@user_id>。"""
        normalized = str(user_id or "").strip().strip("[]")
        return f"<@{normalized}>" if normalized else ""

    @classmethod
    def mentions(cls, user_ids: Sequence[str | int | None]) -> str:
        """批量生成 QQ 官方提及标签。"""
        unique_ids = list(
            dict.fromkeys(
                str(user_id or "").strip().strip("[]")
                for user_id in user_ids
                if str(user_id or "").strip().strip("[]")
            )
        )
        return " ".join(cls.mention(user_id) for user_id in unique_ids)

    @classmethod
    def render_identity_text(
        cls, text: str, analysis_result: AnalysisResultPayload
    ) -> str:
        """将文本中的用户 ID 或唯一昵称安全转换为 QQ 官方提及格式。"""
        source = str(text or "")
        user_analysis = analysis_result.get("user_analysis") or {}
        id_to_names: dict[str, set[str]] = {}

        for user_id, user_data in user_analysis.items():
            normalized_id = str(user_id or "").strip()
            if not normalized_id:
                continue
            names: set[str] = set()
            if is_string_mapping(user_data):
                for key in ("nickname", "name", "card"):
                    name = str(user_data.get(key, "") or "").strip()
                    if name and name != normalized_id:
                        names.add(name)
            id_to_names[normalized_id] = names

        for title in analysis_result.get("user_titles", []) or []:
            user_id = str(title.user_id or "").strip()
            name = str(title.name or "").strip()
            if user_id:
                id_to_names.setdefault(user_id, set())
                if name and name != user_id:
                    id_to_names[user_id].add(name)

        stats = analysis_result.get("statistics")
        if stats:
            for golden_quote in stats.golden_quotes or []:
                user_id = str(golden_quote.user_id or "").strip()
                name = str(golden_quote.sender or "").strip()
                if user_id:
                    id_to_names.setdefault(user_id, set())
                    if name and name != user_id:
                        id_to_names[user_id].add(name)

        placeholders: dict[str, str] = {}

        def protect_mention(match: re.Match[str]) -> str:
            key = f"\x00QQMENTION{len(placeholders)}\x00"
            placeholders[key] = match.group(0)
            return key

        source = re.sub(r"<@[A-Za-z0-9_-]+>", protect_mention, source)
        for user_id in sorted(id_to_names, key=len, reverse=True):
            mention = cls.mention(user_id)
            source = re.sub(rf"\[{re.escape(user_id)}\]", mention, source)
            source = re.sub(r"<@[A-Za-z0-9_-]+>", protect_mention, source)
            source = re.sub(
                rf"(?<![A-Za-z0-9_-]){re.escape(user_id)}(?![A-Za-z0-9_-])",
                mention,
                source,
            )
            source = re.sub(r"<@[A-Za-z0-9_-]+>", protect_mention, source)

        source = re.sub(r"<@[A-Za-z0-9_-]+>", protect_mention, source)
        name_to_ids: dict[str, set[str]] = {}
        for user_id, names in id_to_names.items():
            for name in names:
                if name:
                    name_to_ids.setdefault(name, set()).add(user_id)
        for name in sorted(name_to_ids, key=len, reverse=True):
            matched_ids = name_to_ids[name]
            # 仅当昵称唯一映射到单一 user_id 时才做安全替换，多义词保持原样避免误删
            if len(matched_ids) == 1:
                mention_str = cls.mention(next(iter(matched_ids)))
                # 保护非单词字符边界
                pattern = (
                    rf"(?<![\w\u4e00-\u9fa5]){re.escape(name)}(?![\w\u4e00-\u9fa5])"
                )
                source = re.sub(pattern, mention_str, source)
                source = re.sub(r"<@[A-Za-z0-9_-]+>", protect_mention, source)

        for placeholder, mention in placeholders.items():
            source = source.replace(placeholder, mention)
        return source.strip()
