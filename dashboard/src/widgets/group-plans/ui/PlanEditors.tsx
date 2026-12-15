import { useState } from "react";
import { IconClock, IconCopy, IconDeviceFloppy, IconPlus } from "@tabler/icons-react";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";
import {
  bindRange,
  inherit,
  type Book,
  type useGroupPlans,
} from "@/widgets/group-plans/model/useGroupPlans";
import { AdditionalOptions } from "./OptionFields";
import { ImpactPreview } from "./ImpactPreview";
import { emptyOptions } from "@/shared/api/groupOptions";
import type { ProfileProps } from "./ProfileEditor";
import { RuleFields } from "./RuleFields";

export type VM = ReturnType<typeof useGroupPlans>;

export function GroupLabel({ sid, name }: { sid: string; name?: string }) {
  const [platform, id] = sid.split(":GroupMessage:");
  return (
    <span className="flex min-w-0 items-center gap-2.5">
      <PlatformIcon platform={platform} />
      <span className="min-w-0 break-all">
        <span className="block font-medium">{name ?? id}</span>
        <span className="text-xs text-muted-foreground">
          {platform} · {id}
        </span>
      </span>
    </span>
  );
}

export function RangeSelect({
  book,
  value,
  set,
  optional = false,
}: {
  book: Book;
  value: string;
  set: (id: string) => void;
  optional?: boolean;
}) {
  return (
    <label className="grid gap-1.5">
      {optional ? "批量绑定范围（可选）" : "群聊范围"}
      <NativeSelect
        aria-describedby={optional ? "group-range-help" : undefined}
        value={value}
        onChange={(e) => set(e.target.value)}
      >
        <option value="">{optional ? "不新增绑定" : "请选择已启用的范围"}</option>
        {Object.entries(book.scopes)
          .filter(([, s]) => s.enabled)
          .map(([key, s]) => (
            <option key={key} value={key}>
              {s.name} · {s.members.length} 个群
            </option>
          ))}
      </NativeSelect>
    </label>
  );
}

