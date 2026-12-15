import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import schema from "@plugin-config";
import { apiPost } from "@/shared/api/bridge";
import { FieldRenderer } from "@/widgets/config-form/ui/FieldRenderer";

vi.mock("@/shared/api/bridge", () => ({
  apiPost: vi.fn(),
  extractData: (response: { data: unknown }) => response.data,
}));

const rows = [
  { sid: "one:GroupMessage:123", name: "技术交流群", online: true },
  { sid: "two:GroupMessage:123", name: "技术交流群", online: true },
  { sid: "tg:GroupMessage:456", name: "读书会", online: true },
  { sid: "tg:GroupMessage:789", name: "旧群", online: false },
];

beforeEach(() => {
  vi.mocked(apiPost).mockReset().mockResolvedValue({ data: { rows } });
});

function Field({ initial = [] }: { initial?: string[] }) {
  const [value, setValue] = useState<unknown>(initial);
  return (
    <FieldRenderer
      fieldKey="group_list"
      fieldSchema={schema.basic.items.group_list}
      value={value}
      onChange={setValue}
    />
  );
}

it("群名搜索可跨关键词多选，按实例去重，保留手填群号和完整标识", async () => {
  render(<Field initial={[rows[0].sid]} />);
  const input = screen.getByRole("textbox");
  for (const value of ["888", "qq:GroupMessage:openid"]) {
    fireEvent.change(input, { target: { value } });
    fireEvent.keyDown(input, { key: "Enter" });
  }
  expect(apiPost).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("选择群聊"));
  const search = screen.getByRole("searchbox");
  expect(await screen.findByRole("checkbox", { name: /技术交流群.*one/ })).toBeDisabled();
  expect(screen.queryByText("旧群")).not.toBeInTheDocument();
  fireEvent.change(search, { target: { value: "技术" } });
  expect(screen.queryByText("读书会")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: /技术交流群.*two/ }));
  fireEvent.change(search, { target: { value: "TG" } });
  fireEvent.click(screen.getByText("读书会"));
  fireEvent.click(screen.getByText("添加 2 个群"));
  for (const value of [
    "888",
    "qq:GroupMessage:openid",
    ...rows.slice(0, 3).map((row) => row.sid),
  ]) {
    expect(screen.getByText(value)).toBeInTheDocument();
  }
  expect(apiPost).toHaveBeenCalledTimes(1);
  expect(apiPost).toHaveBeenCalledWith("config/group-plans", { action: "load" });
});

it("群号已覆盖同号群，取消或读取失败时可以继续手填", async () => {
  vi.mocked(apiPost).mockRejectedValueOnce(new Error("离线"));
  render(<Field initial={["123"]} />);
  fireEvent.click(screen.getByText("选择群聊"));
  fireEvent.click(await screen.findByText("重新读取"));
  expect(await screen.findByRole("checkbox", { name: /技术交流群.*two/ })).toBeDisabled();
  fireEvent.click(screen.getByText("读书会"));
  fireEvent.click(screen.getByText("取消"));
  expect(screen.queryByText(rows[2].sid)).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "456" } });
  fireEvent.click(screen.getByText("添加"));
  expect(screen.getByText("456")).toBeInTheDocument();
});

it.each([
  "group_list",
  "scheduled_group_list",
  "incremental_group_list",
  "comic_group_list",
  "history_extra_groups",
  "history_only_groups",
  "history_excluded_groups",
])("%s 提供选群入口", (fieldKey) => {
  render(
    <FieldRenderer
      fieldKey={fieldKey}
      fieldSchema={{ type: "list" }}
      value={[]}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByText("选择群聊")).toBeInTheDocument();
});

it("权限选项显示中文，仍然保存原始值", () => {
  const change = vi.fn();
  render(
    <FieldRenderer
      fieldKey="group_list_mode"
      fieldSchema={schema.basic.items.group_list_mode}
      value="none"
      onChange={change}
    />,
  );
  expect(screen.getByRole("option", { name: /不限制/ })).toHaveValue("none");
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "whitelist" } });
  expect(change).toHaveBeenCalledWith("whitelist");
});
