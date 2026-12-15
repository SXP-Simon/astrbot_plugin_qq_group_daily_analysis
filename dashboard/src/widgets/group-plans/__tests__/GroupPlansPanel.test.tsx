import { expect, it, vi } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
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
  fireEvent.click(screen.getByText("参与和分析方式"));
  fireEvent.click(screen.getByText("增量与发群"));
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
  expect(screen.getByRole("region", { name: "本群已保存的常规设置" })).toHaveTextContent(
    /21:30.*技术日报/,
  );
  fireEvent.click(screen.getByText("报告时间"));
  const time = screen.getByLabelText("自定义报告时间");
  expect(time).toHaveAccessibleDescription(/21:30.*技术日报/);
  fireEvent.click(screen.getByRole("button", { name: "不定时" }));
  expect(time).toHaveAccessibleDescription(/只停定时报告/);
  fireEvent.click(screen.getByText("参与和分析方式"));
  fireEvent.change(screen.getByRole("combobox", { name: "共享计划" }), { target: { value: "" } });
  expect(screen.getByRole("combobox", { name: "分析方式" })).toHaveDisplayValue("跟随插件默认");
});

function loadBook() {
  const reply = groupPlansMock({ action: "load" });
  if (!("data" in reply)) throw new Error(reply.message);
  return reply.data.state.book;
}
it("从 LLM 设置进入，编辑多个组并保存顺序及独立开关", async () => {
  const original = loadBook();
  try {
    render(
      <GroupPlansPanel
        category="llm"
        lists={{}}
        dirty={false}
        providers={[{ id: "openai", name: "模型甲" }]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "管理配置组" }));
    const model = await screen.findByRole("combobox", { name: "金句模型" });
    expect(model).toHaveValue("id:deepseek-chat");
    fireEvent.change(model, { target: { value: "id:openai" } });
    fireEvent.click(screen.getByText("名称与范围"));
    fireEvent.click(screen.getByRole("button", { name: "降低优先级" }));
    fireEvent.click(screen.getByRole("switch", { name: "启用测试群晚报" }));
    fireEvent.click(screen.getByRole("button", { name: "预览与调试" }));
    expect(screen.getByText(/预览只使用已保存/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "配置组" }));
    fireEvent.click(screen.getByRole("button", { name: "保存配置组" }));
    await screen.findByText("确认保存影响");
    expect(screen.getByText(/无 → 23:00/)).toBeVisible();
    expect(loadBook()?.profiles?.[2].enabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "返回修改" }));
    expect(await screen.findByRole("switch", { name: "启用测试群晚报" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "保存配置组" }));
    fireEvent.click(await screen.findByRole("button", { name: "确认并保存" }));
    await screen.findByText(/已独立保存/);
    const profiles = loadBook()?.profiles;
    expect(profiles?.map((p) => p.id)).toEqual(["topics", "quotes", "evening"]);
    expect(profiles?.[1].options?.golden_quote_provider_id).toBe("openai");
    expect(profiles?.every((p) => p.enabled)).toBe(true);
  } finally {
    groupPlansMock({ action: "save", book: original });
  }
});

it("同群同刻预览仅列出一次，分别显示两个模块的模型和来源", () => {
  const reply = groupPlansMock({ action: "preview", at: "2030-10-12T21:30", kind: "regular" });
  if (!("data" in reply)) throw new Error(reply.message);
  const rows = reply.data.rows.filter((r) => r.effective.due && r.effective.profiles?.length);
  expect(rows).toHaveLength(1);
  expect(rows?.[0].effective.options).toMatchObject({
    golden_quote_provider_id: "deepseek-chat",
    topic_provider_id: "openai",
  });
  expect(rows?.[0].effective.sources).toMatchObject({
    golden_quote_provider_id: "金句日报",
    topic_provider_id: "话题日报",
  });
});

