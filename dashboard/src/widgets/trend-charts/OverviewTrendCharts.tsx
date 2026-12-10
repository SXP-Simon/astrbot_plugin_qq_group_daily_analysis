import { InlineSkeleton, LoadingSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { resolveChartColor } from "@/shared/lib/chartColors";
import { memo } from "react";
import ReactECharts from "echarts-for-react";
import type { AnalyticsTrendsResponse } from "@/entities/metric/model/types";
import { formatSmartTokens } from "@/shared/lib/formatters";
import { useTheme } from "@/shared/lib/useTheme";
import { Button } from "@/shared/ui/button";
import { NativeSelect } from "@/shared/ui/native-select";
import { TREND_RANGES, useOverviewTrends } from "./model/useOverviewTrends";
import { createOverviewTrendOptions } from "./overviewTrendOptions";
import { TrendDataTables } from "./TrendDataTables";

interface OverviewTrendChartsProps {
  initialTrends?: AnalyticsTrendsResponse;
  waitingForSummary?: boolean;
  totalTraces?: number;
  totalTokens?: number;
}

// 运行中任务每秒刷新耗时；相同趋势数据不应重设图表并打断悬浮提示。
export const OverviewTrendCharts = memo(function OverviewTrendCharts({
  initialTrends,
  waitingForSummary = false,
}: OverviewTrendChartsProps) {
  const vm = useOverviewTrends(initialTrends, waitingForSummary);
  useTheme();
  const style = getComputedStyle(document.documentElement);
  const color = (name: string) => resolveChartColor(style.getPropertyValue(name), style.color);
  const providerColors = [
    "--chart-series-1",
    "--chart-series-2",
    "--chart-series-3",
    "--chart-series-4",
    "--chart-series-5",
    "--chart-series-6",
    "--chart-series-7",
  ].map(color);
  const providerTotal = vm.providers.reduce((sum, item) => sum + item.total_tokens, 0);
  const options = createOverviewTrendOptions(vm.points, vm.providerChart, {
    text: color("--foreground"),
    muted: color("--muted-foreground"),
    border: color("--border"),
    background: color("--card"),
    accent: color("--ring"),
    input: color("--chart-trend-input"),
    output: color("--chart-trend-output"),
    success: color("--success"),
    danger: color("--destructive"),
    providerColors,
  });
  const selectedLabel = TREND_RANGES.find((item) => item.value === vm.range)!.label;
  const displayedLabel = TREND_RANGES.find((item) => item.value === vm.displayedRange)?.label;
  const charts = [
    { label: "分析次数", value: `${vm.totalRequests} 次`, hasData: vm.points.length > 0 },
    {
      label: "模型消耗",
      value: `${formatSmartTokens(vm.totalTokens)} Tokens`,
      hasData: vm.points.length > 0,
    },
    {
      label: "服务商消耗占比",
      value: `${vm.providers.length} 个渠道`,
      hasData: vm.providers.length > 0,
    },
  ];
  return (
    <section aria-labelledby="overview-trends" className="min-w-0" aria-busy={vm.loading}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 id="overview-trends" className="m-0 text-lg font-medium">
          分析趋势
        </h2>
        <div className="flex items-center gap-2">
          <div className="w-36">
            <NativeSelect
              aria-label="趋势时间范围"
              value={vm.range}
              onChange={(event) => vm.selectRange(event.target.value)}
            >
              {TREND_RANGES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <Button variant="outline" size="sm" disabled={vm.loading} onClick={vm.refresh}>
            刷新趋势
          </Button>
        </div>
      </div>
      {vm.error && (
        <p role="alert" className="text-sm text-destructive">
          {vm.error}
        </p>
      )}
      {displayedLabel && (vm.error || vm.range !== vm.displayedRange) && (
        <p className="text-sm text-muted-foreground">当前保留的是{displayedLabel}的数据。</p>
      )}
      <div className="relative grid min-w-0 gap-6 lg:grid-cols-3">
        {vm.loading && <LoadingState overlay>正在读取{selectedLabel}…</LoadingState>}
        {charts.map((chart, index) => (
          <section
            key={chart.label}
            aria-label={chart.label}
            className="min-w-0 rounded-xl bg-muted/40 p-4"
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
              <h3 className="m-0 text-base font-medium">{chart.label}</h3>
              <span className="text-sm tabular-nums text-muted-foreground">
                {vm.displayedRange ? chart.value : vm.loading ? <InlineSkeleton /> : "—"}
              </span>
            </div>
            {vm.loading && !vm.displayedRange ? (
              <LoadingSkeleton variant="chart" />
            ) : chart.hasData && index === 2 ? (
              <div className="grid min-h-[230px] grid-cols-[minmax(0,0.9fr)_minmax(0,1fr)] items-center gap-3">
                {providerTotal > 0 ? (
                  <ReactECharts
                    option={options[index]}
                    notMerge
                    style={{ height: 200, width: "100%" }}
                    opts={{ renderer: "svg" }}
                  />
                ) : (
                  <p className="text-center text-sm text-muted-foreground">暂无消耗记录</p>
                )}
                <ul
                  aria-label="服务商占比图例"
                  className="m-0 grid max-h-[230px] list-none gap-2 overflow-y-auto p-0"
                >
                  {vm.providerChart.map((provider, providerIndex) => (
                    <li
                      key={`${provider.name}-${providerIndex}`}
                      className="flex min-w-0 items-center gap-2 text-xs"
                    >
                      <span
                        aria-hidden="true"
                        className="flex size-5 shrink-0 items-center justify-center rounded-md border-2 border-solid bg-card text-[11px] font-medium tabular-nums text-foreground"
                        style={{ borderColor: providerColors[providerIndex] }}
                      >
                        {providerIndex + 1}
                      </span>
                      <span
                        className="min-w-0 flex-1 truncate"
                        title={`${provider.name} · ${provider.total_tokens.toLocaleString()} Tokens · 分析 ${provider.request_count} 次`}
                      >
                        {provider.name}
                      </span>
                      <span className="shrink-0 tabular-nums text-muted-foreground">
                        {providerTotal > 0
                          ? `${((provider.total_tokens / providerTotal) * 100).toFixed(1)}%`
                          : "—"}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : chart.hasData ? (
              <ReactECharts
                option={options[index]}
                notMerge
                style={{ height: 230, width: "100%" }}
                opts={{ renderer: "svg" }}
              />
            ) : (
              <p className="m-0 flex min-h-[230px] items-center justify-center text-sm text-muted-foreground">
                {vm.displayedRange ? "此范围暂无记录" : "暂无可显示的数据"}
              </p>
            )}
          </section>
        ))}
      </div>
      {vm.displayedRange && (
        <TrendDataTables points={vm.points} providers={vm.providers} rangeLabel={displayedLabel!} />
      )}
    </section>
  );
});
