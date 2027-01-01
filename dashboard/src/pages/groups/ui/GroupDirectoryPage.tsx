import { useState } from "react";
import {
  IconUsersGroup,
  IconMessageCircle,
  IconClock,
  IconChartBar,
  IconPlus,
  IconSearch,
  IconInfoCircle,
} from "@tabler/icons-react";
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";
import type { GroupItem } from "@/entities/group/model/types";
import type { Command } from "@/entities/group/api/groupDirectoryApi";
import { Button } from "@/shared/ui/button";
import { NativeSelect } from "@/shared/ui/native-select";
import { Input } from "@/shared/ui/input";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/ui/dialog";
import { useGroupDirectory, sessionKey } from "@/pages/groups/model/useGroupDirectory";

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
function usesCache(type: string) {
  return ["qq_official", "qq_official_webhook", "telegram", "satori"].includes(type);
}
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
const clock = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

interface Props {
  active: boolean;
  revision: number;
  analyzed?: number;
  onAnalyze: (group: GroupItem) => void;
}

export function GroupDirectoryPage({ active, revision, analyzed, onAnalyze }: Props) {
  const { data, loading, error, checks, check, save, saving } = useGroupDirectory(active, revision);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const [draft, setDraft] = useState<Command>();
  const [notice, setNotice] = useState("");
  const rows = data?.groups ?? [];
  const instances = Array.from(
    new Set([...rows.map((row) => row.platform), ...(data?.qq_platforms ?? [])]),
  );
  const selected = instances.includes(filter) ? filter : "";
  const showQQ = !!data?.qq_platforms.length && (!selected || data.qq_platforms.includes(selected));
  const selectedType = rows.find((row) => row.platform === selected)?.platform_type;
  const displayed = rows
    .filter((row) => {
      const result = checks[sessionKey(row)];
      return (
        (!selected || selected === row.platform) &&
        [
          row.group_id,
          row.group_name,
          row.platform,
          typeof result === "object" ? result.group_name : "",
        ].some((value) => value.toLowerCase().includes(query.trim().toLowerCase()))
      );
    })
    .sort((a, b) => (b.last_at ?? 0) - (a.last_at ?? 0));
  const local = rows.filter((row) => row.discovered && usesCache(row.platform_type));
  const incomplete = Boolean(data?.failed_platforms?.length);
  const summary = [
    {
      title: "已发现群聊",
      value: rows.filter((row) => row.discovered).length,
      icon: IconUsersGroup,
      partial: incomplete,
    },
    {
      title: "今日有缓存的群",
      value: local.length ? local.filter((row) => Number(row.today) > 0).length : undefined,
      icon: IconMessageCircle,
      partial: incomplete || local.some((row) => row.today === null),
    },
    {
      title: "已启用自动分析",
      value: rows.filter((row) => row.auto).length,
      icon: IconClock,
      partial: incomplete || rows.some((row) => row.auto === null),
    },
    { title: "今日分析群数", value: analyzed, icon: IconChartBar },
  ];
  async function submit() {
    if (!draft) return;
    const prefix = draft.platform + ":GroupMessage:";
    const id = draft.group_id.trim();
    const group_id = id.startsWith(prefix) ? id.slice(prefix.length) : id;
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(group_id) || /^\d{5,12}$/.test(group_id)) {
      setNotice("请填写群 OpenID 或所选实例的完整会话 ID，不能使用数字群号。");
      return;
    }
    try {
      await save({ ...draft, group_id });
      if (draft.action === "register") {
        setFilter(draft.platform);
        setQuery(group_id);
      }
      setDraft(undefined);
    } catch {
      setNotice("保存失败，请检查机器人连接、群名单和插件开关后重试。");
    }
  }
  return (
    <div className="grid min-w-0 gap-5">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {summary.map(({ title, value, icon: Icon, partial }) => (
          <div
            key={title}
            className="rounded-2xl border border-solid border-border bg-card p-4 shadow-sm"
          >
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <span className="rounded-lg bg-primary-soft p-1.5 text-primary-ink">
                <Icon size={17} />
              </span>
              {title}
            </div>
            <div className="mt-2 text-3xl font-semibold tabular-nums">
              {!data || value == null || (partial && !value) ? "—" : partial ? "≥ " + value : value}
            </div>
          </div>
        ))}
      </div>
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
      <div className="grid items-center gap-3 sm:grid-cols-[1fr_minmax(10rem,15rem)_auto]">
        <div className="relative">
          <IconSearch size={17} className="absolute left-3 top-3 text-muted-foreground" />
          <Input
            aria-label="搜索群聊"
            placeholder="搜索群名、群标识或机器人实例"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="pl-10"
          />
        </div>
        <NativeSelect
          aria-label="筛选机器人实例"
          value={selected}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="">全部机器人实例</option>
          {instances.map((pid) => (
            <option key={pid} value={pid}>
              {pid}
            </option>
          ))}
        </NativeSelect>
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
      {data?.warnings.map((warning) => (
        <div role="status" key={warning} className="text-sm text-destructive">
          {warning}
        </div>
      ))}
      <section
        className="min-w-0 overflow-hidden rounded-2xl border border-solid border-border bg-card text-sm"
        aria-label="群聊列表"
        aria-busy={loading}
      >
        <div className={"hidden bg-muted px-5 py-3 text-muted-foreground " + columns}>
          {["群聊与实例", "消息来源", "消息接收与权限", "今日缓存", "自动分析", "操作"].map(
            (label) => (
              <span key={label}>{label}</span>
            ),
          )}
        </div>
        {loading ? (
          <div role="status" className="p-8 text-center">
            正在读取群聊和缓存…
          </div>
        ) : data && !displayed.length ? (
          <div className="p-8 text-center text-muted-foreground">
            {rows.length
              ? "没有匹配的群聊，请调整筛选条件。"
              : incomplete
                ? "部分群列表未能读取，请检查上方提示后刷新。"
                : "暂未发现群聊。请确认插件已在目标群启用。Telegram 和 Satori 需要先成功缓存群消息。"}
          </div>
        ) : null}
        {!loading &&
          displayed.map((row) => {
            const key = sessionKey(row);
            const result = checks[key];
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
              <article
                key={key}
                className={
                  "grid grid-cols-2 items-start gap-4 border-0 border-t border-solid border-border px-5 py-4 first:border-t-0 " +
                  columns
                }
              >
                <div className="col-span-2 flex min-w-0 gap-2 lg:col-span-1">
                  <PlatformIcon platform={row.platform_type} className="mt-0.5 size-7" />
                  <div className="min-w-0 space-y-1">
                    <div className="break-all font-semibold">
                      {name === row.group_id ? "未获取群名" : name}
                    </div>
                    <div className="break-all font-mono text-xs text-muted-foreground">
                      {row.group_id}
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
                  {row.allowed && sources.has(row.platform_type) ? (
                    <>
                      <div
                        role="status"
                        className={
                          hint &&
                          typeof result === "object" &&
                          ["denied", "not_member", "auth_failed", "not_found"].includes(
                            result.setting,
                          )
                            ? "text-destructive"
                            : ""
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
                      {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
                      <button
                        type="button"
                        disabled={result === "pending"}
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
                  {usesCache(row.platform_type) ? (
                    <>
                      <strong className="tabular-nums">
                        {row.today === null ? "—" : row.today > 200 ? "200+" : row.today}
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
                    {!row.allowed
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
                    disabled={!row.allowed}
                    onClick={() => onAnalyze({ ...id, group_name: name })}
                  >
                    发起分析
                  </Button>
                  {row.manual && (
                    <Button
                      variant="ghost"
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
      <p className="text-xs leading-5 text-muted-foreground">
        显示 {displayed.length} / {rows.length} 个会话。仅统计本地缓存，超过 200 条显示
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
