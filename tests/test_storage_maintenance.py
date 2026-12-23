"""traces.db 定时清理、提示词瘦身、空间回收与 WebUI 接口测试。"""

from __future__ import annotations

import json
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.application.services.storage_maintenance_service import (
    StorageMaintenanceService,
)
from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.config.config_validation import validate_config_for_save
from src.infrastructure.persistence.checkpoint_store import CheckpointStore
from src.infrastructure.persistence.trace_sqlite_store import TraceSQLiteStore
from src.infrastructure.scheduler.auto_scheduler import AutoScheduler
from src.infrastructure.webui.active_task_manager import ActiveTaskManager
from src.infrastructure.webui.routes.data_management_routes import DataManagementRoutes
from src.shared.constants import AnalysisStage


def _make_config(overrides: dict[str, object] | None = None) -> ConfigManager:
    raw: dict[str, object] = {
        "basic": {"group_list_mode": "whitelist", "group_list": []},
        "auto_analysis": {
            "scheduled_group_list_mode": "whitelist",
            "scheduled_group_list": [],
            "auto_analysis_time": ["22:00"],
        },
        "storage_maintenance": {
            "auto_cleanup_enabled": True,
            "cleanup_time": "04:00",
            "trace_retention_days": 14,
            "trace_max_count": 5000,
            "slim_trace_payloads_enabled": True,
            "slim_trace_payloads_after_days": 7,
            "clean_llm_analysis_checkpoints": False,
            "llm_analysis_retention_days": 30,
            "auto_vacuum_enabled": True,
            **(overrides or {}),
        },
    }
    return ConfigManager(raw)  # type: ignore[arg-type]


def test_save_trace_deduplicates_llm_analysis_span_prompts(tmp_path):
    """LLM_ANALYSIS Span 落盘时不重复存储 prompts，读取时仍透明回填。"""
    db_path = tmp_path / "traces.db"
    store = TraceSQLiteStore(db_path)
    huge_prompt = "群聊记录正文" * 500
    prompts = {
        "topics": {
            "prompt": huge_prompt,
            "system_prompt": "系统提示词",
            "completion": "返回结果",
            "provider_id": "openai/main",
            "model": "gpt-4o",
            "tokens": 1200,
        }
    }
    store.save_trace(
        {
            "trace_id": "t-dedup",
            "group_id": "10001",
            "status": "running",
            "started_at": time.time(),
            "extra": {"llm_prompts": prompts},
            "spans": [
                {
                    "span_id": "s-llm",
                    "stage_name": AnalysisStage.LLM_ANALYSIS.value,
                    "status": "success",
                    "started_at": time.time(),
                    "payload": {"topics_count": 3, "prompts": prompts},
                }
            ],
        }
    )

    with sqlite3.connect(db_path) as conn:
        raw_span_payload = conn.execute(
            "SELECT stage_payload_json FROM trace_spans WHERE span_id = 's-llm'"
        ).fetchone()[0]
    assert "prompts" not in json.loads(raw_span_payload)

    detail = store.get_trace("t-dedup")
    assert detail is not None
    assert detail["spans"][0]["payload"]["prompts"]["topics"]["prompt"] == huge_prompt


def test_slim_old_trace_payloads_preserves_provider_metrics_and_recent_runs(tmp_path):
    """瘦身仅剥离超期非运行中链路的提示词正文，保留模型归属与近期/运行中链路。"""
    db_path = tmp_path / "traces.db"
    store = TraceSQLiteStore(db_path)
    now = time.time()
    big_text = "超长群聊消息正文" * 2000

    for tid, age_days, status in (
        ("old-done", 10, "succeeded"),
        ("recent-done", 3, "succeeded"),
        ("old-running", 10, "running"),
    ):
        store.save_trace(
            {
                "trace_id": tid,
                "group_id": "10001",
                "status": "running",
                "started_at": now - age_days * 86400,
                "extra": {
                    "llm_prompts": {
                        "topics": {
                            "prompt": big_text,
                            "system_prompt": "sys",
                            "completion": big_text,
                            "provider_id": "provider-a",
                            "model": "model-x",
                            "tokens": 500,
                        }
                    }
                },
                "token_usage": {
                    "prompt_tokens": 300,
                    "completion_tokens": 200,
                    "total_tokens": 500,
                },
            }
        )
        if status != "running":
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    "UPDATE analysis_traces SET status = ? WHERE trace_id = ?",
                    (status, tid),
                )

    result = store.slim_old_trace_payloads(days=7)
    assert result["slimmed_traces"] == 1
    assert result["freed_payload_bytes"] > 10_000

    old_detail = store.get_trace("old-done")
    assert old_detail is not None
    old_topic_prompt = old_detail["extra"]["llm_prompts"]["topics"]
    assert old_topic_prompt["slimmed"] is True
    assert old_topic_prompt["provider_id"] == "provider-a"
    assert old_topic_prompt["model"] == "model-x"
    assert "prompt" not in old_topic_prompt
    assert "completion" not in old_topic_prompt

    # 近期与运行中链路不受影响
    recent_detail = store.get_trace("recent-done")
    assert recent_detail is not None
    assert recent_detail["extra"]["llm_prompts"]["topics"]["prompt"] == big_text
    running_detail = store.get_trace("old-running")
    assert running_detail is not None
    assert running_detail["extra"]["llm_prompts"]["topics"]["prompt"] == big_text

    # 趋势分析中的服务商与模型归属仍然保持准确
    trends = store.get_analytics_trends(granularity="day", range_count=30)
    provider_names = [item["name"] for item in trends["provider_breakdown"]]
    assert "provider-a" in provider_names


