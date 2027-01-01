import { useState } from "react";
import {
  IconAlertTriangle,
  IconChevronDown,
  IconDatabase,
  IconFilter,
  IconRefresh,
  IconServer,
  IconShieldLock,
  IconPlugConnectedX,
} from "@tabler/icons-react";
import { Button } from "@/shared/ui/button";
import { NativeSelect } from "@/shared/ui/native-select";
import type { useGroupDirectory } from "@/pages/groups/model/useGroupDirectory";

type Model = ReturnType<typeof useGroupDirectory>;
type Props = Pick<
  Model,
  | "issueGroups"
  | "attention"
  | "cacheErrors"
  | "retryCount"
  | "restricted"
  | "failedChecks"
  | "retrying"
  | "loading"
  | "retryInstance"
  | "retryHistory"
  | "reset"
  | "status"
> & {
  warnings: string[];
  failedInstances: number;
};

const line = "flex min-w-0 flex-col gap-3 px-4 py-3 sm:flex-row sm:items-center sm:justify-between";
const action = "flex flex-wrap items-center justify-end gap-2 sm:shrink-0";
const badge = "inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium tabular-nums";
const retryStyle =
  "h-9 rounded-lg border-primary-line bg-primary-soft px-3 text-primary-ink hover:brightness-95 dark:hover:brightness-125";

function InstanceIssue({
  issue,
  retrying,
  loading,
  retryInstance,
}: Pick<Props, "retrying" | "loading" | "retryInstance"> & {
  issue: Model["issueGroups"][number];
}) {
  const { title, hint, ids } = issue;
  const [choice, setChoice] = useState("");
  const target = ids.includes(choice) ? choice : ids[0];
  const busy = retrying === target;
  return (
    <div className={line}>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2 font-medium">
          <IconServer size={18} className="text-warning" aria-hidden />
          {title}
          <span className={badge + " bg-warning/10 text-warning"}>{ids.length} 个实例</span>
        </div>
        <p className="m-0 mt-1 text-xs leading-5 text-muted-foreground">{hint}暂无法确认群数。</p>
      </div>
      <div className={action}>
        <div className="min-w-0 flex-1 sm:w-44">
          <NativeSelect
            aria-label={"选择重试实例 · " + title}
            className="h-9 truncate rounded-lg border-border bg-background py-1 font-mono text-xs"
            title={target}
            value={target}
            disabled={!!retrying || loading}
            onChange={(event) => setChoice(event.target.value)}
          >
            {ids.map((id) => (
              <option key={id}>{id}</option>
            ))}
          </NativeSelect>
        </div>
        <Button
          className={retryStyle}
          size="sm"
          disabled={!!retrying || loading}
          aria-label={"重试实例 " + target}
          onClick={() => void retryInstance(target)}
        >
          <IconRefresh className={busy ? "motion-safe:animate-spin" : ""} aria-hidden />
          {busy ? "重试中…" : "重试实例"}
        </Button>
      </div>
    </div>
  );
}

export function DirectoryIssues({
  warnings,
  failedInstances,
  attention,
  issueGroups,
  retrying,
  loading,
  retryInstance,
  cacheErrors,
  retryCount,
  restricted,
  failedChecks,
  reset,
  status,
  retryHistory,
}: Props) {
  const [open, setOpen] = useState(false);
  const categories = [
    {
      label: "缓存异常",
      title: "缓存统计失败",
      count: cacheErrors + retryCount,
      icon: IconDatabase,
      hint: "暂时无法统计这些会话的今日消息数。",
    },
    {
      label: "权限受限",
      title: "消息权限受限",
      count: restricted,
      icon: IconShieldLock,
      hint: "查看对应会话的接收范围和平台权限。",
    },
    {
      label: "检测失败",
      title: "权限检测失败",
      count: failedChecks,
      icon: IconPlugConnectedX,
      hint: "请检查实例连接，再到对应会话重新检测。",
    },
  ];
  return (
    <details
      className="overflow-clip rounded-xl border border-solid border-warning/25 bg-card text-sm"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="flex cursor-pointer list-none items-center gap-2 bg-warning/[0.07] px-4 py-3 text-warning focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <IconAlertTriangle size={19} className="shrink-0" aria-hidden />
        <span className="flex-1 font-medium">
          {failedInstances > 0 && <span>{failedInstances} 个实例未加载</span>}
          {failedInstances > 0 && attention > 0 && " · "}
          {attention > 0
            ? `${attention} 个会话需关注`
            : !failedInstances && (retryCount ? "正在重试缓存统计" : "部分数据暂不可用")}
        </span>
        <span className="text-xs">{open ? "收起详情" : "查看详情"}</span>
        <IconChevronDown aria-hidden size={16} className={open ? "rotate-180" : ""} />
      </summary>
      <div className="grid max-h-80 gap-px overflow-auto overscroll-contain bg-border [&>*]:bg-card">
        {warnings.map((warning) => (
          <div key={warning} className="break-all px-4 py-3 text-muted-foreground">
            {warning}
          </div>
        ))}
        {issueGroups.map((issue) => (
          <InstanceIssue
            key={issue.title + issue.hint}
            issue={issue}
            retrying={retrying}
            loading={loading}
            retryInstance={retryInstance}
          />
        ))}
        {categories.map(
          ({ label, title, count, icon: Icon, hint }) =>
            count > 0 && (
              <div className={line} key={label}>
                <div>
                  <div className="flex flex-wrap items-center gap-2 font-medium">
                    <Icon
                      size={18}
                      className={label === "权限受限" ? "text-warning" : "text-destructive"}
                      aria-hidden
                    />
                    {title}
                    <span
                      className={
                        badge +
                        (label === "权限受限"
                          ? " bg-warning/10 text-warning"
                          : " bg-destructive/10 text-destructive")
                      }
                    >
                      {count} 个会话
                    </span>
                  </div>
                  <p className="m-0 mt-1 text-xs leading-5 text-muted-foreground">{hint}</p>
                </div>
                <div className={action}>
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-pressed={status === label}
                    aria-label={
                      status === label ? "清除" + label + "筛选" : "筛选" + label + "会话"
                    }
                    className="h-9 rounded-lg text-primary-ink hover:bg-primary-soft aria-pressed:bg-primary-soft"
                    onClick={() => reset(status === label ? "" : label)}
                  >
                    <IconFilter aria-hidden />
                    {status === label ? "清除筛选" : "筛选会话"}
                  </Button>
                  {label === "缓存异常" && (
                    <Button
                      className={retryStyle}
                      size="sm"
                      disabled={loading || retryCount > 0}
                      onClick={retryHistory}
                      aria-label="重试统计，仅处理失败的缓存"
                    >
                      <IconRefresh
                        aria-hidden
                        className={retryCount ? "motion-safe:animate-spin" : ""}
                      />
                      {retryCount ? `重试中 · ${retryCount}` : "重试统计"}
                    </Button>
                  )}
                </div>
              </div>
            ),
        )}
      </div>
    </details>
  );
}
