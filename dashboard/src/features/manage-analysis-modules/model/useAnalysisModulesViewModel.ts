import { useState } from "react";
import {
  fetchAnalysisModules,
  previewAnalysisModule,
  saveAnalysisModules,
  type AnalysisModule,
  type AnalysisModuleField,
  type AnalysisModulePreview,
  type AnalysisModuleSettings,
} from "./analysisModulesApi";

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
  const [busy, setBusy] = useState<"load" | "save" | "preview">();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [opened, setOpened] = useState(false);

  const saved = settings?.modules.find((module) => module.id === draft?.id);
  const dirty = !!draft && JSON.stringify(saved) !== JSON.stringify(draft);
  const labels = draft?.fields.map((field) => field.label.trim()) ?? [];
  const valid =
    !!draft?.title.trim() &&
    !!draft.instructions.trim() &&
    !labels.includes("") &&
    new Set(labels).size === labels.length;

  async function reload() {
    if (busy) return;
    setBusy("load");
    setError("");
    setNotice("");
    try {
      setSettings(await fetchAnalysisModules());
      setDraft(undefined);
      setSample("");
      setPreview(undefined);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "读取自定义模块失败。");
    } finally {
      setBusy(undefined);
    }
  }

  function open() {
    setOpened(true);
    if (!settings && !busy) void reload();
  }

  function start(module?: AnalysisModule, example = false) {
    setError("");
    setNotice("");
    setPreview(undefined);
    setSample(example ? demoSample : "");
    setDraft(
      module ?? {
        id: makeId("module"),
        title: example ? "行动事项" : "",
        instructions: example
          ? "仅根据聊天内容，整理明确约定的待办和还没确定的问题。不要补造人物、时间或地点。"
          : "",
        fields: example
          ? [makeField("已约定的待办", "list"), makeField("待确认", "list")]
          : [makeField()],
        enabled: false,
      },
    );
  }

  function update(patch: Partial<AnalysisModule>) {
    setDraft((current) => (current ? { ...current, ...patch } : current));
    setPreview(undefined);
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
    try {
      setPreview(await previewAnalysisModule(draft, sample));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "试跑失败，请确认模型配置后重试。");
    } finally {
      setBusy(undefined);
    }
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
    dismiss: () => {
      setDraft(undefined);
      setSample("");
      setPreview(undefined);
      setError("");
      setNotice("");
    },
    addField: () => {
      if (draft && draft.fields.length < 6) update({ fields: [...draft.fields, makeField()] });
    },
    removeField: (key: string) => {
      if (draft && draft.fields.length > 1)
        update({ fields: draft.fields.filter((field) => field.key !== key) });
    },
    changeSample: (text: string) => {
      setSample(text);
      setPreview(undefined);
    },
    demoSample,
  };
}