def test_checkpoint_cleanup_by_policy_keeps_llm_results_by_default(tmp_path):
    """默认不清理 LLM 分析结果快照；开启清理后按保留天数清理。"""
    db_path = tmp_path / "traces.db"
    cp_store = CheckpointStore(db_path)
    now = time.time()

    cp_store.save_checkpoint(
        "g1", "2026-01-01", "CLEAN_MESSAGES", {"messages": ["a" * 5000]}, trace_id="t1"
    )
    cp_store.save_checkpoint(
        "g1", "2026-01-01", "INCREMENTAL_BATCH_01", {"batch": 1}, trace_id="t1"
    )
    cp_store.save_checkpoint(
        "g1", "2026-01-01", "LLM_ANALYSIS", {"topics": ["old"]}, trace_id="t1"
    )
    cp_store.save_checkpoint(
        "g1", "2026-01-20", "LLM_ANALYSIS", {"topics": ["recent"]}, trace_id="t2"
    )

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE stage_checkpoints SET created_at = ?, expire_at = ? WHERE trace_id = 't1'",
            (now - 45 * 86400, now - 15 * 86400),
        )
        conn.execute(
            "UPDATE stage_checkpoints SET created_at = ?, expire_at = ? WHERE trace_id = 't2'",
            (now - 10 * 86400, now + 20 * 86400),
        )

    # 默认策略：清理超期中间快照，但完整保留所有 LLM 分析结果快照
    res_default = cp_store.cleanup_by_policy(
        trace_retention_days=14,
        clean_llm_analysis=False,
        llm_analysis_retention_days=30,
    )
    assert res_default["deleted_intermediate"] == 2
    assert res_default["deleted_llm_analysis"] == 0

    with sqlite3.connect(db_path) as conn:
        remaining_stages = [
            row[0]
            for row in conn.execute(
                "SELECT stage_name FROM stage_checkpoints ORDER BY trace_id"
            ).fetchall()
        ]
    assert remaining_stages == ["LLM_ANALYSIS", "LLM_ANALYSIS"]

    # 开启 LLM 分析结果清理：仅清理超过 30 天的 t1，保留 10 天前的 t2
    res_llm = cp_store.cleanup_by_policy(
        trace_retention_days=14,
        clean_llm_analysis=True,
        llm_analysis_retention_days=30,
    )
    assert res_llm["deleted_llm_analysis"] == 1
    with sqlite3.connect(db_path) as conn:
        remaining_ids = [
            row[0]
            for row in conn.execute("SELECT trace_id FROM stage_checkpoints").fetchall()
        ]
    assert remaining_ids == ["t2"]


@pytest.mark.asyncio
async def test_storage_maintenance_service_reclaims_space_and_respects_active_tasks(
    tmp_path,
):
    """维护服务可执行瘦身+清理+空间回收，并在有活跃任务时跳过 VACUUM。"""
    db_path = tmp_path / "traces.db"
    trace_store = TraceSQLiteStore(db_path)
    cp_store = CheckpointStore(db_path)
    cfg = _make_config()
    task_mgr = ActiveTaskManager()
    service = StorageMaintenanceService(trace_store, cp_store, cfg, task_mgr)

    now = time.time()
    big_blob = "X" * 120_000
    for idx in range(5):
        tid = f"old-{idx}"
        trace_store.save_trace(
            {
                "trace_id": tid,
                "group_id": "10001",
                "status": "running",
                "started_at": now - 20 * 86400,
                "extra": {"llm_prompts": {"topics": {"prompt": big_blob}}},
            }
        )
        cp_store.save_checkpoint(
            "10001", "2026-01-01", "CLEAN_MESSAGES", {"raw": big_blob}, trace_id=tid
        )
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE analysis_traces SET status = 'succeeded'")
        conn.execute(
            "UPDATE stage_checkpoints SET created_at = ?", (now - 20 * 86400,)
        )

    # 先模拟有运行中任务：允许清理与瘦身，但跳过磁盘 VACUUM
    await task_mgr.register_task("active-1", "10001")
    res_busy = await service.run_maintenance(action="cleanup", trigger="manual")
    assert res_busy["deleted_traces"] == 5
    assert res_busy["deleted_intermediate_checkpoints"] == 5
    assert res_busy["vacuum_mode"] == "skipped"
    assert "正在运行" in res_busy["skipped_vacuum_reason"]

    # 任务结束后执行空间压缩，磁盘文件体积应显著缩小
    await task_mgr.finish_task("active-1")
    res_vacuum = await service.run_maintenance(
        action="vacuum", trigger="manual", force_vacuum=True
    )
    assert res_vacuum["vacuum_mode"] == "full_vacuum"
    assert res_vacuum["reclaimed_bytes"] > 200_000
    assert res_vacuum["after_bytes"] < res_vacuum["before_bytes"]


