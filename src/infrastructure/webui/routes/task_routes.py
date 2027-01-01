"""
WebUI 任务管理路由 (Task Routes)
处理群分析任务的手动触发、取消、断点续跑及活跃任务查询。
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
import uuid
from typing import TYPE_CHECKING, cast

from ....domain.value_objects.task_event import TaskEvent
from ....domain.value_objects.task_status import TaskStatus
from ....shared.constants import AnalysisStage
from ....shared.profile_context import ProfileRun, profile_run
from ....shared.trace_context import TraceContext
from ....shared.type_guards import is_string_mapping
from ....utils.logger import logger
from ..web_compat import WebApiResponse, error_response, json_response, request

if TYPE_CHECKING:
    from ....application.dto.webui_dto import (
        TaskCancelRequestDTO,
        TaskResumeRequestDTO,
        TaskTriggerRequestDTO,
    )
    from ....application.services.analysis_application_service import (
        AnalysisApplicationService,
    )
    from ....domain.value_objects import AnalysisResultPayload
    from ...persistence.trace_sqlite_store import TraceSQLiteStore
    from ...reporting.dispatcher import ReportDispatcher
    from ..active_task_manager import ActiveTaskManager


class TaskRoutes:
    """任务管理 Web API 路由处理器。"""

    trace_store: TraceSQLiteStore
    active_task_manager: ActiveTaskManager
    analysis_service: AnalysisApplicationService | None
    report_dispatcher: ReportDispatcher | None

    def __init__(
        self,
        trace_store: TraceSQLiteStore,
        active_task_manager: ActiveTaskManager,
        analysis_service: AnalysisApplicationService | None,
        report_dispatcher: ReportDispatcher | None = None,
    ) -> None:
        self.trace_store = trace_store
        self.active_task_manager = active_task_manager
        self.analysis_service = analysis_service
        self.report_dispatcher = report_dispatcher
        # 只串行化受理检查与登记，不覆盖后台分析、渲染或发送。
        self._submission_lock = asyncio.Lock()

    async def api_get_active_tasks(self) -> WebApiResponse:
        """获取当前正在执行的任务列表"""
        tasks = self.active_task_manager.get_active_tasks()
        return json_response({"status": "ok", "data": tasks})

    async def api_cancel_task(self) -> WebApiResponse:
        """手动取消正在执行的任务"""
        try:
            try:
                payload = await request.json()
            except Exception:
                payload = {}
            task_id = (
                str(payload.get("task_id", "")).strip()
                or request.query.get("task_id", "").strip()
            )
            if not task_id:
                return error_response("Missing task_id in request", status_code=400)

            cancel_dto: TaskCancelRequestDTO = {"task_id": task_id}

            success = await self.active_task_manager.cancel_task(cancel_dto["task_id"])
            if success:
                return json_response(
                    {
                        "status": "ok",
                        "message": f"Task {cancel_dto['task_id']} canceled successfully",
                    }
                )
            return error_response(
                f"Task {cancel_dto['task_id']} not found or already finished",
                status_code=404,
            )
        except Exception as e:
            logger.error(f"取消任务异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def api_trigger_task(self) -> WebApiResponse:
        """从 Web 界面手动触发群分析任务"""
        if not self.analysis_service:
            return error_response("分析服务未初始化", status_code=500)

        try:
            try:
                payload = await request.json()
            except Exception:
                payload = {}
            group_id = str(
                payload.get("group_id") or request.query.get("group_id") or ""
            ).strip()
            if not group_id:
                return error_response("group_id is required", status_code=400)

            group_name = str(
                payload.get("group_name")
                or request.query.get("group_name")
                or f"群 {group_id}"
            ).strip()
            platform = str(
                payload.get("platform") or request.query.get("platform") or ""
            ).strip()

            if not platform:
                adapters = self.analysis_service.bot_manager.get_all_adapters()
                if len(adapters) != 1:
                    return error_response(
                        "请选择准确的平台实例后再发起分析", status_code=400
                    )
                platform = next(iter(adapters))
            platform = self.analysis_service.bot_manager.resolve_platform_id(platform)
            if not self.analysis_service.is_target_allowed(group_id, platform):
                return error_response(
                    "目标群未通过基础名单或宿主未启用插件", status_code=403
                )
            if self.analysis_service.is_group_running(
                group_id, "daily", platform
            ) or self.active_task_manager.is_analysis_running(group_id, platform):
                return error_response(
                    "此会话的分析任务正在执行中，请稍后再试", status_code=409
                )

            trace_id = TraceContext.generate("web_manual", group_name)

            provider_id_raw = (
                payload.get("provider_id")
                if payload.get("provider_id") is not None
                else request.query.get("provider_id")
            )
            provider_id = (
                str(provider_id_raw).strip()
                if provider_id_raw is not None
                and str(provider_id_raw).strip()
                and str(provider_id_raw).strip() != "auto"
                else None
            )

            template_name_raw = (
                payload.get("template_name")
                or payload.get("template")
                or request.query.get("template_name")
                or request.query.get("template")
            )
            template_name = (
                str(template_name_raw).strip()
                if template_name_raw is not None
                and str(template_name_raw).strip()
                and str(template_name_raw).strip() != "auto"
                else None
            )

            trigger_dto: TaskTriggerRequestDTO = {
                "group_id": group_id,
                "group_name": group_name,
                "platform": platform,
                "provider_id": provider_id,
                "template_name": template_name,
            }

            async with self._submission_lock:
                # 预检查后读取请求及存盘都可能让出执行权，登记前必须再次确认。
                if self.analysis_service.is_group_running(
                    group_id, "daily", platform
                ) or self.active_task_manager.is_analysis_running(group_id, platform):
                    return error_response(
                        "此会话的分析任务正在执行中，请稍后再试", status_code=409
                    )
                await self._enqueue(trace_id, trigger_dto)

            return json_response(
                {
                    "status": "ok",
                    "data": {
                        "trace_id": trace_id,
                        "group_id": trigger_dto["group_id"],
                        "template_name": trigger_dto.get("template_name"),
                        "message": "Analysis task queued successfully",
                    },
                }
            )
        except ValueError as e:
            return error_response(str(e), status_code=400)
        except Exception as e:
            logger.error(f"触发分析任务异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def enqueue_trial(
        self,
        members: dict[str, str],
        *,
        send: bool,
        snapshots: dict[str, ProfileRun] | None = None,
    ) -> list[str]:
        """在同一提交锁内先校验全部会话，复用手动任务面板。"""
        if not self.analysis_service or not self.report_dispatcher:
            raise ValueError("报告服务尚未就绪")
        async with self._submission_lock:
            for sid in members:
                platform, _, group = sid.split(":", 2)
                if (
                    self.analysis_service.bot_manager.resolve_platform_id(platform)
                    != platform
                ):
                    raise ValueError(f"{sid} 实例不可用")
                if self.analysis_service.is_group_running(
                    group, "daily", platform
                ) or self.active_task_manager.is_analysis_running(group, platform):
                    raise ValueError(f"{sid} 已有任务运行中")
            queued: list[str] = []
            for sid, name in members.items():
                platform, _, group = sid.split(":", 2)
                trace_id = TraceContext.generate("web_manual", name)
                await self._enqueue(
                    trace_id,
                    {
                        "platform": platform,
                        "group_id": group,
                        "group_name": name,
                        "provider_id": None,
                        "template_name": None,
                    },
                    web_only=not send,
                    snapshot=snapshots[sid] if snapshots else None,
                )
                queued.append(trace_id)
            return queued

    async def _enqueue(
        self,
        trace_id: str,
        trigger_dto: TaskTriggerRequestDTO,
        *,
        web_only: bool = False,
        snapshot: ProfileRun | None = None,
    ) -> None:
        """登记已校验的手动任务。"""
        sid = f"{trigger_dto['platform']}:GroupMessage:{trigger_dto['group_id']}"
        if snapshot is None and self.analysis_service:
            snapshot = self.analysis_service.config_manager.capture_profile(sid)
        with profile_run(sid, snapshot=snapshot):
            asyncio_task = asyncio.create_task(
                self._run_triggered_task(
                    trace_id=trace_id,
                    group_id=trigger_dto["group_id"],
                    group_name=trigger_dto["group_name"],
                    platform=trigger_dto["platform"],
                    provider_id=trigger_dto.get("provider_id"),
                    template_name=trigger_dto.get("template_name"),
                    web_only=web_only,
                )
            )

        await self.active_task_manager.register_task(
            task_id=trace_id,
            group_id=trigger_dto["group_id"],
            group_name=trigger_dto["group_name"],
            platform=trigger_dto["platform"],
            trigger_type="web_ui",
            current_stage=AnalysisStage.FETCH_MESSAGES,
            asyncio_task=asyncio_task,
        )

    def _failure_message(self, reason: str, platform: str) -> str:
        """根据实际实例说明查空原因和下一步操作，保留未识别的错误详情。

        Args:
            reason: 分析服务返回的失败原因。
            platform: 实际执行任务的机器人实例标识。

        Returns:
            写入本次 WebUI 任务详情的说明。
        """
        if reason != "no_messages":
            return {
                "below_threshold": "有效消息数量未达到分析阈值，请扩大时间范围或检查阈值设置。",
                "muted": "机器人当前被禁言，请检查群内发言权限。",
                "llm_analysis_failed": "模型分析失败，请检查模型配置和任务日志。",
                "unknown": "分析未完成，请查看任务日志。",
            }.get(reason, reason)
        service = self.analysis_service
        adapter = (
            service.bot_manager.get_all_adapters().get(platform) if service else None
        )
        kind = adapter.get_platform_name() if adapter else ""
        if kind in ("qq_official", "qq_official_webhook"):
            return (
                "所选时间内没有读到本地消息。请核对群 OpenID、消息接收权限和保存范围。"
                "续跑会沿用原标识。若填了数字群号，请在「群聊管理」选择原机器人和群，重新发起分析。"
            )
        hint = {
            "telegram": "请确认机器人能收到群消息，检查隐私模式和消息保存范围。",
            "satori": "本地和远程历史都没有返回可用记录，请检查消息保存范围、连接及远端历史支持。",
            "onebot": "请核对群号，并确认协议端支持 get_group_msg_history。",
            "aiocqhttp": "请核对群号，并确认协议端支持 get_group_msg_history。",
            "lark": "请确认飞书机器人仍在群内，并核对应用的群消息读取权限。",
            "discord": "请确认选择的是文字频道，并检查「查看频道」和「读取消息历史」权限。",
            "discord_bot": "请确认选择的是文字频道，并检查「查看频道」和「读取消息历史」权限。",
        }.get(kind, "请检查机器人连接、群标识和分析时间范围。")
        return f"所选时间内没有读到可分析的消息。{hint}"

    async def _run_triggered_task(
        self,
        trace_id: str,
        group_id: str,
        group_name: str,
        platform: str,
        provider_id: str | None = None,
        template_name: str | None = None,
        web_only: bool = False,
    ) -> None:
        """后台异步执行触发任务"""
        if not self.analysis_service:
            return
        trace_ctx: TraceContext | None = None
        try:
            trace_ctx = await TraceContext.set_async(
                trace_id=trace_id,
                group_id=group_id,
                group_name=group_name,
                platform=platform,
                trigger_type="web_ui",
            )
            if provider_id:
                trace_ctx.metadata["override_provider_id"] = str(provider_id)
            if template_name and template_name != "auto":
                trace_ctx.metadata["override_template_name"] = str(template_name)
            bot_mgr = self.analysis_service.bot_manager
            target_platform = bot_mgr.resolve_platform_id(platform)
            trace_ctx.platform = target_platform

            result = await self.analysis_service.execute_daily_analysis(
                group_id=group_id,
                platform_id=target_platform,
                manual=True,
            )
            if result and result.get("success"):
                analysis_result = result.get("analysis_result")
                adapter = result.get("adapter")
                dispatch_platform_id = (
                    (bot_mgr.get_adapter_platform_id(adapter) if adapter else "")
                    or target_platform
                    or ""
                )
                trace_ctx.platform = str(dispatch_platform_id)
                if web_only:
                    if (
                        not self.report_dispatcher
                        or not is_string_mapping(analysis_result)
                        or not await self.report_dispatcher.preview_html(
                            group_id,
                            cast("AnalysisResultPayload", analysis_result),
                            target_platform,
                        )
                    ):
                        raise RuntimeError("未生成试跑报告")
                elif self.report_dispatcher and is_string_mapping(analysis_result):
                    try:
                        async with trace_ctx.span_async(
                            AnalysisStage.DISPATCH_REPORT,
                            {
                                "platform": dispatch_platform_id or "auto",
                                "group_id": group_id,
                            },
                        ):
                            await self.report_dispatcher.dispatch(
                                group_id,
                                cast("AnalysisResultPayload", analysis_result),
                                dispatch_platform_id,
                            )
                    except Exception as dispatch_err:
                        logger.error(
                            f"WebUI 报告发送异常 (群 {group_id}): {dispatch_err}",
                            exc_info=True,
                        )

                if trace_ctx.status == "running":
                    (await asyncio.to_thread(trace_ctx.finish, event=TaskEvent.SUCCEED))
            else:
                if trace_ctx.status == "running":
                    await asyncio.to_thread(
                        trace_ctx.finish,
                        event=TaskEvent.FAIL,
                        error_message=self._failure_message(
                            str(result.get("reason", "unknown"))
                            if result
                            else "unknown",
                            target_platform,
                        ),
                    )
        except asyncio.CancelledError:
            logger.info(f"触发分析任务已取消: {trace_id}")
            if trace_ctx is not None and trace_ctx.status == "running":
                try:
                    await asyncio.to_thread(
                        trace_ctx.finish,
                        event=TaskEvent.CANCEL,
                        error_message="任务已取消",
                    )
                except RuntimeError as transition_error:
                    logger.info(f"取消收尾时任务已由并发事件收敛: {transition_error}")
        except Exception as e:
            if trace_ctx is not None and trace_ctx.status == "running":
                await asyncio.to_thread(
                    trace_ctx.finish, event=TaskEvent.FAIL, error_message=str(e)
                )
            logger.error(f"任务 {trace_id} 执行出错: {e}", exc_info=True)
        finally:
            await self.active_task_manager.finish_task(trace_id)

    async def api_resume_task(self, trace_id: str) -> WebApiResponse:
        """从 Checkpoint 幂等恢复并重试任务"""
        if not self.analysis_service:
            return error_response("分析服务未初始化", status_code=500)

        try:
            trace_record = await asyncio.to_thread(self.trace_store.get_trace, trace_id)
            if not trace_record:
                return error_response(f"Trace {trace_id} not found", status_code=404)

            group_id = str(trace_record.get("group_id", ""))
            group_name = str(trace_record.get("group_name", ""))
            platform = str(trace_record.get("platform", ""))
            previous_status = str(trace_record.get("status", ""))
            if previous_status == TaskStatus.RUNNING.value:
                return error_response("任务仍在运行，不能重复续跑", status_code=409)
            if not platform:
                return error_response(
                    "原任务未记录平台实例，无法安全续跑，请选择会话重新分析",
                    status_code=400,
                )
            platform = self.analysis_service.bot_manager.resolve_platform_id(platform)
            if not self.analysis_service.is_target_allowed(group_id, platform):
                return error_response("原任务所属群当前无分析权限", status_code=403)
            if self.analysis_service.is_group_running(
                group_id, "daily", platform
            ) or self.active_task_manager.is_analysis_running(group_id, platform):
                return error_response(
                    "此会话已有分析任务，结束后再续跑", status_code=409
                )
            resume_trace_id = str(uuid.uuid4())
            # 归档日随源任务保留，避免历史续跑或跨日再次续跑误查当天快照。
            extra = trace_record.get("extra")
            archived_date = (
                extra.get("analysis_date") if is_string_mapping(extra) else None
            )
            date_str: str | None = None
            if isinstance(archived_date, str):
                try:
                    date_str = dt.date.fromisoformat(archived_date).isoformat()
                except ValueError:
                    pass
            started_at = trace_record.get("started_at")
            if (
                date_str is None
                and isinstance(started_at, (int, float))
                and math.isfinite(started_at)
            ):
                try:
                    date_str = dt.datetime.fromtimestamp(started_at).strftime(
                        "%Y-%m-%d"
                    )
                except (ValueError, OverflowError, OSError):
                    pass

            try:
                payload = await request.json()
            except Exception:
                payload = {}

            provider_id_raw = (
                payload.get("provider_id")
                if payload.get("provider_id") is not None
                else request.query.get("provider_id")
            )
            provider_id = (
                str(provider_id_raw).strip()
                if provider_id_raw is not None
                and str(provider_id_raw).strip()
                and str(provider_id_raw).strip() != "auto"
                else None
            )
            template_name_raw = (
                payload.get("template_name")
                or payload.get("template")
                or request.query.get("template_name")
                or request.query.get("template")
            )
            template_name = (
                str(template_name_raw).strip()
                if template_name_raw is not None
                and str(template_name_raw).strip()
                and str(template_name_raw).strip() != "auto"
                else None
            )

            resume_dto: TaskResumeRequestDTO = {
                "trace_id": resume_trace_id,
                "provider_id": provider_id,
                "template_name": template_name,
            }

            async with self._submission_lock:
                # 预检查后读取请求及存盘都可能让出执行权，登记前必须再次确认。
                if self.analysis_service.is_group_running(
                    group_id, "daily", platform
                ) or self.active_task_manager.is_analysis_running(group_id, platform):
                    return error_response(
                        "此会话的分析任务正在执行中，请稍后再试", status_code=409
                    )
                await asyncio.to_thread(
                    self.trace_store.save_trace,
                    {
                        "trace_id": resume_trace_id,
                        "group_id": group_id,
                        "group_name": group_name,
                        "platform": platform,
                        "trigger_type": "resume",
                        "status": TaskStatus.RUNNING.value,
                    },
                )

                asyncio_task = asyncio.create_task(
                    self._run_resumed_task(
                        trace_id=resume_dto["trace_id"],
                        checkpoint_trace_id=trace_id,
                        date_str=date_str,
                        group_id=group_id,
                        group_name=group_name,
                        platform=platform,
                        provider_id=resume_dto.get("provider_id"),
                        template_name=resume_dto.get("template_name"),
                    )
                )

                await self.active_task_manager.register_task(
                    task_id=resume_dto["trace_id"],
                    group_id=group_id,
                    group_name=group_name,
                    platform=platform,
                    trigger_type="resume",
                    current_stage=AnalysisStage.LLM_ANALYSIS,
                    asyncio_task=asyncio_task,
                )

            return json_response(
                {
                    "status": "ok",
                    "data": {
                        "trace_id": resume_dto["trace_id"],
                        "group_id": group_id,
                        "provider_id": resume_dto.get("provider_id"),
                        "template_name": resume_dto.get("template_name"),
                        "message": "Task resume queued successfully",
                    },
                }
            )
        except ValueError as e:
            return error_response(str(e), status_code=400)
        except Exception as e:
            logger.error(f"恢复任务异常: {e}", exc_info=True)
            return error_response(str(e), status_code=500)

    async def _run_resumed_task(
        self,
        trace_id: str,
        checkpoint_trace_id: str,
        group_id: str,
        group_name: str,
        platform: str,
        provider_id: str | None = None,
        template_name: str | None = None,
        date_str: str | None = None,
    ) -> None:
        """后台异步执行断点续跑"""
        if not self.analysis_service:
            return
        trace_ctx: TraceContext | None = None
        try:
            trace_ctx = await TraceContext.set_async(
                trace_id=trace_id,
                group_id=group_id,
                group_name=group_name,
                platform=platform,
                trigger_type="resume",
            )
            if provider_id:
                trace_ctx.metadata["override_provider_id"] = str(provider_id)
            if template_name and template_name != "auto":
                trace_ctx.metadata["override_template_name"] = str(template_name)
            bot_mgr = self.analysis_service.bot_manager
            target_platform = bot_mgr.resolve_platform_id(platform)
            trace_ctx.platform = target_platform

            result = await self.analysis_service.resume_analysis(
                trace_id=trace_id,
                checkpoint_trace_id=checkpoint_trace_id,
                group_id=group_id,
                platform_id=target_platform,
                template_name=template_name,
                date_str=date_str,
            )
            if result and result.get("success"):
                if result.get("fallback_to_fresh_run"):
                    trace_ctx.metadata["fallback_to_fresh_run"] = True
                    trace_ctx.metadata["fallback_reason"] = str(
                        result.get(
                            "fallback_reason",
                            "checkpoint_missing_auto_refetched",
                        )
                    )
                    trace_ctx.metadata["resumed_from"] = str(
                        result.get("resumed_from", "fresh_run_fallback")
                    )
                analysis_result = result.get("analysis_result")
                adapter = result.get("adapter")
                dispatch_platform_id = (
                    (bot_mgr.get_adapter_platform_id(adapter) if adapter else "")
                    or target_platform
                    or ""
                )
                trace_ctx.platform = str(dispatch_platform_id)
                if self.report_dispatcher and is_string_mapping(analysis_result):
                    try:
                        async with trace_ctx.span_async(
                            AnalysisStage.DISPATCH_REPORT,
                            {
                                "platform": dispatch_platform_id or "auto",
                                "group_id": group_id,
                            },
                        ):
                            await self.report_dispatcher.dispatch(
                                group_id,
                                cast("AnalysisResultPayload", analysis_result),
                                dispatch_platform_id,
                            )
                    except Exception as dispatch_err:
                        logger.error(
                            f"WebUI 续跑报告发送异常 (群 {group_id}): {dispatch_err}",
                            exc_info=True,
                        )

                if trace_ctx.status == "running":
                    (await asyncio.to_thread(trace_ctx.finish, event=TaskEvent.SUCCEED))
            else:
                if trace_ctx.status == "running":
                    await asyncio.to_thread(
                        trace_ctx.finish,
                        event=TaskEvent.FAIL,
                        error_message=self._failure_message(
                            str(result.get("reason", "unknown"))
                            if result
                            else "unknown",
                            target_platform,
                        ),
                    )
        except Exception as e:
            if trace_ctx is not None and trace_ctx.status == "running":
                await asyncio.to_thread(
                    trace_ctx.finish, event=TaskEvent.FAIL, error_message=str(e)
                )
            logger.error(f"续跑任务 {trace_id} 执行出错: {e}", exc_info=True)
        finally:
            await self.active_task_manager.finish_task(trace_id)
