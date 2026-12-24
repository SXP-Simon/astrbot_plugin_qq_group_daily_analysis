"""
配置管理模块 - 基础设施层
负责处理插件配置
"""

from __future__ import annotations

import json
import os
import random
from datetime import datetime
from typing import TYPE_CHECKING, Protocol, TypeVar, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from astrbot.api.star import StarTools

from ...domain.value_objects.group_plan import (
    Decision,
    ListKind,
    Options,
    Profile,
    merge_options,
)
from ...domain.value_objects.group_session import lark_chat_id
from ...shared.constants import (
    DEFAULT_ATRI_ASSETS_CDN_URL,
    GITHUB_REPO_BRANCH,
    GITHUB_REPO_NAME,
    GITHUB_REPO_OWNER,
    PLUGIN_NAME,
)
from ...shared.profile_context import ProfileRun, current_profile
from ...shared.trace_context import TraceContext
from ...shared.type_guards import is_object_list, is_string_mapping
from ...utils.logger import logger
from .config_migrator import ConfigMigrator, UpgradeProtectionState
from .rendering_config import (
    DEFAULT_CUSTOM_T2I_REQUEST_TIMEOUT_MS,
    DEFAULT_RENDERING_STRATEGY_PRESETS,
    RenderingResourceConfig,
    RenderingStrategyConfig,
    RenderingStrategyOptions,
    parse_rendering_strategies,
)
from .rendering_schema import sync_rendering_schema_options

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from astrbot.api import AstrBotConfig

    from ...domain.value_objects.analysis_results import ComicCharacterConfig
    from ...domain.value_objects.group_session import GroupSession
    from ...domain.value_objects.storage_maintenance import StorageMaintenancePolicy


_ConfigScalar = TypeVar("_ConfigScalar", str, int, float, bool)


class ConfigWriter(Protocol):
    """宿主配置的无参保存接口，隔离旧版签名中的未标注替换参数。"""

    def save_config(self) -> None: ...


