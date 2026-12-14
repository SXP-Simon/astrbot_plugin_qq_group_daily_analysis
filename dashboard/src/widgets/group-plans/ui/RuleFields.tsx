import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import type { Rule, Row } from "@/widgets/group-plans/model/useGroupPlans";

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
  current?: Row["effective"];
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
  const source = (key: keyof Rule) => {
    if (!current) return null;
    const val = current[key];
    const text =
      key === "auto"
        ? val
          ? "自动参与"
          : "仅手动"
        : Array.isArray(val)
          ? val.join("、") || "不定时"
          : typeof val === "boolean"
            ? val
              ? "开启"
              : "关闭"
            : val === "incremental"
              ? "增量"
              : val === "traditional"
                ? "全量"
                : val;
    return (
      <span className="block break-words">
        当前值 <span className="font-medium text-secondary-ink">{text}</span>
        {current.sources?.[key] && " · 来自" + current.sources[key]}
      </span>
    );
  };
  return (
    <div className="grid min-w-0 items-start gap-4 sm:grid-cols-2">
      {!temporary && (
        <div className="grid min-w-0 gap-1.5">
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
      <div className="grid min-w-0 gap-1.5">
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
          {source("mode")}
          全量在出报告时统一分析，增量分批分析再汇总。
        </div>
      </div>
      <div className="grid gap-1.5 sm:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="group-times">报告时间</label>
          <label className="flex items-center gap-2 text-primary-ink">
            <input
              aria-describedby="group-times-help"
              type="checkbox"
              checked={value.times === null}
              onChange={(e) => set({ times: e.target.checked ? null : (current?.times ?? []) })}
            />
            {follow}
          </label>
        </div>
        <Input
          id="group-times"
          aria-describedby="group-times-help"
          disabled={value.times === null}
          placeholder={value.times === null ? follow : "留空不定时，多个时间用逗号分隔"}
          value={value.times?.join(",") ?? ""}
          onChange={(e) =>
            set({
              times: e.target.value ? e.target.value.replace(/：/g, ":").split(/[,，]/) : [],
            })
          }
        />
        <div id="group-times-help" className="text-[13px] leading-5 text-muted-foreground">
          {source("times")}
          {profile && value.times === null
            ? "继承其他组或原计划的时间。取消勾选可为这组单独排期。"
            : value.times === null
              ? "取消勾选后可自定时间，填写的时间会替换原时间表。"
              : "多个时间用逗号分隔，例如 09:00,21:30。留空只停定时报告，增量仍可按消息量触发。"}
        </div>
      </div>
      <div className="grid min-w-0 gap-1.5">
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
          {source("batch")}
          增量按此条数分批，留空则{follow}。
        </div>
      </div>
      <div className="grid min-w-0 gap-1.5">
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
          {source("immediate")}
          开启后每批完成就发到群里，关闭后只按时汇总。
        </div>
      </div>
    </div>
  );
}
