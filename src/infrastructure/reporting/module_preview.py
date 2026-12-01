"""从同一结果渲染两种草稿样张，不落地报告或触发模型。"""

from __future__ import annotations

import asyncio
import base64
from typing import TYPE_CHECKING, TypedDict

from ...domain.value_objects import ActivityVisualization, GroupStatistics, SummaryTopic
from ...utils.logger import logger
from .module_layout import module_placement

if TYPE_CHECKING:
    from ...domain.value_objects import AnalysisResultPayload
    from ...domain.value_objects.extension_module import (
        ExtensionModuleResult,
        ModulePlacement,
    )
    from .generators import ReportGenerator


class StudioPreview(TypedDict):
    """HTML 可独立显示；Typst 字体未安装时不屏蔽网页预览。"""

    html: str
    typst_data_url: str | None
    typst_error: str | None
    placement: ModulePlacement


async def render_module_preview(
    generator: ReportGenerator,
    module: ExtensionModuleResult,
    theme: str,
) -> StudioPreview:
    """使用真实渲染器，只以固定的上下文展示当前模块。"""
    payload: AnalysisResultPayload = {
        "statistics": GroupStatistics(
            message_count=12,
            total_characters=350,
            participant_count=3,
            most_active_period="15:00–16:00",
            golden_quotes=[],
            emoji_count=2,
            activity_visualization=ActivityVisualization(
                hourly_activity={14: 3, 15: 7, 16: 2}
            ),
        ),
        "topics": [
            SummaryTopic("示例话题", [], "此处展示栏目与原有日报内容的相对位置。")
        ],
        "user_titles": [],
        "user_analysis": {},
        "chat_quality_review": None,
        "extension_modules": [module],
    }
    context = await generator.prepare_render_data(
        payload, template_theme=theme, font_mode="local"
    )
    html = generator.render_prepared_html("html_template.html", theme, context)
    if not html:
        raise ValueError("本主题没有渲染出可预览的 HTML。")
    typst_data_url = None
    typst_error = None
    try:
        async with asyncio.timeout(25):
            png = await generator.render_typst_preview(payload, theme)
        if len(png) > 4 * 1024 * 1024:
            typst_error = "Typst 预览超过 4 MiB，请换用轻量主题查看。"
        else:
            typst_data_url = "data:image/png;base64," + base64.b64encode(png).decode(
                "ascii"
            )
    except (ValueError, RuntimeError, OSError, TimeoutError) as error:
        logger.warning(f"自定义模块 Typst 预览失败：{type(error).__name__}")
        typst_error = "Typst 样张暂不可用。请检查主题字体是否已安装，或尝试其他主题。"
    return {
        "html": html,
        "typst_data_url": typst_data_url,
        "typst_error": typst_error,
        "placement": module_placement(theme, module),
    }
