import { historyScope, type HistoryBook } from "@/entities/config/model/historyScope";
import { HistoryExample } from "./HistoryExample";
import { SaveImpactDialog } from "@/entities/config/ui/SaveImpactDialog";
import { configImpacts, type SaveImpact } from "@/entities/config/model/saveImpact";
import { LoadingState } from "@/shared/ui/loading-state";
import { ConfigCategoryIcon } from "@/entities/config/ui/ConfigCategoryIcon";
import { useRef, useState } from "react";
import { cn } from "@/shared/lib/cn";
import {
  IconAlertCircle,
  IconCheck,
  IconLoader2,
  IconRefresh,
  IconDeviceFloppy,
  IconX,
  IconSearch,
} from "@tabler/icons-react";
import type { useConfigViewModel } from "@/pages/config/model/useConfigViewModel";
import { ComicRotationDialog } from "@/features/manage-comic-rotation/ui/ComicRotationDialog";
import { FieldRenderer } from "@/widgets/config-form/ui/FieldRenderer";
import { GroupPlansPanel } from "@/widgets/group-plans/ui/GroupPlansPanel";
import { HostLlmConfigPanel } from "@/widgets/host-llm-config/ui/HostLlmConfigPanel";
import { MarkdownHint } from "@/shared/ui/MarkdownHint";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/shared/ui/dialog";

interface ConfigPageProps {
  viewModel: ReturnType<typeof useConfigViewModel>;
}

