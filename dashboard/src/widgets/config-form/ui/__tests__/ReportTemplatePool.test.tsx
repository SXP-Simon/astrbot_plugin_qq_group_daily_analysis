import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useReportTemplates } from "@/entities/report/model/useReportTemplates";
import { FieldRenderer } from "@/widgets/config-form/ui/FieldRenderer";

vi.mock("@/entities/report/model/useReportTemplates", () => ({
  useReportTemplates: vi.fn(),
}));

it("勾选兼容的内置及自定义模板，并允许移除失效候选", () => {
  vi.mocked(useReportTemplates).mockReturnValue({
    templates: [
      { id: "scrapbook", label: "手账", has_image: true },
      { id: "custom", label: "我的模板", is_custom: true, has_image: true },
      { id: "native", label: "仅 Typst", has_typst: true },
      { id: "other", label: "其他 Typst 模板", has_typst: true },
    ],
    ready: true,
    loading: false,
    error: "",
    refresh: vi.fn(),
  });
  const change = vi.fn();
  render(
    <FieldRenderer
      fieldKey="report_template_pool"
      fieldSchema={{ type: "list", description: "随机报告模板", default: [] }}
      templateRequirements={{ formats: ["image"], engine: "html" }}
      value={["scrapbook", "native", "removed"]}
      onChange={change}
    />,
  );

  expect(screen.getByRole("checkbox", { name: "手账" })).toBeChecked();
  expect(screen.getByText("已选 1 个可用模板")).toBeInTheDocument();
  expect(screen.queryByRole("checkbox", { name: "其他 Typst 模板" })).toBeNull();
  expect(screen.getByRole("checkbox", { name: /仅 Typst.*不兼容/ })).toBeChecked();
  fireEvent.click(screen.getByRole("checkbox", { name: "我的模板" }));
  expect(change).toHaveBeenLastCalledWith(["scrapbook", "native", "removed", "custom"]);
  fireEvent.click(screen.getByRole("checkbox", { name: /removed.*未安装/ }));
  expect(change).toHaveBeenLastCalledWith(["scrapbook", "native"]);
});
