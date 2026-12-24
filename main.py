"""群日常分析插件。

基于群聊记录生成日常分析报告，包含话题总结、用户画像与聚合统计数据。
遵循整洁架构与领域驱动设计 (DDD)，提供跨平台支持与 WebUI 管理能力。
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import TYPE_CHECKING, cast

from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, MessageEventResult
from astrbot.api.event import filter as astrbot_filter
from astrbot.api.event.filter import PermissionType
from astrbot.api.star import Context, Star, StarTools

from .src.application.handlers.analysis_command_handler import (
    AnalysisCommandHandler,
)
from .src.application.handlers.comic_command_handler import ComicCommandHandler
from .src.application.handlers.settings_command_handler import (
    SettingsCommandHandler,
)
from .src.application.services.analysis_application_service import (
    AnalysisApplicationService,
)
from .src.application.services.analysis_trigger_service import AnalysisTriggerService
from .src.application.services.comic_application_service import ComicApplicationService
from .src.application.services.crash_recovery_service import CrashRecoveryService
from .src.application.services.message_processing_service import (
    MessageProcessingService,
)
from .src.application.services.report_query_service import ReportQueryService
from .src.application.services.storage_maintenance_service import (
    StorageMaintenanceService,
)
from .src.application.services.task_lifecycle_service import TaskLifecycleService
from .src.application.services.template_command_service import (
    TemplateCommandService,
)
from .src.domain.services.analysis_domain_service import AnalysisDomainService
from .src.domain.services.incremental_merge_service import IncrementalMergeService
from .src.domain.services.statistics_service import StatisticsService
from .src.entrypoints.host_api import EventFilters, HostHtmlRenderer, StarInitializer
from .src.infrastructure.analysis.llm_analyzer import LLMAnalyzer
from .src.infrastructure.config.config_manager import ConfigManager
from .src.infrastructure.drawing.drawing_client import DrawingClient
from .src.infrastructure.messaging.message_sender import MessageSender
from .src.infrastructure.persistence.checkpoint_store import CheckpointStore
from .src.infrastructure.persistence.event_deduplication_store import (
    EventDeduplicationStore,
)
from .src.infrastructure.persistence.history_manager import HistoryManager
from .src.infrastructure.persistence.incremental_store import IncrementalStore
from .src.infrastructure.persistence.platform_group_registry import (
    PlatformGroupRegistry,
)
from .src.infrastructure.persistence.trace_sqlite_store import TraceSQLiteStore
from .src.infrastructure.platform.bot_manager import BotManager
from .src.infrastructure.platform.stop_signal import FrontendStopWatcher
from .src.infrastructure.platform.template_preview import (
    QQOfficialTemplatePreviewHandler,
    TelegramTemplatePreviewHandler,
    TemplatePreviewRouter,
)
from .src.infrastructure.platform.template_preview.comic_preview_cache import (
    ComicPreviewCache,
)
from .src.infrastructure.platform.template_preview.image_cache import PreviewImageCache
from .src.infrastructure.reporting.generators import ReportGenerator
from .src.infrastructure.scheduler.auto_scheduler import AutoScheduler
from .src.infrastructure.visualization.activity_charts import ActivityVisualizer
from .src.infrastructure.webui.active_task_manager import ActiveTaskManager
from .src.infrastructure.webui.plugin_page_bridge import PluginPageWebUIBridge
from .src.shared.constants import PLUGIN_NAME
from .src.shared.trace_context import TraceContext
from .src.shared.type_guards import is_string_mapping
from .src.utils.logger import logger
from .src.utils.resilience import GlobalRateLimiter

# 仅补齐宿主类型信息，不包装装饰器或替换其运行逻辑。
filter = cast("EventFilters", astrbot_filter)

if TYPE_CHECKING:
    from .src.domain.repositories import PlatformAdapterProtocol
    from .src.domain.value_objects import AnalysisResultPayload


class GroupDailyAnalysis(Star):
    """群分析插件主类"""

    # ── 显式类型声明 (由 __init__ 初始化) ──
    config: AstrBotConfig
    config_manager: ConfigManager
    bot_manager: BotManager
    history_manager: HistoryManager
    plugin_data_dir: Path
    report_generator: ReportGenerator
    platform_group_registry: PlatformGroupRegistry
    statistics_service: StatisticsService
    analysis_domain_service: AnalysisDomainService
    llm_analyzer: LLMAnalyzer
    incremental_store: IncrementalStore
    incremental_merge_service: IncrementalMergeService
    analysis_service: AnalysisApplicationService
    drawing_client: DrawingClient
    comic_service: ComicApplicationService
    message_processing_service: MessageProcessingService
    template_command_service: TemplateCommandService
    telegram_template_preview_handler: TelegramTemplatePreviewHandler
    template_preview_router: TemplatePreviewRouter
    auto_scheduler: AutoScheduler
    message_sender: MessageSender
    trace_store: TraceSQLiteStore
    task_lifecycle_service: TaskLifecycleService
    event_dedup_store: EventDeduplicationStore
    checkpoint_store: CheckpointStore
    active_task_manager: ActiveTaskManager
    storage_maintenance_service: StorageMaintenanceService
    webui_bridge: PluginPageWebUIBridge
    crash_recovery_service: CrashRecoveryService
    settings_command_handler: SettingsCommandHandler
    comic_command_handler: ComicCommandHandler
    analysis_command_handler: AnalysisCommandHandler
    report_query_service: ReportQueryService
    analysis_trigger_service: AnalysisTriggerService
    _initialized: bool
    _terminating: bool
    _init_lock: asyncio.Lock
    _init_task: asyncio.Task[None] | None
    _discovery_run: bool

    def __init__(self, context: Context, config: AstrBotConfig):
        cast("StarInitializer", super()).__init__(context)
        self.config = config

        # 1. 基础设施层
        self.config_manager = ConfigManager(config)
        self.bot_manager = BotManager(self.config_manager)
        self.bot_manager.set_context(context)
        self.bot_manager.set_plugin_instance(self)
        self.history_manager = HistoryManager(self)

        plugin_data_dir = StarTools.get_data_dir(PLUGIN_NAME)
        self.plugin_data_dir = plugin_data_dir

        self.report_generator = ReportGenerator(self.config_manager, plugin_data_dir)

        # Telegram 注册表 (持久层)
        self.platform_group_registry = PlatformGroupRegistry(self)

        # 1.1 Trace & Checkpoint 基础设施 (持久化)
        self.trace_store = TraceSQLiteStore(plugin_data_dir / "traces.db")
        TraceContext.set_global_store(self.trace_store)
        self.task_lifecycle_service = TaskLifecycleService(self.trace_store)
        TraceContext.set_global_lifecycle_service(self.task_lifecycle_service)
        TraceContext.set_metrics_enabled(
            self.config_manager.get_enable_runtime_metrics()
        )
        self.checkpoint_store = CheckpointStore(plugin_data_dir / "traces.db")

        # 2. 领域层
        activity_visualizer = ActivityVisualizer()
        self.statistics_service = StatisticsService(activity_visualizer)
        self.analysis_domain_service = AnalysisDomainService()

        # 3. 分析核心 (LLM Bridge)
        self.llm_analyzer = LLMAnalyzer(context, self.config_manager)

        # 4. 增量分析组件
        self.incremental_store = IncrementalStore(self)
        self.incremental_merge_service = IncrementalMergeService()

        # 5. 应用层
        self.analysis_service = AnalysisApplicationService(
            self.config_manager,
            self.bot_manager,
            self.history_manager,
            self.report_generator,
            self.llm_analyzer,
            self.statistics_service,
            self.analysis_domain_service,
            incremental_store=self.incremental_store,
            incremental_merge_service=self.incremental_merge_service,
            checkpoint_store=self.checkpoint_store,
            html_render=cast("HostHtmlRenderer", self).html_render,
        )
        self.drawing_client = DrawingClient(self.config_manager)
        self.comic_service = ComicApplicationService(
            self.llm_analyzer,
            self.drawing_client,
            self.config_manager,
            plugin_data_dir,
            context=context,
        )

        # 1.15 事件去重持久化仓储
        self.event_dedup_store = EventDeduplicationStore(plugin_data_dir / "dedup.db")
        try:
            self.event_dedup_store.prune_older_than(days=7)
        except Exception as e:
            logger.warning(f"[事件去重] 启动清理过期记录失败: {e}")

        # 消息处理服务
        self.message_processing_service = MessageProcessingService(
            context,
            self.platform_group_registry,
            dedup_store=self.event_dedup_store,
            config_manager=self.config_manager,
        )

        self.template_command_service = TemplateCommandService(
            plugin_root=os.path.dirname(__file__), config_provider=self.config_manager
        )
        preview_image_cache = PreviewImageCache(
            self.plugin_data_dir / "template_preview_cache"
        )
        comic_preview_cache = ComicPreviewCache(
            self.plugin_data_dir / "comic_preview_cache", self.template_command_service
        )
        self.telegram_template_preview_handler = TelegramTemplatePreviewHandler(
            config_manager=self.config_manager,
            template_service=self.template_command_service,
            image_cache=preview_image_cache,
            comic_preview_cache=comic_preview_cache,
        )
        self.template_preview_router = TemplatePreviewRouter(
            handlers=[
                QQOfficialTemplatePreviewHandler(
                    self.config_manager,
                    self.template_command_service,
                    preview_image_cache,
                    comic_preview_cache=comic_preview_cache,
                ),
                self.telegram_template_preview_handler,
            ],
            template_service=self.template_command_service,
            image_cache=preview_image_cache,
            comic_preview_cache=comic_preview_cache,
        )

        # 1.2 WebUI 控制台与 Task Reaper 孤儿回收器
        self.active_task_manager = ActiveTaskManager(
            lifecycle_service=self.task_lifecycle_service,
        )
        TraceContext.set_active_task_manager(self.active_task_manager)
        self.active_task_manager.start_reaper(interval_seconds=30, timeout_seconds=300)

        # 1.3 数据库定时清理与空间回收服务
        self.storage_maintenance_service = StorageMaintenanceService(
            trace_store=self.trace_store,
            checkpoint_store=self.checkpoint_store,
            config_manager=self.config_manager,
            active_task_manager=self.active_task_manager,
        )

        # 调度与发送
        self.message_sender = MessageSender(self.bot_manager, self.config_manager)
        self.auto_scheduler = AutoScheduler(
            self.config_manager,
            self.analysis_service,
            self.bot_manager,
            self.report_generator,
            cast("HostHtmlRenderer", self).html_render,
            plugin_instance=self,
            storage_maintenance_service=self.storage_maintenance_service,
        )

        self.webui_bridge = PluginPageWebUIBridge(
            context=context,
            trace_store=self.trace_store,
            active_task_manager=self.active_task_manager,
            analysis_service=self.analysis_service,
            report_dispatcher=self.auto_scheduler.report_dispatcher,
            report_output_dir=plugin_data_dir / "reports",
            auto_scheduler=self.auto_scheduler,
            comic_preview_cache=comic_preview_cache,
            storage_maintenance_service=self.storage_maintenance_service,
        )
        self.webui_bridge.register_routes()

        # 开机崩溃对账与自愈恢复服务
        self.crash_recovery_service = CrashRecoveryService(
            trace_store=self.trace_store,
            checkpoint_store=self.checkpoint_store,
            analysis_service=self.analysis_service,
            report_dispatcher=self.auto_scheduler.report_dispatcher,
            lifecycle_service=self.task_lifecycle_service,
        )

        # 指令处理器
        self.settings_command_handler = SettingsCommandHandler(
            config_manager=self.config_manager,
            template_command_service=self.template_command_service,
            template_preview_router=self.template_preview_router,
            auto_scheduler=self.auto_scheduler,
            incremental_store=self.incremental_store,
            incremental_merge_service=self.incremental_merge_service,
            bot_manager=self.bot_manager,
            context=context,
        )
        self.comic_command_handler = ComicCommandHandler(
            config_manager=self.config_manager,
            bot_manager=self.bot_manager,
            comic_service=self.comic_service,
            analysis_service=self.analysis_service,
            active_task_manager=self.active_task_manager,
            plugin_data_dir=plugin_data_dir,
        )
        self.analysis_command_handler = AnalysisCommandHandler(
            config_manager=self.config_manager,
            bot_manager=self.bot_manager,
            analysis_service=self.analysis_service,
            report_generator=self.report_generator,
            html_render=cast("HostHtmlRenderer", self).html_render,
            active_task_manager=self.active_task_manager,
            trace_store=self.trace_store,
            message_sender=self.message_sender,
            comic_handler=self.comic_command_handler,
            plugin_data_dir=plugin_data_dir,
            stop_watcher_factory=FrontendStopWatcher,
        )

        # 6. LLM Tool 业务服务
        self.report_query_service = ReportQueryService(
            config_manager=self.config_manager,
            checkpoint_store=self.checkpoint_store,
            history_manager=self.history_manager,
            trace_store=self.trace_store,
        )
        self.analysis_trigger_service = AnalysisTriggerService(
            config_manager=self.config_manager,
            analysis_service=self.analysis_service,
            report_query_service=self.report_query_service,
            active_task_manager=self.active_task_manager,
            trace_store=self.trace_store,
            report_dispatcher=self.auto_scheduler.report_dispatcher,
        )

        # 同步全局限流并进行初始化配置
        GlobalRateLimiter.get_instance(self.config_manager.get_llm_max_concurrent())

        self._initialized = False
        self._terminating = False
        self._init_lock = asyncio.Lock()
        self._background_tasks: set[asyncio.Task[None]] = set()

        # 异步注册任务，处理插件重载情况
        try:
            loop = asyncio.get_running_loop()
            self._init_task = loop.create_task(
                self._run_initialization("Plugin Reload/Init")
            )
            self._background_tasks.add(self._init_task)
            self._init_task.add_done_callback(self._background_tasks.discard)
        except RuntimeError:
            self._init_task = None

    @filter.on_platform_loaded()
    async def on_platform_loaded(self):
        """平台加载完成后初始化"""
        await self._run_initialization("Platform Loaded")

    async def initialize(self):
        """在 AstrBot 插件生命周期中确认初始化已经完成。"""
        init_task = self._init_task
        if init_task is None:
            await self._run_initialization("Plugin Lifecycle")
            return

        try:
            await asyncio.shield(init_task)
        except asyncio.CancelledError:
            if self._terminating:
                raise
            logger.warning("插件生命周期初始化任务被取消，正在执行恢复初始化。")
            await self._run_initialization("Plugin Lifecycle Recovery")

        if not self._initialized and not self._terminating:
            logger.warning("插件初始化未完成，正在执行一次生命周期恢复初始化。")
            await self._run_initialization("Plugin Lifecycle Recovery")

    async def _run_initialization(self, source: str):
        """执行插件初始化，避免阻塞平台启动流程。"""
        async with self._init_lock:
            if self._terminating or not self.bot_manager:
                return

            try:
                if not self._initialized:
                    logger.info(f"开始初始化插件（来源：{source}）...")

                    try:
                        self.config_manager.upgrade_prompt_templates()
                    except Exception as e:
                        logger.warning(f"升级 prompt 模板失败：{e}")

                    try:
                        self.config_manager.migrate_legacy_configs()
                    except Exception as e:
                        logger.warning(f"迁移旧版配置失败：{e}")

                await self.bot_manager.initialize_from_config()

                if self.template_preview_router:
                    await self.template_preview_router.ensure_handlers_registered(
                        self.context
                    )

                if self._initialized:
                    logger.debug(
                        f"插件已完成初始化，已刷新平台状态（来源：{source}）。"
                    )
                    return

                if self.auto_scheduler:
                    await self.auto_scheduler.plans.load()
                    self.auto_scheduler.schedule_jobs(self.context)
                    await self.auto_scheduler.start_incremental_trigger()

                crash_recovery = getattr(self, "crash_recovery_service", None)
                storage_maintenance = getattr(self, "storage_maintenance_service", None)
                if crash_recovery or storage_maintenance:
                    try:
                        loop = asyncio.get_running_loop()

                        async def _startup_recovery_and_maintenance() -> None:
                            if crash_recovery:
                                await crash_recovery.recover_crashed_tasks()
                            if (
                                not self._terminating
                                and storage_maintenance is not None
                                and self.config_manager.get_storage_auto_cleanup_enabled()
                            ):
                                try:
                                    await storage_maintenance.run_maintenance(
                                        action="cleanup",
                                        trigger="startup",
                                    )
                                except Exception as maint_err:
                                    logger.warning(
                                        f"[数据维护] 启动后过期数据清理失败: {maint_err}"
                                    )

                        recovery_task = loop.create_task(
                            _startup_recovery_and_maintenance()
                        )
                        self._background_tasks.add(recovery_task)
                        recovery_task.add_done_callback(self._background_tasks.discard)
                    except RuntimeError:
                        pass

                self._initialized = True
                self._discovery_run = True
                logger.info(f"插件初始化完成（来源：{source}）")

            except Exception as e:
                logger.error(f"插件初始化失败：{e}", exc_info=True)

    async def terminate(self):
        """插件被卸载/停用时调用，清理资源"""
        if self._terminating:
            return
        self._terminating = True

        self.analysis_command_handler.set_terminating(True)
        self.comic_command_handler.set_terminating(True)

        try:
            logger.info("开始清理群日常分析插件资源...")

            if self._background_tasks:
                logger.info(f"正在取消 {len(self._background_tasks)} 个运行中的任务...")
                for task in self._background_tasks:
                    if not task.done():
                        task.cancel()

                try:
                    await asyncio.wait(list(self._background_tasks), timeout=3.0)
                except Exception:
                    pass
                self._background_tasks.clear()

            if self.auto_scheduler:
                logger.debug("正在停止自动调度器...")
                await self.auto_scheduler.shutdown(self.context)

            if self.template_preview_router:
                await self.template_preview_router.unregister_handlers()

            if self.report_generator:
                await self.report_generator.close()
            await self.bot_manager.close()

            if hasattr(self, "event_dedup_store"):
                try:
                    self.event_dedup_store.prune_older_than(days=7)
                except Exception:
                    pass
                self.event_dedup_store.close()

            logger.info("群日常分析插件资源清理完成")

        except Exception as e:
            logger.error(f"插件资源清理失败: {e}")

    # ==================== 群消息增量计数与事件缓存 ====================

    @filter.event_message_type(
        filter.EventMessageType.GROUP_MESSAGE,
        priority=100,
    )
    async def count_incremental_group_message(self, event: AstrMessageEvent):
        """记录目标群消息，达到配置阈值后触发增量分析。"""
        if not self.bot_manager.is_plugin_enabled(
            event.get_platform_id(), PLUGIN_NAME, group_id=event.get_group_id()
        ):
            return
        if str(event.get_platform_name() or "").strip().lower() in {
            "qq_official",
            "qq_official_webhook",
            "telegram",
            "satori",
        }:
            return
        if self.auto_scheduler:
            await self.auto_scheduler.record_incremental_message(event)

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    @filter.platform_adapter_type(filter.PlatformAdapterType.SATORI)
    async def intercept_satori_messages(self, event: AstrMessageEvent):
        """拦截 Satori 群消息并存储到本地数据库"""
        if not self.bot_manager.is_plugin_enabled(
            event.get_platform_id(), PLUGIN_NAME, group_id=event.get_group_id()
        ):
            return
        try:
            stored = await self.message_processing_service.process_message(event)
            if stored and self.auto_scheduler:
                await self.auto_scheduler.record_incremental_message(event)
        except (ValueError, RuntimeError) as e:
            logger.warning(f"[Satori] 消息存储失败: {e}")
        except Exception as e:
            logger.error(f"[Satori] 消息存储异常: {e}", exc_info=True)

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    @filter.platform_adapter_type(filter.PlatformAdapterType.TELEGRAM)
    async def intercept_telegram_messages(self, event: AstrMessageEvent):
        """拦截 Telegram 群消息并存储到数据库"""
        if not self.bot_manager.is_plugin_enabled(
            event.get_platform_id(), PLUGIN_NAME, group_id=event.get_group_id()
        ):
            return
        try:
            stored = await self.message_processing_service.process_message(event)
            if stored and self.auto_scheduler:
                await self.auto_scheduler.record_incremental_message(event)
        except (ValueError, RuntimeError) as e:
            logger.warning(f"[Telegram] 消息存储失败: {e}")
        except Exception as e:
            logger.error(f"[Telegram] 消息存储异常: {e}", exc_info=True)

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    @filter.platform_adapter_type(
        filter.PlatformAdapterType.QQOFFICIAL
        | filter.PlatformAdapterType.QQOFFICIAL_WEBHOOK
    )
    async def intercept_qq_official_messages(self, event: AstrMessageEvent):
        """缓存 QQ 官方机器人群消息"""
        if not self.bot_manager.is_plugin_enabled(
            event.get_platform_id(), PLUGIN_NAME, group_id=event.get_group_id()
        ):
            return
        msg_obj = event.message_obj
        raw_message = msg_obj.raw_message if msg_obj else None
        if is_string_mapping(raw_message):
            author: object = raw_message.get("author") or {}
            group_openid = str(raw_message.get("group_openid", "") or "").strip()
            member_openid = str(
                author.get("member_openid", "") if is_string_mapping(author) else ""
            ).strip()
        else:
            author = getattr(raw_message, "author", None)
            group_openid = str(getattr(raw_message, "group_openid", "") or "").strip()
            member_openid = str(getattr(author, "member_openid", "") or "").strip()
        if not group_openid or not member_openid:
            return

        try:
            adapter = self.bot_manager.get_adapter(event.get_platform_id())
            remember_user_profile = getattr(adapter, "remember_user_profile", None)
            if callable(remember_user_profile):
                raw_avatar = (
                    author.get("avatar")
                    if is_string_mapping(author)
                    else getattr(author, "avatar", None)
                )
                raw_nickname = (
                    author.get("username")
                    if is_string_mapping(author)
                    else getattr(author, "username", None)
                )
                remember_user_profile(
                    member_openid,
                    nickname=str(raw_nickname or event.get_sender_name() or ""),
                    avatar_url=str(raw_avatar or ""),
                )

            stored = await self.message_processing_service.process_message(event)
            if stored and self.auto_scheduler:
                await self.auto_scheduler.record_incremental_message(event)
        except (ValueError, RuntimeError) as e:
            logger.warning(f"[QQOfficial] 消息存储失败: {e}")
        except Exception as e:
            logger.error(f"[QQOfficial] 消息存储异常: {e}", exc_info=True)

    async def get_telegram_seen_group_ids(
        self, platform_id: str | None = None
    ) -> list[str]:
        return await self.platform_group_registry.get_all_group_ids(platform_id)

    async def get_seen_group_ids(self, platform_id: str | None = None) -> list[str]:
        return await self.platform_group_registry.get_all_group_ids(platform_id)

    def _get_group_id_from_event(self, event: AstrMessageEvent) -> str | None:
        try:
            group_id = event.get_group_id()
            return group_id if group_id else None
        except Exception:
            return None

    def _get_platform_id_from_event(self, event: AstrMessageEvent) -> str:
        try:
            return event.get_platform_id()
        except Exception:
            if event.platform_meta and hasattr(event.platform_meta, "id"):
                return str(event.platform_meta.id)
            return "default"

    # ==================== 指令注册与分发 ====================

    @filter.command("群分析", alias={"group_analysis"})
    @filter.permission_type(PermissionType.ADMIN)
    async def analyze_group_daily(
        self, event: AstrMessageEvent, days: int | None = None
    ) -> AsyncGenerator[MessageEventResult]:
        """分析群聊日常活动（跨平台支持）"""
        async for result in self.analysis_command_handler.handle_daily_analysis(
            event, days
        ):
            yield result

    @filter.command("群漫画", alias={"group_comic", "daily_comic"})
    @filter.permission_type(PermissionType.ADMIN)
    async def generate_group_comic(
        self, event: AstrMessageEvent, days: int | None = None
    ) -> AsyncGenerator[MessageEventResult]:
        """生成群聊趣味漫画（跨平台支持）"""
        async for result in self.comic_command_handler.handle_group_comic(event, days):
            yield result

    @filter.command("设置格式", alias={"set_format"})
    @filter.permission_type(PermissionType.ADMIN)
    async def set_output_format(
        self, event: AstrMessageEvent, format_input: str = ""
    ) -> AsyncGenerator[MessageEventResult]:
        """设置分析报告输出格式（跨平台支持）"""
        async for result in self.settings_command_handler.handle_set_output_format(
            event, format_input
        ):
            yield result

    @filter.command("设置模板", alias={"set_template"})
    @filter.permission_type(PermissionType.ADMIN)
    async def set_report_template(
        self, event: AstrMessageEvent, template_input: str = ""
    ) -> AsyncGenerator[MessageEventResult]:
        """设置分析报告模板（跨平台支持）"""
        async for result in self.settings_command_handler.handle_set_report_template(
            event, template_input
        ):
            yield result

    @filter.command("查看模板", alias={"view_templates"})
    @filter.permission_type(PermissionType.ADMIN)
    async def view_templates(
        self, event: AstrMessageEvent, template_input: str = ""
    ) -> AsyncGenerator[MessageEventResult]:
        """查看所有可用的报告模板及预览图（跨平台支持）"""
        platform_id = str(self._get_platform_id_from_event(event) or "")
        logger.debug(
            "[模板预览] 命令入口: platform=%s platform_id=%s message_id=%s module=%s",
            event.get_platform_name(),
            platform_id,
            event.message_obj.message_id,
            Path(__file__).resolve(),
        )
        async for result in self.settings_command_handler.handle_view_templates(
            event, platform_id, template_input
        ):
            yield result

    @filter.command("查看漫画风格", alias={"view_comic_styles"})
    @filter.permission_type(PermissionType.ADMIN)
    async def view_comic_styles(
        self, event: AstrMessageEvent
    ) -> AsyncGenerator[MessageEventResult]:
        """查看漫画风格目录、分页缩略图或单张大图。"""
        if not self._get_group_id_from_event(event):
            yield event.plain_result("请在群聊中使用此命令。")
            return
        parts = event.get_message_str().strip().split(maxsplit=1)
        selection = parts[1] if len(parts) == 2 else ""
        result = await self.template_preview_router.view_comic_styles(event, selection)
        if result is not None:
            yield result

    @filter.command("分析设置", alias={"analysis_settings"})
    @filter.permission_type(PermissionType.ADMIN)
    async def analysis_settings(
        self, event: AstrMessageEvent, action: str = "status"
    ) -> AsyncGenerator[MessageEventResult]:
        """管理分析设置（跨平台支持）"""
        group_id = str(self._get_group_id_from_event(event) or "")
        platform_id = str(self._get_platform_id_from_event(event) or "")
        async for result in self.settings_command_handler.handle_analysis_settings(
            event, action, str(group_id), platform_id
        ):
            yield result

    @filter.command("增量状态", alias={"incremental_status"})
    @filter.permission_type(PermissionType.ADMIN)
    async def incremental_status(
        self, event: AstrMessageEvent
    ) -> AsyncGenerator[MessageEventResult]:
        """查看当前增量分析状态（滑动窗口）"""
        group_id = str(self._get_group_id_from_event(event) or "")
        async for result in self.settings_command_handler.handle_incremental_status(
            event, str(group_id)
        ):
            yield result

    async def refresh_incremental_target_states(self) -> None:
        """在插件内修改名单后立即同步增量状态。"""
        await self.settings_command_handler.refresh_incremental_target_states()

    # ==================== LLM Tool 函数调用注册 ====================

    @filter.llm_tool("group_daily_analysis_get_report")
    async def get_daily_report(
        self,
        event: AstrMessageEvent,
        report_section: str = "全部",
        date_range: str = "",
        group: str = "",
    ) -> str:
        """查询指定群聊的历史日常分析报告、话题总结与金句统计归档。

        【触发准则 (Trigger Rule)】
        - 仅当用户明确询问群聊总结、群日报、历史讨论话题、群友称号画像、群金句、发言活跃度等已有分析记录时调用。
        - 【重要交互原则】在群聊环境中查询时，大模型切勿反问用户群号，直接留空 group 参数发起查询！
        - 【负向禁令】严禁用于普通闲聊、询问当前即时消息、实时天气或要求重新生成/更新报告的操作；若用户要求重新分析请调用 trigger 工具。

        【参数规范 (Arguments)】:
        Args:
            report_section (string): 需要检索的报告模块，必须严格为以下枚举项或组合：'全部'（默认）、'话题'、'用户称号'、'金句'、'聊天质量分析'。多选使用逗号分隔，例如 '话题,金句'。
            date_range (string): 报告查询日期。格式规范：留空或 '最新'（获取最新一份）；单日 'YYYY-MM-DD'（如 '2026-10-02'）；相对日期如 '今天'、'昨天'；范围 'YYYY-MM-DD~YYYY-MM-DD'（如 '2026-10-01~2026-10-03'，最大跨度30天）。
            group (string): 目标群聊标识。默认留空（群聊场景下务必留空，系统将自动定位当前群）。仅在私聊或明确要求跨群查询时，填写数字群号（如 '680787260'）或群名称关键字（如 '开发交流群'）。

        【调用示范 (Few-Shot)】:
        - 群友在群里：“今天群里聊了些啥？” -> report_section="全部", date_range="", group=""
        - 群友在群里：“看看昨天的群金句和精彩语录” -> report_section="金句", date_range="昨天", group=""
        - 群友在群里：“前天群里有人聊买车吗？” -> report_section="话题", date_range="前天", group=""
        - 群友在群里：“国庆前三天群里讨论了什么话题？” -> report_section="话题", date_range="2026-10-01~2026-10-03", group=""
        - 用户在私聊：“帮我看看开发交流群昨天的日报” -> report_section="全部", date_range="昨天", group="开发交流群"
        - 用户在私聊：“查一下群 680787260 最新报告” -> report_section="全部", date_range="", group="680787260"
        """
        # 1. 目标群聊智能解析
        current_event_group_id = (
            str(event.get_group_id())
            if hasattr(event, "get_group_id") and event.get_group_id()
            else None
        )
        target_group_id, matched_name, candidates = await asyncio.to_thread(
            self.report_query_service.resolve_target_group,
            group_input=group,
            current_event_group_id=current_event_group_id,
        )

        if candidates:
            cand_lines = [
                f"{i}. {c.get('group_name', '未知')} ({c.get('group_id')})"
                for i, c in enumerate(candidates, 1)
            ]
            return (
                f"检测到多个名称匹配 '{group}' 的群聊，请指明具体群号或准确名称重试：\n"
                + "\n".join(cand_lines)
            )

        if not target_group_id:
            if not group and not current_event_group_id:
                return (
                    "[提示] 当前处于私聊会话中，请在提问时指明目标群聊名称或群号"
                    "（例如：“帮我看看开发交流群昨天的日报”）。"
                )
            return f"未能定位到群聊 '{group}'。建议直接提供纯数字群号重新查询。"

        try:
            platform_id = self.bot_manager.resolve_platform_id(
                group.rsplit(":GroupMessage:", 1)[0]
                if ":GroupMessage:" in group
                else str(event.get_platform_id() or "")
            )
        except ValueError as error:
            return str(error)
        target_umo = f"{platform_id}:GroupMessage:{target_group_id}"

        # 2. 群权限白名单校验
        if not self.config_manager.is_group_allowed(target_umo):
            return f"群聊 {matched_name or target_group_id} 未在群分析启用名单中，暂无分析数据。"

        # 3. 日期范围解析
        start_date, end_date, err = self.report_query_service.parse_date_range(
            date_range
        )
        if err:
            return f"[参数错误] {err}"

        # 4. 执行多维检索
        return await self.report_query_service.query_reports(
            group_id=target_group_id,
            start_date=start_date,
            end_date=end_date,
            report_section=report_section,
            platform_id=platform_id,
        )

    @filter.llm_tool("group_daily_analysis_trigger")
    async def trigger_daily_analysis(
        self,
        event: AstrMessageEvent,
        analysis_sections: str = "全部",
        days: int = 1,
        group: str = "",
        render_to_chat: bool = True,
    ) -> str:
        """按需触发群聊聊天记录分析流水线（默认在分析完成后自动渲染长图并发送至群聊）。

        【触发准则 (Trigger Rule)】
        - 仅当管理员明确要求“重新分析”、“更新日报”、“提取最新群聊金句/话题”等主动执行后台计算的意图时调用。
        - 【重要交互原则】普通查询历史事实请严格调用 get_report 工具，严禁随意触发本工具！在群聊中触发时 group 必须留空。
        - 【交互提示】本工具在后台异步执行，默认（render_to_chat=True）会在计算完成后自动将精美长图发送到群里。受理成功后请明确告知用户分析已启动、长图稍后会自动发群，切勿虚构假分析结果。若用户明确要求“静默更新/后台计算不发群”，可将 render_to_chat 设为 False。
        - 【负向禁令】严禁用于闲聊、单纯询问已有数据；仅管理员具备触发权限。

        【参数规范 (Arguments)】:
        Args:
            analysis_sections (string): 本次需要执行的分析模块：'全部'（默认）、'话题'、'用户称号'、'金句'、'聊天质量分析'。多选逗号分隔。
            days (number): 分析回溯天数，默认 1（当天或最近24小时），最大允许 7。
            group (string): 目标群聊标识。默认留空（自动定位当前群聊）。私聊中可填数字群号或群名称。
            render_to_chat (boolean): 是否在分析完成后自动渲染并向群聊发送长图报告。默认为 True。仅当用户明确要求静默入库时设为 False。

        【调用示范 (Few-Shot)】:
        - 管理员在群里：“重新分析一下今天的群聊” -> analysis_sections="全部", days=1, group="", render_to_chat=True
        - 管理员在群里：“帮我提取一下今天群里的金句” -> analysis_sections="金句", days=1, group="", render_to_chat=True
        - 管理员在群里：“静默更新一下日报数据库，不要发图” -> analysis_sections="全部", days=1, group="", render_to_chat=False
        - 管理员在私聊：“更新一下开发交流群的日报” -> analysis_sections="全部", days=1, group="开发交流群", render_to_chat=True
        """
        return await self.analysis_trigger_service.trigger_analysis(
            event=event,
            analysis_sections=analysis_sections,
            days=days,
            group=group,
            render_to_chat=render_to_chat,
        )

    # ==================== 兼容性私有方法代理转发 ====================

    async def _send_analysis_report(
        self, event: AstrMessageEvent, result: dict[str, object]
    ) -> AsyncGenerator[MessageEventResult]:
        async for res in self.analysis_command_handler.send_analysis_report(
            event, result
        ):
            yield res

    async def try_upload_image(
        self,
        group_id: str,
        image_url: str,
        platform_id: str | None,
        is_comic: bool = False,
    ) -> None:
        if is_comic:
            await self.comic_command_handler.try_upload_image(
                group_id, image_url, platform_id, is_comic=True
            )
        else:
            await self.analysis_command_handler.try_upload_image(
                group_id, image_url, platform_id, is_comic=False
            )

    def save_report_to_history(
        self, image_url: str, group_id: str, trace_id: str | None = None
    ) -> None:
        self.analysis_command_handler.save_report_to_history(
            image_url, group_id, trace_id=trace_id
        )

    async def send_text_reports(
        self,
        group_id: str,
        analysis_result: AnalysisResultPayload,
        is_qq_official: bool,
        adapter: PlatformAdapterProtocol,
    ) -> None:
        await self.analysis_command_handler.send_text_reports(
            group_id, analysis_result, is_qq_official, adapter
        )

    def _try_trigger_comic_generation(
        self,
        group_id: str,
        platform_id: str | None,
        analysis_result: AnalysisResultPayload,
        *,
        require_auto_enabled: bool = True,
        trace: TraceContext | None = None,
    ) -> str:
        return self.comic_command_handler.try_trigger_comic_generation(
            group_id,
            platform_id,
            analysis_result,
            require_auto_enabled=require_auto_enabled,
            trace=trace,
        )

    async def trigger_comic_generation(
        self,
        topics: list[dict[str, object]],
        group_id: str,
        platform_id: str | None,
        umo: str,
        trace: TraceContext | None = None,
    ) -> None:
        await self.comic_command_handler.trigger_comic_generation(
            topics, group_id, platform_id, umo, trace=trace
        )

    @property
    def comic_group_tasks(self) -> dict[str, asyncio.Task[object]]:
        return self.comic_command_handler.comic_group_tasks

    @comic_group_tasks.setter
    def comic_group_tasks(self, val: dict[str, asyncio.Task[object]]) -> None:
        self.comic_command_handler.comic_group_tasks = val

    @staticmethod
    def _detect_image_ext(data: bytes) -> str:
        return ComicCommandHandler.detect_image_ext(data)
