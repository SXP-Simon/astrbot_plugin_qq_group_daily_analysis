import { historyModes, historyScope, type HistoryMode } from "@/entities/config/model/historyScope";
import { useState, useRef, useEffect } from "react";
import {
  IconArrowUp,
  IconArrowDown,
  IconCopy,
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
  lists,
  newProfile,
  validateProfiles,
  type Category,
  type ListKind,
} from "@/widgets/group-plans/model/profiles";
import { inherit, type Profile } from "@/widgets/group-plans/model/useGroupPlans";
import { ImpactPreview } from "./ImpactPreview";
import { OptionFields, OptionSection } from "./OptionFields";
import { RuleFields } from "./RuleFields";
import type { VM } from "./PlanEditors";

export type ProfileProps = {
  category?: string;
  draftHistoryMode?: HistoryMode;
  config?: Record<string, Record<string, unknown>>;
  templates?: string[];
  providers?: AvailableProvider[];
  personas?: AvailablePersona[];
  modes?: Partial<Record<ListKind, unknown>>;
};
export function ProfileEditor({
  vm,
  category = "basic",
  focusHistory,
  draftHistoryMode,
  providers,
  personas,
  config,
  templates,
  modes = {},
  openScopes,
}: ProfileProps & { focusHistory?: boolean; vm: VM; openScopes: () => void }) {
  const [initial] = useState(() => [newProfile()]);
  const items = vm.draftProfiles ?? (vm.book.profiles?.length ? vm.book.profiles : initial);
  function setItems(next: Profile[]) {
    vm.setPreview(undefined);
    vm.setDraftProfiles(next);
    vm.setNotice("");
  }
  const [query, search] = useState("");
  const matches = items
    .map((p, i) => ({ p, i }))
    .filter(({ p }) =>
      [p.name, ...p.scopes.map((k) => vm.book.scopes[k]?.name ?? "")]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
    );
  const [selectedIndex, select] = useState(0);
  const index = matches.find((m) => m.i === selectedIndex)?.i ?? matches[0]?.i ?? -1;
  const [section, show] = useState<Category>(
    category in categories ? (category as Category) : "basic",
  );
  const [removing, remove] = useState(false);
  const item = items[index];
  const options = item?.options ?? emptyOptions;
  const history = historyScope(config?.basic);
  const groupPicker = useRef<HTMLDivElement>(null);
  const historyPanel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focusHistory) historyPanel.current?.scrollIntoView?.({ block: "center" });
  }, [focusHistory]);
  const changedMode = draftHistoryMode && draftHistoryMode !== history.mode;
  const include = item?.include ?? [];
  function toggleList(key: ListKind, checked: boolean) {
    edit({ include: checked ? [...include, key] : include.filter((k) => k !== key) });
  }
  const historyLists = [
    [historyModes.extra, "额外保存所选群的新消息"],
    [historyModes.whitelist, "将所选群加入保存名单"],
    [historyModes.blacklist, "将所选群加入不保存名单"],
  ] as const;
  const inactive = historyLists.filter(([mode]) => mode.key !== history.key);
  const pending = inactive.filter(([mode]) => include.includes(mode.key)).length;
  const error = validateProfiles(items);
  const scopes = Object.entries(vm.book.scopes);
  const members = new Set(
    item?.scopes.flatMap((id) => (vm.book.scopes[id]?.enabled ? vm.book.scopes[id].members : [])),
  );
  function edit(patch: Partial<Profile>, i = index) {
    if (patch.name != null || patch.scopes) {
      search("");
      select(i);
    }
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
            search("");
            select(items.length);
            setItems([...items, newProfile()]);
            remove(false);
          }}
        >
          <IconPlus />
          新建配置组
        </Button>
      </div>
      {items.length > 1 && (
        <div className="grid grid-cols-[1fr_auto_auto] items-center gap-2 sm:flex">
          <Input
            className="col-span-full min-w-0 flex-1"
            type="search"
            aria-label="搜索配置组"
            placeholder="搜索组名或群聊范围"
            value={query}
            onChange={(e) => {
              search(e.target.value);
              remove(false);
            }}
          />
          <span className="text-xs text-muted-foreground">
            {matches.length ? matches.length + " 组" : "无匹配组"}
          </span>
          {[true, false].map((enabled) => (
            <Button
              key={String(enabled)}
              variant="outline"
              size="sm"
              disabled={!matches.some(({ p }) => p.enabled !== enabled)}
              onClick={() =>
                setItems(
                  items.map((p, i) => (matches.some((x) => x.i === i) ? { ...p, enabled } : p)),
                )
              }
            >
              {enabled ? "启用" : "停用"}
              {query.trim() ? "匹配项" : "全部"}
            </Button>
          ))}
        </div>
      )}
      <div className="grid items-start gap-4 md:grid-cols-[12rem_minmax(0,1fr)]">
        {item && (
          <div ref={groupPicker} className="flex min-w-0 items-center gap-3 md:hidden">
            <NativeSelect
              aria-label="切换配置组"
              value={index}
              onChange={(e) => {
                select(Number(e.target.value));
                remove(false);
              }}
            >
              {matches.map(({ p, i }) => (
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
        <div className="hidden gap-1.5 md:grid md:sticky md:top-1">
          {matches.map(({ p, i }) => (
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
                  "flex min-h-11 min-w-0 flex-1 cursor-pointer border-0 bg-transparent font-[inherit] text-inherit items-center gap-2 rounded-lg px-3 py-2 text-left break-all",
                  i === index && "text-primary-ink",
                )}
                onClick={() => {
                  select(i);
                  remove(false);
                }}
              >
                <span className="tabular-nums text-xs">{i + 1}</span>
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
              <label className="grid min-w-36 flex-1 gap-1.5 max-sm:basis-full">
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
                aria-label="复制配置组"
                title="复制为停用的配置组"
                onClick={() => {
                  const clone = {
                    ...structuredClone(item),
                    id: newProfile().id,
                    enabled: false,
                    name: item.name.slice(0, 48) + " 副本",
                  };
                  let n = 2;
                  while (items.some((p) => p.name === clone.name))
                    clone.name = item.name.slice(0, 48) + " 副本 " + n++;
                  search("");
                  setItems([...items, clone]);
                  select(items.length);
                  remove(false);
                }}
              >
                <IconCopy />
              </Button>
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
            <OptionSection section={section} show={show} options={options} profile />
            {(Object.keys(lists) as (keyof typeof lists)[])
              .filter((k) => k === section)
              .map((k) => {
                const mode = modes[k];
                return (
                  <div key={k} className="space-y-1 rounded-xl border border-border px-3 py-2">
                    <label className="flex min-h-8 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={include.includes(k)}
                        onChange={(e) => toggleList(k, e.target.checked)}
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
                      {k === "basic" &&
                        "停用配置组或范围也会移除它补充的名单。如果只保存允许分析的群消息，插件不会补回这些群被排除期间的消息。"}
                    </p>
                  </div>
                );
              })}
            {section === "basic" && (
              <div
                ref={historyPanel}
                className="space-y-1 rounded-xl border border-border px-3 py-3"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                  <span className="font-medium">群消息保存范围</span>
                  <span className="text-sm text-secondary-ink">当前 · {history.label}</span>
                </div>
                <div className="flex items-center justify-between gap-2 md:hidden">
                  <span className="min-w-0 break-all">配置组 · {item.name || "未命名"}</span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="shrink-0"
                    onClick={() => groupPicker.current?.scrollIntoView({ block: "center" })}
                  >
                    切换组或范围
                  </Button>
                </div>
                <p className="m-0 break-words text-[13px] leading-5 text-muted-foreground">
                  {item.enabled && members.size
                    ? "沿用 " +
                      item.scopes
                        .filter((id) => vm.book.scopes[id]?.enabled)
                        .map((id) => vm.book.scopes[id].name)
                        .join("、") +
                      " · 共 " +
                      members.size +
                      " 个群"
                    : item.enabled
                      ? "请在上方选择已启用的群聊范围。"
                      : "本组已停用，名单暂不生效。"}
                </p>
                {changedMode && (
                  <p className="m-0 text-sm leading-6 text-secondary-ink">
                    「{historyModes[draftHistoryMode].label}
                    」尚未保存。配置组保存后，还需回到基础设置保存模式。
                  </p>
                )}
                {historyLists.map(
                  ([mode, title]) =>
                    mode.key === history.key && (
                      <label
                        key={mode.key}
                        className="flex min-h-10 cursor-pointer items-center gap-2"
                      >
                        <input
                          type="checkbox"
                          checked={include.includes(mode.key)}
                          onChange={(e) => toggleList(mode.key, e.target.checked)}
                        />
                        {title}
                      </label>
                    ),
                )}
                {(history.key || !changedMode) && (
                  <p className="m-0 text-[13px] leading-5 text-muted-foreground">
                    {history.key
                      ? "停用本组后，手填名单和其他启用组仍然有效。这里只影响本地记录，不改变分析权限。"
                      : "当前模式不需要单独选群。可先在下方设置名单，再到「基础设置 → 群消息保存范围」切换模式。"}
                  </p>
                )}
                <details open={focusHistory && (!history.key || !!changedMode)}>
                  <summary className="cursor-pointer py-2 text-sm text-primary-ink">
                    {history.key ? "其他模式的名单" : "预先设置保存名单"}
                    {pending > 0 && " · " + pending + " 项暂未生效"}
                  </summary>
                  <p className="m-0 text-[13px] leading-5 text-muted-foreground">
                    仅在切换到对应模式后生效，各名单互相独立。
                  </p>
                  {inactive.map(([mode, title]) => (
                    <label
                      key={mode.key}
                      className="flex min-h-11 cursor-pointer items-center gap-2 py-1"
                    >
                      <input
                        type="checkbox"
                        checked={include.includes(mode.key)}
                        onChange={(e) => toggleList(mode.key, e.target.checked)}
                      />
                      <span>
                        {title}
                        <span
                          className={cn(
                            "block text-xs",
                            changedMode && mode === historyModes[draftHistoryMode]
                              ? "text-primary-ink"
                              : "text-muted-foreground",
                          )}
                        >
                          适用模式 · {mode.label}
                        </span>
                      </span>
                    </label>
                  ))}
                </details>
              </div>
            )}
            {section === "auto_analysis" && (
              <RuleFields
                profile
                value={item.rule ?? inherit}
                onChange={(rule) => edit({ rule })}
              />
            )}
            <OptionFields
              section={section}
              options={options}
              onChange={(options) => edit({ options })}
              resources={{ providers, personas, config, templates }}
            />
          </div>
        )}
      </div>
      <ImpactPreview vm={vm} disabled={!!error} book={{ ...vm.book, profiles: items }} />
      <div className="sticky bottom-0 flex flex-wrap items-center justify-between gap-2 border-t border-border bg-card py-3">
        <span className="min-w-32 flex-1 text-[13px] text-muted-foreground">
          {error || (vm.draftProfiles ? "保存后应用到相关群聊。" : "修改仅在保存后生效。")}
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
