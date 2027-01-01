import { z } from "zod";
import type { DirectoryRow } from "@/entities/group/api/groupDirectoryApi";
import { mockGroups } from "./groups";
import { mockConnectedPlatforms } from "./tasks";

const manual = new Set<string>();
const recovered = new Set<string>();
const attempted = new Set<string>();
const mode = () =>
  typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("groups");
const targets = z.object({
  targets: z
    .array(z.object({ platform: z.string(), group_id: z.string() }))
    .min(1)
    .max(4),
});
const settings: Record<string, string> = {
  qq_official_main: "all",
  telegram_main: "privacy_on",
  discord_main: "channel_allowed",
  lark_main: "denied",
  satori_main: "history_empty",
  aiocqhttp_main: "history_available",
};

export const directoryMock = {
  "GET group-directory": (params?: Record<string, unknown>) => {
    const scenario = mode();
    const retry = typeof params?.platform === "string" ? params.platform : "";
    if (retry) recovered.add(retry);
    const faults =
      scenario === "offline"
        ? mockConnectedPlatforms.map((item) => item.id)
        : scenario === "partial"
          ? ["onebot-02", "onebot-03"]
          : [];
    const failed = faults.filter((id) => !recovered.has(id) && (!retry || id === retry));
    const groups: DirectoryRow[] = [];
    const count = scenario === "large" || scenario === "partial" ? 500 : mockGroups.length;
    for (let i = 0; i < count; i++) {
      const base = mockGroups[i % mockGroups.length];
      const pid = base.platform;
      if (!pid || failed.includes(pid) || (retry && retry !== pid)) continue;
      const type = mockConnectedPlatforms.find((p) => p.id === pid)?.type ?? "";
      const local = ["telegram", "satori", "qq_official"].includes(type);
      const original = i < mockGroups.length;
      const id = original
        ? type === "qq_official"
          ? "EXAMPLE_QQ_OPENID"
          : base.group_id
        : type === "qq_official"
          ? "OPENID_" + i
          : type === "lark"
            ? "oc_example_" + i
            : type === "telegram"
              ? "-100" + (21000 + i)
              : String(800000 + i);
      const enabled = original || i % 23 !== 0;
      groups.push({
        platform: pid,
        group_id: id,
        group_name: !enabled ? id : original ? base.group_name : "示例群 " + (i + 1),
        platform_type: type,
        manual: false,
        discovered: true,
        plugin_enabled: enabled,
        allowed: enabled,
        auto: enabled && i % 2 === 0,
        saving: enabled && local,
        today: null,
        last_at: null,
        history_status: local && enabled ? "pending" : null,
      });
    }
    if (scenario === "partial") {
      for (const pid of recovered) {
        if (!pid.startsWith("onebot-") || (retry && retry !== pid)) continue;
        groups.push({
          platform: pid,
          platform_type: "onebot",
          group_id: "800012",
          group_name: "已恢复的测试群",
          manual: false,
          discovered: true,
          allowed: true,
          auto: false,
          saving: false,
          today: null,
          last_at: null,
        });
      }
    }
    if (!retry || retry === "qq_official_main") {
      for (const group_id of manual) {
        if (groups.some((row) => row.platform === "qq_official_main" && row.group_id === group_id))
          continue;
        groups.push({
          platform: "qq_official_main",
          platform_type: "qq_official",
          group_id,
          group_name: group_id,
          manual: true,
          discovered: false,
          allowed: true,
          auto: false,
          saving: true,
          today: null,
          last_at: null,
        });
      }
    }
    return {
      status: "ok",
      data: {
        qq_platforms: ["qq_official_main"],
        warnings: [],
        groups,
        failed_platforms: failed,
        issues: failed.map((platform) => ({
          platform,
          code: "timeout",
          hint: "示例连接超时，点击重试可模拟恢复。",
        })),
      },
    };
  },
  "POST group-directory/history": (body?: Record<string, unknown>) => {
    const { targets: batch } = targets.parse(body);
    return {
      status: "ok",
      data: {
        groups: batch.map((target) => {
          const key = JSON.stringify(target);
          const fault =
            mode() === "partial" && target.platform === "telegram_main" && !attempted.has(key);
          attempted.add(key);
          return {
            ...target,
            history_status: fault ? "timeout" : "ok",
            today: fault ? null : target.group_id.length * 3,
            last_at: fault ? null : Math.floor(Date.now() / 1000) - target.group_id.length * 30,
          };
        }),
      },
    };
  },
  "POST group-directory/manage": (body?: Record<string, unknown>) => {
    const id = String(body?.group_id);
    if (body?.action === "check")
      return {
        status: "ok",
        data: { setting: settings[String(body.platform)] ?? "history_available", group_name: id },
      };
    if (body?.action === "remove") manual.delete(id);
    if (body?.action === "register" && id !== "EXAMPLE_QQ_OPENID") manual.add(id);
    return { status: "ok", data: { saved: true } };
  },
};
