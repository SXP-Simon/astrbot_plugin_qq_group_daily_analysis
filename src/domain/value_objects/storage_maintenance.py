"""数据清理与维护领域值对象。

定义链路与快照数据库（traces.db）的维护策略、空间统计及维护执行结果契约。
"""

from __future__ import annotations

from typing import Literal, TypedDict

MaintenanceAction = Literal["cleanup", "slim", "vacuum"]
MaintenanceTrigger = Literal["startup", "scheduled", "manual"]


class StorageMaintenancePolicy(TypedDict):
    """数据清理与维护生效策略。"""

    auto_cleanup_enabled: bool
    cleanup_time: str
    trace_retention_days: int
    trace_max_count: int
    slim_trace_payloads_enabled: bool
    slim_trace_payloads_after_days: int
    clean_llm_analysis_checkpoints: bool
    llm_analysis_retention_days: int
    auto_vacuum_enabled: bool


class TraceStorageStats(TypedDict):
    """链路与快照数据库（traces.db）存储占用与明细统计。"""

    db_bytes: int
    wal_bytes: int
    shm_bytes: int
    size_bytes: int
    page_count: int
    page_size: int
    freelist_count: int
    reclaimable_bytes: int
    trace_count: int
    span_count: int
    slimmed_trace_count: int
    prompt_payload_bytes: int
    report_artifact_count: int
    checkpoint_count: int
    intermediate_checkpoint_count: int
    intermediate_checkpoint_bytes: int
    llm_analysis_checkpoint_count: int
    llm_analysis_checkpoint_bytes: int
    expired_checkpoint_count: int
    oldest_trace_at: float | None


class TraceSlimResult(TypedDict):
    """历史链路提示词瘦身结果。"""

    slimmed_traces: int
    slimmed_spans: int
    freed_payload_bytes: int


class TraceVacuumResult(TypedDict):
    """SQLite 空间回收与整理结果。"""

    before_bytes: int
    after_bytes: int
    reclaimed_bytes: int
    vacuum_mode: str


class CheckpointCleanupResult(TypedDict):
    """阶段快照按策略清理结果。"""

    deleted_intermediate: int
    deleted_llm_analysis: int
    total_deleted: int


class StorageMaintenanceLastRun(TypedDict):
    """最近一次数据库维护执行摘要。"""

    ran_at: float
    trigger: MaintenanceTrigger
    action: MaintenanceAction
    deleted_traces: int
    slimmed_traces: int
    slimmed_spans: int
    freed_payload_bytes: int
    deleted_intermediate_checkpoints: int
    deleted_llm_checkpoints: int
    before_bytes: int
    after_bytes: int
    reclaimed_bytes: int
    vacuum_mode: str
    skipped_vacuum_reason: str


class StorageMaintenanceStatus(TypedDict):
    """WebUI 数据库维护状态概览响应数据。"""

    stats: TraceStorageStats
    policy: StorageMaintenancePolicy
    active_task_count: int
    last_run: StorageMaintenanceLastRun | None


class StorageMaintenanceRunResult(TypedDict):
    """单次数据库维护执行完整回执。"""

    ran_at: float
    trigger: MaintenanceTrigger
    action: MaintenanceAction
    deleted_traces: int
    slimmed_traces: int
    slimmed_spans: int
    freed_payload_bytes: int
    deleted_intermediate_checkpoints: int
    deleted_llm_checkpoints: int
    before_bytes: int
    after_bytes: int
    reclaimed_bytes: int
    vacuum_mode: str
    skipped_vacuum_reason: str
    status: StorageMaintenanceStatus
