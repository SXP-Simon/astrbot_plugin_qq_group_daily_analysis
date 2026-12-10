import { LoadingSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { useInitialLoading } from "@/shared/lib/useInitialLoading";
import { IconLoader2, IconArrowUpRight } from "@tabler/icons-react";
import { Button } from "@/shared/ui/button";
import { SearchSelect } from "@/shared/ui/search-select";
import { StatusTag } from "@/shared/ui/StatusTag";
import { ContextFunnelWidget } from "@/widgets/context-funnel-widget/ContextFunnelWidget";
import { TokenChartWidget } from "@/widgets/token-chart-widget/TokenChartWidget";
import { TraceFilterBar } from "@/features/filter-traces/ui/TraceFilterBar";
import { AnalysisTimelinePicker } from "@/widgets/timeline-picker/AnalysisTimelinePicker";
import { formatTimestamp } from "@/shared/lib/formatters";
import type { useContextInsightViewModel } from "@/pages/context-insight/model/useContextInsightViewModel";

interface ContextInsightPageProps {
  viewModel: ReturnType<typeof useContextInsightViewModel>;
  onViewTrace?: (traceId: string) => void;
}

export function ContextInsightPage({ viewModel: vm, onViewTrace }: ContextInsightPageProps) {
  const initialLoading = useInitialLoading(vm.loading, vm.traces.length > 0);
  return (
    <div className="space-y-6">
      <TraceFilterBar
        search={vm.search}
        selectedPlatform={vm.selectedPlatform}
        onPlatformChange={vm.setSelectedPlatform}
        selectedGroup={vm.selectedGroup}
        statusFilter={vm.statusFilter}
        dateRange={vm.dateRange}
        groups={vm.groups}
        loading={vm.loading}
        onSearchChange={vm.setSearch}
        onGroupChange={vm.setSelectedGroup}
        onStatusChange={vm.setStatusFilter}
        onDateRangeChange={vm.setDateRange}
        onReset={vm.resetFilters}
        onRefresh={() => vm.refresh(false)}
      />
      {vm.hasUpdates && (
        <p role="status" className="text-sm text-primary-ink">
          分析记录有更新，点击“刷新”查看。当前选择保持不变。
        </p>
      )}
      {vm.groupsError && (
        <p role="alert" className="m-0 text-sm text-destructive">
          {vm.groupsError}
        </p>
      )}
      {vm.error && (
        <p role="alert" className="m-0 text-sm text-destructive">
          {vm.error}
          {vm.traces.length > 0 && " 当前保留上次读取的记录。"}
        </p>
      )}
      <section
        aria-label="选择分析记录"
        className="space-y-4 rounded-2xl border border-solid border-border bg-card p-4 sm:p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <h2 className="m-0 text-lg font-medium">选择分析记录</h2>
            <span className="text-sm text-muted-foreground">
              {vm.total !== vm.traces.length
                ? `已载入 ${vm.traces.length} 条 · 首次查询共 ${vm.total} 条`
                : `共 ${vm.total} 条`}
            </span>
          </div>
          <div className="w-full min-w-0 sm:w-80">
            <SearchSelect
              label="选择分析记录"
              value={vm.selectedTrace?.trace_id ?? ""}
              disabled={vm.traces.length === 0}
              triggerText="查找或切换分析记录"
              options={vm.traces.map((trace) => ({
                value: trace.trace_id,
                label: `${trace.group_name || trace.group_id} · ${trace.platform} · ${formatTimestamp(trace.started_at)} · ${trace.trace_id}`,
              }))}
              onChange={(id) =>
                vm.setSelectedTrace(vm.traces.find((trace) => trace.trace_id === id) ?? null)
              }
            />
          </div>
        </div>
        <div className="relative" aria-busy={vm.loading}>
          {vm.loading && <LoadingState overlay>正在读取分析记录…</LoadingState>}
          {initialLoading && <LoadingSkeleton variant="cards" />}
          {vm.traces.length > 0 && (
            <AnalysisTimelinePicker
              traces={vm.traces}
              selectedTrace={vm.selectedTrace}
              onSelectTrace={vm.setSelectedTrace}
            />
          )}
        </div>
        {vm.hasMore && (
          <Button
            variant="outline"
            disabled={vm.loading || vm.loadingMore}
            onClick={() => void vm.loadMore()}
          >
            {vm.loadingMore && (
              <IconLoader2 aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            )}
            {vm.loadingMore ? "正在加载…" : "加载更早记录"}
          </Button>
        )}
        {vm.moreError && (
          <p role="alert" className="text-sm text-destructive">
            {vm.moreError}
          </p>
        )}
      </section>
      {vm.selectionMissing && (
        <p role="status" className="text-sm text-warning">
          所选任务已不在当前加载范围，可能已删除或不再符合筛选。请选择其他记录，或继续加载更早记录。
        </p>
      )}
      {vm.selectedTrace ? (
        <section aria-label="所选任务统计" className="space-y-5" aria-busy={vm.detailLoading}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 space-y-2">
              <div className="flex flex-wrap items-center gap-3">
                <h2 className="m-0 break-words text-xl font-medium">
                  {vm.selectedTrace.group_name || vm.selectedTrace.group_id}
                </h2>
                <StatusTag status={vm.selectedTrace.status} />
              </div>
              <p className="m-0 break-words text-sm text-muted-foreground">
                {vm.selectedTrace.platform} · {vm.selectedTrace.group_id} ·{" "}
                {formatTimestamp(vm.selectedTrace.started_at)}
              </p>
              <p className="m-0 break-all font-mono text-xs text-muted-foreground">
                {vm.selectedTrace.trace_id}
              </p>
            </div>
            {onViewTrace && (
              <Button
                variant="tonal"
                onClick={() => vm.selectedTrace && onViewTrace(vm.selectedTrace.trace_id)}
              >
                查看任务详情
                <IconArrowUpRight aria-hidden="true" />
              </Button>
            )}
          </div>
          {vm.detailError && (
            <p role="alert" className="m-0 text-sm text-destructive">
              {vm.detailError}
            </p>
          )}
          <div className="relative grid min-w-0 grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            {vm.detailLoading && vm.hasDetail && (
              <LoadingState overlay>正在读取这项任务的明细…</LoadingState>
            )}
            <ContextFunnelWidget
              metrics={vm.contextMetrics}
              loading={!vm.hasDetail && !vm.detailError}
            />
            <TokenChartWidget
              loading={!vm.hasDetail && !vm.detailError}
              tokenUsage={vm.tokenUsage}
              totalTokens={vm.selectedTrace.total_tokens}
            />
          </div>
        </section>
      ) : !initialLoading && !vm.error && !vm.selectionMissing ? (
        <p role="status" className="py-12 text-center text-muted-foreground">
          暂无符合条件的分析记录，可调整筛选或发起分析。
        </p>
      ) : null}
    </div>
  );
}