it("克隆默认停用，按范围筛选后仅批量修改匹配项", async () => {
  render(<GroupPlansPanel category="basic" lists={{}} dirty={false} />);
  fireEvent.click(screen.getByRole("button", { name: "管理配置组" }));
  fireEvent.click(await screen.findByText("名称与范围"));
  fireEvent.click(await screen.findByRole("button", { name: "复制配置组" }));
  expect(screen.getByLabelText("配置组名称")).toHaveValue("金句日报 副本");
  expect(screen.getByLabelText("启用金句日报 副本")).not.toBeChecked();
  fireEvent.click(screen.getByText("搜索与批量操作"));
  fireEvent.change(screen.getByLabelText("搜索配置组"), { target: { value: "开发交流群" } });
  fireEvent.click(screen.getByRole("button", { name: "启用匹配项" }));
  expect(screen.getByLabelText("启用金句日报 副本")).toBeChecked();
  fireEvent.change(screen.getByLabelText("搜索配置组"), { target: { value: "" } });
  expect(screen.getByLabelText("启用测试群晚报")).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "预览保存影响" }));
  expect(await screen.findByText(/该时刻有 1 个群/)).toBeVisible();
  expect(loadBook()?.profiles).toHaveLength(3);
});

it("演示按优先级列出模板冲突，单群参数不被批量换计划清空", () => {
  const book = structuredClone(loadBook())!;
  const reply = groupPlansMock({
    action: "preview",
    at: "2030-10-12T21:30",
    kind: "regular",
    book,
  });
  if (!("data" in reply)) throw new Error(reply.message);
  const row = reply.data.rows.find((r) => r.effective.profiles?.length === 2)!;
  expect(row.effective.conflicts?.report_template).toEqual(["话题日报"]);
  expect(row.effective.options?.report_template).toEqual("HatsuneMiku");
  const sid = row.sid;
  const next = bindRange(
    {
      scopes: {},
      plans: {},
      bindings: { [sid]: { plan: "", rule: inherit, options: row.effective.options } },
    },
    [sid],
    "tech",
  );
  expect(next.bindings[sid].options?.report_template).toBe("HatsuneMiku");
});

it("基础设置复用当前组的已有范围，各保存模式单独勾选", async () => {
  render(
    <GroupPlansPanel
      category="basic"
      lists={{}}
      dirty={false}
      config={{ basic: { history_save_mode: "blacklist" } }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "管理配置组" }));
  expect(await screen.findByText(/沿用 开发交流群 · 共 1 个群/)).toBeVisible();
  fireEvent.click(screen.getByRole("checkbox", { name: "将所选群加入不保存名单" }));
  fireEvent.click(screen.getByRole("button", { name: "预览保存影响" }));
  expect(apiPost).toHaveBeenLastCalledWith(
    "config/group-plans",
    expect.objectContaining({
      book: expect.objectContaining({
        profiles: expect.arrayContaining([
          expect.objectContaining({
            scopes: ["dev"],
            include: ["history_excluded_groups"],
          }),
        ]),
      }),
    }),
  );
  await screen.findByText(/该时刻/);
});

it("升级指引可直达单群设置，点选时间后预览草稿，不改共享计划", async () => {
  const original = loadBook();
  render(<GroupPlansPanel lists={{}} dirty={false} />);
  fireEvent.click(screen.getByRole("button", { name: "从这里开始" }));
  expect(await screen.findByText(/无需重新建组/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: /只改一个群/ }));
  const label = await screen.findByText("报告时间");
  expect(label.closest("details")).not.toHaveAttribute("open");
  fireEvent.click(label);
  fireEvent.click(screen.getByRole("button", { name: "09:00" }));
  fireEvent.change(screen.getByLabelText("自定义报告时间"), { target: { value: "20:15" } });
  fireEvent.click(screen.getByRole("button", { name: "添加时间" }));
  fireEvent.click(screen.getByRole("button", { name: "使用指引" }));
  fireEvent.click(screen.getByRole("button", { name: "返回编辑" }));
  expect(screen.getByRole("button", { name: "移除 20:15" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "预览保存影响" }));
  expect(apiPost).toHaveBeenLastCalledWith(
    "config/group-plans",
    expect.objectContaining({
      action: "preview",
      book: expect.objectContaining({
        plans: original?.plans,
        bindings: expect.objectContaining({
          [Object.keys(original?.bindings ?? {})[0]]: expect.objectContaining({
            rule: expect.objectContaining({ times: ["09:00", "20:15"] }),
          }),
        }),
      }),
    }),
  );
  await screen.findByText(/该时刻/);
  expect(loadBook()).toEqual(original);
  fireEvent.click(screen.getByRole("button", { name: "移除 20:15" }));
  fireEvent.click(screen.getByRole("button", { name: "跟随共享计划" }));
  expect(screen.queryByRole("button", { name: "移除 09:00" })).toBeNull();
});

