import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import type { Rule, Row } from "@/widgets/group-plans/model/useGroupPlans";

export function RuleFields({
  value,
  onChange,
  current,
  temporary = false,
}: {
  value: Rule;
  onChange: (rule: Rule) => void;
  current?: Row["effective"];
  temporary?: boolean;
}) {
  const set = (patch: Partial<Rule>) => onChange({ ...value, ...patch });
  const source = (key: keyof Rule) => {
    if (!current) return null;
    const val = current[key];
    const text = Array.isArray(val)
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
      <span className="block text-xs text-muted-foreground">
        当前 {text} · {current.sources?.[key]}
      </span>
    );
  };
  return (
    <div className="grid min-w-0 gap-4 sm:grid-cols-2">
      {!temporary && (
        <label className="grid gap-1.5">
          自动参与
          <NativeSelect
            value={value.auto === null ? "" : String(value.auto)}
            onChange={(e) =>
              set({ auto: e.target.value === "" ? null : e.target.value === "true" })
            }
          >
            <option value="">跟随上级</option>
            <option value="true">自动参与</option>
            <option value="false">仅手动</option>
          </NativeSelect>
          {source("auto")}
        </label>
      )}
      <label className="grid gap-1.5">
        分析方式
        <NativeSelect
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
          <option value="">跟随上级</option>
          <option value="traditional">全量</option>
          <option value="incremental">增量</option>
        </NativeSelect>
        {source("mode")}
      </label>
      <div className="grid gap-1.5 sm:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="group-times">报告时间</label>
          <label className="flex items-center gap-2 text-primary-ink">
            <input
              type="checkbox"
              checked={value.times === null}
              onChange={(e) => set({ times: e.target.checked ? null : (current?.times ?? []) })}
            />
            跟随上级
          </label>
        </div>
        <Input
          id="group-times"
          disabled={value.times === null}
          placeholder={value.times === null ? "跟随上级" : "留空不定时，多个时间用逗号分隔"}
          value={value.times?.join(",") ?? ""}
          onChange={(e) =>
            set({
              times: e.target.value ? e.target.value.replace(/：/g, ":").split(/[,，]/) : [],
            })
          }
        />
        {source("times")}
        <span className="text-xs text-muted-foreground">
          例如 09:00,21:30。清空时间仍可按消息量触发。
        </span>
      </div>
      <label className="grid gap-1.5">
        每批消息数
        <Input
          type="number"
          placeholder="跟随上级"
          min={1}
          max={100000}
          value={value.batch ?? ""}
          onChange={(e) => set({ batch: e.target.value ? Number(e.target.value) : null })}
        />
        {source("batch")}
      </label>
      <label className="grid gap-1.5">
        增量完成后立即报告
        <NativeSelect
          value={value.immediate === null ? "" : String(value.immediate)}
          onChange={(e) =>
            set({ immediate: e.target.value === "" ? null : e.target.value === "true" })
          }
        >
          <option value="">跟随上级</option>
          <option value="true">开启</option>
          <option value="false">关闭</option>
        </NativeSelect>
        {source("immediate")}
      </label>
    </div>
  );
}
