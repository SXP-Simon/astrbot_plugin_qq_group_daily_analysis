import { useEffect, useRef, useState } from "react";
import {
  fetchDirectory,
  updateDirectory,
  type Directory,
  type Command,
} from "@/entities/group/api/groupDirectoryApi";

type Check =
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

export function useGroupDirectory(active: boolean, revision: number, analyzed?: number) {
  const [data, setData] = useState<Directory>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [saving, setSaving] = useState(false);
  const [checks, setChecks] = useState<Record<string, Check>>({});
  const generation = useRef<AbortSignal | null>(null);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const token = controller.signal;
    generation.current = token;
    setLoading(true);
    setError("");
    setChecks({});
    void fetchDirectory()
      .then((next) => {
        if (token && !token.aborted) setData(next);
      })
      .catch(() => {
        if (token && !token.aborted) {
          setData(undefined);
          setError("群聊目录读取失败，请检查平台连接后刷新。");
        }
      })
      .finally(() => {
        if (token && !token.aborted) setLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [active, revision, reload]);

  async function check(command: Command) {
    const token = generation.current;
    const key = sessionKey(command);
    setChecks((prev) => ({ ...prev, [key]: "pending" }));
    const result = await updateDirectory(command).catch((error: unknown): Check => {
      const message = error instanceof Error ? error.message : "";
      if (/429|频繁/.test(message)) return "limited";
      if (/403|未获分析授权/.test(message)) return "blocked";
      if (/尚未登记|不在群列表|实例已断开/.test(message)) return "missing";
      return "failed";
    });
    if (token && !token.aborted) setChecks((prev) => ({ ...prev, [key]: result ?? "failed" }));
  }

  async function save(command: Command) {
    setSaving(true);
    try {
      await updateDirectory(command);
      setReload((n) => n + 1);
    } finally {
      setSaving(false);
    }
  }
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
  const keyword = query.trim().toLowerCase();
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
        ].some((value) => value.toLowerCase().includes(keyword))
      );
    })
    .sort((a, b) => (b.last_at ?? 0) - (a.last_at ?? 0));
  const local = rows.filter((row) => row.discovered && row.allowed && usesCache(row.platform_type));
  const incomplete = Boolean(data?.failed_platforms?.length);
  const summary = [
    {
      title: "已发现群聊",
      value: rows.filter((row) => row.discovered).length,
      icon: "discovered" as const,
      partial: incomplete,
    },
    {
      title: "今日有缓存的群",
      value: local.length ? local.filter((row) => Number(row.today) > 0).length : undefined,
      icon: "cached" as const,
      partial: incomplete || local.some((row) => row.today === null),
    },
    {
      title: "已启用自动分析",
      value: rows.filter((row) => row.auto).length,
      icon: "automatic" as const,
      partial: incomplete || rows.some((row) => row.auto === null),
    },
    { title: "今日分析群数", value: analyzed, icon: "analyzed" as const },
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
  return {
    data,
    loading,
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
  };
}
