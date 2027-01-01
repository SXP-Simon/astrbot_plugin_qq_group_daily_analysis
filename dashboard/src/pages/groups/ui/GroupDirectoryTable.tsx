import { useState } from "react";
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";
import type { GroupItem } from "@/entities/group/model/types";
import { Button } from "@/shared/ui/button";
import { InlineSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { sessionKey, usesCache, cacheFailed } from "@/pages/groups/model/directoryList";
import type { useGroupDirectory } from "@/pages/groups/model/useGroupDirectory";

const sources = new Map([
  ["qq_official", "本地缓存"],
  ["qq_official_webhook", "本地缓存"],
  ["telegram", "本地缓存"],
  ["satori", "本地 + 远程"],
  ["onebot", "平台历史"],
  ["aiocqhttp", "平台历史"],
  ["lark", "平台历史"],
  ["discord", "频道历史"],
  ["discord_bot", "频道历史"],
]);
const modes = {
  all: "全部消息",
  only_mention: "仅 @ 消息",
  mention_and_context: "@ 及上下文",
  history_available: "已读到历史消息",
  history_empty: "历史接口返回空列表",
  channel_allowed: "可查看频道和历史",
  privacy_on: "隐私模式开启",
  privacy_off: "隐私模式关闭",
  administrator: "群管理员",
  denied: "权限不足",
  not_member: "机器人已离群",
  rate_limited: "请求过于频繁",
  not_found: "未找到目标群",
  auth_failed: "机器人鉴权失败",
  timeout: "检测超时",
  unknown: "未能确认",
  unsupported: "暂不支持检测",
};
const hints: Record<string, string> = {
  denied: "请核对机器人在该群或频道的读取权限。",
  not_member: "请重新邀请机器人入群。",
  timeout: "请检查平台连接，稍后重试。",
  rate_limited: "请稍后重试，避免连续检测。",
  auth_failed: "请检查该实例的登录状态和凭据。",
  not_found: "请核对群 OpenID 和入群状态。",
  unknown: "请检查平台连接或查看插件日志。",
  history_empty: "未读到记录，无法确认历史可读。",
  privacy_on: "普通群消息可能无法送达。",
};
const failures = {
  failed: "检测失败，请刷新或查看日志。",
  limited: "检测频繁，请一分钟后重试。",
  blocked: "请检查群名单和插件开关。",
  missing: "群或实例已变更，请刷新目录。",
};
const clock = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

const columns = [
  ["群聊与实例", "w-[29%] pl-4"],
  ["消息来源", "w-[14%]"],
  ["消息接收与权限", "w-[16%]"],
  ["今日缓存", "w-[17%]"],
  ["自动分析", "w-[11%]"],
  ["操作", "w-[13%] text-center"],
];

type Props = Pick<
  ReturnType<typeof useGroupDirectory>,
  "displayed" | "checks" | "checkedAt" | "check" | "loading" | "initialLoading"
> & {
  onAnalyze: (group: GroupItem) => void;
  onRemove: (group: Pick<GroupItem, "platform" | "group_id">) => void;
  emptyMessage?: string;
};

export function GroupDirectoryTable({
  displayed,
  checks,
  checkedAt,
  check,
  loading,
  initialLoading,
  onAnalyze,
  onRemove,
  emptyMessage,
}: Props) {
  const [copy, setCopy] = useState<{ key: string; success: boolean }>();
  return (
    <div className="relative min-w-0">
      {!emptyMessage && (
        <div className="mb-1 text-right text-xs text-muted-foreground @[47rem]:hidden">
          左右滑动查看更多列 →
        </div>
      )}
      <section
        className="relative overflow-x-auto rounded-xl border border-solid border-border bg-card text-sm focus-visible:outline-2 focus-visible:outline-ring @[47rem]:overflow-visible"
        aria-label="群聊列表"
        tabIndex={0}
        aria-busy={loading}
      >
        {loading && !initialLoading && (
          <LoadingState overlay aria-hidden="true">
            正在更新群聊目录…
          </LoadingState>
        )}
        {emptyMessage ? (
          <div className="p-8 text-center text-muted-foreground">{emptyMessage}</div>
        ) : (
          <table className="ui-data-table w-full min-w-[46rem] table-fixed border-collapse text-left [&_td]:py-2.5 [&_td]:pr-2 [&_td]:align-middle">
            <caption className="sr-only">群聊、消息权限、今日缓存与自动分析</caption>
            <thead className="text-muted-foreground @[47rem]:sticky @[47rem]:top-0 @[47rem]:z-10">
              <tr>
                {columns.map(([label, width]) => (
                  <th
                    key={label}
                    scope="col"
                    className={
                      "bg-muted py-2.5 pr-2 font-medium first:rounded-tl-xl last:rounded-tr-xl " +
                      width
                    }
                  >
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            {initialLoading ? (
              <tbody aria-hidden="true" className="loading-placeholder">
                {Array.from({ length: 5 }, (_, i) => (
                  <tr key={i} className="border-0 border-t border-solid border-border">
                    <td className="pl-4">
                      <div className="flex items-center gap-2">
                        <InlineSkeleton className="size-6 rounded-full" />
                        <div className="grid flex-1 grid-cols-1 gap-2">
                          <InlineSkeleton className="h-4 w-2/3" />
                          <InlineSkeleton className="h-3 w-4/5" />
                        </div>
                      </div>
                    </td>
                    <td>
                      <InlineSkeleton />
                    </td>
                    <td>
                      <div className="grid h-10 content-center gap-2">
                        <InlineSkeleton />
                        <InlineSkeleton className="w-16" />
                      </div>
                    </td>
                    <td>
                      <InlineSkeleton />
                    </td>
                    <td>
                      <InlineSkeleton />
                    </td>
                    <td className="text-center">
                      <InlineSkeleton className="h-8 w-[4.5rem] rounded-full" />
                    </td>
                  </tr>
                ))}
              </tbody>
            ) : (
              <tbody>
                {displayed.map((row) => {
                  const key = sessionKey(row);
                  const disabled = row.plugin_enabled === false;
                  const result = disabled ? undefined : checks[key];
                  const name =
                    typeof result === "object" && result.group_name !== row.group_id
                      ? result.group_name
                      : row.group_name;
                  const hint =
                    typeof result === "object"
                      ? result.setting === "denied" && row.platform_type === "lark"
                        ? "请核对飞书已发布应用的群消息读取权限。"
                        : hints[result.setting]
                      : undefined;
                  const id = { platform: row.platform, group_id: row.group_id };
                  return (
                    <tr key={key} className="border-0 border-t border-solid border-border">
                      <td className="pl-4">
                        <div className="flex min-w-0 items-center gap-2">
                          <PlatformIcon
                            platform={row.platform}
                            platformType={row.platform_type}
                            className="size-6 shrink-0"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="truncate font-semibold" title={name}>
                              {name === row.group_id ? "未获取群名" : name}
                            </div>
                            <div className="flex flex-wrap items-center gap-x-2 text-xs leading-4 text-muted-foreground">
                              {copy?.key === key && !copy.success ? (
                                <span role="status" className="min-w-0 w-full">
                                  请手动复制群标识
                                  <code className="block select-all break-all text-foreground">
                                    {row.group_id}
                                  </code>
                                </span>
                              ) : (
                                <button
                                  type="button"
                                  title={"复制群标识 " + row.group_id}
                                  aria-label={"复制群标识 " + row.group_id}
                                  className="max-w-full cursor-pointer truncate border-0 bg-transparent p-0 text-left font-mono text-xs text-muted-foreground hover:underline"
                                  onClick={async () => {
                                    try {
                                      await navigator.clipboard.writeText(row.group_id);
                                      setCopy({ key, success: true });
                                    } catch {
                                      setCopy({ key, success: false });
                                    }
                                  }}
                                >
                                  {row.group_id}
                                </button>
                              )}
                              {copy?.key === key && copy.success && (
                                <span role="status" className="text-success">
                                  已复制群标识
                                </span>
                              )}
                              <span className="truncate" title={row.platform}>
                                {row.platform}
                              </span>
                              {!row.discovered && "仅登记"}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td>{sources.get(row.platform_type) ?? "未知"}</td>
                      <td>
                        {disabled ? (
                          <span title="请在 AstrBot 的会话配置中启用本插件">插件已停用</span>
                        ) : row.allowed && sources.has(row.platform_type) ? (
                          <>
                            <div
                              role="status"
                              className={
                                typeof result === "object"
                                  ? ["denied", "not_member", "auth_failed", "not_found"].includes(
                                      result.setting,
                                    )
                                    ? "text-destructive"
                                    : [
                                          "privacy_on",
                                          "only_mention",
                                          "mention_and_context",
                                          "timeout",
                                          "rate_limited",
                                          "history_empty",
                                          "unknown",
                                        ].includes(result.setting)
                                      ? "text-warning"
                                      : result.setting === "unsupported"
                                        ? "text-muted-foreground"
                                        : "text-success"
                                  : result && result !== "pending"
                                    ? "text-destructive"
                                    : "text-muted-foreground"
                              }
                            >
                              {typeof result === "object"
                                ? modes[result.setting]
                                : result === "pending"
                                  ? "检测中…"
                                  : result
                                    ? failures[result]
                                    : "未检测"}
                            </div>
                            {result && result !== "pending" && checkedAt[key] && (
                              <div className="text-xs text-muted-foreground">
                                检测于 {clock.format(checkedAt[key])}
                              </div>
                            )}
                            {hint && (
                              <div className="mt-1 text-xs text-muted-foreground">{hint}</div>
                            )}
                            <button
                              type="button"
                              disabled={loading || result === "pending"}
                              className="cursor-pointer border-0 bg-transparent p-0 text-xs text-primary-ink underline underline-offset-4"
                              onClick={() => void check({ ...id, action: "check" })}
                            >
                              {result ? "重新检测" : "检测权限"}
                            </button>
                          </>
                        ) : row.allowed ? (
                          "暂不支持检测"
                        ) : (
                          "名单限制"
                        )}
                      </td>
                      <td>
                        {disabled ? (
                          "—"
                        ) : usesCache(row.platform_type) ? (
                          <>
                            <strong className="tabular-nums">
                              {cacheFailed(row) ? (
                                <span className="text-destructive">
                                  {row.history_status === "timeout"
                                    ? "查询超时"
                                    : row.history_status === "unavailable"
                                      ? "请刷新目录"
                                      : "统计失败"}
                                </span>
                              ) : row.history_status === "pending" ? (
                                <span aria-busy="true" className="block">
                                  <span className="sr-only">正在统计缓存</span>
                                  <InlineSkeleton className="w-8" />
                                  <span className="block h-4 text-xs">
                                    <InlineSkeleton className="w-24" />
                                  </span>
                                </span>
                              ) : row.today === null ? (
                                "—"
                              ) : row.today > 200 ? (
                                "200+"
                              ) : (
                                row.today
                              )}
                            </strong>
                            {!row.saving && (
                              <div className="text-xs text-muted-foreground">缓存关闭</div>
                            )}
                            {row.last_at && (
                              <div className="text-xs text-muted-foreground">
                                最近 {clock.format(row.last_at * 1000)}
                              </div>
                            )}
                          </>
                        ) : sources.has(row.platform_type) ? (
                          "无需本地缓存"
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        <span className={row.auto ? "text-success" : "text-muted-foreground"}>
                          {disabled
                            ? "未启用"
                            : !row.allowed
                              ? "名单限制"
                              : !row.discovered
                                ? "仅登记"
                                : row.auto === null
                                  ? "未知"
                                  : row.auto
                                    ? "已启用"
                                    : "未启用"}
                        </span>
                      </td>
                      <td>
                        <div className="flex flex-col items-center gap-1 [&_button]:px-2">
                          <Button
                            size="sm"
                            disabled={loading || disabled || !row.allowed}
                            onClick={() => onAnalyze({ ...id, group_name: name })}
                          >
                            发起分析
                          </Button>
                          {row.manual && (
                            <Button
                              variant="ghost"
                              disabled={loading}
                              size="sm"
                              onClick={() => onRemove(id)}
                            >
                              移除登记
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            )}
          </table>
        )}
      </section>
    </div>
  );
}
