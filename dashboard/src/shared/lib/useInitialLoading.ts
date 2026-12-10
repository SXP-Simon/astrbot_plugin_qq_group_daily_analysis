import { useEffect, useState } from "react";

/** 区分首次占位与后续刷新，空结果也视为已完成加载，避免重复撑大空态区域。 */
export function useInitialLoading(loading: boolean, hasContent: boolean) {
  const [phase, setPhase] = useState<"idle" | "pending" | "settled">("idle");
  useEffect(() => {
    setPhase((previous) =>
      hasContent || (!loading && previous === "pending")
        ? "settled"
        : loading && previous === "idle"
          ? "pending"
          : previous,
    );
  }, [loading, hasContent]);
  return loading && !hasContent && phase !== "settled";
}
