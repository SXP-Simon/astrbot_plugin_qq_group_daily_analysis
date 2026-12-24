"""
阶段 Checkpoint 缓存仓储 - 支持分析子阶段产物缓存与局部断点续跑 (Partial Resume)
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from ...domain.repositories.persistence_repository import ICheckpointStore

LLM_ANALYSIS_CHECKPOINT_STAGES: frozenset[str] = frozenset(
    {"LLM_ANALYSIS", "ON_DEMAND_ANALYSIS"}
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from ...domain.value_objects.analysis_results import (
        CheckpointDetailPayload,
        CheckpointGroupPayload,
        CheckpointSummaryPayload,
    )
    from ...domain.value_objects.storage_maintenance import CheckpointCleanupResult


class CheckpointStore(ICheckpointStore):
    """阶段 Checkpoint 存储器，用于在子阶段失败时实现秒级局部重试并节省 Token"""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_connection(self) -> Generator[sqlite3.Connection]:
        """在当前调用线程管理连接和事务，确保异常回滚且及时释放句柄。"""
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stage_checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    group_id TEXT NOT NULL,
                    date_str TEXT NOT NULL,
                    stage_name TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expire_at REAL NOT NULL,
                    trace_id TEXT DEFAULT ''
                );
                """
            )
            # 增量升级：如果历史旧表缺少 trace_id 字段则自动追加
            cursor = conn.execute("PRAGMA table_info(stage_checkpoints);")
            columns = [row["name"] for row in cursor.fetchall()]
            if "trace_id" not in columns:
                try:
                    conn.execute(
                        "ALTER TABLE stage_checkpoints ADD COLUMN trace_id TEXT DEFAULT '';"
                    )
                except Exception:
                    pass

            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chk_group_date ON stage_checkpoints(group_id, date_str);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chk_trace_stage ON stage_checkpoints(trace_id, stage_name);"
            )

    def save_checkpoint(
        self,
        group_id: str,
        date_str: str,
        stage_name: str,
        data: object,
        trace_id: str = "",
        ttl_seconds: int = 86400 * 30,
    ) -> None:
        """保存阶段产物快照（默认保留 30 天）。

        支持通过 trace_id 进行任务级精准隔离；若未传入 trace_id 则兼容按天回退。
        """
        # 若指定了 trace_id，则快照主键绑定任务实例（绝不与同天其他任务发生碰撞或覆盖）
        if trace_id:
            checkpoint_id = f"{group_id}_{date_str}_{stage_name}_{trace_id}"
        else:
            checkpoint_id = f"{group_id}_{date_str}_{stage_name}"

        now = time.time()
        effective_ttl = (
            int(ttl_seconds) if type(ttl_seconds) in (int, float) else 86400 * 30
        )
        expire_at = now + effective_ttl

        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO stage_checkpoints (
                    checkpoint_id, group_id, date_str, stage_name, data_json, created_at, expire_at, trace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(checkpoint_id) DO UPDATE SET
                    data_json=excluded.data_json,
                    created_at=excluded.created_at,
                    expire_at=excluded.expire_at,
                    trace_id=excluded.trace_id;
                """,
                (
                    checkpoint_id,
                    str(group_id),
                    str(date_str),
                    stage_name,
                    json.dumps(data, ensure_ascii=False),
                    now,
                    expire_at,
                    str(trace_id or ""),
                ),
            )

    def get_checkpoint(
        self,
        group_id: str,
        date_str: str,
        stage_name: str,
        trace_id: str = "",
    ) -> object | None:
        """读取有效的阶段产物快照。

        指定 trace_id 时只匹配该任务；未指定时保留按群及日期的旧只读查询。
        """
        now = time.time()

        with self._get_connection() as conn:
            row = None
            if trace_id:
                # 1. 优先按专属 task checkpoint_id 查找
                scoped_id = f"{group_id}_{date_str}_{stage_name}_{trace_id}"
                row = conn.execute(
                    "SELECT * FROM stage_checkpoints WHERE checkpoint_id = ? AND expire_at >= ?",
                    (scoped_id, now),
                ).fetchone()

                # 2. 如果 scoped_id 没找到，尝试按 (trace_id, stage_name) 查找
                if not row:
                    row = conn.execute(
                        "SELECT * FROM stage_checkpoints WHERE group_id = ? AND date_str = ? AND trace_id = ? AND stage_name = ? AND expire_at >= ? ORDER BY created_at DESC LIMIT 1",
                        (str(group_id), str(date_str), str(trace_id), stage_name, now),
                    ).fetchone()

            # 精确任务查询不得回退到归属不明的群级旧快照。
            # 无任务身份的旧查询仍保留原有只读行为。
            if not row and not trace_id:
                row = conn.execute(
                    "SELECT * FROM stage_checkpoints WHERE group_id = ? AND date_str = ? AND stage_name = ? AND expire_at >= ? ORDER BY created_at DESC LIMIT 1",
                    (str(group_id), str(date_str), stage_name, now),
                ).fetchone()

            if not row:
                return None

            try:
                return json.loads(row["data_json"])
            except Exception:
                return None

    def clear_checkpoints(self, group_id: str, date_str: str) -> None:
        """任务全部成功后清理该群当天的临时 Checkpoint。

        Args:
            group_id: 群号。
            date_str: 日期字符串。
        """
        with self._get_connection() as conn:
            conn.execute(
                "DELETE FROM stage_checkpoints WHERE group_id = ? AND date_str = ?",
                (str(group_id), str(date_str)),
            )

    def get_checkpoints_by_group_date(
        self, group_id: str, date_str: str
    ) -> list[CheckpointSummaryPayload]:
        """获取指定群在指定日期的所有有效 Checkpoint 快照摘要列表。

        Args:
            group_id: 群号。
            date_str: 日期字符串（YYYY-MM-DD）。

        Returns:
            list[CheckpointSummaryPayload]: Checkpoint 摘要元数据列表。
        """
        now = time.time()
        with self._get_connection() as conn:
            rows = conn.execute(
                """
                SELECT checkpoint_id, group_id, date_str, stage_name, created_at, expire_at, LENGTH(data_json) as data_size
                FROM stage_checkpoints
                WHERE group_id = ? AND date_str = ? AND expire_at >= ?
                ORDER BY created_at ASC
                """,
                (str(group_id), str(date_str), now),
            ).fetchall()
            return [
                {
                    "checkpoint_id": row["checkpoint_id"],
                    "group_id": row["group_id"],
                    "date_str": row["date_str"],
                    "stage_name": row["stage_name"],
                    "created_at": row["created_at"],
                    "expire_at": row["expire_at"],
                    "data_size": row["data_size"],
                }
                for row in rows
            ]

    def get_checkpoints_by_date_range(
        self,
        group_id: str,
        start_date: str,
        end_date: str,
        stage_name: str = "LLM_ANALYSIS",
    ) -> list[dict[str, object]]:
        """按日期范围查询指定群在各自然日最新有效的一份阶段 Checkpoint 详情列表。

        采用 SQL 窗口去重，同一天存在多份时取 MAX(created_at)，按日期升序返回。

        Args:
            group_id: 群号。
            start_date: 起始日期（YYYY-MM-DD）。
            end_date: 截止日期（YYYY-MM-DD）。
            stage_name: 阶段名称（默认为 LLM_ANALYSIS）。

        Returns:
            list[dict[str, object]]: 包含 checkpoint_id, date_str, created_at, data 的详情字典列表。
        """
        now = time.time()
        with self._get_connection() as conn:
            query = """
                WITH ranked_checkpoints AS (
                    SELECT checkpoint_id, group_id, date_str, stage_name, data_json, created_at, expire_at, trace_id,
                           ROW_NUMBER() OVER (PARTITION BY date_str ORDER BY created_at DESC) AS rn
                    FROM stage_checkpoints
                    WHERE (group_id = ? OR group_id LIKE ?)
                      AND date_str >= ? AND date_str <= ?
                      AND stage_name = ?
                      AND expire_at >= ?
                )
                SELECT checkpoint_id, group_id, date_str, stage_name, data_json, created_at, expire_at, trace_id
                FROM ranked_checkpoints
                WHERE rn = 1
                ORDER BY date_str ASC;
            """
            rows = conn.execute(
                query,
                (
                    str(group_id),
                    f"%:{group_id}",
                    str(start_date),
                    str(end_date),
                    stage_name,
                    now,
                ),
            ).fetchall()

            results: list[dict[str, object]] = []
            for row in rows:
                try:
                    data = json.loads(row["data_json"])
                except Exception:
                    data = row["data_json"]
                results.append(
                    {
                        "checkpoint_id": row["checkpoint_id"],
                        "group_id": row["group_id"],
                        "date_str": row["date_str"],
                        "stage_name": row["stage_name"],
                        "trace_id": row["trace_id"] or "",
                        "created_at": row["created_at"],
                        "created_at_formatted": time.strftime(
                            "%Y-%m-%d %H:%M:%S", time.localtime(row["created_at"])
                        ),
                        "data": data,
                    }
                )
            return results

    def delete_checkpoint(
        self,
        group_id: str,
        date_str: str,
        stage_name: str,
        trace_id: str = "",
    ) -> bool:
        """单点删除指定阶段 Checkpoint。

        Args:
            group_id: 群号。
            date_str: 日期字符串（YYYY-MM-DD）。
            stage_name: 阶段名称。
            trace_id: 可选任务ID。

        Returns:
            bool: 是否成功删除。
        """
        with self._get_connection() as conn:
            if trace_id:
                scoped_id = f"{group_id}_{date_str}_{stage_name}_{trace_id}"
                cursor = conn.execute(
                    "DELETE FROM stage_checkpoints WHERE checkpoint_id = ? OR (group_id = ? AND date_str = ? AND stage_name = ? AND trace_id = ?)",
                    (
                        scoped_id,
                        str(group_id),
                        str(date_str),
                        stage_name,
                        str(trace_id),
                    ),
                )
                # 指定任务的删除只能命中该任务，不能回退删除旧共享记录。
                return cursor.rowcount > 0

            legacy_id = f"{group_id}_{date_str}_{stage_name}"
            cursor = conn.execute(
                "DELETE FROM stage_checkpoints WHERE checkpoint_id = ?",
                (legacy_id,),
            )
            return cursor.rowcount > 0

    def replace_checkpoint_data(
        self, checkpoint_id: str, expected_data: object, data: object
    ) -> bool:
        """在同一事务中比较并替换产物，原样保留快照生命周期。

        Args:
            checkpoint_id: 列表中选定的精确主键。
            expected_data: 编辑前的产物。
            data: 新产物。

        Returns:
            未过期且内容未被其他任务修改时返回真。
        """
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT data_json FROM stage_checkpoints WHERE checkpoint_id = ? AND expire_at >= ?",
                (checkpoint_id, time.time()),
            ).fetchone()
            if not row or json.loads(row["data_json"]) != expected_data:
                return False
            updated = conn.execute(
                "UPDATE stage_checkpoints SET data_json = ? WHERE checkpoint_id = ? AND data_json = ?",
                (payload, checkpoint_id, row["data_json"]),
            )
            return updated.rowcount == 1

    def list_all_checkpoints(
        self,
        limit: int = 50,
        offset: int = 0,
        group_id: str | None = None,
        date_str: str | None = None,
        stage_name: str | None = None,
        trace_id: str | None = None,
        platform: str | None = None,
    ) -> tuple[list[CheckpointSummaryPayload], int]:
        """多维条件分页查询有效 Checkpoint 列表。

        Args:
            limit: 分页数量限制。
            offset: 偏移量。
            group_id: 可选群号筛选。
            date_str: 可选日期筛选。
            stage_name: 可选阶段筛选。
            trace_id: 可选 TraceID 筛选。
            platform: 可选平台标识，空字符串仅筛选未知平台。

        Returns:
            tuple[list[CheckpointSummaryPayload], int]: Checkpoint 列表与总数。
        """
        now = time.time()
        conditions = ["expire_at >= ?"]
        params: list[object] = [now]

        if group_id:
            conditions.append("group_id = ?")
            params.append(str(group_id))
        if date_str:
            conditions.append("date_str = ?")
            params.append(str(date_str))
        if stage_name:
            conditions.append("stage_name = ?")
            params.append(str(stage_name))
        if trace_id:
            conditions.append("trace_id = ?")
            params.append(str(trace_id))

        where_clause = " AND ".join(conditions)

        with self._get_connection() as conn:
            conn.execute("BEGIN")
            # 独立仓储和历史数据库可能尚无 Trace 表，不能因此丢失快照。
            has_traces = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'analysis_traces'"
                ).fetchone()
                is not None
            )
            source = "stage_checkpoints"
            if has_traces:
                source = """(SELECT c.*, COALESCE(t.platform, '') AS platform,
                    COALESCE(t.group_name, '') AS group_name FROM stage_checkpoints c
                    LEFT JOIN analysis_traces t ON c.trace_id = t.trace_id AND c.group_id = t.group_id)"""
            else:
                source = "(SELECT *, '' AS platform, '' AS group_name FROM stage_checkpoints)"
            if platform is not None:
                where_clause += " AND platform = ?"
                params.append(platform)
            count_row = conn.execute(
                f"SELECT COUNT(*) as total FROM {source} WHERE {where_clause}",
                params,
            ).fetchone()
            total = count_row["total"] if count_row else 0

            query_sql = f"""
                SELECT checkpoint_id, group_id, date_str, stage_name, created_at, expire_at, trace_id, platform, group_name, LENGTH(data_json) as data_size
                FROM {source}
                WHERE {where_clause}
                ORDER BY created_at DESC, checkpoint_id DESC
                LIMIT ? OFFSET ?
            """
            rows = conn.execute(query_sql, [*params, limit, offset]).fetchall()
            items: list[CheckpointSummaryPayload] = [
                {
                    "checkpoint_id": row["checkpoint_id"],
                    "group_id": row["group_id"],
                    "platform": row["platform"],
                    "group_name": row["group_name"],
                    "date_str": row["date_str"],
                    "stage_name": row["stage_name"],
                    "trace_id": row["trace_id"] or "",
                    "created_at": row["created_at"],
                    "created_at_formatted": time.strftime(
                        "%Y-%m-%d %H:%M:%S", time.localtime(row["created_at"])
                    ),
                    "expire_at": row["expire_at"],
                    "data_size": row["data_size"],
                    "data_size_bytes": row["data_size"],
                }
                for row in rows
            ]
            return items, total

    def get_checkpoint_detail(
        self,
        group_id: str,
        date_str: str,
        stage_name: str,
        trace_id: str = "",
    ) -> CheckpointDetailPayload | None:
        """获取单个 Checkpoint 的元数据及反序列化后的产物 JSON。

        Args:
            group_id: 群号。
            date_str: 日期字符串。
            stage_name: 阶段名称。
            trace_id: 可选任务 TraceID。

        Returns:
            CheckpointDetailPayload | None: 包含 metadata 和 data 的字典，不存在或过期返回 None。
        """
        now = time.time()
        with self._get_connection() as conn:
            row = None
            if trace_id:
                scoped_id = f"{group_id}_{date_str}_{stage_name}_{trace_id}"
                row = conn.execute(
                    "SELECT * FROM stage_checkpoints WHERE checkpoint_id = ? AND expire_at >= ?",
                    (scoped_id, now),
                ).fetchone()
                if not row:
                    row = conn.execute(
                        "SELECT * FROM stage_checkpoints WHERE group_id = ? AND date_str = ? AND trace_id = ? AND stage_name = ? AND expire_at >= ? ORDER BY created_at DESC LIMIT 1",
                        (str(group_id), str(date_str), str(trace_id), stage_name, now),
                    ).fetchone()

            if not row and not trace_id:
                legacy_id = f"{group_id}_{date_str}_{stage_name}"
                row = conn.execute(
                    "SELECT * FROM stage_checkpoints WHERE checkpoint_id = ?",
                    (legacy_id,),
                ).fetchone()

            if not row or row["expire_at"] < now:
                return None
            try:
                data = json.loads(row["data_json"])
            except Exception:
                data = row["data_json"]

            return {
                "checkpoint_id": row["checkpoint_id"],
                "group_id": row["group_id"],
                "date_str": row["date_str"],
                "stage_name": row["stage_name"],
                "trace_id": row["trace_id"] or "",
                "created_at": row["created_at"],
                "created_at_formatted": time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.localtime(row["created_at"])
                ),
                "expire_at": row["expire_at"],
                "checkpoint_data": data,
                "data": data,
                "data_size": len(row["data_json"]),
                "data_size_bytes": len(row["data_json"]),
            }

    def get_distinct_checkpoint_groups(self) -> list[str]:
        """获取所有拥有有效 Checkpoint 记录的群号列表。

        Returns:
            list[str]: 去重群号列表。
        """
        now = time.time()
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT DISTINCT group_id FROM stage_checkpoints WHERE expire_at >= ? ORDER BY group_id ASC",
                (now,),
            ).fetchall()
            return [str(row["group_id"]) for row in rows if row["group_id"]]

    def get_checkpoint_group_sessions(self) -> list[CheckpointGroupPayload]:
        """读取有效快照的去重会话身份，不读取产物内容。

        Returns:
            平台与群号组合列表，缺少关联任务时平台与群名为空。
        """
        with self._get_connection() as conn:
            has_traces = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'analysis_traces'"
                ).fetchone()
                is not None
            )
            if has_traces:
                rows = conn.execute(
                    """SELECT c.group_id, COALESCE(t.platform, '') AS platform,
                    COALESCE(MAX(NULLIF(t.group_name, '')), '') AS group_name
                    FROM stage_checkpoints c LEFT JOIN analysis_traces t
                    ON c.trace_id = t.trace_id AND c.group_id = t.group_id
                    WHERE c.expire_at >= ? GROUP BY c.group_id, COALESCE(t.platform, '')
                    ORDER BY c.group_id, platform""",
                    (time.time(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT DISTINCT group_id, '' AS platform, '' AS group_name FROM stage_checkpoints WHERE expire_at >= ? ORDER BY group_id",
                    (time.time(),),
                ).fetchall()
            return [
                {
                    "group_id": str(row["group_id"]),
                    "platform": str(row["platform"]),
                    "group_name": str(row["group_name"]),
                }
                for row in rows
            ]

    def cleanup_expired(self) -> int:
        """清理所有已过期的 Checkpoint。

        Returns:
            int: 清理的过期记录数。
        """
        now = time.time()
        with self._get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM stage_checkpoints WHERE expire_at < ?", (now,)
            )
            return cursor.rowcount

    def cleanup_by_policy(
        self,
        *,
        trace_retention_days: int = 14,
        clean_llm_analysis: bool = False,
        llm_analysis_retention_days: int = 30,
    ) -> CheckpointCleanupResult:
        """按存储维护策略分类清理阶段快照。

        - 中间/重跑快照（CLEAN_MESSAGES、增量批次等）：清理超过保留天数或已过期的记录。
        - LLM 分析结果快照（LLM_ANALYSIS / ON_DEMAND_ANALYSIS）：默认不清理；
          仅在显式开启时清理超过保留天数或已过期的记录。

        Args:
            trace_retention_days: 中间/重跑快照保留天数。
            clean_llm_analysis: 是否清理历史 LLM 分析结果快照。
            llm_analysis_retention_days: LLM 分析结果快照保留天数。

        Returns:
            CheckpointCleanupResult: 分类清理统计结果。
        """
        now = time.time()
        intermediate_cutoff = now - (max(1, trace_retention_days) * 86400)
        llm_cutoff = now - (max(1, llm_analysis_retention_days) * 86400)
        llm_stages = sorted(LLM_ANALYSIS_CHECKPOINT_STAGES)
        placeholders = ",".join("?" for _ in llm_stages)

        with self._get_connection() as conn:
            intermediate_cursor = conn.execute(
                f"""
                DELETE FROM stage_checkpoints
                WHERE stage_name NOT IN ({placeholders})
                  AND (created_at < ? OR expire_at < ?)
                """,
                (*llm_stages, intermediate_cutoff, now),
            )
            deleted_intermediate = max(0, intermediate_cursor.rowcount)

            deleted_llm_analysis = 0
            if clean_llm_analysis:
                llm_cursor = conn.execute(
                    f"""
                    DELETE FROM stage_checkpoints
                    WHERE stage_name IN ({placeholders})
                      AND (created_at < ? OR expire_at < ?)
                    """,
                    (*llm_stages, llm_cutoff, now),
                )
                deleted_llm_analysis = max(0, llm_cursor.rowcount)

        return {
            "deleted_intermediate": deleted_intermediate,
            "deleted_llm_analysis": deleted_llm_analysis,
            "total_deleted": deleted_intermediate + deleted_llm_analysis,
        }
