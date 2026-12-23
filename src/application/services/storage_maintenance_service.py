"""存储维护与空间回收应用服务。

统一编排 traces.db 的历史链路瘦身、过期链路与快照清理以及 SQLite 物理空间回收，
供启动后补扫、每日低峰定时任务与 WebUI 手动维护共用。
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from ...utils.logger import logger

if TYPE_CHECKING:
    from ...domain.value_objects.storage_maintenance import (
        MaintenanceAction,
        MaintenanceTrigger,
        StorageMaintenanceLastRun,
        StorageMaintenanceRunResult,
        StorageMaintenanceStatus,
    )
    from ...infrastructure.config.config_manager import ConfigManager
    from ...infrastructure.persistence.checkpoint_store import CheckpointStore
    from ...infrastructure.persistence.trace_sqlite_store import TraceSQLiteStore
    from ...infrastructure.webui.active_task_manager import ActiveTaskManager


class StorageMaintenanceService:
    """链路与快照数据库（traces.db）维护与回收服务。"""

    def __init__(
        self,
        trace_store: TraceSQLiteStore,
        checkpoint_store: CheckpointStore,
        config_manager: ConfigManager,
        active_task_manager: ActiveTaskManager | None = None,
    ) -> None:
        """初始化存储维护服务。

        Args:
            trace_store: 链路持久化仓储。
            checkpoint_store: 阶段快照持久化仓储。
            config_manager: 插件配置管理器。
            active_task_manager: 活跃任务管理器（用于在有运行中任务时避免独占 VACUUM 锁阻塞）。
        """
        self.trace_store = trace_store
        self.checkpoint_store = checkpoint_store
        self.config_manager = config_manager
        self.active_task_manager = active_task_manager
        self._lock = asyncio.Lock()
        self._last_run: StorageMaintenanceLastRun | None = None

    def _active_task_count(self) -> int:
        """获取当前正在执行的分析任务数。"""
        if self.active_task_manager is None:
            return 0
        return len(self.active_task_manager.get_active_tasks())

    async def get_status(self) -> StorageMaintenanceStatus:
        """读取数据库当前存储占用、生效策略及最近一次维护摘要。

        Returns:
            StorageMaintenanceStatus: 数据库存储健康状态与生效策略。
        """
        stats = await asyncio.to_thread(self.trace_store.get_storage_stats)
        policy = self.config_manager.get_storage_maintenance_policy()
        return {
            "stats": stats,
            "policy": policy,
            "active_task_count": self._active_task_count(),
            "last_run": self._last_run.copy() if self._last_run is not None else None,
        }

    async def run_maintenance(
        self,
        *,
        action: MaintenanceAction = "cleanup",
        trigger: MaintenanceTrigger = "manual",
        clean_llm_analysis_override: bool | None = None,
        force_vacuum: bool = False,
    ) -> StorageMaintenanceRunResult:
        """执行数据库清理、历史链路瘦身与磁盘空间回收。

        Args:
            action: 维护动作（cleanup=全量按策略清理+瘦身+回收，slim=仅瘦身+回收，vacuum=仅回收空间）。
            trigger: 触发来源（startup / scheduled / manual）。
            clean_llm_analysis_override: 可选覆盖是否清理历史 LLM 分析结果快照；默认沿用配置（关闭）。
            force_vacuum: 是否强制执行完整 VACUUM 整理。

        Returns:
            StorageMaintenanceRunResult: 本次执行的明细与更新后的数据库状态。
        """
        async with self._lock:
            policy = self.config_manager.get_storage_maintenance_policy()
            before_stats = await asyncio.to_thread(self.trace_store.get_storage_stats)
            before_bytes = before_stats["size_bytes"]

            deleted_traces = 0
            slimmed_traces = 0
            slimmed_spans = 0
            freed_payload_bytes = 0
            deleted_intermediate_checkpoints = 0
            deleted_llm_checkpoints = 0

            if action in ("cleanup", "slim") and (
                action == "slim" or policy["slim_trace_payloads_enabled"]
            ):
                slim_result = await asyncio.to_thread(
                    self.trace_store.slim_old_trace_payloads,
                    days=policy["slim_trace_payloads_after_days"],
                )
                slimmed_traces = slim_result["slimmed_traces"]
                slimmed_spans = slim_result["slimmed_spans"]
                freed_payload_bytes = slim_result["freed_payload_bytes"]

            if action == "cleanup":
                deleted_traces = await asyncio.to_thread(
                    self.trace_store.cleanup_old_traces,
                    days=policy["trace_retention_days"],
                    max_count=policy["trace_max_count"],
                )
                clean_llm = (
                    clean_llm_analysis_override
                    if clean_llm_analysis_override is not None
                    else policy["clean_llm_analysis_checkpoints"]
                )
                cp_result = await asyncio.to_thread(
                    self.checkpoint_store.cleanup_by_policy,
                    trace_retention_days=policy["trace_retention_days"],
                    clean_llm_analysis=clean_llm,
                    llm_analysis_retention_days=policy["llm_analysis_retention_days"],
                )
                deleted_intermediate_checkpoints = cp_result["deleted_intermediate"]
                deleted_llm_checkpoints = cp_result["deleted_llm_analysis"]

            should_reclaim = (
                action == "vacuum" or force_vacuum or policy["auto_vacuum_enabled"]
            )
            vacuum_mode = "skipped"
            skipped_vacuum_reason = ""
            after_bytes = before_bytes
            reclaimed_bytes = 0

            if should_reclaim:
                active_count = self._active_task_count()
                if active_count > 0:
                    skipped_vacuum_reason = f"当前有 {active_count} 个分析任务正在运行，为避免数据库锁竞争已跳过磁盘整理，待空闲时再执行。"
                    after_stats_tmp = await asyncio.to_thread(
                        self.trace_store.get_storage_stats
                    )
                    after_bytes = after_stats_tmp["size_bytes"]
                    reclaimed_bytes = max(0, before_bytes - after_bytes)
                else:
                    reclaim_result = await asyncio.to_thread(
                        self.trace_store.reclaim_space,
                        force_vacuum=(action == "vacuum" or force_vacuum),
                    )
                    vacuum_mode = reclaim_result["vacuum_mode"]
                    after_bytes = reclaim_result["after_bytes"]
                    reclaimed_bytes = max(0, before_bytes - after_bytes)
            else:
                after_stats_tmp = await asyncio.to_thread(
                    self.trace_store.get_storage_stats
                )
                after_bytes = after_stats_tmp["size_bytes"]
                reclaimed_bytes = max(0, before_bytes - after_bytes)

            ran_at = time.time()
            summary: StorageMaintenanceLastRun = {
                "ran_at": ran_at,
                "trigger": trigger,
                "action": action,
                "deleted_traces": deleted_traces,
                "slimmed_traces": slimmed_traces,
                "slimmed_spans": slimmed_spans,
                "freed_payload_bytes": freed_payload_bytes,
                "deleted_intermediate_checkpoints": deleted_intermediate_checkpoints,
                "deleted_llm_checkpoints": deleted_llm_checkpoints,
                "before_bytes": before_bytes,
                "after_bytes": after_bytes,
                "reclaimed_bytes": reclaimed_bytes,
                "vacuum_mode": vacuum_mode,
                "skipped_vacuum_reason": skipped_vacuum_reason,
            }
            self._last_run = summary

            logger.info(
                "[数据维护] 完成(%s/%s): 清理链路=%d, 瘦身链路=%d(Span=%d), "
                "清理中间快照=%d, 清理LLM结果快照=%d, 空间=%d->%d 字节(回收 %d 字节, 模式=%s)",
                trigger,
                action,
                deleted_traces,
                slimmed_traces,
                slimmed_spans,
                deleted_intermediate_checkpoints,
                deleted_llm_checkpoints,
                before_bytes,
                after_bytes,
                reclaimed_bytes,
                vacuum_mode,
            )

            latest_status = await self.get_status()
            return {
                **summary,
                "status": latest_status,
            }
