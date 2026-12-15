export type SaveImpact = { title: string; sid?: string; notes: string[] };
type Config = Record<string, Record<string, unknown>>;

export const historyGap =
  "Telegram、QQ 官方机器人和 Satori 等依赖本地历史的平台会漏存这段消息。已有记录不会因此删除，重新放行后也不会自动补回，后续报告可能缺少内容。";
export const keepHistory =
  "宿主仍启用插件时，未获分析权限的群也可能继续写入本地历史。缓存消息不会授予分析权限。";
export const pendingCount = "退出增量分析的群可能清空未满一批的计数，已存聊天记录不受影响。";

function listKey(value: unknown) {
  return JSON.stringify(
    [
      ...new Set(
        Array.isArray(value)
          ? value
              .map(String)
              .map((s) => s.trim())
              .filter(Boolean)
          : [],
      ),
    ].sort(),
  );
}

export function configImpacts(saved: Config, draft: Config): SaveImpact[] {
  const changes: SaveImpact[] = [];
  const before = saved.basic ?? {},
    after = draft.basic ?? {};
  function listChanged(section: string, key: string, fallback: string) {
    const prev = saved[section] ?? {},
      next = draft[section] ?? {};
    const mode = next[key + "_mode"] ?? fallback;
    return (
      (prev[key + "_mode"] ?? fallback) !== mode ||
      ((mode === "whitelist" || mode === "blacklist") && listKey(prev[key]) !== listKey(next[key]))
    );
  }
  const permission = listChanged("basic", "group_list", "none");
  const limited = after.persist_only_allowed_groups === true;
  const restricted = after.group_list_mode === "whitelist" || after.group_list_mode === "blacklist";
  if (permission || (restricted && limited !== (before.persist_only_allowed_groups === true))) {
    const notes: string[] = [];
    if (after.group_list_mode === "whitelist" && listKey(after.group_list) === "[]")
      notes.push("手填白名单为空。如果没有启用的配置组补充基础名单，所有群都将无法分析。");
    if (permission && !notes.length)
      notes.push("新放行的群可按现有计划自动分析和发群。被排除的群将不能发起手动或自动分析。");
    if (restricted)
      notes.push(limited ? "未通过基础权限的群将停止缓存新消息。" + historyGap : keepHistory);
    changes.push({
      title: permission
        ? "群聊权限与消息缓存"
        : limited
          ? "仅缓存允许分析的群"
          : "扩大消息缓存范围",
      notes,
    });
  }
  if (
    Number(after.local_history_max_messages) < Number(before.local_history_max_messages ?? 10000)
  ) {
    changes.push({
      title: "缩短本地历史",
      notes: [
        "支持历史上限的宿主在后续写入时可能清理每群超过 " +
          String(after.local_history_max_messages) +
          " 条的旧消息。调高上限无法恢复已清理的记录。",
      ],
    });
  }
  const scheduled = listChanged("auto_analysis", "scheduled_group_list", "whitelist");
  const incremental = listChanged("incremental", "incremental_group_list", "whitelist");
  const notes: string[] = [];
  if (scheduled) notes.push("定时名单会改变默认自动参与范围。计划或单群设置可单独指定参与方式。");
  if (
    listKey(saved.auto_analysis?.auto_analysis_time) !==
    listKey(draft.auto_analysis?.auto_analysis_time)
  )
    notes.push("跟随默认时间的群将使用新时间。清空时间只停止定时报告，消息量触发仍可能运行。");
  if (incremental) notes.push("增量名单会改变默认分析方式。进入增量的群将按消息量分批分析。");
  const next = draft.incremental ?? {},
    prev = saved.incremental ?? {};
  if (
    (next.incremental_report_immediately === true) !==
    (prev.incremental_report_immediately === true)
  )
    notes.push(
      next.incremental_report_immediately
        ? "跟随此项的增量群每完成一批就会尝试发群，无需等到报告时间。只想测试时，请使用「预览与调试」。"
        : "跟随此项的增量群不再每批立即发群，定时报告仍按计划执行。",
    );
  if (permission || scheduled || incremental) notes.push(pendingCount);
  if (
    (prev.incremental_min_messages ?? 300) !== (next.incremental_min_messages ?? 300) &&
    next.incremental_report_immediately === true
  )
    notes.push("调整每批消息数会改变立即报告的触发频率。");
  if (notes.length) changes.push({ title: "自动分析与报告", notes });
  const delivery: string[] = [];
  if (listKey(before.output_format ?? ["image"]) !== listKey(after.output_format ?? ["image"]))
    delivery.push("跟随默认格式的群将使用新格式。同一份报告选择多种格式时，群里可能收到多条消息。");
  if (
    draft.daily_comic?.enable_daily_comic === true &&
    draft.daily_comic?.enable_auto_daily_comic !== false &&
    !(
      saved.daily_comic?.enable_daily_comic === true &&
      saved.daily_comic?.enable_auto_daily_comic !== false
    )
  )
    delivery.push("允许自动漫画的群可能额外调用绘图服务并收到漫画。");
  if (
    ["enable_group_file_upload", "enable_group_album_upload", "enable_comic_album_upload"].some(
      (k) => draft.qq_group_upload?.[k] === true && saved.qq_group_upload?.[k] !== true,
    )
  )
    delivery.push("支持上传的平台可能将报告或漫画另存到群文件或群相册，群成员可查看。");
  if (delivery.length) changes.push({ title: "群里可见的内容", notes: delivery });
  return changes;
}
