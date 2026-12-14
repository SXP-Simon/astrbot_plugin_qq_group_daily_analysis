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
export const lists: Record<ListKind, string> = {
  basic: "基础权限",
  auto_analysis: "定时分析",
  incremental: "增量分析",
  daily_comic: "每日群漫画",
};
export const categories = {
  basic: ["基础设置", "按群设置消息范围和过滤条件。基础权限仍决定哪些群能使用插件。"],
  auto_analysis: [
    "定时分析",
    "同群同一分钟只发一份日报，时间不同则各发一次。单群设置可单独改时间。",
  ],
  analysis_features: [
    "分析功能",
    "同一轮会合并各组明确开启的模块。例如金句和话题一起出现在一份日报里。",
  ],
  llm: [
    "LLM 设置",
    "给不同群选模型，也可以给话题、金句分别选模型。模块未指定模型时，优先使用开启它的组所选的默认模型。",
  ],
  incremental: [
    "增量分析",
    "同群共用一份消息计数，按优先级采用一套批次设置。需要按消息量触发时，请在定时分析中选择自动参与和增量。",
  ],
  daily_comic: ["每日群漫画", "控制分析后是否自动生成漫画。生成时仍会检查漫画名单。"],
} as const;
export type Category = keyof typeof categories;
type Field =
  | [Category, string, "switch" | "model" | "persona"]
  | [Category, string, "number", number, number];
export const fields: Record<keyof Options, Field> = {
  analysis_days: ["basic", "分析天数", "number", 1, 7],
  max_messages: ["basic", "最多读取消息数", "number", 1, 100000],
  min_messages_threshold: ["basic", "最少消息数", "number", 0, 100000],
  filter_bot_messages: ["basic", "过滤机器人的消息", "switch"],
  llm_provider_id: ["llm", "默认模型", "model"],
  topic_provider_id: ["llm", "话题模型", "model"],
  golden_quote_provider_id: ["llm", "金句模型", "model"],
  user_title_provider_id: ["llm", "群友称号模型", "model"],
  quality_provider_id: ["llm", "聊天质量模型", "model"],
  drawing_prompt_provider_id: ["daily_comic", "绘图提示词模型", "model"],
  llm_retries: ["llm", "重试次数", "number", 0, 10],
  llm_backoff: ["llm", "重试等待基数（秒）", "number", 0, 120],
  llm_hard_timeout: ["llm", "单次超时（秒，0 为自动）", "number", 0, 3600],
  enable_streaming_llm_call: ["llm", "流式调用", "switch"],
  topic_analysis_enabled: ["analysis_features", "话题分析", "switch"],
  golden_quote_analysis_enabled: ["analysis_features", "群聊金句", "switch"],
  user_title_analysis_enabled: ["analysis_features", "群友称号", "switch"],
  chat_quality_analysis_enabled: ["analysis_features", "聊天质量", "switch"],
  max_topics: ["analysis_features", "话题上限", "number", 1, 1000],
  max_golden_quotes: ["analysis_features", "金句上限", "number", 1, 1000],
  max_user_titles: ["analysis_features", "称号上限", "number", 1, 1000],
  keep_original_persona: ["analysis_features", "沿用会话人格", "switch"],
  use_plugin_specific_persona: ["analysis_features", "使用插件指定人格", "switch"],
  plugin_specific_persona_id: ["analysis_features", "指定人格", "persona"],
  incremental_topics_per_batch: ["incremental", "每批话题上限", "number", 1, 1000],
  incremental_quotes_per_batch: ["incremental", "每批金句上限", "number", 1, 1000],
  enable_auto_daily_comic: ["daily_comic", "自动生成群漫画", "switch"],
};
export const optionKeys = Object.keys(fields) as (keyof Options)[];
export function describeOptions(options?: Options, sources?: Record<string, string>) {
  return optionKeys.flatMap((key) => {
    const value = options?.[key];
    if (value == null) return [];
    const text =
      typeof value === "boolean"
        ? value
          ? "开启"
          : "关闭"
        : value === ""
          ? "自动"
          : String(value);
    return [fields[key][1] + " · " + text + (sources?.[key] ? "（" + sources[key] + "）" : "")];
  });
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
        (!Number.isInteger(value) || value < field[3] || value > field[4])
      )
        return "「" + name + "」的" + field[1] + "应为 " + field[3] + " 到 " + field[4] + " 的整数";
    }
  }
  return "";
}
