import { useQqGroupOptions } from "@/features/trigger-task/model/useQqGroupOptions";
import { LoadingState } from "@/shared/ui/loading-state";
import { useEffect, useId, useRef, useState } from "react";
import { IconPlayerPlay, IconCpu, IconPalette, IconPlug } from "@tabler/icons-react";
import type { GroupItem } from "@/entities/group/model/types";
import type { ConnectedPlatform } from "@/entities/task/api/taskApi";
import type { LLMProviderItem } from "@/entities/trace/api/traceApi";
import { type ReportTemplateItem, formatTemplateOptions } from "@/entities/report/model/templates";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/shared/ui/dialog";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";

interface TriggerTaskModalProps {
  open: boolean;
  groupId: string;
  groupName: string;
  platform: string;
  providerId?: string;
  templateName?: string;
  submitting: boolean;
  connectedPlatforms?: ConnectedPlatform[];
  loadingPlatforms?: boolean;
  providers?: LLMProviderItem[];
  loadingProviders?: boolean;
  templates?: ReportTemplateItem[];
  loadingTemplates?: boolean;
  templatesError?: string;
  onRefreshTemplates?: () => void;
  onGroupIdChange: (val: string, selected?: GroupItem) => void;
  onGroupNameChange: (val: string) => void;
  onPlatformChange: (val: string) => void;
  onProviderChange?: (val: string) => void;
  onTemplateChange?: (val: string) => void;
  onClose: () => void;
  onSubmit: () => void | Promise<void>;
  optionsError?: string;
  onRefreshOptions?: () => void;
}

