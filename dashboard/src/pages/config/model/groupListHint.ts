/** 只解释当前表单的默认名单，不推测计划覆盖后的最终调度结果。 */
export function groupListHint(field: string, mode: unknown, entries: unknown): string | undefined {
  const empty = !Array.isArray(entries) || entries.length === 0;
  switch (field) {
    case "group_list_mode":
      if (mode === "none") return "所有群都通过基础权限检查。下方名单仍会保存，目前不参与筛选。";
      if (mode === "whitelist")
        return empty
          ? "手填白名单为空，没有配置组补充名单时，所有群都无法通过基础权限检查。请先添加允许使用的群。"
          : "只有名单内的群能使用群聊分析。计划和临时调试也必须遵守这项限制。";
      if (mode === "blacklist")
        return empty
          ? "手填黑名单为空，没有配置组补充名单时，所有群都通过基础权限检查。"
          : "名单内的群不能使用群聊分析，绑定计划也不会解除限制。";
      break;
    case "scheduled_group_list_mode":
      if (mode === "inherit")
        return "通过基础权限检查的群默认自动参与。下方名单仍会保存，目前不参与筛选。";
      if (mode === "whitelist")
        return empty
          ? "手填白名单为空，没有配置组补充名单时，默认没有群自动参与。计划中已开启自动参与的群仍按计划运行。"
          : "通过基础权限检查后，只有名单内的群默认自动参与。";
      if (mode === "blacklist")
        return empty
          ? "手填黑名单为空，没有配置组补充名单时，通过基础权限检查的群默认都自动参与。"
          : "名单内的群默认不自动参与。其余群仍需通过基础权限检查。";
      break;
    case "incremental_group_list_mode":
      if (mode === "inherit")
        return "定时名单中的群默认都用增量分析。下方名单仍会保存，目前不参与筛选。";
      if (mode === "whitelist")
        return empty
          ? "手填白名单为空，没有配置组补充名单时，默认使用全量分析。计划中已选增量的群仍会分批分析。"
          : "在定时名单允许的群中，只有下方列出的群默认用增量，其他群用全量。";
      if (mode === "blacklist")
        return empty
          ? "手填黑名单为空，没有配置组补充名单时，定时名单允许的群默认都用增量分析。"
          : "在定时名单允许的群中，下方列出的群默认用全量，其余群用增量。";
      break;
    case "comic_group_list_mode":
      if (mode === "inherit")
        return "自动漫画跟随报告权限，手动生成检查基础群权限。下方名单仍会保存，目前不参与筛选。";
      if (mode === "whitelist")
        return empty
          ? "手填白名单为空，没有配置组补充名单时，所有群都不能生成漫画。"
          : "只有名单内的群可以生成漫画。此设置不影响报告。";
      if (mode === "blacklist")
        return empty
          ? "手填黑名单为空，没有配置组补充名单时，漫画名单不排除任何群。"
          : "名单内的群不能生成漫画。此设置不影响报告。";
  }
}
