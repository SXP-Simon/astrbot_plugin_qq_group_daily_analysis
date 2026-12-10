import { useEffect, useState, type ComponentProps } from "react";
import { IconLoader2 } from "@tabler/icons-react";
import { cn } from "@/shared/lib/cn";

/** 在原文字行内预留数值空间，加载期间不把未知值表达为零或缺失记录。 */
export function InlineSkeleton({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      data-slot="inline-skeleton"
      className={cn(
        "inline-block h-[0.8em] w-[4ch] max-w-full rounded bg-muted align-baseline motion-safe:animate-pulse",
        className,
      )}
    />
  );
}

/** 在请求所属区域显示加载反馈；骨架只占位，不冒充真实数据。 */
export function LoadingState({
  children,
  className,
  skeleton = false,
  overlay = false,
  slowAfterMs,
  slowMessage = "加载时间较长，仍在等待结果…",
  ...props
}: {
  skeleton?: boolean;
  overlay?: boolean;
  slowAfterMs?: number;
  slowMessage?: string;
} & ComponentProps<"div">) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    if (slowAfterMs === undefined) return;
    // 只更新提示，不结束请求；所属预览卸载时清理计时器。
    const timer = setTimeout(() => setSlow(true), slowAfterMs);
    return () => clearTimeout(timer);
  }, [slowAfterMs]);
  return (
    <div
      {...props}
      role="status"
      aria-live="polite"
      className={cn(
        "grid gap-4 text-sm text-muted-foreground",
        className,
        overlay && "loading-refresh",
      )}
    >
      <div className="flex items-center gap-2">
        <IconLoader2
          aria-hidden="true"
          data-slot="loading-spinner"
          className="size-4 shrink-0 animate-spin text-primary-ink motion-reduce:animate-none"
        />
        <span>{slow ? slowMessage : children}</span>
      </div>
      {skeleton && <LoadingSkeleton />}
    </div>
  );
}

/** 在表格内部或详情区域保持占位，避免表头随着加载提示上下移动。 */
export function LoadingSkeleton({
  variant = "text",
  className,
}: {
  variant?: "text" | "list" | "table" | "cards" | "chart";
  className?: string;
}) {
  if (variant !== "text") {
    return (
      <div
        aria-hidden="true"
        className={cn(
          "loading-placeholder motion-safe:animate-pulse",
          variant === "cards" ? "flex gap-3 overflow-hidden" : "grid gap-3",
          className,
        )}
      >
        {Array.from({ length: variant === "chart" ? 1 : 3 }, (_, index) => (
          <div
            key={index}
            className={cn(
              "rounded-xl bg-muted/50 p-4",
              variant === "cards"
                ? "h-40 w-64 shrink-0"
                : variant === "chart"
                  ? "h-[230px]"
                  : variant === "list"
                    ? "flex min-h-28 items-center gap-4"
                    : "grid h-20 grid-cols-4 items-center gap-4",
            )}
          >
            {variant === "list" && <div className="size-12 shrink-0 rounded-xl bg-muted" />}
            <div className="grid flex-1 gap-3">
              <div className="h-4 w-2/3 rounded bg-muted" />
              <div className="h-3 w-4/5 rounded bg-muted" />
            </div>
            {variant === "table" &&
              Array.from({ length: 3 }, (_, column) => (
                <div key={column} className="h-4 rounded bg-muted" />
              ))}
          </div>
        ))}
      </div>
    );
  }
  return (
    <div aria-hidden="true" className={cn("grid gap-3 py-2 motion-safe:animate-pulse", className)}>
      <div className="h-4 w-2/3 rounded-md bg-muted" />
      <div className="h-4 w-full rounded-md bg-muted" />
      <div className="h-4 w-4/5 rounded-md bg-muted" />
    </div>
  );
}
