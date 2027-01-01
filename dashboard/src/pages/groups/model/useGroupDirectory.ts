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

export function useGroupDirectory(active: boolean, revision: number) {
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
  return { data, loading, error, checks, check, save, saving };
}
