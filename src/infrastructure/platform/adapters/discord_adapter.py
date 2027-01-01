"""
Discord 平台适配器

为 Discord 平台提供消息获取、发送和群组管理功能。
这是一个骨架实现，展示如何为新平台创建适配器。

注意：Discord 的消息获取需要使用 Discord API，
具体实现取决于 AstrBot 的 Discord 集成方式。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ....shared.type_guards import (
    is_string_mapping,
)

try:
    import discord
except ImportError:
    discord = None

from ....domain.value_objects.platform_capabilities import (
    DISCORD_CAPABILITIES,
    PlatformCapabilities,
)
from ....domain.value_objects.unified_group import UnifiedGroup, UnifiedMember
from ....domain.value_objects.unified_message import (
    MessageContent,
    MessageContentType,
    UnifiedMessage,
)
from ....utils.logger import logger
from ..base import PlatformAdapter

if TYPE_CHECKING:
    from ....domain.repositories.bot_client_protocol import (
        DiscordClientProtocol,
        DiscordMessageProtocol,
    )


class DiscordAdapter(PlatformAdapter["DiscordClientProtocol"]):
    """具体实现：Discord 平台适配器。

    利用 Discord API 为群组（频道）提供消息获取、发送及基础元数据查询功能。
    由于 Discord 的高度异步特性和复杂的权限模型，该适配器集成了懒加载客户端和多级频道查询机制。

    Attributes:
        bot_user_id (str): 机器人自身的 Discord 用户 ID
    """

    def __init__(
        self,
        bot_instance: DiscordClientProtocol,
        config: dict[str, object] | None = None,
    ) -> None:
        """初始化 Discord 适配器。

        Args:
            bot_instance: Discord 客户端实例。
            config: 配置项，用于提取机器人自身的 Discord ID。
        """
        super().__init__(bot_instance, config)
        # 机器人自己的用户 ID，用于消息过滤（避免分析博取回复）
        self.bot_user_id = (
            str(config.get("bot_user_id", "")) if config is not None else ""
        )

        # 缓存 Discord 客户端（Lazy Loading）
        self._cached_client: DiscordClientProtocol | None = None

    @property
    def _discord_client(self) -> DiscordClientProtocol | None:
        """内部属性：获取实际的 Discord 客户端实例。

        具备懒加载和自动身份嗅探功能。

        Returns:
            Discord Client 对象。
        """
        if self._cached_client:
            return self._cached_client

        # 执行路径探测逻辑，兼容不同版本的 AstrBot 宿主结构
        self._cached_client = self._get_discord_client()

        # 兜底：尝试从客户端连接状态中补全机器人 ID
        if not self.bot_user_id and self._cached_client and self._cached_client.user:
            self.bot_user_id = str(self._cached_client.user.id)

        return self._cached_client

    def _get_discord_client(self) -> DiscordClientProtocol | None:
        """内部方法：获取 Discord SDK 客户端。"""
        return self.bot

    def _init_capabilities(self) -> PlatformCapabilities:
        """返回预定义的 Discord 平台能力集。"""
        return DISCORD_CAPABILITIES

    # ==================== IMessageRepository 实现 ====================

    async def fetch_messages(
        self,
        group_id: str,
        days: int = 1,
        max_count: int = 100,
        before_id: str | None = None,
        since_ts: int | float | None = None,
    ) -> list[UnifiedMessage]:
        """
        从 Discord 频道异步拉取历史消息记录。

        Args:
            group_id (str): Discord 频道 (Channel) ID
            days (int): 查询天数范围
            max_count (int): 最大拉取消息数量上限
            before_id (str, optional): 锚点消息 ID，从此之前开始拉取

        Returns:
            list[UnifiedMessage]: 统一格式的消息对象列表
        """
        if not discord:
            logger.error("未找到 Discord 模块 (py-cord)，无法拉取历史消息。")
            return []

        try:
            channel_id = int(group_id)
            client = self._discord_client
            if not client:
                return []

            # 先从缓存尝试获取频道
            channel = client.get_channel(channel_id)
            if not channel:
                # 缓存未命中则通过网络 fetch
                try:
                    channel = await client.fetch_channel(channel_id)
                except Exception as e:
                    if getattr(e, "status", None) == 403:
                        raise
                    logger.debug(
                        "拉取 Discord 频道失败：频道=%s，原因=%s",
                        group_id,
                        type(e).__name__,
                    )
                    return []

            # 验证权限：确保支持历史消息流
            if not hasattr(channel, "history"):
                logger.warning(f"频道 {group_id} 不支持历史消息访问。")
                return []

            start_time = self.calculate_effective_cutoff_datetime(
                days=days, since_ts=since_ts, tz=None
            )

            logger.debug(
                "Discord 消息拉取开始: group=%s, max_count=%s, since_ts=%s, before_id=%s",
                group_id,
                max_count,
                since_ts,
                before_id,
            )
            messages: list[UnifiedMessage] = []

            # 构建 Discord SDK 的 history 查询参数
            before = None
            if before_id:
                try:
                    # 使用 Snowflake ID 指向特定消息
                    before = discord.Object(id=int(before_id))
                except (ValueError, TypeError):
                    pass

            # 消息迭代处理
            async for msg in channel.history(
                limit=max_count, after=start_time, before=before
            ):
                # 排除机器人自身发布的消息
                if self.bot_user_id and str(msg.author.id) == self.bot_user_id:
                    continue

                unified = self._convert_message(msg, group_id)
                if unified:
                    messages.append(unified)

            # 排序回升序（SDK 通常返回降序）
            messages.sort(key=lambda m: m.timestamp)
            logger.debug(
                "Discord 消息拉取完成: group=%s, messages=%s",
                group_id,
                len(messages),
            )
            return messages

        except Exception as e:
            if getattr(e, "status", None) == 403:
                logger.warning(
                    "Discord 历史读取被拒绝：实例=%s，频道=%s，请核对查看频道和读取消息历史权限。",
                    self._platform_id,
                    group_id,
                )
                raise RuntimeError(
                    "Discord 拒绝读取该频道（403），请检查「查看频道」和「读取消息历史」权限。"
                ) from e
            logger.error(
                "Discord 群历史读取异常：频道=%s，原因=%s",
                group_id,
                type(e).__name__,
                exc_info=True,
            )
            return []

    def _convert_message(
        self, raw_msg: DiscordMessageProtocol, group_id: str
    ) -> UnifiedMessage | None:
        """内部方法：将 `discord.Message` 对象转换为统一的 `UnifiedMessage`。"""
        try:
            contents: list[MessageContent] = []

            # 将 Discord 的提及与自定义表情保留为消息段，避免清洗时丢失。
            cursor = 0
            for match in re.finditer(
                r"<@!?(\d+)>|<a?:([^:>]+):(\d+)>", raw_msg.content
            ):
                if match.start() > cursor:
                    contents.append(
                        MessageContent(
                            type=MessageContentType.TEXT,
                            text=raw_msg.content[cursor : match.start()],
                        )
                    )
                if match.group(1):
                    contents.append(
                        MessageContent(
                            type=MessageContentType.AT, at_user_id=match.group(1)
                        )
                    )
                else:
                    contents.append(
                        MessageContent(
                            type=MessageContentType.EMOJI,
                            emoji_name=match.group(2),
                            emoji_id=match.group(3),
                        )
                    )
                cursor = match.end()
            if cursor < len(raw_msg.content):
                contents.append(
                    MessageContent(
                        type=MessageContentType.TEXT, text=raw_msg.content[cursor:]
                    )
                )

            # 2. 附件处理 (图片/视频/语音/普通文件)
            for attachment in raw_msg.attachments:
                content_type = attachment.content_type or ""
                if content_type.startswith("image/"):
                    contents.append(
                        MessageContent(
                            type=MessageContentType.IMAGE, url=attachment.url
                        )
                    )
                elif content_type.startswith("video/"):
                    contents.append(
                        MessageContent(
                            type=MessageContentType.VIDEO, url=attachment.url
                        )
                    )
                elif content_type.startswith("audio/"):
                    contents.append(
                        MessageContent(
                            type=MessageContentType.VOICE, url=attachment.url
                        )
                    )
                else:
                    contents.append(
                        MessageContent(
                            type=MessageContentType.FILE,
                            text=attachment.filename,
                            url=attachment.url,
                        )
                    )

            # 3. 嵌入内容处理 (部分 Embed 可能包含富文本描述)
            for embed in raw_msg.embeds:
                if embed.image:
                    contents.append(
                        MessageContent(
                            type=MessageContentType.IMAGE, url=embed.image.url
                        )
                    )
                if embed.description:
                    contents.append(
                        MessageContent(
                            type=MessageContentType.TEXT,
                            text=f"\n[Embed] {embed.description}",
                        )
                    )

            # 4. 贴纸处理 (Stickers)
            if raw_msg.stickers:
                for sticker in raw_msg.stickers:
                    contents.append(
                        MessageContent(
                            type=MessageContentType.IMAGE,
                            is_sticker=True,
                            emoji_id=str(sticker.id),
                            emoji_name=sticker.name,
                            url=sticker.url,
                        )
                    )

            # 确定发送者的显示名称（服务器昵称 > 全局名称 > 用户名）
            sender_card = getattr(raw_msg.author, "nick", None) or getattr(
                raw_msg.author, "global_name", None
            )

            ref_msg_id = (
                getattr(raw_msg.reference, "message_id", None)
                if raw_msg.reference
                else None
            )
            return UnifiedMessage(
                message_id=str(raw_msg.id),
                sender_id=str(raw_msg.author.id),
                sender_name=raw_msg.author.name,
                sender_card=sender_card,
                group_id=group_id,
                text_content=raw_msg.content,
                contents=tuple(contents),
                timestamp=int(raw_msg.created_at.timestamp()),
                platform="discord",
                reply_to_id=str(ref_msg_id) if ref_msg_id else None,
            )
        except Exception as e:
            logger.debug(f"Discord 消息转换错误: {e}")
            return None

    # ==================== IMessageSender 实现 ====================

    async def send_text(
        self,
        group_id: str,
        text: str,
        reply_to: str | None = None,
    ) -> bool:
        """
        向 Discord 频道发送文本消息。

        Args:
            group_id (str): 频道 ID
            text (str): 文本内容
            reply_to (str, optional): 引用的消息 ID

        Returns:
            bool: 是否发送成功
        """
        if not discord:
            return False

        try:
            channel_id = int(group_id)
            channel = self.bot.get_channel(channel_id)
            if not channel:
                channel = await self.bot.fetch_channel(channel_id)

            if not hasattr(channel, "send"):
                return False

            reference = None
            if reply_to:
                try:
                    reference = discord.MessageReference(
                        message_id=int(reply_to), channel_id=channel_id
                    )
                except (ValueError, TypeError):
                    pass

            await channel.send(content=text, reference=reference)
            return True
        except Exception as e:
            logger.error(f"Discord 文本发送失败: {e}")
            return False

    async def send_image(
        self,
        group_id: str,
        image_path: str,
        caption: str = "",
    ) -> bool:
        """
        向 Discord 频道异步发送图片。

        对于远程 URL，会先下载到内存再通过 Discord API 发送。

        Args:
            group_id (str): 频道 ID
            image_path (str): 本地路径或 http URL
            caption (str): 可选说明文字

        Returns:
            bool: 是否发送成功
        """
        if not discord:
            return False

        try:
            client = self._discord_client
            if not client:
                return False
            channel_id = int(group_id)
            channel = client.get_channel(channel_id)
            if not channel:
                channel = await client.fetch_channel(channel_id)

            if not hasattr(channel, "send"):
                return False

            file_to_send = None
            if image_path.startswith("base64://"):
                # Base64 图片：解码 -> 内存 Object -> Discord
                import base64  # Fix: Ensure base64 is imported
                from io import BytesIO

                try:
                    base64_data = image_path.split("base64://")[1]
                    image_bytes = base64.b64decode(base64_data)
                    file_to_send = discord.File(
                        BytesIO(image_bytes), filename="daily_report_image.png"
                    )
                except Exception as e:
                    logger.error(f"Discord Base64 图片解码失败: {e}")
                    return False

            elif image_path.startswith(("http://", "https://")):
                # 远程图片：下载 -> 内存 Object -> Discord
                from io import BytesIO

                import aiohttp

                try:
                    async with (
                        aiohttp.ClientSession() as session,
                        session.get(
                            image_path, timeout=aiohttp.ClientTimeout(total=30)
                        ) as resp,
                    ):
                        if resp.status == 200:
                            data = await resp.read()
                            # 尽量保留原始后缀
                            filename = image_path.split("/")[-1].split("?")[0]
                            if not filename.lower().endswith(
                                (".png", ".jpg", ".jpeg", ".gif", ".webp")
                            ):
                                filename = "daily_report_image.png"

                            file_to_send = discord.File(
                                BytesIO(data), filename=filename
                            )
                        else:
                            # 兜底：如果下载失败，直接发 URL 给 Discord 尝试自动解析
                            content = (
                                f"{caption}\n{image_path}" if caption else image_path
                            )
                            await channel.send(content=content)
                            return True
                except Exception as de:
                    logger.warning(
                        f"Discord 远程图片下载失败: {de}，将回退为发送 URL。"
                    )
                    content = f"{caption}\n{image_path}" if caption else image_path
                    await channel.send(content=content)
                    return True
            else:
                # 本地图片
                file_to_send = discord.File(image_path)

            if file_to_send:
                await channel.send(content=caption or None, file=file_to_send)
            return True

        except Exception as e:
            logger.error(f"Discord 图片发送失败: {e}")
            return False

    async def send_file(
        self,
        group_id: str,
        file_path: str,
        filename: str | None = None,
    ) -> bool:
        """向 Discord 频道上传任意文件。"""
        if not discord:
            return False

        try:
            channel_id = int(group_id)
            channel = self.bot.get_channel(channel_id)
            if not channel:
                channel = await self.bot.fetch_channel(channel_id)

            if not hasattr(channel, "send"):
                return False

            file_to_send = discord.File(file_path, filename=filename)
            await channel.send(file=file_to_send)
            return True
        except Exception as e:
            logger.error(f"Discord 文件发送失败: {e}")
            return False

    async def send_forward_msg(
        self,
        group_id: str,
        nodes: list[dict[str, object]],
    ) -> bool:
        """
        在 Discord 模拟合并转发。

        由于 Discord 没有原生节点转发 API，我们将其转换为一组文本消息发送。
        """
        if not discord:
            return False

        try:
            client = self._discord_client
            if not client:
                return False
            channel_id = int(group_id)
            channel = client.get_channel(channel_id)
            if not channel:
                channel = await client.fetch_channel(channel_id)

            if not hasattr(channel, "send"):
                return False

            # 将节点汇总为美化的文本块
            lines = ["📊 **结构化报告摘要 (Structured Report)**\n"]
            for node in nodes:
                data = node.get("data", node)  # 兼容不同格式
                if not is_string_mapping(data):
                    continue
                name = data.get("name", "AstrBot")
                content = data.get("content", "")
                lines.append(f"**[{name}]**:\n{content}\n")

            full_text = "\n".join(lines)

            # 分段处理大消息
            if len(full_text) > 1900:
                parts = [
                    full_text[i : i + 1900] for i in range(0, len(full_text), 1900)
                ]
                for part in parts:
                    await channel.send(content=part)
            else:
                await channel.send(content=full_text)

            return True
        except Exception as e:
            logger.error(f"Discord 模拟转发失败: {e}")
            return False

    # ==================== IGroupInfoRepository 实现 ====================

    async def get_group_info(self, group_id: str) -> UnifiedGroup | None:
        """解析 Discord 频道及所属服务器的基本信息。"""
        if not discord:
            return None

        try:
            channel_id = int(group_id)
            channel = self.bot.get_channel(channel_id)
            if not channel:
                channel = await self.bot.fetch_channel(channel_id)

            guild = getattr(channel, "guild", None)
            group_name = getattr(channel, "name", str(channel.id))

            if guild:
                # 群聊（服务器频道）
                member_count = guild.member_count
                owner_id = str(guild.owner_id)
            else:
                # 私人对话（DM）
                member_count = len(getattr(channel, "recipients", [])) + 1
                owner_id = str(getattr(channel, "owner_id", ""))

            return UnifiedGroup(
                group_id=str(channel.id),
                group_name=group_name,
                member_count=member_count,
                owner_id=owner_id or None,
                create_time=int(channel.created_at.timestamp())
                if channel.created_at
                else None,
                platform="discord",
            )
        except Exception as e:
            logger.debug(f"Discord 获取群组信息错误: {e}")
            return None

    async def get_group_list(self) -> list[str]:
        """读取调度可用的群列表。

        Args:
            无。

        Returns:
            当前实例的群或频道标识，读取失败时返回空列表。

        Raises:
            无。调度入口会捕获读取异常。
        """
        try:
            return await self.get_directory_groups()
        except Exception as exc:
            logger.warning("[Discord] 获取群列表失败：%s", type(exc).__name__)
            return []

    async def check_group_access(self, group_id: str) -> str:
        """核对机器人在指定频道的查看与读取历史权限。

        Args:
            group_id: 当前实例已确认的群或频道标识。

        Returns:
            可确认的检测结果，缺少证据时不推断授权。

        Raises:
            ValueError: 频道标识不是数字。
        """
        client = self._discord_client
        if client is None:
            return "unknown"
        channel = client.get_channel(int(group_id))
        if channel is None:
            return "unknown"
        member = getattr(getattr(channel, "guild", None), "me", None)
        resolver = getattr(channel, "permissions_for", None)
        if not callable(resolver) or member is None:
            return "unsupported"
        permissions = resolver(member)
        view = getattr(permissions, "view_channel", None)
        history = getattr(permissions, "read_message_history", None)
        if view is False or history is False:
            return "denied"
        return "channel_allowed" if view is True and history is True else "unknown"

    async def get_directory_groups(self) -> list[str]:
        """读取当前实例的群列表，查询失败时向管理页传递异常。

        Args:
            无。

        Returns:
            群组或频道标识列表。

        Raises:
            RuntimeError: 客户端不可用或首次连接尚未完成。
        """
        client = self._discord_client if discord else None
        if not client:
            raise RuntimeError("Discord 客户端未就绪")
        ready = getattr(client, "is_ready", None)
        if callable(ready) and ready() is False:
            raise RuntimeError("Discord 尚未完成首次连接")
        return [
            str(channel.id)
            for guild in client.guilds
            for channel in guild.text_channels
        ]

    async def get_member_list(self, group_id: str) -> list[UnifiedMember]:
        """
        获取频道对应的成员列表。

        注意：对于大型服务器，建议启用 GUILD_MEMBERS 意图以保证列表完整性。
        """
        if not discord:
            return []

        try:
            channel_id = int(group_id)
            channel = self.bot.get_channel(channel_id)
            if not channel:
                channel = await self.bot.fetch_channel(channel_id)

            guild = getattr(channel, "guild", None)
            if not guild:
                # 私聊收件人
                return [
                    UnifiedMember(
                        user_id=str(u.id),
                        nickname=u.name,
                        card=u.display_name,
                        role="member",
                    )
                    for u in getattr(channel, "recipients", [])
                ]

            members: list[UnifiedMember] = []
            for member in guild.members:
                role = "member"
                if member.id == guild.owner_id:
                    role = "owner"
                elif member.guild_permissions.administrator:
                    role = "admin"

                members.append(
                    UnifiedMember(
                        user_id=str(member.id),
                        nickname=member.name,
                        card=member.nick or member.global_name,
                        role=role,
                        join_time=int(member.joined_at.timestamp())
                        if member.joined_at
                        else None,
                    )
                )
            return members
        except Exception:
            return []

    async def get_member_info(
        self,
        group_id: str,
        user_id: str,
    ) -> UnifiedMember | None:
        """获取并解析特定 Discord 用户的身份信息。"""
        if not discord:
            return None

        try:
            uid = int(user_id)
            channel_id = int(group_id)
            channel = self.bot.get_channel(channel_id)
            if not channel:
                channel = await self.bot.fetch_channel(channel_id)

            guild = getattr(channel, "guild", None)
            if not guild:
                # 跨频道/私聊探测
                user = await self.bot.fetch_user(uid)
                return UnifiedMember(
                    user_id=str(user.id), nickname=user.name, card=user.display_name
                )

            member = guild.get_member(uid) or await guild.fetch_member(uid)
            if not member:
                return None

            role = (
                "owner"
                if member.id == guild.owner_id
                else ("admin" if member.guild_permissions.administrator else "member")
            )

            return UnifiedMember(
                user_id=str(member.id),
                nickname=member.name,
                card=member.nick or member.global_name,
                role=role,
                join_time=int(member.joined_at.timestamp())
                if member.joined_at
                else None,
            )
        except Exception:
            return None

    # ==================== IAvatarRepository 实现 ====================

    async def get_user_avatar_url(
        self,
        user_id: str,
        size: int = 100,
    ) -> str | None:
        """根据 Discord 用户 ID 动态解析其头像 CDN 地址。"""
        if not discord or not self._discord_client:
            return None

        try:
            uid = int(user_id)
            user = self._discord_client.get_user(
                uid
            ) or await self._discord_client.fetch_user(uid)

            if user:
                # 自动对齐 Discord 支持的尺寸 (2的幂)
                allowed_sizes = (16, 32, 64, 128, 256, 512, 1024, 2048, 4096)
                target_size = min(allowed_sizes, key=lambda x: abs(x - size))
                avatar = user.display_avatar
                if hasattr(avatar, "with_size"):
                    return avatar.with_size(target_size).url
                return str(getattr(avatar, "url", avatar))

            return None
        except Exception as e:
            logger.debug(f"Discord 获取用户头像 URL 错误: {e}")
            return None

    async def get_user_avatar_data(
        self,
        user_id: str,
        size: int = 100,
    ) -> str | None:
        """暂不提供 Base64 转换服务，优先使用 CDN 链接。"""
        return None

    async def get_group_avatar_url(
        self,
        group_id: str,
        size: int = 100,
    ) -> str | None:
        """获取 Discord 服务器（Guild）的图标地址。"""
        if not discord:
            return None

        try:
            channel = self.bot.get_channel(
                int(group_id)
            ) or await self.bot.fetch_channel(int(group_id))
            guild = getattr(channel, "guild", None)
            if guild and guild.icon:
                allowed_sizes = (16, 32, 64, 128, 256, 512, 1024, 2048, 4096)
                target_size = min(allowed_sizes, key=lambda x: abs(x - size))
                return guild.icon.with_size(target_size).url
            return None
        except Exception:
            return None

    async def batch_get_avatar_urls(
        self,
        user_ids: list[str],
        size: int = 100,
    ) -> dict[str, str | None]:
        """批量获取头像的最佳实践。"""
        return {uid: await self.get_user_avatar_url(uid, size) for uid in user_ids}

    async def set_reaction(
        self, group_id: str, message_id: str, emoji: str | int, is_add: bool = True
    ) -> bool:
        """
        Discord 实现消息回应。
        """
        if not discord:
            return False

        client = self._discord_client
        if not client:
            return False

        try:
            reaction_key = str(emoji)
            emoji_to_use = {
                "analysis_started": "🔍",
                "analysis_done": "📊",
                "289": "🔍",
                "124": "📊",
                "424": "📊",
            }.get(reaction_key, reaction_key)

            channel_id = int(group_id)
            channel = client.get_channel(channel_id)
            if not channel:
                channel = await client.fetch_channel(channel_id)

            if hasattr(channel, "get_partial_message"):
                partial_msg = channel.get_partial_message(int(message_id))
                if is_add:
                    await partial_msg.add_reaction(emoji_to_use)
                elif client.user:
                    await partial_msg.remove_reaction(emoji_to_use, client.user)
            else:
                msg = await channel.fetch_message(int(message_id))
                if is_add:
                    await msg.add_reaction(emoji_to_use)
                elif client.user:
                    await msg.remove_reaction(emoji_to_use, client.user)
            return True
        except Exception as e:
            logger.debug(f"Discord set_reaction 失败: {e}")
            return False
