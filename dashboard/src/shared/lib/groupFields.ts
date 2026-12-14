import type { components } from "@/shared/api/generated/schema";
type Options = components["schemas"]["GroupOptions"];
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
  daily_comic: [
    "每日群漫画",
    "仅使用已启用的角色与画风。指定角色或画风后优先采用指定项，仍需开启全局漫画并通过漫画名单。",
  ],
  report: [
    "报告与模板",
    "固定模板会停用继承的随机池。选择多个候选模板后，每次从兼容的模板中抽取一个。报告语言需模板支持。",
  ],
  platform: ["平台投递", "仅对对应平台生效，其他平台的发送方式保持不变。"],
  prompts: [
    "提示词方案",
    "先在提示词模板里保存命名方案，再为不同群选用。方案删除后沿用当前全局正文。",
  ],
  qq_group_upload: ["群文件与相册", "群文件夹和相册均指目标群内的名称，需机器人有上传权限。"],
  html: ["HTML 报告", "仅输出 HTML 时生效。发送外链前，请先在全局配置中设置可访问的报告地址。"],
} as const;
export type Category = keyof typeof categories;
type Field =
  | [
      Category,
      string,
      "switch" | "model" | "persona" | "scheme" | "text" | "template" | "pool" | "formats",
    ]
  | [Category, string, "choice", Record<string, string>]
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
  enable_user_card: ["basic", "显示群名片", "switch"],
  enable_runtime_metrics: ["basic", "显示运行指标", "switch"],
  enable_analysis_reply: ["basic", "回复分析指令", "switch"],
  show_report_caption: ["basic", "附带报告说明", "switch"],
  qq_official_show_overview: ["platform", "QQ官方机器人显示概览", "switch"],
  telegram_send_image_as_file: ["platform", "Telegram以文件发送图片", "switch"],
  output_format: ["report", "输出格式", "formats"],
  report_template: ["report", "固定模板", "template"],
  report_template_pool: ["report", "随机模板池", "pool"],
  report_language: [
    "report",
    "报告语言",
    "choice",
    { auto: "跟随模板", "zh-Hans": "简体中文", "zh-Hant": "繁体中文", en: "英语", ja: "日语" },
  ],
  profile_display_mode: [
    "report",
    "人格标签",
    "choice",
    { mbti: "MBTI", sbti: "SBTI", acgti: "ACGTI" },
  ],
  profile_image_size_mode: [
    "report",
    "人格背景图",
    "choice",
    { contain: "完整显示", cover: "铺满裁剪" },
  ],
  profile_image_opacity: ["report", "背景图不透明度", "number", 0, 1],
  incremental_fallback_enabled: ["incremental", "无批次时回退普通分析", "switch"],
  llm_fallback_policy: [
    "llm",
    "模型降级",
    "choice",
    { default: "按插件规则", primary: "仅回退主模型", host: "允许宿主备用模型", off: "不切换模型" },
  ],
  topic_prompt_scheme: ["prompts", "话题方案", "scheme"],
  user_title_prompt_scheme: ["prompts", "群友称号方案", "scheme"],
  golden_quote_v2_prompt_scheme: ["prompts", "金句方案", "scheme"],
  quality_v2_prompt_scheme: ["prompts", "质量分析方案", "scheme"],
  quality_summary_prompt_scheme: ["prompts", "质量汇总方案", "scheme"],
  comic_character_name: ["daily_comic", "漫画角色", "scheme"],
  random_daily_comic_character: ["daily_comic", "每日随机角色", "switch"],
  comic_style_name: ["daily_comic", "指定画风", "scheme"],
  comic_style_mode: [
    "daily_comic",
    "画风轮换",
    "choice",
    {
      fixed: "固定",
      sequential: "依次切换",
      daily_sequential: "每天依次切换",
      random: "随机",
      daily_random: "每日随机",
      shuffle: "洗牌",
    },
  ],
  comic_style_scope: [
    "daily_comic",
    "轮换进度",
    "choice",
    { global: "所有群共用", group: "每群独立" },
  ],
  enable_group_file_upload: ["qq_group_upload", "上传群文件", "switch"],
  group_file_folder: ["qq_group_upload", "群文件夹", "text"],
  enable_group_album_upload: ["qq_group_upload", "上传报告到相册", "switch"],
  group_album_name: ["qq_group_upload", "报告相册", "text"],
  group_album_strict_mode: ["qq_group_upload", "严格匹配相册", "switch"],
  enable_comic_album_upload: ["qq_group_upload", "上传漫画到相册", "switch"],
  comic_album_name: ["qq_group_upload", "漫画相册", "text"],
  html_only_url: ["html", "仅发送外链", "switch"],
};
export const optionKeys = Object.keys(fields) as (keyof Options)[];
export function describeOptions(options?: Options, sources?: Record<string, string>) {
  return optionKeys.flatMap((key) => {
    const value = options?.[key];
    if (value == null) return [];
    const field = fields[key];
    const text =
      field[2] === "choice"
        ? (field[3][String(value)] ?? String(value))
        : Array.isArray(value)
          ? value.join("、") || "不轮换"
          : typeof value === "boolean"
            ? value
              ? "开启"
              : "关闭"
            : value === ""
              ? "自动"
              : String(value);
    return [fields[key][1] + " · " + text + (sources?.[key] ? "（" + sources[key] + "）" : "")];
  });
}
