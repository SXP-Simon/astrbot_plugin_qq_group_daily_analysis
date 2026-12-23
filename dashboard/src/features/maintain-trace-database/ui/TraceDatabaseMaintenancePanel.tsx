import { useState } from "react";
import {
  IconAdjustmentsHorizontal,
  IconClock,
  IconDatabase,
  IconDeviceFloppy,
  IconFileAnalytics,
  IconRecycle,
  IconRefresh,
  IconShieldCheck,
  IconSparkles,
  IconTrash,
} from "@tabler/icons-react";
import { useTraceDatabaseMaintenance } from "@/features/maintain-trace-database/model/useTraceDatabaseMaintenance";
import type {
  StorageMaintenanceLastRun,
  TraceDatabaseMaintainRequest,
} from "@/entities/plugin-data/model/types";
import { formatBytes, formatTimestamp } from "@/shared/lib/formatters";
import { Alert } from "@/shared/ui/alert";
import { Button } from "@/shared/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/ui/dialog";
import { InlineSkeleton, LoadingState } from "@/shared/ui/loading-state";

const actionLabels: Record<NonNullable<TraceDatabaseMaintainRequest["action"]>, string> = {
  cleanup: "按策略清理并回收",
  slim: "仅瘦身旧提示词",
  vacuum: "仅压缩磁盘空间",
};

const triggerLabels: Record<StorageMaintenanceLastRun["trigger"], string> = {
  startup: "启动补扫",
  scheduled: "定时任务",
  manual: "手动执行",
};

const vacuumModeLabels: Record<string, string> = {
  full_vacuum: "完整整理（VACUUM）",
  incremental_vacuum: "增量回收",
  wal_checkpoint: "WAL 截断",
  skipped: "已跳过",
};

