import { useId, useState } from "react";
import { useReportTemplates } from "@/entities/report/model/useReportTemplates";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import {
  categories,
  fields,
  optionKeys,
  type Category,
} from "@/widgets/group-plans/model/profiles";
import type { Options } from "@/widgets/group-plans/model/useGroupPlans";
import type { ProfileProps } from "./ProfileEditor";

function namedChoices(config: ProfileProps["config"], key: keyof Options) {
  const comic = key === "comic_style_name" || key === "comic_character_name";
  const scheme = key.replace(/_scheme$/, "") + "_schemes";
  const rows: unknown[] = comic
    ? [config?.daily_comic?.[key === "comic_style_name" ? "comic_styles" : "comic_characters"]]
    : Object.values(config?.prompts ?? {}).flatMap((group) =>
        group && typeof group === "object"
          ? Object.entries(group)
              .filter(([k]) => k === scheme)
              .map(([, v]: [string, unknown]) => v)
          : [],
      );
  const names = new Set<string>();
  for (const list of rows) {
    if (!Array.isArray(list)) continue;
    for (const item of list as unknown[]) {
      if (!item || typeof item !== "object" || ("enable" in item && !item.enable)) continue;
      const name = ("name" in item && item.name) || ("preset_id" in item && item.preset_id);
      if (typeof name === "string" && name.trim()) names.add(name.trim());
    }
  }
  return Array.from(names);
}
type Props = { resources: ProfileProps; options: Options; onChange: (v: Options) => void };
export function OptionSection({
  section,
  show,
  options,
  profile = false,
}: {
  section: Category;
  show: (v: Category) => void;
  options: Options;
  profile?: boolean;
}) {
  return (
    <div className="space-y-2">
      <label className="grid items-center gap-2 font-medium sm:grid-cols-[auto_minmax(0,1fr)]">
        设置分类
        <NativeSelect
          className="max-w-full"
          value={section}
          onChange={(e) => show(e.target.value as Category)}
        >
          {(Object.keys(categories) as Category[])
            .filter((k) => profile || k !== "auto_analysis")
            .map((k) => {
              const count = optionKeys.filter(
                (f) => fields[f][0] === k && options[f] != null,
              ).length;
              return (
                <option key={k} value={k}>
                  {categories[k][0]}
                  {count ? " · 已设 " + count + " 项" : ""}
                </option>
              );
            })}
        </NativeSelect>
      </label>
      <p className="m-0 text-[13px] leading-5 text-muted-foreground">{categories[section][1]}</p>
    </div>
  );
}
export function AdditionalOptions(props: Props) {
  const [open, setOpen] = useState(false);
  const [section, show] = useState<Category>("report");
  const count = optionKeys.filter((k) => props.options[k] != null).length;
  return (
    <details
      onToggle={(e) => setOpen(e.currentTarget.open)}
      className="border-y border-border py-1"
    >
      <summary className="cursor-pointer py-3 font-medium">
        分析与报告设置{" "}
        <span className="ml-2 text-sm text-muted-foreground">
          {count ? "已设 " + count + " 项" : "全部继承"}
        </span>
      </summary>
      {open && (
        <div className="space-y-4 pb-4">
          <OptionSection section={section} show={show} options={props.options} />
          <OptionFields {...props} section={section} />
        </div>
      )}
    </details>
  );
}
type SectionProps = Props & { section: Category };
export function OptionFields(props: SectionProps) {
  return props.section === "report" ? <ReportFields {...props} /> : <Fields {...props} />;
}
function ReportFields(props: SectionProps) {
  const { templates } = useReportTemplates();
  return (
    <Fields
      {...props}
      labels={Object.fromEntries(templates.map((t) => [t.id, t.display_name || t.label || t.id]))}
      resources={{
        ...props.resources,
        templates: templates.length ? templates.map((t) => t.id) : props.resources.templates,
      }}
    />
  );
}
function Fields({
  labels: templateNames = {},
  section,
  resources: { providers = [], personas = [], templates = [], config },
  options,
  onChange,
}: SectionProps & { labels?: Record<string, string> }) {
  const id = useId();
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {optionKeys
        .filter((key) => fields[key][0] === section)
        .map((key) => {
          const field = fields[key],
            kind = field[2],
            value = options[key];
          const set = (v: Options[keyof Options]) => onChange({ ...options, [key]: v });
          if (kind === "formats" || kind === "pool") {
            const labels: Record<string, string> = { image: "图片", text: "文字", html: "HTML" };
            const selected = Array.isArray(value) ? value : [];
            const choices =
              kind === "pool"
                ? Array.from(new Set([...templates, ...selected]))
                : Object.keys(labels);
            const body = (
              <fieldset key={key} className="col-span-full m-0 min-w-0 border-0 p-0">
                <legend className={kind === "pool" ? "sr-only" : "mb-1"}>{field[1]}</legend>
                <div
                  className={
                    kind === "pool"
                      ? "grid grid-cols-2 gap-x-3 sm:grid-cols-3"
                      : "flex flex-wrap items-center gap-x-4 gap-y-1"
                  }
                >
                  <label className="flex min-h-10 items-center gap-2">
                    <input
                      type="checkbox"
                      checked={value == null && !(kind === "pool" && options.report_template)}
                      onChange={(e) =>
                        e.target.checked && kind === "pool" && options.report_template
                          ? onChange({
                              ...options,
                              report_template: null,
                              report_template_pool: null,
                            })
                          : set(e.target.checked ? null : kind === "formats" ? ["image"] : [])
                      }
                    />
                    {kind === "pool" ? "继承模板与随机池" : "继承"}
                  </label>
                  {choices.map((v) => (
                    <label key={v} className="flex min-h-10 items-center gap-2 break-all">
                      <input
                        type="checkbox"
                        checked={selected.some((x) => x === v)}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...selected, v]
                            : selected.filter((x) => x !== v);
                          set(next.length || kind === "pool" ? next : null);
                        }}
                      />
                      {templateNames[v] ?? labels[v] ?? v}
                    </label>
                  ))}
                </div>
                {kind === "pool" && (
                  <p className="m-0 text-xs leading-5 text-muted-foreground">
                    {!choices.length
                      ? "暂未读取到模板，可填写固定模板名称。"
                      : "取消继承并清空候选后，只使用固定模板。"}
                  </p>
                )}
              </fieldset>
            );
            if (kind === "formats") return body;
            return (
              <details className="col-span-full" key={key}>
                <summary className="cursor-pointer py-2 text-primary-ink">
                  随机模板池 ·{" "}
                  {selected.length
                    ? selected.length + " 个候选"
                    : value != null || options.report_template
                      ? "只用固定模板"
                      : "继承"}
                </summary>
                {body}
              </details>
            );
          }
          const choices =
            kind === "choice"
              ? Object.entries(field[3]).map(([id, name]) => ({ id, name }))
              : kind === "scheme"
                ? namedChoices(config, key).map((id) => ({ id, name: id }))
                : kind === "persona"
                  ? personas
                  : providers;
          const isText = kind === "text" || kind === "template";
          return (
            <div key={key} className="min-w-0 space-y-1.5">
              <label className="grid min-w-0 gap-1.5">
                {field[1]}
                {kind === "number" ? (
                  <Input
                    type="number"
                    min={field[3]}
                    max={field[4]}
                    step={key === "profile_image_opacity" ? 0.01 : 1}
                    value={typeof value === "number" ? value : ""}
                    placeholder={"继承（" + field[3] + "–" + field[4] + "）"}
                    onChange={(e) => set(e.target.value === "" ? null : e.target.valueAsNumber)}
                  />
                ) : kind === "switch" ? (
                  <NativeSelect
                    value={value == null ? "" : String(value)}
                    onChange={(e) => set(e.target.value === "" ? null : e.target.value === "true")}
                  >
                    <option value="">继承</option>
                    <option value="true">开启</option>
                    <option value="false">关闭</option>
                  </NativeSelect>
                ) : isText ? (
                  <Input
                    list={kind === "template" ? id : undefined}
                    placeholder="留空继承"
                    maxLength={kind === "template" ? 128 : 256}
                    value={typeof value === "string" ? value : ""}
                    onChange={(e) => set(e.target.value || null)}
                  />
                ) : (
                  <NativeSelect
                    value={value == null ? "" : "id:" + value}
                    onChange={(e) => set(e.target.value === "" ? null : e.target.value.slice(3))}
                  >
                    <option value="">继承</option>
                    {kind !== "choice" && (
                      <option value="id:">
                        {kind === "persona"
                          ? "不指定"
                          : kind === "scheme"
                            ? "使用全局选择"
                            : "自动选择"}
                      </option>
                    )}
                    {typeof value === "string" && value && !choices.some((p) => p.id === value) && (
                      <option value={"id:" + value}>{value}（未找到）</option>
                    )}
                    {choices.map((p) => (
                      <option key={p.id} value={"id:" + p.id}>
                        {p.name || p.id}
                      </option>
                    ))}
                  </NativeSelect>
                )}
              </label>
              {kind === "template" && (
                <datalist id={id}>
                  {templates.map((v) => (
                    <option value={v} key={v} />
                  ))}
                </datalist>
              )}
              {kind === "scheme" && !choices.length && (
                <p className="m-0 text-xs text-muted-foreground">
                  尚无可选方案，请先在全局设置中添加。
                </p>
              )}
              {kind === "text" && (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => set(value === "" ? null : "")}
                >
                  {value === "" ? "已用默认位置，点击恢复继承" : "使用默认位置"}
                </Button>
              )}
            </div>
          );
        })}
    </div>
  );
}
