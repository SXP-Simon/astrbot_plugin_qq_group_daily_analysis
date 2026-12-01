"""模板声明的模块能力；展示选择不属于模型提示词。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ...domain.value_objects.extension_module import (
        ExtensionModuleResult,
        ModulePlacement,
    )

# HTML 和 Typst 均有真实放置点才向界面公开该能力。
TOPIC_MODULE_THEMES = frozenset(("simple", "spring_festival"))
MODULE_THEMES = {
    "ATRI": "ATRI",
    "BlueArchive": "蔚蓝档案",
    "HatsuneMiku": "初音未来",
    "art_nouveau": "新艺术",
    "deepseek_maid": "鲸鱼女仆",
    "format": "Format",
    "hack": "黑客赛博",
    "maria": "Maria",
    "retro_futurism": "复古未来",
    "scrapbook": "手账",
    "simple": "极简",
    "spring_festival": "春节特供",
}


def module_placement(theme: str, module: ExtensionModuleResult) -> ModulePlacement:
    """没有专用放置点的主题统一留在页脚前。"""
    if (
        theme in TOPIC_MODULE_THEMES
        and module.get("presentation", {}).get("placement") == "after_topics"
    ):
        return "after_topics"
    return "before_footer"
