import { InlineSkeleton, LoadingSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { resolveChartColor } from "@/shared/lib/chartColors";
import { memo } from "react";
import { ProviderBreakdown } from "./ProviderBreakdown";
import "./OverviewTrendCharts.css";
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
          <div className="w-28">
            <NativeSelect
              aria-label="趋势时间范围"
              className="h-9 cursor-pointer rounded-lg border-border bg-card py-1"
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
          <Button
            variant="outline"
            size="sm"
            className="h-9 rounded-lg border-border"
            disabled={vm.loading}
            onClick={vm.refresh}
          >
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
      <div className="relative grid min-w-0 gap-4 lg:grid-cols-2 xl:grid-cols-3">
        {vm.loading && <LoadingState overlay>正在读取{selectedLabel}…</LoadingState>}
        {charts.map((chart, index) => (
          <section key={chart.label} aria-label={chart.label} className="trend-panel">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <h3 className="m-0 text-base font-medium">{chart.label}</h3>
              <span className="text-sm tabular-nums text-muted-foreground">
                {vm.displayedRange ? chart.value : vm.loading ? <InlineSkeleton /> : "—"}
              </span>
            </div>
            {vm.loading && !vm.displayedRange ? (
              <LoadingSkeleton variant="chart" />
            ) : chart.hasData && index === 2 ? (
              <ProviderBreakdown
                key={vm.displayedRange}
                providers={vm.providerChart}
                channelCount={vm.providers.length}
                requestCount={vm.totalRequests}
                colors={providerColors}
                option={options[index]}
              />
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
