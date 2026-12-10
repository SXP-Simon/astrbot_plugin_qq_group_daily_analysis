import { LoadingSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { useInitialLoading } from "@/shared/lib/useInitialLoading";
import Files from "kubai-icons-react/icons/files";
import { useState } from "react";
import type { useReportsViewModel } from "@/pages/reports/model/useReportsViewModel";
import type { ReportItem } from "@/entities/report/model/types";
import { NativeSelect } from "@/shared/ui/native-select";
import { Pagination } from "@/shared/ui/pagination";
import { ReportPreviewModal } from "@/widgets/report-preview-modal/ReportPreviewModal";
import { ReportList } from "@/widgets/report-list/ReportList";
import { ReportFilterBar } from "@/features/filter-reports/ui/ReportFilterBar";
import { RerenderReportModal } from "@/features/rerender-report/ui/RerenderReportModal";

interface ReportsPageProps {
  viewModel: ReturnType<typeof useReportsViewModel>;
  onViewTrace?: (traceId: string) => void;
}

export function ReportsPage({ viewModel: vm, onViewTrace }: ReportsPageProps) {
  const initialLoading = useInitialLoading(vm.loading, vm.reports.length > 0);
  const [rerenderingReport, setRerenderingReport] = useState<ReportItem | null>(null);

  return (
    <div className="space-y-5">
      <ReportFilterBar
        search={vm.search}
        reportType={vm.reportType}
        onReportTypeChange={vm.setReportType}
        selectedPlatform={vm.selectedPlatform}
        onPlatformChange={vm.setSelectedPlatform}
        selectedGroup={vm.selectedGroup}
        dateRange={vm.dateRange}
        groups={vm.groups}
        loading={vm.loading}
        onSearchChange={vm.setSearch}
        onGroupChange={vm.setSelectedGroup}
        onDateRangeChange={vm.setDateRange}
        onReset={vm.resetFilters}
        onRefresh={() => vm.refresh(false)}
      />
      {vm.hasUpdates && (
        <p role="status" className="text-sm text-primary-ink">
          报告有更新，点击“刷新”查看。当前页保持不变。
        </p>
      )}
      {vm.groupsError && (
        <p role="alert" className="m-0 text-sm text-destructive">
          {vm.groupsError}
        </p>
      )}
      {vm.error && (
        <p role="alert" className="m-0 text-sm text-destructive">
          {vm.error}
          {vm.rawReports.length > 0 && ` 当前保留第 ${vm.loadedPage} 页上次读取的报告。`}
        </p>
      )}
      {vm.downloadError && (
        <p role="alert" className="m-0 text-sm text-destructive">
          {vm.downloadError}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
        <span className="text-sm text-muted-foreground">
          {`共 ${vm.total} 份报告 · 本页 ${vm.reports.length} 份`}
        </span>
        <label className="flex items-center gap-2 whitespace-nowrap text-sm text-muted-foreground">
          时间排序
          <span className="block w-36">
            <NativeSelect
              value={vm.sortOrder}
              onChange={(event) => vm.setSortOrder(event.target.value === "asc" ? "asc" : "desc")}
            >
              <option value="desc">从新到旧</option>
              <option value="asc">从旧到新</option>
            </NativeSelect>
          </span>
        </label>
      </div>
      <div className="relative" aria-busy={vm.loading}>
        {vm.loading && <LoadingState overlay>正在读取报告…</LoadingState>}
        {vm.reports.length > 0 ? (
          <ReportList
            reports={vm.reports}
            downloadingFiles={vm.downloadingFiles}
            onPreview={vm.openPreview}
            onDownload={vm.downloadReport}
            onRerender={setRerenderingReport}
            onViewTrace={onViewTrace}
          />
        ) : initialLoading ? (
          <LoadingSkeleton variant="list" />
        ) : !vm.error ? (
          <div role="status" className="content-empty">
            <span className="content-icon bg-primary-soft text-primary-ink">
              <Files data-kubai size={40} trigger="none" />
            </span>
            <p className="m-0 text-sm text-muted-foreground">
              暂无符合条件的报告，可调整筛选或发起分析。
            </p>
          </div>
        ) : null}
      </div>
      {vm.total > 0 && (
        <Pagination
          page={vm.page}
          pageSize={vm.pageSize}
          total={vm.total}
          pageSizes={[10, 20, 50]}
          loading={vm.loading}
          onChange={vm.handlePageChange}
        />
      )}
      <ReportPreviewModal
        open={vm.previewOpen}
        loading={vm.previewLoading}
        error={vm.previewError}
        report={vm.selectedReport}
        downloading={Boolean(
          vm.selectedReport && vm.downloadingFiles.has(vm.selectedReport.filename),
        )}
        onClose={vm.closePreview}
        onRetry={() => {
          if (vm.selectedReport) void vm.openPreview(vm.selectedReport);
        }}
        onDownload={vm.downloadReport}
      />
      <RerenderReportModal
        open={Boolean(rerenderingReport)}
        report={rerenderingReport}
        onClose={() => setRerenderingReport(null)}
        onSuccess={() => vm.refresh(false, true)}
      />
    </div>
  );
}
