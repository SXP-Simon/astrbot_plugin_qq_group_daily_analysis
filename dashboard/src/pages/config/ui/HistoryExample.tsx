import { IconBulb } from "@tabler/icons-react";
import { historyMode, savesMessages } from "@/entities/config/model/historyScope";

export function HistoryExample({ value }: { value: unknown }) {
  const mode = historyMode(value);
  const example = {
    extra: "把 B 群加入「额外保存的群」。这样 A 群可出日报，B 群只留聊天记录，C 群不保存。",
    whitelist: "只选 B 群。A 群虽然允许分析，但本地不再记录新消息，日报可能缺少内容。",
    blacklist: "把 B 群加入「不保存这些群」，其余群仍会留下记录。",
    allowed: "只有 A 群会留下记录。如果允许所有群分析，这一项就等同于全部保存。",
    all: "B、C 群也会留下记录。以后允许分析时，可以使用仍在保留范围内的消息。",
    none: "即使 A 群有分析计划，也可能因本地缺少新消息而无法生成日报。",
  }[mode];
  return (
    <aside
      aria-label="群消息保存示例"
      className="mt-3 rounded-xl border border-solid border-border bg-card p-3 text-sm leading-6"
    >
      <div className="flex items-center gap-2 font-medium">
        <IconBulb className="size-4 shrink-0 text-secondary-ink" aria-hidden />
        示例 · 只有 A 群允许分析
      </div>
      <p className="mb-2 mt-1 text-muted-foreground">{example}</p>
      <table className="w-full table-fixed border-collapse text-center text-sm">
        <thead className="text-muted-foreground">
          <tr>
            <th className="w-1/5 py-1 text-left font-normal">群聊</th>
            <th className="font-normal">保存新消息</th>
            <th className="font-normal">允许分析</th>
          </tr>
        </thead>
        <tbody>
          {["A", "B", "C"].map((group) => {
            const allowed = group === "A";
            const saves = savesMessages(mode, allowed, group === "B");
            return (
              <tr key={group} className="border-0 border-t border-solid border-border">
                <th scope="row" className="py-1 text-left font-medium">
                  {group} 群
                </th>
                <td className={saves ? "font-medium text-primary-ink" : "text-muted-foreground"}>
                  {saves ? "保存" : "不保存"}
                </td>
                <td
                  className={allowed ? "font-medium text-secondary-ink" : "text-muted-foreground"}
                >
                  {allowed ? "允许" : "不允许"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </aside>
  );
}
