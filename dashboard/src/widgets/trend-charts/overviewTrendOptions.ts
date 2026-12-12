import type { EChartsOption } from "echarts";
import type { AnalyticsTrendPoint, ProviderBreakdownItem } from "@/entities/metric/model/types";

interface Palette {
  text: string;
  muted: string;
  border: string;
  background: string;
  accent: string;
  input?: string;
  output?: string;
  success?: string;
  danger?: string;
  providerColors: string[];
}

function tooltipText(
  content: string,
  rows: { label: string; value: string; color: string }[],
  accent: string,
): HTMLDivElement {
  const element = document.createElement("div");
  element.className = "trend-tip";
  element.style.setProperty("--tip-accent", accent);
  const title = document.createElement("strong");
  title.textContent = content;
  element.append(title);
  for (const row of rows) {
    const line = document.createElement("div");
    const label = document.createElement("span");
    label.textContent = row.label;
    const marker = document.createElement("span");
    marker.setAttribute("aria-hidden", "true");
    marker.style.backgroundColor = row.color;
    const value = document.createElement("b");
    value.textContent = row.value;
    line.append(marker, label, value);
    element.append(line);
  }
  return element;
}

export function createOverviewTrendOptions(
  points: AnalyticsTrendPoint[],
  providers: ProviderBreakdownItem[],
  colors: Palette,
): EChartsOption[] {
  const tooltip = {
    renderMode: "html" as const,
    className: "overview-trend-tooltip",
    enterable: false,
    transitionDuration: 0,
    extraCssText:
      "pointer-events: none; white-space: pre-wrap; overflow-wrap: anywhere; max-width: 280px;",
    confine: true,
    backgroundColor: colors.background,
    borderColor: colors.border,
    padding: 0,
    borderRadius: 12,
    textStyle: { fontFamily: '"LXGW WenKai Screen", sans-serif', color: colors.text, fontSize: 13 },
  };
  const common: EChartsOption = {
    animation: false,
    backgroundColor: "transparent",
    textStyle: { fontFamily: '"LXGW WenKai Screen", sans-serif', color: colors.text },
    grid: { top: 26, bottom: 28, left: 8, right: 14, containLabel: true },
    xAxis: {
      type: "category",
      data: points.map((point) => point.date),
      axisTick: { show: false },
      axisLine: { lineStyle: { color: colors.border } },
      axisLabel: { color: colors.muted, fontSize: 12, hideOverlap: true },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: colors.border, type: "dashed" } },
      axisLabel: { color: colors.muted, fontSize: 12 },
    },
  };
  const providerTotal = providers.reduce((sum, item) => sum + item.total_tokens, 0);
  return [
    {
      ...common,
      aria: {
        enabled: true,
        label: {
          description: `分析次数折线图，${points.length} 个时间点，共 ${points.reduce((sum, point) => sum + point.request_count, 0)} 次分析。完整数值见下方趋势明细。`,
        },
      },
      tooltip: {
        ...tooltip,
        trigger: "axis",
        formatter: (params: unknown) => {
          const item: unknown = Array.isArray(params) ? params[0] : params;
          if (
            !item ||
            typeof item !== "object" ||
            !("dataIndex" in item) ||
            typeof item.dataIndex !== "number"
          )
            return "";
          const point = points[item.dataIndex];
          return point
            ? tooltipText(
                point.date_full,
                [
                  { label: "分析次数", value: `${point.request_count} 次`, color: colors.accent },
                  {
                    label: "成功",
                    value: `${point.succeeded_count} 次`,
                    color: colors.success ?? colors.accent,
                  },
                  {
                    label: "失败",
                    value: `${point.failed_count} 次`,
                    color: colors.danger ?? colors.accent,
                  },
                ],
                colors.accent,
              )
            : "";
        },
      },
      series: [
        {
          name: "分析次数",
          type: "line",
          data: points.map((point) => point.request_count),
          showSymbol: points.length <= 14,
          symbolSize: 6,
          lineStyle: { width: 2.5, color: colors.accent },
          areaStyle: {
            opacity: 0.18,
            color: {
              type: "linear",
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: colors.accent },
                { offset: 1, color: colors.background },
              ],
            },
          },
          itemStyle: { color: colors.accent },
        },
      ],
    },
    {
      ...common,
      aria: {
        enabled: true,
        label: {
          description: `模型消耗堆叠柱图，${points.length} 个时间点。输入 ${points.reduce((sum, point) => sum + point.prompt_tokens, 0).toLocaleString()} Tokens，输出 ${points.reduce((sum, point) => sum + point.completion_tokens, 0).toLocaleString()} Tokens。完整数值见下方趋势明细。`,
        },
      },
      legend: {
        top: 0,
        data: ["输入", "输出"],
        itemWidth: 20,
        itemHeight: 12,
        textStyle: { color: colors.muted, fontSize: 12 },
      },
      tooltip: {
        ...tooltip,
        trigger: "axis",
        formatter: (params: unknown) => {
          const item: unknown = Array.isArray(params) ? params[0] : params;
          if (
            !item ||
            typeof item !== "object" ||
            !("dataIndex" in item) ||
            typeof item.dataIndex !== "number"
          )
            return "";
          const point = points[item.dataIndex];
          return point
            ? tooltipText(
                point.date_full,
                [
                  {
                    label: "总消耗",
                    value: `${point.total_tokens.toLocaleString()} Tokens`,
                    color: colors.accent,
                  },
                  {
                    label: "输入",
                    value: point.prompt_tokens.toLocaleString(),
                    color: colors.input ?? colors.accent,
                  },
                  {
                    label: "输出",
                    value: point.completion_tokens.toLocaleString(),
                    color: colors.output ?? colors.providerColors[1] ?? colors.accent,
                  },
                ],
                colors.input ?? colors.accent,
              )
            : "";
        },
      },
      series: [
        {
          name: "输入",
          type: "bar",
          stack: "tokens",
          data: points.map((point) => point.prompt_tokens),
          itemStyle: { color: colors.input ?? colors.accent },
        },
        {
          name: "输出",
          type: "bar",
          stack: "tokens",
          data: points.map((point) => point.completion_tokens),
          itemStyle: {
            color: colors.output ?? colors.providerColors[1] ?? colors.accent,
            borderRadius: [3, 3, 0, 0],
            decal: {
              symbol: "rect",
              color: colors.background,
              dashArrayX: [1, 0],
              dashArrayY: [1, 5],
              rotation: -Math.PI / 4,
            },
          },
        },
      ],
    },
    {
      ...common,
      aria: {
        enabled: true,
        label: {
          description: `服务商消耗环形图，图中 ${providers.length} 项，共 ${providerTotal.toLocaleString()} Tokens。图例显示占比，全部渠道见下方服务商明细。`,
        },
      },
      xAxis: { show: false },
      yAxis: { show: false },
      tooltip: { show: false },
      series: [
        {
          name: "服务商消耗",
          type: "pie",
          radius: ["57%", "75%"],
          center: ["50%", "50%"],
          stillShowZeroSum: false,
          // 编号与右侧图例对应，即使不能区分颜色也能定位服务商。
          label: {
            show: true,
            position: "outside",
            alignTo: "edge",
            edgeDistance: 2,
            distanceToLabelLine: 2,
            color: colors.muted,
            fontSize: 11,
            formatter: (params) => `${params.dataIndex + 1}`,
          },
          labelLayout: { hideOverlap: false },
          labelLine: {
            show: true,
            length: 3,
            length2: 2,
            lineStyle: { color: colors.muted, width: 1 },
          },
          emphasis: { scale: false },
          itemStyle: {
            borderColor: colors.background,
            borderWidth: 2,
          },
          data: providers.map((item, index) => ({
            name: item.name,
            value: item.total_tokens,
            itemStyle: { color: colors.providerColors[index % colors.providerColors.length] },
          })),
        },
      ],
    },
  ];
}
