import {
  IconUsersGroup,
  IconMessageCircle,
  IconClock,
  IconChartBar,
  IconPlus,
  IconSearch,
  IconInfoCircle,
} from "@tabler/icons-react";
import { DirectoryIssues } from "./DirectoryIssues";
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";
import type { GroupItem } from "@/entities/group/model/types";
import { Button } from "@/shared/ui/button";
import { NativeSelect } from "@/shared/ui/native-select";
import { InlineSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { Input } from "@/shared/ui/input";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/ui/dialog";
import { useState } from "react";
import { Pagination } from "@/shared/ui/pagination";
import { sessionKey, usesCache, cacheFailed, pageSizes } from "@/pages/groups/model/directoryList";
import { useGroupDirectory } from "@/pages/groups/model/useGroupDirectory";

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
const summaryIcons = {
  discovered: IconUsersGroup,
  cached: IconMessageCircle,
  automatic: IconClock,
  analyzed: IconChartBar,
};
const checkTips = new Map([
  [
    "telegram",
    "Telegram 检测机器人在群内的身份或全局隐私模式。请结合最近缓存时间确认是否收到群消息。",
  ],
  ["discord", "Discord 检测机器人能否查看该文字频道及读取消息历史。"],
  ["onebot", "OneBot 通过当前协议端试读一条群历史，不保存消息。"],
  ["lark", "飞书会试读一条群历史，不保存消息。能列出群聊不代表有权读取群消息。"],
  ["satori", "Satori 会试读一条远程历史，不保存消息。远程不可用时仍可使用本地缓存。"],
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
const columns =
  "lg:grid lg:grid-cols-[minmax(0,2fr)_0.9fr_1.25fr_1fr_0.8fr_7rem] lg:items-center lg:gap-3";
const rowLayout =
  "grid grid-cols-2 items-start gap-4 border-0 border-t border-solid border-border px-5 py-4 first:border-t-0 " +
  columns;

// 复用真实行的断点和列宽，手机端按双列卡片占位。
function DirectorySkeleton() {
  return (
    <div aria-hidden="true" className="loading-placeholder">
      {Array.from({ length: 5 }, (_, index) => (
        <div key={index} className={rowLayout}>
          <div className="col-span-2 flex gap-2 lg:col-span-1">
            <InlineSkeleton className="size-7 shrink-0 rounded-full" />
            <div className="grid flex-1 grid-cols-1 gap-2 py-0.5">
              <InlineSkeleton className="h-4 w-2/3" />
              <InlineSkeleton className="h-3 w-4/5" />
              <InlineSkeleton className="h-3 w-1/2" />
            </div>
          </div>
          {[false, true, true, false].map((twoLines, column) => (
            <div key={column} className="grid gap-1 py-px lg:gap-2">
              <InlineSkeleton className="h-3 w-16 lg:hidden" />
              <InlineSkeleton className="h-3.5 w-14" />
              {twoLines && <InlineSkeleton className="h-3 w-20" />}
            </div>
          ))}
          <InlineSkeleton className="col-span-2 h-8 w-20 rounded-full lg:col-span-1" />
        </div>
      ))}
    </div>
  );
}
const clock = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

interface Props {
  active: boolean;
  revision: number;
  onAnalyze: (group: GroupItem) => void;
}

export function GroupDirectoryPage({ active, revision, onAnalyze }: Props) {
  const {
    selectedKind,
    platformNames,
    status,
    autoFilter,
    sort,
    reset,
    anchor,
    page,
    pageSize,
    pages,
    goPage,
    offset,
    total,
    issueGroups,
    retryCount,
    attention,
    restricted,
    failedChecks,
    cacheErrors,
    retryHistory,
    retryInstance,
    retrying,
    checkedAt,
    remaining,
    localCount,
    complete,
    setComplete,
    setKind,
    setStatus,
    setAuto,
    setSort,
    data,
    loading,
    initialLoading,
    error,
    checks,
    check,
    saving,
    query,
    setQuery,
    setFilter,
    draft,
    setDraft,
    notice,
    setNotice,
    rows,
    instances,
    selected,
    showQQ,
    selectedType,
    displayed,
    incomplete,
    summary,
    submit,
  } = useGroupDirectory(active, revision);
  const [expanded, setExpanded] = useState(false);
  const [copyNotice, setCopyNotice] = useState("");
  return (
    <div className="grid min-w-0 gap-3 sm:gap-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {summary.map(({ title, value, icon, partial, waiting }) => {
          const Icon = summaryIcons[icon];
          return (
            <div
              key={title}
              aria-busy={waiting}
              className="rounded-2xl border border-solid border-border bg-card p-2.5 shadow-sm sm:p-4"
            >
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <span className="rounded-lg bg-primary-soft p-1.5 text-primary-ink">
                  <Icon size={17} />
                </span>
                {title}
              </div>
              <div className="mt-1 text-2xl sm:text-3xl font-semibold tabular-nums">
                {waiting ? (
                  <InlineSkeleton className="w-[2.5ch]" />
                ) : value == null || (partial && !value) ? (
                  "—"
                ) : partial ? (
                  "≥ " + value
                ) : (
                  value
                )}
              </div>
            </div>
          );
        })}
      </div>
      <details className="group text-sm text-muted-foreground">
        <summary className="cursor-pointer">群聊发现与权限检测说明</summary>
        <div className="mt-2 grid gap-2">
          {showQQ ? (
            <div className="flex items-start gap-2 rounded-xl bg-primary-soft px-4 py-3 text-sm leading-6 text-primary-ink">
              <IconInfoCircle className="mt-0.5 shrink-0" size={19} />
              <div>
                QQ
                官方机器人在成功缓存群消息后发现群聊。刚入群时，请确认该群在消息保存范围内，发一条机器人能收到的消息后刷新，或用
                /sid 返回的群 OpenID 手动登记。
              </div>
            </div>
          ) : null}
          {(!selected || !showQQ) && (
            <div className="text-sm leading-6 text-muted-foreground">
              {selectedType
                ? (checkTips.get(selectedType) ?? "当前平台暂不支持检测。")
                : "检测仅针对当前实例。Telegram 查看管理员身份或隐私模式，Discord 查看频道权限，OneBot、飞书和 Satori 最多试读一条历史。检测不会保存消息。"}
            </div>
          )}
        </div>
      </details>
      {data && (attention > 0 || data.warnings.length > 0 || incomplete || retryCount > 0) && (
        <DirectoryIssues
          {...{
            issueGroups,
            attention,
            restricted,
            failedChecks,
            cacheErrors,
            retryCount,
            retryHistory,
            retryInstance,
            retrying,
            loading,
            reset,
            status,
          }}
          failedInstances={data.failed_platforms?.length ?? 0}
          warnings={data.warnings}
        />
      )}
      <div
        ref={anchor}
        className="grid scroll-mt-24 grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6"
      >
        <div className="relative col-span-2 sm:col-span-2 lg:col-span-3">
          <IconSearch size={17} className="absolute left-3 top-3 text-muted-foreground" />
          <Input
            aria-label="搜索群聊"
            placeholder="搜索群名、群标识或机器人实例"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="pl-10"
          />
        </div>
        <Button
          className="sm:hidden"
          variant="outline"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? "收起筛选" : "筛选与排序"}
          {[selectedKind, selected, status, autoFilter, sort].filter(Boolean).length > 0
            ? " · 已选"
            : ""}
        </Button>
        <div className={expanded ? "contents" : "hidden sm:contents"}>
          <NativeSelect
            aria-label="筛选平台"
            value={selectedKind}
            onChange={(e) => setKind(e.target.value)}
          >
            <option value="">全部平台</option>
            {platformNames.map((p) => (
              <option key={p}>{p}</option>
            ))}
          </NativeSelect>
          <NativeSelect
            aria-label="筛选机器人实例"
            value={selected}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="">全部机器人实例</option>
            {instances.map((p) => (
              <option key={p}>{p}</option>
            ))}
          </NativeSelect>
          <NativeSelect
            aria-label="筛选会话状态"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="">全部状态</option>
            {[
              "需关注",
              "缓存异常",
              "权限受限",
              "检测失败",
              "未检测",
              "检测通过",
              "无法确认",
              "插件已停用",
              "名单限制",
            ].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </NativeSelect>
          <NativeSelect
            aria-label="筛选自动分析"
            value={autoFilter}
            onChange={(e) => setAuto(e.target.value)}
          >
            <option value="">自动分析 · 全部</option>
            <option>已启用</option>
            <option>未启用</option>
            <option>未知</option>
          </NativeSelect>
          <NativeSelect
            aria-label="会话排序"
            value={sort}
            onChange={(e) => setSort(e.target.value)}
          >
            <option value="">默认排序</option>
            <option>最近缓存</option>
            <option>群名</option>
            <option>需关注优先</option>
            <option>自动分析优先</option>
          </NativeSelect>
          <Button variant="ghost" onClick={() => reset()}>
            重置筛选
          </Button>
        </div>
        {showQQ && data && (
          <Button
            variant="outline"
            disabled={loading}
            onClick={() => {
              setNotice("");
              setDraft({
                action: "register",
                platform: data.qq_platforms.includes(selected) ? selected : data.qq_platforms[0],
                group_id: "",
              });
            }}
          >
            <IconPlus />
            手动登记
          </Button>
        )}
      </div>
      {error && (
        <div role="alert" className="text-destructive">
          {error}
        </div>
      )}
      {initialLoading && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <LoadingState
            className="min-h-[2.375rem]"
            slowAfterMs={3000}
            slowMessage="仍在等待平台返回群聊列表…"
          >
            正在读取群聊目录…
          </LoadingState>
          <div aria-hidden="true" className="flex items-center gap-2">
            <InlineSkeleton className="h-8 w-16 rounded-full" />
            <InlineSkeleton className="w-10" />
            <InlineSkeleton className="h-8 w-16 rounded-full" />
          </div>
        </div>
      )}
      {data && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <div role="status" className="text-muted-foreground">
            {total > 0 && `显示 ${offset + 1}–${offset + displayed.length} 条 · `}匹配 {total} /{" "}
            {rows.length} 个会话
            {remaining > 0 && (
              <div className="text-xs">
                已查询缓存 {localCount - remaining} / {localCount}，未查部分不计入统计。
                <button
                  type="button"
                  className="cursor-pointer border-0 bg-transparent text-primary-ink underline"
                  disabled={loading}
                  onClick={() => setComplete(!complete)}
                >
                  {complete ? "仅统计当前页" : "补齐全部统计"}
                </button>
              </div>
            )}
          </div>
          {loading && <LoadingState>正在刷新…</LoadingState>}
          {pages > 1 && (
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={loading || page === 1}
                onClick={() => goPage(page - 1)}
              >
                上一页
              </Button>
              <span>
                {page} / {pages}
              </span>
              <Button
                size="sm"
                variant="outline"
                disabled={loading || page === pages}
                onClick={() => goPage(page + 1)}
              >
                下一页
              </Button>
            </div>
          )}
        </div>
      )}
      {copyNotice && (
        <span role="status" className="text-sm">
          {copyNotice}
        </span>
      )}
      <section
        className="relative min-w-0 overflow-clip rounded-2xl border border-solid border-border bg-card text-sm"
        aria-label="群聊列表"
        aria-busy={loading}
      >
        <div
          className={"sticky top-0 z-10 hidden bg-muted px-5 py-3 text-muted-foreground " + columns}
        >
          {["群聊与实例", "消息来源", "消息接收与权限", "今日缓存", "自动分析", "操作"].map(
            (label) => (
              <span key={label}>{label}</span>
            ),
          )}
        </div>
        {loading && data && (
          <LoadingState overlay aria-hidden="true">
            正在更新群聊目录…
          </LoadingState>
        )}
        {initialLoading ? (
          <DirectorySkeleton />
        ) : data && !displayed.length ? (
          <div className="p-8 text-center text-muted-foreground">
            {rows.length
              ? "没有匹配的群聊，请调整筛选条件。"
              : incomplete
                ? "群列表未能读取，请展开上方提示后重试。"
                : "暂未发现群聊。请确认插件已在目标群启用。Telegram 和 Satori 需要先成功缓存群消息。"}
          </div>
        ) : null}
        {data &&
          displayed.map((row) => {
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
              <article key={key} className={rowLayout}>
                <div className="col-span-2 flex min-w-0 gap-2 lg:col-span-1">
                  <PlatformIcon platform={row.platform_type} className="mt-0.5 size-7" />
                  <div className="min-w-0 space-y-1">
                    <div className="break-all font-semibold">
                      {name === row.group_id ? "未获取群名" : name}
                    </div>
                    <div className="break-all font-mono text-xs text-muted-foreground">
                      <button
                        type="button"
                        title="复制群标识"
                        aria-label={"复制群标识 " + row.group_id}
                        className="max-w-full cursor-pointer break-all border-0 bg-transparent p-0 text-left font-mono text-xs text-muted-foreground hover:underline"
                        onClick={async () => {
                          try {
                            await navigator.clipboard.writeText(row.group_id);
                            setCopyNotice("已复制群标识");
                          } catch {
                            setCopyNotice("浏览器未允许复制，请选中群标识手动复制。");
                          }
                        }}
                      >
                        {row.group_id}
                      </button>
                    </div>
                    <div className="break-all text-xs text-muted-foreground">
                      {row.platform}
                      {!row.discovered && " · 仅登记"}
                    </div>
                  </div>
                </div>
                <div>
                  <span className="block text-xs text-muted-foreground lg:hidden">消息来源</span>
                  {sources.get(row.platform_type) ?? "未知"}
                </div>
                <div>
                  <span className="block text-xs text-muted-foreground lg:hidden">
                    消息接收与权限
                  </span>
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
                      {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
                      <button
                        type="button"
                        disabled={loading || result === "pending"}
                        className="mt-1 cursor-pointer border-0 bg-transparent p-0 text-xs text-primary-ink underline underline-offset-4"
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
                </div>
                <div>
                  <span className="block text-xs text-muted-foreground lg:hidden">今日缓存</span>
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
                      {!row.saving && <div className="text-xs text-muted-foreground">缓存关闭</div>}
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
                </div>
                <div>
                  <span className="block text-xs text-muted-foreground lg:hidden">自动分析</span>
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
                </div>
                <div className="col-span-2 flex flex-wrap gap-1 lg:col-span-1">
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
                      onClick={() => {
                        setNotice("");
                        setDraft({ ...id, action: "remove" });
                      }}
                    >
                      移除登记
                    </Button>
                  )}
                </div>
              </article>
            );
          })}
      </section>
      {data && total > 0 && (
        <Pagination
          page={page}
          pageSize={pageSize}
          total={total}
          pageSizes={pageSizes}
          disabled={loading}
          loading={loading}
          onChange={goPage}
        />
      )}
      <p className="text-xs leading-5 text-muted-foreground">
        摘要按全部已加载会话统计。仅统计本地缓存，超过 200 条显示
        200+。平台历史和频道历史在分析时读取。— 表示暂无数据，≥
        表示部分数据不可用。今日分析群数按分析记录中的群标识去重。
      </p>
      <Dialog
        open={!!draft}
        onOpenChange={(open) => {
          if (!open && !saving) setDraft(undefined);
        }}
      >
        {draft && (
          <DialogContent>
            <DialogTitle>
              {draft.action === "remove" ? "移除手动登记" : "手动登记 QQ 群"}
            </DialogTitle>
            <DialogDescription>
              {draft.action === "remove"
                ? "仅移除手动登记，保留缓存、分析记录和自动发现的群聊。"
                : "登记后可以检测权限或发起分析。登记不会自动开启分析，也不会补回历史消息。"}
            </DialogDescription>
            {draft.action === "remove" ? (
              <div className="break-all text-sm">
                {draft.platform} · {draft.group_id}
              </div>
            ) : (
              <>
                <label className="grid gap-2 text-sm">
                  QQ 官方机器人
                  <NativeSelect
                    value={draft.platform}
                    onChange={(e) => setDraft({ ...draft, platform: e.target.value, group_id: "" })}
                  >
                    {data?.qq_platforms.map((pid) => (
                      <option key={pid}>{pid}</option>
                    ))}
                  </NativeSelect>
                </label>
                <label className="grid gap-2 text-sm">
                  群 OpenID
                  <Input
                    value={draft.group_id}
                    placeholder="粘贴 /sid 返回的群 OpenID 或完整会话 ID"
                    onChange={(e) => setDraft({ ...draft, group_id: e.target.value })}
                  />
                </label>
              </>
            )}
            {notice && (
              <span role="alert" className="text-sm text-destructive">
                {notice}
              </span>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="outline" disabled={saving} onClick={() => setDraft(undefined)}>
                取消
              </Button>
              <Button disabled={saving} onClick={() => void submit()}>
                {draft.action === "remove" ? "确认移除" : "确认登记"}
              </Button>
            </div>
          </DialogContent>
        )}
      </Dialog>
    </div>
  );
}
