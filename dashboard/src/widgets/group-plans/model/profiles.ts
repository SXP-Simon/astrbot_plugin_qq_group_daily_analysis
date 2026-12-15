import { emptyOptions } from "@/shared/api/groupOptions";
import type { Options, Profile } from "./useGroupPlans";
import { inherit } from "./useGroupPlans";

export function newProfile(): Profile {
  return {
    id: "group-" + Date.now(),
    name: "",
    enabled: true,
    scopes: [],
    include: [],
    rule: inherit,
    options: emptyOptions,
  };
}

export type ListKind = NonNullable<Profile["include"]>[number];
export const lists = {
  basic: "基础权限",
  auto_analysis: "定时分析",
  incremental: "增量分析",
  daily_comic: "每日群漫画",
} satisfies Partial<Record<ListKind, string>>;
import { fields, optionKeys, type Category } from "@/shared/lib/groupFields";
export {
  fields,
  optionKeys,
  describeOptions,
  categories,
  type Category,
} from "@/shared/lib/groupFields";
export function categoryCounts(options: Options, profile?: Profile) {
  const counts = new Map<Category, number>();
  function add(key: Category) {
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  for (const key of optionKeys) {
    if (options[key] != null) add(fields[key][0]);
  }
  for (const key of profile?.include ?? []) {
    add(key === "auto_analysis" || key === "incremental" || key === "daily_comic" ? key : "basic");
  }
  for (const value of Object.values(profile?.rule ?? {})) {
    if (value != null) add("auto_analysis");
  }
  return counts;
}

export function validateProfiles(items: Profile[]) {
  const names = new Set<string>();
  for (const p of items) {
    const name = p.name.trim();
    if (!name) return "请填写配置组名称";
    if (names.has(name)) return "配置组名称重复，请修改「" + name + "」";
    names.add(name);
    if (!p.scopes.length) return "请为「" + name + "」选择群聊范围";
    if (p.rule?.times?.some((t) => !/^([01]\d|2[0-3]):[0-5]\d$/.test(t.trim())))
      return "请检查「" + name + "」的报告时间，例如 21:00";
    for (const key of optionKeys) {
      const value = p.options?.[key],
        field = fields[key];
      if (
        typeof value === "number" &&
        field[2] === "number" &&
        ((!Number.isInteger(value) && key !== "profile_image_opacity") ||
          value < field[3] ||
          value > field[4])
      )
        return "「" + name + "」的" + field[1] + "应为 " + field[3] + " 到 " + field[4] + " 的整数";
    }
  }
  return "";
}
