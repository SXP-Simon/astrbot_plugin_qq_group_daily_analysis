"""
Trace 持久化仓储 - 基于 SQLite 的轻量级嵌入式存储
负责存储链路快照、细粒度 Span 耗时、dsh-context 风格的上下文演进指标与 Token 消耗审计。
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

from ...domain.services.task_state_machine import TaskStateMachine
from ...domain.value_objects.task_event import TaskEvent
from ...domain.value_objects.task_status import TaskStatus
from ...shared.constants import PROCESS_BOOT_ID, PROCESS_PID, AnalysisStage
from ...shared.trace_context import strip_control_characters
from ...shared.type_guards import is_object_list, is_string_mapping

_HEAVY_PROMPT_TEXT_KEYS: tuple[str, ...] = (
    "prompt",
    "system_prompt",
    "completion",
    "initial_prompt",
    "initial_completion",
    "corrected_prompt",
    "corrected_completion",
)
_LLM_ANALYSIS_CHECKPOINT_STAGES: tuple[str, ...] = (
    "LLM_ANALYSIS",
    "ON_DEMAND_ANALYSIS",
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from ...domain.value_objects.storage_maintenance import (
        TraceSlimResult,
        TraceStorageStats,
        TraceVacuumResult,
    )
    from ...shared.trace_context import TraceContextSnapshot


def _load_json_object(raw: str | None) -> dict[str, object]:
    """读取持久化 JSON 对象，对损坏数据或非对象旧数据返回空字典。

    Args:
        raw: SQLite 中保存的 JSON 文本。

    Returns:
        可安全按字段访问的对象字典。
    """
    try:
        parsed = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return {}
    return parsed if is_string_mapping(parsed) else {}


def _metric_number(value: object) -> str | int | float:
    """校验指标的可转换数值，防止未知结构写入数值列。

    Args:
        value: 快照中的原始数值。

    Returns:
        数值或数字字符串，由对应字段决定转换为整数还是浮点数。

    Raises:
        TypeError: 值不是支持的数值类型。
    """
    if not isinstance(value, (str, int, float)):
        raise TypeError("追踪指标必须是数值")
    return value


class TokenBreakdownItem(TypedDict):
    """Token 服务商/模型消耗分布结构"""

    name: str
    total_tokens: int
    request_count: int


class TraceSQLiteStore:
    """基于 SQLite 的 Trace 链路持久化仓储"""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_connection(self) -> Generator[sqlite3.Connection]:
        """在调用线程创建、提交并关闭数据库连接，异常时回滚事务。"""
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        """初始化数据库表结构与索引"""
        with self._get_connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS analysis_traces (
                    trace_id TEXT PRIMARY KEY,
                    group_id TEXT NOT NULL,
                    group_name TEXT DEFAULT '',
                    platform TEXT DEFAULT '',
                    trigger_type TEXT DEFAULT 'manual',
                    status TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    completed_at REAL,
                    duration_ms REAL,
                    error_stage TEXT,
                    error_message TEXT,
                    stack_trace TEXT,
                    acknowledged_at REAL,
                    extra_json TEXT DEFAULT '{}',
                    pid INTEGER DEFAULT 0,
                    boot_id TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS trace_spans (
                    span_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    stage_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    duration_ms REAL,
                    stage_payload_json TEXT DEFAULT '{}',
                    FOREIGN KEY (trace_id) REFERENCES analysis_traces(trace_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS context_metrics (
                    trace_id TEXT PRIMARY KEY,
                    raw_message_count INTEGER DEFAULT 0,
                    cleaned_message_count INTEGER DEFAULT 0,
                    compression_ratio REAL DEFAULT 0.0,
                    incremental_batches INTEGER DEFAULT 0,
                    window_size INTEGER DEFAULT 0,
                    FOREIGN KEY (trace_id) REFERENCES analysis_traces(trace_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS token_usage (
                    trace_id TEXT PRIMARY KEY,
                    prompt_tokens INTEGER DEFAULT 0,
                    completion_tokens INTEGER DEFAULT 0,
                    total_tokens INTEGER DEFAULT 0,
                    estimated_cost REAL DEFAULT 0.0,
                    per_analyzer_tokens_json TEXT DEFAULT '{}',
                    FOREIGN KEY (trace_id) REFERENCES analysis_traces(trace_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS performance_metrics (
                    trace_id TEXT PRIMARY KEY,
                    init_memory_mb REAL DEFAULT 0.0,
                    peak_memory_mb REAL DEFAULT 0.0,
                    final_memory_mb REAL DEFAULT 0.0,
                    delta_memory_mb REAL DEFAULT 0.0,
                    metrics_json TEXT DEFAULT '{}',
                    FOREIGN KEY (trace_id) REFERENCES analysis_traces(trace_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_traces_started_id ON analysis_traces(started_at DESC, trace_id DESC);
                DROP INDEX IF EXISTS idx_traces_started_at;
                CREATE INDEX IF NOT EXISTS idx_traces_group_id ON analysis_traces(group_id);
                CREATE INDEX IF NOT EXISTS idx_traces_group_started_id ON analysis_traces(group_id, started_at DESC, trace_id DESC);
                DROP INDEX IF EXISTS idx_traces_group_started;
                CREATE INDEX IF NOT EXISTS idx_traces_status ON analysis_traces(status);
                CREATE INDEX IF NOT EXISTS idx_spans_trace_id ON trace_spans(trace_id);

                CREATE TABLE IF NOT EXISTS report_artifacts (
                    filename TEXT PRIMARY KEY,
                    trace_id TEXT DEFAULT '',
                    group_id TEXT NOT NULL,
                    file_format TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_artifacts_created_name ON report_artifacts(created_at DESC, filename DESC);
                DROP INDEX IF EXISTS idx_artifacts_created_at;
                CREATE INDEX IF NOT EXISTS idx_artifacts_group_created_name ON report_artifacts(group_id, created_at DESC, filename DESC);
                DROP INDEX IF EXISTS idx_artifacts_group_created;
                CREATE INDEX IF NOT EXISTS idx_artifacts_trace_id ON report_artifacts(trace_id);
                """
            )
            # 兼容性防御迁移：确保 analysis_traces 包含 pid 与 boot_id 字段
            try:
                cols_traces = [
                    row[1]
                    for row in conn.execute(
                        "PRAGMA table_info(analysis_traces)"
                    ).fetchall()
                ]
                if cols_traces and "pid" not in cols_traces:
                    conn.execute(
                        "ALTER TABLE analysis_traces ADD COLUMN pid INTEGER DEFAULT 0;"
                    )
                if cols_traces and "boot_id" not in cols_traces:
                    conn.execute(
                        "ALTER TABLE analysis_traces ADD COLUMN boot_id TEXT DEFAULT '';"
                    )
            except Exception:
                pass

            # 已知晓属于展示元数据，独立保存，避免追踪快照回写覆盖人工标记。
            if not any(
                row[1] == "acknowledged_at"
                for row in conn.execute("PRAGMA table_info(analysis_traces)")
            ):
                conn.execute(
                    "ALTER TABLE analysis_traces ADD COLUMN acknowledged_at REAL"
                )

            # 兼容性防御迁移：确保 performance_metrics 表若从早期版本升级拥有 metrics_json 字段
            try:
                cols = [
                    row[1]
                    for row in conn.execute(
                        "PRAGMA table_info(performance_metrics)"
                    ).fetchall()
                ]
                if cols and "metrics_json" not in cols:
                    conn.execute(
                        "ALTER TABLE performance_metrics ADD COLUMN metrics_json TEXT DEFAULT '{}';"
                    )
            except Exception:
                pass

            # 兼容性平滑迁移：将旧 extra_json 中的 report_files 数据一次性导入 report_artifacts 表
            try:
                artifact_count = conn.execute(
                    "SELECT COUNT(*) FROM report_artifacts"
                ).fetchone()[0]
                if artifact_count != 0:
                    return
                rows = conn.execute(
                    "SELECT trace_id, group_id, started_at, extra_json FROM analysis_traces WHERE extra_json LIKE '%report_files%'"
                ).fetchall()
                for r in rows:
                    t_id = str(r["trace_id"] or "")
                    g_id = str(r["group_id"] or "")
                    c_at = float(r["started_at"] or time.time())
                    extra_obj = _load_json_object(r["extra_json"])
                    raw_reports = extra_obj.get("report_files")
                    for rf in raw_reports if is_object_list(raw_reports) else []:
                        if not is_string_mapping(rf) or not rf.get("filename"):
                            continue
                        fn = str(rf["filename"])
                        fmt = str(
                            rf.get("format")
                            or ("html" if fn.endswith(".html") else "image")
                        )
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO report_artifacts (
                                filename, trace_id, group_id, file_format, relative_path, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (fn, t_id, g_id, fmt, fn, c_at),
                        )
            except Exception:
                pass

    def save_trace(self, trace_dict: TraceContextSnapshot | dict[str, object]) -> None:
        """保存追踪快照；已有任务的生命周期字段只能由条件跃迁接口修改。"""
        trace_id = str(trace_dict.get("trace_id") or "")
        if not trace_id:
            return

        requested_status = str(trace_dict.get("status", "running"))
        initial_status = "pending" if requested_status == "pending" else "running"

        with self._get_connection() as conn:
            existing_row = conn.execute(
                "SELECT extra_json FROM analysis_traces WHERE trace_id = ?", (trace_id,)
            ).fetchone()
            extra_payload = self._merge_trace_metadata(
                trace_dict, existing_row[0] if existing_row else None
            )

            started_raw = trace_dict.get("started_at")
            started_val = (
                float(started_raw)
                if isinstance(started_raw, (int, float))
                else time.time()
            )
            pid_raw = trace_dict.get("pid")
            pid_val = (
                int(pid_raw)
                if isinstance(pid_raw, (int, str)) and str(pid_raw).isdigit()
                else PROCESS_PID
            )
            boot_id_raw = trace_dict.get("boot_id")
            boot_id_val = str(boot_id_raw) if boot_id_raw else PROCESS_BOOT_ID

            conn.execute(
                """
                INSERT INTO analysis_traces (
                    trace_id, group_id, group_name, platform, trigger_type,
                    status, started_at, completed_at, duration_ms,
                    error_stage, error_message, stack_trace, extra_json,
                    pid, boot_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trace_id) DO UPDATE SET
                    group_id=CASE WHEN excluded.group_id != '' THEN excluded.group_id ELSE analysis_traces.group_id END,
                    group_name=CASE WHEN excluded.group_name != '' AND excluded.group_name != '未知群' THEN excluded.group_name ELSE analysis_traces.group_name END,
                    platform=CASE WHEN excluded.platform != '' AND excluded.platform NOT IN ('auto', 'default', 'all') THEN excluded.platform ELSE analysis_traces.platform END,
                    trigger_type=CASE WHEN excluded.trigger_type != '' THEN excluded.trigger_type ELSE analysis_traces.trigger_type END,
                    extra_json=excluded.extra_json,
                    pid=CASE WHEN excluded.pid != 0 THEN excluded.pid ELSE analysis_traces.pid END,
                    boot_id=CASE WHEN excluded.boot_id != '' THEN excluded.boot_id ELSE analysis_traces.boot_id END;
                """,
                (
                    trace_id,
                    str(trace_dict.get("group_id", "")),
                    str(trace_dict.get("group_name", "")),
                    str(trace_dict.get("platform", "")),
                    str(trace_dict.get("trigger_type", "manual")),
                    initial_status,
                    started_val,
                    None,
                    None,
                    None,
                    None,
                    None,
                    json.dumps(extra_payload, ensure_ascii=False),
                    pid_val,
                    boot_id_val,
                ),
            )

            self._save_trace_spans(
                conn,
                trace_id,
                trace_dict,
                has_extra_prompts=bool(extra_payload.get("llm_prompts")),
            )
            self._save_trace_metrics(conn, trace_id, trace_dict)

            # 6. 同步写入结构化产物关联表 report_artifacts
            raw_rfiles = extra_payload.get("report_files")
            if not is_object_list(raw_rfiles):
                return
            grp_id = str(trace_dict.get("group_id", ""))
            fallback_ts = time.time()
            for rf in raw_rfiles:
                if not is_string_mapping(rf) or not rf.get("filename"):
                    continue
                fn = str(rf["filename"])
                fmt = str(
                    rf.get("format") or ("html" if fn.endswith(".html") else "image")
                )
                rel_path = str(rf.get("path") or fn)
                rf_ts_raw = rf.get("created_at")
                rf_ts = (
                    float(rf_ts_raw)
                    if isinstance(rf_ts_raw, (int, float)) and rf_ts_raw > 0
                    else fallback_ts
                )
                conn.execute(
                    """
                    INSERT INTO report_artifacts (
                        filename, trace_id, group_id, file_format, relative_path, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(filename) DO UPDATE SET
                        trace_id=excluded.trace_id,
                        group_id=excluded.group_id,
                        file_format=excluded.file_format,
                        relative_path=excluded.relative_path,
                        created_at=COALESCE(report_artifacts.created_at, excluded.created_at);
                    """,
                    (fn, trace_id, grp_id, fmt, rel_path, rf_ts),
                )

    @staticmethod
    def _merge_trace_metadata(
        trace_dict: TraceContextSnapshot | dict[str, object], previous_json: str | None
    ) -> dict[str, object]:
        """合并当前快照与历史诊断，按文件名保留首次记录的报告产物。

        Args:
            trace_dict: 当前追踪快照，包含扩展字段和运行元数据。
            previous_json: 在当前事务连接中读取的历史扩展字段。

        Returns:
            待写入快照的元数据，保留已有提示词和尝试记录的兼容规则。
        """
        extra_raw = trace_dict.get("extra")
        extra_payload: dict[str, object] = (
            dict(extra_raw) if is_string_mapping(extra_raw) else {}
        )
        meta = trace_dict.get("metadata", {})
        if is_string_mapping(meta):
            for k, v in meta.items():
                if k not in extra_payload:
                    extra_payload[k] = v
                elif is_string_mapping(v):
                    existing_val = extra_payload.get(k)
                    if is_string_mapping(existing_val):
                        existing_val.update(v)
                elif is_object_list(v):
                    extra_payload[k] = v

        if previous_json:
            try:
                old_extra = _load_json_object(previous_json)
                old_reports = old_extra.get("report_files")
                merged_rfiles = list(old_reports) if is_object_list(old_reports) else []
                seen_filenames = {
                    str(rf.get("filename"))
                    for rf in merged_rfiles
                    if is_string_mapping(rf) and rf.get("filename")
                }
                new_rfiles = extra_payload.get("report_files")
                if is_object_list(new_rfiles):
                    for rf in new_rfiles:
                        if not is_string_mapping(rf):
                            continue
                        fn = str(rf.get("filename") or "")
                        if not fn or fn in seen_filenames:
                            continue
                        seen_filenames.add(fn)
                        merged_rfiles.append(rf)
                extra_payload["report_files"] = merged_rfiles

                # 保留历史已记录的 prompts 与 attempts
                if "llm_prompts" not in extra_payload and "llm_prompts" in old_extra:
                    extra_payload["llm_prompts"] = old_extra["llm_prompts"]
                if "llm_attempts" not in extra_payload and "llm_attempts" in old_extra:
                    extra_payload["llm_attempts"] = old_extra["llm_attempts"]
            except Exception:
                pass

        return extra_payload

    def _save_trace_spans(
        self,
        conn: sqlite3.Connection,
        trace_id: str,
        trace_dict: TraceContextSnapshot | dict[str, object],
        *,
        has_extra_prompts: bool = False,
    ) -> None:
        """在当前快照事务内保存阶段记录，并按已持久化的任务终态收敛运行阶段。

        Args:
            conn: 调用方持有的同一事务连接。
            trace_id: 当前追踪标识。
            trace_dict: 包含阶段记录的快照。
            has_extra_prompts: 链路扩展元数据是否已保存 llm_prompts，为真时避免在 LLM_ANALYSIS Span 重复落盘。
        """
        # 2. 写入 Spans (增量覆写)
        persisted_status_row = conn.execute(
            "SELECT status FROM analysis_traces WHERE trace_id = ?", (trace_id,)
        ).fetchone()
        terminal_span_status: str | None = None
        if persisted_status_row:
            try:
                terminal_span_status = {
                    TaskStatus.SUCCEEDED: "success",
                    TaskStatus.WARNING: "warning",
                    TaskStatus.COMPLETED: "success",
                    TaskStatus.FAILED: "failed",
                    TaskStatus.CANCELLED: "aborted",
                    TaskStatus.ABORTED: "aborted",
                    TaskStatus.SKIPPED: "skipped",
                }.get(TaskStatus(str(persisted_status_row["status"])))
            except ValueError:
                pass

        spans_raw = trace_dict.get("spans")
        spans = spans_raw if is_object_list(spans_raw) else []
        for span in spans:
            if not is_string_mapping(span):
                continue
            span_status = str(span.get("status", "success"))
            if span_status == "running" and terminal_span_status:
                span_status = terminal_span_status
            span_started_raw = span.get("started_at")
            span_started = (
                float(span_started_raw)
                if isinstance(span_started_raw, (int, float))
                else time.time()
            )
            stage_name = str(span.get("stage_name", ""))
            raw_payload = span.get("payload", {})
            payload_to_save: object = raw_payload
            if (
                has_extra_prompts
                and stage_name == AnalysisStage.LLM_ANALYSIS.value
                and is_string_mapping(raw_payload)
                and "prompts" in raw_payload
            ):
                payload_to_save = {
                    k: v for k, v in raw_payload.items() if k != "prompts"
                }
            conn.execute(
                """
                INSERT INTO trace_spans (
                    span_id, trace_id, stage_name, status, started_at, duration_ms, stage_payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(span_id) DO UPDATE SET
                    status=excluded.status,
                    duration_ms=excluded.duration_ms,
                    stage_payload_json=excluded.stage_payload_json;
                """,
                (
                    span.get("span_id", f"{trace_id}_{span.get('stage_name')}"),
                    trace_id,
                    stage_name,
                    span_status,
                    span_started,
                    span.get("duration_ms"),
                    json.dumps(payload_to_save, ensure_ascii=False),
                ),
            )

    def _save_trace_metrics(
        self,
        conn: sqlite3.Connection,
        trace_id: str,
        trace_dict: TraceContextSnapshot | dict[str, object],
    ) -> None:
        """在当前快照事务内保存上下文、Token 和性能指标。

        Args:
            conn: 调用方持有的同一事务连接，不在此提交或关闭。
            trace_id: 当前追踪标识。
            trace_dict: 包含三类指标的快照。
        """
        # 3. 写入 Context Metrics
        context_metrics = trace_dict.get("context_metrics")
        if is_string_mapping(context_metrics):
            conn.execute(
                """
                INSERT INTO context_metrics (
                    trace_id, raw_message_count, cleaned_message_count,
                    compression_ratio, incremental_batches, window_size
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(trace_id) DO UPDATE SET
                    raw_message_count=excluded.raw_message_count,
                    cleaned_message_count=excluded.cleaned_message_count,
                    compression_ratio=excluded.compression_ratio,
                    incremental_batches=excluded.incremental_batches,
                    window_size=excluded.window_size;
                """,
                (
                    trace_id,
                    int(_metric_number(context_metrics.get("raw_message_count", 0))),
                    int(
                        _metric_number(context_metrics.get("cleaned_message_count", 0))
                    ),
                    float(
                        _metric_number(context_metrics.get("compression_ratio", 0.0))
                    ),
                    int(_metric_number(context_metrics.get("incremental_batches", 0))),
                    int(_metric_number(context_metrics.get("window_size", 0))),
                ),
            )

        # 4. 写入 Token Usage
        token_usage = trace_dict.get("token_usage")
        if is_string_mapping(token_usage):
            conn.execute(
                """
                INSERT INTO token_usage (
                    trace_id, prompt_tokens, completion_tokens, total_tokens,
                    estimated_cost, per_analyzer_tokens_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(trace_id) DO UPDATE SET
                    prompt_tokens=excluded.prompt_tokens,
                    completion_tokens=excluded.completion_tokens,
                    total_tokens=excluded.total_tokens,
                    estimated_cost=excluded.estimated_cost,
                    per_analyzer_tokens_json=excluded.per_analyzer_tokens_json;
                """,
                (
                    trace_id,
                    int(_metric_number(token_usage.get("prompt_tokens", 0))),
                    int(_metric_number(token_usage.get("completion_tokens", 0))),
                    int(_metric_number(token_usage.get("total_tokens", 0))),
                    float(_metric_number(token_usage.get("estimated_cost", 0.0))),
                    json.dumps(token_usage.get("per_analyzer", {}), ensure_ascii=False),
                ),
            )

        # 5. 写入 Performance Metrics
        perf_metrics = trace_dict.get("performance_metrics")
        if perf_metrics and is_string_mapping(perf_metrics):
            conn.execute(
                """
                INSERT INTO performance_metrics (
                    trace_id, init_memory_mb, peak_memory_mb, final_memory_mb, delta_memory_mb, metrics_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(trace_id) DO UPDATE SET
                    init_memory_mb=excluded.init_memory_mb,
                    peak_memory_mb=excluded.peak_memory_mb,
                    final_memory_mb=excluded.final_memory_mb,
                    delta_memory_mb=excluded.delta_memory_mb,
                    metrics_json=excluded.metrics_json;
                """,
                (
                    trace_id,
                    float(_metric_number(perf_metrics.get("init_memory_mb", 0.0))),
                    float(_metric_number(perf_metrics.get("peak_memory_mb", 0.0))),
                    float(_metric_number(perf_metrics.get("final_memory_mb", 0.0))),
                    float(_metric_number(perf_metrics.get("delta_memory_mb", 0.0))),
                    json.dumps(
                        perf_metrics.get("metrics_extra", {}), ensure_ascii=False
                    ),
                ),
            )

    def get_task_status(self, trace_id: str) -> TaskStatus | None:
        """读取单条 Trace 的领域状态。

        Args:
            trace_id: 任务追踪标识。

        Returns:
            TaskStatus | None: 当前任务状态；记录不存在时返回 None。
        """
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT status FROM analysis_traces WHERE trace_id = ?",
                (trace_id,),
            ).fetchone()
        return TaskStatus(str(row["status"])) if row else None

    def transition_trace_status(
        self,
        trace_id: str,
        expected_status: TaskStatus,
        event: TaskEvent,
        *,
        completed_at: float,
        duration_ms: float | None,
        error_stage: str | None,
        error_message: str | None,
        stack_trace: str | None,
    ) -> bool:
        """通过事件与旧状态条件原子更新生命周期字段和未完成 Span。

        Args:
            trace_id: 任务追踪标识。
            expected_status: 调用方观察到的旧状态。
            event: 请求的生命周期事件；目标状态由领域状态机决定。
            completed_at: 任务完成时间。
            duration_ms: 已知的任务耗时；为空时按 Trace 开始时间计算。
            error_stage: 失败或中止阶段。
            error_message: 失败或中止原因。
            stack_trace: 失败堆栈文本。

        Returns:
            bool: 仅当数据库中的状态仍等于 expected_status 且更新成功时返回 True。
        """
        target_status = TaskStateMachine.transition(expected_status, event)
        if target_status == expected_status:
            return self.get_task_status(trace_id) == expected_status

        terminal_span_status = {
            TaskStatus.SUCCEEDED: "success",
            TaskStatus.WARNING: "warning",
            TaskStatus.FAILED: "failed",
            TaskStatus.ABORTED: "aborted",
            TaskStatus.SKIPPED: "skipped",
        }[target_status]
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                UPDATE analysis_traces
                SET status = ?, completed_at = ?,
                    duration_ms = COALESCE(?, ROUND(MAX(0, (? - started_at) * 1000), 2)),
                    error_stage = COALESCE(?, error_stage),
                    error_message = COALESCE(?, error_message),
                    stack_trace = COALESCE(?, stack_trace)
                WHERE trace_id = ? AND status = ?;
                """,
                (
                    target_status.value,
                    completed_at,
                    duration_ms,
                    completed_at,
                    error_stage,
                    error_message,
                    stack_trace,
                    trace_id,
                    expected_status.value,
                ),
            )
            if cursor.rowcount != 1:
                return False

            conn.execute(
                """
                UPDATE trace_spans
                SET status = ?,
                    duration_ms = COALESCE(duration_ms, ROUND(MAX(0, (? - started_at) * 1000), 2))
                WHERE trace_id = ? AND status = 'running';
                """,
                (terminal_span_status, completed_at, trace_id),
            )
        return True

    def set_trace_acknowledgement(
        self, trace_id: str, acknowledged: bool
    ) -> float | None:
        """持久化或撤销已结束任务的已知晓标记，不改变执行状态。

        Args:
            trace_id: 需要标记的任务编号。
            acknowledged: 为真时记录首次知晓时间，为假时恢复未知晓状态。

        Returns:
            当前知晓时间；撤销后为 None。

        Raises:
            KeyError: 任务不存在。
            ValueError: 任务未结束或其状态无法识别。
        """
        terminal = (
            TaskStatus.SUCCEEDED.value,
            TaskStatus.COMPLETED.value,
            TaskStatus.WARNING.value,
            TaskStatus.FAILED.value,
            TaskStatus.ABORTED.value,
            TaskStatus.CANCELLED.value,
            TaskStatus.SKIPPED.value,
        )
        with self._get_connection() as conn:
            cursor = conn.execute(
                f"""UPDATE analysis_traces
                    SET acknowledged_at = CASE WHEN ? THEN COALESCE(acknowledged_at, ?) ELSE NULL END
                    WHERE trace_id = ? AND status IN ({",".join("?" for _ in terminal)})""",
                (acknowledged, time.time(), trace_id, *terminal),
            )
            if cursor.rowcount == 0:
                if not conn.execute(
                    "SELECT 1 FROM analysis_traces WHERE trace_id = ?", (trace_id,)
                ).fetchone():
                    raise KeyError(trace_id)
                raise ValueError("任务尚未结束或状态未记录，暂不能标记已知晓。")
            row = conn.execute(
                "SELECT acknowledged_at FROM analysis_traces WHERE trace_id = ?",
                (trace_id,),
            ).fetchone()
            return float(row[0]) if row[0] is not None else None

    def get_trace(self, trace_id: str) -> dict[str, object] | None:
        """获取单个 Trace 的完整树状结构（包含 Spans、ContextMetrics、TokenUsage、PerformanceMetrics）"""
        with self._get_connection() as conn:
            trace_row = conn.execute(
                "SELECT * FROM analysis_traces WHERE trace_id = ?", (trace_id,)
            ).fetchone()
            if not trace_row:
                return None

            trace_data = dict(trace_row)
            trace_data["extra"] = _load_json_object(trace_data.pop("extra_json", None))

            # 查询 Spans
            spans_rows = conn.execute(
                "SELECT * FROM trace_spans WHERE trace_id = ? ORDER BY started_at ASC",
                (trace_id,),
            ).fetchall()
            spans: list[dict[str, object]] = []
            extra_prompts = trace_data.get("extra", {}).get("llm_prompts", {})
            extra_attempts = trace_data.get("extra", {}).get("llm_attempts", [])
            for r in spans_rows:
                s = dict(r)
                s["payload"] = _load_json_object(s.pop("stage_payload_json", None))
                if s.get("stage_name") == AnalysisStage.LLM_ANALYSIS.value:
                    if extra_prompts and not s["payload"].get("prompts"):
                        s["payload"]["prompts"] = extra_prompts
                    if extra_attempts and not s["payload"].get("llm_attempts"):
                        s["payload"]["llm_attempts"] = extra_attempts
                spans.append(s)
            trace_data["spans"] = spans

            # 查询 Context Metrics
            cm_row = conn.execute(
                "SELECT * FROM context_metrics WHERE trace_id = ?", (trace_id,)
            ).fetchone()
            trace_data["context_metrics"] = dict(cm_row) if cm_row else None

            # 查询 Token Usage
            token_row = conn.execute(
                "SELECT * FROM token_usage WHERE trace_id = ?", (trace_id,)
            ).fetchone()
            if token_row:
                t_data = dict(token_row)
                t_data["per_analyzer"] = _load_json_object(
                    t_data.pop("per_analyzer_tokens_json", None)
                )
                trace_data["token_usage"] = t_data
            else:
                trace_data["token_usage"] = None

            # 查询 Performance Metrics
            perf_row = conn.execute(
                "SELECT * FROM performance_metrics WHERE trace_id = ?", (trace_id,)
            ).fetchone()
            if perf_row:
                p_data = dict(perf_row)
                p_data["metrics_extra"] = _load_json_object(
                    p_data.pop("metrics_json", None)
                )
                trace_data["performance_metrics"] = p_data
            else:
                trace_data["performance_metrics"] = None

        trace_data["report_files"] = self._collect_report_files(
            trace_id, trace_data["extra"].get("report_files")
        )
        return trace_data

    def _collect_report_files(
        self, trace_id: str, raw_files: object
    ) -> list[dict[str, object]]:
        """在释放数据库连接后合并快照与磁盘报告，忽略无效的旧产物记录。

        Args:
            trace_id: 用于匹配磁盘产物的追踪标识。
            raw_files: 旧快照中的产物列表，读取边界允许结构无效。

        Returns:
            按生成时间降序排列且按文件名去重的产物列表。
        """
        seen: set[str] = set()
        reports: list[dict[str, object]] = []
        if is_object_list(raw_files):
            for raw in raw_files:
                if not is_string_mapping(raw):
                    continue
                filename = raw.get("filename")
                if not isinstance(filename, str) or not filename or filename in seen:
                    continue
                report = dict(raw)
                created_at = report.get("created_at")
                if not isinstance(created_at, (int, float)):
                    report["created_at"] = 0
                seen.add(filename)
                reports.append(report)

        # 旧文件可能保留原标识，新文件则只清理文件名；数据库键始终保持原样。
        filename_trace_ids = {trace_id, strip_control_characters(trace_id)} - {""}
        reports_dir = self.db_path.parent / "reports"
        try:
            if reports_dir.is_dir():
                for path in reports_dir.iterdir():
                    if path.name in seen or not any(
                        candidate in path.name for candidate in filename_trace_ids
                    ):
                        continue
                    try:
                        if not path.is_file():
                            continue
                        stat = path.stat()
                        resolved_path = str(path.resolve())
                    except OSError:
                        # 单个文件被删除或无法读取时仍继续扫描其他报告。
                        continue
                    seen.add(path.name)
                    is_html = path.suffix.lower() in (".html", ".htm")
                    is_comic = path.name.lower().startswith(
                        "comic_"
                    ) or path.name.startswith("漫画_")
                    reports.append(
                        {
                            "filename": path.name,
                            "path": resolved_path,
                            "format": "html" if is_html else "image",
                            "report_type": "comic" if is_comic else "daily",
                            "size_bytes": stat.st_size,
                            "created_at": stat.st_mtime,
                        }
                    )
        except OSError:
            # 目录不可读时仍可返回快照中的产物。
            pass

        reports.sort(
            key=lambda item: (
                value
                if isinstance(value := item.get("created_at"), (int, float))
                else 0
            ),
            reverse=True,
        )
        return reports

    def get_report_trace_map(self) -> dict[str, str]:
        """获取已生成的报告文件名与 trace_id 的双向映射（优先走结构化表索引）"""
        mapping: dict[str, str] = {}
        with self._get_connection() as conn:
            # 优先从结构化产物表拉取（毫秒级 B-Tree 索引）
            rows = conn.execute(
                "SELECT filename, trace_id FROM report_artifacts WHERE trace_id != ''"
            ).fetchall()
            for r in rows:
                fn = str(r["filename"])
                t_id = str(r["trace_id"])
                if fn and t_id:
                    mapping[fn] = t_id

            # 若新表为空（冷启动未迁移），回退兼容旧 extra_json
            if not mapping:
                old_rows = conn.execute(
                    "SELECT trace_id, extra_json FROM analysis_traces WHERE extra_json LIKE '%report_files%' ORDER BY started_at DESC LIMIT 500"
                ).fetchall()
                for r in old_rows:
                    t_id = str(r["trace_id"])
                    try:
                        extra = json.loads(r["extra_json"] or "{}")
                        for rf in extra.get("report_files", []):
                            fn = str(rf.get("filename") or "")
                            if fn:
                                mapping[fn] = t_id
                    except Exception:
                        pass
        return mapping

    def query_report_artifacts(
        self,
        group_id: str | None = None,
        search: str | None = None,
        limit: int | None = 150,
        offset: int = 0,
        start_time: float | None = None,
        end_time: float | None = None,
        sort_order: str = "desc",
        platform: str | None = None,
    ) -> list[dict[str, object]]:
        """从数据库高效分页拉取历史报告产物（纯索引有序扫描，支持按群过滤与模糊检索）"""
        with self._get_connection() as conn:
            conditions: list[str] = []
            params: list[object] = []

            if group_id:
                conditions.append("a.group_id = ?")
                params.append(group_id)

            if search and search.strip():
                kw = f"%{search.strip()}%"
                conditions.append(
                    "(a.filename LIKE ? OR a.trace_id LIKE ? OR a.group_id LIKE ?)"
                )
                params.extend([kw, kw, kw])

            if start_time is not None:
                conditions.append("a.created_at >= ?")
                params.append(start_time)
            if end_time is not None:
                conditions.append("a.created_at <= ?")
                params.append(end_time)
            if platform is not None:
                conditions.append("COALESCE(t.platform, '') = ?")
                params.append(platform)
            where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            direction = "ASC" if sort_order == "asc" else "DESC"
            query = f"""
                SELECT a.filename, a.trace_id, a.group_id, a.file_format, a.relative_path, a.created_at,
                       COALESCE(t.platform, '') AS platform, COALESCE(t.group_name, '') AS group_name
                FROM report_artifacts a
                LEFT JOIN analysis_traces t ON a.trace_id = t.trace_id AND a.group_id = t.group_id
                {where_clause}
                ORDER BY a.created_at {direction}, a.filename {direction}
            """
            if limit is not None:
                query += " LIMIT ? OFFSET ?"
                params.extend([limit, offset])
            rows = conn.execute(query, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def delete_missing_report_artifacts(
        self, artifacts: list[tuple[str, str, float]]
    ) -> None:
        """清理已确认缺失且核验期间未被重新登记的文件索引。

        Args:
            artifacts: 文件名、相对路径和原生成时间的条件快照。
        """
        if not artifacts:
            return
        with self._get_connection() as conn:
            conn.executemany(
                "DELETE FROM report_artifacts WHERE filename = ? AND relative_path = ? AND created_at = ?",
                artifacts,
            )

    def count_report_artifacts(
        self,
        group_id: str | None = None,
        search: str | None = None,
    ) -> int:
        """获取满足筛选条件的产物总记录数"""
        with self._get_connection() as conn:
            conditions: list[str] = []
            params: list[object] = []

            if group_id:
                conditions.append("group_id = ?")
                params.append(group_id)

            if search and search.strip():
                kw = f"%{search.strip()}%"
                conditions.append(
                    "(filename LIKE ? OR trace_id LIKE ? OR group_id LIKE ?)"
                )
                params.extend([kw, kw, kw])

            where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            query = f"SELECT COUNT(*) FROM report_artifacts {where_clause}"
            row = conn.execute(query, tuple(params)).fetchone()
            return int(row[0]) if row else 0

    def register_report_artifact(
        self,
        filename: str,
        group_id: str,
        file_format: str,
        relative_path: str,
        created_at: float,
        trace_id: str = "",
    ) -> None:
        """登记或更新单个产物文件索引（用于自愈或后台同步）"""
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO report_artifacts (
                    filename, trace_id, group_id, file_format, relative_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (filename, trace_id, group_id, file_format, relative_path, created_at),
            )

    def get_crashed_traces_on_startup(
        self, current_boot_id: str | None = None
    ) -> list[dict[str, object]]:
        """获取开机前因系统异常终止而遗留的 running 任务列表。

        若指定 current_boot_id，则仅返回属于历史死亡进程实例（真正崩溃）的 running 任务，
        安全跳过当前正在热重载运行的同一进程协程。
        """
        with self._get_connection() as conn:
            if current_boot_id:
                query = """
                    SELECT trace_id, group_id, group_name, platform, trigger_type,
                           started_at, pid, boot_id, extra_json
                    FROM analysis_traces
                    WHERE status = 'running'
                      AND (boot_id != ? OR boot_id = '' OR boot_id IS NULL)
                    ORDER BY started_at ASC
                """
                rows = conn.execute(query, (current_boot_id,)).fetchall()
            else:
                query = """
                    SELECT trace_id, group_id, group_name, platform, trigger_type,
                           started_at, pid, boot_id, extra_json
                    FROM analysis_traces
                    WHERE status = 'running'
                    ORDER BY started_at ASC
                """
                rows = conn.execute(query).fetchall()
            result: list[dict[str, object]] = []
            for r in rows:
                item = dict(r)
                try:
                    item["extra"] = json.loads(item.pop("extra_json") or "{}")
                except Exception:
                    item["extra"] = {}
                result.append(item)
            return result

    def reconcile_crashed_traces_on_startup(
        self, current_boot_id: str | None = None
    ) -> int:
        """开机对账扫描：将上次因系统异常终止/重启而未正常收尾的 running 任务标记为 aborted。

        若指定 current_boot_id，则仅回收真正死亡的历史进程任务，不碰当前进程热重载存活任务。
        """
        target_status = TaskStateMachine.transition(TaskStatus.RUNNING, TaskEvent.ABORT)
        with self._get_connection() as conn:
            if current_boot_id:
                rows = conn.execute(
                    """
                    SELECT trace_id FROM analysis_traces
                    WHERE status = 'running'
                      AND (boot_id != ? OR boot_id = '' OR boot_id IS NULL)
                    """,
                    (current_boot_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT trace_id FROM analysis_traces WHERE status = 'running'"
                ).fetchall()

            reconciled = 0
            for row in rows:
                completed_at = time.time()
                if current_boot_id:
                    cursor = conn.execute(
                        """
                        UPDATE analysis_traces
                        SET status = ?, error_stage = 'CRASH_RECOVERY',
                            error_message = 'AstrBot/容器在任务执行期间异常终止，开机已自动回收',
                            completed_at = ?,
                            duration_ms = COALESCE(
                                duration_ms, ROUND(MAX(0, (? - started_at) * 1000), 2)
                            )
                        WHERE trace_id = ? AND status = 'running'
                          AND (boot_id != ? OR boot_id = '' OR boot_id IS NULL)
                        """,
                        (
                            target_status.value,
                            completed_at,
                            completed_at,
                            row["trace_id"],
                            current_boot_id,
                        ),
                    )
                else:
                    cursor = conn.execute(
                        """
                        UPDATE analysis_traces
                        SET status = ?, error_stage = 'CRASH_RECOVERY',
                            error_message = 'AstrBot/容器在任务执行期间异常终止，开机已自动回收',
                            completed_at = ?,
                            duration_ms = COALESCE(
                                duration_ms, ROUND(MAX(0, (? - started_at) * 1000), 2)
                            )
                        WHERE trace_id = ? AND status = 'running'
                        """,
                        (
                            target_status.value,
                            completed_at,
                            completed_at,
                            row["trace_id"],
                        ),
                    )
                if cursor.rowcount == 1:
                    conn.execute(
                        """
                        UPDATE trace_spans
                        SET status = 'aborted',
                            duration_ms = COALESCE(duration_ms, MAX(0, (? - started_at) * 1000))
                        WHERE trace_id = ? AND status = 'running'
                        """,
                        (completed_at, row["trace_id"]),
                    )
                reconciled += cursor.rowcount
            return reconciled

    def get_distinct_groups(self, *, by_session: bool = False) -> list[dict[str, str]]:
        """获取所有有历史分析记录的唯一群组列表（按 group_id 分组，取每个群最新一次运行的群名与平台标识）"""
        partition = "group_id, COALESCE(platform, '')" if by_session else "group_id"
        with self._get_connection() as conn:
            rows = conn.execute(
                f"""
                WITH ranked_traces AS (
                    SELECT group_id,
                           group_name,
                           platform,
                           started_at,
                           ROW_NUMBER() OVER (PARTITION BY {partition} ORDER BY started_at DESC) AS rn
                    FROM analysis_traces
                    WHERE group_id != ''
                )
                SELECT r.group_id,
                       COALESCE(
                           NULLIF(NULLIF(r.group_name, ''), '未知群'),
                           (SELECT group_name FROM analysis_traces WHERE group_id = r.group_id AND (? = 0 OR COALESCE(platform, '') = COALESCE(r.platform, '')) AND group_name != '' AND group_name != '未知群' ORDER BY started_at DESC LIMIT 1),
                           r.group_id
                       ) AS group_name,
                       r.platform,
                       r.started_at AS last_seen
                FROM ranked_traces r
                WHERE r.rn = 1
                ORDER BY r.started_at DESC;
                """,
                (by_session,),
            ).fetchall()
            return [
                {
                    "group_id": str(r["group_id"]),
                    "group_name": str(r["group_name"]),
                    "platform": str(r["platform"] or ""),
                }
                for r in rows
            ]

    def find_groups_by_name(
        self, name_query: str, limit: int = 5
    ) -> list[dict[str, str]]:
        """按群聊名称模糊检索匹配的历史群组列表。

        Args:
            name_query: 待搜索的群名称关键词。
            limit: 最大返回条数。

        Returns:
            list[dict[str, str]]: 包含 group_id, group_name, platform 的去重列表。
        """
        clean_query = str(name_query).strip()
        if not clean_query:
            return []

        with self._get_connection() as conn:
            query = """
                WITH ranked_traces AS (
                    SELECT group_id, group_name, platform, started_at,
                           ROW_NUMBER() OVER (
                               PARTITION BY group_id, COALESCE(platform, '')
                               ORDER BY started_at DESC
                           ) AS rn
                    FROM analysis_traces
                    WHERE group_id != ''
                      AND group_name LIKE ?
                      AND group_name != ''
                      AND group_name != '未知群'
                )
                SELECT group_id, group_name, platform
                FROM ranked_traces
                WHERE rn = 1
                ORDER BY started_at DESC
                LIMIT ?;
            """
            rows = conn.execute(query, (f"%{clean_query}%", limit)).fetchall()
            return [
                {
                    "group_id": str(r["group_id"]),
                    "group_name": str(r["group_name"]),
                    "platform": str(r["platform"] or ""),
                }
                for r in rows
            ]

    def list_traces(
        self,
        limit: int = 20,
        offset: int = 0,
        group_id: str | None = None,
        status: str | None = None,
        trigger_type: str | None = None,
        search: str | None = None,
        start_time: float | None = None,
        end_time: float | None = None,
        sort_by: str = "started_at",
        sort_order: str = "desc",
        before_time: float | None = None,
        before_id: str | None = None,
        platform: str | None = None,
    ) -> tuple[list[dict[str, object]], int]:
        """分页筛选查询 Trace 列表（支持按群组、状态、触发方式、关键词、时间范围筛选与排序）"""
        conditions: list[str] = []
        params: list[object] = []

        if group_id:
            conditions.append("t.group_id = ?")
            params.append(str(group_id))
        if platform is not None:
            conditions.append("COALESCE(t.platform, '') = ?")
            params.append(platform)
        if status:
            if status == TaskStatus.SUCCEEDED.value:
                conditions.append("t.status IN (?, ?)")
                params.extend([TaskStatus.SUCCEEDED.value, TaskStatus.COMPLETED.value])
            elif status == TaskStatus.ABORTED.value:
                conditions.append("t.status IN (?, ?)")
                params.extend([TaskStatus.ABORTED.value, TaskStatus.CANCELLED.value])
            else:
                conditions.append("t.status = ?")
                params.append(status)
        if trigger_type:
            conditions.append("t.trigger_type = ?")
            params.append(trigger_type)
        if start_time is not None:
            conditions.append("t.started_at >= ?")
            params.append(float(start_time))
        if end_time is not None:
            conditions.append("t.started_at <= ?")
            params.append(float(end_time))
        if search:
            conditions.append(
                "(t.trace_id LIKE ? OR t.group_id LIKE ? OR t.group_name LIKE ?)"
            )
            like_pattern = f"%{search}%"
            params.extend([like_pattern, like_pattern, like_pattern])

        if before_time is not None and before_id is not None:
            if sort_by != "started_at" or sort_order != "desc" or offset:
                raise ValueError("游标仅适用于时间倒序，且不能同时使用分页偏移")
            conditions.append("(t.started_at, t.trace_id) < (?, ?)")
            params.extend([before_time, before_id])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        # 排序字段白名单校验
        allowed_sort_fields = {
            "started_at": "t.started_at",
            "duration_ms": "t.duration_ms",
            "total_tokens": "tu.total_tokens",
            "compression_ratio": "cm.compression_ratio",
        }
        order_field = allowed_sort_fields.get(sort_by, "t.started_at")
        order_direction = "ASC" if sort_order.lower() == "asc" else "DESC"

        with self._get_connection() as conn:
            # 显式读取事务确保计数与列表来自同一个 WAL 快照。
            conn.execute("BEGIN")
            # 查询总数
            count_sql = f"SELECT COUNT(*) FROM analysis_traces t {where_clause}"
            total_count = conn.execute(count_sql, params).fetchone()[0]

            # 查询列表与关联 Token 汇总
            query_sql = f"""
                SELECT
                    t.*,
                    tu.total_tokens,
                    tu.estimated_cost,
                    cm.raw_message_count,
                    cm.cleaned_message_count,
                    cm.compression_ratio
                FROM analysis_traces t
                LEFT JOIN token_usage tu ON t.trace_id = tu.trace_id
                LEFT JOIN context_metrics cm ON t.trace_id = cm.trace_id
                {where_clause}
                ORDER BY {order_field} {order_direction}, t.trace_id {order_direction}
                LIMIT ? OFFSET ?
            """
            rows = conn.execute(query_sql, [*params, limit, offset]).fetchall()

            traces: list[dict[str, object]] = []
            for r in rows:
                item = dict(r)
                try:
                    extra = json.loads(item.pop("extra_json") or "{}")
                    if is_string_mapping(extra):
                        # 列表接口剔除大体积 Payload，极大降低传输流量
                        extra.pop("llm_prompts", None)
                        extra.pop("llm_attempts", None)
                        extra.pop("checkpoint_summary", None)
                    item["extra"] = extra if is_string_mapping(extra) else {}
                except Exception:
                    item["extra"] = {}
                traces.append(item)

            return traces, total_count

    def get_metrics_summary(self) -> dict[str, object]:
        """获取控制台顶部 KPI 指标与聚合数据"""
        now = time.time()
        local_tm = time.localtime(now)
        # 本地时间今日零点时间戳
        start_of_today = time.mktime(
            (local_tm.tm_year, local_tm.tm_mon, local_tm.tm_mday, 0, 0, 0, 0, 0, -1)
        )

        with self._get_connection() as conn:
            # 1. 总体概况
            overview = conn.execute(
                """
                SELECT
                    COUNT(*) as total_traces,
                    SUM(CASE WHEN status IN ('succeeded', 'warning', 'completed') THEN 1 ELSE 0 END) as succeeded_count,
                    SUM(CASE WHEN status = 'warning' THEN 1 ELSE 0 END) as warning_count,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed_count,
                    AVG(CASE WHEN status IN ('succeeded', 'warning', 'completed') THEN duration_ms ELSE NULL END) as avg_duration_ms
                FROM analysis_traces;
                """
            ).fetchone()

            # 2. 今日数据
            today_data = conn.execute(
                """
                SELECT
                    COUNT(*) as today_traces,
                    COUNT(DISTINCT group_id) as today_active_groups
                FROM analysis_traces
                WHERE started_at >= ?;
                """,
                (start_of_today,),
            ).fetchone()

            # 3. Token 累计总数与成本
            token_stats = conn.execute(
                """
                SELECT
                    SUM(total_tokens) as total_tokens_spent,
                    SUM(estimated_cost) as total_cost_spent
                FROM token_usage;
                """
            ).fetchone()

            # 4. 今日 Token 消耗
            today_tokens = conn.execute(
                """
                SELECT
                    SUM(tu.total_tokens) as today_tokens_spent,
                    SUM(tu.estimated_cost) as today_cost_spent
                FROM token_usage tu
                JOIN analysis_traces t ON tu.trace_id = t.trace_id
                WHERE t.started_at >= ?;
                """,
                (start_of_today,),
            ).fetchone()

            # 按完成时间读取最近五条有实测耗时的成功记录，兼容带警告完成及旧状态。
            latest = conn.execute(
                """
                SELECT duration_ms FROM analysis_traces
                WHERE status IN ('succeeded', 'warning', 'completed')
                    AND completed_at IS NOT NULL AND duration_ms > 0
                ORDER BY completed_at DESC, started_at DESC, trace_id DESC LIMIT 5
                """
            ).fetchall()

            return {
                "analysis_performance": {
                    "recent_durations_ms": [row["duration_ms"] for row in latest],
                },
                "total_traces": overview["total_traces"] or 0,
                "succeeded_count": overview["succeeded_count"] or 0,
                "failed_count": overview["failed_count"] or 0,
                "success_rate": (
                    round(
                        (overview["succeeded_count"] or 0)
                        / max(1, overview["total_traces"] or 1)
                        * 100,
                        1,
                    )
                ),
                "avg_duration_ms": round(overview["avg_duration_ms"] or 0.0, 1),
                "today_traces": today_data["today_traces"] or 0,
                "today_active_groups": today_data["today_active_groups"] or 0,
                "total_tokens_spent": token_stats["total_tokens_spent"] or 0,
                "total_cost_spent": round(token_stats["total_cost_spent"] or 0.0, 4),
                "today_tokens_spent": today_tokens["today_tokens_spent"] or 0,
                "today_cost_spent": round(today_tokens["today_cost_spent"] or 0.0, 4),
                "trends": self.get_analytics_trends(granularity="day", range_count=14),
            }

    def get_analytics_trends(
        self, granularity: str = "day", range_count: int = 14
    ) -> dict[str, object]:
        """按小时或日聚合趋势，并返回同一时间范围的服务商与模型分布。

        Args:
            granularity: hour 表示小时，其他值沿用按日统计。
            range_count: 时间桶数量；小时最多 168 个，日最多 90 个。

        Returns:
            包含时间点、服务商分布和模型分布的统计结果。
        """
        now = time.time()
        local_tm = time.localtime(now)
        hourly = granularity == "hour"
        count = max(1, min(range_count, 168 if hourly else 90))
        interval = 3600 if hourly else 86400
        current_start = time.mktime(
            (
                local_tm.tm_year,
                local_tm.tm_mon,
                local_tm.tm_mday,
                local_tm.tm_hour if hourly else 0,
                0,
                0,
                0,
                0,
                -1,
            )
        )
        start_timestamp = current_start - ((count - 1) * interval)
        trend_map: dict[str, dict[str, object]] = {}
        for index in range(count):
            timestamp = start_timestamp + index * interval
            local_bucket = time.localtime(timestamp)
            key = time.strftime(
                "%Y-%m-%d %H:00" if hourly else "%Y-%m-%d", local_bucket
            )
            display = f"{local_bucket.tm_mon}/{local_bucket.tm_mday}"
            if hourly:
                display += f" {local_bucket.tm_hour:02d}:00"
            trend_map[key] = {
                "date": display,
                "date_full": key,
                "timestamp": timestamp,
                "request_count": 0,
                "succeeded_count": 0,
                "failed_count": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "estimated_cost": 0.0,
            }

        # SQL 表达式仅由固定的小时/日模式选择，外部值始终通过参数绑定。
        bucket_expression = (
            "strftime('%Y-%m-%d %H:00', datetime(t.started_at, 'unixepoch', 'localtime'))"
            if hourly
            else "date(t.started_at, 'unixepoch', 'localtime')"
        )
        with self._get_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {bucket_expression} AS bucket_key,
                    COUNT(t.trace_id) AS request_count,
                    SUM(CASE WHEN t.status IN ('succeeded', 'warning', 'completed') THEN 1 ELSE 0 END) AS succeeded_count,
                    SUM(CASE WHEN t.status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                    COALESCE(SUM(tu.prompt_tokens), 0) AS prompt_tokens,
                    COALESCE(SUM(tu.completion_tokens), 0) AS completion_tokens,
                    COALESCE(SUM(tu.total_tokens), 0) AS total_tokens,
                    COALESCE(SUM(tu.estimated_cost), 0.0) AS estimated_cost
                FROM analysis_traces t
                LEFT JOIN token_usage tu ON t.trace_id = tu.trace_id
                WHERE t.started_at >= ? AND t.started_at <= ?
                GROUP BY bucket_key;
                """,
                (start_timestamp, now),
            ).fetchall()
            usage_rows = conn.execute(
                """
                SELECT t.extra_json, COALESCE(tu.total_tokens, 0) AS total_tokens
                FROM analysis_traces t
                LEFT JOIN token_usage tu ON t.trace_id = tu.trace_id
                WHERE t.started_at >= ? AND t.started_at <= ?;
                """,
                (start_timestamp, now),
            ).fetchall()

        for row in rows:
            point = trend_map.get(row["bucket_key"])
            if point is None:
                continue
            for field in (
                "request_count",
                "succeeded_count",
                "failed_count",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
            ):
                point[field] = row[field] or 0
            point["estimated_cost"] = round(row["estimated_cost"] or 0.0, 4)
        provider_breakdown, model_breakdown = self._build_usage_breakdowns(usage_rows)
        return {
            "granularity": granularity,
            "range_count": range_count,
            "points": list(trend_map.values()),
            "provider_breakdown": provider_breakdown,
            "model_breakdown": model_breakdown,
        }

    @staticmethod
    def _build_usage_breakdowns(
        usage_rows: list[sqlite3.Row],
    ) -> tuple[list[TokenBreakdownItem], list[TokenBreakdownItem]]:
        """按历史任务元数据归集服务商和模型消耗，保留每条记录的全部 Token。

        Args:
            usage_rows: 已限定时间范围的追踪元数据和 Token 总量。

        Returns:
            按消耗倒序排列的服务商分布与模型分布。
        """
        invalid_provider_names = {
            "default",
            "default_provider",
            "quality_provider_id",
            "none",
            "",
        }
        invalid_model_names = {"default", "default_model", "none", ""}
        provider_map: dict[str, TokenBreakdownItem] = {}
        model_map: dict[str, TokenBreakdownItem] = {}

        for tw in usage_rows:
            extra = _load_json_object(tw["extra_json"])

            llm_prompts = extra.get("llm_prompts", {})

            # 收集有效 provider_id
            providers_in_trace: set[str] = set()
            models_in_trace: set[str] = set()

            if is_string_mapping(llm_prompts):
                for _, p_info in llm_prompts.items():
                    if is_string_mapping(p_info):
                        p_id = str(p_info.get("provider_id", "")).strip()
                        if p_id and p_id.lower() not in invalid_provider_names:
                            providers_in_trace.add(p_id)
                        m_id = str(p_info.get("model", "")).strip()
                        if m_id and m_id.lower() not in invalid_model_names:
                            models_in_trace.add(m_id)

            if not providers_in_trace:
                fallback_p = str(extra.get("provider_id", "")).strip()
                if fallback_p and fallback_p.lower() not in invalid_provider_names:
                    providers_in_trace.add(fallback_p)
                else:
                    providers_in_trace.add("默认会话服务商")

            if not models_in_trace:
                fallback_m = str(
                    extra.get("model") or extra.get("model_id") or ""
                ).strip()
                if fallback_m and fallback_m.lower() not in invalid_model_names:
                    models_in_trace.add(fallback_m)
                else:
                    models_in_trace.add("默认会话模型")

            total_tokens = int(tw["total_tokens"] or 0)
            for names, breakdown in (
                (providers_in_trace, provider_map),
                (models_in_trace, model_map),
            ):
                quotient, remainder = divmod(total_tokens, len(names))
                for index, name in enumerate(sorted(names)):
                    item = breakdown.setdefault(
                        name, {"name": name, "total_tokens": 0, "request_count": 0}
                    )
                    item["total_tokens"] += quotient + (index < remainder)
                    item["request_count"] += 1
        provider_breakdown = [
            p
            for p in sorted(
                provider_map.values(),
                key=lambda x: int(x["total_tokens"]),
                reverse=True,
            )
            if int(p["total_tokens"]) > 0 or int(p["request_count"]) > 0
        ]
        model_breakdown = [
            m
            for m in sorted(
                model_map.values(),
                key=lambda x: int(x["total_tokens"]),
                reverse=True,
            )
            if int(m["total_tokens"]) > 0 or int(m["request_count"]) > 0
        ]

        return provider_breakdown, model_breakdown

    def _db_file_sizes(self) -> tuple[int, int, int]:
        """读取主数据库文件、WAL 与 SHM 辅助文件的当前字节占用。"""
        wal_path = self.db_path.with_name(f"{self.db_path.name}-wal")
        shm_path = self.db_path.with_name(f"{self.db_path.name}-shm")
        sizes: list[int] = []
        for path in (self.db_path, wal_path, shm_path):
            try:
                sizes.append(path.stat().st_size if path.is_file() else 0)
            except OSError:
                sizes.append(0)
        return sizes[0], sizes[1], sizes[2]

    def get_storage_stats(self) -> TraceStorageStats:
        """获取 traces.db 的文件占用、空闲页、链路提示词与阶段快照统计信息。

        Returns:
            TraceStorageStats: 数据库物理占用与分表体积明细。
        """
        db_bytes, wal_bytes, shm_bytes = self._db_file_sizes()
        now = time.time()
        with self._get_connection() as conn:
            page_count = int(conn.execute("PRAGMA page_count;").fetchone()[0] or 0)
            page_size = int(conn.execute("PRAGMA page_size;").fetchone()[0] or 0)
            freelist_count = int(
                conn.execute("PRAGMA freelist_count;").fetchone()[0] or 0
            )

            trace_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    MIN(started_at) AS oldest_started_at,
                    SUM(CASE WHEN extra_json LIKE '%"prompts_slimmed_at"%' THEN 1 ELSE 0 END) AS slimmed_count,
                    COALESCE(SUM(CASE WHEN extra_json LIKE '%"llm_prompts"%' THEN LENGTH(CAST(extra_json AS BLOB)) ELSE 0 END), 0) AS extra_prompt_bytes
                FROM analysis_traces
                """
            ).fetchone()
            span_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN stage_payload_json LIKE '%"prompts"%' THEN LENGTH(CAST(stage_payload_json AS BLOB)) ELSE 0 END), 0) AS span_prompt_bytes
                FROM trace_spans
                """
            ).fetchone()
            artifact_count = int(
                conn.execute("SELECT COUNT(*) FROM report_artifacts").fetchone()[0] or 0
            )

            checkpoint_count = 0
            intermediate_checkpoint_count = 0
            intermediate_checkpoint_bytes = 0
            llm_analysis_checkpoint_count = 0
            llm_analysis_checkpoint_bytes = 0
            expired_checkpoint_count = 0

            has_checkpoints = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'stage_checkpoints'"
                ).fetchone()
                is not None
            )
            if has_checkpoints:
                placeholders = ",".join("?" for _ in _LLM_ANALYSIS_CHECKPOINT_STAGES)
                cp_row = conn.execute(
                    f"""
                    SELECT
                        COUNT(*) AS total,
                        SUM(CASE WHEN stage_name NOT IN ({placeholders}) THEN 1 ELSE 0 END) AS inter_count,
                        COALESCE(SUM(CASE WHEN stage_name NOT IN ({placeholders}) THEN LENGTH(CAST(data_json AS BLOB)) ELSE 0 END), 0) AS inter_bytes,
                        SUM(CASE WHEN stage_name IN ({placeholders}) THEN 1 ELSE 0 END) AS llm_count,
                        COALESCE(SUM(CASE WHEN stage_name IN ({placeholders}) THEN LENGTH(CAST(data_json AS BLOB)) ELSE 0 END), 0) AS llm_bytes,
                        SUM(CASE WHEN expire_at < ? THEN 1 ELSE 0 END) AS expired_count
                    FROM stage_checkpoints
                    """,
                    (
                        *_LLM_ANALYSIS_CHECKPOINT_STAGES,
                        *_LLM_ANALYSIS_CHECKPOINT_STAGES,
                        *_LLM_ANALYSIS_CHECKPOINT_STAGES,
                        *_LLM_ANALYSIS_CHECKPOINT_STAGES,
                        now,
                    ),
                ).fetchone()
                if cp_row:
                    checkpoint_count = int(cp_row["total"] or 0)
                    intermediate_checkpoint_count = int(cp_row["inter_count"] or 0)
                    intermediate_checkpoint_bytes = int(cp_row["inter_bytes"] or 0)
                    llm_analysis_checkpoint_count = int(cp_row["llm_count"] or 0)
                    llm_analysis_checkpoint_bytes = int(cp_row["llm_bytes"] or 0)
                    expired_checkpoint_count = int(cp_row["expired_count"] or 0)

        oldest_raw = trace_row["oldest_started_at"] if trace_row else None
        oldest_trace_at = (
            float(oldest_raw) if isinstance(oldest_raw, (int, float)) else None
        )
        return {
            "db_bytes": db_bytes,
            "wal_bytes": wal_bytes,
            "shm_bytes": shm_bytes,
            "size_bytes": db_bytes + wal_bytes + shm_bytes,
            "page_count": page_count,
            "page_size": page_size,
            "freelist_count": freelist_count,
            "reclaimable_bytes": freelist_count * page_size,
            "trace_count": int(trace_row["total"] or 0) if trace_row else 0,
            "span_count": int(span_row["total"] or 0) if span_row else 0,
            "slimmed_trace_count": (
                int(trace_row["slimmed_count"] or 0) if trace_row else 0
            ),
            "prompt_payload_bytes": (
                int(trace_row["extra_prompt_bytes"] or 0) if trace_row else 0
            )
            + (int(span_row["span_prompt_bytes"] or 0) if span_row else 0),
            "report_artifact_count": artifact_count,
            "checkpoint_count": checkpoint_count,
            "intermediate_checkpoint_count": intermediate_checkpoint_count,
            "intermediate_checkpoint_bytes": intermediate_checkpoint_bytes,
            "llm_analysis_checkpoint_count": llm_analysis_checkpoint_count,
            "llm_analysis_checkpoint_bytes": llm_analysis_checkpoint_bytes,
            "expired_checkpoint_count": expired_checkpoint_count,
            "oldest_trace_at": oldest_trace_at,
        }

    def slim_old_trace_payloads(self, days: int = 7) -> TraceSlimResult:
        """瘦身超过指定天数的历史链路提示词正文，保留模型归属与 Token 元数据。

        Args:
            days: 完整提示词正文保留天数（默认 7 天）。

        Returns:
            TraceSlimResult: 瘦身命中的链路数、Span 数与释放的 JSON 字节数。
        """
        now = time.time()
        cutoff_time = now - (max(1, days) * 86400)
        slimmed_traces = 0
        slimmed_spans = 0
        freed_payload_bytes = 0

        with self._get_connection() as conn:
            trace_rows = conn.execute(
                """
                SELECT trace_id, extra_json
                FROM analysis_traces
                WHERE started_at < ?
                  AND status != 'running'
                  AND extra_json LIKE '%"llm_prompts"%'
                """,
                (cutoff_time,),
            ).fetchall()

            for row in trace_rows:
                raw_json = str(row["extra_json"] or "")
                extra = _load_json_object(raw_json)
                llm_prompts = extra.get("llm_prompts")
                if not is_string_mapping(llm_prompts):
                    continue
                changed = False
                slimmed_map: dict[str, object] = {}
                for key, entry in llm_prompts.items():
                    if isinstance(entry, str):
                        slimmed_map[key] = {"slimmed": True}
                        changed = True
                    elif is_string_mapping(entry):
                        if any(
                            text_key in entry for text_key in _HEAVY_PROMPT_TEXT_KEYS
                        ):
                            trimmed = {
                                field_key: field_val
                                for field_key, field_val in entry.items()
                                if field_key not in _HEAVY_PROMPT_TEXT_KEYS
                            }
                            trimmed["slimmed"] = True
                            slimmed_map[key] = trimmed
                            changed = True
                        else:
                            slimmed_map[key] = entry
                    else:
                        slimmed_map[key] = entry

                if not changed:
                    continue

                extra["llm_prompts"] = slimmed_map
                extra["prompts_slimmed_at"] = round(now, 3)
                new_json = json.dumps(extra, ensure_ascii=False)
                conn.execute(
                    "UPDATE analysis_traces SET extra_json = ? WHERE trace_id = ?",
                    (new_json, str(row["trace_id"])),
                )
                slimmed_traces += 1
                freed_payload_bytes += max(
                    0, len(raw_json.encode("utf-8")) - len(new_json.encode("utf-8"))
                )

            span_rows = conn.execute(
                """
                SELECT s.span_id, s.stage_payload_json
                FROM trace_spans s
                INNER JOIN analysis_traces t ON s.trace_id = t.trace_id
                WHERE t.started_at < ?
                  AND t.status != 'running'
                  AND s.stage_name = ?
                  AND s.stage_payload_json LIKE '%"prompts"%'
                """,
                (cutoff_time, AnalysisStage.LLM_ANALYSIS.value),
            ).fetchall()

            for row in span_rows:
                raw_span_json = str(row["stage_payload_json"] or "")
                payload = _load_json_object(raw_span_json)
                if "prompts" not in payload:
                    continue
                payload.pop("prompts", None)
                new_span_json = json.dumps(payload, ensure_ascii=False)
                conn.execute(
                    "UPDATE trace_spans SET stage_payload_json = ? WHERE span_id = ?",
                    (new_span_json, str(row["span_id"])),
                )
                slimmed_spans += 1
                freed_payload_bytes += max(
                    0,
                    len(raw_span_json.encode("utf-8"))
                    - len(new_span_json.encode("utf-8")),
                )

        return {
            "slimmed_traces": slimmed_traces,
            "slimmed_spans": slimmed_spans,
            "freed_payload_bytes": freed_payload_bytes,
        }

    def reclaim_space(self, *, force_vacuum: bool = False) -> TraceVacuumResult:
        """回收 SQLite 空闲页并截断 WAL 文件，使磁盘体积真正缩小。

        Args:
            force_vacuum: 为真时强制执行完整 VACUUM 整理；否则按空闲页占比自动选择增量回收或完整 VACUUM。

        Returns:
            TraceVacuumResult: 回收前后的字节变化与所采用的回收方式。
        """
        before_bytes = sum(self._db_file_sizes())
        vacuum_mode = "wal_checkpoint"

        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            page_count = int(conn.execute("PRAGMA page_count;").fetchone()[0] or 0)
            page_size = int(conn.execute("PRAGMA page_size;").fetchone()[0] or 0)
            freelist_count = int(
                conn.execute("PRAGMA freelist_count;").fetchone()[0] or 0
            )
            auto_vacuum = int(conn.execute("PRAGMA auto_vacuum;").fetchone()[0] or 0)
            reclaimable = freelist_count * page_size

            needs_full_vacuum = force_vacuum or (
                freelist_count > 0
                and (
                    auto_vacuum != 2
                    or reclaimable >= 4 * 1024 * 1024
                    or (page_count > 0 and freelist_count / page_count >= 0.15)
                )
            )
            if needs_full_vacuum:
                if auto_vacuum != 2:
                    conn.execute("PRAGMA auto_vacuum = INCREMENTAL;")
                conn.execute("VACUUM;")
                vacuum_mode = "full_vacuum"
            elif freelist_count > 0:
                conn.execute("PRAGMA incremental_vacuum;")
                vacuum_mode = "incremental_vacuum"

            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        finally:
            conn.close()

        after_bytes = sum(self._db_file_sizes())
        return {
            "before_bytes": before_bytes,
            "after_bytes": after_bytes,
            "reclaimed_bytes": max(0, before_bytes - after_bytes),
            "vacuum_mode": vacuum_mode,
        }

    def cleanup_old_traces(self, days: int = 30, max_count: int = 20000) -> int:
        """根据保留天数（默认30天）或最大条数上限清理旧的非运行中 Trace 数据。"""
        cutoff_time = time.time() - (days * 86400)
        deleted_count = 0

        with self._get_connection() as conn:
            # 1. 按过期时间清理（跳过仍在执行中的任务）
            cursor = conn.execute(
                "DELETE FROM analysis_traces WHERE started_at < ? AND status != 'running'",
                (cutoff_time,),
            )
            deleted_count += max(0, cursor.rowcount)

            # 2. 按最大数量上限清理多余数据
            total_count = int(
                conn.execute("SELECT COUNT(*) FROM analysis_traces").fetchone()[0] or 0
            )
            if total_count > max_count:
                excess = total_count - max_count
                excess_cursor = conn.execute(
                    """
                    DELETE FROM analysis_traces
                    WHERE trace_id IN (
                        SELECT trace_id FROM analysis_traces
                        WHERE status != 'running'
                        ORDER BY started_at ASC LIMIT ?
                    );
                    """,
                    (excess,),
                )
                deleted_count += max(0, excess_cursor.rowcount)

        return deleted_count

    def delete_trace(self, trace_id: str) -> bool:
        """删除指定 Trace 记录及其所有关联数据 (级联外键已开启)"""
        with self._get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM analysis_traces WHERE trace_id = ?", (trace_id,)
            )
            return cursor.rowcount > 0

    def clear_all_traces(self) -> int:
        """清空所有 Trace 历史记录"""
        with self._get_connection() as conn:
            cursor = conn.execute("DELETE FROM analysis_traces")
            return cursor.rowcount