it("没有保存范围时引导创建，打开指引和选项不提交", async () => {
  const original = loadBook();
  try {
    groupPlansMock({ action: "save", book: { scopes: {}, bindings: {}, plans: {}, profiles: [] } });
    render(<GroupPlansPanel lists={{}} dirty={false} />);
    fireEvent.click(screen.getByRole("button", { name: "管理配置组" }));
    fireEvent.click(await screen.findByRole("button", { name: "创建群聊范围" }));
    expect(await screen.findByRole("button", { name: "保存范围" })).toBeDisabled();
    expect(loadBook()?.profiles).toEqual([]);
  } finally {
    groupPlansMock({ action: "save", book: original });
  }
});

it("展开已有组后新建配置组，只显示新组的名称和范围", async () => {
  const original = loadBook();
  render(<GroupPlansPanel category="auto_analysis" lists={{}} dirty={false} />);
  fireEvent.click(screen.getByRole("button", { name: "管理配置组" }));
  fireEvent.click(await screen.findByText("名称与范围"));
  fireEvent.click(screen.getByRole("button", { name: "新建配置组" }));
  const name = screen.getByLabelText("配置组名称");
  expect(name).toBeVisible();
  fireEvent.change(name, { target: { value: "周末日报" } });
  expect(screen.getByLabelText("配置组名称")).toHaveValue("周末日报");
  expect(loadBook()).toEqual(original);
});

it("分类全部可见，切组保留当前分类，按每组草稿更新已设项数", async () => {
  render(<GroupPlansPanel category="basic" lists={{}} dirty={false} />);
  fireEvent.click(screen.getByRole("button", { name: "管理配置组" }));
  const nav = within(await screen.findByRole("navigation", { name: "设置分类" }));
  const category = (name: string) => nav.getByRole("button", { name });
  expect(nav.getAllByRole("button")).toHaveLength(11);
  expect(category("定时分析")).toHaveAccessibleDescription("已设 2 项");
  expect(category("基础设置")).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(screen.getByLabelText("将所选群加入基础权限名单"));
  expect(category("基础设置")).toHaveTextContent("1 项");
  fireEvent.click(category("LLM 设置"));
  expect(category("LLM 设置")).toHaveTextContent("1 项");
  fireEvent.change(screen.getByLabelText("金句模型"), { target: { value: "" } });
  expect(category("LLM 设置")).toHaveAccessibleDescription("全部继承");
  fireEvent.click(screen.getByRole("button", { name: /话题日报/ }));
  expect(category("LLM 设置")).toHaveAttribute("aria-pressed", "true");
  expect(category("LLM 设置")).toHaveTextContent("1 项");
  expect(screen.getByLabelText("话题模型")).toHaveValue("id:openai");
  fireEvent.click(screen.getByRole("button", { name: /金句日报/ }));
  expect(screen.getByLabelText("金句模型")).toHaveValue("");
  fireEvent.click(category("基础设置"));
  expect(screen.getByLabelText("将所选群加入基础权限名单")).toBeChecked();
});

it("单群额外设置平铺分类，定时分析沿用独立规则编辑区", async () => {
  render(<GroupPlansPanel lists={{}} dirty={false} />);
  fireEvent.click(screen.getByRole("button", { name: "管理计划" }));
  fireEvent.click(await screen.findByRole("button", { name: "单群设置" }));
  fireEvent.click(await screen.findByText("分析与报告设置"));
  const nav = within(await screen.findByRole("navigation", { name: "设置分类" }));
  expect(nav.getAllByRole("button")).toHaveLength(10);
  expect(nav.queryByRole("button", { name: "定时分析" })).toBeNull();
  fireEvent.click(nav.getByRole("button", { name: "LLM 设置" }));
  expect(screen.getByLabelText("金句模型")).toBeVisible();
});
