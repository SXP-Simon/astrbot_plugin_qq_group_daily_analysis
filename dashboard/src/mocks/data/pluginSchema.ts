import schema from "@plugin-schema";

// 与配置读取接口一致，宿主为跨版本迁移保留的旧字段不参与表单和模拟保存。
type GroupKey = {
  [K in keyof typeof schema]: (typeof schema)[K] extends { items: object; invisible?: never }
    ? K
    : never;
}[keyof typeof schema];
const groups = Object.fromEntries(
  Object.entries(schema).filter(([, field]) => field.type === "object"),
) as Pick<typeof schema, GroupKey>;
const { enable_auto_analysis: _oldSchedule, ...schedule } = groups.auto_analysis.items;
const { incremental_enabled: _oldIncremental, ...incremental } = groups.incremental.items;

export default {
  ...groups,
  auto_analysis: { ...groups.auto_analysis, items: schedule },
  incremental: { ...groups.incremental, items: incremental },
};
