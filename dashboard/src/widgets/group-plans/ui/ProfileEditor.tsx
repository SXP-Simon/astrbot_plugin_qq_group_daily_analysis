import { useState } from "react";
import {
  IconArrowUp,
  IconArrowDown,
  IconPlus,
  IconTrash,
  IconDeviceFloppy,
} from "@tabler/icons-react";
import type { AvailableProvider, AvailablePersona } from "@/entities/config/api/configApi";
import { Button } from "@/shared/ui/button";
import { NativeSelect } from "@/shared/ui/native-select";
import { Input } from "@/shared/ui/input";
import { cn } from "@/shared/lib/cn";
import { emptyOptions } from "@/shared/api/groupOptions";
import {
  categories,
  fields,
  lists,
  newProfile,
  optionKeys,
  validateProfiles,
  type Category,
  type ListKind,
} from "@/widgets/group-plans/model/profiles";
import { inherit, type Profile } from "@/widgets/group-plans/model/useGroupPlans";
import { RuleFields } from "./RuleFields";
import type { VM } from "./PlanEditors";

export type ProfileProps = {
  category?: string;
  providers?: AvailableProvider[];
  personas?: AvailablePersona[];
  modes?: Partial<Record<ListKind, unknown>>;
};
export function ProfileEditor({
  vm,
  category = "basic",
  providers = [],
  personas = [],
  modes = {},
  openScopes,
}: ProfileProps & { vm: VM; openScopes: () => void }) {
  const [initial] = useState(() => [newProfile()]);
  const items = vm.draftProfiles ?? (vm.book.profiles?.length ? vm.book.profiles : initial);
  function setItems(next: Profile[]) {
    vm.setDraftProfiles(next);
    vm.setNotice("");
  }
  const [index, select] = useState(0);
  const [section, show] = useState<Category>(
    category in categories ? (category as Category) : "basic",
  );
  const [removing, remove] = useState(false);
  const item = items[index];
  const options = item?.options ?? emptyOptions;
  const error = validateProfiles(items);
  const scopes = Object.entries(vm.book.scopes);
  const members = new Set(
    item?.scopes.flatMap((id) => (vm.book.scopes[id]?.enabled ? vm.book.scopes[id].members : [])),
  );
  function edit(patch: Partial<Profile>, i = index) {
    setItems(items.map((p, n) => (i === n ? { ...p, ...patch } : p)));
    remove(false);
  }
  function move(to: number) {
    const next = items.slice();
    next.splice(index, 1);
    next.splice(to, 0, item);
    setItems(next);
    select(to);
    remove(false);
  }
  if (!scopes.length)
    return (
      <div className="space-y-3">
        <p>先把需要一起配置的群保存为一个范围。可以搜索群名选群，也可以粘贴完整会话 ID。</p>
        <Button onClick={openScopes}>创建群聊范围</Button>
      </div>
    );
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-40 flex-1">
          <h3 className="m-0 text-base font-medium">
            已启用 {items.filter((p) => p.enabled).length} 组
          </h3>
          <p className="m-0 mt-1 leading-5 text-muted-foreground">
            序号越小越优先。未填项继续继承，同一时刻开启的模块会合并。
          </p>
        </div>
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            select(items.length);
            setItems([...items, newProfile()]);
            remove(false);
          }}
        >
          <IconPlus />
          新建配置组
        </Button>
      </div>
      <div className="grid items-start gap-4 md:grid-cols-[12rem_minmax(0,1fr)]">
        {item && (
          <div className="flex min-w-0 items-center gap-3 md:hidden">
            <NativeSelect
              aria-label="切换配置组"
              value={index}
              onChange={(e) => {
                select(Number(e.target.value));
                remove(false);
              }}
            >
              {items.map((p, i) => (
                <option key={p.id} value={i}>
                  {i + 1} · {p.name || "未命名"}
                  {p.enabled ? "" : "（已停用）"}
                </option>
              ))}
            </NativeSelect>
            <label className="flex min-h-10 shrink-0 items-center gap-2">
              <input
                type="checkbox"
                aria-label="启用当前配置组"
                checked={item.enabled}
                onChange={() => edit({ enabled: !item.enabled })}
              />
              启用
            </label>
          </div>
        )}
        <div className="hidden gap-1.5 md:grid">
          {items.map((p, i) => (
            <div
              key={p.id}
              className={cn(
                "flex items-center gap-1 rounded-xl border pr-1",
                i === index ? "border-primary bg-primary-soft" : "border-border",
              )}
            >
              <button
                type="button"
                aria-pressed={i === index}
                className={cn(
                  "flex min-h-11 min-w-0 flex-1 cursor-pointer border-0 bg-transparent font-[inherit] text-inherit items-center gap-2 rounded-xl px-3 py-2 text-left break-all",
                  i === index && "text-primary-ink",
                )}
                onClick={() => {
                  select(i);
                  remove(false);
                }}
              >
                <span className="font-mono text-xs">{i + 1}</span>
                {p.name || "未命名"}
              </button>
              <label className="flex min-h-10 cursor-pointer items-center gap-1 px-2 text-xs">
                <input
                  type="checkbox"
                  aria-label={"启用" + (p.name || "未命名")}
                  checked={p.enabled}
                  onChange={() => edit({ enabled: !p.enabled }, i)}
                />
                {p.enabled ? "启用" : "停用"}
              </label>
            </div>
          ))}
        </div>
        {item && (
          <div className="min-w-0 space-y-4">
            <div className="flex flex-wrap items-end gap-2">
              <label className="grid min-w-36 flex-1 gap-1.5">
                配置组名称
                <Input
                  value={item.name}
                  maxLength={64}
                  placeholder="例如，技术群晚报"
                  onChange={(e) => edit({ name: e.target.value })}
                />
              </label>
              <Button
                size="icon"
                variant="outline"
                aria-label="提高优先级"
                title="提高优先级"
                disabled={index === 0}
                onClick={() => move(index - 1)}
              >
                <IconArrowUp />
              </Button>
              <Button
                size="icon"
                variant="outline"
                aria-label="降低优先级"
                title="降低优先级"
                disabled={index === items.length - 1}
                onClick={() => move(index + 1)}
              >
                <IconArrowDown />
              </Button>
              <Button
                size="icon"
                variant="ghost"
                aria-label="删除配置组"
                onClick={() => remove(!removing)}
              >
                <IconTrash />
              </Button>
            </div>
            {removing && (
              <div className="flex flex-wrap items-center gap-2">
                保存后将移除本组。
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setItems(items.filter((p) => p !== item));
                    select(0);
                    remove(false);
                  }}
                >
                  确认移除
                </Button>
                <Button size="sm" variant="ghost" onClick={() => remove(false)}>
                  取消
                </Button>
              </div>
            )}
            <div>
              <div className="flex items-center justify-between gap-2">
                群聊范围（可多选）
                <span className="text-muted-foreground">
                  {item.enabled ? "覆盖 " + members.size + " 个群" : "已停用，保存后不参与匹配"}
                </span>
              </div>
              <div className="mt-1 flex flex-wrap gap-x-5">
                {scopes.map(([id, scope]) => (
                  <label
                    key={id}
                    className="flex min-h-10 cursor-pointer items-center gap-2 break-all"
                  >
                    <input
                      type="checkbox"
                      checked={item.scopes.includes(id)}
                      onChange={(e) =>
                        edit({
                          scopes: e.target.checked
                            ? [...item.scopes, id]
                            : item.scopes.filter((k) => k !== id),
                        })
                      }
                    />
                    {scope.name}
                    <span className="text-xs text-muted-foreground">
                      {scope.enabled ? scope.members.length + " 群" : "已停用"}
                    </span>
                  </label>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-3 gap-1 rounded-xl bg-muted p-1">
              {(Object.keys(categories) as Category[]).map((key) => {
                const changed =
                  optionKeys.some((k) => fields[k][0] === key && options[k] != null) ||
                  item.include?.some((k) => k === key) ||
                  (key === "auto_analysis" &&
                    Object.values(item.rule ?? inherit).some((v) => v != null));
                return (
                  <Button
                    key={key}
                    className="px-1 text-[13px]"
                    variant={section === key ? "default" : "ghost"}
                    aria-pressed={section === key}
                    onClick={() => show(key)}
                  >
                    {categories[key][0]}
                    {changed && (
                      <span className="size-1.5 rounded-full bg-primary" title="已单独设置" />
                    )}
                  </Button>
                );
              })}
            </div>
            <p className="m-0 text-[13px] leading-5 text-muted-foreground">
              {categories[section][1]}
            </p>
            {(Object.keys(lists) as ListKind[])
              .filter((k) => k === section)
              .map((k) => {
                const mode = modes[k],
                  include = item.include ?? [];
                return (
                  <div key={k} className="space-y-1 rounded-xl border border-border px-3 py-2">
                    <label className="flex min-h-8 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={include.includes(k)}
                        onChange={(e) =>
                          edit({
                            include: e.target.checked
                              ? [...include, k]
                              : include.filter((x) => x !== k),
                          })
                        }
                      />
                      将所选群加入{lists[k]}名单
                    </label>
                    <p className="m-0 text-[13px] leading-5 text-muted-foreground">
                      {mode === "whitelist"
                        ? "白名单会放行这些群。"
                        : mode === "blacklist"
                          ? "当前为黑名单，勾选会排除这些群。"
                          : "当前名单不参与筛选。切换为白名单后包含这些群，黑名单则排除。"}
                      手填条目保留。
                    </p>
                  </div>
                );
              })}
            {section === "auto_analysis" && (
              <RuleFields
                profile
                value={item.rule ?? inherit}
                onChange={(rule) => edit({ rule })}
              />
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              {optionKeys
                .filter((key) => fields[key][0] === section)
                .map((key) => {
                  const field = fields[key],
                    kind = field[2],
                    value = options[key],
                    choices = kind === "persona" ? personas : providers;
                  const set = (v: string | number | boolean | null) =>
                    edit({ options: { ...options, [key]: v } });
                  return (
                    <label key={key} className="grid min-w-0 content-start gap-1.5">
                      {field[1]}
                      {kind === "number" ? (
                        <Input
                          type="number"
                          min={field[3]}
                          max={field[4]}
                          value={typeof value === "number" ? value : ""}
                          placeholder={"继承（" + field[3] + "–" + field[4] + "）"}
                          onChange={(e) =>
                            set(e.target.value === "" ? null : e.target.valueAsNumber)
                          }
                        />
                      ) : kind === "switch" ? (
                        <NativeSelect
                          value={value == null ? "" : String(value)}
                          onChange={(e) =>
                            set(e.target.value === "" ? null : e.target.value === "true")
                          }
                        >
                          <option value="">继承</option>
                          <option value="true">开启</option>
                          <option value="false">关闭</option>
                        </NativeSelect>
                      ) : (
                        <NativeSelect
                          value={value == null ? "" : "id:" + value}
                          onChange={(e) =>
                            set(e.target.value === "" ? null : e.target.value.slice(3))
                          }
                        >
                          <option value="">继承</option>
                          <option value="id:">{kind === "persona" ? "不指定" : "自动选择"}</option>
                          {typeof value === "string" &&
                            value &&
                            !choices.some((p) => p.id === value) && (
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
                  );
                })}
            </div>
          </div>
        )}
      </div>
      <div className="sticky bottom-0 flex flex-wrap items-center justify-between gap-2 border-t border-border bg-card py-3">
        <span className="min-w-32 flex-1 text-[13px] text-muted-foreground">
          {error || "保存全部配置组后，可到「预览与调试」核对实际触发结果。"}
        </span>
        <Button
          disabled={!!error || vm.busy}
          onClick={async () => {
            if (await vm.submit({ action: "save", book: { ...vm.book, profiles: items } })) {
              vm.setDraftProfiles(undefined);
              vm.setNotice("配置组已独立保存。");
            }
          }}
        >
          <IconDeviceFloppy />
          保存配置组
        </Button>
      </div>
    </div>
  );
}
