import {
  formatChange,
  uploads,
  uploadNames,
  historyGap,
  keepHistory,
  pendingCount,
  type SaveImpact,
} from "@/entities/config/model/saveImpact";
import { historyScope, savesMessages } from "@/entities/config/model/historyScope";
import type { Row, Options } from "./useGroupPlans";

export function planImpacts(
  rows: Row[],
  history: ReturnType<typeof historyScope>,
  defaults?: Options,
): SaveImpact[] {
  const results: SaveImpact[] = [];
  for (const { sid, name, regular: before, effective: after } of rows) {
    const notes: string[] = [];
    if (before.allowed !== after.allowed || before.save_history !== after.save_history) {
      const listed =
        history.groups.includes(sid) || history.groups.includes(sid.split(":").slice(2).join(":"));
      const saves = after.save_history ?? savesMessages(history.mode, after.allowed, listed);
      const wasSaving = before.save_history ?? savesMessages(history.mode, before.allowed, listed);
      if (before.allowed !== after.allowed)
        notes.push(
          after.allowed
            ? "这个群现在可以手动发起分析。"
            : "这个群不能再手动发起分析，也不会自动生成日报。",
        );
      if (saves !== wasSaving) {
        notes.push(
          saves
            ? "在 Telegram、QQ 官方机器人和 Satori 等平台，插件开始在本地保存新消息。此前未保存的消息不会自动补回。"
            : historyGap,
        );
        if (before.allowed === after.allowed)
          notes.push(
            after.allowed
              ? saves
                ? "单独开启保存不会触发分析或发群。"
                : "仍允许分析，但依赖本地记录的日报可能缺少这段内容。"
              : "这个群仍不能手动分析，也不会自动生成日报。",
          );
      } else if (saves && !after.allowed) notes.push(keepHistory);
      else if (!saves && after.allowed)
        notes.push("本地仍不保存这个群的新消息，依赖本地记录的日报可能缺少内容。");
    }
    if (!before.allowed && !after.allowed) {
      if (notes.length) results.push({ sid, title: name, notes });
      continue;
    }
    const oldTimes = before.allowed && before.auto ? [...before.times].sort() : [];
    const newTimes = after.allowed && after.auto ? [...after.times].sort() : [];
    if (oldTimes.join() !== newTimes.join()) {
      notes.push(
        "定时报告（服务器时间） " +
          (oldTimes.join("、") || "无") +
          " → " +
          (newTimes.join("、") || "无") +
          "。" +
          (newTimes.length ? "满足分析条件后会尝试向群里发送报告。" : ""),
      );
    }
    if (before.volume && !after.volume) notes.push("停止按消息量分批分析。" + pendingCount);
    if (after.volume && (!before.volume || before.batch !== after.batch)) {
      notes.push(
        before.volume
          ? "每批消息数　" + before.batch + " → " + after.batch + " 条。"
          : "开始按消息量分析，每 " + after.batch + " 条一批。",
      );
    }
    if (
      after.volume &&
      (!before.volume ||
        before.immediate !== after.immediate ||
        (after.immediate && !newTimes.length && oldTimes.length))
    ) {
      notes.push(
        after.immediate
          ? "每批完成后会尝试立即发群，不受定时报告时间限制。"
          : "每批只保存分析结果，不立即发群。",
      );
    }
    if (after.allowed) {
      const oldFormat = before.options?.output_format ?? defaults?.output_format;
      const newFormat = after.options?.output_format ?? defaults?.output_format;
      const formats = formatChange(oldFormat, newFormat);
      if (formats) notes.push("报告格式　" + formats);
      for (const key of uploads) {
        if (
          !(before.options?.[key] ?? defaults?.[key]) &&
          (after.options?.[key] ?? defaults?.[key])
        )
          notes.push("开启" + uploadNames[key] + "，群成员可查看副本。");
      }
      if (
        !(before.options?.enable_auto_daily_comic ?? defaults?.enable_auto_daily_comic) &&
        (after.options?.enable_auto_daily_comic ?? defaults?.enable_auto_daily_comic)
      )
        notes.push("漫画功能开启且群有权限时，分析后可能额外生成并发送漫画。");
    }
    if (notes.length) results.push({ sid, title: name, notes });
  }
  return results;
}
