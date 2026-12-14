import { expect, it, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { GroupPlansPanel } from "@/widgets/group-plans/ui/GroupPlansPanel";
import { bindRange, inherit, minuteAfter } from "@/widgets/group-plans/model/useGroupPlans";
import { groupPlansMock } from "@/mocks/data/groupPlans";
import { apiPost } from "@/shared/api/bridge";

vi.mock("@/shared/api/bridge", () => ({
  apiPost: vi.fn(async (_path: string, body: Record<string, unknown>) => groupPlansMock(body)),
  extractData: (reply: { data: unknown }) => reply.data,
}));

it("批量绑定只改变选中会话的计划，保留本群清空的时间", () => {
  const rule = { ...inherit, times: [] };
  const bindings = {
    "a:GroupMessage:123": { plan: "a", rule },
    "b:GroupMessage:123": { plan: "a", rule: inherit },
  };
  const next = bindRange({ scopes: {}, plans: {}, bindings }, ["a:GroupMessage:123"], "b");
  expect(next.bindings["a:GroupMessage:123"]).toEqual({ plan: "b", rule });
  expect(next.bindings["b:GroupMessage:123"].plan).toBe("a");
  expect(bindings["a:GroupMessage:123"].plan).toBe("a");
  expect(minuteAfter("2026-12-31T23:45", 30)).toBe("2027-01-01T00:15");
});

it("试跑先预览且默认不发群，修改投递选项使确认失效", async () => {
  render(<GroupPlansPanel lists={{}} dirty={false} />);
  fireEvent.click(screen.getByRole("button", { name: "管理计划" }));
  await screen.findByRole("button", { name: "保存范围" });
  fireEvent.click(screen.getByRole("button", { name: "预览与调试" }));
  fireEvent.change(screen.getByRole("combobox", { name: "操作" }), { target: { value: "trial" } });
  const preview = screen.getByRole("button", { name: "预览命中" });
  expect(preview).toBeDisabled();
  fireEvent.change(screen.getByRole("combobox", { name: "群聊范围" }), {
    target: { value: "test" },
  });
  fireEvent.click(preview);
  expect(await screen.findByRole("button", { name: "仅在 WebUI 试跑" })).toBeVisible();
  expect(apiPost).toHaveBeenLastCalledWith(
    "config/group-plans",
    expect.objectContaining({ action: "preview", scope: "test", send: false }),
  );
  fireEvent.click(screen.getByRole("checkbox", { name: /同时发送/ }));
  expect(screen.queryByRole("button", { name: /试跑并发送|仅在 WebUI 试跑/ })).toBeNull();
});

it("区分共享和单群的继承来源，说明清空时间与仅手动的区别", async () => {
  render(<GroupPlansPanel lists={{}} dirty={false} />);
  fireEvent.click(screen.getByRole("button", { name: "管理计划" }));
  await screen.findByRole("button", { name: "保存范围" });
  fireEvent.click(screen.getByRole("button", { name: "分析计划" }));
  expect(screen.getByRole("combobox", { name: "参与方式" })).toHaveAccessibleDescription(
    /仅手动.*定时报告.*消息量/,
  );
  expect(screen.getByRole("combobox", { name: "增量完成后立即报告" })).toHaveDisplayValue(
    "跟随插件默认",
  );
  fireEvent.change(screen.getByRole("combobox", { name: /批量绑定范围/ }), {
    target: { value: "daily" },
  });
  expect(screen.getByText(/当前已绑定 2 个群，保存后共 3 个群/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "单群设置" }));
  const time = screen.getByRole("textbox", { name: "报告时间" });
  expect(time).toHaveAccessibleDescription(/21:30.*技术日报/);
  fireEvent.click(screen.getByRole("checkbox", { name: "跟随共享计划" }));
  fireEvent.change(time, { target: { value: "" } });
  expect(time).toHaveAccessibleDescription(/留空只停定时报告/);
  fireEvent.change(screen.getByRole("combobox", { name: "共享计划" }), { target: { value: "" } });
  expect(screen.getByRole("combobox", { name: "分析方式" })).toHaveDisplayValue("跟随插件默认");
});