export function TraceDatabaseMaintenancePanel({
  onChanged,
  onOpenConfig,
}: {
  onChanged?: () => void;
  onOpenConfig?: () => void;
}) {
  const vm = useTraceDatabaseMaintenance(onChanged);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [cleanLlmOnce, setCleanLlmOnce] = useState(false);

  const status = vm.status;
  const stats = status?.stats;
  const policy = status?.policy;
  const latestRun: StorageMaintenanceLastRun | null = vm.lastResult ?? status?.last_run ?? null;
  const initialLoading = vm.loading && !status;

  return (
    <div className="relative grid min-w-0 gap-4">
      {vm.loading && status && <LoadingState overlay>正在读取数据库状态…</LoadingState>}

      {vm.error && (
        <Alert variant="destructive">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="break-words">{vm.error}</span>
            <Button
              variant="outline"
              size="sm"
              disabled={vm.loading}
              onClick={() => void vm.refresh()}
            >
              重试
            </Button>
          </div>
        </Alert>
      )}

      <dl aria-busy={vm.loading} className="m-0 grid gap-3 sm:grid-cols-3">
        <div className="metric-tile metric-tile-highlight">
          <dt className="text-sm text-muted-foreground">
            <IconDatabase aria-hidden="true" className="size-4 shrink-0 text-primary-ink" />
            traces.db 总占用
          </dt>
          <dd className="m-0 mt-3 text-2xl font-semibold leading-tight tabular-nums">
            {initialLoading ? <InlineSkeleton /> : stats ? formatBytes(stats.size_bytes) : "—"}
          </dd>
          <dd className="m-0 mt-2 min-h-5 text-xs text-muted-foreground tabular-nums">
            {initialLoading ? (
              <InlineSkeleton className="w-32" />
            ) : stats ? (
              `主库 ${formatBytes(stats.db_bytes)} · WAL ${formatBytes(stats.wal_bytes)} · 可回收 ${formatBytes(stats.reclaimable_bytes)}`
            ) : null}
          </dd>
        </div>

        <div className="metric-tile">
          <dt className="text-sm text-muted-foreground">
            <IconFileAnalytics aria-hidden="true" className="size-4 shrink-0 text-primary-ink" />
            链路与提示词体积
          </dt>
          <dd className="m-0 mt-3 text-2xl font-semibold leading-tight tabular-nums">
            {initialLoading ? <InlineSkeleton /> : stats ? `${stats.trace_count} 条` : "—"}
          </dd>
          <dd className="m-0 mt-2 min-h-5 text-xs text-muted-foreground tabular-nums">
            {initialLoading ? (
              <InlineSkeleton className="w-32" />
            ) : stats ? (
              `提示词约 ${formatBytes(stats.prompt_payload_bytes)} · 已瘦身 ${stats.slimmed_trace_count} 条`
            ) : null}
          </dd>
        </div>

        <div className="metric-tile metric-tile-consumption">
          <dt className="text-sm text-muted-foreground">
            <IconDeviceFloppy aria-hidden="true" className="size-4 shrink-0 text-primary-ink" />
            阶段快照分布
          </dt>
          <dd className="m-0 mt-3 text-2xl font-semibold leading-tight tabular-nums">
            {initialLoading ? <InlineSkeleton /> : stats ? `${stats.checkpoint_count} 份` : "—"}
          </dd>
          <dd className="m-0 mt-2 min-h-5 text-xs text-muted-foreground tabular-nums">
            {initialLoading ? (
              <InlineSkeleton className="w-36" />
            ) : stats ? (
              `重跑快照 ${stats.intermediate_checkpoint_count} (${formatBytes(stats.intermediate_checkpoint_bytes)}) · LLM 结果 ${stats.llm_analysis_checkpoint_count} (${formatBytes(stats.llm_analysis_checkpoint_bytes)})`
            ) : null}
          </dd>
        </div>
      </dl>

      {policy && (
        <section
          aria-label="当前清理与瘦身策略"
          className="grid gap-3 rounded-xl border border-border bg-card p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="m-0 flex items-center gap-2 text-sm font-medium text-foreground">
              <IconClock aria-hidden="true" className="size-4 text-primary-ink" />
              当前生效的定时清理与瘦身策略
            </h3>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                disabled={vm.loading || vm.busy}
                onClick={() => void vm.refresh()}
              >
                <IconRefresh
                  aria-hidden="true"
                  className={vm.loading ? "animate-spin" : undefined}
                />
                刷新状态
              </Button>
              {onOpenConfig && (
                <Button variant="outline" size="sm" onClick={onOpenConfig}>
                  <IconAdjustmentsHorizontal aria-hidden="true" />
                  调整清理配置
                </Button>
              )}
            </div>
          </div>

          <div className="grid gap-2 text-xs sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-lg bg-muted/50 px-3 py-2">
              <div className="text-muted-foreground">定时自动清理</div>
              <div className="mt-1 font-medium text-foreground">
                {policy.auto_cleanup_enabled
                  ? `已开启 · 每日 ${policy.cleanup_time}`
                  : "未启用（仅手动触发）"}
              </div>
            </div>
            <div className="rounded-lg bg-muted/50 px-3 py-2">
              <div className="text-muted-foreground">链路与重跑快照</div>
              <div className="mt-1 font-medium text-foreground tabular-nums">
                保留 {policy.trace_retention_days} 天 · 上限 {policy.trace_max_count} 条
              </div>
            </div>
            <div className="rounded-lg bg-muted/50 px-3 py-2">
              <div className="text-muted-foreground">历史提示词瘦身</div>
              <div className="mt-1 font-medium text-foreground tabular-nums">
                {policy.slim_trace_payloads_enabled
                  ? `已开启 · 保留 ${policy.slim_trace_payloads_after_days} 天正文`
                  : "未启用"}
              </div>
            </div>
            <div className="rounded-lg bg-muted/50 px-3 py-2">
              <div className="text-muted-foreground">LLM 分析结果快照</div>
              <div className="mt-1 flex items-center gap-1.5 font-medium text-foreground">
                <IconShieldCheck
                  aria-hidden="true"
                  className="size-3.5 shrink-0 text-primary-ink"
                />
                {policy.clean_llm_analysis_checkpoints
                  ? `开启清理 · 保留 ${policy.llm_analysis_retention_days} 天`
                  : "默认长期保留（不自动清理）"}
              </div>
            </div>
            <div className="rounded-lg bg-muted/50 px-3 py-2">
              <div className="text-muted-foreground">磁盘空间回收</div>
              <div className="mt-1 font-medium text-foreground">
                {policy.auto_vacuum_enabled ? "清理后自动回收（WAL + VACUUM）" : "仅手动触发"}
              </div>
            </div>
            <div className="rounded-lg bg-muted/50 px-3 py-2">
              <div className="text-muted-foreground">已过期快照</div>
              <div className="mt-1 font-medium text-foreground tabular-nums">
                {stats ? `${stats.expired_checkpoint_count} 份` : "—"}
              </div>
            </div>
          </div>
        </section>
      )}

      {status && status.active_task_count > 0 && (
        <Alert variant="warning">
          当前有 {status.active_task_count}{" "}
          个分析任务正在运行。清理与瘦身仍可安全跳过运行中任务，但完整 VACUUM
          整理会在空闲时执行，避免阻塞分析写入。
        </Alert>
      )}

      <section
        aria-label="立即维护操作"
        className="grid gap-3 rounded-xl border border-border bg-card p-4"
      >
        <div className="space-y-1">
          <h3 className="m-0 text-sm font-medium text-foreground">立即执行维护</h3>
          <p className="m-0 text-xs leading-relaxed text-muted-foreground">
            所有操作均自动跳过正在运行的任务；默认只瘦身和清理超期链路与重跑快照，保留历史 LLM
            分析结果供重绘和检索。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="default"
            disabled={vm.busy || initialLoading || !status}
            onClick={() => {
              setCleanLlmOnce(Boolean(policy?.clean_llm_analysis_checkpoints));
              setConfirmOpen(true);
            }}
          >
            <IconTrash aria-hidden="true" />
            {vm.runningAction === "cleanup" ? "正在清理与回收…" : "按策略清理并回收"}
          </Button>
          <Button
            variant="tonal"
            disabled={vm.busy || initialLoading || !status}
            onClick={() => void vm.runMaintenance({ action: "slim" })}
          >
            <IconSparkles aria-hidden="true" />
            {vm.runningAction === "slim" ? "正在瘦身提示词…" : "仅瘦身旧提示词"}
          </Button>
          <Button
            variant="outline"
            disabled={vm.busy || initialLoading || !status}
            onClick={() => void vm.runMaintenance({ action: "vacuum", force_vacuum: true })}
          >
            <IconRecycle aria-hidden="true" />
            {vm.runningAction === "vacuum" ? "正在整理磁盘空间…" : "仅压缩磁盘空间（VACUUM）"}
          </Button>
        </div>
      </section>

      {latestRun && (
        <section
          aria-label="最近一次维护结果"
          className="grid gap-2 rounded-xl border border-border bg-muted/40 p-4 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium text-foreground">
              最近维护 · {actionLabels[latestRun.action]}（{triggerLabels[latestRun.trigger]}）
            </span>
            <span className="text-muted-foreground tabular-nums">
              {formatTimestamp(latestRun.ran_at)}
            </span>
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground tabular-nums">
            <span>
              体积变化：{formatBytes(latestRun.before_bytes)} → {formatBytes(latestRun.after_bytes)}
              {latestRun.reclaimed_bytes > 0
                ? `（回收 ${formatBytes(latestRun.reclaimed_bytes)}）`
                : "（无额外空闲页可回收）"}
            </span>
            <span>清理链路：{latestRun.deleted_traces} 条</span>
            <span>
              瘦身链路：{latestRun.slimmed_traces} 条
              {latestRun.freed_payload_bytes > 0
                ? `（释放正文 ${formatBytes(latestRun.freed_payload_bytes)}）`
                : ""}
            </span>
            <span>清理重跑快照：{latestRun.deleted_intermediate_checkpoints} 份</span>
            <span>清理 LLM 结果：{latestRun.deleted_llm_checkpoints} 份</span>
            <span>
              回收方式：{vacuumModeLabels[latestRun.vacuum_mode] ?? latestRun.vacuum_mode}
            </span>
          </div>
          {latestRun.skipped_vacuum_reason && (
            <p className="m-0 text-amber-700 dark:text-amber-300">
              {latestRun.skipped_vacuum_reason}
            </p>
          )}
        </section>
      )}

      <Dialog
        open={confirmOpen}
        onOpenChange={(open) => {
          if (!open && !vm.busy) setConfirmOpen(false);
        }}
      >
        <DialogContent>
          <DialogTitle>确认按策略清理 traces.db？</DialogTitle>
          <DialogDescription>
            本次操作将清理超过 {policy?.trace_retention_days ?? 14} 天或超出上限的历史链路与重跑快照
            {policy?.slim_trace_payloads_enabled
              ? `，并瘦身超过 ${policy.slim_trace_payloads_after_days} 天的历史提示词正文`
              : ""}
            ，最后整理释放磁盘空间。历史报告文件与 KV 存档不受影响。
          </DialogDescription>
          <label className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-border bg-muted/40 p-3 text-sm">
            <input
              type="checkbox"
              className="mt-0.5 size-4 accent-primary"
              checked={cleanLlmOnce}
              disabled={vm.busy}
              onChange={(event) => setCleanLlmOnce(event.target.checked)}
            />
            <span className="grid gap-0.5">
              <span className="font-medium text-foreground">
                同时清理超过 {policy?.llm_analysis_retention_days ?? 30} 天的 LLM 分析结果快照
              </span>
              <span className="text-xs text-muted-foreground">
                默认不勾选；勾选后仅删除超期的 LLM_ANALYSIS / ON_DEMAND_ANALYSIS
                快照，近期快照仍会保留。
              </span>
            </span>
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="outline" disabled={vm.busy} onClick={() => setConfirmOpen(false)}>
              取消
            </Button>
            <Button
              variant="default"
              disabled={vm.busy}
              onClick={async () => {
                const res = await vm.runMaintenance({
                  action: "cleanup",
                  clean_llm_analysis_checkpoints: cleanLlmOnce,
                });
                if (res) setConfirmOpen(false);
              }}
            >
              {vm.busy ? "正在执行…" : "开始清理并回收"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
