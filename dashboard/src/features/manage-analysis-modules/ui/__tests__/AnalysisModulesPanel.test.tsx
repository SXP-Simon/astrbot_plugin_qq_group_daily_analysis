import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  fetchAnalysisModules,
  previewAnalysisModule,
  saveAnalysisModules,
} from "@/features/manage-analysis-modules/model/analysisModulesApi";
import { useAnalysisModulesViewModel } from "@/features/manage-analysis-modules/model/useAnalysisModulesViewModel";
import { AnalysisModulesPanel } from "@/features/manage-analysis-modules/ui/AnalysisModulesPanel";

vi.mock("@/features/manage-analysis-modules/model/analysisModulesApi", () => ({
  fetchAnalysisModules: vi.fn(),
  previewAnalysisModule: vi.fn(),
  saveAnalysisModules: vi.fn(),
}));

function Panel() {
  return <AnalysisModulesPanel viewModel={useAnalysisModulesViewModel()} />;
}

beforeEach(() => {
  vi.resetAllMocks();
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
