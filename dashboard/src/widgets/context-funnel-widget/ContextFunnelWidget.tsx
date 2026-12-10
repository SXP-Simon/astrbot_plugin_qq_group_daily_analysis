import type { ContextMetrics } from "@/entities/trace/model/types";
import { IconFilter } from "@tabler/icons-react";
import { InlineSkeleton } from "@/shared/ui/loading-state";

interface ContextFunnelWidgetProps {
  metrics: Partial<ContextMetrics>;
  loading?: boolean;
}

const count = (value: number | null | undefined) =>
  typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;

export function ContextFunnelWidget({ metrics, loading = false }: ContextFunnelWidgetProps) {
  const raw = count(metrics.raw_message_count);
  const cleaned = count(metrics.cleaned_message_count);
  const inconsistent = raw !== null && cleaned !== null && cleaned > raw;
  const removed = raw !== null && cleaned !== null && !inconsistent ? raw - cleaned : null;
  const ratio = count(metrics.compression_ratio);
  const retention = ratio !== null && ratio <= 1 ? ratio * 100 : null;
  const values = [
    { label: "读取消息", value: raw, unit: "条" },
    { label: "有效消息", value: cleaned, unit: "条" },
    { label: "过滤消息", value: removed, unit: "条" },
    { label: "增量批次", value: count(metrics.incremental_batches), unit: "批" },
    { label: "采样窗口", value: count(metrics.window_size), unit: "条" },
  ];
  return (
    <section
      aria-label="消息留存"
      aria-busy={loading}
      className="min-w-0 space-y-5 rounded-2xl border border-solid border-border bg-card p-4 sm:p-5"
    >
      <h2 className="m-0 flex items-center gap-2 text-base font-medium">
        <IconFilter aria-hidden="true" className="size-5 text-primary-ink" />
        消息留存
      </h2>
      <div className="space-y-3">
        <div className="flex flex-col-reverse gap-1 text-sm">
          <span className="text-muted-foreground">有效消息占读取消息</span>
          <span className="text-3xl font-medium tabular-nums leading-tight">
            {retention === null ? (
              loading ? (
                <InlineSkeleton />
              ) : (
                "未记录"
              )
            ) : (
              `${Number(retention.toFixed(1))}%`
            )}
          </span>
        </div>
        {(retention !== null || loading) && (
          <div aria-hidden="true" className="h-2 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary-ink"
              style={{ width: `${retention ?? 0}%` }}
            />
          </div>
        )}
      </div>
      <dl className="m-0 divide-y divide-border">
        {values.map(({ label, value, unit }) => (
          <div key={label} className="flex flex-wrap items-baseline justify-between gap-2 py-3">
            <dt className="text-sm text-muted-foreground">{label}</dt>
            <dd className="m-0 tabular-nums">
              {value === null ? (
                loading ? (
                  <InlineSkeleton />
                ) : (
                  "未记录"
                )
              ) : (
                `${value.toLocaleString()} ${unit}`
              )}
            </dd>
          </div>
        ))}
      </dl>
      {inconsistent && (
        <p className="m-0 text-sm text-destructive">
          有效消息多于读取消息，记录不一致，无法计算过滤数量。
        </p>
      )}
    </section>
  );
}
