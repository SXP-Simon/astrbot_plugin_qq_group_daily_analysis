"""
自动调度器模块
负责定时任务和自动分析功能，支持传统单次分析与增量多次分析两种调度模式。
"""

from __future__ import annotations

import asyncio
import time as time_mod
from datetime import datetime
from typing import TYPE_CHECKING, Protocol, cast

from apscheduler.triggers.cron import CronTrigger

from ...application.services.analysis_application_service import DuplicateGroupTaskError
from ...domain.repositories.platform_adapter_repository import PlatformAdapterProtocol
from ...domain.value_objects.task_event import TaskEvent
from ...shared.constants import PLUGIN_NAME
from ...shared.profile_context import ProfileRun, profile_run
from ...shared.trace_context import TraceContext
from ...shared.type_guards import (
    is_string_mapping,
)
from ...utils.logger import logger
from ..messaging.message_sender import MessageSender
from ..reporting.dispatcher import ReportDispatcher
from .group_plans import GroupPlans
from .incremental_trigger import IncrementalTriggerCoordinator
from .target_resolver import ScheduledTargetResolver

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from astrbot.api.event import AstrMessageEvent
    from astrbot.api.star import Context

    from ...application.services.analysis_application_service import (
        AnalysisApplicationService,
    )
    from ...application.services.storage_maintenance_service import (
        StorageMaintenanceService,
    )
    from ...domain.value_objects import (
        AnalysisResultPayload,
        DailyAnalysisExecutionResult,
    )
    from ...entrypoints.plugin_host import PluginHostProtocol
    from ..config.config_manager import ConfigManager
    from ..platform.bot_manager import BotManager
    from ..reporting.generators import ReportGenerator

_SCHEDULED_DISPATCH_INFO_SECONDS = 1.0
_SCHEDULED_DISPATCH_WARN_SECONDS = 15.0

AUTO_ANALYSIS_SKIP_REASONS: dict[str, str] = {
    "below_threshold": "群聊有效发言数未达到设定的自动分析阈值，已安全跳过本次分析",
    "no_messages": "指定时间窗口内未获取到有效聊天记录，跳过本次分析",
    "no_incremental_data": "未检测到新的增量批次数据，无需生成分析报告",
    "target_removed": "群聊已移出定时分析名单，自动跳过",
    "bot_not_ready": "机器人实例未就绪或未完成连接初始化，跳过本次执行",
    "muted": "检测到群聊处于禁言状态，自动跳过",
    "already_running": "群聊分析任务已在执行中（并发锁拦截），本次调度跳过",
    "terminating": "系统正在停止中，跳过调度任务",
}


class SchedulerJobs(Protocol):
    """插件所需的调度器接口，补齐 APScheduler 的未标注参数。"""

    def add_job(
        self,
        func: Callable[[], Awaitable[None]],
        *,
        trigger: CronTrigger,
        id: str,
        replace_existing: bool,
        misfire_grace_time: int,
    ) -> object: ...
    def get_job(self, job_id: str) -> object | None: ...
    def remove_job(self, job_id: str) -> None: ...


