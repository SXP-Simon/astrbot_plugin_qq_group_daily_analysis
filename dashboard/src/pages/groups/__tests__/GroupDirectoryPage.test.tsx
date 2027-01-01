import { render, screen, fireEvent, within, waitFor } from "@testing-library/react";
import { it, vi, expect } from "vitest";
import { GroupDirectoryPage } from "@/pages/groups/ui/GroupDirectoryPage";
import { apiGet, apiPost, type ApiResponse } from "@/shared/api/bridge";

vi.mock("@/shared/api/bridge", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api/bridge")>()),
  apiGet: vi.fn(),
  apiPost: vi.fn(),
}));

it("同标识跨实例不共享 QQ 接收权限，发起分析使用当前行", async () => {
  const row = {
    group_id: "same",
    group_name: "读书群",
    manual: false,
    discovered: true,
    allowed: true,
    auto: true,
    saving: true,
    today: 201,
    last_at: 1720000000,
  };
  vi.mocked(apiGet).mockResolvedValue({
    status: "ok",
    data: {
      groups: [
        { ...row, platform: "qq", platform_type: "qq_official" },
        { ...row, platform: "dc", platform_type: "discord", group_name: "文字频道", today: null },
        { ...row, platform: "tg", platform_type: "telegram", today: null },
      ],
      qq_platforms: ["qq"],
      warnings: [],
    },
  });
  vi.mocked(apiPost).mockResolvedValue({
    status: "ok",
    data: { setting: "all", group_name: "新群名" },
  });
  const onAnalyze = vi.fn();
  render(<GroupDirectoryPage active revision={0} onAnalyze={onAnalyze} />);
  const buttons = await screen.findAllByRole("button", { name: "检测权限" });
  fireEvent.click(buttons[0]);
  expect(await screen.findByText("全部消息")).toBeInTheDocument();
  expect(screen.getByText("无需本地缓存")).toBeInTheDocument();
  vi.mocked(apiPost).mockResolvedValueOnce({
    status: "ok",
    data: { setting: "denied", group_name: "same" },
  });
  fireEvent.click(buttons[1]);
  expect(await screen.findByText("权限不足")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  const filter = screen.getByLabelText("筛选机器人实例");
  fireEvent.change(screen.getByLabelText("筛选平台"), { target: { value: "Discord" } });
  fireEvent.change(filter, { target: { value: "dc" } });
  fireEvent.click(screen.getByRole("button", { name: "清除平台筛选" }));
  expect(filter).toHaveValue("dc");
  expect(screen.queryByText("手动登记")).toBeNull();
  expect(screen.queryByText(/OpenID/)).toBeNull();
  fireEvent.change(filter, { target: { value: "" } });
  expect(screen.getByText("全部消息")).toBeInTheDocument();
  expect(screen.getByText("频道历史")).toBeInTheDocument();
  expect(screen.getByText("200+")).toBeInTheDocument();
  expect(apiPost).toHaveBeenCalledWith("group-directory/manage", {
    action: "check",
    platform: "qq",
    group_id: "same",
  });
  fireEvent.click(
    within(screen.getByText("读书群").closest("tr")!).getByRole("button", {
      name: "发起分析",
    }),
  );
  expect(onAnalyze).toHaveBeenCalledWith({
    group_id: "same",
    group_name: "读书群",
    platform: "tg",
  });
});

it("停用会话保留群标识，不提供权限检测或分析入口", async () => {
  vi.mocked(apiGet).mockResolvedValue({
    status: "ok",
    data: {
      groups: [
        {
          group_id: "channel-42",
          group_name: "channel-42",
          platform: "dc",
          platform_type: "discord",
          discovered: true,
          manual: false,
          plugin_enabled: false,
          allowed: false,
          auto: false,
          saving: false,
          today: null,
          last_at: null,
        },
      ],
      qq_platforms: [],
      warnings: [],
    },
  });
  render(<GroupDirectoryPage active revision={0} onAnalyze={vi.fn()} />);
  const row = within((await screen.findByText("channel-42")).closest("tr")!);
  expect(row.getByText("插件已停用")).toBeInTheDocument();
  expect(row.queryByText("名单限制")).toBeNull();
  expect(row.queryByRole("button", { name: "检测权限" })).toBeNull();
  expect(row.getByRole("button", { name: "发起分析" })).toBeDisabled();
});

it("跨页搜索并只补查当前页，返回已查询的页面不重复请求", async () => {
  const groups = Array.from({ length: 25 }, (_, i) => ({
    platform: "tg",
    platform_type: "telegram",
    group_id: "-" + i,
    group_name: "群聊 " + i,
    manual: false,
    discovered: true,
    allowed: true,
    auto: false,
    saving: true,
    today: null,
    last_at: null,
    history_status: "pending",
  }));
  vi.mocked(apiGet).mockResolvedValue({
    status: "ok",
    data: { groups, qq_platforms: [], warnings: [] },
  });
  const requested: string[] = [];
  vi.mocked(apiPost)
    .mockClear()
    .mockImplementation(async (path, body) => {
      const { targets } = body as { targets: { platform: string; group_id: string }[] };
      if (path !== "group-directory/history" || targets.length > 4) throw Error("批次无效");
      requested.push(...targets.map((t) => t.group_id));
      return {
        status: "ok",
        data: {
          groups: targets.map((t) => ({ ...t, today: 2, last_at: null, history_status: "ok" })),
        },
      };
    });
  render(<GroupDirectoryPage active revision={0} onAnalyze={vi.fn()} />);
  await waitFor(() => expect(requested).toHaveLength(20));
  const table = screen.getByRole("table");
  expect(within(table).getAllByRole("columnheader")).toHaveLength(6);
  const bodyRows = () => within(table).getAllByRole("row").slice(1);
  expect(bodyRows()).toHaveLength(20);
  expect(within(bodyRows()[0]).getAllByRole("cell")).toHaveLength(6);
  fireEvent.click(screen.getByText("下一页"));
  await waitFor(() => expect(requested).toHaveLength(25));
  expect(bodyRows()).toHaveLength(5);
  fireEvent.change(screen.getByLabelText("搜索群聊"), { target: { value: "群聊 19" } });
  expect(screen.getByText("群聊 19")).toBeInTheDocument();
  expect(bodyRows()).toHaveLength(1);
  expect(screen.queryByRole("navigation", { name: "分页" })).toBeNull();
  fireEvent.click(screen.getByText("重置筛选"));
  expect(bodyRows()).toHaveLength(20);
  expect(requested).toHaveLength(25);
});

it("失败摘要按会话去重，实例重试保留健康群的检测结果", async () => {
  const good = {
    platform: "tg",
    platform_type: "telegram",
    group_id: "-42",
    group_name: "保留群",
    manual: false,
    discovered: true,
    allowed: true,
    auto: false,
    saving: true,
    today: null,
    last_at: null,
    history_status: "timeout",
  };
  vi.mocked(apiGet)
    .mockClear()
    .mockResolvedValueOnce({
      status: "ok",
      data: {
        groups: [good],
        qq_platforms: [],
        warnings: [],
        failed_platforms: ["ob-2", "ob"],
        issues: ["ob-2", "ob"].map((platform) => ({
          platform,
          code: "timeout",
          hint: "请检查连接",
        })),
      },
    })
    .mockResolvedValue({
      status: "ok",
      data: {
        groups: [
          {
            ...good,
            platform: "ob",
            platform_type: "onebot",
            group_name: "恢复群",
            history_status: null,
          },
        ],
        qq_platforms: [],
        warnings: [],
      },
    });
  vi.mocked(apiPost).mockResolvedValue({
    status: "ok",
    data: { setting: "privacy_on", group_name: "-42" },
  });
  render(<GroupDirectoryPage active revision={0} onAnalyze={vi.fn()} />);
  fireEvent.click(await screen.findByText("检测权限"));
  expect(await screen.findByText("隐私模式开启")).toBeInTheDocument();
  fireEvent.click(screen.getByText("查看详情"));
  expect(screen.getByText(/1 个会话需关注/)).toBeInTheDocument();
  expect(screen.getByText("2 个实例")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "筛选缓存异常会话" }));
  expect(screen.getByLabelText("筛选会话状态")).toHaveValue("缓存异常");
  fireEvent.click(screen.getByRole("button", { name: "清除缓存异常筛选" }));
  fireEvent.change(screen.getByLabelText(/选择重试实例/), { target: { value: "ob" } });
  fireEvent.click(screen.getByRole("button", { name: "重试实例 ob" }));
  expect(await screen.findByText("恢复群")).toBeInTheDocument();
  expect(apiGet).toHaveBeenLastCalledWith("group-directory", { view: "compact", platform: "ob" });
  expect(screen.getByText("隐私模式开启")).toBeInTheDocument();
});

