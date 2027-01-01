"""
平台适配器基类
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Generic, TypeVar

from ...domain.repositories.avatar_repository import IAvatarRepository
from ...domain.repositories.message_repository import (
    IGroupInfoRepository,
    IMessageRepository,
    IMessageSender,
)
from ...domain.repositories.platform_adapter_repository import PlatformAdapterProtocol
from ...shared.type_guards import is_string_mapping

if TYPE_CHECKING:
    from collections.abc import Mapping

    from astrbot.api.star import Context

    from ...domain.value_objects.platform_capabilities import PlatformCapabilities


TBot = TypeVar("TBot", covariant=True)


class PlatformAdapter(
    IMessageRepository,
    IMessageSender,
    IGroupInfoRepository,
    IAvatarRepository,
    PlatformAdapterProtocol,
    Generic[TBot],
    ABC,
):
    """基础设施：平台适配器基类。

    继承自多个领域接口（仓储、发送器、群组信息、头像），
    充当领域层与具体聊天平台（如 OneBot, Discord）之间的中转站。

    Attributes:
        bot (TBot): 平台对应的机器人 SDK 实例
        config (dict): 针对该平台的特定配置
    """

    _bot: TBot
    config: dict[str, object]
    _platform_id: str
    bot_self_ids: list[str]
    _capabilities: PlatformCapabilities | None
    platform_name: str = "unknown"

    def __init__(
        self,
        bot_instance: TBot,
        config: Mapping[str, object] | None = None,
    ) -> None:
        """初始化平台适配器。

        Args:
            bot_instance: 后端机器人实例。
            config: 平台特定配置项。
        """
        self._bot = bot_instance
        self.config: dict[str, object] = dict(config) if config is not None else {}
        self._platform_id: str = str(self.config.get("platform_id", "")).strip()
        self.bot_self_ids: list[str] = []
        self._capabilities: PlatformCapabilities | None = None

    @property
    def bot(self) -> TBot:
        """只读访问平台客户端，外部组件不能替换适配器绑定的实例。"""
        return self._bot

    @staticmethod
    def calculate_effective_start_timestamp(
        days: int = 1,
        since_ts: int | float | None = None,
        now: datetime | None = None,
    ) -> int:
        """统一计算历史消息拉取的生效起始时间戳（Unix epoch 秒）。

        确保无论传入的增量游标 since_ts 为何值（即使因停机多天严重过期），
        起始时间点始终严格约束在 [now - days, now] 窗口之内，避免跨天历史数据污染。

        Args:
            days: 历史拉取天数窗口（如 1 天）。
            since_ts: 可选的上次分析游标时间戳。
            now: 可选的基准当前时间（便于测试注入）。

        Returns:
            int: 严格约束后的最远历史起始 Unix 时间戳。
        """
        now_dt = now if now is not None else datetime.now(UTC)
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=UTC)
        days_start_ts = max(
            0, int((now_dt - timedelta(days=max(1, int(days)))).timestamp())
        )
        if since_ts and since_ts > 0:
            return max(int(since_ts), days_start_ts)
        return days_start_ts

    @staticmethod
    def calculate_effective_cutoff_datetime(
        days: int = 1,
        since_ts: int | float | None = None,
        tz: timezone | None = UTC,
        now: datetime | None = None,
    ) -> datetime:
        """统一计算历史消息拉取的生效起始 datetime 对象。

        Args:
            days: 历史拉取天数窗口。
            since_ts: 可选的上次分析游标时间戳。
            tz: 目标时区（如 UTC 或 None）。
            now: 可选的基准当前时间。

        Returns:
            datetime: 严格约束后的最远历史起始 datetime 对象。
        """
        ts = PlatformAdapter.calculate_effective_start_timestamp(
            days=days, since_ts=since_ts, now=now
        )
        if tz is None:
            return datetime.fromtimestamp(ts)
        return datetime.fromtimestamp(ts, tz=tz)

    @property
    def platform_id(self) -> str:
        """获取当前适配器的平台实例 ID（如 nuits）"""
        return self._platform_id

    def set_context(self, context: Context | None) -> None:
        """设置上下文对象（用于部分需要 ctx 的平台如 Telegram）。

        Args:
            context: 上下文对象。
        """

    @property
    def capabilities(self) -> PlatformCapabilities:
        """
        获取当前平台的能力描述对象。

        采用延迟加载机制，在首次访问时调用 `_init_capabilities`。

        Returns:
            PlatformCapabilities: 平台能力对象
        """
        if self._capabilities is None:
            self._capabilities = self._init_capabilities()
        return self._capabilities

    @abstractmethod
    def _init_capabilities(self) -> PlatformCapabilities:
        """
        初始化并返回当前平台的能力定义。

        子类必须实现此方法以声明其对历史记录、图片发送等功能的支持情况。

        Returns:
            PlatformCapabilities: 初始化后的能力对象
        """
        raise NotImplementedError

    def get_capabilities(self) -> PlatformCapabilities:
        """获取平台能力的便捷入口。"""
        return self.capabilities

    async def check_group_access(self, group_id: str) -> str:
        """未声明检测能力的适配器不推断消息权限。

        Args:
            group_id: 当前实例的群或频道标识。

        Returns:
            默认返回不支持检测。

        Raises:
            无。默认实现不请求平台接口。
        """
        return "unsupported"

    async def get_directory_groups(self) -> list[str]:
        """读取管理页群列表，允许调用方区分异常与空列表。

        Args:
            无。

        Returns:
            当前实例的群或频道标识。默认沿用已有适配器接口。

        Raises:
            Exception: 平台的群列表接口查询失败。
        """
        return await self.get_group_list()

    def get_platform_name(self) -> str:
        """获取当前适配器的平台标识名称。"""
        return self.capabilities.platform_name

    async def send_forward_msg(
        self,
        group_id: str,
        nodes: list[dict[str, object]],
    ) -> bool:
        """
        发送合并转发消息（基类默认实现：转换为格式化文本分段发送）。
        各适配器可覆盖此方法实现原生合并转发。
        """
        if not nodes:
            return True

        # 万能回退：将节点重新组合成易读的长文本
        lines: list[str] = []
        for node in nodes:
            data = node.get("data", node)
            if not is_string_mapping(data):
                continue
            name = data.get("name", "Daily Analysis")
            content = data.get("content", "")
            if content:
                lines.append(f"【{name}】\n{content}")

        full_text = "\n\n".join(lines)

        # 处理超长文本分段（取大部分平台的安全阈值 1800 字符）
        max_chunk_size = 1800
        if len(full_text) > max_chunk_size:
            # 尝试在换行处拆分
            chunks: list[str] = []
            curr = full_text
            while len(curr) > max_chunk_size:
                # 寻找最近的换行符
                split_idx = curr.rfind("\n", 0, max_chunk_size)
                if split_idx == -1:
                    split_idx = max_chunk_size
                chunks.append(curr[:split_idx].strip())
                curr = curr[split_idx:].strip()
            if curr:
                chunks.append(curr)

            for chunk in chunks:
                if not await self.send_text(group_id, chunk):
                    return False
            return True
        return await self.send_text(group_id, full_text)

    async def set_reaction(
        self, group_id: str, message_id: str, emoji: str | int, is_add: bool = True
    ) -> bool:
        """
        对消息添加/移除表情回应。

        Args:
            group_id (str): 群组/频道 ID
            message_id (str): 消息 ID
            emoji (str | int): 表情代码或字符
            is_add (bool): True 为添加，False 为移除

        Returns:
            bool: 平台是否支持并成功执行
        """
        return False

    async def send_text_report(
        self,
        group_id: str,
        content: str,
        fallback_content: str | None = None,
    ) -> bool:
        """
        以最适合当前平台的方式发送长文本报告。
        默认逻辑：将长文本切分为多个节点，然后调用 send_forward_msg。
        各平台适配器通过实现 send_forward_msg 来决定最终呈现形式（合并转发、分段发送等）。
        """
        import re

        try:
            # 1. 准备节点基础信息
            self_id = self.bot_self_ids[0] if self.bot_self_ids else "bot"
            self_name = "分析报告"
            # 2. 切分文本为逻辑段落（按标题、空行切分）
            raw_content = str(content)
            sections = re.split(r"\n+(?=[🎯📊💬🏆])|\n{2,}", raw_content.strip())
            nodes: list[dict[str, object]] = []

            for sec in sections:
                if not sec.strip():
                    continue
                nodes.append(
                    {
                        "type": "node",
                        "data": {
                            "name": self_name,
                            "uin": self_id,
                            "content": sec.strip(),
                        },
                    }
                )

            if not nodes:
                return await self.send_text(group_id, raw_content)

            # 3. 尝试发送转发消息/长消息链
            return await self.send_forward_msg(group_id, nodes)
        except Exception:
            # 兜底：直接发送
            return await self.send_text(group_id, str(fallback_content or content))

    async def is_group_muted(self, group_id: str) -> bool:
        """
        检查群聊是否被禁言（包括全体禁言或对 Bot 自身禁言）。
        默认返回 False。各平台适配器可以根据需要重写此方法。
        """
        return False