export function ScopeEditor({ vm, lists }: { vm: VM; lists: Record<string, unknown> }) {
  const { book, data } = vm;
  const [id, select] = useState(Object.keys(book.scopes)[0] ?? "");
  const [item, set] = useState(book.scopes[id] ?? { name: "", members: [], enabled: true });
  const [query, search] = useState("");
  const [paste, type] = useState("");
  const rows = data?.rows ?? [];
  const members = new Set(item.members);
  function add(ids: string[]) {
    set({ ...item, members: [...new Set([...members, ...ids])] });
  }
  function addText(text: string) {
    const ids = text.split(/[\s,，]+/).filter(Boolean);
    if (!ids.length || ids.some((s) => !/^\S+?:GroupMessage:\S+$/.test(s)))
      return vm.setError("请粘贴完整 /sid，包含机器人实例、GroupMessage 和群号。");
    add(ids);
    type("");
    vm.setError("");
  }
  const options = [...new Set([...rows.map((r) => r.sid), ...members])]
    .map((sid) => ({ sid, row: rows.find((r) => r.sid === sid) }))
    .filter(({ sid, row }) =>
      (sid + " " + row?.name).toLowerCase().includes(query.trim().toLowerCase()),
    );
  const [draftKey] = useState(() => "scope-" + Date.now());
  const next = { ...book, scopes: { ...book.scopes, [id || draftKey]: item } };
  const save = async () => {
    const key = id || draftKey;
    if (
      await vm.submit({
        action: "save",
        book: next,
      })
    )
      select(key);
  };
  return (
    <div className="grid min-w-0 items-start gap-5 sm:grid-cols-[13rem_minmax(0,1fr)]">
      <p className="m-0 leading-6 text-muted-foreground sm:col-span-2">
        把常一起操作的群存为一个范围，例如「日常群」或「测试群」。保存后可在「配置组」按范围设置模型和功能，在「分析计划」批量绑定，也可直接去「预览与调试」试跑。
      </p>
      <div className="grid gap-2">
        {Object.entries(book.scopes).map(([key, scope]) => (
          <Button
            key={key}
            className="h-auto min-h-10 justify-between whitespace-normal text-left"
            variant={key === id ? "default" : "ghost"}
            onClick={() => {
              select(key);
              set(scope);
              search("");
              type("");
            }}
          >
            <span className="break-all">{scope.name}</span>
            <span className="shrink-0 text-xs">
              {scope.enabled ? scope.members.length + " 群" : "停用"}
            </span>
          </Button>
        ))}
        <Button
          variant="outline"
          onClick={() => {
            select("");
            set({ name: "", members: [], enabled: true });
            search("");
            type("");
          }}
        >
          <IconPlus />
          新建范围
        </Button>
      </div>
      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <Input
            aria-label="范围名称"
            maxLength={64}
            className="min-w-32 flex-1"
            placeholder="范围名称，如日常群"
            value={item.name}
            onChange={(e) => set({ ...item, name: e.target.value })}
          />
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={item.enabled}
              onChange={(e) => set({ ...item, enabled: e.target.checked })}
            />
            启用
          </label>
          <Button
            variant="ghost"
            disabled={!id}
            onClick={() => {
              select("");
              set({ ...item, name: item.name + " 副本" });
            }}
          >
            <IconCopy />
            复制
          </Button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-muted-foreground">从名单添加</span>
          {Object.entries(lists).map(([label, list]) => (
            <Button
              key={label}
              size="sm"
              variant="outline"
              disabled={!Array.isArray(list) || !list.length}
              onClick={() => {
                if (!Array.isArray(list)) return;
                const ids: string[] = [];
                for (const entry of list) {
                  const value = String(entry).trim();
                  if (/^[^:\s]+:GroupMessage:\S+$/.test(value)) {
                    ids.push(value);
                    continue;
                  }
                  const found = rows.filter((r) => r.sid.endsWith(":GroupMessage:" + value));
                  if (found.length !== 1)
                    return vm.setError(
                      "群号 " + value + " 无法唯一确定实例，请在下方勾选或粘贴完整 /sid。",
                    );
                  ids.push(found[0].sid);
                }
                add(ids);
                vm.setError("");
              }}
            >
              {label}
            </Button>
          ))}
        </div>
        <Input
          aria-label="搜索群聊"
          value={query}
          onChange={(e) => search(e.target.value)}
          placeholder="搜索群名、群号或机器人实例"
        />
        <div className="divide-y divide-border">
          {options.map(({ sid, row }) => (
            <label key={sid} className="flex cursor-pointer items-center gap-3 py-3">
              <input
                className="size-4 shrink-0"
                type="checkbox"
                checked={members.has(sid)}
                onChange={(e) =>
                  e.target.checked
                    ? add([sid])
                    : set({ ...item, members: item.members.filter((s) => s !== sid) })
                }
              />
              <GroupLabel sid={sid} name={row?.name} />
              <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                {!row?.online
                  ? "未发现"
                  : !row.effective.allowed
                    ? "无权限"
                    : (book.plans[book.bindings[sid]?.plan]?.name ?? "默认规则")}
              </span>
            </label>
          ))}
        </div>
        <div className="flex gap-2">
          <Input
            placeholder="粘贴 /sid，多个用空格分隔"
            aria-label="粘贴会话标识"
            value={paste}
            onChange={(e) => type(e.target.value)}
          />
          <Button variant="outline" disabled={!paste} onClick={() => addText(paste)}>
            添加
          </Button>
        </div>
        <ImpactPreview vm={vm} book={next} disabled={!item.name.trim() || !members.size} />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-muted-foreground">
            已选 {members.size} 个群 · 配置组随范围更新，已批量绑定的计划保持不变
          </span>
          <Button disabled={!item.name.trim() || !members.size} onClick={save}>
            <IconDeviceFloppy />
            保存范围
          </Button>
        </div>
      </div>
    </div>
  );
}

