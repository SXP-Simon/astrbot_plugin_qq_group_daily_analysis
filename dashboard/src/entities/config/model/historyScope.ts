import type { components } from "@/shared/api/generated/schema";

export type HistoryBook = components["schemas"]["GroupBook"];

export const historyModes = {
  allowed: { label: "只保存允许分析的群", key: "" },
  all: { label: "保存所有群", key: "" },
  extra: { label: "允许分析的群和额外指定的群", key: "history_extra_groups" },
  whitelist: { label: "只保存指定的群", key: "history_only_groups" },
  blacklist: { label: "保存除指定群以外的群", key: "history_excluded_groups" },
  none: { label: "不保存任何群", key: "" },
} as const;

export type HistoryMode = keyof typeof historyModes;

export function historyMode(value: unknown): HistoryMode {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(historyModes, value)
    ? (value as HistoryMode)
    : "allowed";
}

export function historyScope(basic: Record<string, unknown> = {}, book?: HistoryBook) {
  const mode = historyMode(basic.history_save_mode);
  const { key, label } = historyModes[mode];
  const raw = key && basic[key];
  const groups = Array.isArray(raw)
    ? [
        ...new Set(
          raw
            .map(String)
            .map((s) => s.trim())
            .filter(Boolean),
        ),
      ].sort()
    : [];
  const sources: string[] = [];
  const members = new Set<string>();
  if (key) {
    for (const profile of book?.profiles ?? []) {
      if (!profile.enabled || !profile.include?.includes(key)) continue;
      for (const id of profile.scopes) {
        const scope = book?.scopes?.[id];
        if (!scope?.enabled || !scope.members.length) continue;
        for (const sid of scope.members) members.add(sid);
        if (!sources.includes(profile.name)) sources.push(profile.name);
      }
    }
  }
  const merged = new Set([...groups, ...members]);
  return { mode, groups: [...merged].sort(), label, key, sources, profileCount: members.size };
}

export function savesMessages(mode: HistoryMode, allowed: boolean, listed: boolean) {
  switch (mode) {
    case "allowed":
      return allowed;
    case "extra":
      return allowed || listed;
    case "whitelist":
      return listed;
    case "blacklist":
      return !listed;
    case "all":
      return true;
    case "none":
      return false;
  }
}
