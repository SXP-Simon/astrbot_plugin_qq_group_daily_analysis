import { useState } from "react";
import {
  defaultPresentation,
  fetchAnalysisModules,
  fetchModuleCatalog,
  renderModulePreview,
  previewAnalysisModule,
  saveAnalysisModules,
  type AnalysisModule,
  type AnalysisModuleField,
  type AnalysisModulePreview,
  type AnalysisModuleSettings,
  type ModuleCatalog,
  type ModuleReportPreview,
} from "./analysisModulesApi";

const eventSample =
  "小林：周五下午三点在图书馆二楼读书交流。\n小雨：我负责主持。\n小林：下周一中午在活动室收材料，小周负责登记。\n小周：好的。";
const demoSample = "小林：周五下午三点开会。\n小雨：我来准备议程。\n小林：地点还没定。";

function makeId(prefix: "module" | "field"): string {
  const words = crypto.getRandomValues(new Uint32Array(2));
  return `${prefix}_${words[0].toString(16).padStart(8, "0")}${words[1].toString(16).padStart(8, "0")}`;
}

function makeField(label = "", kind: AnalysisModuleField["kind"] = "text"): AnalysisModuleField {
  return { key: makeId("field"), label, kind };
}

export function useAnalysisModulesViewModel() {
  const [settings, setSettings] = useState<AnalysisModuleSettings>();
  const [draft, setDraft] = useState<AnalysisModule>();
  const [sample, setSample] = useState("");
  const [preview, setPreview] = useState<AnalysisModulePreview>();
  const [busy, setBusy] = useState<"load" | "save" | "preview" | "render">();
  const [theme, setTheme] = useState("spring_festival");
  const [catalog, setCatalog] = useState<ModuleCatalog>();
  const [report, setReport] = useState<ModuleReportPreview>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [opened, setOpened] = useState(false);

  const saved = settings?.modules.find((module) => module.id === draft?.id);
  const dirty = !!draft && JSON.stringify(saved) !== JSON.stringify(draft);
  const labels = draft?.fields.map((field) => field.label.trim().toLowerCase()) ?? [];
  const valid =
    !!draft?.title.trim() &&
    !!draft.instructions.trim() &&
    !labels.includes("") &&
    new Set(labels).size === labels.length &&
    (draft.output !== "table" || draft.fields.length >= 2) &&
    (!draft.enabled || draft.groups === undefined || draft.groups.length > 0);

  async function reload() {
    if (busy) return;
    setBusy("load");
    setError("");
    setNotice("");
    try {
      setSettings(await fetchAnalysisModules());
      void loadCatalog();
      setDraft(undefined);
      setSample("");
      setPreview(undefined);
      setReport(undefined);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "读取自定义模块失败。");
    } finally {
      setBusy(undefined);
    }
  }

  async function loadCatalog() {
    try {
      setCatalog(await fetchModuleCatalog());
    } catch {
      setCatalog(undefined);
    }
  }

  function open() {
    setOpened(true);
    if (!settings && !busy) void reload();
  }

  function start(module?: AnalysisModule, example: boolean | "events" = false) {
    const events = example === "events";
    setReport(undefined);
    setError("");
    setNotice("");
    setPreview(undefined);
    setSample(events ? eventSample : example ? demoSample : "");
    setDraft(
      module ?? {
        id: makeId("module"),
        title: events ? "活动安排" : example ? "行动事项" : "",
        instructions: events
          ? "提取聊天里明确确定的每项活动，按时间、地点、负责人分别填写。没有明确的信息保持空白，不要猜测。"
          : example
            ? "仅根据聊天内容，整理明确约定的待办和还没确定的问题。不要补造人物、时间或地点。"
            : "",
        fields: events
          ? [makeField("时间"), makeField("地点"), makeField("负责人")]
          : example
            ? [makeField("已约定的待办", "list"), makeField("待确认", "list")]
            : [makeField()],
        enabled: false,
        ...(events
          ? { output: "table" as const, presentation: defaultPresentation, groups: [] }
          : {}),
      },
    );
  }

  function update(patch: Partial<AnalysisModule>) {
    setDraft((current) => (current ? { ...current, ...patch } : current));
    if ("title" in patch || "instructions" in patch || "fields" in patch || "output" in patch)
      setPreview(undefined);
    setReport(undefined);
    setNotice("");
  }

  function updateField(key: string, patch: Partial<AnalysisModuleField>) {
    if (!draft) return;
    update({
      fields: draft.fields.map((field) => (field.key === key ? { ...field, ...patch } : field)),
    });
  }

  async function persist(next: AnalysisModule | undefined) {
    if (!settings || !draft || busy) return;
    setError("");
    setNotice("");
    setBusy("save");
    try {
      const exists = settings.modules.some((module) => module.id === draft.id);
      const modules = exists
        ? settings.modules.flatMap((module) =>
            module.id === draft.id ? (next ? [next] : []) : [module],
          )
        : [...settings.modules, ...(next ? [next] : [])];
      const response = await saveAnalysisModules({ modules, revision: settings.revision });
      setSettings(response);
      setDraft(response.modules.find((module) => module.id === draft.id));
      if (!next) {
        setPreview(undefined);
        setSample("");
      }
      setNotice(
        !next
          ? "已删除模块。历史报告不受影响。"
          : next.enabled
            ? "已保存。模块将用于后续符合条件的日报。"
            : "已保存。模块未启用，不会随日报运行。",
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存自定义模块失败。");
    } finally {
      setBusy(undefined);
    }
  }

  async function runPreview() {
    if (!draft || !sample.trim() || !valid || busy) return;
    setBusy("preview");
    setError("");
    setNotice("");
    setPreview(undefined);
    setReport(undefined);
    try {
      setPreview(await previewAnalysisModule(draft, sample));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "试跑失败，请确认模型配置后重试。");
    } finally {
      setBusy(undefined);
    }
  }

  async function renderReport() {
    if (!draft || !preview || busy) return;
    setBusy("render");
    setError("");
    setReport(undefined);
    try {
      setReport(
        await renderModulePreview(preview, theme, draft.presentation ?? defaultPresentation),
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "生成样张失败，请重试。");
    } finally {
      setBusy(undefined);
    }
  }

  function updateOutput(output: "fields" | "table") {
    if (!draft) return;
    const fields =
      output === "table"
        ? draft.fields.map((field) => ({ ...field, kind: "text" as const }))
        : draft.fields;
    if (output === "table" && fields.length < 2) fields.push(makeField());
    update({ output, fields });
  }

  return {
    settings,
    draft,
    saved,
    sample,
    preview,
    busy,
    error,
    notice,
    dirty,
    valid,
    opened,
    open,
    collapse: () => setOpened(false),
    reload,
    start,
    update,
    updateField,
    persist,
    runPreview,
    renderReport,
    updateOutput,
    report,
    theme,
    catalog,
    loadCatalog,
    changeTheme: (id: string) => {
      setTheme(id);
      setReport(undefined);
    },
    dismiss: () => {
      setDraft(undefined);
      setSample("");
      setPreview(undefined);
      setReport(undefined);
      setError("");
      setNotice("");
    },
    addField: () => {
      if (draft && draft.fields.length < 6) update({ fields: [...draft.fields, makeField()] });
    },
    moveField: (index: number, delta: number) => {
      if (!draft) return;
      const target = index + delta;
      if (target < 0 || target >= draft.fields.length) return;
      const fields = [...draft.fields];
      [fields[index], fields[target]] = [fields[target], fields[index]];
      update({ fields });
    },
    removeField: (key: string) => {
      if (draft && draft.fields.length > (draft.output === "table" ? 2 : 1))
        update({ fields: draft.fields.filter((field) => field.key !== key) });
    },
    changeSample: (text: string) => {
      setSample(text);
      setPreview(undefined);
      setReport(undefined);
    },
    demoSample: draft?.output === "table" ? eventSample : demoSample,
  };
}
