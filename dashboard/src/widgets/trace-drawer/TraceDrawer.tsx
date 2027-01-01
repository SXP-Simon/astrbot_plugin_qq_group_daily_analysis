import { LoadingState } from "@/shared/ui/loading-state";
import { IconRefresh, IconPlayerPlay, IconLoader2, IconListTree } from "@tabler/icons-react";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/shared/ui/dialog";
import { Button } from "@/shared/ui/button";
import { StatusTag } from "@/shared/ui/StatusTag";
import { SpanTimeline } from "@/entities/trace/ui/SpanTimeline";
import { TraceMetricsChart } from "@/entities/trace/ui/TraceMetricsChart";
import { formatStageName } from "@/shared/lib/formatters";
import { ResumeTaskModal } from "@/features/resume-task/ui/ResumeTaskModal";
import { ReportPreviewModal } from "@/widgets/report-preview-modal/ReportPreviewModal";
import { TraceLogViewer } from "./ui/TraceLogViewer";
import { TraceSummaryCard } from "./ui/TraceSummaryCard";
import { useTraceDrawerViewModel } from "./model/useTraceDrawerViewModel";
import "./TraceDrawer.css";

interface TraceDrawerProps {
  traceId: string | null;
  open: boolean;
  onClose: () => void;
}

export function TraceDrawer({ traceId, open, onClose }: TraceDrawerProps) {
  const vm = useTraceDrawerViewModel(traceId, open);
  const trace = vm.trace;
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !vm.resuming) onClose();
      }}
    >
      <DialogContent className="trace-dialog flex max-w-6xl flex-col gap-0 overflow-hidden p-0">
        <div className="trace-dialog-header flex shrink-0 flex-wrap items-start justify-between gap-3 border-0 border-b border-solid border-border px-5 py-5 pr-14 sm:px-7 sm:pr-14">
          <div className="grid gap-1">
            <DialogTitle>{trace?.group_name || "任务详情"}</DialogTitle>
            <DialogDescription className="flex flex-wrap items-center gap-2">
              {trace && (
                <>
                  <StatusTag status={vm.effectiveStatus} />
                  <span className="inline-flex min-w-0 items-center gap-1.5 font-mono text-xs">
                    <PlatformIcon platform={trace.platform} className="size-4" />
                    <span className="min-w-0 break-all">
                      {trace.platform} · {trace.group_id}
                    </span>
                  </span>
                </>
              )}
              {!trace && "查看阶段记录、日志与报告"}
            </DialogDescription>
          </div>
          <div className="trace-dialog-actions flex gap-2">
            <Button
              size="sm"
              variant="outline"
              onClick={vm.refresh}
              disabled={vm.loading || vm.refreshing}
            >
              <IconRefresh
                aria-hidden="true"
                className={vm.loading || vm.refreshing ? "animate-spin" : undefined}
              />
              刷新
            </Button>
            {trace && trace.status !== "running" && (
              <Button size="sm" onClick={() => vm.setResumeModalOpen(true)} disabled={vm.resuming}>
                <IconPlayerPlay aria-hidden="true" />
                继续分析
              </Button>
            )}
          </div>
        </div>
        <div className="trace-dialog-body min-h-0 space-y-5 overflow-y-auto px-5 py-5 sm:px-7">
          {vm.error && (
            <p role="alert" className="m-0 text-sm text-destructive">
              {vm.error}
            </p>
          )}
          {vm.actionError && !vm.resumeModalOpen && (
            <p role="alert" className="m-0 text-sm text-destructive">
              {vm.actionError}
            </p>
          )}
          {vm.notice && (
            <p role="status" className="m-0 text-sm text-muted-foreground">
              {vm.notice}
            </p>
          )}
          {!vm.loading && !trace && vm.logsError && (
            <p role="alert" className="m-0 text-sm text-destructive">
              {vm.logsError}
            </p>
          )}
          {!vm.loading && !trace && vm.logs.length > 0 && (
            <TraceLogViewer key={traceId} logs={vm.logs} />
          )}
          {vm.loading ? (
            <LoadingState skeleton className="py-12 text-center text-muted-foreground">
              正在加载任务详情…
            </LoadingState>
          ) : (
            trace && (
              <>
                {trace.status === "running" && (
                  <p role="status" className="m-0 flex items-center gap-2 text-sm text-primary-ink">
                    <IconLoader2
                      aria-hidden="true"
                      className="size-4 shrink-0 motion-safe:animate-spin"
                    />
                    <span>
                      正在{trace.current_stage ? formatStageName(trace.current_stage) : "准备分析"}
                      ，详情自动更新。
                    </span>
                  </p>
                )}
                {trace.status === "skipped" && (
                  <p className="m-0 rounded-xl bg-muted px-4 py-3 text-sm">
                    {trace.error_message || "本次任务已跳过，具体原因未记录。"}
                  </p>
                )}
                {trace.status === "aborted" &&
                  trace.error_stage === "DISPATCH_REPORT" &&
                  trace.error_message && (
                    <div
                      role="alert"
                      className="rounded-xl border border-border bg-muted px-4 py-3"
                    >
                      <p className="m-0 font-medium">请核对群内报告</p>
                      <p className="mb-0 mt-1 text-sm leading-6 text-muted-foreground">
                        {trace.error_message}
                      </p>
                    </div>
                  )}
                {trace.status === "failed" && (
                  <div
                    role="alert"
                    className="rounded-xl border border-solid border-destructive/35 bg-destructive/5 px-4 py-3"
                  >
                    <p className="m-0 font-medium text-destructive">
                      {trace.error_stage
                        ? `${formatStageName(trace.error_stage)}失败`
                        : "分析未完成"}
                    </p>
                    <p className="mb-0 mt-1 whitespace-pre-wrap break-words text-sm">
                      {trace.error_message || "未记录具体原因，请查看阶段记录和日志。"}
                    </p>
                  </div>
                )}
                <TraceSummaryCard
                  trace={trace}
                  downloading={vm.downloading}
                  onPreviewFile={vm.previewFile}
                  onDownloadFile={vm.downloadFile}
                />
                <section
                  aria-label="执行过程"
                  className="border-0 border-t border-solid border-border pt-4"
                >
                  <div className="mb-4 flex items-center justify-between gap-3">
                    <h2 className="m-0 flex items-center gap-2 text-base font-medium">
                      <IconListTree aria-hidden="true" className="size-5 text-secondary-ink" />
                      执行过程
                    </h2>
                    <span className="text-xs text-muted-foreground">
                      {trace.spans?.length ?? 0} 个阶段
                    </span>
                  </div>
                  <SpanTimeline
                    spans={trace.spans || []}
                    totalDurationMs={trace.duration_ms ?? undefined}
                    currentStage={trace.current_stage ?? undefined}
                    taskStatus={trace.status}
                  />
                </section>
                <details className="border-0 border-t border-solid border-border pt-4">
                  <summary className="cursor-pointer font-medium focus-visible:outline-2 focus-visible:outline-ring">
                    耗时、内存与传输
                  </summary>
                  <div className="mt-3">
                    <TraceMetricsChart trace={trace} />
                  </div>
                </details>
                {vm.logsError && (
                  <p role="alert" className="m-0 text-sm text-destructive">
                    {vm.logsError}
                  </p>
                )}
                <TraceLogViewer key={trace.trace_id} logs={vm.logs} />
                {trace.stack_trace && (
                  <details>
                    <summary className="cursor-pointer focus-visible:outline-2 focus-visible:outline-ring">
                      异常堆栈
                    </summary>
                    <pre className="max-h-80 overflow-auto rounded-xl bg-muted p-3 text-xs whitespace-pre-wrap break-words">
                      {trace.stack_trace}
                    </pre>
                  </details>
                )}
                <details>
                  <summary className="cursor-pointer text-sm text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring">
                    完整任务记录
                  </summary>
                  <pre className="max-h-96 overflow-auto rounded-xl bg-muted p-3 text-xs whitespace-pre-wrap break-words">
                    {JSON.stringify(trace, null, 2)}
                  </pre>
                </details>
              </>
            )
          )}
        </div>
        <ReportPreviewModal
          open={vm.previewOpen}
          loading={vm.previewLoading}
          report={vm.previewReport}
          error={vm.previewError || vm.actionError}
          downloading={vm.downloading}
          onClose={vm.closePreview}
          onRetry={() => {
            if (vm.previewReport)
              void vm.previewFile(vm.previewReport.filename, Boolean(vm.previewReport.is_html));
          }}
          onDownload={(report) => void vm.downloadFile(report.filename, Boolean(report.is_html))}
        />
        <ResumeTaskModal
          open={vm.resumeModalOpen}
          loading={vm.resuming}
          error={vm.actionError}
          onCancel={() => vm.setResumeModalOpen(false)}
          onConfirm={vm.confirmResume}
        />
      </DialogContent>
    </Dialog>
  );
}
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";
