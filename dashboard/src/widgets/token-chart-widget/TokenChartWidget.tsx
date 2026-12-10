import { LoadingSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { resolveChartColor } from "@/shared/lib/chartColors";
import ReactECharts from "echarts-for-react";
import type { EChartsOption } from "echarts";
import type { TokenUsage } from "@/entities/trace/model/types";
import { useTheme } from "@/shared/lib/useTheme";
import { IconChartBar } from "@tabler/icons-react";

interface TokenChartWidgetProps {
  loading?: boolean;
  tokenUsage?: TokenUsage | null;
  totalTokens?: number | null;
}

const analyzerLabels: Record<string, string> = {
  topics: "话题分析",
  user_titles: "群友画像",
  golden_quotes: "群聊金句",
  chat_quality: "群聊质量",
  comic_storyboard: "漫画分镜",
};
const recordedCount = (value: number | null | undefined) =>
  typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;

export function TokenChartWidget({
  tokenUsage,
  totalTokens,
  loading = false,
}: TokenChartWidgetProps) {
  useTheme();
  if (loading)
    return (
      <section
        aria-label="模型消耗"
        aria-busy="true"
        className="relative min-w-0 space-y-5 rounded-2xl border border-solid border-border bg-card p-4 sm:p-5"
      >
        <LoadingState overlay>正在读取模型用量…</LoadingState>
        <h2 className="m-0 flex items-center gap-2 text-base font-medium">
          <IconChartBar aria-hidden="true" className="size-5 text-primary-ink" />
          模型消耗
        </h2>
        <LoadingSkeleton />
        <LoadingSkeleton variant="chart" />
      </section>
    );
  const style = getComputedStyle(document.documentElement);
  const color = (name: string) => resolveChartColor(style.getPropertyValue(name), style.color);
  const total = recordedCount(tokenUsage?.total_tokens ?? totalTokens);
  const rows = Object.entries(tokenUsage?.per_analyzer ?? {})
    .map(([id, usage]) => ({
      id,
      name: analyzerLabels[id] || id,
      input: recordedCount(usage.prompt_tokens),
      output: recordedCount(usage.completion_tokens),
      total: recordedCount(usage.total_tokens),
    }))
    .sort((a, b) => (b.total ?? -1) - (a.total ?? -1));
  const plotted = rows.filter((row) => row.total !== null && row.total > 0);
  const canStack = plotted.every(
    (row) => row.input !== null && row.output !== null && row.input + row.output === row.total,
  );
  const moduleTotal = rows.reduce((sum, row) => sum + (row.total ?? 0), 0);
  const mismatched =
    rows.length > 0 &&
    rows.every((row) => row.total !== null) &&
    total !== null &&
    moduleTotal !== total;
  const option: EChartsOption = {
    animation: false,
    backgroundColor: "transparent",
    textStyle: { fontFamily: '"LXGW WenKai Screen", sans-serif', color: color("--foreground") },
    tooltip: {
      trigger: "axis",
      renderMode: "html",
      enterable: false,
      transitionDuration: 0,
      extraCssText: "pointer-events: none; white-space: pre-wrap;",
      formatter: (params: unknown) => {
        const first: unknown = Array.isArray(params) ? params[0] : params;
        if (
          !first ||
          typeof first !== "object" ||
          !("dataIndex" in first) ||
          typeof first.dataIndex !== "number"
        )
          return "";
        const row = plotted[first.dataIndex];
        if (!row) return "";
        const element = document.createElement("div");
        element.textContent = canStack
          ? `${row.name}\n输入 Tokens：${row.input?.toLocaleString() ?? "未记录"}\n输出 Tokens：${row.output?.toLocaleString() ?? "未记录"}`
          : `${row.name}\n总 Tokens：${row.total?.toLocaleString() ?? "未记录"}`;
        return element;
      },
      confine: true,
      backgroundColor: color("--card"),
      borderColor: color("--border"),
      textStyle: { color: color("--foreground") },
    },
    grid: { top: 4, bottom: 4, left: 0, right: 64, containLabel: true },
    xAxis: {
      type: "value",
      show: false,
      max: "dataMax",
      minInterval: 1,
    },
    yAxis: {
      type: "category",
      inverse: true,
      data: plotted.map((row) => row.name),
      axisTick: { show: false },
      axisLine: { show: false },
      axisLabel: {
        color: color("--foreground"),
        fontSize: 12,
        width: 96,
        overflow: "truncate",
        margin: 12,
      },
    },
    series: [
      {
        type: "bar",
        name: canStack ? "输入 Tokens" : "总 Tokens",
        stack: "usage",
        barWidth: 10,
        showBackground: true,
        backgroundStyle: { color: color("--muted"), borderRadius: 5 },
        data: plotted.map((row) => (canStack ? row.input : row.total)),
        itemStyle: { color: color("--chart-input"), borderRadius: canStack ? [5, 0, 0, 5] : 5 },
        label: {
          show: !canStack,
          position: "right",
          distance: 10,
          color: color("--foreground"),
          formatter: (params) => plotted[params.dataIndex].total!.toLocaleString(),
        },
      },
      ...(canStack
        ? [
            {
              type: "bar" as const,
              name: "输出 Tokens",
              stack: "usage",
              barWidth: 10,
              data: plotted.map((row) => row.output),
              itemStyle: {
                color: color("--chart-output"),
                borderRadius: [0, 5, 5, 0],
                decal: {
                  symbol: "rect",
                  color: color("--card"),
                  dashArrayX: [1, 0],
                  dashArrayY: [1, 5],
                  rotation: -Math.PI / 4,
                },
              },
              label: {
                show: true,
                position: "right" as const,
                distance: 10,
                color: color("--foreground"),
                formatter: (params: { dataIndex: number }) =>
                  plotted[params.dataIndex].total!.toLocaleString(),
              },
            },
          ]
        : []),
    ],
  };
  return (
    <section
      aria-label="模型消耗"
      className="min-w-0 space-y-5 rounded-2xl border border-solid border-border bg-card p-4 sm:p-5"
    >
      <h2 className="m-0 flex items-center gap-2 text-base font-medium">
        <IconChartBar aria-hidden="true" className="size-5 text-primary-ink" />
        模型消耗
      </h2>
      <dl className="m-0 grid grid-cols-2 gap-x-4 gap-y-4 sm:grid-cols-3">
        {[
          { label: "总 Tokens", value: total, tone: "col-span-2 sm:col-span-1", ink: "" },
          {
            label: "输入 Tokens",
            value: recordedCount(tokenUsage?.prompt_tokens),
            tone: "sm:border-l sm:border-border sm:pl-4",
            ink: "text-chart-input-ink",
          },
          {
            label: "输出 Tokens",
            value: recordedCount(tokenUsage?.completion_tokens),
            tone: "border-l border-border pl-4",
            ink: "text-chart-output-ink",
          },
        ].map(({ label, value, tone, ink }) => (
          <div key={label} className={`flex min-w-0 flex-col-reverse gap-1 ${tone}`}>
            <dt className="text-sm text-muted-foreground">{label}</dt>
            <dd
              className={`m-0 break-words font-medium tabular-nums leading-tight ${label === "总 Tokens" ? "text-3xl" : "text-2xl"} ${value === null ? "text-muted-foreground" : ink}`}
            >
              {typeof value === "number" ? value.toLocaleString() : "未记录"}
            </dd>
          </div>
        ))}
      </dl>
      {plotted.length > 0 && (
        <div className="min-w-0 overflow-hidden">
          <div
            aria-label="图例"
            className="mb-1 flex justify-end gap-4 text-xs text-muted-foreground"
          >
            <span className="inline-flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className="h-3 w-5 rounded-sm"
                style={{ background: color("--chart-input") }}
              />
              {canStack ? "输入" : "模块总量"}
            </span>
            {canStack && (
              <span className="inline-flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className="h-3 w-5 rounded-sm"
                  style={{
                    backgroundColor: color("--chart-output"),
                    backgroundImage: `repeating-linear-gradient(135deg, transparent 0 4px, ${color("--card")} 4px 5px)`,
                  }}
                />
                输出
              </span>
            )}
          </div>
          <ReactECharts
            option={option}
            notMerge
            style={{ height: Math.min(480, Math.max(94, plotted.length * 42 + 8)), width: "100%" }}
          />
        </div>
      )}
      {rows.length ? (
        <>
          {mismatched && (
            <p role="status" className="m-0 text-sm text-muted-foreground">
              模块记录合计 {moduleTotal.toLocaleString()} Tokens，与任务总数不同，以下保留原始记录。
            </p>
          )}
          <div
            role="region"
            aria-label="模块消耗明细"
            tabIndex={0}
            className="max-h-80 overflow-auto rounded-xl border border-solid border-border focus-visible:outline-2 focus-visible:outline-ring"
          >
            <table className="w-full border-collapse text-sm">
              <caption className="sr-only">各模块模型消耗，单位 Tokens</caption>
              <thead className="sticky top-0 bg-muted">
                <tr>
                  {["分析模块", "输入", "输出", "合计"].map((label) => (
                    <th key={label} scope="col" className="px-3 py-2 text-left font-medium">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} className="border-0 border-t border-solid border-border">
                    <th
                      scope="row"
                      className="max-w-64 break-words px-3 py-2 text-left font-normal"
                    >
                      {row.name}
                    </th>
                    {[row.input, row.output, row.total].map((value, index) => (
                      <td key={index} className="px-3 py-2 tabular-nums">
                        {value === null ? "未记录" : value.toLocaleString()}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <p role="status" className="m-0 py-6 text-sm text-muted-foreground">
          {total === null
            ? "未记录模型用量。"
            : total === 0
              ? "已记录总消耗为 0 Tokens，未保存模块明细。"
              : "仅记录了任务总用量，未保存模块明细。"}
        </p>
      )}
    </section>
  );
}
