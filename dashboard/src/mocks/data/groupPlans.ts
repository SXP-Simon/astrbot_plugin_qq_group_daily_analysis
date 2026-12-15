import { historyScope, savesMessages } from "@/entities/config/model/historyScope";
import { emptyOptions as defaults } from "@/shared/api/groupOptions";
import type { components } from "@/shared/api/generated/schema";
import { mockPluginConfig } from "./configs";
import { mockGroups } from "./groups";

type Schema = components["schemas"];
const base: Schema["GroupRule"] = {
  auto: null,
  mode: null,
  times: null,
  batch: null,
  immediate: null,
};
const sessions = mockGroups.map((g) => g.platform + ":GroupMessage:" + g.group_id);
const state: Schema["GroupState"] = {
  revision: 0,
  temporary: null,
  book: {
    scopes: {
      daily: { name: "日常群", enabled: true, members: [sessions[0], sessions[2], sessions[3]] },
      dev: { name: "开发交流群", enabled: true, members: [sessions[3]] },
      test: { name: "测试群", enabled: true, members: [sessions[1]] },
    },
    profiles: [
      {
        id: "quotes",
        name: "金句日报",
        enabled: true,
        scopes: ["dev"],
        rule: { ...base, auto: true, times: ["21:30"] },
        options: {
          ...defaults,
          golden_quote_analysis_enabled: true,
          golden_quote_provider_id: "deepseek-chat",
          max_golden_quotes: 5,
          report_language: "zh-Hans",
          report_template: "HatsuneMiku",
          output_format: ["image"],
        },
      },
      {
        id: "topics",
        name: "话题日报",
        enabled: true,
        scopes: ["dev"],
        rule: { ...base, auto: true, times: ["21:30"] },
        options: {
          ...defaults,
          topic_analysis_enabled: true,
          topic_provider_id: "openai",
          max_topics: 6,
          report_language: "en",
          report_template: "ATRI",
          topic_prompt_scheme: "简明会议纪要",
        },
      },
      {
        id: "evening",
        name: "测试群晚报",
        enabled: false,
        scopes: ["test"],
        rule: { ...base, auto: true, mode: "traditional", times: ["23:00"] },
        options: { ...defaults, chat_quality_analysis_enabled: true },
      },
    ],
    plans: {
      tech: {
        name: "技术日报",
        rule: { ...base, auto: true, mode: "incremental", times: ["21:30"], batch: 300 },
        options: {
          ...defaults,
          report_template: "scrapbook",
          output_format: ["image"],
          show_report_caption: true,
        },
      },
      manual: { name: "仅手动", rule: { ...base, auto: false } },
    },
    bindings: {
      [sessions[0]]: { plan: "tech", rule: base },
      [sessions[2]]: { plan: "tech", rule: { ...base, times: ["22:00"] } },
      [sessions[1]]: { plan: "manual", rule: base },
    },
  },
};
const local = (d: Date) =>
  new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 19);