it("手动登记只接受当前实例的会话标识，并在登记后更新目录", async () => {
  vi.mocked(apiGet).mockResolvedValue({
    status: "ok",
    data: { groups: [], qq_platforms: ["bot"], warnings: [] },
  });
  vi.mocked(apiPost)
    .mockClear()
    .mockResolvedValue({ status: "ok", data: { saved: true } });
  render(<GroupDirectoryPage active revision={0} onAnalyze={vi.fn()} />);
  fireEvent.click(await screen.findByText("手动登记"));
  const input = screen.getByLabelText("群 OpenID");
  for (const value of ["12345678", "other:GroupMessage:abc"]) {
    fireEvent.change(input, { target: { value } });
    fireEvent.click(screen.getByText("确认登记"));
    expect(apiPost).not.toHaveBeenCalled();
  }
  fireEvent.change(input, { target: { value: "bot:GroupMessage:abc" } });
  fireEvent.click(screen.getByText("确认登记"));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(apiPost).toHaveBeenCalledWith("group-directory/manage", {
    action: "register",
    platform: "bot",
    group_id: "abc",
  });
});

it("目录、分析群数和缓存独立加载，刷新期间保留原行并暂停操作", async () => {
  let showDirectory!: (response: ApiResponse) => void;
  let showHistory!: (response: ApiResponse) => void;
  const directory = new Promise<ApiResponse>((resolve) => {
    showDirectory = resolve;
  });
  const history = new Promise<ApiResponse>((resolve) => {
    showHistory = resolve;
  });
  vi.mocked(apiGet).mockImplementation(async (path) =>
    path === "metrics/summary" ? { status: "ok", data: { today_active_groups: 7 } } : directory,
  );
  vi.mocked(apiPost).mockReturnValue(history);
  const props = { active: true, onAnalyze: vi.fn() };
  const { rerender } = render(<GroupDirectoryPage {...props} revision={0} />);
  const list = screen.getByRole("region", { name: "群聊列表" });
  expect(list).toHaveAttribute("aria-busy", "true");
  expect(list.querySelector(".loading-placeholder")).toBeInTheDocument();
  expect(await screen.findByText("7")).toBeInTheDocument();
  expect(screen.queryByText(/暂未发现群聊/)).toBeNull();

  const id = { platform: "tg", group_id: "-1" };
  const group = {
    ...id,
    platform_type: "telegram",
    group_name: "慢速群",
    discovered: true,
    manual: false,
    allowed: true,
    auto: false,
    saving: true,
    today: null,
    last_at: null,
    history_status: "pending",
  };
  showDirectory({ status: "ok", data: { groups: [group], qq_platforms: [], warnings: [] } });
  const row = (await screen.findByText("慢速群")).closest("tr")!;
  expect(list.querySelector(".loading-placeholder")).toBeNull();
  expect(within(row).getByText("正在统计缓存")).toBeInTheDocument();
  expect(within(row).queryByText("0")).toBeNull();
  showHistory({
    status: "ok",
    data: { groups: [{ ...id, history_status: "ok", today: 0, last_at: null }] },
  });
  expect(await within(row).findByText("0")).toBeInTheDocument();
  expect(within(row).queryByText("正在统计缓存")).toBeNull();

  vi.mocked(apiGet).mockResolvedValue({
    status: "ok",
    data: { groups: [], qq_platforms: [], warnings: [] },
  });
  rerender(<GroupDirectoryPage {...props} revision={1} />);
  expect(screen.getByText("慢速群")).toBeVisible();
  expect(within(row).getByText("发起分析")).toBeDisabled();
  expect(list.querySelector(".loading-placeholder")).toBeNull();
  expect(await screen.findByText(/暂未发现群聊/)).toBeInTheDocument();
  expect(list).toHaveAttribute("aria-busy", "false");
});

