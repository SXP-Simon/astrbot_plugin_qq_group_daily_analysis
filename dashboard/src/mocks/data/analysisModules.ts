import type { AnalysisModuleSettings } from "@/features/manage-analysis-modules/model/analysisModulesApi";

let stored: AnalysisModuleSettings = { modules: [], revision: "0" };

export const analysisModuleMockHandlers = {
  "GET config/analysis-modules/catalog": () => ({
    status: "ok",
    data: {
      themes: [
        { id: "spring_festival", label: "春节特供", after_topics: true },
        { id: "simple", label: "极简", after_topics: true },
        { id: "hack", label: "黑客赛博", after_topics: false },
      ],
    },
  }),
  "POST config/analysis-modules/render": (body?: Record<string, unknown>) => {
    const presentation = body?.presentation;
    const after =
      presentation &&
      typeof presentation === "object" &&
      "placement" in presentation &&
      presentation.placement === "after_topics" &&
      body?.theme !== "hack";
    return {
      status: "ok",
      data: {
        html: "<!doctype html><html><head></head><body><h1>演示模式</h1><p>连接真实插件后会生成报告成品。</p></body></html>",
        typst_data_url: null,
        typst_error: "演示模式不运行 Typst。",
        placement: after ? "after_topics" : "before_footer",
      },
    };
  },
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
    if ("output" in module && module.output === "table") {
      const columns = module.fields.map((field: unknown) =>
        field && typeof field === "object" && "label" in field && typeof field.label === "string"
          ? field.label
          : "示例字段",
      );
      const sample = ["周五下午三点", "图书馆二楼", "小雨"];
      return {
        status: "ok",
        data: {
          result: {
            id: module.id,
            title: module.title,
            fields: [],
            table: { columns, rows: [columns.map((_, index) => sample[index] ?? "")] },
          },
        },
      };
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
