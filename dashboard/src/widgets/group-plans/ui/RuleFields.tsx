import { useState, type ReactNode } from "react";
import {
  IconChevronDown,
  IconClock,
  IconAdjustments,
  IconMessages,
  IconX,
} from "@tabler/icons-react";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import type { Rule, Row } from "@/widgets/group-plans/model/useGroupPlans";

function RuleRow({
  icon: Icon,
  title,
  summary,
  children,
}: {
  icon: typeof IconClock;
  title: string;
  summary: string;
  children: ReactNode;
}) {
  return (
    <details className="group/rule border-t border-border">
      <summary className="flex min-h-16 cursor-pointer list-none items-center gap-3 py-3 [&::-webkit-details-marker]:hidden">
        <Icon className="size-5 shrink-0 text-primary-ink" aria-hidden />
        <span className="shrink-0 font-medium">{title}</span>
        <span className="ml-auto min-w-0 break-all text-right leading-6 text-muted-foreground">
          {summary}
        </span>
        <IconChevronDown
          aria-hidden
          className="size-4 shrink-0 text-muted-foreground group-open/rule:rotate-180"
        />
      </summary>
      <div className="space-y-4 pb-6 sm:pl-8">{children}</div>
    </details>
  );
}

export function RuleFields({
  value,
  onChange,
  current,
  temporary = false,
  profile = false,
  hasPlan = false,
}: {
  value: Rule;
  onChange: (rule: Rule) => void;
  current?: Row["regular"];
  temporary?: boolean;
  profile?: boolean;
  hasPlan?: boolean;
}) {
  const set = (patch: Partial<Rule>) => onChange({ ...value, ...patch });
  const follow = profile
    ? "继承"
    : temporary
      ? "沿用各群常规设置"
      : hasPlan
        ? "跟随共享计划"
        : "跟随插件默认";
  const [clock, setClock] = useState("");
  const times = value.times;
  const timeText = (list: string[]) => list.join("、") || "不定时";
  const autoText = (auto: boolean) => (auto ? "自动参与" : "仅手动");
  const modeText = (mode: Rule["mode"]) => (mode === "incremental" ? "增量" : "全量");
  const batchText = (batch: number) => "每 " + batch + " 条";
  const sendText = (send: boolean) => (send ? "立即发群" : "按时汇总");
  function source(key: keyof Rule) {
    if (!current) return null;
    const text = {
      auto: autoText(current.auto),
      mode: modeText(current.mode),
      times: timeText(current.times),
      batch: batchText(current.batch),
      immediate: sendText(current.immediate),
    }[key];
    return (
      <span className="block break-words">
        当前值 <span className="font-medium text-secondary-ink">{text}</span>
        {current.sources?.[key] && " · 来自" + current.sources[key]}
      </span>
    );
  }
  const trigger = [
    !temporary && value.auto != null && autoText(value.auto),
    value.mode && modeText(value.mode),
  ]
    .filter(Boolean)
    .join(" · ");
  const batch = [
    value.batch != null && batchText(value.batch),
    value.immediate != null && sendText(value.immediate),
  ]
    .filter(Boolean)
    .join(" · ");
  function addTime(time: string) {
    set({ times: [...new Set([...(times ?? []), time])].sort() });
    setClock("");
  }
  return (
    <div className="min-w-0">
      <RuleRow
        icon={IconClock}
        title="报告时间"
        summary={times === null ? follow : timeText(times)}
      >
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant={times === null ? "default" : "outline"}
            aria-pressed={times === null}
            onClick={() => {
              setClock("");
              set({ times: null });
            }}
          >
            {follow}
          </Button>
          <Button
            variant={times?.length === 0 ? "default" : "outline"}
            aria-pressed={times?.length === 0}
            onClick={() => {
              setClock("");
              set({ times: [] });
            }}
          >
            不定时
          </Button>
        </div>
        <div id="group-times-help" className="text-[13px] leading-5 text-muted-foreground">
          {source("times")}
          {times === null
            ? "点选常用时间或添加自定义时间，替换原时间表。可添加多个时刻，按服务器时间执行。"
            : !times.length
              ? "只停定时报告，增量仍可按消息量触发。"
              : "按服务器时间执行。点击时间旁的移除按钮可取消该时刻。"}
        </div>
        {!!times?.length && (
          <div className="flex flex-wrap gap-2">
            {times.map((time, i) => (
              <Button
                key={i}
                aria-label={"移除 " + time}
                variant="tonal"
                onClick={() => set({ times: times.filter((_, j) => i !== j) })}
              >
                {time}
                <IconX />
              </Button>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <Input
            className="w-36 min-w-0"
            type="time"
            aria-label="自定义报告时间"
            aria-describedby="group-times-help"
            value={clock}
            onChange={(e) => setClock(e.target.value)}
          />
          <Button
            variant="outline"
            disabled={!clock || !!times?.includes(clock)}
            onClick={() => addTime(clock)}
          >
            添加时间
          </Button>
        </div>
        <div className="grid grid-cols-4 gap-2 sm:flex sm:flex-wrap sm:items-center">
          <span className="col-span-4 text-sm text-muted-foreground">常用时间</span>
          {["09:00", "12:00", "18:00", "21:30"].map((time) => (
            <Button
              size="sm"
              variant="outline"
              key={time}
              className="h-10 px-1 sm:px-3"
              disabled={!!times?.includes(time)}
              onClick={() => addTime(time)}
            >
              {time}
            </Button>
          ))}
        </div>
        <details>
          <summary className="cursor-pointer py-2 text-sm text-primary-ink">批量输入时间</summary>
          <Input
            aria-describedby="group-times-help"
            aria-label="报告时间"
            placeholder="例如 09:00,21:30"
            value={times?.join(",") ?? ""}
            onChange={(e) =>
              set({
                times: e.target.value ? e.target.value.replace(/：/g, ":").split(/[,，]/) : [],
              })
            }
          />
        </details>
      </RuleRow>
      <RuleRow
        icon={IconAdjustments}
        title={temporary ? "分析方式" : "参与和分析方式"}
        summary={trigger || follow}
      >
        <div className="grid min-w-0 items-start gap-5 sm:grid-cols-2">
          {!temporary && (
            <div className="grid min-w-0 gap-2">
              <label htmlFor="group-auto">参与方式</label>
              <NativeSelect
                id="group-auto"
                aria-describedby="group-auto-help"
                value={value.auto === null ? "" : String(value.auto)}
                onChange={(e) =>
                  set({ auto: e.target.value === "" ? null : e.target.value === "true" })
                }
              >
                <option value="">{follow}</option>
                <option value="true">自动参与</option>
                <option value="false">仅手动</option>
              </NativeSelect>
              <div id="group-auto-help" className="text-[13px] leading-5 text-muted-foreground">
                {source("auto")}
                {profile
                  ? "选「自动参与」可独立触发。仅手动的组不单独排期。"
                  : "选「仅手动」会停用定时报告和消息量触发。"}
              </div>
            </div>
          )}
          <div className="grid min-w-0 gap-2">
            <label htmlFor="group-mode">分析方式</label>
            <NativeSelect
              id="group-mode"
              aria-describedby="group-mode-help"
              value={value.mode ?? ""}
              onChange={(e) =>
                set({
                  mode:
                    e.target.value === "incremental"
                      ? "incremental"
                      : e.target.value === "traditional"
                        ? "traditional"
                        : null,
                })
              }
            >
              <option value="">{follow}</option>
              <option value="traditional">全量</option>
              <option value="incremental">增量</option>
            </NativeSelect>
            <div id="group-mode-help" className="text-[13px] leading-5 text-muted-foreground">
              {source("mode")}全量在出报告时统一分析，增量分批分析再汇总。
            </div>
          </div>
        </div>
      </RuleRow>
      <RuleRow icon={IconMessages} title="增量与发群" summary={batch || follow}>
        <div className="grid min-w-0 items-start gap-5 sm:grid-cols-2">
          <div className="grid min-w-0 gap-2">
            <label htmlFor="group-batch">每批消息数</label>
            <Input
              id="group-batch"
              aria-describedby="group-batch-help"
              type="number"
              placeholder={follow}
              min={1}
              max={100000}
              value={value.batch ?? ""}
              onChange={(e) => set({ batch: e.target.value ? Number(e.target.value) : null })}
            />
            <div id="group-batch-help" className="text-[13px] leading-5 text-muted-foreground">
              {source("batch")}只对增量分析生效，留空则{follow}。
            </div>
          </div>
          <div className="grid min-w-0 gap-2">
            <label htmlFor="group-immediate">增量完成后立即报告</label>
            <NativeSelect
              id="group-immediate"
              aria-describedby="group-immediate-help"
              value={value.immediate === null ? "" : String(value.immediate)}
              onChange={(e) =>
                set({ immediate: e.target.value === "" ? null : e.target.value === "true" })
              }
            >
              <option value="">{follow}</option>
              <option value="true">开启</option>
              <option value="false">关闭</option>
            </NativeSelect>
            <div id="group-immediate-help" className="text-[13px] leading-5 text-muted-foreground">
              {source("immediate")}开启后每批完成就发到群里，关闭后只按时汇总。
            </div>
          </div>
        </div>
      </RuleRow>
    </div>
  );
}
