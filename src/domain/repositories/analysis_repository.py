"""
分析服务接口 - 领域层
定义语义分析的抽象契约
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from ..value_objects.extension_module import ExtensionModuleRunError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from ..value_objects import (
        ComicStoryboard,
        GoldenQuote,
        QualityReview,
        SummaryTopic,
        TokenUsage,
        UserTitle,
    )
    from ..value_objects.analysis_results import (
        UserActivityPayload,
        UserActivityRanking,
        UserActivityStats,
    )
    from ..value_objects.extension_module import (
        ExtensionModuleDefinition,
        ExtensionModuleResult,
    )
    from ..value_objects.unified_message import UnifiedMessage


class IAnalysisProvider(ABC):
    """
    LLM 分析提供商接口
    """

    async def analyze_extension_module(
        self,
        module: ExtensionModuleDefinition,
        sample_text: str,
        umo: str | None = None,
    ) -> tuple[ExtensionModuleResult, TokenUsage]:
        """运行声明式自定义模块；不支持时报告明确失败。

        Args:
            module: 模块声明。
            sample_text: 已限制长度的纯文本。
            umo: 供模型选择使用的会话标识。

        Returns:
            已验证的产物和消耗量。

        Raises:
            ExtensionModuleRunError: 该提供者不支持自定义模块。
        """
        raise ExtensionModuleRunError("当前分析提供者不支持自定义模块。")

    @abstractmethod
    async def analyze_topics(
        self,
        messages: list[UnifiedMessage],
        umo: str | None = None,
    ) -> tuple[list[SummaryTopic], TokenUsage]:
        """分析话题"""

    @abstractmethod
    async def analyze_user_titles(
        self,
        messages: list[UnifiedMessage],
        user_activity: Mapping[str, UserActivityStats | UserActivityPayload],
        umo: str | None = None,
        top_users: list[UserActivityRanking] | None = None,
    ) -> tuple[list[UserTitle], TokenUsage]:
        """分析用户称号"""

    @abstractmethod
    async def analyze_golden_quotes(
        self,
        messages: list[UnifiedMessage],
        umo: str | None = None,
    ) -> tuple[list[GoldenQuote], TokenUsage]:
        """分析金句"""

    @abstractmethod
    async def analyze_all_concurrent(
        self,
        messages: list[UnifiedMessage],
        user_activity: Mapping[str, UserActivityStats | UserActivityPayload],
        umo: str | None = None,
        top_users: list[UserActivityRanking] | None = None,
        topic_enabled: bool = True,
        user_title_enabled: bool = True,
        golden_quote_enabled: bool = True,
        chat_quality_enabled: bool = False,
    ) -> tuple[
        list[SummaryTopic],
        list[UserTitle],
        list[GoldenQuote],
        TokenUsage,
        QualityReview | None,
    ]:
        """并发分析所有内容"""

    @abstractmethod
    async def analyze_incremental_concurrent(
        self,
        messages: list[UnifiedMessage],
        umo: str | None = None,
        topics_per_batch: int = 3,
        quotes_per_batch: int = 3,
        topic_enabled: bool = True,
        golden_quote_enabled: bool = True,
        chat_quality_enabled: bool = False,
    ) -> tuple[list[SummaryTopic], list[GoldenQuote], TokenUsage, QualityReview | None]:
        """增量模式并发分析"""

    @abstractmethod
    async def summarize_quality_reviews(
        self,
        batch_reviews: Sequence[QualityReview | Mapping[str, object]],
        umo: str | None = None,
    ) -> tuple[QualityReview | None, TokenUsage]:
        """汇总多个聊天质量报告（增量模式使用）"""

    @abstractmethod
    async def analyze_comic_storyboards(
        self,
        topics: Sequence[SummaryTopic] | Sequence[dict[str, object]],
        umo: str | None = None,
        persona_id: str | None = None,
        prompt_template: str | None = None,
    ) -> tuple[list[ComicStoryboard] | list[dict[str, str]], TokenUsage]:
        """分析并生成漫画分镜提示词"""

    @abstractmethod
    async def analyze_retry_prompt(
        self, original_prompt: str, last_error: str, umo: str | None
    ) -> str | None:
        """分析画图 API 报错并智能脱敏改写 Prompt"""
