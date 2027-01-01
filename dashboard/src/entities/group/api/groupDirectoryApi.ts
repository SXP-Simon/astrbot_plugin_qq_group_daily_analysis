import { z } from "zod";
import { apiGet, apiPost, extractData } from "@/shared/api/bridge";
import type { components } from "@/shared/api/generated/schema";

export type DirectoryRow = components["schemas"]["GroupDirectoryItem"];
export type Directory = components["schemas"]["GroupDirectory"];
export type Command = components["schemas"]["GroupDirectoryCommand"];

const historyStatus = z.enum(["pending", "ok", "failed", "timeout", "unavailable"]).nullable();
const schema: z.ZodType<Directory> = z.object({
  issues: z
    .array(
      z.object({ platform: z.string(), code: z.enum(["timeout", "failed"]), hint: z.string() }),
    )
    .optional(),
  failed_platforms: z.array(z.string()).optional(),
  qq_platforms: z.array(z.string()),
  warnings: z.array(z.string()),
  groups: z.array(
    z.object({
      group_id: z.string().min(1),
      group_name: z.string(),
      platform: z.string().min(1),
      platform_type: z.string(),
      manual: z.boolean(),
      discovered: z.boolean(),
      plugin_enabled: z.boolean().optional(),
      allowed: z.boolean(),
      auto: z.boolean().nullable(),
      saving: z.boolean(),
      history_status: historyStatus.optional(),
      today: z.number().nullable(),
      last_at: z.number().nullable(),
    }),
  ),
});

export async function fetchDirectory(platform?: string) {
  return schema.parse(
    extractData(
      await apiGet("group-directory", { view: "compact", ...(platform ? { platform } : {}) }),
    ),
  );
}

export async function fetchHistory(targets: Pick<Command, "platform" | "group_id">[]) {
  const result = extractData(await apiPost("group-directory/history", { targets }));
  return z
    .object({
      groups: z.array(
        z.object({
          platform: z.string(),
          group_id: z.string(),
          history_status: historyStatus,
          today: z.number().nullable(),
          last_at: z.number().nullable(),
        }),
      ),
    })
    .parse(result).groups;
}

export async function updateDirectory(command: Command) {
  const result = extractData(await apiPost("group-directory/manage", command));
  if (command.action === "check") {
    return z
      .object({
        setting: z.enum([
          "all",
          "only_mention",
          "mention_and_context",
          "history_available",
          "history_empty",
          "channel_allowed",
          "privacy_on",
          "privacy_off",
          "administrator",
          "denied",
          "not_member",
          "rate_limited",
          "not_found",
          "auth_failed",
          "timeout",
          "unknown",
          "unsupported",
        ]),
        group_name: z.string(),
      })
      .parse(result);
  }
  z.object({ saved: z.literal(true) }).parse(result);
}
