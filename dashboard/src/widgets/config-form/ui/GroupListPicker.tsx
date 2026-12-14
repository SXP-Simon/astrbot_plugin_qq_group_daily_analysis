import { IconUsersGroup } from "@tabler/icons-react";
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";
import { Button } from "@/shared/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/shared/ui/dialog";
import { Input } from "@/shared/ui/input";
import { LoadingState } from "@/shared/ui/loading-state";
import { useGroupListPicker } from "@/widgets/config-form/model/useGroupListPicker";

interface Props {
  title: string;
  values: string[];
  onChange: (values: string[]) => void;
}

export function GroupListPicker({ title, values, onChange }: Props) {
  const picker = useGroupListPicker(values);
  return (
    <Dialog open={picker.open} onOpenChange={picker.changeOpen}>
      <DialogTrigger asChild>
        <Button className="max-sm:flex-1">
          <IconUsersGroup aria-hidden="true" />
          选择群聊
        </Button>
      </DialogTrigger>
      <DialogContent className="flex max-h-[85dvh] flex-col gap-3 overflow-hidden p-4 sm:p-6">
        <DialogTitle>选择群聊</DialogTitle>
        <DialogDescription className="leading-6">
          可多选，确认后将完整会话标识加入「{title}」。请核对机器人实例和群号，保存配置后生效。
        </DialogDescription>
        <Input
          type="search"
          className="shrink-0"
          aria-label="搜索群聊"
          placeholder="搜索群名、群号或机器人实例"
          value={picker.query}
          onChange={(event) => picker.setQuery(event.target.value)}
        />
        <div className="h-[min(23rem,42dvh)] min-h-0 overflow-y-auto overscroll-contain rounded-xl border border-solid border-border">
          {picker.status === "loading" ? (
            <LoadingState className="p-4" skeleton>
              正在读取机器人所在的群聊…
            </LoadingState>
          ) : picker.status === "error" || !picker.matches.length ? (
            <div
              role="status"
              className="grid justify-items-center gap-3 p-5 text-center text-sm leading-6 text-muted-foreground"
            >
              {picker.status === "error"
                ? "未能读取群聊。"
                : picker.query.trim()
                  ? "没有匹配的群聊。"
                  : "暂未发现群聊。"}
              可以返回手填群号，或粘贴在目标群发送 /sid 得到的完整会话标识。
              {picker.status === "error" && (
                <Button variant="outline" onClick={picker.retry}>
                  重新读取
                </Button>
              )}
            </div>
          ) : (
            picker.matches.map(({ sid, name, platform, groupId, checked, added }) => (
              <label
                key={sid}
                className="flex cursor-pointer items-center gap-3 border-b border-border [border-bottom-style:solid] px-3 py-3 last:border-b-0 hover:bg-muted has-checked:bg-primary-soft has-disabled:cursor-default has-disabled:bg-muted"
              >
                <PlatformIcon platform={platform} />
                <span className="grid min-w-0 flex-1 gap-1">
                  <span className="flex min-w-0 items-center justify-between gap-2">
                    <span className="min-w-0 break-words text-sm font-medium">
                      {name || groupId}
                    </span>
                    {added && (
                      <span className="shrink-0 text-xs text-muted-foreground">已在名单</span>
                    )}
                  </span>
                  <span className="font-mono text-xs text-muted-foreground [overflow-wrap:anywhere]">
                    {platform} · {groupId}
                  </span>
                </span>
                <input
                  type="checkbox"
                  className="size-4 shrink-0 accent-primary"
                  checked={checked}
                  disabled={added}
                  onChange={() => picker.toggle(sid)}
                />
              </label>
            ))
          )}
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => picker.changeOpen(false)}>
            取消
          </Button>
          <Button
            disabled={!picker.selected.length}
            onClick={() => {
              onChange([...values, ...picker.selected]);
              picker.changeOpen(false);
            }}
          >
            {picker.selected.length ? `添加 ${picker.selected.length} 个群` : "添加到名单"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
