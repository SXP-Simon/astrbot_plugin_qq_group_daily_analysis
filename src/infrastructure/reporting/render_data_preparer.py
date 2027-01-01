"""
渲染数据准备器 (Render Data Preparer)

负责组装 Jinja2 模板渲染所需的完整数据字典，包括：
- 用户身份信息脱敏（支持 hide_user_names 与导出 JSON 净化）
- 用户引用气泡胶囊与纯头像渲染
- 话题、金句、称号与聊天质量数据的上下文格式化
- 图表数据与 CDN 镜像静态资源的路径注入
"""

from __future__ import annotations

import asyncio
import copy
import html
import json
import re
from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import TYPE_CHECKING, TypedDict

from markupsafe import Markup

from ...domain.value_objects import QualityReview
from ...shared.report_language import (
    format_report_date,
    resolve_report_language,
)
from ...shared.type_guards import (
    is_object_collection,
    is_object_list,
    is_string_mapping,
)
from ...utils.logger import logger
from .activity_report import ActivityReport
from .display_names import (
    is_placeholder_display_name,
    normalize_display_name,
    resolve_lark_names,
)
from .profile_mappings import resolve_profile_info

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from ...domain.value_objects import (
        AnalysisResultPayload,
        GoldenQuote,
        SummaryTopic,
        UserTitle,
    )
    from ...domain.value_objects.analysis_results import HourlyChartPoint
    from ..config.config_manager import ConfigManager
    from ..config.rendering_config import FontMode, RenderingResourceConfig
    from ..visualization.activity_charts import ActivityVisualizer
    from .avatar_service import AvatarService
    from .templates import HTMLTemplates


class TemplateResourceContext(TypedDict):
    """主模板与组件共同使用的资源地址及展示选项。"""

    hide_user_names: bool
    report_language: str | None
    t2i_font_source: str
    t2i_font_mode: FontMode
    t2i_google_fonts_mirror: str
    t2i_gstatic_mirror: str
    t2i_atri_font_mirror: str
    t2i_miku_assets_mirror: str
    t2i_deepseek_maid_assets_mirror: str
    t2i_maria_assets_mirror: str
    t2i_npm_mirror: str
    cdn_assets_base: str


class RenderTemplateContext(TemplateResourceContext):
    """完成数据准备后传给主模板的固定字段契约。"""

    peak_date: str
    peak_period: str
    activity_period: str
    current_date: str
    current_datetime: str
    message_count: int
    participant_count: int
    total_characters: int
    emoji_count: int
    most_active_period: str
    topics_html: str
    titles_html: str
    quotes_html: str
    hourly_chart_html: str
    chat_quality_html: str
    total_tokens: int
    prompt_tokens: int
    completion_tokens: int
    avatar_reuse_registry: dict[str, str]
    avatar_reuse_aliases: dict[str, str]


