"""
Bot实例管理模块 - 基础设施层
统一管理bot实例的获取、设置和使用
"""

from __future__ import annotations

import fnmatch
from collections import OrderedDict
from typing import TYPE_CHECKING, TypeGuard

from ...shared.constants import PLUGIN_NAME
from ...shared.type_guards import (
    is_object_collection,
    is_object_list,
    is_string_key_mapping,
    is_string_mapping,
)
from ...utils.logger import logger
from . import PlatformAdapter, PlatformAdapterFactory

if TYPE_CHECKING:
    from collections.abc import Sequence

    from astrbot.api.event import AstrMessageEvent
    from astrbot.api.star import Context
    from astrbot.core.astrbot_config_mgr import AstrBotConfigManager
    from astrbot.core.platform.manager import PlatformManager

    from ...entrypoints.plugin_host import PluginHostProtocol
    from ..config.config_manager import ConfigManager
    from .adapters.lark_adapter import AvatarDownloads


class BotManager:
    """
    Bot实例管理器 - 统一管理所有bot相关操作

    与 DDD 架构集成，为每个 bot 实例创建对应的 PlatformAdapter，
    实现跨平台支持。
    """

    MAX_AUTH_LOG_CACHE_SIZE: int = 512

    config_manager: ConfigManager
    _bot_instances: dict[str, object]
    _adapters: dict[str, PlatformAdapter[object]]
    _platforms: dict[str, object]
    _context: Context | None
    _is_initialized: bool
    _default_platform: str
    _plugin_instance: PluginHostProtocol | None
    _auth_log_cache: OrderedDict[str, tuple[bool, str]]

    def __init__(self, config_manager: ConfigManager) -> None:
        self._avatar_downloads: AvatarDownloads | None = None
        self.config_manager = config_manager
        self._bot_instances: dict[str, object] = {}  # {platform_id: bot_instance}
        self._adapters: dict[
            str, PlatformAdapter[object]
        ] = {}  # {platform_id: PlatformAdapter} - DDD 集成
        self._platforms: dict[str, object] = {}  # 存储平台对象以访问配置
        # 配置中的补充 ID 可跨实例使用，自动探测的身份只归属于其来源实例。
        self._configured_self_ids: list[str] = []
        self._instance_self_ids: dict[str, list[str]] = {}
        self._context = None
        self._is_initialized = False
        self._default_platform = (
            "default"  # AstrBot 初始未命名平台时的缺省标识占位符（非业务默认）
        )
        self._plugin_instance: PluginHostProtocol | None = (
            None  # 插件实例引用，用于适配器回调
        )
        self._auth_log_cache = (
            OrderedDict()
        )  # {cache_key: (enabled, rule)} 生命周期去重日志缓存 (FIFO 淘汰防膨胀)

    async def close(self) -> None:
        """插件卸载时关闭所有飞书实例共用的头像下载连接。"""
        if self._avatar_downloads:
            await self._avatar_downloads.close()

    def set_context(self, context: Context | None) -> None:
        """设置AstrBot上下文，并传递给所有支持的适配器"""
        self._context = context

        # 将 context 传递给所有支持 set_context 的适配器
        for adapter in self._adapters.values():
            if hasattr(adapter, "set_context"):
                adapter.set_context(context)

    def set_plugin_instance(self, plugin_instance: PluginHostProtocol | None) -> None:
        """设置插件实例引用"""
        self._plugin_instance = plugin_instance

    @property
    def plugin_instance(self) -> PluginHostProtocol | None:
        """当前绑定的插件实例。

        适配器创建时会把它注入 config（见 set_bot_instance），供群注册表等
        需要回查插件状态的能力使用；调度器等外部构造适配器时也应传入同一个实例。
        """
        return self._plugin_instance

    def set_bot_instance(
        self,
        bot_instance: object,
        platform_id: str | None = None,
        platform_name: str | None = None,
        *,
        event_self_id: str | None = None,
    ) -> None:
        """保存当前接入的机器人和身份，并按需创建适配器。

        Args:
            bot_instance: 当前机器人客户端。
            platform_id: 接入实例 ID。
            platform_name: 适配器类型。
            event_self_id: 宿主事件提供的机器人身份。
        """
        if not platform_id:
            platform_id = self._get_platform_id_from_instance(bot_instance)

        if bot_instance and platform_id:
            if platform_name is None:
                platform_name = self.detect_platform_name(bot_instance)

            if platform_name == "lark":
                if PlatformAdapterFactory.get_adapter_class(platform_name) is None:
                    return
                from .adapters.lark_adapter import AvatarDownloads, lark_app_id

                client_id = lark_app_id(bot_instance)
                # 旧版飞书宿主会按显示名猜测事件身份。用当前客户端的应用 ID 识别自身。
                open_id = getattr(self._platforms.get(platform_id), "bot_open_id", None)
                event_self_id = (
                    open_id
                    if isinstance(open_id, str) and open_id.startswith("ou_")
                    else None
                )
                if self._avatar_downloads is None:
                    self._avatar_downloads = AvatarDownloads()
            else:
                client_id = self._extract_bot_self_id(bot_instance)

            same_client = self._bot_instances.get(platform_id) is bot_instance
            if not same_client:
                self._instance_self_ids[platform_id] = []
                self._adapters.pop(platform_id, None)
            own_ids = self._instance_self_ids.setdefault(platform_id, [])
            for identity in (client_id, event_self_id):
                if identity and identity not in own_ids:
                    own_ids.append(identity)
            if same_client and platform_id in self._adapters:
                # 同一客户端保留原适配器及其缓存，只同步新增的本机身份。
                adapter_ids = self._adapters[platform_id].bot_self_ids
                adapter_ids.extend(uid for uid in own_ids if uid not in adapter_ids)
                return

            effective_ids = list(dict.fromkeys([*own_ids, *self._configured_self_ids]))

            self._bot_instances[platform_id] = bot_instance
            if platform_name and PlatformAdapterFactory.is_supported(platform_name):
                adapter_config: dict[str, object] = {
                    "bot_self_ids": effective_ids,
                    "platform_id": str(platform_id),
                    "filter_bot_messages": self.config_manager.get_filter_bot_messages(),
                    "plugin_instance": self._plugin_instance,
                }
                platform_instance = self._platforms.get(str(platform_id))
                platform_config = getattr(platform_instance, "config", None)
                if is_string_key_mapping(platform_config):
                    adapter_config["appid"] = platform_config.get("appid", "")
                if platform_name == "lark":
                    adapter_config.update(
                        avatar_downloads=self._avatar_downloads,
                        bot_open_id=event_self_id,
                    )
                adapter = PlatformAdapterFactory.create(
                    platform_name, bot_instance, adapter_config
                )
                if adapter:
                    adapter.bot_self_ids = effective_ids
                    # 如果有 context，传递给适配器
                    if self._context is not None:
                        adapter.set_context(self._context)
                    self._adapters[platform_id] = adapter
                    logger.debug(
                        f"已为 {platform_id} ({platform_name}) 创建 PlatformAdapter"
                    )

    @property
    def _bot_self_ids(self) -> list[str]:
        """汇总已知身份，供状态页和未指定平台的查询使用。"""
        detected = (uid for ids in self._instance_self_ids.values() for uid in ids)
        return list(dict.fromkeys([*self._configured_self_ids, *detected]))

    def set_bot_self_ids(
        self, bot_self_ids: Sequence[str | int] | str | int | None
    ) -> None:
        """更新配置提供的补充机器人身份，并同步至现有适配器。

        Args:
            bot_self_ids: 单个 ID、ID 列表或不提供新值时的 None。
        """
        if not isinstance(bot_self_ids, (str, int)) and bot_self_ids is not None:
            self._configured_self_ids = [str(uid) for uid in bot_self_ids if uid]
        elif bot_self_ids:
            self._configured_self_ids = [str(bot_self_ids)]

        # 同步更新所有现有适配器的 ID 列表
        for platform_id, adapter in self._adapters.items():
            own_ids = self._instance_self_ids.get(platform_id, [])
            adapter.bot_self_ids = list(
                dict.fromkeys([*own_ids, *self._configured_self_ids])
            )

    def get_bot_instance(self, platform_id: str | None = None) -> object | None:
        """获取指定平台的bot实例，如果不指定则返回第一个可用的实例"""
        if platform_id:
            # 如果指定了平台ID，尝试获取
            instance = self._bot_instances.get(platform_id)
            if not instance and platform_id in self._platforms:
                self._refresh_from_stored_platforms()
                instance = self._bot_instances.get(platform_id)
            return instance

        # 没有指定平台ID
        if not self._bot_instances and self._platforms:
            self._refresh_from_stored_platforms()

        if self._bot_instances:
            # 如果只有一个实例，直接返回
            if len(self._bot_instances) == 1:
                return next(iter(self._bot_instances.values()))

            # 如果有多个实例，必须指定 platform_id
            logger.error(
                f"存在多个Bot实例 {list(self._bot_instances.keys())} 但未指定 platform_id，"
                "无法确定使用哪个实例。请明确指定 platform_id。"
            )
            return None

        # 没有任何平台可用
        logger.error("没有任何可用的bot实例")
        return None

    @staticmethod
    def _platform_client(
        platform: object, platform_name: str | None, *, event_client: object = None
    ) -> object | None:
        """从宿主平台获取群 API 客户端。

        Args:
            platform: AstrBot 平台实例。
            platform_name: 平台适配器类型。
            event_client: 手动命令上可用的飞书客户端。

        Returns:
            平台用于读写群消息的客户端，未初始化时返回 None。
        """
        if platform_name == "lark":
            # 由工厂处理可选依赖加载失败，扫描可以继续发现其他平台。
            if PlatformAdapterFactory.get_adapter_class(platform_name) is None:
                return None
            from .adapters.lark_adapter import lark_client

            return lark_client(platform, event_client)
        # 兼容未实现 get_client() 或尚未通过它暴露客户端的宿主适配器。
        get_client = getattr(platform, "get_client", None)
        client = get_client() if callable(get_client) else None
        return (
            client
            or getattr(platform, "bot", None)
            or getattr(platform, "client", None)
        )

    def _refresh_from_stored_platforms(self):
        """尝试从已存储的平台对象中刷新 bot 实例 (Lazy Load)"""
        for platform_id, platform in self._platforms.items():
            platform_name = None
            metadata_obj = getattr(platform, "metadata", None)
            if metadata_obj is not None:
                # 优先使用 type
                if is_string_key_mapping(metadata_obj):
                    platform_name = metadata_obj.get("type") or metadata_obj.get("name")
                else:
                    type_val = getattr(metadata_obj, "type", None)
                    if isinstance(type_val, str):
                        platform_name = type_val
                    else:
                        name_val = getattr(metadata_obj, "name", None)
                        if isinstance(name_val, str):
                            platform_name = name_val

            # 兼容不同版本的元数据获取
            if not platform_name:
                meta = getattr(platform, "meta", None)
                if callable(meta):
                    try:
                        metadata = meta()
                        platform_name = getattr(metadata, "name", None)
                    except Exception:
                        pass

            bot_client = self._platform_client(
                platform, platform_name if isinstance(platform_name, str) else None
            )
            if bot_client:
                if (
                    bot_client is self._bot_instances.get(platform_id)
                    and platform_id in self._adapters
                ):
                    continue
                # 仅当未从元数据获取到平台名称时，尝试从 bot 实例后备检测
                if not platform_name and bot_client:
                    detected = self.detect_platform_name(bot_client)
                    if detected:
                        platform_name = detected

                self.set_bot_instance(
                    bot_client,
                    platform_id,
                    str(platform_name) if platform_name is not None else None,
                )
                logger.info(f"已刷新/发现平台 {platform_id} 的 bot 实例 (变动或懒加载)")

    def get_all_bot_instances(self) -> dict[str, object]:
        """获取所有已加载的bot实例 {platform_id: bot_instance}"""
        return self._bot_instances.copy()

    def get_platform_count(self) -> int:
        """获取当前已加载的平台数量"""
        return len(self._bot_instances)

    def get_platform_ids(self) -> list[str]:
        """获取所有已加载的平台 ID 列表"""
        return list(self._bot_instances.keys())

    def has_bot_instance(self) -> bool:
        """检查是否有可用的bot实例"""
        return bool(self._bot_instances)

    def has_bot_self_id(self) -> bool:
        """检查是否有配置的机器人 ID"""
        return bool(self._bot_self_ids)

    def is_ready_for_auto_analysis(self) -> bool:
        """检查是否准备好进行了自动分析"""
        if not self.has_bot_instance():
            logger.debug("[BotManager] 自动分析就绪检查失败：没有可用的 bot 实例。")
            return False

        if not self.has_bot_self_id():
            # 允许在没有配置/自动提取到 ID 的情况下尝试，但记录调试信息
            # 这有助于诊断某些平台（如 Telegram）自动获取 ID 失败的情况
            logger.debug(
                "[BotManager] 自动分析就绪检查警告：bot_self_ids 列表为空。可能会影响消息过滤能力。"
            )
            # 为了解决 #128 及其后续反馈，我们将此检查放宽
            # 只要有 bot 实例就可以尝试运行
            return True

        return True

    def _get_platform_id_from_instance(self, bot_instance: object) -> str:
        """从bot实例获取平台ID"""
        platform = getattr(bot_instance, "platform", None)
        if isinstance(platform, str):
            return platform
        return self._default_platform

    def detect_platform_name(self, bot_instance: object) -> str | None:
        """从 bot 实例检测平台名称，用于创建适配器。

        返回平台名称如 'aiocqhttp', 'discord' 等。
        """
        # 优先使用 platform 属性
        platform = getattr(bot_instance, "platform", None)
        if isinstance(platform, str):
            return platform

        if type(bot_instance).__module__.partition(".")[0] == "lark_oapi":
            return "lark"

        # 检查已知的 API 特征（平台无关的方式）
        # OneBot/aiocqhttp 特征: 有 call_action 方法
        if hasattr(bot_instance, "call_action"):
            return "aiocqhttp"

        # 使用工厂的已注册平台列表进行类名匹配
        class_name = type(bot_instance).__name__.lower()
        for platform_name in PlatformAdapterFactory.get_supported_platforms():
            if platform_name in class_name:
                return platform_name

        # 通用类名模式匹配（用于尚未注册的平台）
        known_patterns = {
            "cqhttp": "aiocqhttp",
            "onebot": "aiocqhttp",
        }
        for pattern, platform in known_patterns.items():
            if pattern in class_name:
                return platform

        return None

    # ==================== DDD 集成方法 ====================

    def get_adapter(
        self, platform_id: str | None = None
    ) -> PlatformAdapter[object] | None:
        """获取指定平台的 PlatformAdapter（精准匹配）。

        仅支持：
        1. 平台实例 ID 精确匹配（如 'aiocqhttp_1'、'nuits'）
        2. 大小写与首尾空格不敏感匹配
        3. 标准协议类型名称匹配（如传入 'aiocqhttp'、'telegram' 时匹配对应协议适配器实例）

        若未指定 platform_id 或未精准匹配到任何有效适配器，返回 None。

        Raises:
            ValueError: 非精确标识匹配多个实例，无法唯一定位目标。
        """
        # 如果没有任何适配器，尝试全局刷新一次
        if not self._adapters:
            self._refresh_from_stored_platforms()

        if not platform_id:
            logger.warning(
                "[BotManager] get_adapter 调用未提供 platform_id，无法确定使用哪个适配器。请明确指定 platform_id。"
            )
            return None

        clean_id = str(platform_id).strip()
        if not clean_id:
            return None

        # 检查存储的平台实例是否有最新变动
        if clean_id in self._platforms:
            self._refresh_from_stored_platforms()

        # 1. 精确匹配平台实例 ID
        if clean_id in self._adapters:
            return self._adapters[clean_id]

        # 2. 大小写与空格不敏感匹配
        clean_id_lower = clean_id.lower()
        candidates = [
            adp
            for k, adp in self._adapters.items()
            if k.strip().lower() == clean_id_lower
        ]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise ValueError(
                f"平台标识 {platform_id} 对应多个实例，请选择准确的实例 ID"
            )

        # 3. 通过 PlatformAdapterFactory 注册类型匹配（当调用方传入标准协议名如 aiocqhttp/telegram 时）
        if PlatformAdapterFactory.is_supported(clean_id_lower):
            expected_adapter_cls = PlatformAdapterFactory.get_adapter_class(
                clean_id_lower
            )
            if expected_adapter_cls:
                candidates = [
                    adp
                    for adp in self._adapters.values()
                    if isinstance(adp, expected_adapter_cls)
                ]
                if len(candidates) == 1:
                    return candidates[0]
                if len(candidates) > 1:
                    raise ValueError(
                        f"存在多个 {platform_id} 接入，请选择准确的实例 ID"
                    )

        logger.warning(
            f"[BotManager] 未找到匹配平台 '{platform_id}' 的适配器。当前已有适配器列表: {list(self._adapters.keys())}"
        )
        return None

    def get_adapter_platform_id(self, adapter: object) -> str:
        """获取适配器对应的真实平台实例 ID（如 'nuits'）"""
        if not adapter:
            return ""
        # 1. 优先从 _adapters 映射表反查实例 ID
        for p_id, adp in self._adapters.items():
            if adp is adapter:
                return str(p_id)
        # 2. 从 adapter 属性读取
        p_id = getattr(adapter, "platform_id", None)
        if callable(p_id):
            p_id = p_id()
        if p_id:
            return str(p_id)
        # 3. 兜底读取 platform_name
        return str(getattr(adapter, "platform_name", "") or "")

    def resolve_platform_id(self, platform_id: str | None) -> str:
        """将入口别名解析成唯一真实实例，供锁、配置与持久化共同使用。

        Args:
            platform_id: 实例 ID 或仅在单实例时有效的协议别名。

        Returns:
            已注册适配器的真实实例 ID。

        Raises:
            ValueError: 接入不存在、身份不完整或别名存在歧义。
        """
        adapter = self.get_adapter(platform_id)
        if adapter is None:
            raise ValueError(f"未找到平台 {platform_id} 的适配器，请选择有效的平台实例")
        actual_id = self.get_adapter_platform_id(adapter)
        if not actual_id:
            raise ValueError("无法确定平台实例身份，请检查接入配置")
        return actual_id

    def get_all_adapters(self) -> dict[str, PlatformAdapter[object]]:
        """获取所有 PlatformAdapter 实例 {platform_id: adapter}"""
        return self._adapters.copy()

    def has_adapter(self, platform_id: str | None = None) -> bool:
        """检查指定平台是否有适配器"""
        if platform_id:
            return self.get_adapter(platform_id) is not None
        return bool(self._adapters)

    def can_analyze(self, platform_id: str | None = None) -> bool:
        """使用 DDD 能力检查平台是否支持分析"""
        adapter = self.get_adapter(platform_id)
        if adapter:
            return adapter.get_capabilities().can_analyze()
        return False

    async def auto_discover_bot_instances(self) -> dict[str, object]:
        """
        自动发现所有可用的bot实例

        同时为每个发现的 bot 创建对应的 PlatformAdapter。
        """
        platform_manager: PlatformManager | None = getattr(
            self._context, "platform_manager", None
        )
        get_insts = getattr(platform_manager, "get_insts", None)
        if self._context is None or not callable(get_insts):
            return {}

        # 使用新版 API 获取所有平台实例
        raw_platforms = get_insts()
        if is_object_list(raw_platforms):
            platforms: list[object] = raw_platforms
        elif is_object_collection(raw_platforms):
            platforms = list(raw_platforms)
        else:
            logger.warning(
                "auto_discover_bot_instances: get_insts() returned non-iterable value."
            )
            return {}
        discovered: dict[str, object] = {}

        logger.info(
            f"auto_discover_bot_instances: 在管理器中发现 {len(platforms)} 个平台。"
        )

        for platform in platforms:
            # 健壮地获取元数据
            metadata = getattr(platform, "metadata", None)
            platform_meta_method = getattr(platform, "meta", None)
            if not metadata and callable(platform_meta_method):
                try:
                    metadata = platform_meta_method()
                except Exception:
                    pass

            # 检查是否有有效的元数据和ID
            platform_id = None
            if metadata:
                metadata_id = getattr(metadata, "id", None)
                if metadata_id is not None:
                    platform_id = metadata_id
                elif is_string_key_mapping(metadata):
                    platform_id = metadata.get("id")

            if platform_id:
                # 确保平台 ID 是 str
                platform_id = str(platform_id)

                # 知识点发现: 记录元数据以调试自定义 ID
                logger.info(
                    f"[群分析插件 BotManager]: Log metadata for debugging custom IDs ,Platform: {platform_id}, Metadata Type: {getattr(metadata, 'type', 'N/A') if not is_string_key_mapping(metadata) else metadata.get('type', 'N/A')}, Metadata Name: {getattr(metadata, 'name', 'N/A') if not is_string_key_mapping(metadata) else metadata.get('name', 'N/A')}"
                )

                # 从元数据检测平台名称
                platform_name = None
                # 优先使用 type
                type_val = getattr(metadata, "type", None)
                if isinstance(type_val, str):
                    platform_name = type_val
                elif is_string_key_mapping(metadata):
                    dict_type = metadata.get("type")
                    if isinstance(dict_type, str):
                        platform_name = dict_type
                if not platform_name:
                    name_val = getattr(metadata, "name", None)
                    if isinstance(name_val, str):
                        platform_name = name_val
                    elif is_string_key_mapping(metadata):
                        dict_name = metadata.get("name")
                        if isinstance(dict_name, str):
                            platform_name = dict_name

                bot_client = self._platform_client(platform, platform_name)
                # 仅当未从元数据获取到平台名称时，尝试从 bot 实例后备检测
                if not platform_name and bot_client:
                    detected = self.detect_platform_name(bot_client)
                    if detected:
                        platform_name = detected

                logger.debug(
                    f"发现平台: {platform_id} ({platform_name}), 客户端就绪: {bool(bot_client)}"
                )

                # 无论bot客户端状态如何，都存储平台实例
                self._platforms[platform_id] = platform

                if bot_client:
                    logger.info(
                        f"[BotManager] 为平台 {platform_id} ({platform_name}) 注册 bot 实例"
                    )
                    self.set_bot_instance(
                        bot_client,
                        platform_id,
                        str(platform_name) if platform_name is not None else None,
                    )
                    discovered[platform_id] = bot_client
                else:
                    logger.info(
                        f"发现平台 {platform_id} 但客户端未就绪。将进行懒加载。"
                    )
                    discovered[platform_id] = platform

        if self._adapters:
            logger.info(
                f"已创建 {len(self._adapters)} 个 PlatformAdapter: "
                f"{list(self._adapters.keys())}"
            )

        return discovered

    async def initialize_from_config(self):
        """从配置初始化bot管理器"""
        # 设置配置的bot ID 列表
        bot_self_ids = self.config_manager.get_bot_self_ids()
        if bot_self_ids:
            self.set_bot_self_ids(bot_self_ids)

        # 自动发现所有bot实例
        discovered = await self.auto_discover_bot_instances()
        self._is_initialized = True

        return discovered

    def get_status_info(self) -> dict[str, object]:
        """获取bot管理器状态信息"""
        adapter_info = {}
        for pid, adapter in self._adapters.items():
            caps = adapter.get_capabilities()
            adapter_info[pid] = {
                "platform_name": caps.platform_name,
                "can_analyze": caps.can_analyze(),
                "supports_image": caps.supports_image_message,
            }

        return {
            "has_bot_instance": self.has_bot_instance(),
            "bot_self_ids": self._bot_self_ids,
            "platform_count": len(self._bot_instances),
            "platforms": list(self._bot_instances.keys()),
            "adapters": adapter_info,  # DDD 集成信息
            "ready_for_auto_analysis": self.is_ready_for_auto_analysis(),
        }

    def update_from_event(self, event: AstrMessageEvent) -> bool:
        """为手动命令登记当前事件所属的机器人客户端。

        Args:
            event: AstrBot 收到的当前平台消息事件。

        Returns:
            找到客户端并完成登记时为 True，客户端未就绪时为 False。
        """
        # 兼容不同平台的 bot 实例属性名 (OneBot 使用 bot, Discord 使用 client)
        bot_instance = getattr(event, "bot", None) or getattr(event, "client", None)

        platform_id = None
        if hasattr(event, "get_platform_id"):
            platform_id = event.get_platform_id()
        elif hasattr(event, "platform_meta") and hasattr(event.platform_meta, "id"):
            platform_id = event.platform_meta.id
        elif hasattr(event, "platform") and isinstance(event.platform, str):
            platform_id = event.platform

        platform_name = getattr(getattr(event, "platform_meta", None), "name", None)
        if platform_name == "lark":
            platform = self._platforms.get(platform_id) if platform_id else None
            if platform is None and platform_id and self._context:
                platform = self._context.get_platform_inst(platform_id)
            bot_instance = self._platform_client(
                platform or getattr(event, "platform", None),
                platform_name,
                event_client=bot_instance,
            )

        if bot_instance:
            raw_id = event.get_self_id() if hasattr(event, "get_self_id") else None
            self.set_bot_instance(
                bot_instance,
                platform_id,
                platform_name
                if isinstance(platform_name, str)
                and PlatformAdapterFactory.is_supported(platform_name)
                else None,
                event_self_id=str(raw_id)
                if isinstance(raw_id, (str, int)) and raw_id
                else None,
            )
            return True
        return False

    def _extract_bot_self_id(self, bot_instance: object) -> str | None:
        """从 Bot 客户端实例中提取自身唯一标识 ID（单个目标）。

        Args:
            bot_instance: 平台 Bot 客户端实例。

        Returns:
            提取到的机器人字符串 ID，未获取到时返回 None。
        """
        return self._extract_bot_self_id_impl(bot_instance)

    def _extract_bot_self_id_impl(self, bot_instance: object) -> str | None:
        """跨平台 SDK 通用 Bot ID 提取实现。

        适配以下平台的属性特征：
        1. OneBot / aiocqhttp: `self_id`, `user_id`
        2. python-telegram-bot: `id`
        3. Discord.py: `client.user.id`
        4. Telegram 兜底: token 前缀 (`<bot_id>:<secret>`，initialize() 之前可用)

        严格限制类型为不可调用的 str 或 int，防止 OneBot (aiocqhttp)
        动态属性代理返回 functools.partial 等对象导致误匹配。

        Args:
            bot_instance: 平台 Bot 客户端实例。

        Returns:
            提取到的机器人字符串 ID，无法识别时返回 None。
        """
        # 1. 直接属性匹配 (OneBot: self_id / user_id, Telegram: id)
        for attr in ("self_id", "user_id", "id"):
            try:
                val = getattr(bot_instance, attr, None)
            except Exception as e:
                # python-telegram-bot 的 ExtBot.id / ExtBot.user 是 property，
                # initialize() 之前访问会抛 RuntimeError；getattr 的默认值只兜
                # AttributeError 不兜异常，放任传播会整体拖垮插件初始化。
                logger.debug(f"[BotManager] 读取客户端属性 {attr} 失败，跳过: {e}")
                continue
            if val and isinstance(val, (str, int)) and not callable(val):
                return str(val)

        # 2. 嵌套用户对象匹配 (Discord.py: client.user.id)
        try:
            user = getattr(bot_instance, "user", None)
        except Exception as e:
            logger.debug(f"[BotManager] 读取客户端属性 user 失败，跳过: {e}")
            user = None
        if user is not None:
            val = getattr(user, "id", None)
            if val and isinstance(val, (str, int)) and not callable(val):
                return str(val)

        # 3. Telegram 兜底：bot token 形如 "<bot_id>:<secret>"，initialize() 之前也能
        #    拿到自身 ID，避免 Telegram 平台在启动阶段无法登记 bot_self_ids。
        token = getattr(bot_instance, "token", None)
        if isinstance(token, str) and ":" in token:
            prefix = token.split(":", 1)[0]
            if prefix.isdigit():
                return prefix

        return None

    def validate_for_message_fetching(self, group_id: str) -> bool:
        """验证是否可以进行消息获取"""
        return self.has_bot_instance() and bool(group_id)

    def should_filter_bot_message(self, sender_id: str) -> bool:
        """判断是否应该过滤bot自己的消息（支持多个ID）"""
        if not self._bot_self_ids:
            return False

        sender_id_str = str(sender_id)
        # 检查是否在ID列表中
        return sender_id_str in self._bot_self_ids

    @staticmethod
    def _is_valid_plugin_set(
        val: object,
    ) -> TypeGuard[Sequence[str] | set[str] | str | None]:
        """检查值是否是真实有效的 plugin_set 数据类型（排除未配置的 Mock 对象）。"""
        if val is None:
            return True
        if isinstance(val, str) or is_object_collection(val):
            type_name = type(val).__name__
            module_name = getattr(type(val), "__module__", "")
            return "mock" not in module_name.lower() and "Mock" not in type_name
        return False

    @staticmethod
    def _check_plugin_set(
        plugin_set: Sequence[str] | set[str] | str | None, plugin_name: str
    ) -> bool:
        """根据 AstrBot plugin_set 规则判定插件是否被启用。

        - plugin_set 为 None：视为未配置/禁用 (False)
        - plugin_set 包含 '*'：启用所有插件 (True)
        - plugin_set 为字符串或列表：匹配 plugin_name (忽略大小写)
        """
        target_name = plugin_name.strip().lower()
        if isinstance(plugin_set, str):
            val = plugin_set.strip().lower()
            if not val:
                return False
            if val == "*" or fnmatch.fnmatchcase(target_name, val):
                return True
            return val == target_name

        if isinstance(plugin_set, (list, tuple, set)):
            for item in plugin_set:
                pat = str(item).strip().lower()
                if not pat:
                    continue
                if pat == "*" or fnmatch.fnmatchcase(target_name, pat):
                    return True

        return False

    def _log_auth_decision_once(
        self,
        cache_key: str,
        enabled: bool,
        rule: str,
        plugin_name: str = PLUGIN_NAME,
    ) -> None:
        """在插件生命周期内对同一目标仅在首次判定或规则/状态改变时输出精简日志。

        采用有界 OrderedDict 进行 FIFO 淘汰，严格限制内存占用不超过数十 KB。
        """
        full_key = f"{cache_key}::{plugin_name}"
        last_entry = self._auth_log_cache.get(full_key)
        if last_entry == (enabled, rule):
            return

        self._auth_log_cache[full_key] = (enabled, rule)
        if len(self._auth_log_cache) > self.MAX_AUTH_LOG_CACHE_SIZE:
            self._auth_log_cache.popitem(last=False)

        status_text = "启用" if enabled else "禁用"
        logger.debug(
            f"[BotManager鉴权] {cache_key} (插件: {plugin_name}) -> 判定: {status_text} (生效规则: {rule})"
        )

    def is_plugin_enabled(
        self,
        platform_id: str | None,
        plugin_name: str = PLUGIN_NAME,
        group_id: str | int | None = None,
    ) -> bool:
        """检查指定平台/群组在 AstrBot 配置中是否启用了该插件。

        支持多配置文件 (ACM/UCR) 路由解析：
        1. 优先通过 Context 中的 astrbot_config_mgr (ACM) 获取目标 UMO 对应的 AstrBotConfig。
        2. 读取配置文件中的 plugin_set 配置项进行鉴权判定。
        3. 兜底兼容平台实例内嵌配置与全局配置。

        Args:
            platform_id: 平台实例 ID。
            plugin_name: 插件名称，默认为 PLUGIN_NAME。
            group_id: 可选的群聊 ID，用于精准会话级 UMO 匹配。

        Returns:
            bool: 插件是否在对应的配置文件中被启用。
        """
        pid = str(platform_id or "").strip()
        gid = str(group_id or "").strip() if group_id is not None else ""
        target_desc = (
            f"平台 '{pid}' / 群 '{gid}'"
            if pid and gid
            else (f"平台 '{pid}'" if pid else "全局上下文")
        )

        # 1. 优先通过 AstrBot 核心多配置管理器 (ACM) 检查 UMO 级会话专属 Profile 配置
        if self._context is not None:
            acm: AstrBotConfigManager | None = getattr(
                self._context, "astrbot_config_mgr", None
            )
            if acm is not None and hasattr(acm, "get_conf"):
                umo: str | None = None
                if pid and gid:
                    umo = f"{pid}:GroupMessage:{gid}"
                elif pid:
                    umo = f"{pid}::"

                try:
                    conf = acm.get_conf(umo)
                    plugin_set = (
                        conf.get("plugin_set", Ellipsis)
                        if is_string_key_mapping(conf)
                        else Ellipsis
                    )
                    if plugin_set is not Ellipsis and self._is_valid_plugin_set(
                        plugin_set
                    ):
                        enabled = self._check_plugin_set(plugin_set, plugin_name)
                        self._log_auth_decision_once(
                            cache_key=target_desc,
                            enabled=enabled,
                            rule=f"会话专属 Profile 配置 (UMO: {umo})",
                            plugin_name=plugin_name,
                        )
                        return enabled
                except Exception as e:
                    logger.debug(
                        f"[BotManager] 通过 ACM 查询 UMO {umo} 插件配置失败: {e}"
                    )

        # 2. 检查存储的平台实例配置 (兼容独立注入/单测场景)
        if pid and pid in self._platforms:
            platform = self._platforms[pid]
            platform_config = getattr(platform, "config", None)
            if is_string_mapping(platform_config) and "plugin_set" in platform_config:
                plugin_set = platform_config["plugin_set"]
                if self._is_valid_plugin_set(plugin_set):
                    enabled = self._check_plugin_set(plugin_set, plugin_name)
                    self._log_auth_decision_once(
                        cache_key=target_desc,
                        enabled=enabled,
                        rule=f"平台适配器实例配置 (平台: {pid})",
                        plugin_name=plugin_name,
                    )
                    return enabled

            platform_settings = getattr(platform, "settings", None)
            if (
                is_string_mapping(platform_settings)
                and "plugin_set" in platform_settings
            ):
                plugin_set = platform_settings["plugin_set"]
                if self._is_valid_plugin_set(plugin_set):
                    enabled = self._check_plugin_set(plugin_set, plugin_name)
                    self._log_auth_decision_once(
                        cache_key=target_desc,
                        enabled=enabled,
                        rule=f"平台管理面板设置 (平台: {pid})",
                        plugin_name=plugin_name,
                    )
                    return enabled

        # 3. 检查全局主配置文件 (data/config.json) 兜底
        if self._context is not None:
            global_config = getattr(self._context, "_config", None) or getattr(
                self._context, "astrbot_config", None
            )
            if global_config is not None:
                plugin_set = None
                found_plugin_set = False
                if is_string_mapping(global_config) and "plugin_set" in global_config:
                    plugin_set = global_config["plugin_set"]
                    found_plugin_set = True
                elif hasattr(global_config, "get"):
                    val = global_config.get("plugin_set", Ellipsis)
                    if val is not Ellipsis:
                        plugin_set = val
                        found_plugin_set = True

                if found_plugin_set and self._is_valid_plugin_set(plugin_set):
                    enabled = self._check_plugin_set(plugin_set, plugin_name)
                    self._log_auth_decision_once(
                        cache_key=target_desc,
                        enabled=enabled,
                        rule="全局主配置文件 (data/config.json)",
                        plugin_name=plugin_name,
                    )
                    return enabled

        # 4. 默认启用 (未配置任何黑白名单限制)
        self._log_auth_decision_once(
            cache_key=target_desc,
            enabled=True,
            rule="未设置插件限制规则 (缺省默认启用)",
            plugin_name=plugin_name,
        )
        return True
