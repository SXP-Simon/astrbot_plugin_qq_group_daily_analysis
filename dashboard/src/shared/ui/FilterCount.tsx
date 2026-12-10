import { IconFilterCheck } from "@tabler/icons-react";

export function FilterCount({ count }: { count: number }) {
  return (
    <span aria-live="polite" aria-atomic="true" className="contents">
      {count > 0 && (
        <span className="inline-flex w-fit items-center gap-1.5 self-center whitespace-nowrap rounded-lg bg-layout-accent-soft px-2 py-1 text-xs text-layout-accent">
          <IconFilterCheck aria-hidden="true" className="size-3.5" />
          已筛选 {count} 项
        </span>
      )}
    </span>
  );
}
