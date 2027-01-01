import { render, screen, fireEvent, within, waitFor } from "@testing-library/react";
import { it, vi, expect } from "vitest";
import { GroupDirectoryPage } from "@/pages/groups/ui/GroupDirectoryPage";
import { apiGet, apiPost } from "@/shared/api/bridge";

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
  const filter = screen.getByLabelText("筛选机器人实例");
  fireEvent.change(filter, { target: { value: "dc" } });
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
    within(screen.getByText("读书群").closest("article")!).getByRole("button", {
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
  const row = within((await screen.findByText("channel-42")).closest("article")!);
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
  expect(screen.getAllByRole("article")).toHaveLength(20);
  fireEvent.click(screen.getByText("下一页"));
  await waitFor(() => expect(requested).toHaveLength(25));
  expect(screen.getAllByRole("article")).toHaveLength(5);
  fireEvent.change(screen.getByLabelText("搜索群聊"), { target: { value: "群聊 19" } });
  expect(screen.getByText("群聊 19")).toBeInTheDocument();
  expect(screen.getAllByRole("article")).toHaveLength(1);
  fireEvent.click(screen.getByText("重置筛选"));
  expect(screen.getAllByRole("article")).toHaveLength(20);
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
