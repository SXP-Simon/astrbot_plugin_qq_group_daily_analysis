import type { AnalysisModuleSettings } from "@/features/manage-analysis-modules/model/analysisModulesApi";

let stored: AnalysisModuleSettings = { modules: [], revision: "0" };

export const analysisModuleMockHandlers = {
  "GET config/analysis-modules": () => ({ status: "ok", data: stored }),
  "POST config/analysis-modules": (body?: Record<string, unknown>) => {
    if (body?.revision !== stored.revision) {
      return { status: "error", message: "模块配置已更新，请重新读取后再保存。" };
    }
    if (!Array.isArray(body.modules)) return { status: "error", message: "模块配置格式无效。" };
    stored = { modules: body.modules, revision: String(Number(stored.revision) + 1) };
    return { status: "ok", data: stored };
  },
  "POST config/analysis-modules/preview": (body?: Record<string, unknown>) => {
    const module = body?.module;
    if (
      !module ||
      typeof module !== "object" ||
      !("id" in module) ||
      !("title" in module) ||
      !("fields" in module) ||
      !Array.isArray(module.fields)
    ) {
      return { status: "error", message: "模块或样例未填写完整。" };
    }
    return {
      status: "ok",
      data: {
        result: {
          id: module.id,
          title: module.title,
          fields: module.fields.map((field: unknown) => {
            if (field && typeof field === "object" && "label" in field && "kind" in field) {
              return {
                label: field.label,
                value:
                  field.kind === "list"
                    ? ["（模拟）周五下午三点开会", "（模拟）小雨准备议程"]
                    : "（模拟）会议地点待确认",
              };
            }
            return { label: "示例", value: "（模拟）暂无结果" };
          }),
        },
      },
    };
  },
};
