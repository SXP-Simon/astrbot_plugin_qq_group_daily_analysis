import { useEffect, useState } from "react";
import { apiPost, extractData } from "@/shared/api/bridge";
import type { components } from "@/shared/api/generated/schema";

type Group = Pick<components["schemas"]["GroupPreviewRow"], "name" | "sid">;

export function useGroupListPicker(values: string[]) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  // 打开时才发现群聊，避免读取配置就向机器人查询群名。
  useEffect(() => {
    if (!open || status !== "loading") return;
    let active = true;
    async function load() {
      try {
        const data = extractData<components["schemas"]["GroupPlanResponse"]>(
          await apiPost("config/group-plans", { action: "load" }),
        );
        if (!active) return;
        if (!data) return setStatus("error");
        setGroups(data.rows.filter((row) => row.online).map(({ sid, name }) => ({ sid, name })));
        setStatus("ready");
      } catch {
        if (active) setStatus("error");
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [open, status]);

  const search = query.trim().toLowerCase();
  const existing = new Set(values.map((value) => value.trim()));
  const matches = groups
    .filter(
      ({ name, sid }) => name.toLowerCase().includes(search) || sid.toLowerCase().includes(search),
    )
    .map(({ sid, name }) => {
      const [platform, groupId] = sid.split(":GroupMessage:");
      const added = existing.has(sid) || existing.has(groupId);
      return { sid, name, platform, groupId, added, checked: added || selected.includes(sid) };
    });
  return {
    open,
    query,
    setQuery,
    matches,
    status,
    selected,
    changeOpen(next: boolean) {
      if (next) {
        setQuery("");
        setSelected([]);
        setGroups([]);
        setStatus("loading");
      }
      setOpen(next);
    },
    retry: () => setStatus("loading"),
    toggle(sid: string) {
      setSelected((prev) =>
        prev.includes(sid) ? prev.filter((id) => id !== sid) : [...prev, sid],
      );
    },
  };
}
