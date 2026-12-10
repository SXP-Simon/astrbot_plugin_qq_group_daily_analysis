import { renderHook } from "@testing-library/react";
import { expect, it } from "vitest";
import { useInitialLoading } from "@/shared/lib/useInitialLoading";

it("请求返回空结果后，再次刷新也不重放首次加载骨架", () => {
  const hook = renderHook(({ loading }) => useInitialLoading(loading, false), {
    initialProps: { loading: false },
  });
  expect(hook.result.current).toBe(false);
  hook.rerender({ loading: true });
  expect(hook.result.current).toBe(true);
  hook.rerender({ loading: false });
  hook.rerender({ loading: true });
  expect(hook.result.current).toBe(false);
});

it("已有内容时不显示首次骨架，列表随后被清空也不回退", () => {
  const hook = renderHook(({ loading, hasContent }) => useInitialLoading(loading, hasContent), {
    initialProps: { loading: false, hasContent: true },
  });
  hook.rerender({ loading: true, hasContent: false });
  expect(hook.result.current).toBe(false);
});
