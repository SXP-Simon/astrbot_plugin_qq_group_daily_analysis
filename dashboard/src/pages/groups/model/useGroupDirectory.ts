import { useEffect, useRef, useState } from "react";
import { fetchMetricsSummary } from "@/entities/metric/api/metricApi";
import {
  fetchDirectory,
  fetchHistory,
  updateDirectory,
  type Directory,
  type Command,
} from "@/entities/group/api/groupDirectoryApi";

import {
  cacheFailed,
  initialSize,
  needsAttention,
  platforms,
  sessionKey,
  sizeKey,
  statusOf,
  usesCache,
  type Check,
} from "./directoryList";

export function useGroupDirectory(active: boolean, revision: number) {
  const [complete, setComplete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retryKeys, setRetryKeys] = useState<Set<string>>(new Set());
  const loadedToken = useRef<AbortSignal | null>(null);
  const [data, setData] = useState<Directory>();
  const [loading, setLoading] = useState(active);
  const [analyzed, setAnalyzed] = useState<number | null>();
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [saving, setSaving] = useState(false);
  const [checks, setChecks] = useState<Record<string, Check>>({});
  const [retrying, setRetrying] = useState("");
  const [checkedAt, setCheckedAt] = useState<Record<string, number>>({});
  const generation = useRef<AbortSignal | null>(null);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const token = controller.signal;
    generation.current = token;
    setLoading(true);
    setError("");
    setBusy(false);
    setComplete(false);
    setRetrying("");
    setRetryKeys(new Set());
    void fetchDirectory()
      .then((next) => {
        if (!token.aborted) {
          const allowed = new Set(next.groups.filter((row) => row.allowed).map(sessionKey));
          setChecks((prev) =>
            Object.fromEntries(
              Object.entries(prev).filter(
                ([k, result]) => allowed.has(k) && typeof result === "object",
              ),
            ),
          );
          loadedToken.current = token;
          setData(next);
        }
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

  // 总览隐藏后会取消自己的请求，直接进入群聊管理也需要独立加载今日分析群数。
  useEffect(() => {
    if (!active) return;
    let current = true;
    void fetchMetricsSummary()
      .then((metrics) => {
        if (current) setAnalyzed(metrics.today_active_groups);
      })
      .catch(() => {
        if (current) setAnalyzed(null);
      });
    return () => {
      current = false;
    };
  }, [active, revision]);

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
    if (token && !token.aborted) {
      setChecks((prev) => ({ ...prev, [key]: result ?? "failed" }));
      setCheckedAt((prev) => ({ ...prev, [key]: Date.now() }));
    }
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
  const [query, changeQuery] = useState("");
  const [filter, changeFilter] = useState("");
  const [kind, changeKind] = useState("");
  const [status, changeStatus] = useState("");
  const [autoFilter, changeAuto] = useState("");
  const [sort, changeSort] = useState("");
  const [pageSize, setPageSize] = useState(initialSize);
  const [requested, setPage] = useState(1);
  const [draft, setDraft] = useState<Command>();
  const [notice, setNotice] = useState("");
  const anchor = useRef<HTMLDivElement>(null);
  function goPage(next: number, size = pageSize) {
    if (size !== pageSize) {
      setPageSize(size);
      try {
        localStorage.setItem(sizeKey, String(size));
      } catch {
        /* 当前页面仍使用所选条数。 */
      }
    }
    setPage(next);
    anchor.current?.scrollIntoView?.({ block: "start" });
  }
  function reset(state = "") {
    changeQuery("");
    changeFilter("");
    changeKind("");
    changeAuto("");
    changeStatus(state);
    changeSort("");
    setPage(1);
  }
  const rows = data?.groups ?? [];

  const platformNames = Array.from(
    new Set(rows.map((row) => platforms[row.platform_type] ?? row.platform_type)),
  );
  const selectedKind = platformNames.includes(kind) ? kind : "";
  const instances = Array.from(
    new Set([
      ...rows
        .filter(
          (row) =>
            !selectedKind || selectedKind === (platforms[row.platform_type] ?? row.platform_type),
        )
        .map((row) => row.platform),
      ...(!selectedKind || selectedKind === platforms.qq_official
        ? (data?.qq_platforms ?? [])
        : []),
    ]),
  );
  const selected = instances.includes(filter) ? filter : "";
  const showQQ =
    !!data?.qq_platforms.length &&
    (!selected || data.qq_platforms.includes(selected)) &&
    (!selectedKind || selectedKind === platforms.qq_official);
  const selectedType = rows.find((row) => row.platform === selected)?.platform_type;
  const keyword = query.trim().toLowerCase();
  const entries = rows.map((row) => {
    const result = checks[sessionKey(row)];
    const state = statusOf(row, result);
    const name =
      typeof result === "object" && result.group_name !== row.group_id
        ? result.group_name
        : row.group_name;
    return { row, state, name, attention: needsAttention(row, state) };
  });
  const matched = entries
    .filter(
      ({ row, state, name, attention }) =>
        (!selected || selected === row.platform) &&
        (!selectedKind || selectedKind === (platforms[row.platform_type] ?? row.platform_type)) &&
        (!status ||
          (status === "需关注"
            ? attention
            : status === "缓存异常"
              ? cacheFailed(row) || retryKeys.has(sessionKey(row))
              : state === status)) &&
        (!autoFilter ||
          (autoFilter === "已启用"
            ? row.auto === true
            : autoFilter === "未启用"
              ? row.auto === false
              : row.auto === null)) &&
        [row.group_id, row.group_name, row.platform, name].some((value) =>
          value.toLowerCase().includes(keyword),
        ),
    )
    .sort((a, b) => {
      if (sort === "最近缓存") return (b.row.last_at ?? 0) - (a.row.last_at ?? 0);
      if (sort === "群名") return a.name.localeCompare(b.name, "zh-CN", { numeric: true });
      if (sort === "需关注优先") return Number(b.attention) - Number(a.attention);
      if (sort === "自动分析优先") return Number(!!b.row.auto) - Number(!!a.row.auto);
      return 0;
    });
  const total = matched.length;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const page = Math.min(requested, pages);
  const offset = (page - 1) * pageSize;
  const displayed = matched.slice(offset, offset + pageSize).map((entry) => entry.row);
  const local = rows.filter((row) => row.discovered && row.allowed && usesCache(row.platform_type));
  const pending = local.filter((row) => row.history_status === "pending");
  const failures = local.filter(cacheFailed);
  const attention = entries.filter((item) => item.attention).length;
  const restricted = entries.filter((item) => item.state === "权限受限").length;
  const failedChecks = entries.filter((item) => item.state === "检测失败").length;
  const groupedIssues = new Map<string, { title: string; hint: string; ids: string[] }>();
  for (const issue of data?.issues ?? []) {
    const title = issue.code === "timeout" ? "群列表读取超时" : "群列表读取失败";
    const key = title + issue.hint;
    const group = groupedIssues.get(key) ?? { title, hint: issue.hint, ids: [] };
    group.ids.push(issue.platform);
    groupedIssues.set(key, group);
  }
  const incomplete = Boolean(data?.failed_platforms?.length);
  useEffect(() => {
    if (data && requested > pages) setPage(pages);
  }, [data, requested, pages]);

  // 只调度一个四项批次。翻页后保留已返回的结果，下一批优先查询当前页。
  const visiblePending = displayed.filter((row) => row.history_status === "pending");
  const batch = (
    retryKeys.size
      ? pending.filter((row) => retryKeys.has(sessionKey(row)))
      : visiblePending.length
        ? visiblePending
        : complete
          ? pending
          : []
  ).slice(0, 4);

  useEffect(() => {
    const token = generation.current;
    if (
      !active ||
      !token ||
      loadedToken.current !== token ||
      token.aborted ||
      loading ||
      busy ||
      !batch.length
    )
      return;
    const targets = batch.map(({ platform, group_id }) => ({ platform, group_id }));
    const keys = new Set(targets.map(sessionKey));
    setBusy(true);
    void fetchHistory(targets)
      .catch(() => [])
      .then((results) => {
        if (token.aborted) return;
        const summary = new Map(results.map((row) => [sessionKey(row), row]));
        setRetryKeys((prev) => new Set([...prev].filter((key) => !keys.has(key))));
        setData(
          (prev) =>
            prev && {
              ...prev,
              groups: prev.groups.map((row) => {
                const key = sessionKey(row);
                if (!keys.has(key) || row.history_status !== "pending") return row;
                const stats = summary.get(key);
                return stats?.history_status && stats.history_status !== "pending"
                  ? { ...row, ...stats }
                  : { ...row, history_status: "failed" as const };
              }),
            },
        );
      })
      .finally(() => {
        if (!token.aborted) setBusy(false);
      });
  }, [batch, active, busy, loading]);
  useEffect(() => {
    if (!pending.length) setComplete(false);
  }, [pending.length]);
  function retryHistory() {
    setComplete(false);
    setRetryKeys(new Set(failures.map(sessionKey)));
    setData(
      (prev) =>
        prev && {
          ...prev,
          groups: prev.groups.map((row) =>
            cacheFailed(row) ? { ...row, history_status: "pending" as const } : row,
          ),
        },
    );
  }
  async function retryInstance(pid: string) {
    const token = generation.current;
    setRetrying(pid);
    setError("");
    try {
      const next = await fetchDirectory(pid);
      if (!token || token.aborted) return;
      setData(
        (prev) =>
          prev && {
            ...prev,
            groups: [
              ...prev.groups.filter((r) => r.platform !== pid),
              ...next.groups.filter((r) => r.platform === pid),
            ],
            failed_platforms: [
              ...(prev.failed_platforms ?? []).filter((p) => p !== pid),
              ...(next.failed_platforms ?? []),
            ],
            issues: [
              ...(prev.issues ?? []).filter((v) => v.platform !== pid),
              ...(next.issues ?? []),
            ],
            warnings: Array.from(new Set([...prev.warnings, ...next.warnings])),
          },
      );
    } catch {
      if (token && !token.aborted) setError("实例重试失败，请检查连接后刷新目录。");
    } finally {
      if (token && !token.aborted) setRetrying("");
    }
  }
  const initialLoading = loading && !data;
  const summary = [
    {
      title: "已发现群聊",
      value: data && rows.filter((row) => row.discovered).length,
      icon: "discovered" as const,
      partial: incomplete,
      waiting: initialLoading,
    },
    {
      title: "今日有缓存的群",
      value: local.length ? local.filter((row) => Number(row.today) > 0).length : undefined,
      icon: "cached" as const,
      partial: incomplete || local.some((row) => row.today === null),
      waiting:
        initialLoading || ((busy || batch.length > 0) && !local.some((row) => row.today != null)),
    },
    {
      title: "已启用自动分析",
      value: data && rows.filter((row) => row.auto).length,
      icon: "automatic" as const,
      partial: incomplete || rows.some((row) => row.auto === null),
      waiting: initialLoading,
    },
    {
      title: "今日分析群数",
      value: analyzed,
      icon: "analyzed" as const,
      waiting: analyzed === undefined,
    },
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
        reset();
        changeFilter(draft.platform);
        changeQuery(group_id);
      }
      setDraft(undefined);
    } catch {
      setNotice("保存失败，请检查机器人连接、群名单和插件开关后重试。");
    }
  }
  return {
    data,
    loading,
    initialLoading,
    error,
    checks,
    check,
    saving,
    query,
    setQuery: (v: string) => {
      changeQuery(v);
      setPage(1);
    },
    setFilter: (v: string) => {
      changeFilter(v);
      setPage(1);
    },
    setKind: (v: string) => {
      changeKind(v);
      if (v && v !== selectedKind) changeFilter("");
      setPage(1);
    },
    setStatus: (v: string) => {
      changeStatus(v);
      setPage(1);
    },
    setAuto: (v: string) => {
      changeAuto(v);
      setPage(1);
    },
    setSort: (v: string) => {
      changeSort(v);
      setPage(1);
    },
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
    issueGroups: Array.from(groupedIssues.values()),
    retryCount: retryKeys.size,
    attention,
    restricted,
    failedChecks,
    cacheErrors: failures.length,
    retryHistory,
    retryInstance,
    retrying,
    checkedAt,
    remaining: pending.length,
    localCount: local.length,
    complete,
    setComplete,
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