export function TriggerTaskModal({
  open,
  groupId,
  groupName,
  platform,
  providerId = "auto",
  templateName = "auto",
  submitting,
  connectedPlatforms = [],
  loadingPlatforms = false,
  providers = [],
  loadingProviders = false,
  templates = [],
  loadingTemplates = false,
  templatesError,
  onRefreshTemplates,
  optionsError,
  onRefreshOptions,
  onGroupIdChange,
  onGroupNameChange,
  onPlatformChange,
  onProviderChange,
  onTemplateChange,
  onClose,
  onSubmit,
}: TriggerTaskModalProps) {
  const id = useId();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const request = useRef<symbol | null>(null);
  const busy = pending || submitting;
  const qq = useQqGroupOptions(open && !loadingPlatforms, platform, connectedPlatforms);
  const matched = qq.groups.find((item) => item.group_id === groupId.trim());
  const numericGroup = qq.instance && /^\d{5,12}$/.test(groupId.trim()) && !matched;
  useEffect(() => {
    setError("");
    setPending(false);
    return () => {
      request.current = null;
    };
  }, [open]);
  const platformOptions = [
    { label: "自动识别平台", value: "auto" },
    ...(connectedPlatforms.length
      ? connectedPlatforms.map((item) => ({ label: item.label, value: item.id }))
      : [
          { label: "OneBot", value: "aiocqhttp" },
          { label: "QQ 官方机器人", value: "qq_official" },
          { label: "Telegram", value: "telegram" },
          { label: "Discord", value: "discord" },
        ]),
  ];
  const providerOptions = [
    { label: "使用默认模型", value: "auto" },
    ...providers.map((item) => ({
      label: item.label || `${item.name} (${item.id})`,
      value: item.id,
    })),
  ];
  const templateOptions = formatTemplateOptions(templates, true);
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !busy) onClose();
      }}
    >
      <DialogContent className="max-w-xl">
        <DialogTitle className="flex items-center gap-2">
          <IconPlayerPlay aria-hidden="true" className="size-5 text-primary-ink" />
          发起分析
        </DialogTitle>
        <DialogDescription>选择目标群聊。本次模型和模板选择不会修改默认配置。</DialogDescription>
        {error && (
          <p role="alert" className="m-0 break-words text-sm text-destructive">
            {error}
          </p>
        )}
        {optionsError && (
          <div role="alert" className="space-y-2 text-sm">
            <p className="m-0">{optionsError}</p>
            <Button
              size="sm"
              variant="outline"
              disabled={busy || loadingPlatforms || loadingProviders}
              onClick={onRefreshOptions}
            >
              重新加载选项
            </Button>
          </div>
        )}
        <form
          className="grid min-w-0 gap-4 sm:grid-cols-2 [&_label]:text-sm"
          onSubmit={async (event) => {
            event.preventDefault();
            if (busy || request.current || numericGroup) return;
            const current = Symbol();
            request.current = current;
            setPending(true);
            setError("");
            try {
              await onSubmit();
            } catch (failure: unknown) {
              if (request.current === current)
                setError(
                  failure instanceof Error ? failure.message : "未能发起分析，请检查连接后重试。",
                );
            } finally {
              if (request.current === current) {
                request.current = null;
                setPending(false);
              }
            }
          }}
        >
          <div className="grid gap-2 sm:col-span-2">
            {qq.instance && (
              <>
                <label htmlFor={`${id}-seen`}>已登记的 QQ 群</label>
                <NativeSelect
                  id={`${id}-seen`}
                  value={matched?.group_id ?? ""}
                  disabled={busy || !qq.groups.length}
                  onChange={(event) => {
                    const group = qq.groups.find((item) => item.group_id === event.target.value);
                    if (!group) return;
                    onGroupIdChange(group.group_id, group);
                    setError("");
                  }}
                >
                  <option value="" disabled>
                    {qq.loading
                      ? "正在读取已登记群…"
                      : qq.failed
                        ? "群列表读取失败，可手动输入"
                        : qq.groups.length
                          ? "从当前机器人已登记的群中选择"
                          : "暂无可选群，可手动输入"}
                  </option>
                  {qq.groups.map((item) => (
                    <option key={item.group_id} value={item.group_id}>
                      {item.group_name && item.group_name !== item.group_id
                        ? `${item.group_name} · `
                        : ""}
                      {item.group_id}
                    </option>
                  ))}
                </NativeSelect>
              </>
            )}
            <label htmlFor={`${id}-group`}>{qq.instance ? "群 OpenID" : "群号 / 会话标识"}</label>
            <Input
              id={`${id}-group`}
              required
              autoComplete="off"
              placeholder={
                qq.instance ? "选择上方群聊，或输入群 OpenID" : "输入目标群聊或会话的标识"
              }
              value={groupId}
              disabled={busy}
              onChange={(event) => onGroupIdChange(event.target.value)}
            />
            {qq.instance && (
              <p
                role={numericGroup ? "alert" : undefined}
                className={
                  numericGroup ? "text-sm text-destructive" : "text-xs text-muted-foreground"
                }
              >
                {numericGroup && "数字群号无法匹配此机器人的缓存。"}
                在目标群发送 /sid，复制 GroupMessage: 后面的群 OpenID。续跑会沿用原任务的标识。
              </p>
            )}
          </div>
          <div className="grid gap-2">
            <label htmlFor={`${id}-name`}>群名称（选填）</label>
            <Input
              id={`${id}-name`}
              value={groupName}
              disabled={busy}
              onChange={(event) => onGroupNameChange(event.target.value)}
            />
          </div>
          {[
            {
              key: "platform",
              label: "平台",
              value: platform,
              options: platformOptions,
              loading: loadingPlatforms,
              change: onPlatformChange,
            },
            {
              key: "provider",
              label: "模型",
              value: providerId,
              options: providerOptions,
              loading: loadingProviders,
              change: onProviderChange,
            },
            {
              key: "template",
              label: "报告模板",
              value: templateName,
              options: templateOptions,
              loading: loadingTemplates,
              change: onTemplateChange,
            },
          ].map((field) => (
            <div key={field.key} className="grid min-w-0 gap-2">
              <label className="flex items-center gap-1.5" htmlFor={`${id}-${field.key}`}>
                {field.key === "platform" ? (
                  <IconPlug aria-hidden="true" className="size-4 text-primary-ink" />
                ) : field.key === "provider" ? (
                  <IconCpu aria-hidden="true" className="size-4 text-secondary-ink" />
                ) : (
                  <IconPalette aria-hidden="true" className="size-4 text-secondary-ink" />
                )}
                {field.label}
              </label>
              <NativeSelect
                id={`${id}-${field.key}`}
                value={field.value}
                disabled={busy || field.loading}
                onChange={(event) => {
                  if (
                    field.key === "platform" &&
                    qq.instance &&
                    event.target.value !== qq.instance
                  ) {
                    onGroupIdChange("");
                    onGroupNameChange("");
                  }
                  field.change?.(event.target.value);
                }}
              >
                {!field.options.some((option) => option.value === field.value) && (
                  <option value={field.value}>
                    已选{field.label}：{field.value}
                  </option>
                )}
                {field.options.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </NativeSelect>
              {field.loading && (
                <LoadingState className="text-xs text-muted-foreground">
                  正在读取{field.label}…
                </LoadingState>
              )}
            </div>
          ))}
          {templatesError && (
            <div role="alert" className="space-y-2 text-sm sm:col-span-2">
              <p className="m-0">{templatesError}</p>
              <Button size="sm" variant="outline" disabled={busy} onClick={onRefreshTemplates}>
                重新加载模板
              </Button>
            </div>
          )}
          <div className="mt-1 flex justify-end gap-2 border-0 border-t border-solid border-border pt-4 sm:col-span-2">
            <Button variant="outline" disabled={busy} onClick={onClose}>
              取消
            </Button>
            <Button type="submit" disabled={busy || Boolean(numericGroup)}>
              {busy ? "正在提交…" : "开始分析"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
