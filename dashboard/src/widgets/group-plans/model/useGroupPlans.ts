import { historyScope } from "@/entities/config/model/historyScope";
import type { SaveImpact } from "@/entities/config/model/saveImpact";
import { planImpacts } from "./planImpacts";
import { useEffect, useState } from "react";
import { apiPost, extractData } from "@/shared/api/bridge";
import type { components } from "@/shared/api/generated/schema";

type Schema = components["schemas"];
export type Rule = Schema["GroupRule"];
export type Row = Schema["GroupPreviewRow"];
export type Profile = Schema["GroupProfile"];
export type Options = Schema["GroupOptions"];
export type Book = Required<Omit<Schema["GroupBook"], "profiles">> & { profiles?: Profile[] };
export type Command = Partial<Schema["GroupPlanRequest"]> &
  Pick<Schema["GroupPlanRequest"], "action">;
type Response = Schema["GroupPlanResponse"];
export const inherit: Rule = { auto: null, mode: null, batch: null, immediate: null, times: null };

export function minuteAfter(now: string, minutes: number) {
  // 用服务端墙上时间做分钟运算，不根据浏览器时区偏移。
  return new Date(Date.parse(now + "Z") + minutes * 60000).toISOString().slice(0, 16);
}

export function bindRange(book: Book, members: string[], plan: string): Book {
  const bindings = { ...book.bindings };
  for (const sid of members) {
    bindings[sid] = { ...bindings[sid], plan, rule: bindings[sid]?.rule ?? inherit };
  }
  return { ...book, bindings };
}

export function describe(row: Row, kind: Command["kind"]) {
  const d = row.effective;
  if (!row.online) return "未发现会话";
  if (!d.allowed) return "群聊名单禁止分析";
  if (kind === "trial") return row.selected ? "立即试跑" : "不参与试跑";
  if (kind === "duration" && row.selected)
    return d.mode === "incremental" ? "临时增量" : "临时全量";
  if (d.paused && (kind !== "slot" || row.regular.due)) return "暂停定时";
  if (d.due) return d.mode === "incremental" ? "执行增量汇总" : "执行全量分析";
  if (!d.auto) return "仅手动";
  return d.times.length ? "其他时段" : "无定时报告";
}

async function request(command: Command) {
  const data = extractData<Response>(await apiPost("config/group-plans", command));
  if (!data) throw new Error("未能读取群计划");
  return data;
}

export function useGroupPlans(history = historyScope()) {
  const [confirmation, confirm] = useState<{
    items: SaveImpact[];
    resolve: (ok: boolean) => void;
  }>();
  const [draftProfiles, setDraftProfiles] = useState<Profile[]>();
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<Response>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState<Response>();
  const [generation, setGeneration] = useState(0);
  const [expiry, setExpiry] = useState(0);
  const [clock, setClock] = useState(Date.now);
  const [loadedAt, setLoadedAt] = useState(Date.now);
  useEffect(() => {
    if (open) return;
    setGeneration(0);
    setDraftProfiles(undefined);
    let live = true;
    request({ action: "status" })
      .then((next) => {
        if (!live) return;
        setClock(Date.now());
        setData(next);
        setExpiry(
          next.until ? Date.now() + Date.parse(next.until + "Z") - Date.parse(next.now + "Z") : 0,
        );
      })
      .catch(() => {
        /* 打开面板时可重新读取，原有表单不依赖新接口。 */
      });
    return () => {
      live = false;
    };
  }, [open]);
  useEffect(() => {
    if (!expiry) return;
    const id = window.setInterval(() => setClock(Date.now()), 10000);
    return () => window.clearInterval(id);
  }, [expiry]);
  async function submit(command: Command) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    if (command.action !== "save") setPreview(undefined);
    try {
      const revision = data?.state.revision;
      if (command.action === "save" && command.book) {
        const check = await request({
          action: "preview",
          kind: "regular",
          book: command.book,
          revision,
        });
        const items = planImpacts(check.rows, history, check.defaults);
        if (items.length) {
          const accepted = await new Promise<boolean>((resolve) => confirm({ items, resolve }));
          confirm(undefined);
          if (!accepted) return;
        }
      }
      let result = await request({ revision, ...command });
      if (command.action === "preview") {
        setPreview(result);
        return result;
      }
      if (command.action === "save" || command.action === "restore") {
        setPreview(undefined);
        try {
          result = await request({ action: "load" });
        } catch {
          setError("已保存，但未能更新群聊列表，请重新载入。");
        }
      }
      if (command.action === "load") setGeneration((g) => g + 1);
      setLoadedAt(Date.now());
      setClock(Date.now());
      setExpiry(
        result.until
          ? Date.now() + Date.parse(result.until + "Z") - Date.parse(result.now + "Z")
          : 0,
      );
      setData((old) => ({
        ...result,
        rows:
          command.action === "load" || command.action === "save" || command.action === "restore"
            ? result.rows
            : result.rows.map((row) => ({
                ...row,
                name: old?.rows.find((r) => r.sid === row.sid)?.name ?? row.name,
              })),
      }));
      if (command.action === "trial")
        setNotice("已提交 " + result.queued.length + " 份试跑，进度见总览，结果见报告。");
      if (command.action === "restore") setNotice("已恢复常规计划，已开始的任务继续运行。");
      if (command.action === "activate") setNotice("临时范围已生效。");
      if (command.action === "save") setNotice("群计划已独立保存。");
      return result;
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败，请重试");
    } finally {
      setBusy(false);
    }
  }
  const book: Book = {
    profiles: data?.state.book?.profiles ?? [],
    scopes: data?.state.book?.scopes ?? {},
    plans: data?.state.book?.plans ?? {},
    bindings: data?.state.book?.bindings ?? {},
  };
  const left = Math.max(0, Math.ceil((expiry - clock) / 60000));
  const now = () =>
    minuteAfter(
      data?.now ?? new Date().toISOString().slice(0, 19),
      (Date.now() - loadedAt) / 60000,
    );
  return {
    confirmation,
    draftProfiles,
    setDraftProfiles,
    generation,
    open,
    setOpen,
    data,
    book,
    busy,
    error,
    setError,
    notice,
    setNotice,
    submit,
    preview,
    setPreview,
    left,
    now,
  };
}
