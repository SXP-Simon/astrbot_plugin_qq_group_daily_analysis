import { expect, it } from "vitest";
import { configImpacts } from "@/entities/config/model/saveImpact";

it("未启用名单筛选、仅重排条目或改名称时不弹窗", () => {
  const basic = { group_list_mode: "none", group_list: ["1"] };
  expect(
    configImpacts(
      { basic },
      { basic: { ...basic, group_list: ["2"], persist_only_allowed_groups: true } },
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
  const basic = { group_list_mode: "whitelist", group_list: ["1"] };
  const limited = { ...basic, persist_only_allowed_groups: true };
  expect(configImpacts({ basic }, { basic: limited })[0].notes.join()).toContain("不会自动补回");
  expect(configImpacts({ basic: limited }, { basic })[0].notes.join()).toContain(
    "不会授予分析权限",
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
    persist_only_allowed_groups: true,
  };
  const more = { ...basic, group_list: ["保留群", "新增群"] };
  const added = configImpacts({ basic }, { basic: more });
  expect(added).toHaveLength(1);
  expect(added[0].notes.join()).toContain("新增群");
  expect(added[0].notes.join()).not.toMatch(/未满一批|保留群|停止保存/);
  const removed = configImpacts({ basic: more }, { basic });
  expect(removed[0].notes.join()).toContain("停止保存");
  expect(removed[0].notes.join()).not.toMatch(/恢复缓存|未满一批/);
  const cache = configImpacts(
    { basic },
    { basic: { ...basic, persist_only_allowed_groups: false } },
  );
  expect(cache).toHaveLength(1);
  expect(cache[0].title).toContain("恢复缓存");
  expect(cache[0].notes.join()).not.toMatch(/自动分析|清零|不会自动补回/);
  const upload = configImpacts({}, { qq_group_upload: { enable_comic_album_upload: true } });
  expect(upload[0].title).toBe("漫画上传到群相册");
  expect(upload[0].notes.join()).not.toContain("群文件");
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
