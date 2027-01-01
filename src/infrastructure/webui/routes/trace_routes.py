"""
WebUI 链路观测与指标路由 (Trace & Metrics Routes)
处理执行链路检索、详情追溯、Span 树展开、KPI 指标概览、时序趋势图表及基础维度元数据查询。
"""

from __future__ import annotations

import asyncio
import math
import time
from typing import TYPE_CHECKING, NotRequired, TypedDict

from ....shared.constants import AnalysisStage
from ....shared.trace_context import TraceContext
from ....shared.type_guards import is_object_collection, is_string_mapping
from ....utils.logger import logger
from ...analysis.utils.llm_utils import get_llm_runtime_snapshot
from ...platform.factory import PlatformAdapterFactory
from ..web_compat import (
    WebApiResponse,
    error_response,
    json_response,
    request,
)


class PlatformMetadataDTO(TypedDict):
    """平台元数据 DTO"""

    id: str
    type: str
    display_name: str
    label: str


class ProviderMetadataDTO(TypedDict):
    """LLM Provider 元数据 DTO"""

    id: str
    name: str
    type: str
    label: str
    provider: NotRequired[str]


class PersonaMetadataDTO(TypedDict):
    """人格元数据 DTO"""

    id: str
    name: str
    label: str


if TYPE_CHECKING:
    from astrbot.api.star import Context
    from astrbot.core.persona_mgr import PersonaManager
    from astrbot.core.platform.manager import PlatformManager
    from astrbot.core.provider.manager import ProviderManager

    from ....application.dto.webui_dto import TraceListQueryDTO, TrendsQueryDTO
    from ....application.services.analysis_application_service import (
        AnalysisApplicationService,
    )
    from ...persistence.trace_sqlite_store import TraceSQLiteStore
    from ..active_task_manager import ActiveTaskManager


