import { historyScope, type HistoryBook } from "./historyScope";

export type SaveImpact = { title: string; sid?: string; notes: string[] };
type Config = Record<string, Record<string, unknown>>;

const localPlatforms = "在 Telegram、QQ 官方机器人和 Satori 等平台，";
export const historyGap =
  localPlatforms + "插件会停止保存新消息。已有记录保留，这段时间的消息不会自动补回。";
export const keepHistory = localPlatforms + "插件仍会把新消息保存在本地。";
export const pendingCount = "未满一批的计数可能清零，已保存的聊天记录保留。";

function entries(value: unknown) {
  return [
    ...new Set(
      Array.isArray(value)
        ? value
            .map(String)
            .map((s) => s.trim())
            .filter(Boolean)
        : [],
    ),
  ].sort();
}

const modeNames: Record<string, string> = {
  none: "不限制",
  inherit: "跟随上级",
  whitelist: "白名单",
  blacklist: "黑名单",
};
export const uploadNames = {
  enable_group_file_upload: "报告上传到群文件",
  enable_group_album_upload: "报告上传到群相册",
  enable_comic_album_upload: "漫画上传到群相册",
} as const;
export const uploads = Object.keys(uploadNames) as (keyof typeof uploadNames)[];

export function formatChange(oldValue: unknown, newValue: unknown) {
  const names: Record<string, string> = { image: "图片", text: "文本", html: "HTML" };
  const before = entries(oldValue),
    after = entries(newValue);
  if (JSON.stringify(before) === JSON.stringify(after)) return;
  const label = (formats: string[]) => formats.map((f) => names[f] ?? f).join("、") || "未指定";
  return label(before) + " → " + label(after) + (after.length > 1 ? "。每种格式会分别发送。" : "");
}

