import { useState } from "react";
import {
  IconCalendarClock,
  IconChevronRight,
  IconRefresh,
  IconPlayerPlay,
  IconCalendarCheck,
  IconUsersGroup,
  IconEye,
  IconAdjustments,
} from "@tabler/icons-react";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/shared/ui/dialog";
import { cn } from "@/shared/lib/cn";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import { LoadingState } from "@/shared/ui/loading-state";
import {
  describe,
  inherit,
  minuteAfter,
  useGroupPlans,
  type Command,
  type Rule,
} from "@/widgets/group-plans/model/useGroupPlans";
import { PlanEditor, ScopeEditor, RangeSelect, GroupLabel, type VM } from "./PlanEditors";
import { RuleFields } from "./RuleFields";

function Preview({ vm }: { vm: VM }) {
  const [scope, setScope] = useState("");
  const [kind, setKind] = useState<NonNullable<Command["kind"]>>("regular");
  const [at, setAt] = useState(() => {
    const now = vm.now();
    const slot = now.slice(0, 10) + "T21:30";
    return slot > now ? slot : minuteAfter(slot, 1440);
  });
  const [until, setUntil] = useState(() => minuteAfter(vm.now(), 30));
  const [exclusive, only] = useState(false),
    [pause, setPause] = useState(false),
    [send, setSend] = useState(false);
  const [rule, edit] = useState<Rule>({ ...inherit, times: [] });
  const duration = kind === "duration",
    trial = kind === "trial",
    regular = kind === "regular";
  const command: Command = {
    action: "preview",
    kind,
    scope,
    at: duration || trial ? "" : at,
    until: duration ? until : "",
    exclusive: duration && exclusive,
    pause: duration && pause,
    send: trial && send,
    rule: duration ? rule : inherit,
  };
  const rows = vm.preview?.rows ?? [];
  const blocked = rows.some(
    (r) => r.selected && (!r.effective.allowed || !r.online || (trial && r.running)),
  );
  const added = rows.filter(
    (r) => r.selected && !r.regular.auto && r.online && r.effective.allowed,
  );
  const nextTimes = rows
    .filter((r) => r.selected && r.online && r.effective.allowed)
    .flatMap((r) =>
      r.effective.times.map((time) => {
        const now = vm.preview?.now ?? vm.now();
        const today = now.slice(0, 10) + "T" + time;
        return today > now ? today : minuteAfter(today, 1440);
      }),
    )
    .filter((t) => t < until)
    .sort();
  const immediate = rows.some((r) => r.selected && r.effective.volume && r.effective.immediate);
  const running = rows.filter((r) => r.running);
  const name = (sid: string) => vm.data?.rows.find((r) => r.sid === sid)?.name;
  const change = () => {
    vm.setPreview(undefined);
    vm.setNotice("");
    vm.setError("");
  };
  return (
    <div className="flex min-w-0 flex-col gap-4" onChange={change}>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="grid gap-1.5">
          操作
          <NativeSelect
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as typeof kind);
              setSend(false);
              setPause(false);
              only(false);
            }}
          >
            <option value="regular">按时间预览</option>
            <option value="trial">仅运行一次</option>
            <option value="slot">下一轮只跑这些群</option>
            <option value="duration">临时调整至指定时间</option>
          </NativeSelect>
        </label>
        {!regular && <RangeSelect book={vm.book} value={scope} set={setScope} />}
        {!trial && !duration && (
          <label className="grid min-w-0 gap-1.5">
            触发时间（服务器）
            <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
          </label>
        )}
      </div>
      <p className="m-0 leading-6 text-muted-foreground">
        {regular
          ? "选一个时间，查看哪些群会出报告，以及其他群为什么跳过。时间按服务器所在时区计算。"
          : trial
            ? "确认试跑后会调用模型并消耗额度。默认只在「报告」里生成 HTML，不发群、不触发漫画，也不改变原有计划。"
            : duration
              ? "所选群临时开启自动分析，其他群照常运行。需要暂停其他群时，可在下方分别勾选。到期自动恢复，也可提前结束。"
              : "只在指定的这一次向所选群发报告。其他群跳过这一轮，后续定时报告和增量计数照常。"}
      </p>
      {duration && (
        <>
          <div className="flex flex-wrap items-end gap-2">
            <label className="grid min-w-0 basis-full gap-1.5 sm:flex-1">
              恢复时间（服务器）
              <Input
                type="datetime-local"
                value={until}
                onChange={(e) => setUntil(e.target.value)}
              />
            </label>
            <Button
              variant="outline"
              onClick={() => {
                change();
                setUntil(minuteAfter(vm.now(), 30));
              }}
            >
              持续 30 分钟
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                change();
                edit({ ...inherit, times: [], mode: "incremental", batch: 10, immediate: true });
              }}
            >
              每 10 条立即报告
            </Button>
          </div>
          <RuleFields temporary value={rule} onChange={edit} />
          <div className="flex flex-wrap gap-4">
            {(
              [
                [exclusive, only, "暂停范围外定时报告"],
                [pause, setPause, "暂停范围外增量触发"],
              ] as const
            ).map(([checked, set, label]) => (
              <label key={label} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(e) => {
                    set(e.target.checked);
                  }}
                />
                {label}
              </label>
            ))}
          </div>
        </>
      )}
      {trial && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={send} onChange={(e) => setSend(e.target.checked)} />
          同时发送到所选群（默认仅在 WebUI 查看）
        </label>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-muted-foreground">
          预览不调用模型、不发送消息。
          {!regular && "核对预览后再确认执行。"}
        </span>
        <Button
          variant={vm.preview ? "outline" : "default"}
          disabled={(!regular && !scope) || (!duration && !trial && !at) || (duration && !until)}
          onClick={() => vm.submit(command)}
        >
          <IconEye />
          预览命中
        </Button>
      </div>
      {vm.preview && (
        <>
          <div className="rounded-xl bg-primary-soft px-4 py-3 leading-6 text-primary-ink">
            {regular
              ? at.replace("T", " ") +
                " · " +
                rows.filter((r) => r.online && r.effective.due).length +
                " 个群将执行"
              : trial
                ? "试跑 " +
                  rows.filter((r) => r.selected).length +
                  " 群 · " +
                  (send ? "将投递到群" : "仅在 WebUI 生成 HTML 报告，不触发漫画")
                : "自动恢复 " +
                  vm.preview.until.replace("T", " ") +
                  " · " +
                  (!duration
                    ? "仅本轮发群"
                    : (nextTimes[0]
                        ? "下次定时发群 " + nextTimes[0].replace("T", " ")
                        : "期间无定时报告") + (immediate ? " · 增量达标后发群" : " · 不立即发送"))}
            {added.length > 0 && !regular && (
              <div className="break-all">
                本次新增 · {added.map((r) => name(r.sid) ?? r.sid).join("、")}
              </div>
            )}
          </div>
          {running.length > 0 && (
            <div className="break-all">
              已在运行 · {running.map((r) => name(r.sid) ?? r.sid).join("、")}
              。可在总览的运行中任务中停止。
            </div>
          )}
          <div className="divide-y divide-border">
            {rows
              .filter((r) => !trial || r.selected)
              .sort((a, b) => Number(b.selected) - Number(a.selected))
              .map((r) => {
                const d = r.effective;
                return (
                  <div
                    key={r.sid}
                    className="grid items-center gap-2 py-3 sm:grid-cols-[minmax(0,1fr)_8rem_minmax(0,1fr)]"
                  >
                    <GroupLabel sid={r.sid} name={name(r.sid)} />
                    <span
                      className={
                        d.due || r.selected
                          ? "font-medium text-primary-ink"
                          : "text-muted-foreground"
                      }
                    >
                      {describe(r, kind)}
                    </span>
                    <span className="text-xs leading-5 text-muted-foreground">
                      {!r.online || !d.allowed ? (
                        "请检查实例、宿主开关和基础名单"
                      ) : trial ? (
                        send ? (
                          "发送到群"
                        ) : (
                          "仅 WebUI"
                        )
                      ) : (
                        <>
                          {d.auto
                            ? (d.times.join("、") || "不定时") + " · " + d.sources?.times
                            : "来源 · " + d.sources?.auto}
                          {d.volume ? (
                            <span className="block text-secondary-ink">
                              每 {d.batch} 条{d.immediate ? " · 立即发群" : " · 只存批次"}
                            </span>
                          ) : r.regular.volume && d.mode === "incremental" ? (
                            " · 增量暂停"
                          ) : (
                            ""
                          )}
                        </>
                      )}
                    </span>
                  </div>
                );
              })}
          </div>
          {!regular && (
            <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-3">
              {blocked && <span>请先排除不可用或正忙的会话</span>}
              <Button
                disabled={blocked || !rows.some((r) => r.selected)}
                onClick={() => vm.submit({ ...command, action: trial ? "trial" : "activate" })}
              >
                <IconPlayerPlay />
                {trial ? (send ? "确认试跑并发送到群" : "仅在 WebUI 试跑") : "确认临时切换"}
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

const tabs = [
  ["群聊范围", IconUsersGroup],
  ["分析计划", IconCalendarCheck],
  ["单群设置", IconAdjustments],
  ["预览与调试", IconEye],
] as const;
export function GroupPlansPanel({
  lists,
  dirty,
}: {
  lists: Record<string, unknown>;
  dirty: boolean;
}) {
  const vm = useGroupPlans();
  const [tab, setTab] = useState(0);
  const banner = vm.left > 0 && (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-primary-soft px-3 py-2 text-sm text-primary-ink">
      <span>
        正在调试 · {vm.data?.state.temporary?.name} · 还剩 {vm.left} 分钟
      </span>
      <Button size="sm" disabled={vm.busy} onClick={() => vm.submit({ action: "restore" })}>
        立即恢复
      </Button>
    </div>
  );
  return (
    <section className="space-y-3">
      {banner}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-card p-4">
        <div className="space-y-1">
          <h3 className="m-0 flex items-center gap-2 text-base font-medium">
            <IconCalendarClock className="size-5 text-primary-ink" />
            群聊范围与分析计划
          </h3>
          <p className="m-0 text-sm text-muted-foreground">
            给不同群安排不同的报告时间，或选几个群临时试跑。未单独设置的群仍沿用下方名单。
          </p>
        </div>
        <Button
          onClick={() => {
            vm.setOpen(true);
            vm.submit({ action: "load" });
          }}
        >
          管理计划
          <IconChevronRight />
        </Button>
      </div>
      {!vm.open && vm.error && <p role="alert">{vm.error}</p>}
      <Dialog
        open={vm.open}
        onOpenChange={(v) => {
          if (!vm.busy) {
            vm.setOpen(v);
            vm.setPreview(undefined);
          }
        }}
      >
        <DialogContent className="flex max-h-[90dvh] max-w-4xl flex-col gap-0 overflow-hidden p-0 max-sm:w-[calc(100%-1rem)]">
          <div className="flex shrink-0 flex-col gap-2 border-b border-border p-4 sm:px-6 sm:pt-5">
            <DialogTitle className="flex items-center gap-2">
              <IconCalendarClock className="size-5 text-primary-ink" />
              群聊范围与分析计划
              <Button
                size="icon"
                variant="ghost"
                aria-label="重新载入计划"
                disabled={vm.busy}
                onClick={() => vm.submit({ action: "load" })}
              >
                <IconRefresh />
              </Button>
            </DialogTitle>
            <DialogDescription>
              {dirty
                ? "预览采用服务器已保存的配置，当前表单仍有未保存的修改。"
                : "计划单独保存。所有时间以服务器为准。"}
            </DialogDescription>
            {banner}
            <div className="grid grid-cols-2 gap-1 rounded-xl bg-muted p-1 sm:grid-cols-4">
              {tabs.map(([label, Icon], index) => (
                <Button
                  disabled={vm.busy}
                  key={label}
                  aria-pressed={index === tab}
                  variant={tab === index ? "default" : "ghost"}
                  onClick={() => {
                    setTab(index);
                    vm.setPreview(undefined);
                    vm.setNotice("");
                    vm.setError("");
                  }}
                >
                  <Icon />
                  {label}
                </Button>
              ))}
            </div>
          </div>
          <div
            key={tab}
            className={cn(
              "relative min-h-0 overflow-y-auto px-4 pt-4 text-sm sm:px-6 sm:pt-6",
              tab === 1 || tab === 2 ? "scroll-pb-24" : "pb-4 sm:pb-6",
            )}
            aria-busy={vm.busy}
          >
            {vm.busy && <LoadingState overlay={vm.generation > 0}>正在更新群计划…</LoadingState>}
            {vm.data && vm.generation > 0 && (
              <fieldset key={vm.generation} className="m-0 min-w-0 border-0 p-0" disabled={vm.busy}>
                {tab === 0 ? (
                  <ScopeEditor vm={vm} lists={lists} />
                ) : tab === 3 ? (
                  <Preview vm={vm} />
                ) : (
                  <PlanEditor key={tab} vm={vm} single={tab === 2} />
                )}
              </fieldset>
            )}
          </div>
          {(vm.error || vm.notice) && (
            <div
              className="shrink-0 border-t border-border px-5 py-3 text-sm"
              role={vm.error ? "alert" : "status"}
            >
              {vm.error || vm.notice}
            </div>
          )}
        </DialogContent>
      </Dialog>
    </section>
  );
}
