import { IconInfoCircle } from "@tabler/icons-react";
import { Button } from "@/shared/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/shared/ui/dialog";
import type { SaveImpact } from "@/entities/config/model/saveImpact";

export function SaveImpactDialog({
  items,
  onDecision,
  grouped = false,
}: {
  items: SaveImpact[];
  onDecision: (accept: boolean) => void;
  grouped?: boolean;
}) {
  return (
    <Dialog
      open={items.length > 0}
      onOpenChange={(open) => {
        if (!open) onDecision(false);
      }}
    >
      <DialogContent className="flex flex-col overflow-hidden p-0 gap-0">
        <div className="px-5 pt-5 pb-3">
          <DialogTitle className="flex items-center gap-2">
            <IconInfoCircle aria-hidden className="size-5 text-primary-ink" />
            确认保存影响
          </DialogTitle>
          <DialogDescription className="mt-2 text-sm leading-6">
            {grouped
              ? "以下 " + items.length + " 个会话的常规设置将变化。"
              : "请核对以下 " + items.length + " 项变化。确认前不会保存。"}
          </DialogDescription>
        </div>
        <div className="min-h-0 overflow-y-auto px-5 divide-y divide-border">
          {items.map((item) => (
            <section
              key={item.sid ?? item.title}
              className="py-3 first:pt-1 break-words [overflow-wrap:anywhere]"
            >
              <h3 className="m-0 text-sm font-medium">{item.title}</h3>
              {item.sid && (
                <div className="mt-1 font-mono text-xs text-secondary-ink">{item.sid}</div>
              )}
              {item.notes.map((line) => (
                <p key={line} className="m-0 mt-1.5 text-sm leading-6 text-muted-foreground">
                  {line}
                </p>
              ))}
            </section>
          ))}
        </div>
        <div className="flex shrink-0 flex-wrap justify-end gap-2 border-t border-border px-5 py-4">
          <Button variant="outline" onClick={() => onDecision(false)}>
            返回修改
          </Button>
          <Button onClick={() => onDecision(true)}>确认并保存</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
