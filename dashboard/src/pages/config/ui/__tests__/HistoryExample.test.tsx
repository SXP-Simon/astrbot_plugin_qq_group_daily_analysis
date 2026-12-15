import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { HistoryExample } from "@/pages/config/ui/HistoryExample";

it.each([
  ["allowed", "A"],
  ["all", "ABC"],
  ["extra", "AB"],
  ["whitelist", "B"],
  ["blacklist", "AC"],
  ["none", ""],
])("保存模式 %s 的示例只改变保存列", (mode, saved) => {
  render(<HistoryExample value={mode} />);
  for (const group of ["A", "B", "C"]) {
    const row = screen.getByRole<HTMLTableRowElement>("row", {
      name: new RegExp("^" + group + " 群"),
    });
    expect(row.cells[1]).toHaveTextContent(saved.includes(group) ? /^保存$/ : /^不保存$/);
    expect(row.cells[2]).toHaveTextContent(group === "A" ? /^允许$/ : /^不允许$/);
  }
});
