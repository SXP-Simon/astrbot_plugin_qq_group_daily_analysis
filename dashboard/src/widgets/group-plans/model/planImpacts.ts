import {
  historyGap,
  keepHistory,
  pendingCount,
  type SaveImpact,
} from "@/entities/config/model/saveImpact";
import type { Row, Options } from "./useGroupPlans";

export function planImpacts(rows: Row[], limited: boolean, defaults?: Options): SaveImpact[] {
  const results: SaveImpact[] = [];
  for (const { sid, name, regular: before, effective: after } of rows) {
    const notes: string[] = [];
    if (!before.allowed && !after.allowed) continue;
    if (before.allowed !== after.allowed) {
      notes.push(
        after.allowed
          ? "恢复基础权限，可手动分析。依赖本地历史的平台无法自动补回未缓存的消息。"
          : "失去基础权限，不能再发起手动或自动分析。" + (limited ? historyGap : keepHistory),
      );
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
    if (before.volume && !after.volume) notes.push(pendingCount);
    if (
      after.volume &&
      (!before.volume ||
        before.batch !== after.batch ||
        before.immediate !== after.immediate ||
        (!newTimes.length && oldTimes.length))
    ) {
      notes.push(
        "每累计 " +
          after.batch +
          " 条消息触发增量分析。" +
          (after.immediate
            ? "每批完成后会尝试立即发群，不受定时报告时间限制。"
            : "只保存批次，不会每批发群。"),
      );
    }
    if (after.allowed) {
      const oldFormat = before.options?.output_format ?? defaults?.output_format;
      const newFormat = after.options?.output_format ?? defaults?.output_format;
      if (JSON.stringify(oldFormat) !== JSON.stringify(newFormat))
        notes.push("报告格式将改变。选择多种格式时，群里可能收到多条消息。");
      const upload = [
        "enable_group_file_upload",
        "enable_group_album_upload",
        "enable_comic_album_upload",
      ] as const;
      if (
        upload.some(
          (k) => !(before.options?.[k] ?? defaults?.[k]) && (after.options?.[k] ?? defaults?.[k]),
        )
      )
        notes.push("报告或漫画可能额外保存到群文件或群相册。");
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
