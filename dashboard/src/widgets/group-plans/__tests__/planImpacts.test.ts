import { expect, it } from "vitest";
import { planImpacts } from "@/widgets/group-plans/model/planImpacts";
import type { Row } from "@/widgets/group-plans/model/useGroupPlans";
import { groupPlansMock } from "@/mocks/data/groupPlans";
import { mockPluginConfig } from "@/mocks/data/configs";

import { emptyOptions } from "@/shared/api/groupOptions";
const regular: Row["regular"] = {
  allowed: true,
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
      true,
    ),
  ).toEqual([]);
  const changed = { ...regular, times: [], immediate: true };
  const result = planImpacts([{ ...row, effective: changed }], false);
  expect(result[0].notes.join()).toContain("立即发群");
  expect(
    planImpacts(
      [{ ...row, effective: { ...regular, volume: false, auto: false } }],
      false,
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
    const changes = planImpacts(preview.data.rows, true);
    expect(changes).toHaveLength(1);
    expect(changes[0].notes.join()).toContain("不会自动补回");
    expect(planImpacts(preview.data.rows, false)[0].notes.join()).toContain(
      "仍会把新消息保存在本地",
    );
    const again = groupPlansMock({ action: "load" });
    expect("data" in again && again.data.rows.every((r) => r.effective.allowed)).toBe(true);
  } finally {
    config.basic = before;
  }
});
