import { historyScope, type HistoryBook } from "@/entities/config/model/historyScope";
import { SaveImpactDialog } from "@/entities/config/ui/SaveImpactDialog";
import { useEffect, useState, useImperativeHandle, type Ref } from "react";
import {
  IconCalendarClock,
  IconHelpCircle,
  IconLayersLinked,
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
import { ProfileEditor, type ProfileProps } from "./ProfileEditor";
import { emptyOptions } from "@/shared/api/groupOptions";
import { AdditionalOptions } from "./OptionFields";
import { DecisionDetails } from "./ImpactPreview";
import { categories, type Category } from "@/widgets/group-plans/model/profiles";
import { RuleFields } from "./RuleFields";

function Preview({ vm, resources }: { vm: VM; resources: ProfileProps }) {
  const [options, setOptions] = useState(emptyOptions);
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
    options: regular ? emptyOptions : options,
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
    <div className="flex min-w-0 flex-col gap-5" onChange={change}>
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
          <RuleFields
            temporary
            value={rule}
            onChange={(next) => {
              change();
              edit(next);
            }}
          />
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
      {!regular && (
        <AdditionalOptions
          options={options}
          resources={resources}
          onChange={(o) => {
            change();
            setOptions(o);
          }}
        />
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
              .sort(
                (a, b) =>
                  Number(b.selected) - Number(a.selected) ||
                  Number(b.effective.due) - Number(a.effective.due) ||
                  (b.effective.profiles?.length ?? 0) - (a.effective.profiles?.length ?? 0),
              )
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
                            ? (d.times.join("、") || "不定时") +
                              (d.profiles?.length && d.due ? "" : " · " + d.sources?.times)
                            : "来源 · " + d.sources?.auto}
                          {!!d.profiles?.length && (
                            <span className="block break-words text-secondary-ink">
                              {d.due ? "本轮" : "匹配"} · {d.profiles.join("、")}
                            </span>
                          )}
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
                    <DecisionDetails row={r} defaults={vm.preview?.defaults} />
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
  ["配置组", IconLayersLinked],
] as const;
export function GroupPlansPanel({
  lists,
  onBook,
  historyRef,
  dirty,
  ...profileProps
}: ProfileProps & {
  historyRef?: Ref<() => void>;
  onBook?: (book: HistoryBook) => void;
  lists: Record<string, unknown>;
  dirty: boolean;
}) {
  const vm = useGroupPlans(historyScope(profileProps.config?.basic));
  const savedBook = vm.data?.state.book;
  useEffect(() => {
    if (savedBook) onBook?.(savedBook);
  }, [savedBook, onBook]);
  const [tab, setTab] = useState(0);
  const [guide, setGuide] = useState(false);
  function goTo(index: number) {
    setGuide(false);
    askClose(false);
    setTab(index);
    vm.setPreview(undefined);
    vm.setNotice("");
    vm.setError("");
  }
  const [focusHistory, setFocusHistory] = useState(false);
  function openProfiles(history: boolean) {
    setGuide(false);
    setFocusHistory(history);
    setTab(4);
    vm.setOpen(true);
    void vm.submit({ action: "load" });
  }
  useImperativeHandle(historyRef, () => () => openProfiles(true));
  const [confirmClose, askClose] = useState(false);
  const category = profileProps.category ?? "auto_analysis";
  const profiles = vm.book.profiles ?? [];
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
            <Button
              variant="ghost"
              size="sm"
              className="ml-1 px-2 text-primary-ink"
              onClick={() => {
                setFocusHistory(false);
                setTab(0);
                setGuide(true);
                vm.setOpen(true);
                void vm.submit({ action: "load" });
              }}
            >
              <IconHelpCircle />
              从这里开始
            </Button>
          </h3>
          <p className="m-0 max-w-prose text-sm leading-6 text-muted-foreground">
            {category === "auto_analysis"
              ? "给不同群安排报告时间，或临时试跑。同群同一时刻的配置组合并为一份日报。"
              : categories[category as Category]?.[1]}
          </p>
          {vm.data && !profiles.length && (
            <p className="m-0 text-sm text-muted-foreground">
              升级后可沿用原有设置。需要按群调整时再新建配置组。
            </p>
          )}
          {profiles.length > 0 && (
            <p className="m-0 text-sm text-secondary-ink">
              已启用 {profiles.filter((p) => p.enabled).length} / {profiles.length} 个配置组
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            onClick={() => {
              setGuide(false);
              setFocusHistory(false);
              setTab(0);
              vm.setOpen(true);
              vm.submit({ action: "load" });
            }}
          >
            {category === "auto_analysis" ? "管理计划" : "群聊范围"}
          </Button>
          <Button onClick={() => openProfiles(false)}>
            管理配置组
            <IconChevronRight />
          </Button>
        </div>
      </div>
      {!vm.open && vm.error && <p role="alert">{vm.error}</p>}
      <Dialog
        open={vm.open}
        onOpenChange={(v) => {
          if (!v && vm.draftProfiles) {
            askClose(true);
            return;
          }
          if (!vm.busy) {
            setGuide(false);
            vm.setOpen(v);
            vm.setPreview(undefined);
          }
        }}
      >
        <DialogContent className="flex h-[min(96dvh,52rem)] max-h-[96dvh] max-w-5xl flex-col gap-0 overflow-hidden p-0 max-sm:w-[calc(100%-1rem)] [&>button[aria-label=关闭]]:top-4 sm:[&>button[aria-label=关闭]]:top-5">
          <div className="flex shrink-0 flex-col gap-3 border-b border-border px-4 py-3 sm:px-7 sm:py-4">
            <div className="flex items-center gap-1 pr-9">
              <DialogTitle className="flex min-w-0 items-center gap-2 pr-0 text-base sm:text-lg">
                <IconCalendarClock className="size-5 text-primary-ink" />
                群聊范围与分析计划
              </DialogTitle>
              <Button
                size="icon"
                variant="ghost"
                aria-label="重新载入计划"
                disabled={vm.busy || !!vm.draftProfiles}
                onClick={() => vm.submit({ action: "load" })}
              >
                <IconRefresh />
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="ml-auto px-2 text-primary-ink"
                aria-expanded={guide}
                onClick={() => setGuide(!guide)}
              >
                <IconHelpCircle />
                <span className="max-sm:sr-only">{guide ? "返回编辑" : "使用指引"}</span>
              </Button>
            </div>
            <DialogDescription
              className={cn(!dirty && (!vm.draftProfiles || tab === 4) && "sr-only")}
            >
              {vm.draftProfiles
                ? tab === 4
                  ? "配置组未保存。可先预览草稿对群聊的影响。"
                  : "配置组未保存。预览只使用已保存的设置。"
                : dirty
                  ? "预览采用服务器已保存的配置，当前表单仍有未保存的修改。"
                  : "计划单独保存。所有时间以服务器为准。"}
            </DialogDescription>
            {banner}
            {confirmClose && vm.draftProfiles && (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span>放弃配置组的修改？</span>
                <Button
                  size="sm"
                  onClick={() => {
                    askClose(false);
                    setGuide(false);
                    setTab(4);
                  }}
                >
                  继续编辑
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={vm.busy}
                  onClick={() => {
                    askClose(false);
                    setGuide(false);
                    vm.setOpen(false);
                    vm.setPreview(undefined);
                  }}
                >
                  放弃并关闭
                </Button>
              </div>
            )}
            {!guide && (
              <div className="grid grid-cols-6 gap-1 rounded-2xl bg-muted p-1 sm:grid-cols-5">
                {tabs.map(([label, Icon], index) => (
                  <Button
                    disabled={vm.busy}
                    key={label}
                    className={cn(
                      "px-1 max-sm:text-xs max-sm:[&>svg]:hidden",
                      index < 3 ? "max-sm:col-span-2" : "max-sm:col-span-3",
                    )}
                    aria-pressed={index === tab}
                    variant={tab === index ? "default" : "ghost"}
                    onClick={() => goTo(index)}
                  >
                    <Icon />
                    {label}
                  </Button>
                ))}
              </div>
            )}
          </div>
          {guide && (
            <section className="min-h-0 overflow-y-auto px-5 py-6 sm:px-8">
              <h3 className="m-0 text-lg font-medium">想调整什么？</h3>
              <p className="mb-5 mt-2 text-sm leading-6 text-muted-foreground">
                升级后，原来的群名单和时间表继续生效。无需重新建组。这里的设置单独保存，时间以服务器为准。
              </p>
              {(
                [
                  [2, "只改一个群", "例如把技术群的日报改到晚上九点，其他群照旧。"],
                  [0, "把几个群放在一起", "按名称搜索群聊，保存成一个可重复使用的范围。"],
                  [1, "给多个群统一排期", "选择共享计划，设置报告时间，再绑定群聊范围。"],
                  [
                    4,
                    "给不同群用不同模型或功能",
                    "选好范围后，只改需要的项目。范围增减成员时，配置组会跟着更新。",
                  ],
                  [3, "先看看谁会收到报告", "按时间预览不会调用模型或发群。试跑会消耗模型额度。"],
                ] as const
              ).map(([index, title, help]) => {
                const [label, Icon] = tabs[index];
                return (
                  <button
                    type="button"
                    key={label}
                    className="flex w-full cursor-pointer items-center gap-3 border-0 border-t border-solid border-border bg-transparent px-1 py-4 text-left text-foreground hover:bg-muted"
                    onClick={() => goTo(index)}
                  >
                    <Icon className="size-5 shrink-0 text-primary-ink" />
                    <span className="min-w-0 flex-1">
                      <span className="block text-base font-medium">{title}</span>
                      <span className="mt-1 block text-sm leading-6 text-muted-foreground">
                        {help}
                      </span>
                    </span>
                    <span className="text-sm text-primary-ink">{label}</span>
                    <IconChevronRight className="size-4 shrink-0" />
                  </button>
                );
              })}
            </section>
          )}
          <div
            hidden={guide}
            key={tab}
            className={cn(
              "relative min-h-0 flex-1 overflow-y-auto px-4 pt-5 text-sm sm:px-7 sm:pt-6",
              tab === 4 && "md:pt-4",
              tab === 1 || tab === 2 || tab === 4 ? "scroll-pb-24" : "pb-4 sm:pb-6",
            )}
            aria-busy={vm.busy}
          >
            {vm.busy && !vm.confirmation && (
              <LoadingState overlay={vm.generation > 0}>正在更新群计划…</LoadingState>
            )}
            {vm.data && vm.generation > 0 && (
              <fieldset
                key={vm.generation}
                className="m-0 min-h-full min-w-0 border-0 p-0"
                disabled={vm.busy}
              >
                {tab === 0 ? (
                  <ScopeEditor vm={vm} lists={lists} />
                ) : tab === 4 ? (
                  <ProfileEditor
                    vm={vm}
                    {...profileProps}
                    focusHistory={focusHistory}
                    openScopes={() => setTab(0)}
                  />
                ) : tab === 3 ? (
                  <Preview vm={vm} resources={profileProps} />
                ) : (
                  <PlanEditor key={tab} vm={vm} resources={profileProps} single={tab === 2} />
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
      {vm.confirmation && (
        <SaveImpactDialog
          grouped
          items={vm.confirmation.items}
          onDecision={vm.confirmation.resolve}
        />
      )}
    </section>
  );
}