def test_auto_scheduler_registers_storage_maintenance_without_auto_analysis(tmp_path):
    """即使未启用定时群分析，只要开启定时数据清理仍应注册每日维护任务。"""
    db_path = tmp_path / "traces.db"
    cfg = _make_config({"auto_cleanup_enabled": True, "cleanup_time": "03:30"})
    service = StorageMaintenanceService(
        TraceSQLiteStore(db_path), CheckpointStore(db_path), cfg
    )
    scheduler = AutoScheduler(
        cfg,
        MagicMock(),
        MagicMock(),
        storage_maintenance_service=service,
    )
    added_jobs: list[dict[str, object]] = []

    class FakeCronScheduler:
        def add_job(self, func, *, trigger, id, replace_existing, misfire_grace_time):
            added_jobs.append({"id": id, "trigger": str(trigger), "func": func})

        def get_job(self, job_id):
            return None

        def remove_job(self, job_id):
            pass

    fake_ctx = SimpleNamespace(
        cron_manager=SimpleNamespace(scheduler=FakeCronScheduler())
    )
    scheduler.schedule_jobs(fake_ctx)  # type: ignore[arg-type]

    assert len(added_jobs) == 1
    assert str(added_jobs[0]["id"]).endswith("_storage_maintenance")
    assert "hour='3'" in str(added_jobs[0]["trigger"])
    assert "minute='30'" in str(added_jobs[0]["trigger"])


def test_config_validation_rejects_invalid_storage_maintenance_settings():
    """配置校验拒绝无效清理时间和低于 7 天的链路保留天数。"""
    with pytest.raises(ValueError, match="HH:MM"):
        validate_config_for_save(
            {
                "storage_maintenance": {
                    "auto_cleanup_enabled": True,
                    "cleanup_time": "not-a-time",
                }
            }
        )
    with pytest.raises(ValueError, match="00:00-23:59"):
        validate_config_for_save(
            {
                "storage_maintenance": {
                    "auto_cleanup_enabled": True,
                    "cleanup_time": "25:99",
                }
            }
        )
    with pytest.raises(ValueError, match="不能小于 7"):
        validate_config_for_save(
            {
                "storage_maintenance": {
                    "trace_retention_days": 3,
                }
            }
        )
    validate_config_for_save(
        {
            "storage_maintenance": {
                "auto_cleanup_enabled": True,
                "cleanup_time": "04:00",
                "trace_retention_days": 7,
                "slim_trace_payloads_enabled": True,
                "slim_trace_payloads_after_days": 7,
                "clean_llm_analysis_checkpoints": False,
                "llm_analysis_retention_days": 30,
            }
        }
    )


@pytest.mark.asyncio
async def test_webui_database_maintenance_routes(tmp_path, monkeypatch):
    """WebUI 数据库状态与维护接口校验参数并返回更新后的统计。"""
    from src.infrastructure.webui.routes import data_management_routes as route_mod

    monkeypatch.setattr(route_mod, "json_response", lambda payload, **kw: payload)
    monkeypatch.setattr(
        route_mod,
        "error_response",
        lambda msg, status_code=400: ({"status": "error", "message": msg}, status_code),
    )

    db_path = tmp_path / "traces.db"
    trace_store = TraceSQLiteStore(db_path)
    cp_store = CheckpointStore(db_path)
    cfg = _make_config()
    service = StorageMaintenanceService(trace_store, cp_store, cfg)
    routes = DataManagementRoutes(
        trace_store=trace_store,
        storage_maintenance_service=service,
    )

    status_resp = await routes.api_get_database_status()
    assert status_resp["status"] == "ok"
    assert status_resp["data"]["policy"]["clean_llm_analysis_checkpoints"] is False

    class FakeRequest:
        def __init__(self, payload: object) -> None:
            self._payload = payload

        async def json(self) -> object:
            return self._payload

    monkeypatch.setattr(route_mod, "request", FakeRequest({"action": "invalid"}))
    bad_resp = await routes.api_maintain_database()
    assert bad_resp[1] == 400

    monkeypatch.setattr(
        route_mod,
        "request",
        FakeRequest({"action": "vacuum", "force_vacuum": True}),
    )
    ok_resp = await routes.api_maintain_database()
    assert ok_resp["status"] == "ok"
    assert ok_resp["data"]["vacuum_mode"] == "full_vacuum"
    assert ok_resp["data"]["status"]["last_run"]["action"] == "vacuum"