class AutoScheduler:
    """自动调度器，支持传统模式和增量模式"""

    config_manager: ConfigManager
    analysis_service: AnalysisApplicationService
    bot_manager: BotManager
    report_generator: ReportGenerator | None
    html_render_func: Callable[..., Awaitable[str | bytes | None]] | None
    plugin_instance: PluginHostProtocol | None
    target_resolver: ScheduledTargetResolver
    message_sender: MessageSender
    report_dispatcher: ReportDispatcher
    incremental_trigger: IncrementalTriggerCoordinator | None = None
    storage_maintenance_service: StorageMaintenanceService | None = None

    def __init__(
        self,
        config_manager: ConfigManager,
        analysis_service: AnalysisApplicationService,
        bot_manager: BotManager,
        report_generator: ReportGenerator | None = None,
        html_render_func: Callable[..., Awaitable[str | bytes | None]] | None = None,
        plugin_instance: PluginHostProtocol | None = None,
        storage_maintenance_service: StorageMaintenanceService | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.analysis_service = analysis_service
        self.bot_manager = bot_manager
        self.report_generator = report_generator
        self.html_render_func = html_render_func
        self.plugin_instance = plugin_instance
        self.storage_maintenance_service = storage_maintenance_service

        # 初始化目标解析器
        self._plan_expiry: asyncio.TimerHandle | None = None
        self.plans = GroupPlans(config_manager, bot_manager, plugin_instance)
        self.target_resolver = ScheduledTargetResolver(config_manager, bot_manager)
        self.target_resolver.plans = self.plans

        # 初始化核心组件
        self.message_sender = MessageSender(bot_manager, config_manager)
        self.report_dispatcher = ReportDispatcher(
            config_manager, report_generator, self.message_sender
        )
        if html_render_func:
            self.report_dispatcher.set_html_render(html_render_func)

        self.scheduler_job_ids: list[str] = []  # 存储已注册的定时任务 ID
        self.last_executed_target = None  # 记录上次执行的具体时间点，防止重复执行

        self._terminating = False  # 终止标志位
        self._immediate_report_tasks: dict[str, asyncio.Task[None]] = {}
        self._immediate_report_versions: dict[str, int] = {}
        self.incremental_trigger = (
            IncrementalTriggerCoordinator(
                config_manager,
                plugin_instance,
                self._trigger_incremental_analysis,
                self._request_immediate_incremental_report,
            )
            if plugin_instance is not None
            else None
        )
        if self.incremental_trigger:
            self.incremental_trigger.plans = self.plans

    def set_bot_instance(self, bot_instance: object) -> None:
        """设置bot实例（保持向后兼容）"""
        self.bot_manager.set_bot_instance(bot_instance)

    def set_bot_self_ids(
        self, bot_self_ids: list[str | int] | str | int | None
    ) -> None:
        """设置bot ID（支持单个ID或ID列表）"""
        self.bot_manager.set_bot_self_ids(bot_self_ids)

    def set_bot_qq_ids(self, bot_qq_ids: list[str | int] | str | int | None) -> None:
        """设置bot QQ号（已弃用，使用 set_bot_self_ids）"""
        self.set_bot_self_ids(bot_qq_ids)

    async def get_platform_id_for_group(self, group_id: str | int) -> str | None:
        """根据群ID获取对应的平台ID（委托 ScheduledTargetResolver）。"""
        return await self.target_resolver.get_platform_id_for_group(group_id)

    async def _get_group_name_safe(
        self, group_id: str, platform_id: str | None = None
    ) -> str:
        """为 TraceID 生成解析可读的群名（委托 ScheduledTargetResolver）。"""
        return await self.target_resolver.get_group_name_safe(group_id, platform_id)

    # ================================================================
    # 任务注册与取消
    # ================================================================

    def schedule_jobs(self, context: Context) -> None:
        """根据分层名单配置注册定时任务。"""
        # 首先清理之前的任务
        self.unschedule_jobs(context)
        if self.plans.load_error:
            return

        # unschedule_jobs 会将 _terminating 设为 True (用于关闭场景),
        # 但 schedule_jobs 意味着插件仍在运行；因此需要重置此标志位
        self._terminating = False

        scheduler = context.cron_manager.scheduler

        # 0. 注册每日数据清理与空间回收任务（独立于自动群分析名单）
        self._schedule_storage_maintenance_job(scheduler)

        if (
            not self.config_manager.is_auto_analysis_enabled()
            and not self.plans.configured
        ):
            logger.info("定时分析名单为空且为白名单模式，不注册定时分析报告任务。")
            return

        temp = self.plans.state.active(datetime.now())
        if temp:
            self._plan_expiry = asyncio.get_running_loop().call_later(
                max(0, temp.until - time_mod.time()), self.schedule_jobs, context
            )

        # 1. 注册核心报告生成任务（涵盖全量分析与增量总结报告）
        # 每个配置的时间点都会触发一次解析
        logger.info("注册定时分析报告任务...")
        self._schedule_report_time_jobs(scheduler)

        # 2. 增量提取由群消息事件计数触发，此处不注册提取定时任务。
        if self.config_manager.get_incremental_enabled():
            logger.info("增量分析功能已开启，将按目标群新增消息数量触发。")
        else:
            logger.info("增量分析总开关未启用，仅执行传统定时全量分析。")

    def _schedule_report_time_jobs(self, scheduler: AsyncIOScheduler) -> None:
        """在配置的时间点注册报告生成任务。

        这些任务根据运行时解析出的生效模式，决定执行传统的全量分析还是增量汇报。
        """
        time_config = (
            self.plans.schedule_times()
            if self.plans.configured
            else self.config_manager.get_auto_analysis_time()
        )
        if isinstance(time_config, str):
            time_config = [time_config]
        if not time_config:
            logger.info("未配置定时分析时间，不注册定时报告任务。")
            return

        registered: set[tuple[int, int]] = set()
        for i, t_str in enumerate(time_config):
            try:
                t_str = str(t_str).replace("：", ":").strip()
                hour, minute = t_str.split(":")

                slot = (int(hour), int(minute))
                if slot in registered:
                    continue
                trigger = CronTrigger(hour=slot[0], minute=slot[1])
                job_id = f"astrbot_plugin_qq_group_daily_analysis_trigger_{i}"

                cast("SchedulerJobs", scheduler).add_job(
                    self._run_scheduled_report,
                    trigger=trigger,
                    id=job_id,
                    replace_existing=True,
                    misfire_grace_time=60,
                )
                registered.add(slot)
                self.scheduler_job_ids.append(job_id)
                logger.info(f"已注册定时报告任务: {t_str} (Job ID: {job_id})")

            except Exception as e:
                logger.error(f"注册定时任务失败 ({t_str}): {e}")

    def _schedule_storage_maintenance_job(self, scheduler: AsyncIOScheduler) -> None:
        """按配置注册每日数据清理与数据库空间回收定时任务。"""
        if self.storage_maintenance_service is None:
            return
        if not self.config_manager.get_storage_auto_cleanup_enabled():
            logger.info("定时数据清理未启用，跳过维护任务注册。")
            return
        cleanup_time = self.config_manager.get_storage_cleanup_time()
        try:
            hour, minute = map(int, cleanup_time.split(":"))
            trigger = CronTrigger(hour=hour, minute=minute)
            job_id = f"{PLUGIN_NAME}_storage_maintenance"
            cast("SchedulerJobs", scheduler).add_job(
                self._run_scheduled_storage_maintenance,
                trigger=trigger,
                id=job_id,
                replace_existing=True,
                misfire_grace_time=300,
            )
            self.scheduler_job_ids.append(job_id)
            logger.info(
                f"已注册每日数据清理与空间回收任务: {cleanup_time} (Job ID: {job_id})"
            )
        except Exception as e:
            logger.error(f"注册定时数据清理任务失败 ({cleanup_time}): {e}")

    async def _run_scheduled_storage_maintenance(self) -> None:
        """定时执行数据库过期记录清理、提示词瘦身与磁盘空间回收。"""
        if self._terminating or self.storage_maintenance_service is None:
            return
        if not self.config_manager.get_storage_auto_cleanup_enabled():
            return
        try:
            await self.storage_maintenance_service.run_maintenance(
                action="cleanup",
                trigger="scheduled",
            )
        except Exception as e:
            logger.error(f"定时数据清理任务执行失败: {e}", exc_info=True)

    def unschedule_jobs(self, context: Context) -> None:
        """取消定时任务"""
        self._terminating = True
        if self._plan_expiry:
            self._plan_expiry.cancel()
            self._plan_expiry = None
        if (
            not context
            or not hasattr(context, "cron_manager")
            or not context.cron_manager
        ):
            return

        scheduler = context.cron_manager.scheduler
        if not scheduler:
            return

        for job_id in self.scheduler_job_ids:
            try:
                if cast("SchedulerJobs", scheduler).get_job(job_id):
                    cast("SchedulerJobs", scheduler).remove_job(job_id)
                    logger.debug(f"已移除定时任务: {job_id}")
            except Exception as e:
                logger.warning(f"移除定时任务失败 ({job_id}): {e}")
        self.scheduler_job_ids.clear()

    async def shutdown(self, context: Context) -> None:
        """停止调度器并持久化增量消息计数。

        Args:
            context: AstrBot 插件上下文。
        """
        self._terminating = True
        immediate_report_tasks = list(self._immediate_report_tasks.values())
        for task in immediate_report_tasks:
            task.cancel()
        if immediate_report_tasks:
            await asyncio.gather(*immediate_report_tasks, return_exceptions=True)
        self._immediate_report_tasks.clear()
        self._immediate_report_versions.clear()

        if self.incremental_trigger:
            await self.incremental_trigger.close()
        self.unschedule_jobs(context)

    async def start_incremental_trigger(self) -> None:
        """恢复达到消息阈值但尚未完成的增量任务。"""
        if self.plans.load_error:
            return
        if self.incremental_trigger and (
            self.config_manager.get_incremental_enabled() or self.plans.configured
        ):
            recovered = await self.incremental_trigger.start()
            if recovered:
                logger.info(f"已恢复 {recovered} 个达到消息阈值的增量分析任务")

    # ================================================================
    # 共享辅助方法：解析定时分析目标
    # ================================================================

    async def _get_scheduled_targets(
        self, mode_filter: str | None = None
    ) -> list[tuple[str, str, str]]:
        """根据分层过滤逻辑判定所有应参与计划分析的目标群组及其分析策略（委托 ScheduledTargetResolver）。"""
        return await self.target_resolver.get_scheduled_targets(mode_filter)

    # ================================================================
    # 统一报告调度入口
    # ================================================================

    async def _run_scheduled_report(self):
        """统一的定时分析入口。

        在配置的时间点触发，解析所有目标群并根据其分析模式分发任务：
        - traditional: 执行全量拉取分析并发送报告
        - incremental: 执行增量最终报告阶段（合并并汇报）
        """
        if self._terminating:
            return
        try:
            triggered = datetime.now()
            logger.info("定时报告触发 — 开始解析调度目标")

            if self.incremental_trigger:
                await self.incremental_trigger.refresh_target_states()

            all_targets = (
                await self.target_resolver.get_scheduled_targets(at=triggered)
                if self.plans.configured
                else await self._get_scheduled_targets()
            )
            # 排队和错峰可能跨分钟，创建任务前冻结本轮模块及模型。
            snapshots = {
                (gid, pid): ProfileRun.capture(
                    f"{pid}:GroupMessage:{gid}",
                    self.config_manager.get_group,
                    self.plans.resolve(f"{pid}:GroupMessage:{gid}", triggered)
                    if self.plans.configured
                    else None,
                )
                for gid, pid, _ in all_targets
            }

            if not all_targets:
                logger.info("没有配置的群聊需要定时分析")
                return

            max_concurrent = self.config_manager.get_max_concurrent_tasks()
            sem = asyncio.Semaphore(max_concurrent)
            logger.info(
                f"定时报告: {len(all_targets)} 个目标 (并发限制: {max_concurrent})"
            )

            async def dispatch_group(
                gid: str, pid: str | None, mode: str
            ) -> DailyAnalysisExecutionResult | dict[str, object] | None:
                wait_started_at = time_mod.monotonic()
                logger.debug(
                    "定时报告等待调度槽位: platform=%s, group=%s, mode=%s, available=%s/%s",
                    pid or "default",
                    gid,
                    mode,
                    getattr(sem, "_value", None),
                    max_concurrent,
                )
                while True:
                    try:
                        await asyncio.wait_for(
                            sem.acquire(), timeout=_SCHEDULED_DISPATCH_WARN_SECONDS
                        )
                        break
                    except TimeoutError:
                        logger.warning(
                            "定时报告等待调度槽位超过 %.0fs: platform=%s, group=%s, "
                            "mode=%s, available=%s/%s",
                            time_mod.monotonic() - wait_started_at,
                            pid or "default",
                            gid,
                            mode,
                            getattr(sem, "_value", None),
                            max_concurrent,
                        )

                waited_seconds = time_mod.monotonic() - wait_started_at
                log_method = (
                    logger.info
                    if waited_seconds >= _SCHEDULED_DISPATCH_INFO_SECONDS
                    else logger.debug
                )
                log_method(
                    "定时报告已取得调度槽位: platform=%s, group=%s, mode=%s, "
                    "wait=%.2fs, available=%s/%s",
                    pid or "default",
                    gid,
                    mode,
                    waited_seconds,
                    getattr(sem, "_value", None),
                    max_concurrent,
                )
                run_started_at = time_mod.monotonic()
                try:
                    if mode == "incremental":
                        return await self._perform_incremental_final_report_for_group_with_timeout(
                            gid, pid
                        )
                    return await self._perform_auto_analysis_for_group_with_timeout(
                        gid, pid
                    )
                finally:
                    sem.release()
                    logger.debug(
                        "定时报告已释放调度槽位: platform=%s, group=%s, mode=%s, "
                        "duration=%.2fs, available=%s/%s",
                        pid or "default",
                        gid,
                        mode,
                        time_mod.monotonic() - run_started_at,
                        getattr(sem, "_value", None),
                        max_concurrent,
                    )

            tasks: list[
                asyncio.Task[DailyAnalysisExecutionResult | dict[str, object] | None]
            ] = []
            stagger = self.config_manager.get_stagger_seconds() or 2
            # 针对定时大任务加入交错等待，减少瞬间峰值延迟
            for idx, (gid, pid, mode) in enumerate(all_targets):
                if self._terminating:
                    logger.info("检测到插件正在停止，取消后续任务创建")
                    break

                # 为前几个任务添加微小的启动间隔，均匀分散 API 压力
                if idx > 0 and stagger > 0:
                    await asyncio.sleep(stagger)

                with profile_run(
                    f"{pid}:GroupMessage:{gid}", snapshot=snapshots.get((gid, pid))
                ):
                    task = asyncio.create_task(
                        dispatch_group(gid, pid, mode),
                        name=f"report_{mode}_{gid}",
                    )
                tasks.append(task)

            results = await asyncio.gather(*tasks, return_exceptions=True)

            # 统计结果
            success_count = 0
            skip_count = 0
            error_count = 0

            for i, result in enumerate(results):
                gid, _, _ = all_targets[i]
                if isinstance(result, DuplicateGroupTaskError):
                    skip_count += 1
                elif isinstance(result, Exception):
                    logger.error(f"群 {gid} 定时报告任务异常: {result}")
                    error_count += 1
                elif is_string_mapping(result) and (result or {}).get("success"):
                    success_count += 1
                elif is_string_mapping(result):
                    reason = result.get("reason", "unknown")
                    if reason in {
                        "below_threshold",
                        "no_incremental_data",
                        "already_running",
                        "muted",
                        "bot_not_ready",
                        "target_removed",
                    }:
                        skip_count += 1
                    else:
                        logger.error(f"群 {gid} 定时报告失败: {reason}")
                        error_count += 1
                else:
                    logger.error(f"群 {gid} 定时报告返回了无效状态: {result!r}")
                    error_count += 1

            logger.info(
                f"定时报告完成 — 成功: {success_count}, 跳过: {skip_count}, "
                f"失败: {error_count}, 总计: {len(all_targets)}"
            )

        except Exception as e:
            logger.error(f"定时报告执行失败: {e}", exc_info=True)

    async def _perform_auto_analysis_for_group_with_timeout(
        self, group_id: str, target_platform_id: str | None = None
    ) -> DailyAnalysisExecutionResult | dict[str, object] | None:
        """为指定群执行自动分析并返回真实的分析与发送状态。"""
        try:
            return await asyncio.wait_for(
                self.perform_auto_analysis_for_group(group_id, target_platform_id),
                timeout=1800,
            )
        except TimeoutError:
            logger.error(f"群 {group_id} 分析超时（30分钟），跳过该群分析")
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "reason": "timeout",
            }
        except Exception as e:
            logger.error(f"群 {group_id} 分析任务执行失败: {e}")
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "reason": str(e),
            }

    async def perform_auto_analysis_for_group(
        self, group_id: str, target_platform_id: str | None = None
    ) -> dict[str, object]:
        """为指定群执行自动分析（业务逻辑委派给 AnalysisApplicationService）"""
        trace = None
        try:
            # 解析可读群名以生成语义化的 TraceID
            group_name = await self._get_group_name_safe(group_id, target_platform_id)
            trace_id = TraceContext.generate(prefix="group", group_name=group_name)
            trace = await TraceContext.set_async(
                trace_id=trace_id,
                group_id=group_id,
                group_name=group_name,
                platform=target_platform_id or "",
                trigger_type="auto",
            )

            if self._terminating:
                return {
                    "success": False,
                    "analysis_success": False,
                    "report_sent": False,
                    "reason": "terminating",
                }

            logger.info(
                f"开始为群 {group_id} 执行自动分析 (Platform: {target_platform_id or 'Auto'})"
            )

            # 检查平台状态 (BotManager 为基础设施层，用于获取平台就绪状态)
            if not self.bot_manager.is_ready_for_auto_analysis():
                logger.warning(f"群 {group_id} 自动分析跳过：bot管理器未就绪")
                if trace and trace.status == "running":
                    await asyncio.to_thread(
                        trace.finish,
                        event=TaskEvent.SKIP,
                        error_message=AUTO_ANALYSIS_SKIP_REASONS["bot_not_ready"],
                    )
                return {
                    "success": False,
                    "analysis_success": False,
                    "report_sent": False,
                    "reason": "bot_not_ready",
                }

            # 委派给应用层服务执行核心用例
            # AnalysisApplicationService 内部已处理群锁 (group_lock)
            result = await self.analysis_service.execute_daily_analysis(
                group_id=group_id, platform_id=target_platform_id, manual=False
            )

            if not (result or {}).get("success"):
                reason = str(result.get("reason", "unknown"))
                skip_msg = str(result.get("error") or result.get("message") or "")
                is_skip = reason in AUTO_ANALYSIS_SKIP_REASONS
                if trace and trace.status == "running":
                    if is_skip:
                        await asyncio.to_thread(
                            trace.finish,
                            event=TaskEvent.SKIP,
                            error_message=skip_msg
                            or AUTO_ANALYSIS_SKIP_REASONS.get(
                                reason, f"自动分析已跳过 ({reason})"
                            ),
                        )
                    else:
                        await asyncio.to_thread(
                            trace.finish,
                            event=TaskEvent.FAIL,
                            error_message=str(
                                result.get("error") or f"自动分析执行失败: {reason}"
                            ),
                        )
                logger.info(
                    f"群 {group_id} 自动分析未完成: {reason} - {result.get('error', '')}"
                )
                result["analysis_success"] = False
                result["report_sent"] = False
                return result

            # 获取分析结果及适配器
            raw_analysis = result.get("analysis_result")
            analysis_result = cast(
                "AnalysisResultPayload",
                raw_analysis if is_string_mapping(raw_analysis) else {},
            )
            adapter = result.get("adapter")
            dispatch_platform_id = (
                adapter.platform_id
                if isinstance(adapter, PlatformAdapterProtocol)
                else target_platform_id
            )

            # 调度导出并发送报告
            if self.plugin_instance is not None:
                try:
                    self.plugin_instance.comic_command_handler.try_trigger_comic_generation(
                        group_id, dispatch_platform_id, analysis_result
                    )
                except Exception as exc:
                    logger.error(
                        f"群 {group_id} 触发定时报告漫画失败: {exc}", exc_info=True
                    )

            report_sent = await self.report_dispatcher.dispatch(
                group_id,
                analysis_result,
                dispatch_platform_id,
            )

            result["analysis_success"] = True
            result["report_sent"] = bool(report_sent)
            if not report_sent:
                if trace and trace.status == "running":
                    await asyncio.to_thread(
                        trace.finish,
                        event=TaskEvent.FAIL,
                        error_message="Report delivery failed",
                    )
                result["success"] = False
                result["reason"] = "report_delivery_failed"
                logger.error(f"群 {group_id} 自动分析完成，但报告发送失败")
                return result

            if trace and trace.status == "running":
                (await asyncio.to_thread(trace.finish, event=TaskEvent.SUCCEED))
            logger.info(f"群 {group_id} 自动分析及报告发送成功")
            return result

        except DuplicateGroupTaskError:
            if trace and trace.status == "running":
                await asyncio.to_thread(
                    trace.finish,
                    event=TaskEvent.ABORT,
                    error_message="Task already running in group",
                )
            logger.debug(f"群 {group_id} 任务因并发锁冲突而跳过（已在运行）")
            raise
        except Exception as e:
            if trace and trace.status == "running":
                await asyncio.to_thread(
                    trace.finish, event=TaskEvent.FAIL, error_message=str(e)
                )
            logger.error(f"群 {group_id} 自动分析执行失败: {e}", exc_info=True)
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "reason": str(e),
            }
        finally:
            logger.debug(f"群 {group_id} 自动分析流程结束")

    # ================================================================
    # 增量模式：增量分析
    # ================================================================

    async def record_incremental_message(self, event: AstrMessageEvent) -> bool:
        """记录一条群消息，用于按消息量触发增量分析。

        Args:
            event: AstrBot 群消息事件。

        Returns:
            消息是否属于启用增量分析的目标群。
        """
        if self._terminating or not self.incremental_trigger:
            return False
        if str(event.get_sender_id()) == str(event.get_self_id()):
            return False

        platform_id = str(event.get_platform_id() or "").strip()
        group_id = str(event.get_group_id() or "").strip()
        if not self.bot_manager.is_plugin_enabled(
            platform_id, PLUGIN_NAME, group_id=group_id
        ):
            return False

        message_obj = getattr(event, "message_obj", None)
        message_id = (
            str(message_obj.message_id)
            if message_obj and hasattr(message_obj, "message_id")
            else ""
        )
        return await self.incremental_trigger.record_message(
            platform_id=platform_id,
            group_id=group_id,
            unified_msg_origin=event.unified_msg_origin,
            message_id=message_id,
        )

    async def _trigger_incremental_analysis(
        self, group_id: str, platform_id: str
    ) -> dict[str, object] | None:
        """执行消息量触发的单群增量分析。

        Args:
            group_id: 群组 ID。
            platform_id: 平台实例 ID。

        Returns:
            增量分析结果。
        """
        return await self._perform_incremental_analysis_for_group_with_timeout(
            group_id, platform_id
        )

    def _request_immediate_incremental_report(
        self, group_id: str, platform_id: str
    ) -> None:
        """合并同群即时报告请求，并在后台发送报告。"""
        if self._terminating:
            return
        state_key = f"{platform_id}:GroupMessage:{group_id}"
        decision = None
        if self.plans.configured:
            decision = self.plans.resolve(state_key, datetime.now(), for_volume=True)
            if not decision.volume or not decision.immediate:
                return
        elif not self.config_manager.get_incremental_report_immediately():
            return
        version = self._immediate_report_versions.get(state_key, 0) + 1
        self._immediate_report_versions[state_key] = version
        task = self._immediate_report_tasks.get(state_key)
        if task and not task.done():
            logger.debug(
                "即时增量报告已合并到运行中任务：platform=%s，group=%s，版本=%s",
                platform_id,
                group_id,
                version,
            )
            return

        snapshot = ProfileRun.capture(
            state_key, self.config_manager.get_group, decision
        )
        with profile_run(state_key, snapshot=snapshot):
            task = asyncio.create_task(
                self._run_immediate_incremental_report(
                    state_key, group_id, platform_id
                ),
                name=f"incremental_immediate_report_{state_key}",
            )
        self._immediate_report_tasks[state_key] = task
        logger.debug(
            "即时增量报告已安排：platform=%s，group=%s，版本=%s，当前即时报告任务=%s",
            platform_id,
            group_id,
            version,
            len(self._immediate_report_tasks),
        )

    async def _run_immediate_incremental_report(
        self, state_key: str, group_id: str, platform_id: str
    ) -> None:
        """串行发送同群即时报告，并合并执行期间新增的批次。"""
        current_task = asyncio.current_task()
        try:
            while not self._terminating:
                requested_version = self._immediate_report_versions.get(state_key, 0)
                logger.debug(
                    "即时增量报告开始：platform=%s，group=%s，版本=%s",
                    platform_id,
                    group_id,
                    requested_version,
                )
                result = (
                    await self._perform_incremental_final_report_for_group_with_timeout(
                        group_id, platform_id
                    )
                )
                has_new_batch = (
                    self._immediate_report_versions.get(state_key, 0)
                    != requested_version
                )
                logger.debug(
                    "即时增量报告结束：platform=%s，group=%s，版本=%s，success=%s，"
                    "reason=%s，执行期间有新批次=%s",
                    platform_id,
                    group_id,
                    requested_version,
                    bool((result or {}).get("success")),
                    (result or {}).get("reason", "none"),
                    has_new_batch,
                )
                if not has_new_batch:
                    break
                logger.debug(
                    "即时增量报告检测到新批次，合并后继续发送：platform=%s，group=%s",
                    platform_id,
                    group_id,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(
                f"即时增量报告后台任务异常：群 {group_id}，平台 {platform_id}，错误：{exc}",
                exc_info=True,
            )
        finally:
            if self._immediate_report_tasks.get(state_key) is current_task:
                self._immediate_report_tasks.pop(state_key, None)
                self._immediate_report_versions.pop(state_key, None)
            logger.debug(
                "即时增量报告任务已结束：platform=%s，group=%s，当前即时报告任务=%s",
                platform_id,
                group_id,
                len(self._immediate_report_tasks),
            )

    async def _perform_incremental_analysis_for_group_with_timeout(
        self,
        group_id: str,
        target_platform_id: str | None = None,
    ) -> dict[str, object] | None:
        """为指定群执行增量分析（带超时控制，10分钟）。"""
        try:
            return await asyncio.wait_for(
                self._perform_incremental_analysis_for_group(
                    group_id, target_platform_id
                ),
                timeout=600,
            )
        except TimeoutError:
            logger.error(f"群 {group_id} 增量分析超时（10分钟），跳过")
            return {"success": False, "reason": "timeout"}
        except Exception as e:
            logger.error(f"群 {group_id} 增量分析任务执行失败: {e}")
            return {"success": False, "reason": str(e)}

    async def _perform_incremental_analysis_for_group(
        self,
        group_id: str,
        target_platform_id: str | None = None,
    ) -> dict[str, object] | None:
        """为指定群执行增量分析（业务逻辑委派给 AnalysisApplicationService）"""
        trace = None
        try:
            # 解析可读群名以生成语义化的 TraceID
            group_name = await self._get_group_name_safe(group_id, target_platform_id)
            trace_id = TraceContext.generate(prefix="incr", group_name=group_name)
            trace = await TraceContext.set_async(
                trace_id=trace_id,
                group_id=group_id,
                group_name=group_name,
                platform=target_platform_id or "",
                trigger_type="incremental",
            )

            if self._terminating:
                return None

            logger.debug(
                f"开始为群 {group_id} 执行增量分析 "
                f"(Platform: {target_platform_id or 'Auto'})"
            )

            # 检查平台状态
            if not self.bot_manager.is_ready_for_auto_analysis():
                logger.warning(f"群 {group_id} 增量分析跳过：bot管理器未就绪")
                if trace and trace.status == "running":
                    await asyncio.to_thread(
                        trace.finish,
                        event=TaskEvent.SKIP,
                        error_message=AUTO_ANALYSIS_SKIP_REASONS["bot_not_ready"],
                    )
                return {"success": False, "reason": "bot_not_ready"}

            # 委派给应用层服务执行增量分析用例
            # AnalysisApplicationService 内部已处理群锁 (group_lock)
            if self.plans.configured:
                sid = f"{target_platform_id}:GroupMessage:{group_id}"
                decision = self.plans.resolve(sid, datetime.now(), for_volume=True)
                if not decision.volume:
                    return {"success": False, "reason": "target_removed"}
                with profile_run(
                    sid,
                    snapshot=ProfileRun.capture(
                        sid, self.config_manager.get_group, decision
                    ),
                ):
                    result = await self.analysis_service.execute_incremental_analysis(
                        group_id=group_id,
                        platform_id=target_platform_id,
                        batch_size=decision.batch,
                    )
            else:
                result = await self.analysis_service.execute_incremental_analysis(
                    group_id=group_id,
                    platform_id=target_platform_id,
                )

            if not (result or {}).get("success"):
                reason = str(result.get("reason", "unknown"))
                skip_msg = str(result.get("error") or result.get("message") or "")
                is_skip = reason in AUTO_ANALYSIS_SKIP_REASONS
                if trace and trace.status == "running":
                    if is_skip:
                        await asyncio.to_thread(
                            trace.finish,
                            event=TaskEvent.SKIP,
                            error_message=skip_msg
                            or AUTO_ANALYSIS_SKIP_REASONS.get(
                                reason, f"增量分析已跳过 ({reason})"
                            ),
                        )
                    else:
                        await asyncio.to_thread(
                            trace.finish,
                            event=TaskEvent.FAIL,
                            error_message=str(
                                result.get("error") or f"增量分析失败: {reason}"
                            ),
                        )
                logger.debug(f"群 {group_id} 增量分析未完成: reason={reason}")
                return result

            # 增量分析只累积数据，不发送报告
            raw_summary = result.get("batch_summary")
            batch_summary: dict[str, object] = (
                raw_summary if is_string_mapping(raw_summary) else {}
            )
            logger.debug(
                f"群 {group_id} 增量分析调度回调完成: "
                f"消息数={result.get('messages_count', 0)}, "
                f"话题={batch_summary.get('topics_count', 0)}, "
                f"金句={batch_summary.get('quotes_count', 0)}"
            )
            if trace and trace.status == "running":
                (await asyncio.to_thread(trace.finish, event=TaskEvent.SUCCEED))
            return result

        except DuplicateGroupTaskError:
            if trace and trace.status == "running":
                await asyncio.to_thread(
                    trace.finish,
                    event=TaskEvent.ABORT,
                    error_message="Task already running in group",
                )
            logger.debug(f"群 {group_id} 增量分析因并发锁冲突而跳过（已在运行）")
            return {"success": False, "reason": "already_running"}
        except Exception as e:
            if trace and trace.status == "running":
                await asyncio.to_thread(
                    trace.finish, event=TaskEvent.FAIL, error_message=str(e)
                )
            logger.error(f"群 {group_id} 增量分析执行失败: {e}", exc_info=True)
            return {"success": False, "reason": str(e)}
        finally:
            logger.debug(f"群 {group_id} 增量分析流程结束")

    # ================================================================
    # 增量最终报告（单群）与回退逻辑
    # ================================================================

    async def _perform_incremental_final_report_for_group_with_timeout(
        self, group_id: str, target_platform_id: str | None = None
    ) -> DailyAnalysisExecutionResult | dict[str, object] | None:
        """带超时及回退机制的增量最终报告生成。

        若增量汇报失败（非 '消息不足' 或 '正在运行' 导致的），
        且启用了自动回退，则将该群转由传统模式执行全量分析。
        """
        try:
            result = await asyncio.wait_for(
                self._perform_incremental_final_report_for_group(
                    group_id, target_platform_id
                ),
                timeout=1800,
            )

            # 判定是否需要触发回退 (例如：无增量数据等)
            if not (result or {}).get("success"):
                reason = result.get("reason", "")
                if reason in ("below_threshold", "already_running", "target_removed"):
                    return result  # 正常跳过，无需回退
                if self.config_manager.get_incremental_fallback_enabled():
                    logger.warning(
                        f"群 {group_id} 增量最终报告失败 (reason={reason})，"
                        f"正在回退到传统全量分析..."
                    )
                    return await self._fallback_to_traditional(
                        group_id, target_platform_id
                    )

            return result

        except TimeoutError:
            logger.error(f"群 {group_id} 最终报告超时（30分钟）")
            if self.config_manager.get_incremental_fallback_enabled():
                logger.warning(f"群 {group_id} 增量报告超时，正在回退到传统全量分析...")
                return await self._fallback_to_traditional(group_id, target_platform_id)
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "reason": "timeout",
            }

        except Exception as e:
            logger.error(f"群 {group_id} 最终报告任务执行失败: {e}")
            if self.config_manager.get_incremental_fallback_enabled():
                logger.warning(f"群 {group_id} 增量报告异常，正在回退到传统全量分析...")
                return await self._fallback_to_traditional(group_id, target_platform_id)
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "reason": str(e),
            }

    async def _fallback_to_traditional(
        self, group_id: str, target_platform_id: str | None = None
    ) -> dict[str, object]:
        """回退操作：在增量报告失败时，执行传统的全量拉取分析。"""
        try:
            logger.info(
                f"⬆️ 群 {group_id} 回退到传统全量分析 "
                f"(Platform: {target_platform_id or 'Auto'})"
            )
            result = await self._perform_auto_analysis_for_group_with_timeout(
                group_id, target_platform_id
            )
            if result is None:
                return {"success": False, "fallback": True}
            result = dict(result)
            result["fallback"] = True
            return result
        except Exception as fallback_err:
            logger.error(
                f"群 {group_id} 回退传统分析也失败: {fallback_err}",
                exc_info=True,
            )
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "fallback": True,
                "reason": f"fallback_failed: {fallback_err}",
            }

    async def _perform_incremental_final_report_for_group(
        self, group_id: str, target_platform_id: str | None = None
    ) -> DailyAnalysisExecutionResult | dict[str, object]:
        """为指定群生成增量最终报告（业务逻辑委派给 AnalysisApplicationService）"""
        trace = None
        try:
            # 解析可读群名以生成语义化的 TraceID
            group_name = await self._get_group_name_safe(group_id, target_platform_id)
            trace_id = TraceContext.generate(prefix="report", group_name=group_name)
            trace = await TraceContext.set_async(
                trace_id=trace_id,
                group_id=group_id,
                group_name=group_name,
                platform=target_platform_id or "",
                trigger_type="incremental_report",
            )

            if self._terminating:
                return {
                    "success": False,
                    "analysis_success": False,
                    "report_sent": False,
                    "reason": "terminating",
                }

            incremental_trigger = self.incremental_trigger
            if (
                incremental_trigger
                and target_platform_id
                and not incremental_trigger.is_target_group(
                    f"{target_platform_id}:GroupMessage:{group_id}", report=True
                )
            ):
                logger.info(f"群 {group_id} 已移出增量名单，跳过最终报告")
                if trace and trace.status == "running":
                    await asyncio.to_thread(
                        trace.finish,
                        event=TaskEvent.SKIP,
                        error_message=AUTO_ANALYSIS_SKIP_REASONS["target_removed"],
                    )
                return {
                    "success": False,
                    "analysis_success": False,
                    "report_sent": False,
                    "reason": "target_removed",
                }

            logger.info(
                f"开始为群 {group_id} 生成增量最终报告 "
                f"(Platform: {target_platform_id or 'Auto'})"
            )

            # 检查平台状态
            if not self.bot_manager.is_ready_for_auto_analysis():
                logger.warning(f"群 {group_id} 最终报告跳过：bot管理器未就绪")
                if trace and trace.status == "running":
                    await asyncio.to_thread(
                        trace.finish,
                        event=TaskEvent.SKIP,
                        error_message=AUTO_ANALYSIS_SKIP_REASONS["bot_not_ready"],
                    )
                return {
                    "success": False,
                    "analysis_success": False,
                    "report_sent": False,
                    "reason": "bot_not_ready",
                }

            # 委派给应用层服务执行最终报告用例
            # AnalysisApplicationService 内部已处理群锁 (group_lock)
            result = await self.analysis_service.execute_incremental_final_report(
                group_id=group_id, platform_id=target_platform_id
            )

            if not (result or {}).get("success"):
                reason = str(result.get("reason", "unknown"))
                skip_msg = str(result.get("error") or result.get("message") or "")
                is_skip = reason in AUTO_ANALYSIS_SKIP_REASONS
                if trace and trace.status == "running":
                    if is_skip:
                        await asyncio.to_thread(
                            trace.finish,
                            event=TaskEvent.SKIP,
                            error_message=skip_msg
                            or AUTO_ANALYSIS_SKIP_REASONS.get(
                                reason, f"增量最终报告已跳过 ({reason})"
                            ),
                        )
                    else:
                        await asyncio.to_thread(
                            trace.finish,
                            event=TaskEvent.FAIL,
                            error_message=str(
                                result.get("error") or f"增量最终报告失败: {reason}"
                            ),
                        )
                logger.info(f"群 {group_id} 最终报告跳过: {reason}")
                result["analysis_success"] = False
                result["report_sent"] = False
                return result

            # 获取分析结果及适配器，分发报告
            raw_analysis = result.get("analysis_result")
            analysis_result = cast(
                "AnalysisResultPayload",
                raw_analysis if is_string_mapping(raw_analysis) else {},
            )
            adapter = result.get("adapter")
            dispatch_platform_id = (
                adapter.platform_id
                if isinstance(adapter, PlatformAdapterProtocol)
                else target_platform_id
            )

            if (
                incremental_trigger
                and dispatch_platform_id
                and not incremental_trigger.is_target_group(
                    f"{dispatch_platform_id}:GroupMessage:{group_id}", report=True
                )
            ):
                result["success"] = False
                result["analysis_success"] = True
                result["report_sent"] = False
                result["reason"] = "target_removed"
                logger.info(f"群 {group_id} 已移出增量名单，取消发送最终报告")
                return result

            if self.plugin_instance is not None:
                try:
                    self.plugin_instance.comic_command_handler.try_trigger_comic_generation(
                        group_id, dispatch_platform_id, analysis_result
                    )
                except Exception as exc:
                    logger.error(
                        f"群 {group_id} 触发增量报告漫画失败: {exc}",
                        exc_info=True,
                    )

            report_sent = await self.report_dispatcher.dispatch(
                group_id,
                analysis_result,
                dispatch_platform_id,
            )

            result["analysis_success"] = True
            result["report_sent"] = bool(report_sent)
            if not report_sent:
                if trace and trace.status == "running":
                    await asyncio.to_thread(
                        trace.finish,
                        event=TaskEvent.FAIL,
                        error_message="Report delivery failed",
                    )
                result["success"] = False
                result["reason"] = "report_delivery_failed"
                logger.error(f"群 {group_id} 最终报告生成完成，但报告发送失败")
                return result

            # 清理过期批次（保留 2 倍窗口范围的数据作为缓冲）
            try:
                analysis_days = self.config_manager.get_analysis_days()
                before_ts = time_mod.time() - (analysis_days * 2 * 24 * 3600)
                incremental_store = self.analysis_service.incremental_store
                if incremental_store:
                    incremental_store = await incremental_store.for_session(
                        group_id, dispatch_platform_id or ""
                    )
                    cleaned = await incremental_store.cleanup_old_batches(
                        group_id, before_ts
                    )
                    if cleaned > 0:
                        logger.debug(
                            f"群 {group_id} 报告发送后清理了 {cleaned} 个过期批次"
                        )
            except Exception as cleanup_err:
                logger.warning(
                    f"群 {group_id} 过期批次清理失败（不影响报告）: {cleanup_err}"
                )

            if trace and trace.status == "running":
                (await asyncio.to_thread(trace.finish, event=TaskEvent.SUCCEED))
            logger.info(f"群 {group_id} 增量最终报告发送成功")
            return result

        except DuplicateGroupTaskError:
            if trace and trace.status == "running":
                await asyncio.to_thread(
                    trace.finish,
                    event=TaskEvent.ABORT,
                    error_message="Task already running in group",
                )
            logger.debug(f"群 {group_id} 最终报告因并发锁冲突而跳过（已在运行）")
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "reason": "already_running",
            }
        except Exception as e:
            if trace and trace.status == "running":
                await asyncio.to_thread(
                    trace.finish, event=TaskEvent.FAIL, error_message=str(e)
                )
            logger.error(f"群 {group_id} 最终报告执行失败: {e}", exc_info=True)
            return {
                "success": False,
                "analysis_success": False,
                "report_sent": False,
                "reason": str(e),
            }
        finally:
            logger.debug(f"群 {group_id} 最终报告流程结束")

    # ================================================================
    # 群列表获取（委托 ScheduledTargetResolver）
    # ================================================================

    async def _get_all_groups(self) -> list[tuple[str, str]]:
        """获取所有bot实例所在的群列表（委托 ScheduledTargetResolver）。"""
        return await self.target_resolver.get_all_groups()
