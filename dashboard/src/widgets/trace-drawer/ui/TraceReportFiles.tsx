import { IconDownload, IconEye, IconCode, IconPhoto, IconPalette } from "@tabler/icons-react";
import { Button } from "@/shared/ui/button";
import { formatBytes } from "@/shared/lib/formatters";

interface TraceReportFilesProps {
  files: { filename: string; isHtml: boolean; isComic: boolean; size?: number }[];
  downloading?: boolean;
  onPreviewFile: (filename: string, isHtml: boolean) => void;
  onDownloadFile: (filename: string, isHtml: boolean) => void;
}

export function TraceReportFiles({
  files,
  downloading,
  onPreviewFile,
  onDownloadFile,
}: TraceReportFilesProps) {
  if (files.length === 0) return null;
  return (
    <ul aria-label="报告文件" className="m-0 grid list-none gap-2 p-0">
      {files.map((file) => (
        <li
          key={file.filename}
          className="trace-report-file grid grid-cols-[auto_minmax(0,1fr)] items-center gap-2 rounded-xl bg-muted/60 px-3 py-2 sm:flex"
        >
          <span
            className={`inline-flex size-8 shrink-0 items-center justify-center rounded-lg ${file.isComic ? "bg-content-media-soft text-content-media" : file.isHtml ? "bg-secondary-soft text-secondary-ink" : "bg-content-report-soft text-content-report"}`}
          >
            {file.isComic ? (
              <IconPalette size={18} aria-hidden="true" />
            ) : file.isHtml ? (
              <IconCode size={18} aria-hidden="true" />
            ) : (
              <IconPhoto size={18} aria-hidden="true" />
            )}
          </span>
          <span className="min-w-0 flex-1 break-all font-mono text-xs">{file.filename}</span>
          <div className="col-span-2 flex flex-wrap items-center justify-end gap-2">
            <span className="mr-auto text-xs text-muted-foreground">
              {file.isComic ? "群漫画" : file.isHtml ? "HTML" : "图片"}
              {file.size != null ? ` · ${formatBytes(file.size)}` : ""}
            </span>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onPreviewFile(file.filename, file.isHtml)}
            >
              <IconEye aria-hidden="true" />
              预览
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={downloading}
              onClick={() => onDownloadFile(file.filename, file.isHtml)}
            >
              <IconDownload aria-hidden="true" />
              下载
            </Button>
          </div>
        </li>
      ))}
    </ul>
  );
}
