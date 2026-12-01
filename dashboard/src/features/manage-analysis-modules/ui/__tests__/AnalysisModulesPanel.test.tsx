import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  fetchAnalysisModules,
  fetchModuleCatalog,
  renderModulePreview,
  previewAnalysisModule,
  saveAnalysisModules,
} from "@/features/manage-analysis-modules/model/analysisModulesApi";
import { useAnalysisModulesViewModel } from "@/features/manage-analysis-modules/model/useAnalysisModulesViewModel";
import { AnalysisModulesPanel } from "@/features/manage-analysis-modules/ui/AnalysisModulesPanel";

vi.mock("@/features/manage-analysis-modules/model/analysisModulesApi", () => ({
  defaultPresentation: { layout: "table", placement: "before_footer" },
  fetchAnalysisModules: vi.fn(),
  fetchModuleCatalog: vi.fn(),
  renderModulePreview: vi.fn(),
  previewAnalysisModule: vi.fn(),
  saveAnalysisModules: vi.fn(),
}));

vi.mock("@/entities/group/api/groupApi", () => ({
  fetchGroupSessions: vi.fn(async () => [
    { group_id: "12", group_name: "读书会", platform: "robot-a" },
  ]),
}));
vi.mock("@/entities/task/api/taskApi", () => ({
  fetchConnectedPlatforms: vi.fn(async () => []),
}));

function Panel() {
  return <AnalysisModulesPanel viewModel={useAnalysisModulesViewModel()} />;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchModuleCatalog).mockResolvedValue({
    themes: [
      { id: "spring_festival", label: "春节特供", after_topics: true },
      { id: "hack", label: "黑客赛博", after_topics: false },
    ],
  });
  vi.mocked(fetchAnalysisModules).mockResolvedValue({ modules: [], revision: "0" });
  vi.mocked(saveAnalysisModules).mockImplementation(async (next) => ({
    modules: next.modules,
    revision: String(Number(next.revision) + 1),
  }));
});

it("用演示聊天试跑但不保存，再独立保存草稿和启停", async () => {
  vi.mocked(previewAnalysisModule).mockResolvedValue({
    id: "module_example",
    title: "行动事项",
    fields: [{ label: "待确认", value: ["会议地点"] }],
  });
  render(<Panel />);
  fireEvent.click(screen.getByRole("button", { name: "管理模块" }));
  fireEvent.click(await screen.findByRole("button", { name: "从「行动事项」示例开始" }));
  fireEvent.click(screen.getByRole("button", { name: "试跑并预览" }));
  expect(await screen.findByText("会议地点")).toBeVisible();
  expect(previewAnalysisModule).toHaveBeenCalledWith(
    expect.objectContaining({ title: "行动事项", enabled: false }),
    expect.stringContaining("周五"),
  );
  expect(saveAnalysisModules).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "启用模块" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "保存为未启用草稿" }));
  const enable = await screen.findByRole("button", { name: "启用模块" });
  expect(saveAnalysisModules).toHaveBeenLastCalledWith({
    modules: [expect.objectContaining({ enabled: false })],
    revision: "0",
  });
  fireEvent.click(enable);
  const disable = await screen.findByRole("button", { name: "停用模块" });
  expect(saveAnalysisModules).toHaveBeenLastCalledWith({
    modules: [expect.objectContaining({ enabled: true })],
    revision: "1",
  });
  fireEvent.click(disable);
  await waitFor(() => expect(saveAnalysisModules).toHaveBeenCalledTimes(3));
  expect(saveAnalysisModules).toHaveBeenLastCalledWith({
    modules: [expect.objectContaining({ enabled: false })],
    revision: "2",
  });
});

it("重复字段不可保存；收起与版本冲突均保留当前编辑", async () => {
  vi.mocked(saveAnalysisModules).mockRejectedValueOnce(new Error("模块配置已更新，请重新读取"));
  render(<Panel />);
  fireEvent.click(screen.getByRole("button", { name: "管理模块" }));
  fireEvent.click(await screen.findByRole("button", { name: "从「行动事项」示例开始" }));
  const label = screen.getByRole("textbox", { name: "字段 2 名称" });
  fireEvent.change(label, { target: { value: "已约定的待办" } });
  expect(screen.getByRole("button", { name: "保存为未启用草稿" })).toBeDisabled();
  fireEvent.change(label, { target: { value: "编辑后的名称" } });
  fireEvent.click(screen.getByRole("button", { name: "收起模块" }));
  fireEvent.click(screen.getByRole("button", { name: "继续编辑未保存模块" }));
  expect(screen.getByRole("textbox", { name: "字段 2 名称" })).toHaveValue("编辑后的名称");
  fireEvent.click(screen.getByRole("button", { name: "保存为未启用草稿" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("模块配置已更新");
  expect(screen.getByRole("textbox", { name: "字段 2 名称" })).toHaveValue("编辑后的名称");
  fireEvent.click(screen.getByRole("button", { name: "重新读取模块" }));
  expect(screen.getByRole("dialog", { name: "放弃未保存的模块修改？" })).toBeVisible();
});

it("同一份表格样例可换版式和主题，不重复试跑；可指定群再启用", async () => {
  vi.mocked(previewAnalysisModule).mockResolvedValue({
    id: "module_events",
    title: "活动安排",
    fields: [],
    table: { columns: ["时间", "地点", "负责人"], rows: [["周五", "图书馆", "小雨"]] },
  });
  vi.mocked(renderModulePreview).mockResolvedValue({
    html: "<html><head></head><body>真实报告内容</body></html>",
    typst_data_url: null,
    typst_error: "字体未配置",
    placement: "before_footer",
  });
  render(<Panel />);
  fireEvent.click(screen.getByRole("button", { name: "管理模块" }));
  fireEvent.click(await screen.findByRole("button", { name: "从「活动安排」表格开始" }));
  fireEvent.click(screen.getByRole("button", { name: "试跑并预览" }));
  expect(await screen.findByText("图书馆")).toBeVisible();
  fireEvent.change(screen.getByRole("combobox", { name: "栏目位置" }), {
    target: { value: "after_topics" },
  });
  fireEvent.change(screen.getByRole("combobox", { name: "预览主题" }), {
    target: { value: "hack" },
  });
  expect(screen.getByText(/没有「话题后」放置点/)).toBeVisible();
  fireEvent.change(screen.getByRole("combobox", { name: "表格怎么展示" }), {
    target: { value: "cards" },
  });
  fireEvent.click(screen.getByRole("button", { name: "生成 HTML 和 Typst 样张" }));
  expect(await screen.findByTitle("HTML 报告样张")).toHaveAttribute("sandbox", "");
  expect(previewAnalysisModule).toHaveBeenCalledTimes(1);
  expect(renderModulePreview).toHaveBeenCalledWith(
    expect.objectContaining({
      table: expect.objectContaining({ columns: ["时间", "地点", "负责人"] }),
    }),
    "hack",
    { placement: "after_topics", layout: "cards" },
  );
  fireEvent.change(screen.getByRole("combobox", { name: "历史群会话" }), {
    target: { value: "0" },
  });
  fireEvent.click(screen.getByRole("button", { name: "加入群" }));
  fireEvent.click(screen.getByRole("button", { name: "保存为未启用草稿" }));
  fireEvent.click(await screen.findByRole("button", { name: "启用模块" }));
  await waitFor(() =>
    expect(saveAnalysisModules).toHaveBeenLastCalledWith(
      expect.objectContaining({
        modules: [
          expect.objectContaining({
            enabled: true,
            groups: [{ platform: "robot-a", group_id: "12" }],
          }),
        ],
      }),
    ),
  );
});
