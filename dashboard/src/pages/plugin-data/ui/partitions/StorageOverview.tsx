import { InlineSkeleton, LoadingSkeleton, LoadingState } from "@/shared/ui/loading-state";
import { useInitialLoading } from "@/shared/lib/useInitialLoading";
import { IconDatabase, IconFolders, IconRefresh, IconTypography } from "@tabler/icons-react";
import FolderOpen from "kubai-icons-react/icons/folder-open";
import type { ManagedPartition } from "@/entities/plugin-data/api/managedFilesApi";
import { partitionPresentation } from "@/entities/plugin-data/model/partitionPresentation";
import type { useManagedFiles } from "@/features/manage-stored-files/model/useManagedFiles";
import { formatBytes } from "@/shared/lib/formatters";
import { Button } from "@/shared/ui/button";

export function StorageOverview({
  vm,
  onSelect,
}: {
  vm: Pick<
    ReturnType<typeof useManagedFiles>,
    "totals" | "partitions" | "error" | "overviewLoading" | "refresh"
  >;
  onSelect: (partition: ManagedPartition) => void;
}) {
  const { totalBytes, totalFiles, assetBytes } = vm.totals;
  const initialLoading = useInitialLoading(vm.overviewLoading, vm.partitions.length > 0);
  const unavailable = !vm.partitions.length && (initialLoading || !!vm.error);
  return (
    <>
      <dl aria-busy={vm.overviewLoading} className="m-0 grid gap-4 sm:grid-cols-3">
        <div className="metric-tile metric-tile-highlight">
          <dt className="text-sm text-muted-foreground">
            <IconDatabase aria-hidden="true" className="size-4 shrink-0 text-primary-ink" />
            插件文件占用
          </dt>
          <dd className="m-0 mt-3 text-2xl font-semibold leading-tight tabular-nums">
            {initialLoading ? <InlineSkeleton /> : unavailable ? "—" : formatBytes(totalBytes)}
          </dd>
          <dd className="m-0 mt-2 min-h-5 text-sm text-muted-foreground">
            {initialLoading ? (
              <InlineSkeleton className="w-24" />
            ) : !unavailable ? (
              `共 ${totalFiles} 个文件`
            ) : null}
          </dd>
        </div>
        <div className="metric-tile">
          <dt className="text-sm text-muted-foreground">
            <IconFolders aria-hidden="true" className="size-4 shrink-0 text-primary-ink" />
            受管理分区
          </dt>
          <dd className="m-0 mt-3 text-2xl font-semibold leading-tight tabular-nums">
            {initialLoading ? <InlineSkeleton /> : unavailable ? "—" : vm.partitions.length}
          </dd>
          <dd className="m-0 mt-2 min-h-5 text-sm text-muted-foreground">按用途提供管理入口</dd>
        </div>
        <div className="metric-tile metric-tile-consumption">
          <dt className="text-sm text-muted-foreground">
            <IconTypography aria-hidden="true" className="size-4 shrink-0 text-primary-ink" />
            字体与原始素材
          </dt>
          <dd className="m-0 mt-3 text-2xl font-semibold leading-tight tabular-nums">
            {initialLoading ? <InlineSkeleton /> : unavailable ? "—" : formatBytes(assetBytes)}
          </dd>
          <dd className="m-0 mt-2 min-h-5 text-sm text-muted-foreground">可按模板补齐和替换</dd>
        </div>
      </dl>
      {vm.error && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-destructive/10 p-3 text-sm text-destructive"
        >
          <span className="break-words">{vm.error}</span>
          <Button variant="outline" disabled={vm.overviewLoading} onClick={() => void vm.refresh()}>
            重试
          </Button>
        </div>
      )}
      <section className="grid min-w-0 gap-3" aria-label="存储分区明细与管理">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="m-0 flex items-center gap-3 text-base font-medium">
            <span className="content-icon bg-primary-soft text-primary-ink">
              <FolderOpen data-kubai size={32} trigger="none" />
            </span>
            存储分区明细与管理
          </h2>
          <Button variant="outline" disabled={vm.overviewLoading} onClick={() => void vm.refresh()}>
            <IconRefresh
              aria-hidden="true"
              className={vm.overviewLoading ? "animate-spin" : undefined}
            />
            刷新概览
          </Button>
        </div>
        <div className="relative min-w-0">
          {vm.overviewLoading && <LoadingState overlay>正在读取存储概览…</LoadingState>}
          <div
            className="min-w-0 max-w-full overflow-x-auto rounded-xl border border-border"
            tabIndex={0}
            role="region"
            aria-label="存储分区表格，可横向滚动"
            aria-busy={vm.overviewLoading}
          >
            <table className="ui-data-table w-full min-w-[860px] border-collapse text-left text-sm">
              <thead className="bg-muted/60 text-muted-foreground">
                <tr>
                  <th scope="col" className="p-3 font-medium">
                    数据分区
                  </th>
                  <th scope="col" className="p-3 text-right font-medium">
                    文件
                  </th>
                  <th scope="col" className="p-3 text-right font-medium">
                    占用空间
                  </th>
                  <th scope="col" className="w-28 p-3 font-medium">
                    占比
                  </th>
                  <th scope="col" className="p-3 font-medium">
                    分区用途与能力
                  </th>
                  <th scope="col" className="p-3 font-medium">
                    操作
                  </th>
                </tr>
              </thead>
              <tbody>
                {initialLoading && (
                  <tr aria-hidden="true">
                    <td colSpan={6} className="p-4">
                      <LoadingSkeleton variant="table" />
                    </td>
                  </tr>
                )}
                {vm.partitions.map((item) => {
                  const ratio =
                    totalBytes > 0
                      ? Math.min(100, Math.max(0, (item.size_bytes / totalBytes) * 100))
                      : 0;
                  return (
                    <tr key={item.key} className="border-t border-border">
                      <th scope="row" className="w-56 p-3 font-normal">
                        <span className="font-medium">{item.name}</span>
                        <code className="mt-1 block max-w-56 break-all text-xs text-muted-foreground">
                          {item.directory}
                        </code>
                      </th>
                      <td className="p-3 text-right tabular-nums">{item.count}</td>
                      <td className="whitespace-nowrap p-3 text-right tabular-nums text-foreground">
                        {formatBytes(item.size_bytes)}
                      </td>
                      <td className="p-3">
                        <span className="text-xs tabular-nums text-muted-foreground">
                          {ratio > 0 && ratio < 1 ? "< 1" : Math.round(ratio)}%
                        </span>
                        <div
                          className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted"
                          role="meter"
                          aria-label={`${item.name}占总空间`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={ratio}
                          aria-valuetext={`${Number(ratio.toFixed(1))}%`}
                        >
                          <div
                            className="h-full rounded-full bg-primary-ink"
                            style={{ width: `${ratio}%` }}
                          />
                        </div>
                      </td>
                      <td className="p-3">
                        <p className="m-0">{item.description}</p>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {partitionPresentation[item.key]?.capabilities.map((label) => (
                            <span
                              key={label}
                              className="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground"
                            >
                              {label}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="p-3">
                        <Button variant="tonal" size="sm" onClick={() => onSelect(item)}>
                          管理
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!vm.partitions.length && !initialLoading && !vm.error && (
              <div className="content-empty border-0">
                <span className="content-icon bg-primary-soft text-primary-ink">
                  <FolderOpen data-kubai size={40} trigger="none" />
                </span>
                <p className="m-0 text-sm text-muted-foreground">暂无受管理分区</p>
              </div>
            )}
          </div>
        </div>
      </section>
    </>
  );
}
