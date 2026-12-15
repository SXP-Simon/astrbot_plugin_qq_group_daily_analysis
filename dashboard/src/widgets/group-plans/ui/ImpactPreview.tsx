import { useRef, useState, type ReactNode } from "react";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { describeOptions, fields, optionKeys } from "@/widgets/group-plans/model/profiles";
import type { Book, Options, Row } from "@/widgets/group-plans/model/useGroupPlans";
import type { VM } from "./PlanEditors";

const ruleLabels: Record<string, string> = {
  auto: "自动参与",
  times: "报告时间",
  mode: "分析方式",
  batch: "每批消息数",
  immediate: "立即报告",
};
function schedule(d: Row["effective"]) {
  if (!d.allowed) return "无群权限";
  if (!d.auto) return "仅手动";
  const volume = d.volume ? " · 每 " + d.batch + " 条" + (d.immediate ? "立即报告" : "提取") : "";
  return (
    (d.paused ? "定时暂停" : d.times.join("、") || "无定时报告") +
    (d.mode === "incremental" ? " · 增量" : " · 普通") +
    volume
  );
}

export function DecisionDetails({
  row,
  defaults,
  compare = false,
}: {
  row: Row;
  defaults?: Options;
  compare?: boolean;
}) {
  const d = row.effective;
  const { conflicts = {}, sources = {} } = d;
  const [expanded, expand] = useState(false);
  const values = { ...defaults };
  for (const key of optionKeys) {
    if (d.options?.[key] != null) Object.assign(values, { [key]: d.options[key] });
  }
  const inherited = optionKeys.filter((k) => values[k] != null && d.options?.[k] == null);
  const changed = compare
    ? optionKeys.filter(
        (k) => JSON.stringify(row.regular.options?.[k]) !== JSON.stringify(d.options?.[k]),
      )
    : [];
  const lines = describeOptions(d.options, sources);
  return (
    <details
      className="col-span-full min-w-0 text-sm"
      open={expanded}
      onToggle={(e) => expand(e.currentTarget.open)}
    >
      <summary className="cursor-pointer py-2 text-primary-ink">
        生效设置 · {lines.length} 项覆盖
        {Object.keys(conflicts).length ? " · " + Object.keys(conflicts).length + " 项冲突" : ""}
      </summary>
      {expanded && (
        <div className="grid gap-2 break-words pb-2 leading-6">
          <div>
            {schedule(d)}
            <span className="text-muted-foreground"> · {sources.times || "插件默认"}</span>
          </div>
          {d.save_history != null && (
            <div>本地消息记录　{d.save_history ? "保存新消息" : "不保存新消息"}</div>
          )}
          {!!d.profiles?.length && <div>参与配置组　{d.profiles.join("、")}</div>}
          {Object.entries(conflicts).map(([k, losers]) => (
            <div key={k} className="text-secondary-ink">
              {ruleLabels[k] ?? fields[k as keyof Options]?.[1] ?? k}采用「{sources[k]}」，覆盖「
              {losers.join("、")}」
              {k.endsWith("_analysis_enabled") ? "，同刻任一组开启就会保留该模块。" : "。"}
            </div>
          ))}
          {changed.length > 0 && <div>本次变更　{changed.map((k) => fields[k][1]).join("、")}</div>}
          <div className="grid gap-x-4 sm:grid-cols-2">
            {lines.map((line) => (
              <span key={line} className="break-all">
                {line}
              </span>
            ))}
          </div>
          {inherited.length > 0 && (
            <details>
              <summary className="cursor-pointer py-2 text-muted-foreground">
                继承插件默认值 · {inherited.length} 项
              </summary>
              <div className="grid gap-x-4 sm:grid-cols-2">
                {inherited.map((k) => (
                  <span key={k} className="break-all">
                    {fields[k][1]} ·{" "}
                    {typeof values[k] === "boolean"
                      ? values[k]
                        ? "开启"
                        : "关闭"
                      : String(values[k]) || "默认"}
                  </span>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </details>
  );
}
export function ImpactPreview({
  vm,
  book,
  disabled,
  note,
  children,
}: {
  vm: VM;
  book: Book;
  disabled: boolean;
  note?: ReactNode;
  children?: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [shown, show] = useState(false);
  const [at, setAt] = useState(() => vm.now().slice(0, 10) + "T21:30");
  const [checked, setChecked] = useState("");
  const signature = JSON.stringify([at, book]);
  const results = checked === signature ? vm.preview : undefined;
  const changes = results?.rows.filter(
    (r) => JSON.stringify(r.regular) !== JSON.stringify(r.effective),
  );
  const preview = (
    <Button
      variant="outline"
      disabled={disabled || vm.busy || !at}
      onClick={async () => {
        if (await vm.submit({ action: "preview", kind: "regular", book, at })) {
          setChecked(signature);
          show(true);
          requestAnimationFrame(() => panel.current?.scrollIntoView?.({ block: "nearest" }));
        }
      }}
    >
      预览保存影响
    </Button>
  );
  return (
    <>
      {(!children || shown) && (
        <div ref={panel} className="space-y-3 border-t border-border pt-4">
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
              核对时刻
              <Input
                className="w-auto max-w-full"
                type="datetime-local"
                value={at}
                onChange={(e) => setAt(e.target.value)}
              />
            </label>
            {children ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  if (!at) setAt(vm.now().slice(0, 10) + "T21:30");
                  show(false);
                }}
              >
                收起预览
              </Button>
            ) : (
              preview
            )}
          </div>
          <p className="m-0 text-[13px] leading-5 text-muted-foreground">
            按服务器时间比较保存前后。只预览，不保存或发送消息。
            {!changes && shown && "请重新预览以查看最新设置。"}
          </p>
          {changes && (
            <div aria-live="polite" className="divide-y divide-border">
              <p className="m-0 py-2 font-medium">
                {changes.length
                  ? "该时刻有 " + changes.length + " 个群的设置变化"
                  : "该时刻没有生效变化，可换一个触发时间核对。"}
              </p>
              {changes.map((r) => (
                <div key={r.sid} className="py-2">
                  <div className="break-all">
                    {r.name} <span className="text-xs text-muted-foreground">{r.sid}</span>
                  </div>
                  <div className="mt-1 text-sm text-muted-foreground">
                    {schedule(r.regular) === schedule(r.effective) ? (
                      "触发时间不变 · " + schedule(r.effective)
                    ) : (
                      <>
                        {schedule(r.regular)} →{" "}
                        <span className="text-secondary-ink">{schedule(r.effective)}</span>
                      </>
                    )}
                  </div>
                  <div className="mt-1 text-sm text-secondary-ink">
                    {r.regular.save_history !== r.effective.save_history && (
                      <div>{r.effective.save_history ? "开始保存新消息" : "停止保存新消息"}</div>
                    )}
                    {optionKeys
                      .filter(
                        (k) =>
                          JSON.stringify(r.regular.options?.[k]) !==
                          JSON.stringify(r.effective.options?.[k]),
                      )
                      .map((k) => fields[k][1])
                      .join("、") ||
                      (r.regular.save_history === r.effective.save_history &&
                        "参与范围或配置来源变化")}
                  </div>
                  <DecisionDetails row={r} defaults={results?.defaults} compare />
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {children && (
        <div className="sticky bottom-0 z-10 -mx-4 mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-border bg-card px-4 py-3 sm:-mx-7 sm:px-7">
          <span
            aria-live="polite"
            className="min-w-32 flex-1 text-[13px] leading-5 text-muted-foreground"
          >
            {note}
          </span>
          <div className="ml-auto flex flex-wrap gap-2 max-sm:[&_button]:px-3">
            {preview}
            {children}
          </div>
        </div>
      )}
    </>
  );
}
