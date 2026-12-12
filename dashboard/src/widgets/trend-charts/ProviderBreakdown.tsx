import { useMemo, useState } from "react";
import { IconStack2 } from "@tabler/icons-react";
import type { EChartsOption } from "echarts";
import ReactECharts from "echarts-for-react";
import { formatSmartTokens } from "@/shared/lib/formatters";
import { ModelIcon } from "@/entities/config/ui/ModelIcon";
import type { ProviderBreakdownItem } from "@/entities/metric/model/types";

interface ProviderBreakdownProps {
  providers: ProviderBreakdownItem[];
  channelCount: number;
  requestCount: number;
  colors: string[];
  option: EChartsOption;
}

export function ProviderBreakdown({
  providers,
  channelCount,
  requestCount,
  colors,
  option,
}: ProviderBreakdownProps) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const events = useMemo(
    () => ({
      mouseover: ({ dataIndex }: { dataIndex: number }) => setHovered(dataIndex),
      mouseout: () => setHovered(null),
      globalout: () => setHovered(null),
    }),
    [],
  );
  const total = providers.reduce((sum, item) => sum + item.total_tokens, 0);
  const activeIndex = hovered ?? focused ?? -1;
  const active = providers[activeIndex];
  const shares = providers.map((item) =>
    total > 0 ? `${((item.total_tokens / total) * 100).toFixed(1)}%` : "—",
  );
  const aggregateIndex = channelCount > providers.length ? providers.length - 1 : -1;
  return (
    <div className="provider-breakdown">
      <div className="provider-ring">
        {total > 0 ? (
          <>
            <ReactECharts
              option={option}
              notMerge
              onEvents={events}
              style={{ height: 230, width: "100%" }}
              opts={{ renderer: "svg" }}
            />
            <div className="provider-center" role="group" aria-label="服务商消耗摘要">
              <strong>{formatSmartTokens(active?.total_tokens ?? total)}</strong>
              <span>Tokens</span>
              <span>分析 {(active?.request_count ?? requestCount).toLocaleString()} 次</span>
            </div>
          </>
        ) : (
          <p className="text-center text-sm text-muted-foreground">暂无消耗记录</p>
        )}
      </div>
      <ul aria-label="服务商占比图例" className="m-0 grid min-w-0 list-none p-0">
        {providers.map((provider, index) => (
          <li
            key={`${provider.name}-${index}`}
            className="provider-legend-row"
            data-active={index === activeIndex}
            tabIndex={0}
            onMouseEnter={() => setHovered(index)}
            onMouseLeave={() => setHovered(null)}
            onFocus={() => setFocused(index)}
            onBlur={() => setFocused(null)}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                setFocused(null);
                setHovered(null);
              }
            }}
          >
            <span aria-hidden="true" className="provider-key">
              {index + 1}
            </span>
            {index === aggregateIndex ? (
              <IconStack2 aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
            ) : (
              <ModelIcon id={provider.name} className="size-4" />
            )}
            <span className="truncate">{provider.name}</span>
            <span className="shrink-0 tabular-nums">{shares[index]}</span>
            <span className="provider-share" aria-hidden="true">
              {total > 0 && (
                <span style={{ width: shares[index], backgroundColor: colors[index] }} />
              )}
            </span>
            <span className="sr-only">
              {provider.total_tokens.toLocaleString()} Tokens，分析 {provider.request_count} 次
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
