"""自定义模块存储、试跑和每日全量分析的用例。"""

from __future__ import annotations

import asyncio
from operator import attrgetter
from typing import TYPE_CHECKING, Protocol

from ...domain.value_objects import TokenUsage
from ...domain.value_objects.extension_module import (
    MAX_EXTENSION_SAMPLE,
    ExtensionModuleRunError,
    extension_applies,
    parse_extension_definition,
    parse_extension_definitions,
)
from ...shared.constants import AnalysisStage
from ...utils.logger import logger

if TYPE_CHECKING:
    from ...domain.repositories.analysis_repository import IAnalysisProvider
    from ...domain.value_objects.extension_module import (
        ExtensionModuleDefinition,
        ExtensionModuleResult,
    )
    from ...domain.value_objects.unified_message import UnifiedMessage
    from .pipeline_context import PipelineContext
    from .task_guard import TaskGuard


class ExtensionModuleRepository(Protocol):
    """只保存模块声明，不读取群日志或模块产物。"""

    def load(self) -> list[ExtensionModuleDefinition]: ...

    def save(self, modules: list[ExtensionModuleDefinition]) -> None: ...


class ExtensionModuleService:
    """用同一模型和规则试跑或执行真实模块。"""

    def __init__(
        self,
        analyzer: IAnalysisProvider,
        task_guard: TaskGuard,
        repository: ExtensionModuleRepository | None,
    ) -> None:
        """绑定已有分析器、并发队列和持久化仓储。

        Args:
            analyzer: 使用宿主配置的分析提供者。
            task_guard: 和内置分析共享的队列。
            repository: 模块配置仓储；可在独立测试中省略。
        """
        self.analyzer = analyzer
        self.task_guard = task_guard
        self.repository = repository

    def list(self) -> list[ExtensionModuleDefinition]:
        """读取当前声明，无需触发模型。

        Returns:
            当前保存的模块列表。
        """
        return self.repository.load() if self.repository else []

    def save(self, raw: object) -> list[ExtensionModuleDefinition]:
        """先整体校验，再替换配置。

        Args:
            raw: 管理员提交的模块列表。

        Returns:
            已保存的模块列表。

        Raises:
            ValueError: 声明无效。
            OSError: 配置不可读写。
        """
        modules = parse_extension_definitions(raw)
        if self.repository is None:
            raise OSError("自定义模块存储不可用。")
        # 不允许管理员页面在未读取损坏文件时静默覆盖它。
        self.repository.load()
        self.repository.save(modules)
        return modules

    async def preview(self, raw: object, sample_text: str) -> ExtensionModuleResult:
        """只分析手动粘贴的文本，不保存配置或触发报告。

        Args:
            raw: 管理员正在编辑的临时声明。
            sample_text: 用户粘贴的试跑样本；不要提供隐私内容。

        Returns:
            可显示的字段。

        Raises:
            ValueError: 声明或样本不合法。
            ExtensionModuleRunError: 模型执行失败或超时。
        """
        definition = parse_extension_definition(raw)
        text = sample_text.strip()
        if not text or len(sample_text) > MAX_EXTENSION_SAMPLE:
            raise ValueError(f"试跑样本须填写 1～{MAX_EXTENSION_SAMPLE} 个字符。")
        try:
            async with (
                asyncio.timeout(45),
                self.task_guard.llm_slot("webui", "extension_preview"),
            ):
                result, _ = await self.analyzer.analyze_extension_module(
                    definition, text
                )
        except TimeoutError as exc:
            raise ExtensionModuleRunError("试跑等待超时，请稍后再试。") from exc
        return result

    async def run_daily(
        self,
        pipeline: PipelineContext,
        messages: list[UnifiedMessage],
        umo: str,
        token_usage: TokenUsage,
        *,
        platform: str = "",
    ) -> list[ExtensionModuleResult]:
        """在不改变内置分析行为的情况下追加模块产物。

        Args:
            pipeline: 用于记录失败或跳过原因的日报追踪。
            messages: 已清洗的群消息，取尾部至多 100 条纯文本。
            umo: 选取模型配置用的群上下文标识。
            token_usage: 日报累计用量，加入已有响应的统计。
            platform: 已解析的机器人实例标识。

        Returns:
            校验成功的模块结果，其余模块不阻止日报。
        """
        try:
            modules = [
                module
                for module in self.list()
                if extension_applies(module, platform, pipeline.group_id)
            ]
        except (OSError, ValueError):
            logger.warning("无法读取自定义分析模块配置，内置日报继续生成。")
            async with pipeline.step(AnalysisStage.EXTENSION_MODULE_ANALYSIS) as step:
                step.mark_warning("自定义模块配置无法读取，已跳过。")
                if pipeline.trace:
                    pipeline.trace.metadata["has_warnings"] = True
            return []
        if not modules:
            return []
        # 给最近的内容优先分配长度预算，但按原有顺序显示给模型。
        chunks: list[str] = []
        budget = MAX_EXTENSION_SAMPLE
        latest = sorted(messages, key=attrgetter("timestamp"))[-100:]
        for message in reversed(latest):
            text = message.text_content.strip()
            if not text:
                continue
            excerpt = text[:budget]
            chunks.append(excerpt)
            budget -= len(excerpt) + 1
            if budget <= 0:
                break
        sample = "\n".join(reversed(chunks))
        if not sample:
            return []
        results: list[ExtensionModuleResult] = []
        failed_ids: list[str] = []
        async with pipeline.step(
            AnalysisStage.EXTENSION_MODULE_ANALYSIS,
            initial_payload={
                "enabled_modules": len(modules),
                "sample_chars": len(sample),
            },
        ) as step:
            module_usage = TokenUsage()
            for module in modules:
                try:
                    async with (
                        asyncio.timeout(45),
                        self.task_guard.llm_slot(pipeline.group_id, "extension_daily"),
                    ):
                        result, usage = await self.analyzer.analyze_extension_module(
                            module, sample, umo
                        )
                except (ExtensionModuleRunError, TimeoutError) as exc:
                    failed_ids.append(module["id"])
                    logger.warning(
                        f"自定义分析模块 {module['id']} 执行失败，日报继续生成。"
                    )
                    usage = (
                        exc.token_usage
                        if isinstance(exc, ExtensionModuleRunError)
                        else None
                    )
                else:
                    results.append(result)
                if usage:
                    module_usage.prompt_tokens += usage.prompt_tokens
                    module_usage.completion_tokens += usage.completion_tokens
                    module_usage.total_tokens += usage.total_tokens
            token_usage.prompt_tokens += module_usage.prompt_tokens
            token_usage.completion_tokens += module_usage.completion_tokens
            token_usage.total_tokens += module_usage.total_tokens
            step.set_payload(
                successful_modules=len(results),
                failed_module_ids=failed_ids,
                **module_usage.to_dict(),
            )
            if failed_ids:
                step.mark_warning(f"已跳过 {len(failed_ids)} 个失败的自定义模块。")
                if pipeline.trace:
                    pipeline.trace.metadata["has_warnings"] = True
        return results
