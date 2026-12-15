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
