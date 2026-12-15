import { historyScope } from "@/entities/config/model/historyScope";
import { expect, it } from "vitest";
import { planImpacts } from "@/widgets/group-plans/model/planImpacts";
import type { Row } from "@/widgets/group-plans/model/useGroupPlans";
import { groupPlansMock } from "@/mocks/data/groupPlans";
import { mockPluginConfig } from "@/mocks/data/configs";

import { emptyOptions } from "@/shared/api/groupOptions";
const regular: Row["regular"] = {
  allowed: true,
  save_history: null,
  due: false,
  paused: false,
  auto: true,
  times: ["21:00"],
  batch: 300,
  immediate: false,
  mode: "incremental",
  volume: true,
};
const row: Row = {
  sid: "tg:GroupMessage:1",
  name: "群",
  online: true,
  running: false,
  selected: false,
  regular,
  effective: regular,
};
it("模型调整不拦截，清空时间仍提醒每批投递，退出增量提示计数", () => {
  expect(
    planImpacts(
      [
        {
          ...row,
          effective: { ...regular, options: { ...emptyOptions, llm_provider_id: "test" } },
        },
      ],
      historyScope(),
    ),
  ).toEqual([]);
  const changed = { ...regular, times: [], immediate: true };
  const result = planImpacts(
    [{ ...row, effective: changed }],
    historyScope({ history_save_mode: "all" }),
  );
  expect(result[0].notes.join()).toContain("立即发群");
  expect(
    planImpacts(
      [{ ...row, effective: { ...regular, volume: false, auto: false } }],
      historyScope({ history_save_mode: "all" }),
    )[0].notes.join(),
  ).toContain("未满一批");
});
it("配置组补充黑名单时只提示受影响的会话，预览不会提前应用", () => {
  const config = mockPluginConfig.config;
  const before = config.basic;
  try {
    config.basic = { group_list_mode: "blacklist", group_list: [] };
    const load = groupPlansMock({ action: "load" });
    if (!("data" in load)) throw new Error(load.message);
    const book = load.data.state.book;
    if (!book?.profiles) throw new Error("缺少演示配置组");
    book.profiles[0].include = ["basic"];
    const preview = groupPlansMock({ action: "preview", kind: "regular", book });
    if (!("data" in preview)) throw new Error(preview.message);
    const changes = planImpacts(preview.data.rows, historyScope());
    expect(changes).toHaveLength(1);
    expect(changes[0].notes.join()).toContain("不会自动补回");
    config.basic.history_save_mode = "all";
    const all = groupPlansMock({ action: "preview", kind: "regular", book });
    if (!("data" in all)) throw new Error(all.message);
    expect(planImpacts(all.data.rows, historyScope())[0].notes.join()).toContain(
      "仍会把新消息保存在本地",
    );
    const again = groupPlansMock({ action: "load" });
    expect("data" in again && again.data.rows.every((r) => r.effective.allowed)).toBe(true);
  } finally {
    config.basic = before;
  }
});

it("额外保存的群失去分析资格后仍保存消息", () => {
  const history = historyScope({ history_save_mode: "extra", history_extra_groups: [row.sid] });
  const [change] = planImpacts(
    [{ ...row, effective: { ...regular, allowed: false, volume: false } }],
    history,
  );
  expect(change.notes.join()).toContain("仍会把新消息保存在本地");
  expect(change.notes.join()).not.toContain("停止保存");
});

it("未允许分析的群只改变保存范围时也提示，手填已覆盖时不重复提醒", () => {
  const config = mockPluginConfig.config;
  const before = config.basic;
  try {
    config.basic = { group_list_mode: "whitelist", group_list: [], history_save_mode: "extra" };
    const load = groupPlansMock({ action: "load" });
    if (!("data" in load)) throw new Error(load.message);
    const book = load.data.state.book;
    if (!book?.profiles || !book.scopes) throw new Error("缺少演示配置组");
    book.profiles[0].include = ["history_extra_groups"];
    const check = () => {
      const response = groupPlansMock({ action: "preview", kind: "regular", book });
      if (!("data" in response)) throw new Error(response.message);
      return planImpacts(response.data.rows, historyScope(config.basic));
    };
    const changes = check();
    expect(changes).toHaveLength(1);
    expect(changes[0].notes.join()).toMatch(/开始在本地保存.*仍不能手动分析/);
    config.basic.history_extra_groups = book.scopes.dev.members;
    expect(check()).toEqual([]);
    config.basic.history_save_mode = "blacklist";
    expect(check()).toEqual([]);
    book.profiles[0].include.push("history_excluded_groups");
    expect(check()[0].notes.join()).toContain("停止保存新消息");
  } finally {
    config.basic = before;
  }
});
