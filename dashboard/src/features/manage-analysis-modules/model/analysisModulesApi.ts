import { z } from "zod";
import type { components } from "@/shared/api/generated/schema";
import { apiGet, apiPost, extractData } from "@/shared/api/bridge";

const identifier = z.string().regex(/^[a-z][a-z0-9_-]{0,39}$/);
const fieldLabel = z.string().trim().min(1, "请输入字段名").max(40);
const fieldSchema = z.object({
  key: identifier,
  label: fieldLabel,
  kind: z.enum(["text", "list"]),
});
const moduleSchema = z.object({
  id: identifier,
  title: z.string().trim().min(1, "请输入模块名称").max(40),
  instructions: z.string().trim().min(1, "请告诉模型要分析什么").max(1000),
  enabled: z.boolean(),
  fields: z.array(fieldSchema).min(1).max(6),
});
const settingsSchema = z.object({
  modules: z.array(moduleSchema).max(5),
  revision: z.string().min(1),
});
const previewSchema = z.object({
  result: z.object({
    id: identifier,
    title: z.string(),
    fields: z.array(
      z.object({ label: z.string(), value: z.union([z.string(), z.array(z.string())]) }),
    ),
  }),
});

export type AnalysisModule = components["schemas"]["AnalysisModule"];
export type AnalysisModuleField = AnalysisModule["fields"][number];
export type AnalysisModuleSettings = components["schemas"]["AnalysisModuleList"];
export type AnalysisModulePreview = components["schemas"]["AnalysisModulePreview"]["result"];

export async function fetchAnalysisModules(): Promise<AnalysisModuleSettings> {
  return readSettings(await apiGet("config/analysis-modules"));
}

function readSettings(response: unknown): AnalysisModuleSettings {
  const parsed = settingsSchema.safeParse(extractData(response));
  if (!parsed.success) throw new Error("没有读到模块配置，请确认后台已升级后重试。");
  return parsed.data;
}

export async function saveAnalysisModules(
  settings: AnalysisModuleSettings,
): Promise<AnalysisModuleSettings> {
  return readSettings(await apiPost("config/analysis-modules", settingsSchema.parse(settings)));
}

export async function previewAnalysisModule(
  module: AnalysisModule,
  sample: string,
): Promise<AnalysisModulePreview> {
  const parsed = previewSchema.safeParse(
    extractData(
      await apiPost("config/analysis-modules/preview", {
        module: moduleSchema.parse(module),
        sample: sample.trim(),
      }),
    ),
  );
  if (!parsed.success) throw new Error("没有收到预览结果，请检查模型设置后重试。");
  return parsed.data.result;
}