export function ConfigPage({ viewModel: vm }: ConfigPageProps) {
  const openHistory = useRef<() => void>(null);
  const [book, setBook] = useState<HistoryBook>();
  const history = historyScope(vm.formData.basic, book);
  const [impacts, setImpacts] = useState<SaveImpact[]>([]);
  const [confirmReload, setConfirmReload] = useState(false);
  const visibleCategories = vm.categories.filter(
    (category) => category.matchCount === undefined || category.matchCount > 0,
  );
  return (
    <div className="min-w-0 space-y-5">
      <div className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-muted px-4 py-3">
        <p
          role="status"
          className={`m-0 flex items-center gap-2 text-sm ${vm.isDirty ? "text-warning" : "text-muted-foreground"}`}
        >
          {vm.loading ? (
            <IconLoader2 aria-hidden="true" className="size-4 animate-spin" />
          ) : vm.isDirty ? (
            <IconAlertCircle aria-hidden="true" className="size-4" />
          ) : (
            <IconCheck aria-hidden="true" className="size-4" />
          )}
          {vm.loading
            ? "正在读取配置…"
            : !vm.configLoaded
              ? "配置尚未读取成功"
              : vm.isDirty
                ? "有未保存的修改"
                : "没有未保存的修改"}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={vm.loading || vm.saving}
            onClick={() => {
              if (vm.isDirty) setConfirmReload(true);
              else void vm.handleReload();
            }}
          >
            <IconRefresh aria-hidden="true" />
            重新读取
          </Button>
          <Button
            disabled={!vm.isDirty || vm.loading || !vm.configLoaded || vm.saving}
            onClick={() => {
              const changes = configImpacts(vm.originalConfig, vm.formData, book);
              if (changes.length) setImpacts(changes);
              else void vm.handleSave();
            }}
          >
            {vm.saving ? (
              <IconLoader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <IconDeviceFloppy aria-hidden="true" />
            )}
            {vm.saving ? "正在保存…" : "保存配置"}
          </Button>
        </div>
      </div>
      <SaveImpactDialog
        items={impacts}
        onDecision={(ok) => {
          setImpacts([]);
          if (ok) void vm.handleSave();
        }}
      />
      {vm.loadError && (
        <p role="alert" className="m-0 rounded-xl bg-destructive/10 p-3 text-sm text-destructive">
          {vm.loadError} 请重新读取后再保存；已有编辑内容暂时保留。
        </p>
      )}
      {vm.saveError && (
        <p role="alert" className="m-0 rounded-xl bg-destructive/10 p-3 text-sm text-destructive">
          {vm.saveError}
        </p>
      )}
      {vm.optionsError && (
        <p role="status" className="m-0 rounded-xl bg-warning/10 p-3 text-sm text-warning">
          {vm.optionsError}
        </p>
      )}
      <div className="grid min-w-0 gap-6 md:grid-cols-[240px_minmax(0,1fr)] xl:gap-9">
        <aside className="min-w-0 space-y-4 self-start md:sticky md:top-20 md:max-h-[calc(100dvh-6rem)] md:overflow-y-auto">
          <div className="relative flex gap-1">
            <IconSearch
              aria-hidden="true"
              className="pointer-events-none absolute left-3 top-3 size-4 text-muted-foreground"
            />
            <Input
              className="pl-9"
              type="search"
              aria-label="搜索配置名称或说明"
              placeholder="搜索配置名称或说明"
              value={vm.searchQuery}
              onChange={(event) => vm.setSearchQuery(event.target.value)}
            />
            {vm.searchQuery && (
              <Button
                variant="ghost"
                size="icon"
                aria-label="清除配置搜索"
                onClick={() => vm.setSearchQuery("")}
              >
                <IconX aria-hidden="true" />
              </Button>
            )}
          </div>
          <div className="md:hidden">
            <label className="mb-2 block text-sm" htmlFor="config-category">
              配置分组
            </label>
            <NativeSelect
              id="config-category"
              value={vm.activeCategory}
              disabled={visibleCategories.length === 0}
              onChange={(event) => vm.setActiveCategory(event.target.value)}
            >
              {visibleCategories.length === 0 && (
                <option value={vm.activeCategory}>没有匹配的分组</option>
              )}
              {visibleCategories.map((category) => (
                <option key={category.key} value={category.key}>
                  {category.label}
                  {vm.modifiedFields[category.key]?.size
                    ? `（已修改 ${vm.modifiedFields[category.key].size} 项）`
                    : ""}
                  {vm.groupErrorCounts[category.key]
                    ? `（${vm.groupErrorCounts[category.key]} 项有误）`
                    : ""}
                </option>
              ))}
            </NativeSelect>
          </div>
          <nav
            aria-label="配置分组"
            className="hidden space-y-1.5 rounded-2xl border border-border bg-card p-2 md:block"
          >
            {visibleCategories.map((category) => (
              <Button
                key={category.key}
                variant="ghost"
                aria-current={category.key === vm.activeCategory ? "page" : undefined}
                className={cn(
                  "h-auto min-h-12 w-full justify-between gap-2 whitespace-normal px-3 py-3 text-left",
                  category.key === vm.activeCategory &&
                    "bg-primary-soft text-primary-ink ring-1 ring-inset ring-primary-line hover:bg-primary-soft",
                )}
                onClick={() => vm.setActiveCategory(category.key)}
              >
                <span className="flex min-w-0 items-center gap-3">
                  <ConfigCategoryIcon category={category.key} className="size-4 shrink-0" />
                  <span>{category.label}</span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-1 text-xs text-muted-foreground">
                  {vm.groupErrorCounts[category.key] > 0 ? (
                    <span className="rounded-md bg-destructive/10 px-1.5 py-0.5 text-destructive">
                      {vm.groupErrorCounts[category.key]} 项有误
                    </span>
                  ) : (
                    `${category.matchCount ?? category.totalFields} 项`
                  )}
                  {(vm.modifiedFields[category.key]?.size ?? 0) > 0 && (
                    <span className="rounded-md bg-primary-soft px-1.5 py-0.5 text-primary-ink">
                      已修改 {vm.modifiedFields[category.key].size} 项
                    </span>
                  )}
                </span>
              </Button>
            ))}
            {visibleCategories.length === 0 && !vm.loading && (
              <p className="text-sm text-muted-foreground">没有匹配的分组</p>
            )}
          </nav>
        </aside>
        <section aria-label="配置字段" aria-busy={vm.loading} className="min-w-0 space-y-6">
          {vm.activeGroupMeta && (
            <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 rounded-xl border border-solid border-border bg-card p-4">
              <span className="row-span-2 flex size-10 shrink-0 items-center justify-center rounded-xl bg-secondary-soft text-secondary-ink">
                <ConfigCategoryIcon category={vm.activeCategory} className="size-6" />
              </span>
              <div className="flex min-h-10 flex-wrap items-center gap-2">
                <h2 className="m-0 text-lg font-medium">
                  {vm.activeGroupMeta.description || vm.activeCategory}
                </h2>
                {vm.activeCategory === "daily_comic" && <ComicRotationDialog />}
                {(vm.modifiedFields[vm.activeCategory]?.size ?? 0) > 0 && (
                  <span className="rounded-md bg-primary-soft px-2 py-0.5 text-sm text-primary-ink">
                    已修改 {vm.modifiedFields[vm.activeCategory].size} 项
                  </span>
                )}
              </div>
              {vm.activeGroupMeta.hint && (
                <MarkdownHint
                  content={vm.activeGroupMeta.hint}
                  className="col-start-2 block max-w-prose text-sm leading-6 text-muted-foreground"
                />
              )}
            </div>
          )}
          {[
            "basic",
            "auto_analysis",
            "incremental",
            "llm",
            "analysis_features",
            "daily_comic",
            "prompts",
            "qq_group_upload",
            "platform",
            "html",
          ].includes(vm.activeCategory) &&
            vm.configLoaded && (
              <GroupPlansPanel
                onBook={setBook}
                historyRef={openHistory}
                draftHistoryMode={history.mode}
                config={vm.originalConfig}
                templates={vm.schema?.basic?.items?.report_template?.options?.map(String)}
                category={vm.activeCategory}
                providers={vm.providers}
                personas={vm.personas}
                modes={{
                  basic: vm.originalConfig.basic?.group_list_mode,
                  auto_analysis: vm.originalConfig.auto_analysis?.scheduled_group_list_mode,
                  incremental: vm.originalConfig.incremental?.incremental_group_list_mode,
                  daily_comic: vm.originalConfig.daily_comic?.comic_group_list_mode,
                }}
                dirty={vm.isDirty}
                lists={{
                  基础: vm.formData.basic?.group_list,
                  定时: vm.formData.auto_analysis?.scheduled_group_list,
                  增量: vm.formData.incremental?.incremental_group_list,
                  漫画: vm.formData.daily_comic?.comic_group_list,
                }}
              />
            )}
          {vm.activeCategory === "llm" && vm.configLoaded && (
            <HostLlmConfigPanel
              draft={vm.formData.llm ?? {}}
              dirty={Boolean(vm.modifiedFields.llm?.size)}
            />
          )}
          {vm.currentGroupFields.length === 0 ? (
            vm.loading ? (
              <LoadingState skeleton className="py-6">
                正在读取配置…
              </LoadingState>
            ) : (
              <p className="py-12 text-center text-muted-foreground">
                {vm.searchQuery ? "未找到匹配该关键词的配置项" : "该分组下暂无可配置字段"}
              </p>
            )
          ) : (
            <fieldset
              disabled={vm.loading || !vm.configLoaded}
              className="m-0 grid min-w-0 grid-cols-1 items-start gap-4 border-0 p-0 lg:grid-cols-2 disabled:opacity-60"
            >
              <legend className="sr-only">{vm.activeGroupMeta?.description || "配置字段"}</legend>
              {vm.currentGroupFields.map((field) => {
                const modified = vm.modifiedFields[vm.activeCategory]?.has(field.key) ?? false;
                const fieldError = vm.errors[vm.activeCategory]?.[field.key];
                const isLongField =
                  ["template_list", "object", "list", "text", "file"].includes(field.schema.type) ||
                  field.key.includes("prompt") ||
                  field.key.includes("template") ||
                  field.key.toLowerCase().includes("provider") ||
                  field.key.toLowerCase().includes("persona") ||
                  field.schema._special === "select_persona" ||
                  field.schema._special === "select_provider" ||
                  (field.schema.description?.length ?? 0) > 25 ||
                  (field.schema.hint?.length ?? 0) > 38;
                return (
                  <div
                    key={`${vm.activeCategory}.${field.key}`}
                    className={cn(
                      "config-field min-w-0 rounded-2xl border border-solid p-4 sm:p-5 [&>section]:border-b-0 [&>section]:pb-0",
                      !modified &&
                        !fieldError &&
                        "border-border bg-card hover:border-primary-line focus-within:border-primary-line",
                      modified && !fieldError && "border-primary-line bg-primary-soft",
                      modified &&
                        !fieldError &&
                        ["object", "template_list"].includes(field.schema.type) &&
                        "bg-card",
                      isLongField && "lg:col-span-2",
                    )}
                  >
                    <FieldRenderer
                      fieldKey={field.key}
                      fieldSchema={field.schema}
                      value={field.value}
                      originalValue={
                        vm.originalConfig[vm.activeCategory]?.[field.key] ?? field.schema.default
                      }
                      modified={modified}
                      templateCdnBaseUrl={vm.templateCdnBaseUrl}
                      templateRequirements={vm.templateRequirements}
                      promptExampleConfig={vm.formData?.analysis_features}
                      providers={vm.providers}
                      personas={vm.personas}
                      fullKeyPath={`${vm.activeCategory}.${field.key}`}
                      error={fieldError}
                      subErrors={vm.errors[vm.activeCategory]}
                      onChange={(value) =>
                        vm.handleFieldChange(vm.activeCategory, field.key, value)
                      }
                    />
                    {field.key === "history_save_mode" && (
                      <>
                        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                          <span className="min-w-0 break-words text-sm leading-6 text-secondary-ink">
                            {history.sources.length > 0
                              ? "配置组覆盖 " +
                                history.profileCount +
                                " 个群 · " +
                                history.sources.join("、")
                              : history.key
                                ? "可复用已有群聊范围，与手填名单合并。"
                                : "可提前为自定义模式选好配置组。"}
                          </span>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => openHistory.current?.()}
                          >
                            复用群聊范围
                          </Button>
                        </div>
                        <HistoryExample value={field.value} />
                      </>
                    )}
                  </div>
                );
              })}
            </fieldset>
          )}
        </section>
      </div>
      <Dialog open={confirmReload} onOpenChange={setConfirmReload}>
        <DialogContent>
          <DialogTitle>放弃未保存的修改？</DialogTitle>
          <DialogDescription>
            重新读取会用已保存的配置替换当前编辑内容。读取失败时保留当前内容。
          </DialogDescription>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="outline" onClick={() => setConfirmReload(false)}>
              继续编辑
            </Button>
            <Button
              onClick={() => {
                setConfirmReload(false);
                void vm.handleReload();
              }}
            >
              放弃修改并重新读取
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
