"""
WebUI 报告产物管理路由 (Report Routes)
处理历史报告查询、文件详情/Base64预览与免 Token 模板重新渲染。
"""

from __future__ import annotations

import asyncio
import base64
import math
import re
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

from ....utils.logger import logger
from ...reporting.template_installer import TemplateInstallError, validate_template_name
from ..web_compat import WebApiResponse, error_response, json_response, request

if TYPE_CHECKING:
    from os import stat_result

    from ....application.dto.webui_dto import (
        ReportContentQueryDTO,
        RerenderReportRequestDTO,
    )
    from ....application.services.analysis_application_service import (
        AnalysisApplicationService,
    )
    from ...persistence.trace_sqlite_store import TraceSQLiteStore
    from ...reporting.dispatcher import ReportDispatcher


class ReportHistoryItemDTO(TypedDict):
    """历史报告文件元数据契约"""

    filename: str
    size_bytes: int
    modified_at: float
    created_at: float
    absolute_path: str
    is_html: bool
    is_comic: bool
    report_type: str
    group_id: str
    group_name: str
    platform: str
    trace_id: str


class ReportRoutes:
    """报告产物 Web API 路由处理器。"""

    trace_store: TraceSQLiteStore
    analysis_service: AnalysisApplicationService | None
    report_dispatcher: ReportDispatcher | None
    report_output_dir: Path | None

    def __init__(
        self,
        trace_store: TraceSQLiteStore,
        analysis_service: AnalysisApplicationService | None,
        report_dispatcher: ReportDispatcher | None = None,
        report_output_dir: Path | None = None,
    ) -> None:
        self.trace_store = trace_store
        self.analysis_service = analysis_service
        self.report_dispatcher = report_dispatcher
        self.report_output_dir = report_output_dir
        self._scanned_directories: set[Path] = set()

    async def api_get_report_history(self) -> WebApiResponse:
        """获取历史生成的报告文件列表（支持图片与 HTML 报告，包含群号、群名与平台归属精准解析）"""
        try:
            # 解析服务端分页与过滤参数
            query_limit = 20
            query_offset = 0
            query_group_id: str | None = None
            query_search: str | None = None

            try:
                raw_limit = request.query.get("limit")
                if raw_limit:
                    query_limit = max(1, min(100, int(raw_limit)))
                raw_offset = request.query.get("offset")
                if raw_offset:
                    query_offset = max(0, int(raw_offset))
                raw_group = request.query.get("group_id")
                if raw_group and str(raw_group).strip():
                    query_group_id = str(raw_group).strip()
                raw_search = request.query.get("search")
                if raw_search and str(raw_search).strip():
                    query_search = str(raw_search).strip()
            except Exception:
                pass

            try:
                start_time = (
                    float(request.query["start_time"])
                    if request.query.get("start_time")
                    else None
                )
                end_time = (
                    float(request.query["end_time"])
                    if request.query.get("end_time")
                    else None
                )
                if any(
                    value is not None and not math.isfinite(value)
                    for value in (start_time, end_time)
                ):
                    raise ValueError("日期必须是有限数值")
                if (
                    start_time is not None
                    and end_time is not None
                    and start_time > end_time
                ):
                    raise ValueError("开始日期不能晚于结束日期")
                report_type = request.query.get("report_type", "")
                if report_type not in {"", "comic", "html", "image"}:
                    raise ValueError("报告类型不正确")
                sort_order = request.query.get("sort_order", "desc")
                if sort_order not in {"asc", "desc"}:
                    raise ValueError("排序方向不正确")
            except (ValueError, TypeError) as exc:
                return error_response(str(exc), status_code=400)

            reports, effective_total = await asyncio.to_thread(
                self._load_report_history,
                query_limit,
                query_offset,
                query_group_id,
                query_search,
                start_time,
                end_time,
                sort_order,
                request.query.get("platform"),
                report_type,
            )

            # 响应数据：标准分页结构 { items, total }，同时顶层保留 items 键兼容部分直接读取
            return json_response(
                {
                    "status": "ok",
                    "data": {
                        "items": reports,
                        "total": effective_total,
                        "limit": query_limit,
                        "offset": query_offset,
                    },
                }
            )
        except Exception as e:
            logger.error(f"查询历史报告异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    def _load_report_history(
        self,
        query_limit: int,
        query_offset: int,
        query_group_id: str | None,
        query_search: str | None,
        start_time: float | None = None,
        end_time: float | None = None,
        sort_order: str = "desc",
        platform: str | None = None,
        report_type: str = "",
    ) -> tuple[list[ReportHistoryItemDTO], int]:
        """在线程中完成历史产物查询和旧文件索引补录。

        Args:
            query_limit: 分页大小。
            query_offset: 分页偏移。
            query_group_id: 可选群号过滤条件。
            query_search: 可选文件或追踪号关键词。
            start_time: 可选生成时间下界。
            end_time: 可选生成时间上界。
            sort_order: 全局生成时间排序方向。
            platform: 平台标识，空字符串筛选未记录平台的产物。
            report_type: 产物类型，空字符串表示全部。

        Returns:
            当前分页记录及过滤后的总数。
        """
        # 群名可参考唯一平台的历史；同号多平台不能套用最后一条分析的身份。
        group_info_map: dict[str, dict[str, str]] = {}
        ambiguous: set[str] = set()
        for group in self.trace_store.get_distinct_groups(by_session=True):
            group_id = group["group_id"]
            if group_id in group_info_map:
                ambiguous.add(group_id)
            else:
                group_info_map[group_id] = group
        for group_id in ambiguous:
            group_info_map[group_id] = {}
        candidate_dirs: list[Path] = []
        if self.report_output_dir:
            candidate_dirs.append(self.report_output_dir)

        # 兼容自托管 HTML 输出目录
        cfg_mgr = (
            self.analysis_service.config_manager
            if self.analysis_service
            else (
                self.report_dispatcher.config_manager
                if self.report_dispatcher
                else None
            )
        )
        if cfg_mgr:
            custom_html_dir = cfg_mgr.get_html_output_dir() or ""
            if custom_html_dir:
                p = Path(custom_html_dir)
                if p not in candidate_dirs:
                    candidate_dirs.append(p)

        # 旧文件仅在索引为空且目录尚未扫描时补录，空筛选不触发反复全盘扫描。
        pending_dirs = [
            d
            for d in candidate_dirs
            if d.is_dir() and d.resolve() not in self._scanned_directories
        ]
        if pending_dirs and self.trace_store.count_report_artifacts() == 0:
            self._scan_report_history(pending_dirs, group_info_map)
        self._scanned_directories.update(d.resolve() for d in pending_dirs)

        # 单次 SELECT 固定元数据集合；核验文件后再分页，计数和列表来自同一集合。
        # 为保证删除文件后总数准确，需要核验所有匹配路径，但不读取文件内容或递归扫描。
        artifacts = self.trace_store.query_report_artifacts(
            group_id=query_group_id,
            search=query_search,
            limit=None,
            start_time=start_time,
            end_time=end_time,
            sort_order=sort_order,
            platform=platform,
        )
        reports = self._read_indexed_reports(artifacts, candidate_dirs, group_info_map)
        if report_type:
            reports = [item for item in reports if item["report_type"] == report_type]
        return reports[query_offset : query_offset + query_limit], len(reports)

    def _read_indexed_reports(
        self,
        db_artifacts: list[dict[str, object]],
        candidate_dirs: list[Path],
        group_info_map: dict[str, dict[str, str]],
    ) -> list[ReportHistoryItemDTO]:
        """解析索引记录并验证实际产物仍在允许的报告目录中。

        Args:
            db_artifacts: 当前查询匹配的数据库索引记录。
            candidate_dirs: 允许读取的报告目录。
            group_info_map: 群名与平台映射。

        Returns:
            仍有可读文件的历史报告列表。
        """
        reports: list[ReportHistoryItemDTO] = []
        seen_paths: set[Path] = set()
        missing: list[tuple[str, str, float]] = []
        for art in db_artifacts:
            fn = str(art.get("filename") or "")
            rel_p = str(art.get("relative_path") or fn)
            g_id = str(art.get("group_id") or "")
            t_id = str(art.get("trace_id") or "")

            matched_file: Path | None = None
            for d in candidate_dirs:
                cand = d / rel_p
                if cand.resolve().is_relative_to(d.resolve()) and cand.is_file():
                    matched_file = cand
                    break
                if "/" in rel_p or "\\" in rel_p:
                    cand2 = d / Path(rel_p).name
                    if cand2.resolve().is_relative_to(d.resolve()) and cand2.is_file():
                        matched_file = cand2
                        break

            if not matched_file:
                # 仅清理确定不存在的文件，不把权限问题或目录离线当成永久删除。
                try:
                    paths = [
                        d / name
                        for d in candidate_dirs
                        for name in (rel_p, Path(rel_p).name)
                    ]
                    created = art.get("created_at")
                    if (
                        paths
                        and all(d.is_dir() for d in candidate_dirs)
                        and all(not p.exists() for p in paths)
                        and isinstance(created, (int, float))
                    ):
                        missing.append((fn, rel_p, float(created)))
                except OSError:
                    pass
                continue

            res_p = matched_file.resolve()
            if res_p in seen_paths:
                continue
            seen_paths.add(res_p)

            try:
                stat = matched_file.stat()
                stem = matched_file.stem
                is_html = matched_file.suffix.lower() == ".html"
                is_comic = stem.lower().startswith("comic_") or stem.startswith("漫画_")
                g_info = group_info_map.get(g_id, {})
                raw_created = art.get("created_at")
                art_ts: float = (
                    float(raw_created)
                    if isinstance(raw_created, (int, float, str))
                    and str(raw_created).strip()
                    else stat.st_mtime
                )
                reports.append(
                    {
                        "filename": matched_file.name,
                        "size_bytes": stat.st_size,
                        "modified_at": art_ts,
                        "created_at": art_ts,
                        "absolute_path": str(res_p),
                        "is_html": is_html,
                        "is_comic": is_comic,
                        "report_type": "comic"
                        if is_comic
                        else ("html" if is_html else "image"),
                        "group_id": g_id or stem,
                        "group_name": str(
                            art.get("group_name") or g_info.get("group_name", "")
                        ),
                        "platform": str(art.get("platform") or ""),
                        "trace_id": t_id,
                    }
                )
            except Exception:
                pass

        self.trace_store.delete_missing_report_artifacts(missing)
        return reports

    def _scan_report_history(
        self,
        candidate_dirs: list[Path],
        group_info_map: dict[str, dict[str, str]],
    ) -> list[ReportHistoryItemDTO]:
        """扫描旧报告并补录索引，供首次升级或文件丢失后的查询回退。

        Args:
            candidate_dirs: 允许读取的报告目录。
            group_info_map: 已知群组名称及平台信息。

        Returns:
            按生成时间倒序排列的历史报告列表。
        """
        reports: list[ReportHistoryItemDTO] = []
        seen_paths: set[Path] = set()
        valid_exts = {".png", ".jpg", ".jpeg", ".html"}
        all_files: list[Path] = []
        for d in candidate_dirs:
            if not d.exists() or not d.is_dir():
                continue
            for p in d.rglob("*"):
                if (
                    not p.is_file()
                    or p.suffix.lower() not in valid_exts
                    or any(part.startswith(".") for part in p.relative_to(d).parts)
                ):
                    continue
                resolved = p.resolve()
                if not resolved.is_relative_to(d.resolve()) or resolved in seen_paths:
                    continue
                seen_paths.add(resolved)
                all_files.append(p)

        report_trace_map: dict[str, str] = {}
        try:
            report_trace_map = self.trace_store.get_report_trace_map()
        except Exception:
            pass

        file_stats: list[tuple[Path, stat_result]] = []
        for file_path in all_files:
            try:
                file_stats.append((file_path, file_path.stat()))
            except OSError:
                # 文件可能在枚举后被清理或变为不可读，单个文件失败不阻断历史查询。
                continue

        for file_path, stat in sorted(
            file_stats,
            key=lambda item: item[1].st_mtime,
            reverse=True,
        ):
            try:
                stem = file_path.stem
                is_html = file_path.suffix.lower() == ".html"
                is_comic = stem.lower().startswith("comic_") or stem.startswith("漫画_")
                trace_id = report_trace_map.get(file_path.name, "")
                group_id = ""

                # 优先通过数据库已登记群号精确匹配
                for known_gid in sorted(group_info_map.keys(), key=len, reverse=True):
                    if not known_gid:
                        continue
                    if re.search(rf"(?:^|_){re.escape(known_gid)}(?:_|$)", stem):
                        group_id = known_gid
                        break

                # 若未匹配到已知群，按结构化模式解析群号
                if not group_id:
                    m = re.match(
                        r"^(?:report|群聊分析报告|comic|漫画)_(.+?)_(?:\d{4}-?\d{2}-?\d{2}|\d{8})(?:_\d{6})?(?:_([a-zA-Z0-9_\-]+))?$",
                        stem,
                        re.IGNORECASE,
                    )
                    if m:
                        group_id = m.group(1)
                        if m.group(2) and not trace_id:
                            cand = m.group(2)
                            if "_" in cand or len(cand) < 26:
                                trace_id = cand
                    else:
                        m = re.match(
                            r"^(?:report|群聊分析报告|comic|漫画)_(.+?)_\d+$",
                            stem,
                            re.IGNORECASE,
                        )
                        if m:
                            group_id = m.group(1)
                        else:
                            m = re.match(
                                r"^(?:report|群聊分析报告|comic|漫画)_(.+?)$",
                                stem,
                                re.IGNORECASE,
                            )
                            group_id = m.group(1) if m else stem

                if (not group_id or group_id == stem) and (
                    file_path.parent.name in group_info_map
                    or re.match(r"^\d{5,12}$", file_path.parent.name)
                ):
                    group_id = file_path.parent.name

                if not trace_id:
                    trace_id = report_trace_map.get(file_path.name, "")
                if not trace_id:
                    for tid in set(report_trace_map.values()):
                        if tid and tid in stem:
                            trace_id = tid
                            break

                g_info = group_info_map.get(group_id, {})
                reports.append(
                    {
                        "filename": file_path.name,
                        "size_bytes": stat.st_size,
                        "modified_at": stat.st_mtime,
                        "created_at": stat.st_mtime,
                        "absolute_path": str(file_path.resolve()),
                        "is_html": is_html,
                        "is_comic": is_comic,
                        "report_type": "comic"
                        if is_comic
                        else ("html" if is_html else "image"),
                        "group_id": group_id,
                        "group_name": g_info.get("group_name", ""),
                        "platform": g_info.get("platform", ""),
                        "trace_id": trace_id,
                    }
                )

                # 自愈补录入数据库，使后续查询永久走索引
                try:
                    fmt = "html" if is_html else "image"
                    self.trace_store.register_report_artifact(
                        filename=file_path.name,
                        group_id=group_id,
                        file_format=fmt,
                        relative_path=str(file_path.resolve()),
                        created_at=stat.st_mtime,
                        trace_id=trace_id,
                    )
                except Exception:
                    pass
            except Exception:
                pass

        return reports

    async def api_get_report_content(self) -> WebApiResponse:
        """获取单个历史报告文件（图片或 HTML）的内容用于在线预览与下载"""
        try:
            # GET 只读取查询参数，不等待不存在的请求体。
            filename = str(request.query.get("filename") or "").strip()
            if not filename:
                return error_response("Missing filename parameter", status_code=400)

            query_dto: ReportContentQueryDTO = {"filename": filename}
            safe_filename = Path(query_dto["filename"]).name
            target_file: Path | None = None

            search_dirs: list[Path] = []
            if self.report_output_dir:
                search_dirs.append(self.report_output_dir)
            cfg_mgr = (
                self.analysis_service.config_manager
                if self.analysis_service
                else (
                    self.report_dispatcher.config_manager
                    if self.report_dispatcher
                    else None
                )
            )
            if cfg_mgr:
                custom_html_dir = cfg_mgr.get_html_output_dir() or ""
                if custom_html_dir:
                    p = Path(custom_html_dir)
                    if p.exists() and p not in search_dirs:
                        search_dirs.append(p)

            for d in search_dirs:
                cand = d / safe_filename
                if cand.is_file() and cand.exists():
                    target_file = cand
                    break
                sub_matches = [p for p in d.rglob(safe_filename) if p.is_file()]
                if sub_matches:
                    target_file = sub_matches[0]
                    break

            if not target_file:
                return error_response(
                    f"Report file {safe_filename} not found", status_code=404
                )

            ext = target_file.suffix.lower().lstrip(".")
            is_html = ext in {"html", "htm"}
            stat = target_file.stat()

            if is_html:
                raw_text = await asyncio.to_thread(
                    target_file.read_text, encoding="utf-8", errors="replace"
                )
                return json_response(
                    {
                        "status": "ok",
                        "data": {
                            "filename": safe_filename,
                            "size_bytes": stat.st_size,
                            "modified_at": stat.st_mtime,
                            "absolute_path": str(target_file.resolve()),
                            "is_html": True,
                            "html_content": raw_text,
                        },
                    },
                    compress=True,
                )
            mime_type = f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
            content = await asyncio.to_thread(target_file.read_bytes)
            b64_content = base64.b64encode(content).decode("utf-8")
            return json_response(
                {
                    "status": "ok",
                    "data": {
                        "filename": safe_filename,
                        "size_bytes": stat.st_size,
                        "modified_at": stat.st_mtime,
                        "absolute_path": str(target_file.resolve()),
                        "is_html": False,
                        "data_url": f"data:{mime_type};base64,{b64_content}",
                    },
                },
                compress=True,
            )
        except Exception as e:
            logger.error(f"读取历史报告内容异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_rerender_report(self) -> WebApiResponse:
        """免 Token 切换模板重新渲染历史分析报告"""
        try:
            body = await request.json()
        except Exception:
            body = {}

        group_id = str(
            body.get("group_id") or request.query.get("group_id") or ""
        ).strip()
        date_str = str(
            body.get("date_str") or request.query.get("date_str") or ""
        ).strip()
        template_name = str(
            body.get("template_name")
            or body.get("template")
            or request.query.get("template_name")
            or request.query.get("template")
            or "default"
        ).strip()
        try:
            template_name = validate_template_name(template_name)
        except TemplateInstallError:
            return error_response("模板名包含非法字符。", status_code=400)
        render_format = str(
            body.get("render_format") or request.query.get("render_format") or "image"
        ).strip()
        platform_id = (
            str(body.get("platform_id"))
            if body.get("platform_id") is not None
            else request.query.get("platform_id")
        )
        trace_id = str(
            body.get("trace_id") or request.query.get("trace_id") or ""
        ).strip()

        if not group_id:
            return error_response("缺少群号参数 group_id", status_code=400)
        if not date_str:
            import datetime as _dt

            date_str = _dt.datetime.now().strftime("%Y-%m-%d")

        rerender_dto: RerenderReportRequestDTO = {
            "group_id": group_id,
            "date_str": date_str,
            "template_name": template_name,
            "render_format": render_format,
            "platform_id": platform_id,
            "trace_id": trace_id,
        }

        if not self.analysis_service:
            return error_response("分析服务未初始化", status_code=500)

        try:
            if trace_id:
                source = await asyncio.to_thread(self.trace_store.get_trace, trace_id)
                if not source or str(source.get("group_id", "")) != group_id:
                    return error_response(
                        "无法确认原任务归属，请从分析记录选择报告后重试",
                        status_code=400,
                    )
                source_platform = str(source.get("platform", ""))
                if not source_platform:
                    return error_response(
                        "原任务未记录平台实例，无法安全重绘；已有报告仍可查看和下载",
                        status_code=400,
                    )
                source_platform = self.analysis_service.bot_manager.resolve_platform_id(
                    source_platform
                )
                if (
                    platform_id
                    and self.analysis_service.bot_manager.resolve_platform_id(
                        platform_id
                    )
                    != source_platform
                ):
                    return error_response(
                        "所选平台与原任务不一致，请刷新报告列表后重试", status_code=400
                    )
                rerender_dto["platform_id"] = source_platform
            elif not platform_id:
                return error_response(
                    "请选择平台实例或具体分析任务后重绘", status_code=400
                )
            target_platform = self.analysis_service.bot_manager.resolve_platform_id(
                rerender_dto.get("platform_id")
            )
            if not self.analysis_service.is_target_allowed(
                rerender_dto["group_id"], target_platform
            ):
                return error_response("报告所属群当前无分析权限", status_code=403)
            result = await self.analysis_service.rerender_report(
                group_id=rerender_dto["group_id"],
                date_str=rerender_dto["date_str"],
                template_name=rerender_dto["template_name"],
                platform_id=rerender_dto.get("platform_id"),
                render_format=rerender_dto["render_format"],
                trace_id=rerender_dto["trace_id"] or None,
            )
            if not result.get("success"):
                return error_response(
                    str(result.get("reason", "重新渲染失败")), status_code=400
                )
            return json_response({"status": "ok", "data": result})
        except ValueError as e:
            return error_response(str(e), status_code=400)
        except Exception as e:
            logger.error(f"重新渲染报告异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)
