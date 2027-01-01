import type {
  Command,
  DirectoryRow,
  updateDirectory,
} from "@/entities/group/api/groupDirectoryApi";

export type Check =
  | NonNullable<Awaited<ReturnType<typeof updateDirectory>>>
  | "pending"
  | "failed"
  | "limited"
  | "blocked"
  | "missing";

export function sessionKey(group: Pick<Command, "platform" | "group_id">) {
  return JSON.stringify([group.platform, group.group_id]);
}

export function usesCache(type: string) {
  return ["qq_official", "qq_official_webhook", "telegram", "satori"].includes(type);
}

export function cacheFailed(row: DirectoryRow) {
  return (
    row.history_status === "timeout" ||
    row.history_status === "failed" ||
    row.history_status === "unavailable"
  );
}

export const platforms: Record<string, string> = {
  qq_official: "QQ 官方机器人",
  qq_official_webhook: "QQ 官方机器人",
  onebot: "OneBot",
  aiocqhttp: "OneBot",
  telegram: "Telegram",
  lark: "飞书",
  satori: "Satori",
  discord: "Discord",
  discord_bot: "Discord",
};

export function statusOf(row: DirectoryRow, result: Check | undefined) {
  if (row.plugin_enabled === false) return "插件已停用";
  if (!row.allowed) return "名单限制";
  if (!result) return "未检测";
  if (typeof result === "string") return result === "pending" ? "检测中" : "检测失败";
  if (
    [
      "denied",
      "not_member",
      "auth_failed",
      "not_found",
      "only_mention",
      "mention_and_context",
      "privacy_on",
    ].includes(result.setting)
  )
    return "权限受限";
  if (["timeout", "rate_limited", "unknown"].includes(result.setting)) return "检测失败";
  if (["history_empty", "unsupported"].includes(result.setting)) return "无法确认";
  return "检测通过";
}

export function needsAttention(row: DirectoryRow, state: string) {
  return cacheFailed(row) || state === "权限受限" || state === "检测失败";
}

export const sizeKey = "daily-analysis.groups.pageSize";
export const pageSizes = [10, 20, 50, 100];
export function initialSize() {
  try {
    const saved = Number(localStorage.getItem(sizeKey));
    if (pageSizes.includes(saved)) return saved;
  } catch {
    /* 宿主可能限制本地存储。 */
  }
  return window.innerWidth < 768 ? 10 : 20;
}
