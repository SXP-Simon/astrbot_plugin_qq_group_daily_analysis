import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TraceDatabaseMaintenancePanel } from "@/features/maintain-trace-database/ui/TraceDatabaseMaintenancePanel";
import * as pluginDataApi from "@/entities/plugin-data/api/pluginDataApi";
import type {
  TraceDatabaseMaintainResult,
  TraceDatabaseStatus,
} from "@/entities/plugin-data/model/types";

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

const initialStatus: TraceDatabaseStatus = {
  stats: {
    db_bytes: 120_000_000,
    wal_bytes: 1_048_576,
    shm_bytes: 32_768,
    size_bytes: 121_081_344,
    page_count: 29_297,
    page_size: 4096,
    freelist_count: 4_000,
    reclaimable_bytes: 16_384_000,
    trace_count: 320,
    span_count: 1920,
    slimmed_trace_count: 40,
    prompt_payload_bytes: 80_000_000,
    report_artifact_count: 110,
    checkpoint_count: 140,
    intermediate_checkpoint_count: 90,
    intermediate_checkpoint_bytes: 30_000_000,
    llm_analysis_checkpoint_count: 50,
    llm_analysis_checkpoint_bytes: 3_000_000,
    expired_checkpoint_count: 25,
    oldest_trace_at: 1_700_000_000,
  },
  policy: {
    auto_cleanup_enabled: true,
    cleanup_time: "04:00",
    trace_retention_days: 14,
    trace_max_count: 5000,
    slim_trace_payloads_enabled: true,
    slim_trace_payloads_after_days: 7,
    clean_llm_analysis_checkpoints: false,
    llm_analysis_retention_days: 30,
    auto_vacuum_enabled: true,
  },
  active_task_count: 0,
  last_run: null,
};

describe("TraceDatabaseMaintenancePanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("展示 traces.db 占用、默认保留 LLM 分析结果策略，并支持确认清理与刷新回调", async () => {
    vi.spyOn(pluginDataApi, "fetchTraceDatabaseStatus").mockResolvedValue(initialStatus);
    const updatedStatus: TraceDatabaseStatus = {
      ...initialStatus,
      stats: {
        ...initialStatus.stats,
        size_bytes: 18_000_000,
        db_bytes: 18_000_000,
        wal_bytes: 0,
        reclaimable_bytes: 0,
        trace_count: 200,
      },
    };
    const maintainResult: TraceDatabaseMaintainResult = {
      ran_at: 1_710_000_000,
      trigger: "manual",
      action: "cleanup",
      deleted_traces: 120,
      slimmed_traces: 60,
      slimmed_spans: 60,
      freed_payload_bytes: 40_000_000,
      deleted_intermediate_checkpoints: 50,
      deleted_llm_checkpoints: 0,
      before_bytes: 121_081_344,
      after_bytes: 18_000_000,
      reclaimed_bytes: 103_081_344,
      vacuum_mode: "full_vacuum",
      skipped_vacuum_reason: "",
      status: updatedStatus,
    };
    const maintainSpy = vi
      .spyOn(pluginDataApi, "maintainTraceDatabase")
      .mockResolvedValue(maintainResult);
    const onChanged = vi.fn();
    const onOpenConfig = vi.fn();

    render(<TraceDatabaseMaintenancePanel onChanged={onChanged} onOpenConfig={onOpenConfig} />);

    expect(await screen.findByText("320 条")).toBeVisible();
    expect(screen.getByText("默认长期保留（不自动清理）")).toBeVisible();
    expect(screen.getByText("已开启 · 每日 04:00")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "调整清理配置" }));
    expect(onOpenConfig).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "按策略清理并回收" }));
    const checkbox = await screen.findByRole("checkbox");
    expect(checkbox).not.toBeChecked();

    fireEvent.click(screen.getByRole("button", { name: "开始清理并回收" }));

    await waitFor(() => {
      expect(maintainSpy).toHaveBeenCalledWith({
        action: "cleanup",
        clean_llm_analysis_checkpoints: false,
      });
    });
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("200 条")).toBeVisible();
    expect(screen.getByText(/清理链路：120 条/)).toBeVisible();
  });

  it("支持仅瘦身旧提示词与仅压缩磁盘空间", async () => {
    vi.spyOn(pluginDataApi, "fetchTraceDatabaseStatus").mockResolvedValue(initialStatus);
    const maintainSpy = vi
      .spyOn(pluginDataApi, "maintainTraceDatabase")
      .mockImplementation(async (req) => ({
        ran_at: 1_710_000_000,
        trigger: "manual",
        action: req.action ?? "cleanup",
        deleted_traces: 0,
        slimmed_traces: req.action === "slim" ? 20 : 0,
        slimmed_spans: req.action === "slim" ? 20 : 0,
        freed_payload_bytes: 0,
        deleted_intermediate_checkpoints: 0,
        deleted_llm_checkpoints: 0,
        before_bytes: 121_081_344,
        after_bytes: 100_000_000,
        reclaimed_bytes: 21_081_344,
        vacuum_mode: "full_vacuum",
        skipped_vacuum_reason: "",
        status: initialStatus,
      }));

    render(<TraceDatabaseMaintenancePanel />);
    await screen.findByText("320 条");

    fireEvent.click(screen.getByRole("button", { name: "仅瘦身旧提示词" }));
    await waitFor(() => {
      expect(maintainSpy).toHaveBeenCalledWith({ action: "slim" });
    });

    fireEvent.click(screen.getByRole("button", { name: "仅压缩磁盘空间（VACUUM）" }));
    await waitFor(() => {
      expect(maintainSpy).toHaveBeenCalledWith({ action: "vacuum", force_vacuum: true });
    });
  });
});
