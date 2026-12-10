import { supportsTemplate, type TemplateRequirements } from "@/entities/report/model/templates";
import { useReportTemplates } from "@/entities/report/model/useReportTemplates";
import { cn } from "@/shared/lib/cn";
import { Alert } from "@/shared/ui/alert";
import { Button } from "@/shared/ui/button";
import { LoadingSkeleton, LoadingState } from "@/shared/ui/loading-state";

export function ReportTemplatePool({
  id,
  title,
  requirements,
  value,
  onChange,
}: {
  id: string;
  title: string;
  requirements?: TemplateRequirements;
  value: unknown;
  onChange: (value: string[]) => void;
}) {
  const { templates, ready, loading, error, refresh } = useReportTemplates();
  const selected = Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string" && Boolean(item))
    : [];
  const compatible = templates.filter((item) => supportsTemplate(item, requirements));
  const choices = new Set([...compatible.map((item) => item.id), ...selected]);
  const activeCount = compatible.filter((item) => selected.includes(item.id)).length;

  return (
    <div className="relative grid min-w-0 gap-3" aria-busy={loading}>
      {loading && <LoadingState overlay>正在读取模板列表…</LoadingState>}
      {error && <Alert variant="destructive">{error}</Alert>}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="m-0 text-sm text-muted-foreground" role="status">
          {ready && (activeCount ? `已选 ${activeCount} 个可用模板` : "当前使用固定报告模板")}
        </p>
        <Button size="sm" variant="outline" disabled={loading} onClick={() => void refresh()}>
          刷新模板列表
        </Button>
      </div>
      <div
        id={id}
        role="group"
        aria-label={title}
        className="grid min-w-0 gap-2 sm:grid-cols-2 xl:grid-cols-3"
      >
        {loading && !ready && !choices.size && <LoadingSkeleton className="col-span-full" />}
        {[...choices].map((name) => {
          const template = templates.find((item) => item.id === name);
          const checked = selected.includes(name);
          const unavailable = ready && (!template || !supportsTemplate(template, requirements));
          return (
            <label
              key={name}
              className={cn(
                "flex min-w-0 cursor-pointer items-center gap-2 rounded-lg border border-solid px-3 py-2 text-sm",
                checked ? "border-primary-ink bg-primary-soft" : "border-border",
              )}
            >
              <input
                type="checkbox"
                className="size-4 shrink-0 accent-primary focus-visible:outline-2 focus-visible:outline-ring"
                checked={checked}
                onChange={(event) =>
                  onChange(
                    event.target.checked
                      ? [...selected, name]
                      : selected.filter((id) => id !== name),
                  )
                }
              />
              <span className="min-w-0 break-words">
                {template?.display_name || template?.label || name}
                {unavailable && (
                  <span className="block text-xs text-muted-foreground">
                    {template ? "与当前渲染设置不兼容" : "模板未安装"}
                  </span>
                )}
              </span>
            </label>
          );
        })}
      </div>
    </div>
  );
}