export function PlanEditor({
  vm,
  single,
  resources,
}: {
  vm: VM;
  single: boolean;
  resources: ProfileProps;
}) {
  const { book, data } = vm;
  const rows = data?.rows ?? [];
  const [sid, setSid] = useState(rows[0]?.sid ?? "");
  const [id, select] = useState(
    single ? (book.bindings[sid]?.plan ?? "") : (Object.keys(book.plans)[0] ?? ""),
  );
  const [options, setOptions] = useState(
    (single ? book.bindings[sid] : book.plans[id])?.options ?? emptyOptions,
  );
  const [name, rename] = useState(book.plans[id]?.name ?? "");
  const [rule, setRule] = useState(
    (single ? book.bindings[sid] : book.plans[id])?.rule ??
      (single || id ? inherit : { ...inherit, auto: true }),
  );
  const row = single ? rows.find((r) => r.sid === sid) : undefined;
  const saved = row?.regular;
  const [scope, setScope] = useState("");
  const members = book.scopes[scope]?.members ?? [];
  const bound = Object.values(book.bindings).filter((b) => id && b.plan === id).length;
  const added = members.filter((s) => !id || book.bindings[s]?.plan !== id).length;
  const conflicts = members.filter((s) => book.bindings[s]?.plan && book.bindings[s].plan !== id);
  const [draftKey] = useState(() => "plan-" + Date.now());
  const key = id || draftKey;
  const next = single
    ? { ...book, bindings: { ...book.bindings, [sid]: { plan: id, rule, options } } }
    : bindRange(
        { ...book, plans: { ...book.plans, [key]: { name, rule, options } } },
        members,
        key,
      );
  if (single && !id && Object.values({ ...rule, ...options }).every((v) => v == null))
    delete next.bindings[sid];
  const save = async () => {
    if ((await vm.submit({ action: "save", book: next })) && !single) {
      select(key);
      setScope("");
    }
  };
  return (
    <div className="flex min-h-full min-w-0 flex-col gap-5">
      {!single && (
        <p className="m-0 leading-6 text-muted-foreground">
          为多个群统一安排报告时间。修改共享计划会同步更新已绑定的群，单群设置会保留。
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        {single && (
          <label className="grid min-w-0 gap-1.5">
            群聊
            <NativeSelect
              value={sid}
              onChange={(e) => {
                const key = e.target.value;
                setSid(key);
                setOptions(book.bindings[key]?.options ?? emptyOptions);
                select(book.bindings[key]?.plan ?? "");
                setRule(book.bindings[key]?.rule ?? inherit);
              }}
            >
              {rows.map((r) => (
                <option value={r.sid} key={r.sid}>
                  {r.name} · {r.sid}
                </option>
              ))}
            </NativeSelect>
          </label>
        )}
        <label className="grid min-w-0 gap-1.5">
          共享计划
          <NativeSelect
            value={id}
            onChange={(e) => {
              const key = e.target.value;
              select(key);
              if (!single) {
                rename(book.plans[key]?.name ?? "");
                setOptions(book.plans[key]?.options ?? emptyOptions);
                setRule(book.plans[key]?.rule ?? { ...inherit, auto: true });
              }
            }}
          >
            <option value="">{single ? "跟随插件默认" : "新建计划"}</option>
            {Object.entries(book.plans).map(([k, p]) => (
              <option key={k} value={k}>
                {p.name}
              </option>
            ))}
          </NativeSelect>
        </label>
        {!single && (
          <label className="grid gap-1.5">
            计划名称
            <Input
              value={name}
              maxLength={64}
              placeholder="例如技术日报"
              onChange={(e) => rename(e.target.value)}
            />
          </label>
        )}
      </div>
      {row && saved && (
        <section
          className="flex min-w-0 flex-wrap items-center justify-between gap-x-6 gap-y-3 bg-muted/60 px-4 py-4 rounded-xl"
          aria-label="本群已保存的常规设置"
        >
          <GroupLabel name={row.name} sid={sid} />
          <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-2 text-base font-medium">
              <IconClock className="size-4 shrink-0 text-primary-ink" />
              <span className="break-words">
                {!saved.allowed
                  ? "群名单禁止分析"
                  : !saved.auto
                    ? "仅手动分析"
                    : saved.times.join("、") || "未设定时报告"}
              </span>
            </div>
            <div className="text-[13px] leading-5 text-muted-foreground">
              已保存 · {saved.mode === "incremental" ? "增量" : "全量"}
              {saved.volume &&
                " · 每 " + saved.batch + " 条分析一次" + (saved.immediate ? "，完成即发群" : "")}
              {saved.allowed &&
                saved.auto &&
                saved.sources?.times &&
                " · 时间来自" + saved.sources.times}
            </div>
          </div>
        </section>
      )}
      <div>
        {single && (
          <p className="mb-3 mt-0 leading-6 text-muted-foreground">
            只改需要的项目，选回「跟随」可恢复继承。
          </p>
        )}
        <RuleFields
          key={single ? sid : id}
          value={rule}
          onChange={setRule}
          hasPlan={single && !!id}
          current={saved}
        />
        <AdditionalOptions resources={resources} options={options} onChange={setOptions} />
      </div>
      {!single && (
        <div className="grid gap-1.5">
          <RangeSelect book={book} optional value={scope} set={setScope} />
          <p id="group-range-help" className="m-0 text-[13px] leading-5 text-muted-foreground">
            只绑定保存时在范围内的群。之后增减成员不会改变已有绑定。
          </p>
        </div>
      )}
      {conflicts.length > 0 && (
        <div className="space-y-1 rounded-xl bg-muted p-3">
          <strong>将更换 {conflicts.length} 个群的计划，保留单群修改</strong>
          {conflicts.map((s) => (
            <div key={s} className="break-all">
              {s} · {book.plans[book.bindings[s].plan].name} → {name}
            </div>
          ))}
        </div>
      )}
      <ImpactPreview
        vm={vm}
        book={next}
        disabled={single ? !sid : !name.trim()}
        note={
          single
            ? "仅修改本群，不影响其他群。"
            : bound + added === 0
              ? "尚未绑定群聊，保存后不会启动任务。"
              : added
                ? "当前已绑定 " + bound + " 个群，保存后共 " + (bound + added) + " 个群使用此计划。"
                : "保存会更新已绑定的 " + bound + " 个群。"
        }
      >
        <Button disabled={single ? !sid : !name.trim()} onClick={save}>
          <IconDeviceFloppy />
          {single
            ? "保存本群设置"
            : conflicts.length
              ? "确认更换并保存"
              : members.length
                ? "保存并绑定"
                : "保存计划"}
        </Button>
      </ImpactPreview>
    </div>
  );
}
