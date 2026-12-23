import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import {
  fetchTraceDatabaseStatus,
  maintainTraceDatabase,
} from "@/entities/plugin-data/api/pluginDataApi";
import type {
  TraceDatabaseMaintainRequest,
  TraceDatabaseMaintainResult,
  TraceDatabaseStatus,
} from "@/entities/plugin-data/model/types";
import { formatBytes } from "@/shared/lib/formatters";

export function useTraceDatabaseMaintenance(onChanged?: () => void) {
  const [status, setStatus] = useState<TraceDatabaseStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [runningAction, setRunningAction] = useState<TraceDatabaseMaintainRequest["action"] | null>(
    null,
  );
  const [lastResult, setLastResult] = useState<TraceDatabaseMaintainResult | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const next = await fetchTraceDatabaseStatus();
      setStatus(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "读取数据库状态失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const runMaintenance = useCallback(
    async (request: TraceDatabaseMaintainRequest) => {
      if (runningAction) return null;
      const action = request.action ?? "cleanup";
      setRunningAction(action);
      setError("");
      try {
        const result = await maintainTraceDatabase({ ...request, action });
        setLastResult(result);
        setStatus(result.status);
        onChanged?.();
        const savedText =
          result.reclaimed_bytes > 0
            ? `，已回收 ${formatBytes(result.reclaimed_bytes)}`
            : "，当前空间已较紧凑";
        const label =
          action === "vacuum"
            ? "数据库空间整理完成"
            : action === "slim"
              ? "历史提示词瘦身完成"
              : "数据库清理与回收完成";
        toast.success(`${label}${savedText}`);
        return result;
      } catch (reason) {
        const message = reason instanceof Error ? reason.message : "执行数据库维护失败";
        setError(message);
        toast.error(message);
        return null;
      } finally {
        setRunningAction(null);
      }
    },
    [onChanged, runningAction],
  );

  return {
    status,
    loading,
    error,
    runningAction,
    busy: runningAction !== null,
    lastResult,
    refresh,
    runMaintenance,
  };
}