it("目录请求失败后移除骨架且不提示空目录", async () => {
  vi.mocked(apiGet).mockRejectedValue(new Error("断开连接"));
  const { container } = render(<GroupDirectoryPage active revision={0} onAnalyze={vi.fn()} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("群聊目录读取失败");
  expect(screen.queryByRole("table")).toBeNull();
  expect(container.querySelector('.loading-placeholder, [data-slot="inline-skeleton"]')).toBeNull();
  expect(screen.queryByText(/暂未发现群聊/)).toBeNull();
});

it("剪贴板不可用时在原行提供可手动复制的完整群标识", async () => {
  const group_id = "A1234567890BCDEF1234567890ABCDEF";
  vi.mocked(apiGet).mockResolvedValue({
    status: "ok",
    data: {
      groups: [
        {
          platform: "qq",
          platform_type: "qq_official",
          group_id,
          group_name: "测试群",
          manual: false,
          discovered: true,
          allowed: true,
          auto: true,
          saving: true,
          today: 0,
          last_at: null,
        },
      ],
      qq_platforms: ["qq"],
      warnings: [],
    },
  });
  vi.stubGlobal("navigator", {
    clipboard: { writeText: vi.fn().mockRejectedValue(new Error("禁止复制")) },
  });
  try {
    render(<GroupDirectoryPage active revision={0} onAnalyze={vi.fn()} />);
    const row = (await screen.findByText("测试群")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "复制群标识 " + group_id }));
    expect(await within(row).findByText(/手动复制/)).toBeInTheDocument();
    expect(within(row).getByText(group_id, { selector: "code" })).toBeVisible();
  } finally {
    vi.unstubAllGlobals();
  }
});
