import { expect, it } from "vitest";
import { configImpacts } from "@/entities/config/model/saveImpact";

it("未启用名单筛选、仅重排条目或改名称时不弹窗", () => {
  const basic = { group_list_mode: "none", group_list: ["1"] };
  expect(
    configImpacts(
      { basic },
      { basic: { ...basic, group_list: ["2"], history_save_mode: "allowed" } },
    ),
  ).toEqual([]);
  const filtered = { group_list_mode: "blacklist", group_list: ["1", "2"] };
  expect(
    configImpacts(
      { basic: filtered },
      { basic: { ...filtered, group_list: ["2", "1"], title: "改名" } },
    ),
  ).toEqual([]);
});
it("区分停止缓存、放宽缓存、减少保留量和立即发群", () => {
  const basic = { group_list_mode: "whitelist", group_list: ["1"], history_save_mode: "all" };
  const limited = { ...basic, history_save_mode: "allowed" };
  expect(configImpacts({ basic }, { basic: limited })[0].notes.join()).toContain("不会自动补回");
  expect(configImpacts({ basic: limited }, { basic })[0].notes.join()).toContain(
    "仍不能手动发起分析，也不会自动生成日报",
  );
  const impact = configImpacts(
    { basic: { local_history_max_messages: 20000 } },
    {
      basic: { local_history_max_messages: 10000 },
      incremental: { incremental_report_immediately: true },
    },
  );
  expect(impact[0].notes.join()).toContain("无法恢复");
  expect(impact[1].notes.join()).toContain("每完成一批");
});

it("只提示本次变更的方向、条目及后果", () => {
  const basic = {
    group_list_mode: "whitelist",
    group_list: ["保留群"],
    history_save_mode: "allowed",
  };
  const more = { ...basic, group_list: ["保留群", "新增群"] };
  const added = configImpacts({ basic }, { basic: more });
  expect(added).toHaveLength(1);
  expect(added[0].notes.join()).toContain("新增群");
  expect(added[0].notes.join()).not.toMatch(/未满一批|保留群|停止保存/);
  const removed = configImpacts({ basic: more }, { basic });
  expect(removed[0].notes.join()).toContain("停止保存");
  expect(removed[0].notes.join()).not.toMatch(/开始保存|未满一批/);
  const cache = configImpacts({ basic }, { basic: { ...basic, history_save_mode: "all" } });
  expect(cache).toHaveLength(1);
  expect(cache[0].title).toBe("开始保存白名单外的群消息");
  expect(cache[0].notes.join()).toContain("以前漏掉的消息不会自动补回");
  expect(cache[0].notes.join()).not.toMatch(/清零|授予分析权限|恢复缓存/);
  const upload = configImpacts({}, { qq_group_upload: { enable_comic_album_upload: true } });
  expect(upload[0].title).toBe("漫画上传到群相册");
  expect(upload[0].notes.join()).not.toContain("群文件");
});
it("黑名单内的群只改变消息保存方式，不会获得日报", () => {
  const basic = { group_list_mode: "blacklist", group_list: ["123"], history_save_mode: "all" };
  const limited = { ...basic, history_save_mode: "allowed" };
  const [on] = configImpacts({ basic }, { basic: limited });
  expect(on.title).toBe("停止保存黑名单内的群消息");
  expect(on.notes.join()).toContain("已有记录保留");
  const [off] = configImpacts({ basic: limited }, { basic });
  expect(off.title).toBe("开始保存黑名单内的群消息");
  expect(off.notes.join()).toContain("不会自动生成日报");
});
it("上调增量参与范围不提示旧计数丢失，缩小时才提醒", () => {
  const a = {
    incremental: { incremental_group_list_mode: "whitelist", incremental_group_list: [] },
  };
  const b = {
    incremental: { incremental_group_list_mode: "whitelist", incremental_group_list: ["123"] },
  };
  expect(configImpacts(a, b)[0].notes.join()).not.toContain("清零");
  expect(configImpacts(b, a)[0].notes.join()).toContain("清零");
});

it("更改保存名单只列出本次受影响的群，空名单分别解释", () => {
  const basic = { history_save_mode: "whitelist", history_only_groups: ["A", "B"] };
  const [change] = configImpacts(
    { basic },
    { basic: { ...basic, history_only_groups: ["A", "C"] } },
  );
  expect(change.notes.join()).toContain("停止保存　B");
  expect(change.notes.join()).toContain("开始保存　C");
  expect(change.notes.join()).not.toMatch(/A|计数清零/);
  expect(configImpacts({ basic }, { basic: { ...basic, history_extra_groups: ["X"] } })).toEqual(
    [],
  );
  const only = configImpacts({}, { basic: { history_save_mode: "whitelist" } });
  expect(only[0].notes.join()).toContain("所有群都将停止保存");
  const except = configImpacts({}, { basic: { history_save_mode: "blacklist" } });
  expect(except[0].notes.join()).toContain("所有启用插件的群都会保存");
});

it("只改分析名单时，独立保存范围不出现停存提示", () => {
  const basic = { history_save_mode: "all", group_list_mode: "whitelist", group_list: ["A", "B"] };
  const changes = configImpacts({ basic }, { basic: { ...basic, group_list: ["A"] } });
  expect(changes[0].notes.join()).not.toContain("停止保存");
});

it("移除仍由配置组覆盖的手填会话不误报，切换模式列出启用组", () => {
  const sid = "one:GroupMessage:1";
  const book = {
    scopes: { a: { name: "开发", enabled: true, members: [sid] } },
    profiles: [
      {
        id: "p",
        name: "技术日报",
        scopes: ["a"],
        enabled: true,
        include: ["history_only_groups" as const],
      },
    ],
  };
  const basic = { history_save_mode: "whitelist" };
  expect(
    configImpacts({ basic: { ...basic, history_only_groups: [sid] } }, { basic }, book),
  ).toEqual([]);
  const notes = configImpacts({}, { basic }, book)[0].notes.join();
  expect(notes).toContain("技术日报");
  expect(notes).toContain(sid);
  expect(notes).not.toContain("名单为空");
  book.scopes.a.enabled = false;
  expect(configImpacts({}, { basic }, book)[0].notes.join()).toContain("名单为空");
});
