import { IconDownload, IconEye, IconPalette, IconArrowUpRight } from "@tabler/icons-react";
import Code from "kubai-icons-react/icons/code";
import Image from "kubai-icons-react/icons/image";
import BookOpen from "kubai-icons-react/icons/book-open";
import type { ReportItem } from "@/entities/report/model/types";
import { Button } from "@/shared/ui/button";
import { formatTimestamp } from "@/shared/lib/formatters";
import { PlatformIcon } from "@/entities/group/ui/PlatformIcon";

interface ReportListProps {
  reports: ReportItem[];
  downloadingFiles: ReadonlySet<string>;
  onPreview: (report: ReportItem) => void;
  onDownload: (report: ReportItem) => void;
  onRerender: (report: ReportItem) => void;
  onViewTrace?: (id: string) => void;
}

export function ReportList({
  reports,
  downloadingFiles,
  onPreview,
  onDownload,
  onRerender,
  onViewTrace,
}: ReportListProps) {
  return (
    <ul aria-label="报告文件" className="m-0 grid list-none gap-3 p-0">
      {reports.map((report) => {
        const isHtml = Boolean(report.is_html || /\.html?$/i.test(report.filename));
        const isComic = Boolean(report.is_comic || /^(comic_|漫画_)/i.test(report.filename));
        const Icon = isComic ? BookOpen : isHtml ? Code : Image;
        const time = report.modified_at ?? report.created_at;
        const busy = downloadingFiles.has(report.filename);
        const kind = isComic ? "群漫画" : isHtml ? "交互式 HTML" : "图片报告";
        return (
          <li
            key={report.filename}
            className="report-file-row grid min-w-0 grid-cols-[4.5rem_minmax(0,1fr)] gap-x-4 gap-y-3 rounded-xl border border-solid border-border bg-card px-3 py-4 sm:px-5 sm:gap-x-5 lg:grid-cols-[5rem_minmax(0,1fr)_auto] lg:items-center"
          >
            <button
              type="button"
              aria-label={`预览文件 ${report.filename}`}
              onClick={() => onPreview(report)}
              className="report-file-cover flex min-h-24 w-full flex-col items-center justify-center gap-2 self-start rounded-lg border-0 bg-transparent px-1 py-3 text-muted-foreground sm:row-span-2 lg:row-span-1"
            >
              <span
                className={
                  isComic
                    ? "content-icon bg-content-media-soft text-content-media"
                    : "content-icon bg-content-report-soft text-content-report"
                }
              >
                <Icon data-kubai size={32} trigger="none" />
              </span>
              <span className="text-xs">{kind}</span>
            </button>
            <div className="min-w-0 space-y-2">
              <p className="m-0 break-words text-base font-medium leading-snug">
                {report.group_name || report.group_id || "群聊未记录"}
              </p>
              <p className="m-0 break-all font-mono text-xs leading-relaxed text-muted-foreground">
                {report.filename}
              </p>
              <p className="m-0 flex items-center gap-1.5 font-mono text-xs text-muted-foreground">
                <PlatformIcon platform={report.platform ?? undefined} className="size-4" />
                <span className="min-w-0 break-all">
                  {report.platform && !["auto", "default"].includes(report.platform) ? (
                    report.platform
                  ) : (
                    <span className="font-sans">平台未记录</span>
                  )}
                  {report.group_id && ` · ${report.group_id}`}
                </span>
              </p>
              <p className="m-0 flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums text-muted-foreground">
                <span>
                  {Number.isFinite(report.size_bytes) && report.size_bytes >= 0
                    ? `${(report.size_bytes / 1024).toFixed(1)} KB`
                    : "大小未记录"}
                </span>
                <span>
                  {typeof time === "number" && Number.isFinite(time)
                    ? formatTimestamp(time)
                    : "时间未记录"}
                </span>
              </p>
              {report.trace_id ? (
                onViewTrace ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-auto max-w-full gap-1 px-0 py-1 text-xs text-secondary-ink hover:bg-secondary-soft"
                    onClick={() => report.trace_id && onViewTrace(report.trace_id)}
                  >
                    查看任务
                    <IconArrowUpRight aria-hidden="true" />
                    <span className="truncate font-mono">{report.trace_id}</span>
                  </Button>
                ) : (
                  <p className="m-0 break-all font-mono text-xs text-muted-foreground">
                    {report.trace_id}
                  </p>
                )
              ) : (
                <span className="text-xs text-muted-foreground">未关联分析任务</span>
              )}
            </div>
            <div className="col-span-2 flex flex-wrap items-center gap-2 sm:col-span-1 sm:col-start-2 lg:col-start-3">
              <Button variant="tonal" size="sm" onClick={() => onPreview(report)}>
                <IconEye aria-hidden="true" />
                预览
              </Button>
              {!isComic && (
                <Button variant="outline" size="sm" onClick={() => onRerender(report)}>
                  <IconPalette aria-hidden="true" />
                  换模板
                </Button>
              )}
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => onDownload(report)}>
                <IconDownload aria-hidden="true" />
                {busy ? "下载中…" : "下载"}
              </Button>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