class ConfigManager:
    """配置管理器

    配置结构采用分组嵌套方式，顶层分为以下分组：
    - basic: 基础设置
    - platform: 各平台独立的报告展示与发送设置
    - auto_analysis: 自动分析设置
    - llm: LLM 设置
    - analysis_features: 分析功能开关
    - incremental: 增量分析设置
    - prompts: 提示词模板
    """

    StarTools = StarTools
    config: AstrBotConfig
    _migrator: ConfigMigrator
    _upgrade_tracking_active: bool = False
    group_profiles: dict[str, list[Profile]] | None = None
    group_profiles_unavailable: bool = False

    resolve_profile: Callable[[str, datetime], Decision] | None = None

    def capture_profile(self, sid: str) -> ProfileRun:
        """用统一的计划决策冻结手动任务的配置。

        Args:
            sid: 完整的群会话。

        Returns:
            当前时刻的生效配置及来源。
        """
        decision = (
            self.resolve_profile(sid, datetime.now()) if self.resolve_profile else None
        )
        snapshot = ProfileRun.capture(sid, self.get_group, decision)
        if (
            not decision
            and self.group_profiles
            and (profiles := self.group_profiles.get(sid))
        ):
            overrides = merge_options(profiles, snapshot.sources)
            snapshot.profiles = [p.name for p in profiles]
            snapshot.options = (snapshot.options or Options()).model_copy(
                update=overrides.model_dump(exclude_none=True)
            )
        return snapshot

    def _profile_value(self, key: str, fallback: object) -> object:
        """仅在分析任务中按完整会话读取允许覆盖的字段，不改写插件共享配置。

        Args:
            key: 配置字段名。
            fallback: 插件全局值。

        Returns:
            当前任务的覆盖值或插件全局值。
        """
        if key not in Options.model_fields:
            return fallback
        run = current_profile.get()
        trace = TraceContext.current()
        trace_sid = (
            f"{trace.platform}:GroupMessage:{trace.group_id}"
            if trace and trace.platform and trace.group_id
            else None
        )
        sid = run.sid if run else trace_sid
        if not sid:
            return fallback
        if trace and sid == trace_sid:
            if not trace.profile_snapshot:
                trace.bind_profile(
                    run if run and run.options else self.capture_profile(sid)
                )
            if not run or not run.options:
                run = trace.profile_snapshot
        if not run or run.options is None:
            run = self.capture_profile(sid)
        if run.options:
            return run.options.model_dump(include={key}, exclude_none=True).get(
                key, fallback
            )
        return fallback

    def _resource_value(self, section: str, key: str) -> object:
        """从执行快照读取方案内容，管理界面始终使用现有配置。

        Args:
            section: 方案分组。
            key: 方案字段。

        Returns:
            触发时的已安装资源。
        """
        run = current_profile.get()
        trace = TraceContext.current()
        if not run and trace and trace.platform and trace.group_id:
            if not trace.profile_snapshot:
                trace.bind_profile(
                    self.capture_profile(
                        f"{trace.platform}:GroupMessage:{trace.group_id}"
                    )
                )
            run = trace.profile_snapshot
        value = self.get_group(section).get(key)
        return run.resource(section, key, value) if run else value

    def _listed(self, sid: str, kind: ListKind) -> bool:
        """配置组只补充当前模式的名单成员，不能变更权限模式或宿主开关。"""
        return bool(
            self.group_profiles
            and any(
                kind in profile.include for profile in self.group_profiles.get(sid, ())
            )
        )

    def __init__(self, config: AstrBotConfig) -> None:
        self.config = config
        self._upgrade_tracking_active = False
        self._migrator = ConfigMigrator(self, star_tools=StarTools)
        self._migrator.run_all_migrations()
        self.refresh_rendering_schema_options()
        self._upgrade_tracking_active = True

    def refresh_rendering_schema_options(self) -> None:
        """同步宿主内存中的资源选项，兼容不带 Schema 的离线配置桩。"""
        schema: object = getattr(self.config, "schema", None)
        sync_rendering_schema_options(schema, self.get_group("t2i_rendering"))

    def _protect_upgrade_data(self) -> None:
        """在插件升级且配置结构发生变更时备份旧配置（委托 ConfigMigrator）。"""
        self._migrator.protect_upgrade_data()

    @staticmethod
    def get_plugin_root() -> Path:
        """获取插件根目录（委托 ConfigMigrator）。"""
        return ConfigMigrator.get_plugin_root()

    @staticmethod
    def _get_plugin_version(plugin_root: Path) -> str:
        """从 metadata.yaml 读取当前插件版本（委托 ConfigMigrator）。"""
        return ConfigMigrator.get_plugin_version(plugin_root)

    @staticmethod
    def _get_schema_fingerprint(plugin_root: Path) -> str:
        """计算配置结构指纹（委托 ConfigMigrator）。"""
        return ConfigMigrator.get_schema_fingerprint(plugin_root)

    @staticmethod
    def _read_upgrade_protection_state(state_path: Path) -> UpgradeProtectionState:
        """读取上一次正常启动记录的升级保护状态（委托 ConfigMigrator）。"""
        return ConfigMigrator.read_upgrade_protection_state(state_path)

    @staticmethod
    def _save_upgrade_protection_state(
        state_path: Path, state: UpgradeProtectionState
    ) -> None:
        """原子保存升级保护状态（委托 ConfigMigrator）。"""
        ConfigMigrator.save_upgrade_protection_state(state_path, state)

    def _write_upgrade_config_backup(
        self, config: dict[str, object], version: str
    ) -> bool:
        """保存旧版本配置快照（委托 ConfigMigrator）。

        Args:
            config: 上一次正常加载时记录的插件配置快照。
            version: 该配置快照对应的旧插件版本。

        Returns:
            备份写入并完成轮换时返回 True，否则返回 False。
        """
        tools = getattr(self, "StarTools", StarTools)
        return ConfigMigrator.write_upgrade_config_backup_data(
            config, version, star_tools=tools
        )

    def get_custom_report_template_dir(self, template_name: str) -> Path | None:
        """获取指定报告模板的用户自定义模板目录。"""
        custom_dir = (
            StarTools.get_data_dir(PLUGIN_NAME)
            / "custom_t2i_templates/reporting_templates"
            / template_name
        )
        return custom_dir if custom_dir.is_dir() else None

    def _migrate_daily_comic_characters(self) -> None:
        """迁移旧版漫画参考图配置（委托 ConfigMigrator）。"""
        self._migrator.migrate_daily_comic_character_references()

    def _is_legacy_default_comic_prompt(self, prompt: object) -> bool:
        """判断是否为旧版默认漫画分镜提示词（委托 ConfigMigrator）。"""
        return ConfigMigrator.is_legacy_default_comic_prompt(prompt)

    def _migrate_legacy_comic_storyboard_prompts(self) -> None:
        """自动将旧版默认漫画分镜提示词升级（委托 ConfigMigrator）。"""
        self._migrator.migrate_legacy_comic_storyboard_prompts()

    def _write_comic_config_backup(self, data: dict[str, object]) -> bool:
        """写入漫画配置迁移备份（委托 ConfigMigrator）。

        Args:
            data: 需要保留的旧版漫画相关配置。

        Returns:
            备份写入是否成功。
        """
        return ConfigMigrator.write_comic_config_backup(data, star_tools=StarTools)

    def _copy_legacy_comic_reference_images(self, references: list[str]) -> list[str]:
        """复制旧参考图到角色模板对应的原生上传目录（委托 ConfigMigrator）。

        Args:
            references: 旧版全局参考图相对路径列表。

        Returns:
            可写入新角色方案的参考图相对路径列表。
        """
        return ConfigMigrator.copy_legacy_comic_reference_images(
            references, star_tools=StarTools
        )

    def get_group(self, group: str) -> dict[str, object]:
        """获取配置分组，不存在或不是字典时按空分组读取"""
        # 宿主配置继承未标注泛型的 dict；仅补充键类型，字段值仍需校验。
        config_values = cast("dict[str, object]", self.config)
        value = config_values.get(group, {})
        # 异常分组按缺省值读取，保留原始配置以便管理员修正。
        return value if is_string_mapping(value) else {}

    def ensure_group(self, group: str) -> dict[str, object]:
        """确保指定分组存在并返回其字典引用"""
        # 宿主配置继承未标注泛型的 dict；仅补充键类型，字段值仍需校验。
        config_values = cast("dict[str, object]", self.config)
        value = config_values.get(group)
        if not is_string_mapping(value):
            value = {}
            config_values[group] = value
        return value

    def _get_scalar(
        self, group: str, key: str, default: _ConfigScalar
    ) -> _ConfigScalar:
        """在配置入口校验标量类型，异常时使用该字段原有的默认值。

        Args:
            group: 配置分组名称。
            key: 配置字段名称。
            default: 字段默认值，同时确定预期的标量类型。

        Returns:
            类型匹配时返回配置值，否则返回默认值。
        """
        value = self._profile_value(key, self.get_group(group).get(key, default))
        return value if isinstance(value, type(default)) else default

    def _get_number(
        self, group: str, key: str, default: int | float
    ) -> str | int | float:
        """读取可供数值转换的配置，保留旧配置中的数字字符串。

        Args:
            group: 配置分组。
            key: 数值字段。
            default: 未配置时的默认值。

        Returns:
            数值或可转换的字符串，格式异常仍由调用处处理。

        Raises:
            TypeError: 配置值既不是数字，也不是字符串。
        """
        value = self._profile_value(key, self.get_group(group).get(key, default))
        if not isinstance(value, (str, int, float)):
            raise TypeError(f"配置 {group}.{key} 必须是数值")
        return value

    def _get_string_list(self, group: str, key: str, default: list[str]) -> list[str]:
        """读取字符串列表，避免异常配置值流入业务用例。

        Args:
            group: 配置分组名称。
            key: 配置字段名称。
            default: 配置值不是列表时使用的默认值。

        Returns:
            配置中的字符串条目，或字段默认列表。
        """
        value = self.get_group(group).get(key)
        if not is_object_list(value):
            return default
        return [item for item in value if isinstance(item, str)]

    def get_group_list_mode(self) -> str:
        """获取群组列表模式 (whitelist/blacklist/none)"""
        return self._get_scalar("basic", "group_list_mode", "none")

    def get_group_list(self) -> list[str]:
        """获取群组列表（用于黑白名单）"""
        return self._get_string_list("basic", "group_list", [])

    def is_group_allowed(self, group_id_or_umo: str) -> bool:
        """
        根据配置的白/黑名单判断是否允许在该群聊中使用
        支持传入 simple group_id 或 UMO (Unified Message Origin)
        """
        mode = self.get_group_list_mode().lower()
        if mode not in ("whitelist", "blacklist", "none"):
            mode = "none"

        if mode == "none":
            return True

        glist = [str(g).strip() for g in self.get_group_list()]
        target = str(group_id_or_umo).strip()

        is_in_list = self._listed(target, "basic") or any(
            self._is_group_match(target, item) for item in glist
        )

        if mode == "whitelist":
            return is_in_list
        if mode == "blacklist":
            return not is_in_list

        return True

    def _is_group_match(self, target: str, item: str) -> bool:
        """检查群名单条目是否匹配目标会话。

        Args:
            target: 目标群号或 AstrBot 的完整会话标识。
            item: 名单中配置的群号或完整会话标识。

        Returns:
            同一飞书群或匹配已有平台的群、话题、隔离会话时为 True。
        """
        if item == target:
            return True

        # 分解目标 UMO 的前缀和 ID 部分 (如 default:GroupMessage:ID)
        if ":" in target:
            target_prefix, target_id = target.rsplit(":", 1)
        else:
            target_prefix, target_id = "", target

        # 检查名单项 (item) 的格式
        if ":" in item:
            i_prefix, i_id = item.rsplit(":", 1)
            # 名单项带前缀时，前缀必须匹配 (如果 target 本身没前缀，则允许作为跨平台通用 ID 匹配)
            if target_prefix and i_prefix != target_prefix:
                return False
        else:
            i_id = item

        # 飞书各群共享 oc_ 前缀，按下划线拆分会把不同群误判成同一个群。
        target_chat, item_chat = lark_chat_id(target_id), lark_chat_id(i_id)
        if target_chat or item_chat:
            return target_chat == item_chat

        def variants(session_id: str) -> set[str]:
            return {session_id, session_id.partition("#")[0], *session_id.split("_")}

        # 旧配置和目标可能各自带话题或隔离会话后缀，双方都生成候选后取交集。
        return not variants(target_id).isdisjoint(variants(i_id))

    def get_max_messages(self) -> int:
        """获取最大消息数量"""
        return self._get_scalar("basic", "max_messages", 1000)

    def get_local_history_max_messages(self) -> int:
        """获取本地群消息历史缓存保留上限（单群最大保留条数）。

        Returns:
            int: 保留上限条数，约束在 10,000 至 100,000 条之间，默认 10,000。
        """
        raw = self.get_group("basic").get("local_history_max_messages", 10000)
        try:
            if not isinstance(raw, (str, int, float)):
                raise TypeError("本地消息保留上限必须是数值")
            val = int(raw)
        except (TypeError, ValueError):
            val = 10000
        return max(10000, min(100000, val))

    def should_save_group_history(self, sid: str, group_id: str) -> bool:
        """判断是否把新消息写入插件本地历史，独立于分析和投递授权。

        Args:
            sid: 事件的完整会话标识。
            group_id: 平台原始群标识。

        Returns:
            当前群是否在保存范围内。自定义名单只精确匹配，不拆分群号。
        """
        basic = self.get_group("basic")
        mode = basic.get("history_save_mode", "allowed")
        if mode == "allowed":
            return self.is_group_allowed(sid)
        if mode == "all":
            return True
        if mode == "none":
            return False
        key: ListKind
        if mode == "extra":
            if self.is_group_allowed(sid):
                return True
            key = "history_extra_groups"
        elif mode == "whitelist":
            key = "history_only_groups"
        elif mode == "blacklist":
            # 配置组损坏时不能把排除名单误判为空。
            if self.group_profiles_unavailable:
                return False
            key = "history_excluded_groups"
        else:
            return False
        members = basic.get(key, [])
        if not is_object_list(members):
            return False
        # 群号跨实例生效，完整标识仅匹配指定会话或机器人的整个群。
        sessions = {sid}
        platform, sep, _ = sid.partition(":")
        if sep:
            sessions.add(f"{platform}:GroupMessage:{group_id}")
        targets = sessions | {group_id}
        matched = any(self._listed(session, key) for session in sessions) or any(
            isinstance(item, str) and item.strip() in targets for item in members
        )
        return not matched if mode == "blacklist" else matched

    def get_analysis_days(self) -> int:
        """获取分析天数"""
        return self._get_scalar("basic", "analysis_days", 1)

    def get_enable_runtime_metrics(self) -> bool:
        """获取是否开启全链路性能指标与资源监控。"""
        return self._get_scalar("basic", "enable_runtime_metrics", True)

    def get_auto_analysis_time(self) -> list[str]:
        """获取自动分析时间列表"""
        group = self.get_group("auto_analysis")
        val = group.get("auto_analysis_time", ["09:00"])
        # 兼容旧版本字符串配置
        if isinstance(val, str):
            val_list = [val]
            # 自动修复配置格式
            try:
                auto_group = self.ensure_group("auto_analysis")
                auto_group["auto_analysis_time"] = val_list
                self.save_config()
                logger.info(f"自动修复配置格式 auto_analysis_time: {val} -> {val_list}")
            except Exception as e:
                logger.warning(f"修复配置格式失败: {e}")
            return val_list
        return (
            [item for item in val if isinstance(item, str)]
            if is_object_list(val)
            else ["09:00"]
        )

    def get_enable_auto_analysis(self) -> bool:
        """
        获取是否启用自动分析（兼容旧接口）。

        旧版本使用 auto_analysis.enable_auto_analysis 布尔值；
        新版本改为由 scheduled_group_list_mode + scheduled_group_list 推导。
        """
        return self.is_auto_analysis_enabled()

    def get_output_format(self) -> list[str]:
        """获取输出格式"""
        val = self._profile_value(
            "output_format", self.get_group("basic").get("output_format", ["image"])
        )
        if is_object_list(val):
            return [item for item in val if isinstance(item, str)]
        return [val] if isinstance(val, str) else ["image"]

    def get_qq_official_t2i_summary_dashboard_enabled(self) -> bool:
        """是否启用 QQ 官方群聊概览图。"""
        return self._get_scalar("platform", "qq_official_show_overview", True)

    def get_min_messages_threshold(self) -> int:
        """获取最小消息阈值"""
        return self._get_scalar("basic", "min_messages_threshold", 50)

    def get_topic_analysis_enabled(self) -> bool:
        """获取是否启用话题分析"""
        return self._get_scalar("analysis_features", "topic_analysis_enabled", True)

    def get_user_title_analysis_enabled(self) -> bool:
        """获取是否启用用户称号分析"""
        return self._get_scalar(
            "analysis_features", "user_title_analysis_enabled", True
        )

    def get_golden_quote_analysis_enabled(self) -> bool:
        """获取是否启用金句分析"""
        return self._get_scalar(
            "analysis_features", "golden_quote_analysis_enabled", True
        )

    def get_chat_quality_analysis_enabled(self) -> bool:
        """获取是否启用聊天质量分析"""
        return self._get_scalar(
            "analysis_features", "chat_quality_analysis_enabled", False
        )

    def get_max_topics(self) -> int:
        """获取最大话题数量"""
        return self._get_scalar("analysis_features", "max_topics", 5)

    def get_max_user_titles(self) -> int:
        """获取最大用户称号数量"""
        return self._get_scalar("analysis_features", "max_user_titles", 8)

    def get_max_golden_quotes(self) -> int:
        """获取最大金句数量"""
        return self._get_scalar("analysis_features", "max_golden_quotes", 5)

    def get_llm_retries(self) -> int:
        """获取LLM请求重试次数"""
        return self._get_scalar("llm", "llm_retries", 2)

    def get_llm_backoff(self) -> int:
        """获取LLM请求重试退避基值（秒），实际退避会乘以尝试次数"""
        return self._get_scalar("llm", "llm_backoff", 2)

    def get_llm_hard_timeout(self) -> int:
        """获取 LLM 单次请求硬超时时间（秒），<=0 表示自动遵循 Provider 配置。"""
        return int(self._get_number("llm", "llm_hard_timeout", 0))

    def set_llm_hard_timeout(self, timeout_seconds: int) -> None:
        """设置 LLM 单次请求硬超时时间（秒）。"""
        self.ensure_group("llm")["llm_hard_timeout"] = max(0, int(timeout_seconds))
        self.save_config()

    def get_enable_streaming_llm_call(self) -> bool:
        """获取是否启用流式 LLM 调用"""
        return self._get_scalar("llm", "enable_streaming_llm_call", False)

    def get_enable_base64_image(self) -> bool:
        """获取是否启用 Base64 图片传输"""
        return self._get_scalar("basic", "enable_base64_image", False)

    def get_telegram_send_image_as_file(self) -> bool:
        """获取 Telegram 是否以文件（文档）形式发送图片。

        Returns:
            bool: 开启时为 True；未配置或类型异常时回退 False。
        """
        return self._get_scalar("platform", "telegram_send_image_as_file", False)

    def get_napcat_stream_threshold_mb(self) -> float:
        """获取可触发 NapCat 流式上传兜底的本地图片最小大小。"""
        value = self.get_group("basic").get("napcat_stream_threshold_mb", 2.0)
        try:
            if not isinstance(value, (str, int, float)):
                raise TypeError("配置值必须是数值")
            return max(0.0, float(value))
        except (TypeError, ValueError):
            return 0.0

    def get_t2i_rendering_strategy_config(self) -> list[RenderingStrategyConfig]:
        """获取按优先级排序的方案，未配置时先用海外方案，失败后尝试内地方案。

        Args:
            无额外参数。

        Returns:
            非空渲染方案列表；相同优先级保持配置顺序。

        Raises:
            无。无效配置会记录警告并回退默认方案。
        """
        group = self.get_group("t2i_rendering")
        raw = group.get("t2i_rendering_strategies", [])
        if raw:
            try:
                return parse_rendering_strategies(raw)
            except ValueError as exc:
                logger.warning(f"渲染方案配置无效，将使用默认海外、内地方案: {exc}")
        return parse_rendering_strategies(list(DEFAULT_RENDERING_STRATEGY_PRESETS))

    def get_t2i_rendering_strategies(self) -> list[RenderingStrategyOptions]:
        """将方案转换为T2I参数，资源环境由插件消费，不传给 T2I。"""
        plans: list[RenderingStrategyOptions] = []
        for item in self.get_t2i_rendering_strategy_config():
            plan: RenderingStrategyOptions = {
                "strategy_name": item["name"],
                "strategy_priority": item["priority"],
                "type": item["type"],
                "quality": item["quality"],
                "timeout": item["timeout"],
                "resource_environment": item["environment"],
                "resource_urls": {
                    "cdn_base_url": item["cdn_base_url"],
                    "google_fonts": item["google_fonts"],
                    "gstatic": item["gstatic"],
                },
                "render_service": item["render_service"],
                "font_mode": item.get("font_mode", "network"),
                "service_endpoint": item["service_endpoint"],
                "service_token": item["service_token"],
                "request_timeout": item.get(
                    "request_timeout", DEFAULT_CUSTOM_T2I_REQUEST_TIMEOUT_MS
                ),
            }
            if item["render_service"] != "typst":
                plan.update(
                    full_page=True,
                    device_scale_factor_level=item["device_scale"],
                    viewport_width=max(
                        1,
                        int(
                            self._get_number(
                                "t2i_rendering", "t2i_viewport_width", 1440
                            )
                        ),
                    ),
                    viewport_height=max(
                        1,
                        int(
                            self._get_number(
                                "t2i_rendering", "t2i_viewport_height", 900
                            )
                        ),
                    ),
                )
            else:
                plan["raster_ppi"] = item.get("raster_ppi", 144)
                for key in (
                    "service_endpoint",
                    "service_token",
                    "request_timeout",
                    "font_mode",
                ):
                    plan.pop(key, None)
            plans.append(plan)
        return plans

    def get_t2i_font_source(self) -> str:
        """获取第一优先级方案的环境，独立 HTML 报告也使用此环境。"""
        return self.get_t2i_rendering_strategy_config()[0]["environment"]

    def get_report_language(self) -> str:
        """获取报告语言 (auto/zh-Hans/zh-Hant/en/ja)

        配置项位于「基础设置」的「报告模板」下方：仅当报告模板为已适配多语言的模板
        （当前仅 HatsuneMiku）时才出现并生效。auto 表示不干预：模板骨架与 LLM 输出语言
        均保持历史行为。为兼容曾把该项存放在 t2i_rendering 组的旧配置，读取时做一次回退。
        """
        value = self.get_group("basic").get("report_language")
        if value is None:
            value = self.get_group("t2i_rendering").get("report_language", "auto")
        value = self._profile_value("report_language", value)
        return value if isinstance(value, str) else "auto"

    def get_t2i_resource_config(
        self, environment: str | None = None
    ) -> RenderingResourceConfig:
        """读取首轮或指定旧环境对应的资源快照。

        Args:
            environment: 兼容按环境查询的旧调用；省略时使用第一优先级方案。

        Returns:
            独立的 CDN、字体样式和字体文件地址。
        """
        strategies = self.get_t2i_rendering_strategy_config()
        strategy = next(
            (
                item
                for item in strategies
                if environment is None or item["environment"] == environment
            ),
            None,
        )
        if strategy is None:
            strategy = parse_rendering_strategies(
                [{"environment": environment}],
            )[0]
        return {
            "cdn_base_url": strategy["cdn_base_url"],
            "google_fonts": strategy["google_fonts"],
            "gstatic": strategy["gstatic"],
        }

    def get_t2i_google_fonts_mirror(self, environment: str | None = None) -> str:
        """获取首轮或指定旧环境的字体样式地址。"""
        return self.get_t2i_resource_config(environment)["google_fonts"]

    def get_t2i_gstatic_mirror(self, environment: str | None = None) -> str:
        """获取首轮或指定旧环境的字体文件地址。"""
        return self.get_t2i_resource_config(environment)["gstatic"]

    def get_t2i_cdn_base_url(self, environment: str | None = None) -> str:
        """获取首轮或指定旧环境的模板 CDN 地址。"""
        return self.get_t2i_resource_config(environment)["cdn_base_url"]

    def get_template_assets_base_url(
        self, environment: str | None = None, *, cdn_base_url: str | None = None
    ) -> str:
        """获取指定资源环境的仓库素材目录。

        Args:
            environment: 本次资源环境；省略时采用第一优先级方案。
            cdn_base_url: 本轮已固定的资源地址，避免同环境的方案相互覆盖。

        Returns:
            可拼接主题目录或预览图文件名的素材 URL。
        """
        return (
            f"{cdn_base_url or self.get_t2i_cdn_base_url(environment)}/gh/"
            f"{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}@{GITHUB_REPO_BRANCH}/assets"
        )

    def get_t2i_atri_font_mirror(
        self, environment: str | None = None, *, cdn_base_url: str | None = None
    ) -> str:
        """获取 ATRI 镜像，自定义地址优先于环境默认值。

        Args:
            environment: 本次资源环境；省略时采用第一优先级方案。
            cdn_base_url: 本轮已固定的资源地址，避免同环境的方案相互覆盖。

        Returns:
            显式指定的 ATRI 镜像或对应环境中的素材目录。
        """
        mirror = self.get_group("t2i_rendering").get("t2i_atri_font_mirror", "")
        if isinstance(mirror, str):
            mirror = mirror.strip().rstrip("/")
            if mirror and mirror != DEFAULT_ATRI_ASSETS_CDN_URL:
                return mirror
        return f"{self.get_template_assets_base_url(environment, cdn_base_url=cdn_base_url)}/ATRI"

    def get_llm_provider_id(self) -> str:
        """获取主 LLM Provider ID"""
        return self._get_scalar("llm", "llm_provider_id", "")

    def get_topic_provider_id(self) -> str:
        """获取话题分析专用 Provider ID"""
        return self._get_scalar("llm", "topic_provider_id", "")

    def get_user_title_provider_id(self) -> str:
        """获取用户称号分析专用 Provider ID"""
        return self._get_scalar("llm", "user_title_provider_id", "")

    def get_golden_quote_provider_id(self) -> str:
        """获取金句分析专用 Provider ID"""
        return self._get_scalar("llm", "golden_quote_provider_id", "")

    def get_quality_provider_id(self) -> str:
        """获取聊天质量分析专用 Provider ID"""
        return self._get_scalar("llm", "quality_provider_id", "")

    def get_drawing_prompt_provider_id(self) -> str:
        """获取画图提示词专用 Provider ID"""
        return self._get_scalar("llm", "drawing_prompt_provider_id", "")

    def get_keep_original_persona(self) -> bool:
        """获取是否继承会话原始人格设定"""
        return self._get_scalar("analysis_features", "keep_original_persona", False)

    def get_use_plugin_specific_persona(self) -> bool:
        """获取是否强制使用插件指定的人格设定"""
        return self._get_scalar(
            "analysis_features", "use_plugin_specific_persona", False
        )

    def get_plugin_specific_persona_id(self) -> str:
        """获取插件指定的全局人格 ID (通过 select_persona 接口选择)"""
        return self._get_scalar("analysis_features", "plugin_specific_persona_id", "")

    def get_bot_self_ids(self) -> list[str]:
        """获取机器人自身的 ID 列表 (兼容 bot_qq_ids)"""
        basic = self.get_group("basic")
        ids = basic.get("bot_self_ids", [])
        if not ids:
            ids = basic.get("bot_qq_ids", [])
        return (
            [str(item) for item in ids if isinstance(item, (str, int))]
            if is_object_list(ids)
            else []
        )

    def get_filter_bot_messages(self) -> bool:
        """获取是否过滤机器人自己的消息。"""
        return self._get_scalar("basic", "filter_bot_messages", True)

    def set_filter_bot_messages(self, enabled: bool):
        """设置是否过滤机器人自己的消息。"""
        self.ensure_group("basic")["filter_bot_messages"] = enabled
        self.save_config()

    def get_html_output_dir(self) -> str:
        """获取HTML输出目录"""

        default_path = StarTools.get_data_dir(PLUGIN_NAME) / "self_hosted_html_reports"
        val = self.get_group("html").get("html_output_dir")
        return val if isinstance(val, str) and val else str(default_path)

    def get_html_base_url(self) -> str:
        """获取HTML外链Base URL"""
        return self._get_scalar("html", "html_base_url", "")

    def get_html_only_url(self) -> bool:
        """获取是否仅输出外链而不发送文件本体"""
        return self._get_scalar("html", "html_only_url", False)

    def set_html_only_url(self, enabled: bool):
        """设置是否仅输出外链而不发送文件本体"""
        self.ensure_group("html")["html_only_url"] = enabled
        self.save_config()

    def get_html_filename_format(self) -> str:
        """获取HTML文件名格式"""
        return self._get_scalar(
            "html",
            "html_filename_format",
            "群聊分析报告_${group_id}_${date}_${ulid}.html",
        )

    def _analysis_prompt(self, group: str, style: str) -> str:
        """优先读取选定方案，方案缺失时保留当前已启用的正文。

        Args:
            group: 提示词分组键。
            style: 模块提示词键。

        Returns:
            可用的提示词正文，未配置时返回空串。
        """
        config = self._resource_value("prompts", group)
        if not is_string_mapping(config):
            return ""
        selected = self._profile_value(f"{style}_scheme", None)
        rows = config.get(f"{style}_schemes")
        if selected and is_object_list(rows):
            for row in rows:
                if is_string_mapping(row) and row.get("name") == selected:
                    if row.get("selected") is True:
                        break
                    text = row.get("text")
                    if isinstance(text, str) and text.strip():
                        return text
        current = config.get(style)
        return current if isinstance(current, str) else ""

    def get_topic_analysis_prompt(self, style: str = "topic_prompt") -> str:
        """获取话题分析提示词模板"""
        return self._analysis_prompt("topic_analysis_prompts", style)

    def get_user_title_analysis_prompt(self, style: str = "user_title_prompt") -> str:
        """获取用户称号分析提示词模板"""
        return self._analysis_prompt("user_title_analysis_prompts", style)

    def get_golden_quote_analysis_prompt(
        self, style: str = "golden_quote_v2_prompt"
    ) -> str:
        """获取金句分析提示词模板"""
        return self._analysis_prompt("golden_quote_analysis_prompts", style)

    def get_quality_analysis_prompt(self, style: str = "quality_v2_prompt") -> str:
        """获取聊天质量分析提示词模板"""
        return self._analysis_prompt("quality_analysis_prompts", style)

    def set_quality_analysis_prompt(self, prompt: str):
        """设置聊天质量分析提示词模板"""
        prompts = self.ensure_group("prompts")
        group = prompts.get("quality_analysis_prompts")
        if not is_string_mapping(group):
            group = {}
            prompts["quality_analysis_prompts"] = group
        group["quality_v2_prompt"] = prompt
        self.save_config()

    def _upgrade_config_item(
        self, group: str, key: str, setter_func: Callable[[str], None]
    ) -> bool:
        """升级指定配置项的值（委托 ConfigMigrator）。"""
        return self._migrator.upgrade_config_item(group, key, setter_func)

    def upgrade_prompt_templates(self) -> bool:
        """扫描并升级所有可配置的模板（委托 ConfigMigrator）。"""
        return self._migrator.upgrade_prompt_templates()

    def migrate_legacy_configs(self) -> bool:
        """升级旧版配置项的类型/结构（委托 ConfigMigrator）。"""
        return self._migrator.migrate_legacy_configs()

    def get_quality_summary_prompt(self, style: str = "quality_summary_prompt") -> str:
        """获取聊天质量汇总分析提示词模板"""
        return self._analysis_prompt("quality_analysis_prompts", style)

    def set_topic_analysis_prompt(self, prompt: str):
        """设置话题分析提示词模板"""
        prompts = self.ensure_group("prompts")
        group = prompts.get("topic_analysis_prompts")
        if not is_string_mapping(group):
            group = {}
            prompts["topic_analysis_prompts"] = group
        group["topic_prompt"] = prompt
        self.save_config()

    def set_quality_summary_prompt(self, prompt: str):
        """设置聊天质量汇总分析提示词模板"""
        prompts = self.ensure_group("prompts")
        group = prompts.get("quality_analysis_prompts")
        if not is_string_mapping(group):
            group = {}
            prompts["quality_analysis_prompts"] = group
        group["quality_summary_prompt"] = prompt
        self.save_config()

    def set_user_title_analysis_prompt(self, prompt: str):
        """设置用户称号分析提示词模板"""
        prompts = self.ensure_group("prompts")
        group = prompts.get("user_title_analysis_prompts")
        if not is_string_mapping(group):
            group = {}
            prompts["user_title_analysis_prompts"] = group
        group["user_title_prompt"] = prompt
        self.save_config()

    def set_golden_quote_analysis_prompt(self, prompt: str):
        """设置金句分析提示词模板"""
        prompts = self.ensure_group("prompts")
        group = prompts.get("golden_quote_analysis_prompts")
        if not is_string_mapping(group):
            group = {}
            prompts["golden_quote_analysis_prompts"] = group
        group["golden_quote_v2_prompt"] = prompt
        self.save_config()

    def set_comic_storyboard_prompt(self, prompt: str):
        """设置漫画场景分析提示词模板"""
        prompts = self.ensure_group("prompts")
        group = prompts.get("comic_analysis_prompts")
        if not is_string_mapping(group):
            group = {}
            prompts["comic_analysis_prompts"] = group
        group["comic_storyboard_prompt"] = prompt
        self.save_config()

    def set_output_format(self, format_types: str | list[str]):
        """设置输出格式"""
        if isinstance(format_types, str):
            format_types = [
                f.strip() for f in format_types.replace("，", ",").split(",")
            ]
        for f in format_types:
            if f not in ("image", "text", "html"):
                raise ValueError(f"无效格式: {f}。有效: image, text, html")

        self.ensure_group("basic")["output_format"] = format_types
        self.save_config()

    def set_group_list_mode(self, mode: str):
        """设置群组列表模式"""
        self.ensure_group("basic")["group_list_mode"] = mode
        self.save_config()

    def set_group_list(self, groups: list[str]):
        """设置群组列表"""
        self.ensure_group("basic")["group_list"] = groups
        self.save_config()

    def get_max_concurrent_tasks(self) -> int:
        """获取自动分析最大并发群数"""
        return self._get_scalar("performance", "max_concurrent_groups", 3)

    def get_llm_max_concurrent(self) -> int:
        """获取全局 LLM 最大并发请求数"""
        return self._get_scalar("performance", "max_concurrent_llm", 3)

    def get_t2i_max_concurrent(self) -> int:
        """获取全局图片渲染（T2I）最大并发数"""
        return self._get_scalar("performance", "max_concurrent_t2i", 1)

    def get_stagger_seconds(self) -> int:
        """获取多群分析任务启动时的交错间隔（秒）"""
        return self._get_scalar("performance", "stagger_seconds", 2)

    def set_max_concurrent_tasks(self, count: int):
        """设置自动分析最大并发数"""
        self.ensure_group("performance")["max_concurrent_groups"] = count
        self.save_config()

    def set_max_messages(self, count: int):
        """设置最大消息数量"""
        self.ensure_group("basic")["max_messages"] = count
        self.save_config()

    def set_local_history_max_messages(self, count: int) -> None:
        """设置本地群消息历史缓存保留上限。

        Args:
            count: 目标保留条数，约束在 10,000 至 100,000 条之间。
        """
        self.ensure_group("basic")["local_history_max_messages"] = max(
            10000, min(100000, int(count))
        )
        self.save_config()

    def set_analysis_days(self, days: int):
        """设置分析天数"""
        self.ensure_group("basic")["analysis_days"] = days
        self.save_config()

    def set_auto_analysis_time(self, time_val: str | list[str]):
        """设置自动分析时间点"""
        self.ensure_group("auto_analysis")["auto_analysis_time"] = time_val
        self.save_config()

    def is_auto_analysis_enabled(self) -> bool:
        """
        判断自动分析功能是否通过名单“按需开启”。
        inherit 模式会继承基础群权限的开启状态；其他模式沿用自身名单判断。
        """
        mode = self.get_scheduled_group_list_mode()
        if mode == "inherit":
            basic_mode = self.get_group_list_mode().lower()
            if basic_mode == "whitelist":
                return bool(self.get_group_list()) or any(
                    self._listed(sid, "basic") for sid in self.group_profiles or {}
                )
            return True

        lst = self.get_scheduled_group_list()
        return (
            mode == "whitelist"
            and (
                len(lst) > 0
                or any(
                    self._listed(sid, "auto_analysis")
                    for sid in self.group_profiles or {}
                )
            )
        ) or (mode == "blacklist")

    def get_scheduled_group_list_mode(self) -> str:
        """获取定时分析名单模式 (inherit/whitelist/blacklist)。"""
        mode = str(
            self.get_group("auto_analysis").get(
                "scheduled_group_list_mode", "whitelist"
            )
        ).lower()
        if mode not in ("inherit", "whitelist", "blacklist"):
            return "whitelist"
        return mode

    def set_scheduled_group_list_mode(self, mode: str):
        """设置定时分析名单模式"""
        self.ensure_group("auto_analysis")["scheduled_group_list_mode"] = mode
        self.save_config()

    def get_scheduled_group_list(self) -> list[str]:
        """获取定时分析目标群列表"""
        return self._get_string_list("auto_analysis", "scheduled_group_list", [])

    def set_scheduled_group_list(self, groups: list[str]):
        """设置定时分析目标群列表"""
        self.ensure_group("auto_analysis")["scheduled_group_list"] = groups
        self.save_config()

    def is_scheduled_group_allowed(self, group_umo_or_id: str) -> bool:
        """判断当前群是否允许参与定时分析。

        Args:
            group_umo_or_id: 要检查的完整 UMO 或纯群号。

        Returns:
            当前群是否同时通过基础群权限和定时分析名单。
        """
        if not self.is_group_allowed(group_umo_or_id):
            return False

        mode = self.get_scheduled_group_list_mode()
        if mode == "inherit":
            return True
        if self._listed(group_umo_or_id, "auto_analysis"):
            return mode == "whitelist"
        return self.is_group_in_filtered_list(
            group_umo_or_id, mode, self.get_scheduled_group_list()
        )

    def is_group_in_filtered_list(
        self, group_umo_or_id: str, mode: str, group_list: list[str]
    ) -> bool:
        """
        通用的名单判定逻辑。

        逻辑如下：
        - whitelist 模式：
            - 如果列表为空，则视为“此级别未开启”。
            - 如果不为空，仅在列表中的通过。
        - blacklist 模式：
            - 在列表中的不通过。
            - 如果列表为空，则全部通过。
        """
        group_list = [str(x).strip() for x in group_list]
        target = str(group_umo_or_id).strip()

        if mode == "whitelist":
            if not group_list:
                # 白名单为空：此级别不开启 (按需开启逻辑)
                return False
            return any(self._is_group_match(target, item) for item in group_list)
        # blacklist
        if not group_list:
            # 黑名单为空：全通过
            return True
        return not any(self._is_group_match(target, item) for item in group_list)

    def set_min_messages_threshold(self, threshold: int):
        """设置最小消息阈值"""
        self.ensure_group("basic")["min_messages_threshold"] = threshold
        self.save_config()

    def set_topic_analysis_enabled(self, enabled: bool):
        """设置是否启用话题分析"""
        self.ensure_group("analysis_features")["topic_analysis_enabled"] = enabled
        self.save_config()

    def set_user_title_analysis_enabled(self, enabled: bool):
        """设置是否启用用户称号分析"""
        self.ensure_group("analysis_features")["user_title_analysis_enabled"] = enabled
        self.save_config()

    def set_golden_quote_analysis_enabled(self, enabled: bool):
        """设置是否启用金句分析"""
        self.ensure_group("analysis_features")["golden_quote_analysis_enabled"] = (
            enabled
        )
        self.save_config()

    def set_chat_quality_analysis_enabled(self, enabled: bool):
        """设置是否启用聊天质量分析"""
        self.ensure_group("analysis_features")["chat_quality_analysis_enabled"] = (
            enabled
        )
        self.save_config()

    def set_max_topics(self, count: int):
        """设置最大话题数量"""
        self.ensure_group("analysis_features")["max_topics"] = count
        self.save_config()

    def set_max_user_titles(self, count: int):
        """设置最大用户称号数量"""
        self.ensure_group("analysis_features")["max_user_titles"] = count
        self.save_config()

    def set_max_golden_quotes(self, count: int):
        """设置最大金句数量"""
        self.ensure_group("analysis_features")["max_golden_quotes"] = count
        self.save_config()

    def set_html_filename_format(self, format_str: str):
        """设置HTML文件名格式"""
        self.ensure_group("html")["html_filename_format"] = format_str
        self.save_config()

    def get_report_template(self) -> str:
        """获取报告模板名称"""
        val = self.get_group("basic").get("report_template")
        if not val:
            val = cast("dict[str, object]", self.config).get("report_template")
        val = self._profile_value("report_template", val)
        return str(val).strip() if val else "HatsuneMiku"

    def select_report_template(self, formats: Sequence[str]) -> str:
        """为本次报告选择模板，并在当前任务中复用抽取结果。

        Args:
            formats: 本次报告需要支持的输出格式。

        Returns:
            显式指定的模板、随机选中的模板或配置中的固定模板。
        """
        trace = TraceContext.current()
        if trace:
            for key in ("override_template_name", "selected_report_template"):
                name = trace.metadata.get(key)
                if isinstance(name, str) and name.strip():
                    return name.strip()

        fixed = self.get_report_template()
        raw_pool = self._profile_value(
            "report_template_pool", self.get_group("basic").get("report_template_pool")
        )
        if not is_object_list(raw_pool) or not {"image", "html"}.intersection(formats):
            return fixed
        pool = {
            name.strip() for name in raw_pool if isinstance(name, str) and name.strip()
        }
        if not pool:
            return fixed

        from ..reporting.templates import HTMLTemplates

        try:
            compatible = [
                item["id"]
                for item in HTMLTemplates(self).get_available_templates(formats)
                if item["id"] in pool
            ]
        except OSError as exc:
            logger.warning("读取随机报告模板失败，将使用固定模板: %s", exc)
            compatible = []
        selected = random.choice(compatible) if compatible else fixed
        if trace:
            trace.metadata["selected_report_template"] = selected
        return selected

    def set_report_template(self, template_name: str):
        """设置报告模板名称"""
        self.ensure_group("basic")["report_template"] = template_name
        self.save_config()

    def get_enable_user_card(self) -> bool:
        """获取是否使用用户群名片"""
        return self._get_scalar("basic", "enable_user_card", False)

    def get_enable_analysis_reply(self) -> bool:
        """获取是否在群分析完成后发送文本回复"""
        return self._get_scalar("basic", "enable_analysis_reply", False)

    def set_enable_analysis_reply(self, enabled: bool):
        """设置是否在群分析完成后发送文本回复"""
        self.ensure_group("basic")["enable_analysis_reply"] = enabled
        self.save_config()

    def get_show_report_caption(self) -> bool:
        """获取是否发送 \"📊 每日群聊分析报告已生成\" 前缀文字。"""
        return self._get_scalar("basic", "show_report_caption", True)

    def set_show_report_caption(self, enabled: bool):
        """设置是否发送 \"📊 每日群聊分析报告已生成\" 前缀文字。"""
        self.ensure_group("basic")["show_report_caption"] = enabled
        self.save_config()

    def get_profile_display_mode(self) -> str:
        """获取人格标签展示模式。"""
        mode = str(
            self._profile_value(
                "profile_display_mode",
                self.get_group("basic").get("profile_display_mode", "mbti"),
            )
        ).lower()
        if mode not in {"mbti", "sbti", "acgti"}:
            return "mbti"
        return mode

    def get_profile_image_opacity(self) -> float:
        """获取人格背景图透明度。"""
        value = self._profile_value(
            "profile_image_opacity",
            self.get_group("basic").get("profile_image_opacity", 0.12),
        )
        try:
            if not isinstance(value, (str, int, float)):
                raise TypeError("配置值必须是数值")
            return max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return 0.12

    def get_profile_image_size_mode(self) -> str:
        """获取人格背景图尺寸模式。"""
        mode = str(
            self._profile_value(
                "profile_image_size_mode",
                self.get_group("basic").get("profile_image_size_mode", "contain"),
            )
        ).lower()
        if mode not in {"contain", "cover"}:
            return "contain"
        return mode

    def get_profile_mapping_config(self) -> str:
        """获取人格映射配置(JSON 文本)。"""
        return str(self.get_group("basic").get("profile_mapping_config", "")).strip()

    # ========== 群文件/群相册上传配置 ==========

    def get_enable_group_file_upload(self) -> bool:
        """获取是否启用群文件上传"""
        return self._get_scalar("qq_group_upload", "enable_group_file_upload", False)

    def get_group_file_folder(self) -> str:
        """获取群文件上传目录名，空字符串表示根目录"""
        return self._get_scalar("qq_group_upload", "group_file_folder", "")

    def get_enable_group_album_upload(self) -> bool:
        """获取是否启用群相册上传（仅 NapCat）"""
        return self._get_scalar("qq_group_upload", "enable_group_album_upload", False)

    def get_group_album_name(self) -> str:
        """获取目标群相册名称，空字符串表示默认相册"""
        return self._get_scalar("qq_group_upload", "group_album_name", "")

    def get_group_album_strict_mode(self) -> bool:
        """获取群相册上传严格模式开关。"""
        return bool(
            self._profile_value(
                "group_album_strict_mode",
                self.get_group("qq_group_upload").get("group_album_strict_mode", True),
            )
        )

    def set_group_album_strict_mode(self, enabled: bool):
        """设置群相册上传严格模式"""
        self.ensure_group("qq_group_upload")["group_album_strict_mode"] = enabled
        self.save_config()

    # ========== 增量分析配置 ==========

    def get_incremental_enabled(self) -> bool:
        """获取是否开启了增量分析（由名单状态决定）"""
        mode = self.get_incremental_group_list_mode()
        if mode == "inherit":
            return self.is_auto_analysis_enabled()

        lst = self.get_incremental_group_list()
        # 如果是白名单且不为空，或者是黑名单模式，则视为功能“开启”
        return (
            mode == "whitelist"
            and (
                len(lst) > 0
                or any(
                    self._listed(sid, "incremental")
                    for sid in self.group_profiles or {}
                )
            )
        ) or (mode == "blacklist")

    def get_incremental_group_list_mode(self) -> str:
        """获取增量分析名单模式 (inherit/whitelist/blacklist)。"""
        mode = str(
            self.get_group("incremental").get(
                "incremental_group_list_mode", "whitelist"
            )
        ).lower()
        if mode not in ("inherit", "whitelist", "blacklist"):
            return "whitelist"
        return mode

    def get_incremental_group_list(self) -> list[str]:
        """获取增量分析群列表"""
        return self._get_string_list("incremental", "incremental_group_list", [])

    def is_incremental_group_allowed(self, group_umo_or_id: str) -> bool:
        """判断当前群是否应使用增量分析。

        Args:
            group_umo_or_id: 要检查的完整 UMO 或纯群号。

        Returns:
            当前群是否通过基础、定时和增量三级名单。
        """
        if not self.is_scheduled_group_allowed(group_umo_or_id):
            return False

        return self.matches_incremental_list(group_umo_or_id)

    def matches_incremental_list(self, group_umo_or_id: str) -> bool:
        """在计划已判定自动参与后，按增量名单选择模式。"""
        mode = self.get_incremental_group_list_mode()
        if mode == "inherit":
            return True
        if self._listed(group_umo_or_id, "incremental"):
            return mode == "whitelist"
        return self.is_group_in_filtered_list(
            group_umo_or_id, mode, self.get_incremental_group_list()
        )

    def get_incremental_fallback_enabled(self) -> bool:
        """获取增量分析失败回退到全量分析的开关（默认启用）"""
        return self._get_scalar("incremental", "incremental_fallback_enabled", True)

    def get_incremental_report_immediately(self) -> bool:
        """获取是否启用增量分析立即发送报告（调试用）"""
        return self._get_scalar("incremental", "incremental_report_immediately", False)

    def set_incremental_report_immediately(self, enabled: bool):
        """设置增量分析是否立即发送报告"""
        self.ensure_group("incremental")["incremental_report_immediately"] = enabled
        self.save_config()

    def get_incremental_min_messages(self) -> int:
        """获取触发增量分析的最小消息数阈值"""
        value = self._get_number("incremental", "incremental_min_messages", 300)
        return max(1, int(value))

    def get_incremental_topics_per_batch(self) -> int:
        """获取单次增量分析提取的最大话题数"""
        return self._get_scalar("incremental", "incremental_topics_per_batch", 3)

    def get_incremental_quotes_per_batch(self) -> int:
        """获取单次增量分析提取的最大金句数"""
        return self._get_scalar("incremental", "incremental_quotes_per_batch", 3)

    # ========== 每日群漫画配置 ==========

    def get_enable_daily_comic(self) -> bool:
        """获取漫画功能总开关。"""
        return self._get_scalar("daily_comic", "enable_daily_comic", False)

    def get_enable_auto_daily_comic(self) -> bool:
        """获取是否在分析完成后自动生成漫画。"""
        return self._get_scalar("daily_comic", "enable_auto_daily_comic", True)

    def get_comic_group_list_mode(self) -> str:
        """获取漫画生成名单模式。

        Returns:
            规范化后的漫画名单模式。默认 inherit，表示继承基础群权限，
            避免同一批群需要在多个配置里重复填写。
        """
        mode = str(
            self.get_group("daily_comic").get("comic_group_list_mode", "inherit")
        ).lower()
        if mode not in ("inherit", "whitelist", "blacklist"):
            return "inherit"
        return mode

    def get_comic_group_list(self) -> list[str]:
        """获取漫画生成白/黑名单列表。

        Returns:
            配置的群 UMO 或纯群号列表。配置格式异常时按空列表处理。
        """
        return self._get_string_list("daily_comic", "comic_group_list", [])

    def is_comic_group_allowed(
        self, group_umo_or_id: str, inherit_allowed: bool | None = None
    ) -> bool:
        """判断当前群是否允许生成漫画。

        Args:
            group_umo_or_id: 要检查的完整 UMO 或纯群号。
            inherit_allowed: 上游入口已完成权限判断时传入其结果。自动报告
                漫画会传入 True，避免重复读取基础/定时/增量名单；手动漫画
                不传入时会按基础群权限实时判断。

        Returns:
            当前群是否允许生成漫画。
        """
        mode = self.get_comic_group_list_mode()
        if mode == "inherit":
            if inherit_allowed is not None:
                return bool(inherit_allowed)
            return self.is_group_allowed(group_umo_or_id)

        if self._listed(group_umo_or_id, "daily_comic"):
            return mode == "whitelist"
        return self.is_group_in_filtered_list(
            group_umo_or_id,
            mode,
            self.get_comic_group_list(),
        )

    def get_drawing_backend(self) -> str:
        """获取漫画绘图后端 (builtin/general_plugin/big_banana)。"""
        group = self.get_group("daily_comic")
        return str(group.get("drawing_backend", "builtin")).strip() or "builtin"

    def get_drawing_general_model(self) -> str:
        """读取漫画专用的通用生图模型。

        Returns:
            去除首尾空白的供应商/模型标识，空字符串表示沿用默认模型。
        """
        model = self.get_group("daily_comic").get("drawing_general_model")
        return model.strip() if isinstance(model, str) else ""

    def get_drawing_general_aspect_ratio(self) -> str:
        """读取通用生图后端的漫画宽高比。

        Returns:
            合法的宽高比（16:9 或 9:16），未配置或非法时回退默认 16:9。
        """
        raw = self.get_group("daily_comic").get("drawing_general_aspect_ratio")
        ratio = raw.strip() if isinstance(raw, str) else ""
        return ratio if ratio in {"16:9", "9:16"} else "16:9"

    def get_drawing_general_resolution(self) -> str:
        """读取通用生图后端的漫画分辨率。

        Returns:
            合法的分辨率档位（1K / 1.5K / 2K / 4K）；未配置、为 auto 或非法时返回空字符串，
            表示提交任务时省略 resolution 参数以跟随通用生图全局默认设置。
        """
        raw = self.get_group("daily_comic").get("drawing_general_resolution")
        resolution = raw.strip() if isinstance(raw, str) else ""
        return resolution if resolution in {"1K", "1.5K", "2K", "4K"} else ""

    def get_drawing_external_fallback(self) -> bool:
        """外部绘图后端失败时是否回退内置后端。"""
        return bool(
            self.get_group("daily_comic").get("drawing_external_fallback", True)
        )

    def get_drawing_provider_configs(self) -> list[dict[str, object]]:
        """获取按优先级排序的已启用绘图供应商候选。

        空条目或格式错误的条目会被忽略。绘图供应商配置表是唯一的连接配置
        来源；没有有效候选时，调用方会返回明确的未配置错误。

        Returns:
            已启用供应商的配置字典列表。
        """
        providers = self.get_group("daily_comic").get("drawing_provider_overrides", [])
        if not is_object_list(providers):
            return []

        template_protocols = {
            "google": "google",
            "openai": "chat",
            "zai": "chat",
            "grok2api": "grok",
            "agnes_ai": "agnes_ai",
            "agnes_ai_china": "agnes_ai",
            "xai": "xai",
            "minimax": "minimax",
            "stepfun": "stepfun",
            "openai_images": "images",
            "doubao": "doubao",
            "sensenova": "sensenova",
            "dashscope": "dashscope",
        }
        valid_protocols = {"images", "chat", "grok", "gemini", *template_protocols}
        candidates: list[tuple[int, int, dict[str, object]]] = []
        for index, provider in enumerate(providers):
            if not is_string_mapping(provider) or not provider.get("enable", True):
                continue
            template_key = str(provider.get("__template_key", "")).strip().lower()
            name_val = str(provider.get("name", "")).strip().lower()
            endpoint_mode = str(provider.get("endpoint_mode", "")).strip().lower()
            api_url_val = str(provider.get("api_url", "")).strip().lower()
            model_val = str(provider.get("model", "")).strip().lower()

            inferred_key = template_key or name_val or endpoint_mode
            if inferred_key not in template_protocols:
                if (
                    "dashscope" in api_url_val
                    or "aliyuncs.com" in api_url_val
                    or "qwen" in model_val
                    or "wan" in model_val
                ):
                    inferred_key = "dashscope"
                elif (
                    "generativelanguage.googleapis.com" in api_url_val
                    or "gemini" in model_val
                ):
                    inferred_key = "google"
                elif "sensenova" in api_url_val or "sensechat" in model_val:
                    inferred_key = "sensenova"
                elif "x.ai" in api_url_val or "grok" in model_val:
                    inferred_key = "xai"
                elif "minimax" in api_url_val or "image-01" in model_val:
                    inferred_key = "minimax"
                elif "stepfun" in api_url_val or "step-" in model_val:
                    inferred_key = "stepfun"
                elif "doubao" in api_url_val or "volces.com" in api_url_val:
                    inferred_key = "doubao"
                elif "api_protocol" in provider:
                    inferred_key = str(provider["api_protocol"]).strip().lower()

            protocol = template_protocols.get(
                inferred_key, str(provider.get("api_protocol", "images")).strip()
            )
            api_key = str(provider.get("api_key", "")).strip()
            if protocol not in valid_protocols or not api_key:
                logger.warning("跳过索引 %s 处无效的漫画绘图供应商配置", index)
                continue
            candidate = provider.copy()
            candidate["api_protocol"] = protocol
            candidate["__template_key"] = inferred_key or template_key or "images"
            candidate["api_key"] = api_key
            candidate["_index"] = index
            try:
                raw_priority = provider.get("priority", 0)
                if not isinstance(raw_priority, (str, int, float)):
                    raise TypeError("供应商优先级必须是数值")
                priority = int(raw_priority)
            except (TypeError, ValueError):
                priority = 0
            candidate["_priority"] = priority
            candidates.append((priority, index, candidate))

        return [
            item[2] for item in sorted(candidates, key=lambda item: (-item[0], item[1]))
        ]

    def get_drawing_output_exception_retries(self) -> int:
        return int(
            self._get_number("daily_comic", "drawing_output_exception_retries", 3)
        )

    def get_drawing_output_exception_retry_keywords(self) -> list[str]:
        group = self.get_group("daily_comic")
        keywords = group.get("drawing_output_exception_retry_keywords", [])
        if not is_object_list(keywords):
            keywords = []
        return [str(k) for k in keywords if str(k).strip()]

    def get_drawing_retry_delay(self) -> int:
        return int(self._get_number("daily_comic", "drawing_retry_delay", 2))

    def get_drawing_network_retries(self) -> int:
        return int(self._get_number("daily_comic", "drawing_network_retries", 2))

    def get_drawing_download_proxy(self) -> str:
        group = self.get_group("daily_comic")
        return str(group.get("drawing_download_proxy", "")).strip()

    def get_drawing_proxy(self) -> str:
        """获取漫画生图 API 的全局代理地址。"""
        return str(self.get_group("daily_comic").get("drawing_proxy", "")).strip()

    def get_enable_comic_album_upload(self) -> bool:
        group = self.get_group("qq_group_upload")
        return bool(
            self._profile_value(
                "enable_comic_album_upload",
                group.get("enable_comic_album_upload", False),
            )
        )

    def get_comic_album_name(self) -> str:
        return str(
            self._profile_value(
                "comic_album_name",
                self.get_group("qq_group_upload").get(
                    "comic_album_name", "daily_analysis"
                ),
            )
        ).strip()

    def get_drawing_reference_image(self) -> str:
        """获取当前选中的漫画参考图相对路径。

        Returns:
            当前角色方案最后添加的参考图；未配置角色方案时兼容旧版字段。
        """
        character = self.get_selected_comic_character()
        reference_images = character.get("reference_images", []) if character else []
        if isinstance(reference_images, str):
            reference_images = [reference_images]
        for reference_image in reversed(reference_images):
            if reference_image.strip():
                return reference_image.strip()
        return ""

    def get_drawing_reference_images(
        self, character: ComicCharacterConfig | None = None, *, select: bool = True
    ) -> list[str]:
        """获取当前漫画角色的全部有效参考图。

        Args:
            character: 本次已经选定的角色。
            select: 未传角色时是否重新选择。

        Returns:
            按配置顺序排列的参考图相对路径。
        """
        if character is None and select:
            character = self.get_selected_comic_character()
        reference_images = character.get("reference_images", []) if character else []
        if isinstance(reference_images, str):
            reference_images = [reference_images]
        return [
            reference_image.strip()
            for reference_image in reference_images
            if reference_image.strip()
        ]

    def get_selected_comic_character(self) -> ComicCharacterConfig | None:
        """获取本次漫画应使用的角色方案。

        开启随机后，同一运行环境自然日内固定选择同一个已启用方案；关闭时始终使用
        第一个已启用方案。角色列表为空时返回 None，调用方将回退到既有文生图行为。

        Returns:
            角色方案配置；没有可用方案时返回 None。
        """
        characters = self._resource_value("daily_comic", "comic_characters")
        enabled_characters: list[ComicCharacterConfig] = []
        for raw_character in characters if is_object_list(characters) else []:
            if not is_string_mapping(raw_character) or not raw_character.get(
                "enable", True
            ):
                continue
            character: ComicCharacterConfig = {}
            for key in ("__template_key", "name", "persona_id", "storyboard_prompt"):
                if key in raw_character:
                    character[key] = str(raw_character[key])
            if "enable" in raw_character:
                character["enable"] = bool(raw_character["enable"])
            references = raw_character.get("reference_images")
            if isinstance(references, str):
                character["reference_images"] = references
            elif is_object_list(references):
                character["reference_images"] = [
                    item for item in references if isinstance(item, str)
                ]
            enabled_characters.append(character)
        preferred = self._profile_value("comic_character_name", None)
        if preferred:
            for character in enabled_characters:
                if character.get("name") == preferred:
                    return character
            logger.warning("配置组指定的漫画角色不可用，沿用已启用的角色方案")
        if not enabled_characters:
            return None

        if not self._profile_value(
            "random_daily_comic_character",
            self.get_group("daily_comic").get("random_daily_comic_character", False),
        ):
            return enabled_characters[0]

        timezone_name = os.environ.get("TZ", "").strip()
        if timezone_name:
            try:
                current_time = datetime.now(ZoneInfo(timezone_name))
            except ZoneInfoNotFoundError:
                logger.warning(
                    f"环境变量 TZ={timezone_name!r} 不是有效 IANA 时区，"
                    "每日漫画角色将使用系统本地时区。"
                )
                current_time = datetime.now().astimezone()
        else:
            current_time = datetime.now().astimezone()
        today = current_time.date().isoformat()
        state_path = self._get_comic_character_state_path()
        state = self._read_comic_character_state(state_path)
        if state.get("date") == today:
            for character in enabled_characters:
                if state.get("selected_character") == character:
                    return character

        selected_character = random.choice(enabled_characters)
        self._save_comic_character_state(
            state_path,
            {"date": today, "selected_character": selected_character},
        )
        character_name = str(selected_character.get("name", "")).strip() or "未命名方案"
        logger.info(f"今日漫画角色已随机选择: {character_name}")
        return selected_character

    def get_comic_character_persona_id(
        self, character: ComicCharacterConfig | None
    ) -> str:
        """获取角色方案绑定的漫画专用人格 ID。

        Args:
            character: 当前选中的角色方案。

        Returns:
            人格 ID；未配置时为空字符串。
        """
        if character is None:
            return ""
        return str(character.get("persona_id", "")).strip()

    def get_comic_character_storyboard_prompt(
        self,
        character: ComicCharacterConfig | None,
        session: GroupSession | None = None,
    ) -> str:
        """读取旧角色正文，或为本次任务选择并预留风格。

        Args:
            character: 本次已选定的漫画角色。
            session: 真实的平台实例与群号，群级轮换使用。

        Returns:
            本次漫画分镜使用的完整提示词。
        """
        from ...shared.comic_presets import (
            COMIC_PRESETS,
            DEFAULT_COMIC_STORYBOARD_PROMPT,
        )
        from .comic_style_rotation import ComicStyle, reserve_comic_style

        preferred = self._profile_value("comic_style_name", None)
        if character is not None and not preferred:
            prompt = str(character.get("storyboard_prompt", "")).strip()
            if prompt:
                return prompt
        config = self.get_group("daily_comic")
        raw = self._resource_value("daily_comic", "comic_styles")
        if raw is None:
            return self.get_comic_storyboard_prompt() or DEFAULT_COMIC_STORYBOARD_PROMPT

        styles: list[ComicStyle] = []
        for row in raw if is_object_list(raw) else []:
            if not is_string_mapping(row) or row.get("enable", True) is not True:
                continue
            preset_id, name, override = (
                row.get("preset_id"),
                row.get("name"),
                row.get("prompt_override"),
            )
            if not isinstance(preset_id, str):
                continue
            name = name.strip() if isinstance(name, str) else ""
            prompt = override.strip() if isinstance(override, str) else ""
            if preset := COMIC_PRESETS.get(preset_id):
                name = name or preset.name
                prompt = prompt or preset.prompt
            elif preset_id != "custom" or not (name and prompt):
                continue
            if preferred and preferred in (preset_id, name):
                return prompt
            styles.append(ComicStyle(preset_id, name, prompt))
        if not styles:
            return DEFAULT_COMIC_STORYBOARD_PROMPT

        if preferred:
            logger.warning("配置组指定的画风不可用，沿用当前漫画画风方案")
        mode = self._profile_value(
            "comic_style_mode", config.get("comic_style_mode", "fixed")
        )
        scope = self._profile_value(
            "comic_style_scope", config.get("comic_style_scope", "global")
        )
        if (
            len(styles) == 1
            or not isinstance(mode, str)
            or mode
            not in (
                "sequential",
                "daily_sequential",
                "random",
                "daily_random",
                "shuffle",
            )
        ):
            return styles[0].prompt
        if scope == "group" and session is None:
            logger.warning("漫画风格缺少真实群会话，本次使用首个风格方案")
            return styles[0].prompt
        timezone_name = os.environ.get("TZ", "").strip()
        try:
            timezone = ZoneInfo(timezone_name) if timezone_name else None
        except (ZoneInfoNotFoundError, ValueError):
            timezone = None
        try:
            return reserve_comic_style(
                StarTools.get_data_dir(PLUGIN_NAME) / "comic_style_rotation.json",
                tuple(styles),
                mode,
                session if scope == "group" else None,
                datetime.now(timezone).date(),
            ).prompt
        except (OSError, ValueError):
            logger.warning(
                "读取或保存漫画风格进度失败，本次使用首个风格方案", exc_info=True
            )
            return styles[0].prompt

    @staticmethod
    def _get_comic_character_state_path() -> Path:
        """获取每日随机角色状态文件路径。"""
        return StarTools.get_data_dir(PLUGIN_NAME) / "comic_character_daily_state.json"

    @staticmethod
    def _read_comic_character_state(state_path: Path) -> dict[str, object]:
        """读取每日随机角色状态。

        Args:
            state_path: 状态文件路径。

        Returns:
            可用状态字典；文件不存在或无效时返回空字典。
        """
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            return state if is_string_mapping(state) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _save_comic_character_state(state_path: Path, state: dict[str, object]) -> None:
        """原子写入每日随机角色状态。

        Args:
            state_path: 状态文件路径。
            state: 待保存状态。
        """
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = state_path.with_suffix(".tmp")
            temporary_path.write_text(
                json.dumps(state, ensure_ascii=False), encoding="utf-8"
            )
            temporary_path.replace(state_path)
        except OSError as exc:
            logger.warning(f"保存每日漫画角色选择失败: {exc}")

    def get_comic_storyboard_prompt(
        self, style: str = "comic_storyboard_prompt"
    ) -> str:
        """获取分镜生成提示词模板"""
        prompts_config = self._resource_value("prompts", "comic_analysis_prompts")
        prompt = (
            prompts_config.get(style, "") if is_string_mapping(prompts_config) else ""
        )
        return prompt if isinstance(prompt, str) else ""

    # ==================== 数据清理与维护配置 ====================

    @staticmethod
    def _clamp_int(value: object, *, default: int, minimum: int, maximum: int) -> int:
        """安全解析整型配置项并限制在允许范围内。"""
        if isinstance(value, bool):
            return default
        if isinstance(value, (int, float)):
            return max(minimum, min(maximum, int(value)))
        if isinstance(value, str):
            try:
                return max(minimum, min(maximum, int(value.strip())))
            except ValueError:
                return default
        return default

    def get_storage_auto_cleanup_enabled(self) -> bool:
        """是否启用定时数据清理。"""
        group = self.get_group("storage_maintenance")
        raw = group.get("auto_cleanup_enabled", True)
        return raw if isinstance(raw, bool) else bool(raw)

    def get_storage_cleanup_time(self) -> str:
        """获取每日定时数据清理时间（HH:MM）。"""
        group = self.get_group("storage_maintenance")
        raw = str(group.get("cleanup_time", "04:00") or "04:00")
        normalized = raw.replace("：", ":").strip()
        parts = normalized.split(":")
        if len(parts) == 2 and all(part.isdigit() for part in parts):
            hour, minute = int(parts[0]), int(parts[1])
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return f"{hour:02d}:{minute:02d}"
        return "04:00"

    def get_trace_retention_days(self) -> int:
        """获取链路记录与重跑中间快照保留天数（至少 7 天）。"""
        group = self.get_group("storage_maintenance")
        return self._clamp_int(
            group.get("trace_retention_days", 14),
            default=14,
            minimum=7,
            maximum=365,
        )

    def get_trace_max_count(self) -> int:
        """获取链路记录最大保留条数。"""
        group = self.get_group("storage_maintenance")
        return self._clamp_int(
            group.get("trace_max_count", 5000),
            default=5000,
            minimum=100,
            maximum=50000,
        )

    def get_slim_trace_payloads_enabled(self) -> bool:
        """是否启用历史链路提示词正文瘦身。"""
        group = self.get_group("storage_maintenance")
        raw = group.get("slim_trace_payloads_enabled", True)
        return raw if isinstance(raw, bool) else bool(raw)

    def get_slim_trace_payloads_after_days(self) -> int:
        """获取历史链路提示词正文保留天数（至少 7 天）。"""
        group = self.get_group("storage_maintenance")
        return self._clamp_int(
            group.get("slim_trace_payloads_after_days", 7),
            default=7,
            minimum=7,
            maximum=365,
        )

    def get_clean_llm_analysis_checkpoints(self) -> bool:
        """是否自动清理历史 LLM 分析结果快照（默认关闭）。"""
        group = self.get_group("storage_maintenance")
        raw = group.get("clean_llm_analysis_checkpoints", False)
        return raw if isinstance(raw, bool) else bool(raw)

    def get_llm_analysis_retention_days(self) -> int:
        """获取 LLM 分析结果快照保留天数（默认 30 天）。"""
        group = self.get_group("storage_maintenance")
        return self._clamp_int(
            group.get("llm_analysis_retention_days", 30),
            default=30,
            minimum=7,
            maximum=365,
        )

    def get_storage_auto_vacuum_enabled(self) -> bool:
        """是否在清理后自动回收 SQLite 物理磁盘空间。"""
        group = self.get_group("storage_maintenance")
        raw = group.get("auto_vacuum_enabled", True)
        return raw if isinstance(raw, bool) else bool(raw)

    def get_trace_checkpoint_ttl_seconds(self) -> int:
        """获取重跑中间快照（CLEAN_MESSAGES / 增量批次）的保存 TTL（秒）。"""
        return self.get_trace_retention_days() * 86400

    def get_llm_analysis_checkpoint_ttl_seconds(self) -> int:
        """获取 LLM 分析结果快照的保存 TTL（秒）。

        未开启清理时给予 10 年超长保留期，避免查询阶段因过期被隐藏；
        开启清理后按配置的保留天数（默认 30 天）计算。
        """
        if not self.get_clean_llm_analysis_checkpoints():
            return 86400 * 3650
        return self.get_llm_analysis_retention_days() * 86400

    def get_storage_maintenance_policy(self) -> StorageMaintenancePolicy:
        """读取当前生效的数据清理与维护完整策略。"""
        return {
            "auto_cleanup_enabled": self.get_storage_auto_cleanup_enabled(),
            "cleanup_time": self.get_storage_cleanup_time(),
            "trace_retention_days": self.get_trace_retention_days(),
            "trace_max_count": self.get_trace_max_count(),
            "slim_trace_payloads_enabled": self.get_slim_trace_payloads_enabled(),
            "slim_trace_payloads_after_days": self.get_slim_trace_payloads_after_days(),
            "clean_llm_analysis_checkpoints": self.get_clean_llm_analysis_checkpoints(),
            "llm_analysis_retention_days": self.get_llm_analysis_retention_days(),
            "auto_vacuum_enabled": self.get_storage_auto_vacuum_enabled(),
        }

    def save_config(self) -> bool:
        """保存配置到 AstrBot，再刷新运行时选项和升级备份。

        Returns:
            配置已写入后，后续刷新全部成功时返回 True。

        Raises:
            Exception: AstrBot 保存配置时发生的原始异常。
        """
        strategies = self.get_group("t2i_rendering").get("t2i_rendering_strategies")
        previous_order = None
        if is_object_list(strategies):
            try:
                parse_rendering_strategies(strategies)
            except ValueError:
                # 其他设置仍可保存；无效方案保持原样，交给配置页修正。
                pass
            else:
                # 解析器已校验优先级；只重排原始条目，保留未知扩展字段。
                ordered = sorted(
                    strategies,
                    key=lambda item: parse_rendering_strategies([item])[0]["priority"],
                )
                previous_order = strategies[:]
                strategies[:] = ordered
        try:
            cast("ConfigWriter", self.config).save_config()
        except Exception as e:
            if previous_order is not None and is_object_list(strategies):
                strategies[:] = previous_order
            logger.error(f"保存配置失败: {e}")
            raise

        refreshed = True
        try:
            self.refresh_rendering_schema_options()
        except Exception:
            refreshed = False
            logger.warning("配置已保存，但配置选项刷新失败。", exc_info=True)
        if self._upgrade_tracking_active:
            try:
                if self._migrator.protect_upgrade_data() is None:
                    refreshed = False
            except Exception:
                refreshed = False
                logger.warning("配置已保存，但升级备份刷新失败。", exc_info=True)
        logger.info("配置已保存")
        return refreshed

    def reload_config(self):
        """重新加载配置"""
        try:
            logger.info("重新加载配置...")
            logger.info("配置重载完成")
        except Exception as e:
            logger.error(f"重新加载配置失败: {e}")