export function groupPlansMock(body?: Record<string, unknown>) {
  const cmd = body as Partial<Schema["GroupPlanRequest"]>;
  const error = (message: string) => ({ status: "error", message });
  if (cmd.action === "trial") return error("演示环境仅提供预览，不提交真实任务。");
  if (cmd.action === "save" && cmd.book) {
    state.book = cmd.book;
    state.revision++;
  }
  if (cmd.action === "restore") {
    state.temporary = null;
    state.revision++;
  }
  const now = local(new Date());
  const at = cmd.at || now.slice(0, 16);
  const scope = state.book?.scopes?.[cmd.scope ?? ""];
  let temp = state.temporary;
  if (temp && temp.until * 1000 <= Date.now()) temp = null;
  if (
    scope &&
    ["preview", "activate"].includes(cmd.action ?? "") &&
    (cmd.kind === "slot" || cmd.kind === "duration")
  ) {
    if (temp) return error("请先恢复正在调试的范围");
    const slot = cmd.kind === "slot";
    const until = Date.parse(slot ? at : (cmd.until ?? ""));
    if (!Number.isFinite(until) || until <= Date.now()) return error("请选择将来的时间");
    temp = {
      name: scope.name,
      members: scope.members,
      slot: slot ? at : "",
      pause: !!cmd.pause,
      exclusive: slot || !!cmd.exclusive,
      rule: { ...base, ...cmd.rule, auto: true },
      options: cmd.options,
      until: until / 1000 + (slot ? 60 : 0),
    };
    if (cmd.action === "activate") {
      state.temporary = temp;
      state.revision++;
    }
  }
  const checkRules = cmd.action === "preview" && cmd.book && !cmd.at;
  const active = !checkRules && temp && Date.parse(at) < temp.until * 1000 ? temp : null;
  const candidate = cmd.action === "preview" && cmd.book ? cmd.book : state.book;
  const rows = [
    ...new Set([
      ...sessions,
      ...Object.keys(candidate?.bindings ?? {}),
      ...Object.values(candidate?.scopes ?? {}).flatMap((s) => s.members),
      ...Object.keys(state.book?.bindings ?? {}),
      ...Object.values(state.book?.scopes ?? {}).flatMap((s) => s.members),
    ]),
  ].map((sid) => {
    function resolve(live: boolean) {
      const book = live ? candidate : state.book;
      const binding = book?.bindings?.[sid];
      const plan = book?.plans?.[binding?.plan ?? ""];

      const conflicts: Record<string, string[]> = {};
      const sources: Record<string, string> = {};
      const member = active?.members.includes(sid);
      const matches = (book?.profiles ?? []).filter(
        (p) =>
          p.enabled &&
          p.scopes.some((id) => {
            const range = book?.scopes?.[id];
            return range?.enabled && range.members.includes(sid);
          }),
      );
      const groups = matches.filter(
        (p) =>
          !p.include?.length ||
          p.include.some((key) => !key.startsWith("history_")) ||
          Object.values({ ...p.rule, ...p.options }).some((v) => v != null),
      );
      const config = mockPluginConfig.config;
      const { mode: historyMode, groups: historyList, key } = historyScope(config.basic);
      const inHistoryList =
        historyList.includes(sid) ||
        historyList.includes(sid.split(":").slice(2).join(":")) ||
        (!!key && matches.some((p) => p.include?.includes(key)));
      function listed(
        section: "basic" | "auto_analysis" | "incremental",
        key: string,
        fallback: string,
      ) {
        const mode = config[section]?.[key + "_mode"] ?? fallback;
        if (mode === "none" || mode === "inherit") return true;
        const list = config[section]?.[key];
        const match =
          groups.some((g) => g.include?.includes(section)) ||
          (Array.isArray(list) &&
            list.some((item) => [sid, sid.split(":")[2]].includes(String(item).trim())));
        return mode === "whitelist" ? match : !match;
      }
      const allowed = listed("basic", "group_list", "none");
      const scheduled = allowed && listed("auto_analysis", "scheduled_group_list", "whitelist");
      const incremental =
        listed("incremental", "incremental_group_list", "whitelist") &&
        (scheduled ||
          (groups.length && config.incremental?.incremental_group_list_mode !== "inherit"));
      const enabled =
        groups.some((p) => p.rule?.auto) ||
        ((plan?.rule.auto ?? scheduled) && groups[0]?.rule?.auto !== false);
      const automatic = groups.filter((p) => enabled && p.rule?.auto !== false);
      const timed = automatic.filter((p) => p.rule?.times != null);
      const clocks = [...new Set(automatic.flatMap((p) => p.rule?.times ?? []))].sort();
      const selected =
        checkRules && automatic.some((p) => p.rule?.mode === "incremental")
          ? automatic.filter((p) => p.rule?.mode !== "traditional")
          : !checkRules && clocks.includes(at.slice(-5))
            ? automatic.filter((p) => p.rule?.times == null || p.rule.times.includes(at.slice(-5)))
            : automatic.length
              ? automatic
              : groups;
      const options = { ...defaults };
      const providers: Record<string, string> = {
        topic_analysis_enabled: "topic_provider_id",
        golden_quote_analysis_enabled: "golden_quote_provider_id",
        chat_quality_analysis_enabled: "quality_provider_id",
        user_title_analysis_enabled: "user_title_provider_id",
      };
      for (const p of selected) {
        const values = { ...p.options };
        if (values.report_template && values.report_template_pool == null)
          values.report_template_pool = [];
        for (const [key, provider] of Object.entries(providers)) {
          if (
            values[key as keyof typeof defaults] === true &&
            values.llm_provider_id != null &&
            values[provider as keyof typeof defaults] == null
          )
            Object.assign(values, { [provider]: values.llm_provider_id });
        }
        for (const key of Object.keys(defaults) as (keyof typeof defaults)[]) {
          const value = values[key];
          if (
            value != null &&
            options[key] != null &&
            JSON.stringify(options[key]) !== JSON.stringify(value)
          ) {
            (conflicts[key] ??= []).push(providers[key] && value === true ? sources[key] : p.name);
          }
          if (
            value != null &&
            (options[key] == null || (providers[key] && value === true && options[key] === false))
          ) {
            Object.assign(options, { [key]: value });
            sources[key] = p.name;
          }
        }
      }
      const layers: [string, Partial<typeof defaults> | undefined][] = [
        [plan?.name ?? "", plan?.options],
        ["", { ...options }],
        ["本群", binding?.options],
        [
          "临时",
          live && member && (!active?.slot || active.slot === at) ? active?.options : undefined,
        ],
        [
          "试跑",
          live && cmd.kind === "trial" && scope?.members.includes(sid) ? cmd.options : undefined,
        ],
      ];
      const groupSources = { ...sources };
      Object.assign(options, defaults);
      for (const [name, layer] of layers) {
        if (!layer) continue;
        const values = { ...layer };
        if (values.report_template && values.report_template_pool == null)
          values.report_template_pool = [];
        for (const key of Object.keys(defaults) as (keyof typeof defaults)[]) {
          const value = values[key];
          if (value == null) continue;
          if (options[key] != null && JSON.stringify(options[key]) !== JSON.stringify(value))
            (conflicts[key] ??= []).push(sources[key]);
          Object.assign(options, { [key]: value });
          sources[key] = name || groupSources[key] || groupSources.report_template;
        }
      }
      function field<K extends keyof typeof base>(
        key: K,
        fallback: NonNullable<(typeof base)[K]>,
      ): NonNullable<(typeof base)[K]> {
        const rule = live && member && !active?.slot ? active?.rule : undefined;
        const layers: [string, typeof base | undefined][] = [
          ["临时", rule],
          ["本群", binding?.rule],
        ];
        if (timed.length)
          layers.push([timed.map((p) => p.name).join("、"), { ...base, times: clocks }]);
        const enabled = automatic.filter((p) => p.rule?.auto);
        if (enabled.length)
          layers.push([enabled.map((p) => p.name).join("、"), { ...base, auto: true }]);
        for (const p of selected) layers.push([p.name, p.rule]);
        if (plan) layers.push([plan.name, plan.rule]);
        for (const [name, layer] of layers) {
          const value = layer?.[key];
          if (value != null) {
            sources[key] = name;
            return value;
          }
        }
        sources[key] = "插件默认";
        return fallback;
      }
      const slot = live && active?.slot === at;
      const timesConfig = config.auto_analysis?.auto_analysis_time;
      const auto = field("auto", scheduled),
        times = field("times", Array.isArray(timesConfig) ? timesConfig.map(String) : ["23:00"]),
        mode = field("mode", incremental ? "incremental" : "traditional");
      const paused = !!(live && !member && (slot || (active?.exclusive && !active.slot)));
      return {
        allowed,
        save_history: savesMessages(historyMode, allowed, inHistoryList),
        profiles: selected.map((p) => p.name),
        options,
        conflicts,
        auto: slot && member ? true : auto,
        times: slot && member ? [at.slice(-5)] : times,
        mode,
        batch: field("batch", Number(config.incremental?.incremental_min_messages ?? 300)),
        immediate: field("immediate", config.incremental?.incremental_report_immediately === true),
        sources: slot && member ? { ...sources, auto: "仅下一轮", times: "仅下一轮" } : sources,
        paused,
        volume: allowed && auto && mode === "incremental" && !(live && active?.pause && !member),
        due: allowed && (slot ? !!member : !paused && auto && times.includes(at.slice(-5))),
      };
    }
    return {
      sid,
      name: mockGroups[sessions.indexOf(sid)]?.group_name ?? sid.split(":")[2],
      online: sessions.includes(sid),
      running: false,
      regular: resolve(false),
      effective: resolve(true),
      selected: cmd.kind !== "regular" && !!scope?.members.includes(sid),
    };
  });
  return {
    status: "ok",
    data: structuredClone({
      state,
      rows,
      now,
      until: temp ? local(new Date(temp.until * 1000)).slice(0, 16) : "",
      defaults: {
        ...defaults,
        report_language: "auto",
        output_format: ["image"],
        llm_retries: 2,
        analysis_days: 1,
        max_messages: 1000,
        report_template: "HatsuneMiku",
        enable_group_album_upload: false,
      },
      queued: [],
    } satisfies Schema["GroupPlanResponse"]),
  };
}
