import {
  IconUsersGroup,
  IconMessageCircle,
  IconClock,
  IconChartBar,
  IconPlus,
  IconSearch,
  IconFilter,
  IconX,
  IconRotateClockwise,
  IconInfoCircle,
} from "@tabler/icons-react";
import { DirectoryIssues } from "./DirectoryIssues";
import { GroupDirectoryTable } from "./GroupDirectoryTable";
import type { GroupItem } from "@/entities/group/model/types";
import { Button } from "@/shared/ui/button";
import { NativeSelect } from "@/shared/ui/native-select";
import { InlineSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { Input } from "@/shared/ui/input";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/ui/dialog";
import { useState } from "react";
import { Pagination } from "@/shared/ui/pagination";
import { pageSizes } from "@/pages/groups/model/directoryList";
import { useGroupDirectory } from "@/pages/groups/model/useGroupDirectory";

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
  const filters = [
    { label: "平台", value: selectedKind, clear: setKind },
    { label: "机器人实例", value: selected, clear: setFilter },
    { label: "会话状态", value: status, clear: setStatus },
    { label: "自动分析", value: autoFilter, clear: setAuto },
  ];
  const filterCount = filters.filter(({ value }) => value).length;

  return (
    <div className="@container grid min-w-0 grid-cols-1 gap-3">
      <div className="grid grid-cols-2 gap-3 @[42rem]:grid-cols-4">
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
      <div ref={anchor} className="grid min-w-0 grid-cols-1 scroll-mt-24 gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative w-full @[40rem]:w-auto @[40rem]:flex-1">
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
            variant="outline"
            aria-expanded={expanded}
            className="min-w-0 px-2 aria-expanded:bg-primary-soft aria-expanded:text-primary-ink @[40rem]:px-3"
            onClick={() => setExpanded(!expanded)}
          >
            <IconFilter />
            <span className="sr-only @[21rem]:not-sr-only">{expanded ? "收起筛选" : "筛选"}</span>
            {filterCount > 0 && (
              <span className="hidden rounded bg-primary-soft px-1.5 text-xs text-primary-ink @[24rem]:inline">
                {filterCount}
              </span>
            )}
          </Button>
          <div className="min-w-0 flex-1 @[40rem]:w-36 @[40rem]:flex-none">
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
          </div>
          {showQQ && data && (
            <Button
              variant="outline"
              className="px-2 @[40rem]:px-3"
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
        <div className={expanded ? "grid grid-cols-2 gap-2 @[40rem]:grid-cols-4" : "hidden"}>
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
        </div>
        {(filterCount > 0 || query || sort) && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {filters.map(
              ({ label, value, clear }) =>
                value && (
                  <button
                    key={label}
                    type="button"
                    aria-label={"清除" + label + "筛选"}
                    title={value}
                    className="inline-flex max-w-full cursor-pointer items-center gap-1 rounded-lg border-0 bg-primary-soft px-2 py-1 text-primary-ink"
                    onClick={() => clear("")}
                  >
                    <span className="truncate">{value}</span>
                    <IconX size={14} className="shrink-0" />
                  </button>
                ),
            )}
            <Button
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs text-muted-foreground"
              onClick={() => reset()}
            >
              <IconRotateClockwise />
              重置筛选
            </Button>
          </div>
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
                已查询缓存 {localCount - remaining} / {localCount}，
                {status === "缓存异常" || sort === "最近缓存"
                  ? "筛选和排序仅依据已查结果。"
                  : "未查部分不计入统计。"}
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
      {(data || initialLoading) && (
        <GroupDirectoryTable
          {...{ displayed, checks, checkedAt, check, loading, initialLoading, onAnalyze }}
          onRemove={(id) => {
            setNotice("");
            setDraft({ ...id, action: "remove" });
          }}
          emptyMessage={
            data && !displayed.length
              ? rows.length
                ? "没有匹配的群聊，请调整筛选条件。"
                : incomplete
                  ? "群列表未能读取，请展开上方提示后重试。"
                  : "暂未发现群聊。请确认插件已在目标群启用。Telegram 和 Satori 需要先成功缓存群消息。"
              : undefined
          }
        />
      )}
      {data && total > pageSizes[0] && (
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
      <p className="m-0 text-xs leading-5 text-muted-foreground">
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
