import type { components } from "@/shared/api/generated/schema";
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
      test: { name: "测试群", enabled: true, members: [sessions[1]] },
    },
    plans: {
      tech: {
        name: "技术日报",
        rule: { ...base, auto: true, mode: "incremental", times: ["21:30"], batch: 300 },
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
      until: until / 1000 + (slot ? 60 : 0),
    };
    if (cmd.action === "activate") {
      state.temporary = temp;
      state.revision++;
    }
  }
  const active = temp && Date.parse(at) < temp.until * 1000 ? temp : null;
  const rows = [
    ...new Set([
      ...sessions,
      ...Object.keys(state.book?.bindings ?? {}),
      ...Object.values(state.book?.scopes ?? {}).flatMap((s) => s.members),
    ]),
  ].map((sid) => {
    const binding = state.book?.bindings?.[sid];
    const plan = state.book?.plans?.[binding?.plan ?? ""];
    function resolve(live: boolean) {
      const sources: Record<string, string> = {};
      const member = active?.members.includes(sid);
      function field<K extends keyof typeof base>(
        key: K,
        fallback: NonNullable<(typeof base)[K]>,
      ): NonNullable<(typeof base)[K]> {
        const rule = live && member && !active?.slot ? active?.rule : undefined;
        sources[key] =
          rule?.[key] != null
            ? "临时"
            : binding?.rule?.[key] != null
              ? "本群"
              : plan?.rule[key] != null
                ? plan.name
                : "插件默认";
        return rule?.[key] ?? binding?.rule?.[key] ?? plan?.rule[key] ?? fallback;
      }
      const slot = live && active?.slot === at;
      const auto = field("auto", true),
        times = field("times", ["23:00"]),
        mode = field("mode", "traditional");
      const paused = !!(live && !member && (slot || (active?.exclusive && !active.slot)));
      return {
        allowed: true,
        auto: slot && member ? true : auto,
        times: slot && member ? [at.slice(-5)] : times,
        mode,
        batch: field("batch", 300),
        immediate: field("immediate", false),
        sources: slot && member ? { ...sources, auto: "仅下一轮", times: "仅下一轮" } : sources,
        paused,
        volume: auto && mode === "incremental" && !(live && active?.pause && !member),
        due: slot ? !!member : !paused && auto && times.includes(at.slice(-5)),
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
      queued: [],
    } satisfies Schema["GroupPlanResponse"]),
  };
}
