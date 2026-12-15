import { useState } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import schema from "@plugin-config";
import { validateSingleFieldWithZod } from "@/entities/config/model/validation";
import { FieldRenderer } from "@/widgets/config-form/ui/FieldRenderer";

const apiGet = vi.fn();
beforeEach(() => {
  window.AstrBotPluginView = {
    apiGet,
    ready: async () => ({}),
    apiPost: async () => null,
    subscribeSSE: async () => "unused",
    unsubscribeSSE: () => {},
  };
});
afterEach(() => {
  delete window.AstrBotPluginView;
  apiGet.mockReset();
  vi.useRealTimers();
});

const field = schema.daily_comic.items.drawing_general_model;
function Draft() {
  const [value, setValue] = useState<unknown>("本地/旧模型");
  return (
    <FieldRenderer
      fieldKey="drawing_general_model"
      fieldSchema={field}
      value={value}
      error={validateSingleFieldWithZod("drawing_general_model", field, value) ?? undefined}
      onChange={setValue}
    />
  );
}

it("加载可用模型时保留旧值，支持搜索、选择和恢复默认", async () => {
  apiGet.mockResolvedValueOnce({
    data: { status: "ok", data: ["ComfyUI/MOSS-Comic", "云端/漫画"] },
  });
  render(<Draft />);
  await screen.findByText(/不在可用列表中/);
  expect(apiGet).toHaveBeenCalledWith("config/comic-models", undefined);
  const input = screen.getByRole("textbox", { name: "漫画专用生图模型" });
  expect(input).toHaveValue("本地/旧模型");
  fireEvent.click(screen.getByRole("button", { name: /选择生图模型/ }));
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "moss" } });
  expect(screen.queryByRole("option", { name: "云端/漫画" })).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: "ComfyUI/MOSS-Comic" }));
  expect(input).toHaveValue("ComfyUI/MOSS-Comic");
  expect(screen.queryByText(/不在可用列表中/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "恢复默认" }));
  expect(input).toHaveValue("");
});

it("查询失败和空列表都允许手填，刷新后保留草稿", async () => {
  apiGet
    .mockResolvedValueOnce({ status: "error", message: "上游异常" })
    .mockResolvedValueOnce({ data: [] })
    .mockResolvedValueOnce({ data: ["本地/系列/模型"] });
  render(<Draft />);
  await screen.findByText(/暂时无法读取模型列表/);
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "本地/  " } });
  expect(screen.getByRole("alert")).toHaveTextContent("供应商/模型");
  fireEvent.change(input, { target: { value: "本地/系列/模型" } });
  expect(screen.queryByRole("alert")).toBeNull();
  const refresh = screen.getByRole("button", { name: "刷新生图模型列表" });
  fireEvent.click(refresh);
  await screen.findByText(/暂无可选模型/);
  fireEvent.click(refresh);
  await waitFor(() => expect(screen.getByRole("button", { name: /选择生图模型/ })).toBeEnabled());
  expect(input).toHaveValue("本地/系列/模型");
});

it("网桥无响应时结束等待，手填草稿和刷新后的新列表不受迟到响应影响", async () => {
  vi.useFakeTimers();
  let finish: (value: { data: string[] }) => void = () => {};
  apiGet
    .mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve;
      }),
    )
    .mockResolvedValueOnce({ data: ["本地/新模型"] });
  render(<Draft />);
  const refresh = screen.getByRole("button", { name: "刷新生图模型列表" });
  expect(refresh).toBeDisabled();
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "本地/新模型" } });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10_000);
  });
  expect(screen.getByText(/暂时无法读取模型列表/)).toBeVisible();
  expect(refresh).toBeEnabled();
  await act(async () => {
    fireEvent.click(refresh);
  });
  await act(async () => {
    finish({ data: ["本地/旧模型"] });
  });
  expect(apiGet).toHaveBeenCalledTimes(2);
  expect(screen.getByRole("button", { name: /选择生图模型/ })).toBeEnabled();
  expect(screen.queryByText(/不在可用列表中|暂时无法读取模型列表/)).toBeNull();
  expect(input).toHaveValue("本地/新模型");
});
