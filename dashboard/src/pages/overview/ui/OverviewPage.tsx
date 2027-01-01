import { AnalysisRuntimePanel } from "@/widgets/analysis-runtime/ui/AnalysisRuntimePanel";
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";
import { InlineSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { useInitialLoading } from "@/shared/lib/useInitialLoading";
import { ActiveTaskBoard } from "@/widgets/active-task-board/ActiveTaskBoard";
import { OverviewTrendCharts } from "@/widgets/trend-charts/OverviewTrendCharts";
import { Button } from "@/shared/ui/button";
import { StatusTag } from "@/shared/ui/StatusTag";
import { formatSmartTokens, formatTimestamp } from "@/shared/lib/formatters";
import type { useOverviewViewModel } from "@/pages/overview/model/useOverviewViewModel";
import { IconActivity, IconUsers, IconHistory, IconCircleCheck } from "@tabler/icons-react";

interface OverviewPageProps {
  viewModel: ReturnType<typeof useOverviewViewModel>;
  onOpenConfig: (category: "performance" | "llm") => void;
  onOpenTrigger: () => void;
  onViewTrace: (traceId: string) => void;
}

export function OverviewPage({
  viewModel,
  onOpenTrigger,
  onViewTrace,
  onOpenConfig,
}: OverviewPageProps) {
  const {
    metrics,
    activeTasks,
    attentionTraces,
    loading,
    recentLoading,
    metricsLoading,
    tasksLoaded,
    errors,
    feedback,
    handleCancelTask,
    acknowledgedCount,
    showAcknowledged,
    setShowAcknowledged,
    acknowledgingIds,
    acknowledgementError,
    handleAcknowledge,
  } = viewModel;
  const initialRecentLoading = useInitialLoading(recentLoading, attentionTraces.length > 0);
  const initialMetricsLoading = !metrics && metricsLoading;
  const trends = metrics?.trends;
  const week =
    trends?.granularity === "day" && Array.isArray(trends.points) ? trends.points.slice(-7) : [];
  const daily =
    week.at(-1)?.request_count === metrics?.today_traces &&
    week.every(
      (point) =>
        typeof point?.date_full === "string" &&
        Number.isFinite(point.request_count) &&
        point.request_count >= 0,
    )
      ? week
      : [];
  const yesterday = daily.at(-2)?.request_count;
  const difference = metrics && yesterday !== undefined ? metrics.today_traces - yesterday : null;
  const peak = Math.max(1, ...daily.map((point) => point.request_count));
  const summaries = [
    ["今日分析群数", metrics?.today_active_groups, "个"],
    ["历史运行", metrics?.total_traces, "次"],
    ["成功率", metrics?.success_rate, "%"],
  ];
  const summaryIcons = [IconUsers, IconHistory, IconCircleCheck];
  return (
    <div className="space-y-6">
      {feedback && (
        <p role="status" className="m-0 text-sm">
          {feedback}
        </p>
      )}
      <section
        aria-labelledby="overview-metrics"
        className="relative min-w-0"
        aria-busy={metricsLoading}
      >
        {initialMetricsLoading && <LoadingState overlay>正在读取统计…</LoadingState>}
        <h2 id="overview-metrics" className="sr-only">
          分析统计
        </h2>
        {errors.metrics && (
          <p role="alert" className="text-sm text-destructive">
            {errors.metrics}
          </p>
        )}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
          <div className="metric-tile overview-count flex flex-col justify-between lg:row-span-2">
            <div className="flex flex-wrap items-end justify-between gap-x-2">
              <dl className="m-0 min-w-0">
                <dt className="text-sm">
                  <IconActivity aria-hidden="true" className="size-4 shrink-0" />
                  今日分析
                </dt>
                <dd className="m-0 mt-2 text-4xl font-semibold leading-tight tabular-nums lg:text-6xl">
                  {initialMetricsLoading ? <InlineSkeleton /> : (metrics?.today_traces ?? "—")}
                  {metrics && <span className="ml-1 text-xs">次</span>}
                </dd>
              </dl>
              {difference !== null && (
                <span className="mb-1 text-xs tabular-nums text-muted-foreground lg:mb-2 lg:text-sm">
                  {difference === 0
                    ? "与昨日持平"
                    : `比昨日${difference > 0 ? "多" : "少"} ${Math.abs(difference)} 次`}
                </span>
              )}
            </div>
            {daily.length === 7 && (
              <ol
                aria-label="近七日分析次数"
                className="overview-week m-0 hidden list-none p-0 lg:flex"
              >
                {daily.map((point, index) => (
                  <li
                    key={point.date_full}
                    title={`${point.date_full} · ${point.request_count} 次`}
                  >
                    <span className="sr-only">
                      {point.date_full}，分析 {point.request_count} 次
                    </span>
                    <span
                      aria-hidden="true"
                      className="overview-bar"
                      style={{ height: `${(point.request_count / peak) * 100}%` }}
                    />
                    <span aria-hidden="true">
                      {index === 6
                        ? "今天"
                        : index === 5
                          ? "昨天"
                          : `${Number(point.date_full.slice(-2))}日`}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>
          {summaries.map(([label, value, unit], index) => {
            const Icon = summaryIcons[index];
            return (
              <dl key={label} className="metric-tile overview-stat m-0">
                <dt className="text-sm text-muted-foreground">
                  <Icon aria-hidden="true" className="size-4 shrink-0 text-primary-ink" />
                  {label}
                </dt>
                <dd className="m-0 mt-2 text-3xl font-semibold leading-tight tabular-nums">
                  {initialMetricsLoading ? <InlineSkeleton /> : (value ?? "—")}
                  {value !== undefined && (
                    <span className="ml-1 text-xs text-muted-foreground">{unit}</span>
                  )}
                </dd>
              </dl>
            );
          })}
          <dl
            role="group"
            aria-label="模型消耗"
            className="metric-tile metric-tile-consumption col-span-2 m-0 grid grid-cols-2 gap-4 lg:col-span-3"
          >
            {[
              ["今日模型消耗", metrics?.today_tokens_spent],
              ["近30天模型消耗", metrics?.total_tokens_spent],
            ].map(([label, value]) => (
              <div key={label} className="min-w-0">
                <dt className="text-sm text-muted-foreground">{label}</dt>
                <dd className="m-0 mt-2 flex min-h-[1.25em] flex-wrap items-baseline gap-x-1 text-2xl font-semibold leading-tight tabular-nums">
                  {initialMetricsLoading ? (
                    <InlineSkeleton />
                  ) : typeof value === "number" ? (
                    formatSmartTokens(value)
                  ) : (
                    "—"
                  )}
                  {typeof value === "number" && (
                    <span className="text-xs text-muted-foreground">Tokens</span>
                  )}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      </section>
      {(metrics || initialMetricsLoading) && (
        <OverviewTrendCharts
          waitingForSummary={initialMetricsLoading}
          initialTrends={metrics?.trends}
          totalTraces={metrics?.total_traces}
          totalTokens={metrics?.total_tokens_spent}
        />
      )}
      <AnalysisRuntimePanel
        metrics={metrics}
        loading={metricsLoading}
        error={errors.metrics}
        onRetry={() => void viewModel.refreshMetrics()}
        onOpenConfig={onOpenConfig}
      />
      <div className="grid min-w-0 items-start gap-8 border-0 border-t border-solid border-border pt-6 xl:grid-cols-[minmax(0,1.7fr)_minmax(280px,1fr)]">
        <div className="relative min-w-0" aria-busy={loading}>
          {loading && tasksLoaded && <LoadingState overlay>正在更新运行中任务…</LoadingState>}
          {errors.tasks && (
            <p role="alert" className="mb-3 text-sm text-destructive">
              {errors.tasks}
            </p>
          )}
          {!tasksLoaded && activeTasks.length === 0 ? (
            <section aria-label="运行中任务" className="space-y-3">
              <h2 className="m-0 text-lg font-medium">正在执行中的分析任务</h2>
              {loading ? (
                <LoadingState skeleton>正在读取任务…</LoadingState>
              ) : (
                <p role="status" className="text-sm text-muted-foreground">
                  暂时无法确认运行中任务。
                </p>
              )}
              <Button variant="outline" size="sm" onClick={() => void viewModel.refresh(false)}>
                重新加载
              </Button>
            </section>
          ) : (
            <ActiveTaskBoard
              tasks={activeTasks}
              onCancelTask={handleCancelTask}
              onViewTrace={onViewTrace}
              onOpenTrigger={onOpenTrigger}
            />
          )}
        </div>
        <section
          aria-labelledby="overview-attention"
          className="relative min-w-0 rounded-xl bg-muted/50 p-4"
          aria-busy={recentLoading}
        >
          {recentLoading && !initialRecentLoading && (
            <LoadingState overlay>正在更新近期记录…</LoadingState>
          )}
          <h2 id="overview-attention" className="m-0 text-lg font-medium">
            需要关注
          </h2>
          <p className="mb-2 mt-1 text-xs text-muted-foreground">最近 20 条分析中的失败或警告</p>
          {acknowledgedCount > 0 && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setShowAcknowledged(!showAcknowledged)}
              aria-pressed={showAcknowledged}
            >
              {showAcknowledged ? "收起已知晓" : `显示已知晓（${acknowledgedCount}）`}
            </Button>
          )}
          {acknowledgementError && (
            <p role="alert" className="text-sm text-destructive">
              {acknowledgementError}
            </p>
          )}
          {errors.recent && (
            <p role="alert" className="text-sm text-destructive">
              {errors.recent}
            </p>
          )}
          {attentionTraces.length === 0 ? (
            initialRecentLoading ? (
              <LoadingState skeleton className="my-5">
                正在读取记录…
              </LoadingState>
            ) : (
              <p className="my-5 text-sm text-muted-foreground">
                {errors.recent
                  ? "暂时无法确认近期结果。"
                  : acknowledgedCount > 0
                    ? "这些提醒均已知晓"
                    : "近期记录中没有失败或警告"}
              </p>
            )
          ) : (
            <ul className="m-0 max-h-[560px] list-none overflow-y-auto p-0">
              {attentionTraces.map((trace) => (
                <li
                  key={trace.trace_id}
                  className="space-y-2 border-0 border-b border-solid border-border py-4 last:border-b-0"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="min-w-0 break-words text-base">
                      {trace.group_name || trace.group_id}
                    </span>
                    <StatusTag status={trace.status === "failed" ? "failed" : "warning"} />
                  </div>
                  <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
                    <input
                      type="checkbox"
                      className="size-4 accent-primary"
                      aria-label={`已知晓：${trace.group_name || trace.group_id}（${trace.trace_id}）`}
                      checked={(trace.acknowledged_at ?? 0) > 0}
                      disabled={acknowledgingIds.includes(trace.trace_id)}
                      onChange={(event) =>
                        void handleAcknowledge(trace.trace_id, event.currentTarget.checked)
                      }
                    />
                    已知晓
                  </label>
                  <p className="m-0 flex items-center gap-1.5 font-mono text-xs text-muted-foreground">
                    <PlatformIcon platform={trace.platform} className="size-4" />
                    <span className="min-w-0 break-all">
                      {trace.platform} · {trace.group_id}
                    </span>
                  </p>
                  {trace.error_message && (
                    <p className="m-0 line-clamp-3 break-words text-sm">{trace.error_message}</p>
                  )}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <time className="text-xs text-muted-foreground">
                      {formatTimestamp(trace.started_at)}
                    </time>
                    <Button size="sm" variant="outline" onClick={() => onViewTrace(trace.trace_id)}>
                      查看过程
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