export function configImpacts(saved: Config, draft: Config, book?: HistoryBook): SaveImpact[] {
  const changes: SaveImpact[] = [];
  const before = saved.basic ?? {},
    after = draft.basic ?? {};
  const prior = historyScope(before, book);
  const nextScope = historyScope(after, book);
  const { mode, groups } = nextScope;
  const changedMode = prior.mode !== mode;
  const followsAccess = !changedMode && (mode === "allowed" || mode === "extra");
  for (const [section, key, title, fallback] of [
    ["basic", "group_list", "群聊权限", "none"],
    ["auto_analysis", "scheduled_group_list", "默认自动分析范围", "whitelist"],
    ["incremental", "incremental_group_list", "默认增量分析范围", "whitelist"],
  ] as const) {
    const prev = saved[section] ?? {},
      next = draft[section] ?? {};
    const from = String(prev[key + "_mode"] ?? fallback),
      to = String(next[key + "_mode"] ?? fallback);
    const old = entries(prev[key]),
      current = entries(next[key]);
    const added = current.filter((v) => !old.includes(v)),
      removed = old.filter((v) => !current.includes(v));
    const filtered = to === "whitelist" || to === "blacklist";
    const switched = from !== to;
    if (!switched && (!filtered || (!added.length && !removed.length))) continue;
    const notes: string[] = [];
    if (filtered) {
      if (added.length) notes.push("加入名单　" + added.join("、"));
      if (removed.length) notes.push("移出名单　" + removed.join("、"));
    }
    const narrows = switched
      ? to === "whitelist" || (to === "blacklist" && current.length > 0)
      : (to === "whitelist" ? removed : added).length > 0;
    const expands = switched
      ? from === "whitelist" || (from === "blacklist" && old.length > 0)
      : (to === "whitelist" ? added : removed).length > 0;
    if (section === "basic") {
      if (switched || (!current.length && to === "whitelist")) {
        if (to === "whitelist")
          notes.push(
            current.length
              ? "只有白名单里的群能手动发起分析或按计划生成日报。"
              : "白名单为空。如果配置组也没有添加群，所有群都不能手动发起分析或自动生成日报。",
          );
        else if (to === "blacklist")
          notes.push("黑名单里的群不能手动发起分析，也不会自动生成日报。");
        else notes.push("已启用插件的群都能手动发起分析。是否自动生成日报取决于各群的计划。");
      } else {
        if (narrows)
          notes.push(
            to === "whitelist"
              ? "移出的群不能再手动发起分析或自动生成日报，除非配置组仍将它们列入白名单。"
              : "加入黑名单的群不能再手动发起分析，也不会自动生成日报。",
          );
        if (expands)
          notes.push(
            to === "whitelist"
              ? "加入白名单的群能手动发起分析，也能按现有计划生成日报。"
              : "移出黑名单且未被其他规则排除的群能手动发起分析，也能按现有计划生成日报。",
          );
      }
      if (narrows && followsAccess)
        notes.push(
          localPlatforms +
            "插件会停止保存被排除群的新消息" +
            (mode === "extra" ? "，但额外保存的群除外" : "") +
            "。已有记录保留，漏掉的消息不会自动补回。",
        );
      if (expands && followsAccess)
        notes.push("新允许分析的群会保存新消息。之前漏掉的消息不会自动补回。");
    } else {
      const range =
        to === "whitelist" ? "名单内的群" : to === "blacklist" ? "名单外的群" : "通过上级筛选的群";
      if (section === "auto_analysis")
        notes.push("跟随此设置时，" + range + "会自动参与分析。基础设置中禁止分析的群除外。");
      else {
        notes.push("跟随此设置时，" + range + "按消息量分批分析。");
        if (narrows) notes.push("切回全量的群，" + pendingCount);
      }
    }
    changes.push({
      title: title + " · " + (switched ? modeNames[from] + " → " : "") + modeNames[to],
      notes,
    });
  }
  const restricted = after.group_list_mode === "whitelist" || after.group_list_mode === "blacklist";
  const added = groups.filter((g) => !prior.groups.includes(g));
  const removed = prior.groups.filter((g) => !groups.includes(g));
  const simpleSwitch =
    changedMode && [mode, prior.mode].every((m) => m === "allowed" || m === "all");
  if (simpleSwitch && restricted) {
    const scope = after.group_list_mode === "whitelist" ? "白名单外" : "黑名单内";
    changes.push({
      title: (mode === "allowed" ? "停止保存" : "开始保存") + scope + "的群消息",
      notes:
        mode === "allowed"
          ? [historyGap]
          : [
              localPlatforms +
                "插件从现在起会把这些群的新消息存到本地。以前漏掉的消息不会自动补回。",
              "这些群仍不能手动发起分析，也不会自动生成日报。",
            ],
    });
  } else if (!simpleSwitch && (changedMode || added.length || removed.length)) {
    const notes: string[] = [];
    if (changedMode) {
      notes.push(prior.label + " → " + nextScope.label);
      if (nextScope.sources.length) notes.push("已计入配置组　" + nextScope.sources.join("、"));
      if (groups.length)
        notes.push(
          (mode === "blacklist" ? "不保存" : mode === "extra" ? "额外保存" : "只保存") +
            "　" +
            groups.join("、"),
        );
    } else {
      const include = mode !== "blacklist";
      if (added.length)
        notes.push(
          (include ? (mode === "extra" ? "额外保存" : "开始保存") : "停止保存") +
            "　" +
            added.join("、"),
        );
      if (removed.length)
        notes.push(
          (include ? (mode === "extra" ? "改为跟随分析名单" : "停止保存") : "开始保存") +
            "　" +
            removed.join("、"),
        );
    }
    if (!groups.length) {
      if (mode === "whitelist") notes.push("名单为空，所有群都将停止保存新消息。");
      if (mode === "blacklist") notes.push("排除名单为空，所有启用插件的群都会保存新消息。");
      if (mode === "extra") notes.push("没有额外指定群，只保存允许分析的群。");
    }
    const mayStop = changedMode
      ? prior.mode !== "none" &&
        mode !== "all" &&
        !(mode === "blacklist" && !groups.length) &&
        !(mode === "extra" && prior.mode === "allowed")
      : (mode === "blacklist" ? added : removed).length > 0;
    if (mayStop)
      notes.push(
        "已存的消息会保留。停止保存后，新消息不会计入依赖本地记录的增量分析，后续日报可能缺少这段内容。漏掉的消息不会自动补回。",
      );
    if (
      mode !== "none" &&
      !(mode === "whitelist" && !groups.length) &&
      (changedMode || (mode === "blacklist" ? removed : added).length)
    )
      notes.push("只改变新消息的保存范围。群里能否手动分析或自动生成日报仍由群聊名单决定。");
    changes.push({ title: "本地群消息保存范围", notes });
  }
  const oldLimit = Number(before.local_history_max_messages ?? 10000);
  if (Number(after.local_history_max_messages) < oldLimit) {
    changes.push({
      title:
        "每群历史上限 · " + oldLimit + " → " + String(after.local_history_max_messages) + " 条",
      notes: ["支持此上限的宿主下次写入时可能清理最旧的消息。调高上限无法恢复。"],
    });
  }
  const oldTimes = entries(saved.auto_analysis?.auto_analysis_time ?? ["23:00"]),
    newTimes = entries(draft.auto_analysis?.auto_analysis_time ?? ["23:00"]);
  if (oldTimes.join() !== newTimes.join())
    changes.push({
      title: "默认报告时间（服务器时间）",
      notes: [
        (oldTimes.join("、") || "无") + " → " + (newTimes.join("、") || "无"),
        newTimes.length
          ? "只有跟随默认时间的群使用新时间。"
          : "跟随默认时间的群停止定时报告，消息量触发仍可运行。",
      ],
    });
  const next = draft.incremental ?? {},
    prev = saved.incremental ?? {};
  if (
    (next.incremental_report_immediately === true) !==
    (prev.incremental_report_immediately === true)
  )
    changes.push(
      next.incremental_report_immediately
        ? {
            title: "开启增量立即报告",
            notes: ["跟随此设置的增量群每完成一批就会尝试发群，不等定时时间。"],
          }
        : { title: "关闭增量立即报告", notes: ["跟随此设置的群不再每批发群，定时报告保留。"] },
    );
  if (
    (prev.incremental_min_messages ?? 300) !== (next.incremental_min_messages ?? 300) &&
    next.incremental_report_immediately === true
  )
    changes.push({
      title: "立即报告的触发频率",
      notes: [
        "跟随默认批次的增量群从每 " +
          String(prev.incremental_min_messages ?? 300) +
          " 条改为每 " +
          String(next.incremental_min_messages ?? 300) +
          " 条触发。",
      ],
    });
  const formats = formatChange(before.output_format ?? ["image"], after.output_format ?? ["image"]);
  if (formats) changes.push({ title: "默认报告格式", notes: [formats] });
  if (
    draft.daily_comic?.enable_daily_comic === true &&
    draft.daily_comic?.enable_auto_daily_comic !== false &&
    !(
      saved.daily_comic?.enable_daily_comic === true &&
      saved.daily_comic?.enable_auto_daily_comic !== false
    )
  )
    changes.push({
      title: "开启自动漫画",
      notes: ["允许自动漫画的群可能额外调用绘图服务并收到漫画。"],
    });
  for (const key of uploads)
    if (draft.qq_group_upload?.[key] === true && saved.qq_group_upload?.[key] !== true)
      changes.push({
        title: uploadNames[key],
        notes: ["支持此功能的群会额外保留一份副本，群成员可查看。"],
      });
  return changes;
}
