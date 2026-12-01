import { useState } from "react";
import {
  IconArrowDown,
  IconArrowUp,
  IconFlask,
  IconLayoutGridAdd,
  IconLoader2,
  IconPlus,
  IconSparkles,
  IconTrash,
} from "@tabler/icons-react";
import type { useAnalysisModulesViewModel } from "@/features/manage-analysis-modules/model/useAnalysisModulesViewModel";
import { Button } from "@/shared/ui/button";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/shared/ui/dialog";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import { ModulePresentationOptions, ModuleScope } from "./ModuleStudioOptions";
import { cn } from "@/shared/lib/cn";

const textareaClass =
  "w-full rounded-xl border border-input bg-background p-3 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring";

export function AnalysisModulesPanel({
  viewModel: vm,
}: {
  viewModel: ReturnType<typeof useAnalysisModulesViewModel>;
}) {
  const [confirmation, setConfirmation] = useState<"discard" | "delete" | "reload">();
  const { settings, draft, saved, busy } = vm;
  const atLimit = (settings?.modules.length ?? 0) >= 5;

  return (
    <section
      aria-labelledby="analysis-modules-title"
      className="min-w-0 space-y-5 rounded-2xl border border-border bg-card p-5 sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 gap-3">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary-ink">
            <IconLayoutGridAdd aria-hidden="true" className="size-6" />
          </span>
          <div className="min-w-0">
            <h3 id="analysis-modules-title" className="m-0 text-base font-medium">
              自定义分析模块
            </h3>
            <p className="mt-1 mb-0 text-sm leading-6 text-muted-foreground">
              给日报加一块自己的内容，例如「行动事项」。只需填写分析目标与结果字段。
            </p>
          </div>
        </div>
        {vm.opened ? (
          <Button variant="ghost" onClick={vm.collapse} aria-expanded={true}>
            收起模块
          </Button>
        ) : (
          <Button variant="tonal" onClick={vm.open} aria-expanded={false}>
            {vm.dirty ? "继续编辑未保存模块" : "管理模块"}
          </Button>
        )}
      </div>
      {vm.opened && (
        <>
          {vm.error && (
            <p role="alert" className="rounded-xl bg-destructive/10 p-3 text-sm text-destructive">
              {vm.error}
            </p>
          )}
          {vm.notice && (
            <p role="status" className="rounded-xl bg-primary-soft p-3 text-sm text-primary-ink">
              {vm.notice}
            </p>
          )}
          {!settings ? (
            busy === "load" ? (
              <p role="status" className="text-sm text-muted-foreground">
                正在读取模块…
              </p>
            ) : (
              <Button variant="outline" onClick={() => void vm.reload()}>
                重试读取
              </Button>
            )
          ) : (
            <>
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="m-0 text-sm text-muted-foreground">
                    {settings.modules.length} / 5 个模块。未启用的草稿不会随日报运行。
                  </p>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={!!busy}
                    onClick={() => (vm.dirty ? setConfirmation("reload") : void vm.reload())}
                  >
                    重新读取模块
                  </Button>
                </div>
                {settings.modules.map((module) => (
                  <div
                    key={module.id}
                    className="flex flex-wrap items-center gap-2 rounded-xl border border-border px-3 py-2"
                  >
                    <span className="min-w-0 flex-1 break-all">{module.title}</span>
                    <span
                      className={cn(
                        "rounded-md bg-secondary px-2 py-1 text-xs text-muted-foreground",
                        module.enabled && "bg-primary-soft text-primary-ink",
                      )}
                    >
                      {module.enabled ? "已启用" : "未启用"}
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={!!busy || !!draft}
                      aria-label={`编辑 ${module.title}`}
                      onClick={() => vm.start(module)}
                    >
                      编辑
                    </Button>
                  </div>
                ))}
              </div>
              {!draft && (
                <div className="flex flex-wrap gap-2">
                  <Button disabled={atLimit || !!busy} onClick={() => vm.start(undefined, true)}>
                    <IconSparkles aria-hidden="true" /> 从「行动事项」示例开始
                  </Button>
                  <Button
                    disabled={atLimit || !!busy}
                    variant="outline"
                    onClick={() => vm.start(undefined, "events")}
                  >
                    从「活动安排」表格开始
                  </Button>
                  <Button disabled={atLimit || !!busy} variant="outline" onClick={() => vm.start()}>
                    <IconPlus aria-hidden="true" /> 空白新建
                  </Button>
                </div>
              )}
              {draft && (
                <fieldset
                  disabled={!!busy}
                  aria-busy={!!busy}
                  className="m-0 min-w-0 space-y-5 rounded-2xl border border-primary-line p-4 sm:p-5"
                >
                  <legend className="px-2 text-sm font-medium">
                    {saved ? "编辑模块" : "新模块（保存前不会运行）"}
                  </legend>
                  <label className="block space-y-1 text-sm">
                    <span className="font-medium">模块名称</span>
                    <Input
                      value={draft.title}
                      maxLength={40}
                      placeholder="例如：行动事项"
                      onChange={(event) => vm.update({ title: event.target.value })}
                    />
                  </label>
                  <label className="block space-y-1 text-sm">
                    <span className="font-medium">想从聊天中找什么？</span>
                    <textarea
                      className={textareaClass}
                      rows={3}
                      value={draft.instructions}
                      maxLength={1000}
                      placeholder="例如：找出明确约好的时间和任务；不确定的事项单独列出。"
                      onChange={(event) => vm.update({ instructions: event.target.value })}
                    />
                  </label>
                  <label className="block space-y-1 text-sm">
                    <span className="font-medium">输出结构</span>
                    <NativeSelect
                      value={draft.output ?? "fields"}
                      onChange={(event) =>
                        vm.updateOutput(event.target.value === "table" ? "table" : "fields")
                      }
                    >
                      <option value="fields">文字与列表字段</option>
                      <option value="table">多条记录，每条都有相同的列</option>
                    </NativeSelect>
                  </label>
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <strong className="text-sm">
                        {draft.output === "table" ? "表格列" : "结果字段"}
                      </strong>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={draft.fields.length >= 6}
                        onClick={vm.addField}
                      >
                        <IconPlus aria-hidden="true" /> 添加字段
                      </Button>
                    </div>
                    <p className="m-0 text-sm text-muted-foreground">
                      {draft.output === "table"
                        ? "用 2–6 列定义每条记录，最多返回 8 行；没有的值留空。"
                        : "每个字段是一项结果。可选一段文字或逐条列表，最多 6 项，名称不要重复。"}
                    </p>
                    {draft.fields.map((field, index) => (
                      <div
                        key={field.key}
                        className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 rounded-xl bg-secondary p-2 sm:grid-cols-[minmax(0,1fr)_9rem_auto]"
                      >
                        <Input
                          className="col-span-2 bg-background sm:col-auto"
                          aria-label={`字段 ${index + 1} 名称`}
                          value={field.label}
                          maxLength={40}
                          placeholder="例如：待确认的问题"
                          onChange={(event) =>
                            vm.updateField(field.key, { label: event.target.value })
                          }
                        />
                        <NativeSelect
                          disabled={draft.output === "table"}
                          aria-label={`字段 ${index + 1} 类型`}
                          value={field.kind}
                          onChange={(event) =>
                            vm.updateField(field.key, {
                              kind: event.target.value === "list" ? "list" : "text",
                            })
                          }
                        >
                          <option value="text">一段文字</option>
                          <option value="list">逐条列表</option>
                        </NativeSelect>
                        <div className="flex gap-1">
                          <Button
                            variant="ghost"
                            size="icon"
                            disabled={index === 0}
                            aria-label={`上移字段 ${index + 1}`}
                            onClick={() => vm.moveField(index, -1)}
                          >
                            <IconArrowUp aria-hidden="true" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            disabled={index === draft.fields.length - 1}
                            aria-label={`下移字段 ${index + 1}`}
                            onClick={() => vm.moveField(index, 1)}
                          >
                            <IconArrowDown aria-hidden="true" />
                          </Button>
                          <Button
                            variant="outline"
                            size="icon"
                            disabled={draft.fields.length <= (draft.output === "table" ? 2 : 1)}
                            aria-label={`删除字段 ${index + 1}`}
                            onClick={() => vm.removeField(field.key)}
                          >
                            <IconTrash aria-hidden="true" />
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                  <ModuleScope vm={vm} />
                  <div className="space-y-3 rounded-xl border border-border bg-secondary/40 p-3 sm:p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label htmlFor="analysis-module-sample" className="text-sm font-medium">
                        用样例试跑
                      </label>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => vm.changeSample(vm.demoSample)}
                      >
                        填入演示聊天
                      </Button>
                    </div>
                    <p className="m-0 text-sm leading-6 text-muted-foreground">
                      把模块设置和下方样例发给配置的模型，会消耗用量。不读取群历史、不保存样例，也不会发送报告。请勿填入敏感信息。
                    </p>
                    <textarea
                      id="analysis-module-sample"
                      rows={3}
                      className={textareaClass}
                      maxLength={4000}
                      value={vm.sample}
                      placeholder="输入一小段演示聊天"
                      onChange={(event) => vm.changeSample(event.target.value)}
                    />
                    <Button
                      variant="tonal"
                      disabled={!vm.valid || !vm.sample.trim()}
                      onClick={() => void vm.runPreview()}
                    >
                      {busy === "preview" ? (
                        <IconLoader2 className="animate-spin" aria-hidden="true" />
                      ) : (
                        <IconFlask aria-hidden="true" />
                      )}
                      {busy === "preview" ? "正在试跑…" : "试跑并预览"}
                    </Button>
                    {vm.preview && (
                      <div
                        aria-live="polite"
                        className="space-y-3 rounded-xl border border-border bg-card p-3"
                      >
                        <p className="m-0 text-sm font-medium">试跑结果 · {vm.preview.title}</p>
                        {vm.preview.table && (
                          <div className="overflow-auto">
                            <table className="w-full text-left text-sm">
                              <thead>
                                <tr>
                                  {vm.preview.table.columns.map((name, index) => (
                                    <th className="p-1" key={index} scope="col">
                                      {name}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody>
                                {vm.preview.table.rows.map((row, index) => (
                                  <tr className="border-t border-border" key={index}>
                                    {row.map((value, column) => (
                                      <td className="p-1" key={column}>
                                        {value || "—"}
                                      </td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                            {!vm.preview.table.rows.length && (
                              <p className="text-sm text-muted-foreground">样例没有符合的记录。</p>
                            )}
                          </div>
                        )}
                        <dl className="m-0 space-y-3 text-sm">
                          {vm.preview.fields.map((field) => (
                            <div key={field.label} className="break-words">
                              <dt className="font-medium">{field.label}</dt>
                              <dd className="m-0 text-muted-foreground">
                                {Array.isArray(field.value) && field.value.length ? (
                                  <ul className="my-1 list-disc space-y-1 pl-5">
                                    {field.value.map((line, index) => (
                                      <li key={`${index}-${line}`}>{line}</li>
                                    ))}
                                  </ul>
                                ) : typeof field.value === "string" && field.value.trim() ? (
                                  <span className="whitespace-pre-wrap">{field.value}</span>
                                ) : (
                                  "样例中没有对应内容"
                                )}
                              </dd>
                            </div>
                          ))}
                        </dl>
                      </div>
                    )}
                  </div>
                  <ModulePresentationOptions vm={vm} />
                  <div className="space-y-2">
                    <p className="m-0 text-sm leading-6 text-muted-foreground">
                      模块只在所选范围的全量日报中运行；增量日报、只选部分项目时不运行。模块可读取近期最多
                      100 条消息、总计 4000
                      字符。每个启用的模块会增加一次分析请求，服务商失败时可能重试。匿名报告不展示该栏目；其他报告按原有规则分享结果，请勿让模型提取敏感信息。此处的保存独立于上方的「保存配置」。
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        disabled={!vm.valid || !vm.dirty}
                        onClick={() => void vm.persist(draft)}
                      >
                        {busy === "save"
                          ? "正在保存…"
                          : !saved
                            ? "保存为未启用草稿"
                            : draft.enabled
                              ? "保存修改（保持启用）"
                              : "保存草稿修改"}
                      </Button>
                      {saved && (
                        <>
                          <Button
                            variant="outline"
                            disabled={vm.dirty || (!saved.enabled && saved.groups?.length === 0)}
                            onClick={() => void vm.persist({ ...saved, enabled: !saved.enabled })}
                          >
                            {saved.enabled ? "停用模块" : "启用模块"}
                          </Button>
                          <Button variant="ghost" onClick={() => setConfirmation("delete")}>
                            删除模块
                          </Button>
                        </>
                      )}
                      <Button
                        variant="ghost"
                        onClick={() => (vm.dirty ? setConfirmation("discard") : vm.dismiss())}
                      >
                        {vm.dirty ? "取消编辑" : "返回模块列表"}
                      </Button>
                    </div>
                  </div>
                </fieldset>
              )}
            </>
          )}
        </>
      )}
      <Dialog
        open={!!confirmation}
        onOpenChange={(open) => {
          if (!open) setConfirmation(undefined);
        }}
      >
        <DialogContent>
          <DialogTitle>
            {confirmation === "delete" ? "删除这个模块？" : "放弃未保存的模块修改？"}
          </DialogTitle>
          <DialogDescription>
            {confirmation === "delete"
              ? "以后不会运行这个模块。已有的历史报告不受影响。"
              : "已保存的版本不受影响，当前编辑内容和试跑结果不会保留。"}
          </DialogDescription>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="outline" onClick={() => setConfirmation(undefined)}>
              返回编辑
            </Button>
            <Button
              variant={confirmation === "delete" ? "destructive" : "default"}
              onClick={() => {
                if (confirmation === "delete") void vm.persist(undefined);
                else if (confirmation === "reload") void vm.reload();
                else vm.dismiss();
                setConfirmation(undefined);
              }}
            >
              {confirmation === "delete" ? "确认删除" : "放弃修改"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}
