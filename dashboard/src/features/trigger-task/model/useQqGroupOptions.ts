import { useEffect, useState } from "react";
import { fetchSeenQqGroups } from "@/entities/group/api/groupApi";
import type { GroupItem } from "@/entities/group/model/types";
import type { ConnectedPlatform } from "@/entities/task/api/taskApi";

export function useQqGroupOptions(open: boolean, platform: string, platforms: ConnectedPlatform[]) {
  const selected =
    platform === "auto" && platforms.length === 1
      ? platforms[0]
      : platforms.find((item) => item.id === platform);
  const instance =
    open && (selected?.type === "qq_official" || selected?.type === "qq_official_webhook")
      ? selected.id
      : "";
  const [result, setResult] = useState<{
    instance: string;
    groups: GroupItem[];
    failed: boolean;
  } | null>(null);
  useEffect(() => {
    setResult(null);
    if (!instance) return;
    let active = true;
    void fetchSeenQqGroups(instance).then(
      (groups) => {
        if (active) setResult({ instance, groups, failed: false });
      },
      () => {
        if (active) setResult({ instance, groups: [], failed: true });
      },
    );
    return () => {
      active = false;
    };
  }, [instance]);
  // 平台切换后，在新请求完成前也不能展示前一个机器人的群。
  const current = result?.instance === instance ? result : null;
  return { instance, groups: current?.groups ?? [], loading: !current, failed: current?.failed };
}