class RenderDataPreparer:
    """模板渲染数据准备与安全脱敏服务。"""

    def __init__(
        self,
        config_manager: ConfigManager,
        avatar_service: AvatarService,
        html_templates: HTMLTemplates,
        activity_visualizer: ActivityVisualizer,
        profile_asset_manifest: dict[str, dict[str, dict[str, object]]] | None = None,
    ):
        """初始化渲染数据准备器。

        Args:
            config_manager: 配置管理器。
            avatar_service: 用户头像处理服务。
            html_templates: HTML 模板引擎。
            activity_visualizer: 活跃度图表生成器。
            profile_asset_manifest: 人格静态资源清单。
        """
        self.config_manager = config_manager
        self.avatar_service = avatar_service
        self.html_templates = html_templates
        self.activity_visualizer = activity_visualizer
        self.profile_asset_manifest = profile_asset_manifest or {}

    def get_profile_mapping_overrides(self) -> dict[str, dict[str, dict[str, object]]]:
        """解析用户配置的人格映射覆盖项。"""
        raw = self.config_manager.get_profile_mapping_config() or ""
        if not raw:
            return {}

        try:
            data = json.loads(raw)
            if is_string_mapping(data):
                return {
                    mode: {
                        code: item
                        for code, item in entries.items()
                        if is_string_mapping(item)
                    }
                    for mode, entries in data.items()
                    if is_string_mapping(entries)
                }
        except Exception as e:
            logger.warning(f"人格映射配置 JSON 解析失败，已回退到默认映射: {e}")
        return {}

    def sanitize_analysis_result_for_export(
        self, analysis_result: AnalysisResultPayload
    ) -> dict[str, object]:
        """导出 HTML Sidecar JSON 前脱敏敏感身份信息。

        Args:
            analysis_result: 原始分析结果字典。

        Returns:
            脱敏后的纯净数据字典。
        """
        raw_sanitized = self.to_plain_export_data(copy.deepcopy(analysis_result))
        sanitized: dict[str, object] = (
            raw_sanitized if is_string_mapping(raw_sanitized) else {}
        )
        sanitized["user_analysis"] = {}
        topics = sanitized.get("topics")
        if is_object_list(topics):
            for topic in topics:
                if not is_string_mapping(topic):
                    continue
                topic["contributors"] = []
                topic["contributor_ids"] = []
        user_titles = sanitized.get("user_titles")
        if is_object_list(user_titles):
            for title in user_titles:
                if not is_string_mapping(title):
                    continue
                title["name"] = ""
                title["user_id"] = ""
        stats = sanitized.get("statistics")
        if is_string_mapping(stats):
            quotes = stats.get("golden_quotes")
            if is_object_list(quotes):
                for golden_quote in quotes:
                    if not is_string_mapping(golden_quote):
                        continue
                    golden_quote["sender"] = ""
                    golden_quote["user_id"] = ""

            activity_visualization = stats.get("activity_visualization")
            if is_string_mapping(activity_visualization):
                activity_visualization["user_activity_ranking"] = []

        sanitized_data = self.sanitize_export_identity_text(sanitized, analysis_result)
        if is_string_mapping(sanitized_data):
            return sanitized_data
        return sanitized

    @classmethod
    def to_plain_export_data(cls, value: object) -> object:
        """递归转换领域模型为普通字典与列表。

        Args:
            value: 任意输入对象。

        Returns:
            JSON 兼容的纯原生结构。
        """
        to_dict_fn = getattr(value, "to_dict", None)
        if callable(to_dict_fn):
            return cls.to_plain_export_data(to_dict_fn())
        if is_dataclass(value) and not isinstance(value, type):
            return cls.to_plain_export_data(asdict(value))
        if is_string_mapping(value):
            return {key: cls.to_plain_export_data(item) for key, item in value.items()}
        if is_object_collection(value):
            return [cls.to_plain_export_data(item) for item in value]
        return value

    def sanitize_export_identity_text(
        self, value: object, analysis_result: AnalysisResultPayload
    ) -> object:
        """从导出的文本字段中去除用户名称与 ID。

        Args:
            value: 输入的文本或容器。
            analysis_result: 包含用户名单的原始分析字典。

        Returns:
            去除用户标识后的结构。
        """
        if isinstance(value, str):
            return self.sanitize_identity_text(value, analysis_result, True)
        if is_string_mapping(value):
            return {
                key: self.sanitize_export_identity_text(item, analysis_result)
                for key, item in value.items()
            }
        if is_object_list(value):
            return [
                self.sanitize_export_identity_text(item, analysis_result)
                for item in value
            ]
        return value

    def _build_resource_context(
        self,
        environment: str | None,
        resources: RenderingResourceConfig | None,
        font_mode: FontMode,
        hide_user_names: bool,
    ) -> tuple[TemplateResourceContext, str]:
        """同步固定本次渲染资源，供主模板、子模板与人格图片共享。

        Args:
            environment: 当前轮次的资源环境。
            resources: 当前方案明确指定的资源地址快照。
            font_mode: 当前轮次的字体加载方式。
            hide_user_names: 是否隐藏用户姓名。

        Returns:
            模板共用资源上下文和人格图片需要的 CDN 根地址。
        """
        # 在首次异步等待前固定资源地址，主模板与所有组件共用这一快照。
        if resources is not None:
            cdn_base_url = resources["cdn_base_url"]
            google_fonts = resources["google_fonts"]
            gstatic = resources["gstatic"]
            assets_base_url = self.config_manager.get_template_assets_base_url(
                environment, cdn_base_url=cdn_base_url
            )
            atri_mirror = self.config_manager.get_t2i_atri_font_mirror(
                environment, cdn_base_url=cdn_base_url
            )
        else:
            assets_base_url = (
                self.config_manager.get_template_assets_base_url(environment)
                if environment
                else self.config_manager.get_template_assets_base_url()
            )
            cdn_base_url = (
                self.config_manager.get_t2i_cdn_base_url(environment)
                if environment
                else self.config_manager.get_t2i_cdn_base_url()
            )
            google_fonts = (
                self.config_manager.get_t2i_google_fonts_mirror(environment)
                if environment
                else self.config_manager.get_t2i_google_fonts_mirror()
            )
            gstatic = (
                self.config_manager.get_t2i_gstatic_mirror(environment)
                if environment
                else self.config_manager.get_t2i_gstatic_mirror()
            )
            atri_mirror = (
                self.config_manager.get_t2i_atri_font_mirror(environment)
                if environment
                else self.config_manager.get_t2i_atri_font_mirror()
            )
        report_language = resolve_report_language(self.config_manager)
        common_context: TemplateResourceContext = {
            "hide_user_names": hide_user_names,
            "report_language": report_language,
            "t2i_font_source": environment or self.config_manager.get_t2i_font_source(),
            "t2i_font_mode": font_mode,
            "t2i_google_fonts_mirror": google_fonts,
            "t2i_gstatic_mirror": gstatic,
            "t2i_atri_font_mirror": atri_mirror,
            "t2i_miku_assets_mirror": f"{assets_base_url}/HatsuneMiku",
            "t2i_deepseek_maid_assets_mirror": f"{assets_base_url}/deepseek_maid",
            "t2i_maria_assets_mirror": f"{assets_base_url}/maria",
            "t2i_npm_mirror": f"{cdn_base_url}/npm",
            "cdn_assets_base": assets_base_url,
        }

        return common_context, cdn_base_url

    def _render_chat_quality(
        self,
        review: QualityReview | dict[str, object] | None,
        analysis_result: AnalysisResultPayload,
        template_theme: str | None,
        common_context: TemplateResourceContext,
    ) -> str:
        """独立准备聊天质量组件，并在匿名模式下净化所有评价文本。

        Args:
            review: 领域质量评价或旧版字典数据。
            analysis_result: 包含质量评价及用户名单的领域结果。
            template_theme: 当前报告主题。
            common_context: 本次渲染固定的资源与展示选项。

        Returns:
            质量评价组件 HTML；没有评价时返回空字符串。
        """
        if not review:
            return ""
        review_data = review.to_dict() if isinstance(review, QualityReview) else review
        hide_names = common_context["hide_user_names"]
        if hide_names or any(
            uid.startswith(("ou_", "cli_"))
            for uid in analysis_result.get("user_analysis") or {}
        ):
            dimensions = review_data.get("dimensions", [])
            review_data = {
                **review_data,
                "title": self.sanitize_identity_text(
                    str(review_data.get("title", "")), analysis_result, hide_names
                ),
                "subtitle": self.sanitize_identity_text(
                    str(review_data.get("subtitle", "")), analysis_result, hide_names
                ),
                "summary": self.sanitize_identity_text(
                    str(review_data.get("summary", "")), analysis_result, hide_names
                ),
                "dimensions": [
                    {
                        **dimension,
                        "name": self.sanitize_identity_text(
                            str(dimension.get("name", "")), analysis_result, hide_names
                        ),
                        "comment": self.sanitize_identity_text(
                            str(dimension.get("comment", "")),
                            analysis_result,
                            hide_names,
                        ),
                    }
                    for dimension in (dimensions if is_object_list(dimensions) else [])
                    if is_string_mapping(dimension)
                ],
            }
        rendered = self.html_templates.render_template(
            "chat_quality_item.html",
            template_theme=template_theme,
            **review_data,
            **common_context,
        )
        logger.debug(f"聊天质量锐评HTML生成完成，长度: {len(rendered)}")
        return rendered

    @staticmethod
    def _collect_avatar_user_ids(
        topics: Sequence[SummaryTopic],
        user_titles: Sequence[UserTitle],
        golden_quotes: Sequence[GoldenQuote],
        user_analysis: Mapping[str, object] | None,
        hide_user_names: bool,
        rich_title_mentions: bool = False,
        extended_ids: bool = False,
    ) -> set[str]:
        """收集本次展示内容需要的头像，区分匿名贡献者及普通文本引用。

        Args:
            topics: 已按展示上限截取的话题。
            user_titles: 已按展示上限截取的用户称号。
            golden_quotes: 已按展示上限截取的金句。
            user_analysis: 用于确认文本引用身份的用户活动字典。
            hide_user_names: 是否只为贡献者和成员引用展示头像。
            rich_title_mentions: 是否额外为称号理由中的成员引用收集头像。
            extended_ids: 是否识别含字母、下划线或连字符的成员编号。

        Returns:
            去重后的头像用户 ID 集合。
        """
        avatar_user_ids: set[str] = set()
        known_user_ids = {
            str(user_id).strip()
            for user_id in (user_analysis or {})
            if str(user_id).strip()
        }
        for title in user_titles:
            user_id = str(title.user_id or "").strip()
            if user_id:
                avatar_user_ids.add(user_id)
        for golden_quote in golden_quotes:
            user_id = str(golden_quote.user_id or "").strip()
            if user_id:
                avatar_user_ids.add(user_id)
        mention_sources: list[str] = []
        for topic in topics:
            if hide_user_names:
                avatar_user_ids.update(
                    str(user_id).strip()
                    for user_id in (topic.contributor_ids or [])
                    if str(user_id).strip()
                )
            mention_sources.append(str(topic.detail or ""))
        for quote in golden_quotes:
            mention_sources.extend((quote.content, quote.reason))
        if hide_user_names or rich_title_mentions:
            mention_sources.extend(str(title.reason or "") for title in user_titles)
        pattern = (
            r"[A-Za-z0-9_-]+"
            if extended_ids or hide_user_names
            else r"\[([A-Za-z0-9_-]{1,128})\]"
        )
        for source in mention_sources:
            avatar_user_ids.update(
                known_user_ids.intersection(re.findall(pattern, source or ""))
            )
        return avatar_user_ids

    async def prepare_render_data(
        self,
        analysis_result: AnalysisResultPayload,
        template_theme: str | None = None,
        chart_template: str = "activity_chart.html",
        avatar_url_getter: Callable[[str], Awaitable[str | None]] | None = None,
        nickname_getter: Callable[[str], Awaitable[str | None]] | None = None,
        avatar_cache_namespace: str | None = None,
        hide_user_names: bool = False,
        allow_alphanumeric_user_ids: bool = False,
        environment: str | None = None,
        resources: RenderingResourceConfig | None = None,
        font_mode: FontMode = "network",
        rich_title_mentions: bool = False,
    ) -> RenderTemplateContext:
        """组装模板引擎所需的完整数据字典。

        Args:
            analysis_result: 分析结果对象字典。
            template_theme: 模板主题名称。
            chart_template: 活跃度图表子模板。
            avatar_url_getter: 头像 URL 异步获取回调。
            nickname_getter: 用户昵称异步获取回调。
            avatar_cache_namespace: 平台隔离的头像缓存命名空间。
            hide_user_names: 是否匿名化渲染（纯头像模式）。
            allow_alphanumeric_user_ids: 是否允许字母数字用户 ID 识别。
            rich_title_mentions: 是否在称号理由中显示带头像的成员引用。
            environment: 当前渲染方案的资源环境，省略时采用第一优先级方案。
            resources: 当前轮次的资源地址快照，相同环境也可使用不同地址。
            font_mode: 图片T2I的字体加载方式；独立 HTML 导出保持在线字体。

        Returns:
            包含全量模板渲染变量的强类型上下文。

        Raises:
            KeyError: 分析结果缺少统计信息或其他必需字段。
        """
        stats = analysis_result["statistics"]
        topics = analysis_result["topics"]
        user_titles = analysis_result["user_titles"]
        common_context, cdn_base_url = self._build_resource_context(
            environment, resources, font_mode, hide_user_names
        )
        report_language = common_context["report_language"]

        max_topics = self.config_manager.get_max_topics()
        topics_list: list[dict[str, object]] = []
        user_analysis = analysis_result.get("user_analysis")
        avatar_reuse_registry: dict[str, str] = {}
        avatar_reuse_aliases: dict[str, str] = {}

        max_user_titles = self.config_manager.get_max_user_titles()
        max_golden_quotes = self.config_manager.get_max_golden_quotes()
        avatar_user_ids = self._collect_avatar_user_ids(
            topics[:max_topics],
            user_titles[:max_user_titles],
            stats.golden_quotes[:max_golden_quotes],
            user_analysis,
            hide_user_names,
            rich_title_mentions,
            allow_alphanumeric_user_ids,
        )
        if avatar_user_ids:
            await asyncio.gather(
                *(
                    self.avatar_service.get_user_avatar(
                        user_id, avatar_url_getter, avatar_cache_namespace
                    )
                    for user_id in avatar_user_ids
                )
            )

        for i, topic in enumerate(topics[:max_topics], 1):
            processed_detail = await self.render_mentions(
                topic.detail,
                avatar_url_getter,
                nickname_getter,
                user_analysis,
                avatar_cache_namespace,
                avatar_reuse_registry,
                avatar_reuse_aliases,
                hide_user_names=hide_user_names,
                allow_alphanumeric_user_ids=allow_alphanumeric_user_ids,
            )
            if hide_user_names:
                contributors = await self.render_avatar_only_ids(
                    topic.contributor_ids or [],
                    avatar_url_getter,
                    avatar_cache_namespace,
                    avatar_reuse_registry,
                    avatar_reuse_aliases,
                )
            else:
                contributors = "、".join(
                    normalize_display_name(resolve_lark_names(name, user_analysis))
                    for name in topic.contributors
                )
            topics_list.append(
                {
                    "index": i,
                    "topic": {
                        "topic": self.sanitize_identity_text(
                            topic.topic, analysis_result, hide_user_names
                        )
                    },
                    "contributors": contributors,
                    "detail": processed_detail,
                }
            )

        topics_html = (
            self.html_templates.render_template(
                "topic_item.html",
                template_theme=template_theme,
                topics=topics_list,
                **common_context,
            )
            if topics_list
            else ""
        )
        logger.debug(f"话题HTML生成完成，长度: {len(topics_html)}")

        titles_list: list[dict[str, object]] = []
        profile_mode = self.config_manager.get_profile_display_mode()
        profile_mapping_overrides = self.get_profile_mapping_overrides()
        for title in user_titles[:max_user_titles]:
            user_id = str(title.user_id)
            avatar_data = await self.avatar_service.get_user_avatar(
                user_id, avatar_url_getter, avatar_cache_namespace
            )
            self.avatar_service.register_reusable_avatar(
                avatar_data,
                avatar_reuse_registry,
                avatar_reuse_aliases,
                avatar_key=self.avatar_service.get_avatar_cache_key(
                    user_id, avatar_cache_namespace
                ),
            )
            profile_info = resolve_profile_info(
                title.mbti,
                profile_mode,
                profile_mapping_overrides,
                self.profile_asset_manifest,
                self.config_manager,
                cdn_base_url=cdn_base_url,
            )
            title_reason = title.reason
            if hide_user_names or rich_title_mentions:
                title_reason = await self.render_mentions(
                    title.reason,
                    avatar_url_getter,
                    nickname_getter,
                    user_analysis,
                    avatar_cache_namespace,
                    avatar_reuse_registry,
                    avatar_reuse_aliases,
                    hide_user_names=hide_user_names,
                    allow_alphanumeric_user_ids=allow_alphanumeric_user_ids,
                )
            title_data: dict[str, object] = {
                "name": ""
                if hide_user_names
                else normalize_display_name(
                    resolve_lark_names(title.name, user_analysis)
                ),
                "title": self.sanitize_identity_text(
                    title.title, analysis_result, hide_user_names
                ),
                "mbti": title.mbti,
                "reason": title_reason,
                "avatar_data": avatar_data,
            }
            title_data.update(profile_info)
            titles_list.append(title_data)

        titles_html = (
            self.html_templates.render_template(
                "user_title_item.html",
                template_theme=template_theme,
                titles=titles_list,
                **common_context,
            )
            if titles_list
            else ""
        )
        logger.debug(f"用户称号HTML生成完成，长度: {len(titles_html)}")

        quotes_list: list[dict[str, object]] = []
        for golden_quote in stats.golden_quotes[:max_golden_quotes]:
            quote_user_id = str(golden_quote.user_id) if golden_quote.user_id else None
            avatar_url = (
                await self.avatar_service.get_user_avatar(
                    quote_user_id,
                    avatar_url_getter,
                    avatar_cache_namespace,
                )
                if quote_user_id
                else None
            )
            if quote_user_id:
                self.avatar_service.register_reusable_avatar(
                    avatar_url,
                    avatar_reuse_registry,
                    avatar_reuse_aliases,
                    avatar_key=self.avatar_service.get_avatar_cache_key(
                        quote_user_id, avatar_cache_namespace
                    ),
                )
            processed_reason = await self.render_mentions(
                golden_quote.reason,
                avatar_url_getter,
                nickname_getter,
                user_analysis,
                avatar_cache_namespace,
                avatar_reuse_registry,
                avatar_reuse_aliases,
                hide_user_names=hide_user_names,
                allow_alphanumeric_user_ids=allow_alphanumeric_user_ids,
            )
            quotes_list.append(
                {
                    "content": self.sanitize_identity_text(
                        golden_quote.content, analysis_result, hide_user_names
                    ),
                    "sender": ""
                    if hide_user_names
                    else normalize_display_name(
                        resolve_lark_names(golden_quote.sender, user_analysis)
                    ),
                    "reason": processed_reason,
                    "avatar_url": avatar_url,
                }
            )

        quotes_html = (
            self.html_templates.render_template(
                "quote_item.html",
                template_theme=template_theme,
                quotes=quotes_list,
                **common_context,
            )
            if quotes_list
            else ""
        )
        logger.debug(f"金句HTML生成完成，长度: {len(quotes_html)}")

        activity = ActivityReport.from_stats(stats, language=report_language)
        charts: list[str] = []
        for row in activity.rows:
            if row["date"]:
                # 逐柱保留顺序；按钟点转字典会覆盖跨日窗口的第一根柱子。
                chart_data: list[HourlyChartPoint] = [
                    {
                        "hour": int(label),
                        "date": date,
                        "period": period,
                        "count": count,
                        "percentage": round(count * 100 / activity.maximum, 1),
                    }
                    for label, date, period, count in zip(
                        row["labels"],
                        row["dates"],
                        row["periods"],
                        row["counts"],
                        strict=True,
                    )
                ]
            else:
                chart_data = self.activity_visualizer.get_hourly_chart_data(
                    dict(enumerate(row["counts"]))
                )
            caption = row["caption"]
            chart = self.html_templates.render_template(
                chart_template,
                template_theme=template_theme,
                chart_data=chart_data,
                chart_date=row["date"],
                chart_period=caption or activity.period,
                **common_context,
            )
            if row["date"]:
                heading = (
                    f'<div class="activity-date">{caption}</div>' if caption else ""
                )
                chart = f'<section data-activity-date="{row["date"]}">{heading}{chart}</section>'
            charts.append(chart)
        hourly_chart_html = "".join(charts)
        logger.debug(f"活跃度图表HTML生成完成，长度: {len(hourly_chart_html)}")

        review = analysis_result.get("chat_quality_review") or stats.chat_quality_review
        chat_quality_html = self._render_chat_quality(
            review, analysis_result, template_theme, common_context
        )

        render_data: RenderTemplateContext = {
            **common_context,
            "current_date": format_report_date(report_language, activity.date),
            "peak_date": activity.peak_date,
            "peak_period": activity.peak_period,
            "activity_period": activity.period,
            "current_datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "message_count": stats.message_count,
            "participant_count": stats.participant_count,
            "total_characters": stats.total_characters,
            "emoji_count": stats.emoji_count,
            "most_active_period": activity.peak,
            "topics_html": topics_html,
            "titles_html": titles_html,
            "quotes_html": quotes_html,
            "hourly_chart_html": hourly_chart_html,
            "chat_quality_html": chat_quality_html,
            "total_tokens": (
                stats.token_usage.total_tokens if stats.token_usage.total_tokens else 0
            ),
            "prompt_tokens": (
                stats.token_usage.prompt_tokens
                if stats.token_usage.prompt_tokens
                else 0
            ),
            "completion_tokens": (
                stats.token_usage.completion_tokens
                if stats.token_usage.completion_tokens
                else 0
            ),
            "avatar_reuse_registry": avatar_reuse_registry,
            "avatar_reuse_aliases": avatar_reuse_aliases,
        }

        logger.debug(f"渲染数据准备完成，包含 {len(render_data)} 个字段")
        return render_data

    async def render_avatar_only_ids(
        self,
        user_ids: list[str],
        avatar_url_getter: Callable[[str], Awaitable[str | None]] | None,
        avatar_cache_namespace: str | None,
        avatar_reuse_registry: dict[str, str] | None,
        avatar_reuse_aliases: dict[str, str] | None,
    ) -> Markup:
        """渲染纯头像图标列表。

        Args:
            user_ids: 用户 ID 列表。
            avatar_url_getter: 头像获取回调。
            avatar_cache_namespace: 平台隔离的头像缓存命名空间。
            avatar_reuse_registry: 头像 Base64 复用注册表。
            avatar_reuse_aliases: 头像别名映射表。

        Returns:
            Markup: 渲染好的头像 HTML 片段。
        """
        avatars: list[Markup] = []
        for raw_user_id in user_ids:
            user_id = str(raw_user_id or "").strip()
            if not user_id:
                continue
            avatar_url = await self.avatar_service.get_user_avatar(
                user_id, avatar_url_getter, avatar_cache_namespace
            )
            avatar_ref = self.avatar_service.register_reusable_avatar(
                avatar_url,
                avatar_reuse_registry,
                avatar_reuse_aliases,
                avatar_key=self.avatar_service.get_avatar_cache_key(
                    user_id, avatar_cache_namespace
                ),
            )
            style = (
                "width:24px;height:24px;border-radius:50%;display:inline-block;"
                "vertical-align:middle;margin:0 2px;background-size:cover;"
                "background-position:center;background-repeat:no-repeat;"
            )
            if avatar_ref:
                avatars.append(
                    Markup(
                        f'<span class="user-capsule-avatar" '
                        f'data-avatar-ref="{html.escape(avatar_ref, quote=True)}" '
                        f'style="{style}"></span>'
                    )
                )
            else:
                avatars.append(
                    Markup(
                        f'<img src="{html.escape(avatar_url, quote=True)}" '
                        f'style="{style}">'
                    )
                )
        return Markup("").join(avatars)

    async def render_mentions(
        self,
        text: str,
        avatar_url_getter: Callable[[str], Awaitable[str | None]] | None,
        nickname_getter: Callable[[str], Awaitable[str | None]] | None = None,
        user_analysis: Mapping[str, object] | None = None,
        avatar_cache_namespace: str | None = None,
        avatar_reuse_registry: dict[str, str] | None = None,
        avatar_reuse_aliases: dict[str, str] | None = None,
        hide_user_names: bool = False,
        allow_alphanumeric_user_ids: bool = False,
    ) -> Markup:
        """将文本中的用户引用替换为头像气泡胶囊。

        Args:
            text: 包含 [123456] 形式用户引用的原始文本。
            avatar_url_getter: 头像获取回调。
            nickname_getter: 昵称获取回调。
            user_analysis: 领域用户活跃度与昵称字典。
            avatar_cache_namespace: 平台隔离的头像缓存命名空间。
            avatar_reuse_registry: 头像 Base64 复用注册表。
            avatar_reuse_aliases: 头像别名映射表。
            hide_user_names: 是否匿名化。
            allow_alphanumeric_user_ids: 是否允许非纯数字 ID。

        Returns:
            Markup: 替换后的安全 HTML Markup。
        """
        if not text:
            return Markup("")

        known_ids = {
            str(user_id).strip()
            for user_id in (user_analysis or {})
            if str(user_id).strip()
        }
        source_text = str(text)
        supports_extended_ids = hide_user_names or allow_alphanumeric_user_ids
        if supports_extended_ids:
            for user_id in sorted(known_ids, key=len, reverse=True):
                source_text = re.sub(
                    rf"(?<!\[)(?<![A-Za-z0-9_-]){re.escape(user_id)}"
                    rf"(?![A-Za-z0-9_-])(?!\])",
                    f"[{user_id}]",
                    source_text,
                )

        pattern = (
            r"\[([A-Za-z0-9_-]{1,128})\]" if supports_extended_ids else r"\[(\d+)\]"
        )

        matches = list(re.finditer(pattern, source_text))
        if not matches:
            return self.escape_text_segment(source_text)

        async def render_capsule(match: re.Match[str]) -> Markup:
            uid = match.group(1)
            if supports_extended_ids and uid not in known_ids:
                return Markup(html.escape(f"[{uid}]", quote=True))
            url = await self.avatar_service.get_user_avatar(
                uid, avatar_url_getter, avatar_cache_namespace
            )

            name = None
            if user_analysis and uid in user_analysis:
                stats = user_analysis[uid]
                if is_string_mapping(stats):
                    name = normalize_display_name(
                        str(stats.get("nickname") or stats.get("name") or "")
                    )
                if self.is_placeholder_display_name(name, uid):
                    name = None

            if not name and nickname_getter:
                try:
                    name = normalize_display_name(str(await nickname_getter(uid) or ""))
                    if self.is_placeholder_display_name(name, uid):
                        name = None
                except Exception as e:
                    logger.warning(f"获取昵称失败 {uid}: {e}")

            capsule_style = (
                "display:inline-flex;align-items:center;background:rgba(0,0,0,0.05);"
                "padding:2px 6px 2px 2px;border-radius:12px;margin:0 2px;"
                "vertical-align:middle;border:1px solid rgba(0,0,0,0.1);text-decoration:none;"
            )
            img_style = (
                "width:18px;height:18px;border-radius:50%;"
                f"margin-right:{'0' if hide_user_names else '4px'};display:block;"
            )
            name_style = "font-size:0.85em;color:inherit;font-weight:500;line-height:1;"

            final_url = url if url else self.avatar_service.get_default_avatar_base64()
            final_name = (
                name
                if (name and not self.is_placeholder_display_name(name, uid))
                else ("群友" if allow_alphanumeric_user_ids else str(uid))
            )

            avatar_ref = self.avatar_service.register_reusable_avatar(
                final_url,
                avatar_reuse_registry,
                avatar_reuse_aliases,
                avatar_key=self.avatar_service.get_avatar_cache_key(
                    uid, avatar_cache_namespace
                ),
            )
            if avatar_ref:
                avatar_html = (
                    f'<span class="user-capsule-avatar" '
                    f'data-avatar-ref="{html.escape(avatar_ref, quote=True)}" '
                    f'style="{img_style}background-size:cover;background-position:center;'
                    'background-repeat:no-repeat;flex-shrink:0;"></span>'
                )
            else:
                avatar_html = (
                    f'<img src="{html.escape(final_url, quote=True)}" '
                    f'style="{img_style}">'
                )

            name_html = (
                ""
                if hide_user_names
                else (f'<span style="{name_style}">{html.escape(final_name)}</span>')
            )
            return Markup(
                f'<span class="user-capsule" style="{capsule_style}">'
                f"{avatar_html}{name_html}</span>"
            )

        result: list[Markup | str] = []
        last_end = 0
        for match in matches:
            result.append(
                self.escape_text_segment(source_text[last_end : match.start()])
            )
            result.append(await render_capsule(match))
            last_end = match.end()

        result.append(self.escape_text_segment(source_text[last_end:]))
        return Markup("").join(result)

    @staticmethod
    def sanitize_identity_text(
        text: str, analysis_result: AnalysisResultPayload, hide_user_names: bool
    ) -> str:
        """从字符串中消除用户标识。

        Args:
            text: 待处理文本。
            analysis_result: 包含用户名单的原始分析字典。
            hide_user_names: 是否开启匿名。

        Returns:
            处理后的脱敏文本。
        """
        if not hide_user_names:
            return resolve_lark_names(str(text), analysis_result.get("user_analysis"))
        sanitized = str(text)
        user_analysis = analysis_result.get("user_analysis") or {}
        known_ids = {
            str(user_id).strip() for user_id in user_analysis if str(user_id).strip()
        }
        known_names: set[str] = set()
        for stats in user_analysis.values():
            if not is_string_mapping(stats):
                continue
            for key in ("nickname", "name"):
                value = str(stats.get(key, "") or "").strip()
                if value:
                    known_names.add(value)
        for identity in sorted(known_ids | known_names, key=len, reverse=True):
            sanitized = sanitized.replace(identity, "")
        return re.sub(r"\[\s*\]", "", sanitized)

    @staticmethod
    def escape_text_segment(text: str) -> Markup:
        """转义文本并转换换行符为 `<br>`。

        Args:
            text: 纯文本片段。

        Returns:
            Markup: HTML 转义后的片段。
        """
        return Markup(html.escape(text, quote=False).replace("\n", "<br>"))

    is_placeholder_display_name = staticmethod(is_placeholder_display_name)