class TraceRoutes:
    """链路观测与指标 Web API 路由处理器。"""

    def __init__(
        self,
        context: Context,
        trace_store: TraceSQLiteStore,
        active_task_manager: ActiveTaskManager,
        analysis_service: AnalysisApplicationService | None = None,
    ) -> None:
        self.context = context
        self.trace_store = trace_store
        self.active_task_manager = active_task_manager
        self.analysis_service = analysis_service

    async def api_list_traces(self) -> WebApiResponse:
        """分页与条件筛选 Trace 列表"""
        try:
            limit_raw = request.query.get("limit", "20")
            offset_raw = request.query.get("offset", "0")
            try:
                limit = int(limit_raw) if str(limit_raw).strip() else 20
            except (ValueError, TypeError):
                limit = 20
            try:
                offset = int(offset_raw) if str(offset_raw).strip() else 0
            except (ValueError, TypeError):
                offset = 0

            group_id = (request.query.get("group_id") or "").strip() or None
            status = (request.query.get("status") or "").strip() or None
            trigger_type = (request.query.get("trigger_type") or "").strip() or None
            search = (request.query.get("search") or "").strip() or None
            start_time_raw = (request.query.get("start_time") or "").strip()
            end_time_raw = (request.query.get("end_time") or "").strip()
            sort_by = (request.query.get("sort_by") or "").strip() or "started_at"
            sort_order = (request.query.get("sort_order") or "").strip() or "desc"
            before_raw = request.query.get("before_time")
            before_id = (request.query.get("before_id") or "").strip() or None
            before_time = None
            if before_raw is not None or before_id is not None:
                try:
                    before_time = float(before_raw) if before_raw is not None else None
                except (ValueError, TypeError):
                    return error_response("分页游标格式不正确", status_code=400)
                if (
                    before_time is None
                    or not math.isfinite(before_time)
                    or not before_id
                    or sort_by != "started_at"
                    or sort_order != "desc"
                    or offset != 0
                ):
                    return error_response(
                        "分页游标仅支持时间倒序，不能同时指定偏移", status_code=400
                    )
            limit = max(1, min(200, limit))
            offset = max(0, offset)

            start_time = None
            if start_time_raw:
                try:
                    start_time = float(start_time_raw)
                except (ValueError, TypeError):
                    start_time = None

            end_time = None
            if end_time_raw:
                try:
                    end_time = float(end_time_raw)
                except (ValueError, TypeError):
                    end_time = None

            query_dto: TraceListQueryDTO = {
                "limit": limit,
                "offset": offset,
                "group_id": group_id,
                "status": status,
                "trigger_type": trigger_type,
                "search": search,
                "start_time": start_time,
                "end_time": end_time,
                "sort_by": sort_by,
                "sort_order": sort_order,
            }

            items, total = await asyncio.to_thread(
                self.trace_store.list_traces,
                limit=limit + 1,
                offset=query_dto.get("offset", 0),
                group_id=query_dto.get("group_id"),
                status=query_dto.get("status"),
                trigger_type=query_dto.get("trigger_type"),
                search=query_dto.get("search"),
                start_time=query_dto.get("start_time"),
                end_time=query_dto.get("end_time"),
                sort_by=query_dto.get("sort_by", "started_at"),
                sort_order=query_dto.get("sort_order", "desc"),
                before_time=before_time,
                before_id=before_id,
                platform=request.query.get("platform"),
            )
            return json_response(
                {
                    "status": "ok",
                    "data": {
                        "items": items[:limit],
                        "total": total,
                        "has_more": len(items) > limit,
                    },
                }
            )
        except Exception as e:
            logger.error(f"查询 Trace 列表异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_acknowledge_trace(self, trace_id: str) -> WebApiResponse:
        """保存任务提醒的人工知晓状态。

        Args:
            trace_id: 需要标记或恢复提醒的任务编号。

        Returns:
            知晓时间回执；输入无效、记录不存在或任务未结束时返回相应错误。
        """
        try:
            body = await request.json()
        except Exception:
            return error_response("请求内容不是有效的 JSON。", status_code=400)
        if not is_string_mapping(body):
            return error_response("请明确指定是否已知晓。", status_code=400)
        acknowledged = body.get("acknowledged")
        if not isinstance(acknowledged, bool):
            return error_response("请明确指定是否已知晓。", status_code=400)
        try:
            stamp = await asyncio.to_thread(
                self.trace_store.set_trace_acknowledgement, trace_id, acknowledged
            )
            return json_response(
                {
                    "status": "ok",
                    "data": {"trace_id": trace_id, "acknowledged_at": stamp},
                }
            )
        except KeyError:
            return error_response("找不到这条分析记录，可能已经清理。", status_code=404)
        except ValueError as exc:
            return error_response(str(exc), status_code=409)
        except Exception as exc:
            logger.error(f"保存任务知晓标记失败: {exc}", exc_info=True)
            return error_response("知晓状态未能保存，请稍后重试。", status_code=500)

    async def api_get_distinct_groups(self) -> WebApiResponse:
        """默认按历史记录筛选群聊，指定 QQ 实例时只列出其已登记且允许分析的群。"""
        try:
            qq_instance = request.query.get("qq_platform_id")
            if qq_instance is not None:
                service = self.analysis_service
                if not service:
                    return error_response("分析服务未初始化", status_code=503)
                # 精确匹配实例，防止同一协议下不同机器人的群标识混用。
                adapter = service.bot_manager.get_all_adapters().get(qq_instance)
                if not adapter or adapter.platform_name not in (
                    "qq_official",
                    "qq_official_webhook",
                ):
                    return error_response(
                        "请选择已连接的 QQ 官方机器人实例", status_code=400
                    )
                seen = await adapter.get_group_list()
                # 历史记录只补充同实例群名，失败任务里填错的群号不能成为候选。
                history = await asyncio.to_thread(
                    self.trace_store.get_distinct_groups, by_session=True
                )
                names = {
                    item["group_id"]: item["group_name"]
                    for item in history
                    if item["platform"] == qq_instance
                }
                options = [
                    {
                        "group_id": gid,
                        "group_name": names.get(gid, gid),
                        "platform": qq_instance,
                    }
                    for gid in dict.fromkeys(seen)
                    if gid and service.is_target_allowed(gid, qq_instance)
                ]
                return json_response({"status": "ok", "data": options})

            groups = await asyncio.to_thread(
                self.trace_store.get_distinct_groups,
                by_session=request.query.get("by_session") == "true",
            )
            return json_response({"status": "ok", "data": groups})
        except Exception as e:
            logger.error(f"查询群组列表异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_get_platforms(self) -> WebApiResponse:
        """获取当前 AstrBot 中已注册并就绪的所有聊天平台列表（基于 AstrBot 原生 PlatformMetadata）"""
        try:
            platforms: list[PlatformMetadataDTO] = []
            seen_ids: set[str] = set()
            type_display_map = {
                "aiocqhttp": "OneBot v11",
                "qq_official": "QQ 官方机器人",
                "qq_official_webhook": "QQ 官方 Webhook",
                "lark": "飞书",
                "telegram": "Telegram",
                "discord": "Discord",
                "satori": "Satori 协议",
            }

            # 1. 优先从 AstrBot 原生 platform_manager 获取标准元数据
            platform_manager: PlatformManager | None = getattr(
                self.context, "platform_manager", None
            )
            if platform_manager and hasattr(platform_manager, "get_insts"):
                insts = platform_manager.get_insts() or []
                for inst in insts:
                    try:
                        meta = (
                            inst.meta()
                            if callable(getattr(inst, "meta", None))
                            else None
                        )
                        p_id = (
                            getattr(meta, "id", None)
                            or (
                                getattr(inst, "config", {}).get("id")
                                if isinstance(getattr(inst, "config", None), dict)
                                else None
                            )
                            or ""
                        )
                        p_type = (
                            getattr(meta, "name", "")
                            or (
                                getattr(inst, "config", {}).get("type", "")
                                if isinstance(getattr(inst, "config", None), dict)
                                else ""
                            )
                            or ""
                        )
                        if (
                            not p_id
                            or p_id in seen_ids
                            or not PlatformAdapterFactory.is_supported(p_type)
                        ):
                            continue

                        meta_display = getattr(meta, "adapter_display_name", "")
                        display_name = (
                            meta_display
                            if (meta_display and meta_display != p_type)
                            else type_display_map.get(p_type, p_type)
                        )
                        label = (
                            display_name
                            if (p_id in (p_type, display_name))
                            else f"{display_name} ({p_id})"
                        )

                        seen_ids.add(p_id)
                        platforms.append(
                            {
                                "id": str(p_id),
                                "type": str(p_type),
                                "display_name": str(display_name),
                                "label": str(label),
                            }
                        )
                    except Exception:
                        pass

            # 2. 兜底补全已在 bot_manager 注册的适配器
            if self.analysis_service and self.analysis_service.bot_manager:
                for (
                    p_id,
                    adp,
                ) in self.analysis_service.bot_manager.get_all_adapters().items():
                    if p_id in seen_ids:
                        continue
                    p_name = adp.platform_name
                    display_name = type_display_map.get(
                        p_name, type(adp).__name__.replace("Adapter", "")
                    )
                    label = (
                        display_name if p_id == p_name else f"{display_name} ({p_id})"
                    )
                    seen_ids.add(p_id)
                    platforms.append(
                        {
                            "id": str(p_id),
                            "type": str(p_name),
                            "display_name": str(display_name),
                            "label": str(label),
                        }
                    )

            return json_response({"status": "ok", "data": platforms})
        except Exception as e:
            logger.error(f"获取平台列表异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_get_providers(self) -> WebApiResponse:
        """获取当前 AstrBot 中已就绪的所有 LLM Provider 列表"""
        try:
            providers: list[ProviderMetadataDTO] = []
            seen_ids: set[str] = set()
            provider_getter = getattr(self.context, "get_all_providers", None)
            if not callable(provider_getter):
                provider_mgr: ProviderManager | None = getattr(
                    self.context, "provider_manager", None
                )
                provider_getter = (
                    getattr(provider_mgr, "get_all_providers", None)
                    if provider_mgr
                    else None
                )

            if callable(provider_getter):
                raw_list = provider_getter()
                provider_list: list[object] = (
                    list(raw_list) if is_object_collection(raw_list) else []
                )
                for p in provider_list:
                    try:
                        meta_getter = getattr(p, "meta", None)
                        meta = meta_getter() if callable(meta_getter) else None
                        p_id = (
                            getattr(meta, "id", None)
                            or (
                                getattr(p, "config", {}).get("id")
                                if isinstance(getattr(p, "config", None), dict)
                                else None
                            )
                            or getattr(p, "id", None)
                            or str(p)
                        )
                        if not p_id or p_id in seen_ids:
                            continue
                        p_name = (
                            getattr(meta, "name", None)
                            or getattr(meta, "model", None)
                            or p_id
                        )
                        p_type = getattr(meta, "provider_type", "")
                        seen_ids.add(p_id)
                        item: ProviderMetadataDTO = {
                            "id": str(p_id),
                            "name": str(p_name),
                            "type": str(p_type),
                            "label": f"{p_name} ({p_id})"
                            if p_name != p_id
                            else str(p_name),
                        }
                        # 宿主已合并模型与服务商来源，只读取用于展示的品牌字段。
                        raw_config: object = getattr(p, "provider_config", None)
                        if is_string_mapping(raw_config):
                            provider = raw_config.get("provider")
                            if isinstance(provider, str) and provider.strip():
                                item["provider"] = provider.strip()
                        providers.append(item)
                    except Exception:
                        pass
            return json_response({"status": "ok", "data": providers})
        except Exception as e:
            logger.error(f"获取 Provider 列表异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_get_personas(self) -> WebApiResponse:
        """获取当前 AstrBot 中配置的所有人格 (Persona) 列表"""
        try:
            personas: list[PersonaMetadataDTO] = []
            seen_ids: set[str] = set()
            pm: PersonaManager | None = getattr(self.context, "persona_manager", None)
            if pm:
                for p in getattr(pm, "personas_v3", []) or []:
                    p_name = (
                        p.get("name")
                        if is_string_mapping(p)
                        else getattr(p, "name", None)
                    )
                    if isinstance(p_name, str) and p_name and p_name not in seen_ids:
                        seen_ids.add(p_name)
                        personas.append(
                            {
                                "id": str(p_name),
                                "name": str(p_name),
                                "label": str(p_name),
                            }
                        )
                for p in getattr(pm, "personas", []) or []:
                    p_id = getattr(p, "persona_id", None) or getattr(p, "name", None)
                    p_name = getattr(p, "name", None) or p_id
                    if p_id and p_id not in seen_ids:
                        seen_ids.add(p_id)
                        personas.append(
                            {
                                "id": str(p_id),
                                "name": str(p_name),
                                "label": f"{p_name} ({p_id})"
                                if p_name != p_id
                                else str(p_name),
                            }
                        )
            return json_response({"status": "ok", "data": personas})
        except Exception as e:
            logger.error(f"获取 Persona 列表异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_get_trace_detail(self, trace_id: str) -> WebApiResponse:
        """获取单个 Trace 的完整 Span 树与上下文指标"""
        try:
            trace = await asyncio.to_thread(self.trace_store.get_trace, trace_id)
            active_trace = TraceContext.get_active_trace(trace_id)
            if trace and trace.get("status") == "running" and active_trace:
                # 磁盘中已有启动快照时，仍需返回内存里的实时轮次；终态始终以仓储为准。
                return json_response({"status": "ok", "data": active_trace.to_dict()})
            if trace and trace.get("status") == "running" and active_trace is None:
                # 查询内存期间任务可能已结束，重新确认仓储，避免返回旧的运行状态。
                trace = (
                    await asyncio.to_thread(self.trace_store.get_trace, trace_id)
                ) or trace
            if trace:
                return json_response({"status": "ok", "data": trace})

            task_info = None
            for t in self.active_task_manager.get_active_tasks():
                if t.get("task_id") == trace_id:
                    task_info = t
                    break

            if active_trace or task_info:
                task_started_at = task_info.get("started_at") if task_info else None
                if active_trace:
                    started_at = active_trace.started_at
                elif isinstance(task_started_at, (int, float)):
                    started_at = float(task_started_at)
                else:
                    started_at = time.time()

                current_stage = (
                    active_trace.current_stage
                    if (active_trace and active_trace.current_stage)
                    else (
                        str(task_info.get("current_stage", ""))
                        if task_info
                        else AnalysisStage.FETCH_MESSAGES.value
                    )
                )
                spans = list(active_trace.spans) if active_trace else []
                context_metrics = active_trace.context_metrics if active_trace else None
                token_usage = active_trace.token_usage if active_trace else None

                group_id_val = (active_trace.group_id if active_trace else "") or (
                    str(task_info.get("group_id", "")) if task_info else ""
                )
                group_name_val = (active_trace.group_name if active_trace else "") or (
                    str(task_info.get("group_name", "")) if task_info else ""
                )
                platform_val = (active_trace.platform if active_trace else "") or (
                    str(task_info.get("platform", "")) if task_info else ""
                )
                trigger_type_val = (
                    active_trace.trigger_type if active_trace else ""
                ) or (
                    str(task_info.get("trigger_type", "manual"))
                    if task_info
                    else "manual"
                )

                return json_response(
                    {
                        "status": "ok",
                        "data": {
                            "trace_id": trace_id,
                            "group_id": group_id_val,
                            "group_name": group_name_val,
                            "platform": platform_val,
                            "trigger_type": trigger_type_val,
                            "status": "running",
                            "started_at": started_at,
                            "completed_at": None,
                            "duration_ms": round((time.time() - started_at) * 1000),
                            "error_stage": None,
                            "error_message": None,
                            "stack_trace": None,
                            "extra": dict(active_trace.metadata)
                            if active_trace
                            else {},
                            "spans": spans,
                            "context_metrics": context_metrics,
                            "token_usage": token_usage,
                            "current_stage": current_stage,
                        },
                    }
                )

            # 宿主桥接可能丢弃 HTTP 错误详情，只有主动请求空结果的客户端才使用 200。
            if request.query.get("missing_ok") == "1":
                return json_response({"status": "ok", "data": None})
            return error_response(f"Trace {trace_id} not found", status_code=404)
        except Exception as e:
            logger.error(f"查询 Trace 详情异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_get_metrics_summary(self) -> WebApiResponse:
        """获取顶部 KPI 与 Token 统计概览"""
        try:
            summary = await asyncio.to_thread(self.trace_store.get_metrics_summary)
            summary["llm_runtime"] = get_llm_runtime_snapshot()
            return json_response({"status": "ok", "data": summary})
        except Exception as e:
            logger.error(f"获取指标概览异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_get_analytics_trends(self) -> WebApiResponse:
        """获取时序趋势统计（支持按小时或按天细粒度切换，并包含服务商与模型统计）"""
        try:
            granularity = (request.query.get("granularity") or "day").strip().lower()
            if granularity not in ("hour", "day"):
                granularity = "day"
            range_count_str = (request.query.get("range_count") or "").strip()
            try:
                range_count = (
                    int(range_count_str)
                    if range_count_str
                    else (48 if granularity == "hour" else 14)
                )
            except (ValueError, TypeError):
                range_count = 48 if granularity == "hour" else 14

            trends_query: TrendsQueryDTO = {
                "granularity": granularity,
                "range_count": range_count,
            }

            trends_data = await asyncio.to_thread(
                self.trace_store.get_analytics_trends,
                granularity=trends_query.get("granularity", "day"),
                range_count=trends_query.get("range_count", 14),
            )
            return json_response({"status": "ok", "data": trends_data})
        except Exception as e:
            logger.error(f"获取趋势图表数据异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)
