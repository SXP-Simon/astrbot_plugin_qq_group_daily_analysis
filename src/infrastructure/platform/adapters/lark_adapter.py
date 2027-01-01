"""飞书群历史与报告发送适配器。"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from dataclasses import replace
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Protocol, TypedDict, runtime_checkable

import aiohttp
import httpx
from astrbot.api.message_components import Image
from lark_oapi import AccessTokenType, BaseRequest, Client, HttpMethod
from lark_oapi.api.contact.v3 import GetUserRequest
from lark_oapi.api.im.service import ImService
from lark_oapi.api.im.v1 import (
    CreateFileRequest,
    CreateFileRequestBody,
    CreateImageRequest,
    CreateImageRequestBody,
    CreateMessageRequest,
    CreateMessageRequestBody,
    GetChatMembersRequest,
    GetChatRequest,
    GetMessageRequest,
    ListChatRequest,
    ListMessageRequest,
    ReplyMessageRequest,
    ReplyMessageRequestBody,
)
from lark_oapi.core.exception import (
    NoAuthorizationException,
    ObtainAccessTokenException,
)

from ....domain.value_objects.platform_capabilities import LARK_CAPABILITIES
from ....domain.value_objects.unified_group import UnifiedGroup, UnifiedMember
from ....domain.value_objects.unified_message import (
    MessageContent,
    MessageContentType,
    UnifiedMessage,
)
from ....shared.type_guards import is_object_list, is_string_mapping
from ....utils.logger import logger
from ..base import PlatformAdapter

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from lark_oapi.api.im.v1 import GetChatResponseBody, Message
    from lark_oapi.api.im.v1.version import V1

    from ....domain.value_objects.platform_capabilities import PlatformCapabilities


_REQUEST_ERRORS = (
    OSError,
    httpx.RequestError,
    NoAuthorizationException,
    ObtainAccessTokenException,
)


@runtime_checkable
class _LarkPlatform(Protocol):
    """AstrBot 飞书平台提供的 HTTP 客户端。"""

    @property
    def lark_api(self) -> Client | None: ...


def lark_client(platform: object, event_client: object = None) -> Client | None:
    """取得可以调用飞书开放平台的 SDK 客户端。

    Args:
        platform: 当前机器人的 AstrBot 平台实例。
        event_client: 飞书事件上直接提供的客户端。

    Returns:
        已就绪的 HTTP 客户端，未初始化时返回 None。
    """
    if isinstance(platform, _LarkPlatform):
        client = platform.lark_api
        if isinstance(client, Client):
            return client
    return event_client if isinstance(event_client, Client) else None


def lark_app_id(client: object) -> str | None:
    """从当前机器人已认证的消息客户端读取应用 ID。

    Args:
        client: 宿主提供的飞书客户端。

    Returns:
        此客户端的应用 ID，未初始化时返回 None。
    """
    im = getattr(client, "im", None)
    return im.v1.message.config.app_id if isinstance(im, ImService) else None


class _TextBody(TypedDict):
    text: str


class _ImageBody(TypedDict):
    image_key: str


class _FileBody(TypedDict):
    file_key: str


def _message_contents(message: Message) -> tuple[MessageContent, ...]:
    """将飞书消息转换为保留提及和文本边界的内容段。

    Args:
        message: 飞书历史消息。

    Returns:
        依原顺序排列的内容段。无法解析的正文返回空元组。
    """
    content_type = {
        "image": MessageContentType.IMAGE,
        "file": MessageContentType.FILE,
        "audio": MessageContentType.VOICE,
        "media": MessageContentType.VIDEO,
        "sticker": MessageContentType.EMOJI,
    }.get(message.msg_type or "")
    if content_type:
        return (MessageContent(type=content_type),)
    if message.msg_type not in {"text", "post"} or not message.body:
        return ()

    try:
        body: object = json.loads(message.body.content or "{}")
    except json.JSONDecodeError:
        return ()
    if not is_string_mapping(body):
        return ()

    mentions = {
        m.key: MessageContent(
            type=MessageContentType.AT,
            text=f"@{m.name or m.id}" if m.name or m.id else m.key,
            at_user_id=m.id or "",
        )
        for m in message.mentions or []
        if m.key
    }
    parts: list[MessageContent] = []
    if message.msg_type == "text":
        text = body.get("text")
        if isinstance(text, str):
            for piece in re.split(r"(@_user_\d+)", text):
                if piece:
                    parts.append(
                        mentions.get(piece)
                        or MessageContent(MessageContentType.TEXT, text=piece)
                    )
        return tuple(parts)

    rows = body.get("content")
    title = body.get("title")
    if isinstance(title, str) and title.strip():
        parts.append(MessageContent(MessageContentType.TEXT, text=title))
    inline_media = {
        "img": MessageContentType.IMAGE,
        "emotion": MessageContentType.EMOJI,
        "media": MessageContentType.VIDEO,
    }
    for row in rows if is_object_list(rows) else []:
        if not is_object_list(row):
            continue
        line: list[MessageContent] = []
        for item in row:
            if not is_string_mapping(item):
                continue
            tag = item.get("tag")
            user = item.get("user_id")
            text = item.get("text")
            if tag == "at" and isinstance(user, str):
                name = str(item.get("user_name") or user).lstrip("@")
                line.append(
                    mentions.get(user)
                    or MessageContent(
                        MessageContentType.AT, text=f"@{name}", at_user_id=user
                    )
                )
            elif isinstance(tag, str) and tag in inline_media:
                line.append(MessageContent(inline_media[tag]))
            elif tag in ("text", "a", "code_block") and isinstance(text, str) and text:
                line.append(MessageContent(MessageContentType.TEXT, text=text))
        if any(p.type != MessageContentType.TEXT or p.text.strip() for p in line):
            if parts:
                parts.append(MessageContent(MessageContentType.TEXT, text="\n"))
            parts.extend(line)
    return tuple(parts)


class AvatarDownloads:
    """复用不含飞书凭据的头像下载连接，由插件在卸载时关闭。"""

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    def session(self) -> aiohttp.ClientSession:
        """首次下载时在当前事件循环中打开连接池。"""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=15),
                trust_env=True,
                cookie_jar=aiohttp.DummyCookieJar(),
            )
        return self._session

    async def close(self) -> None:
        """释放已打开的网络连接。"""
        if self._session:
            await self._session.close()


def _text_chunks(text: str) -> Iterator[str]:
    """按自然段切分超长文本，为飞书 150 KB 的 JSON 请求上限留出余量。

    Args:
        text: 待发送的完整报告正文。

    Yields:
        按原顺序发送的文本片段。
    """

    def size(chunk: str) -> int:
        content = json.dumps({"text": chunk}, ensure_ascii=False)
        return len(json.dumps(content, ensure_ascii=True))

    limit = 140_000
    offset = 0
    while offset < len(text):
        end = min(len(text), offset + limit)
        if size(text[offset:end]) > limit:
            low, high = offset + 1, end
            while low < high:
                mid = (low + high + 1) // 2
                if size(text[offset:mid]) <= limit:
                    low = mid
                else:
                    high = mid - 1
            end = low
        if end < len(text):
            boundary = text.rfind("\n", offset, end)
            if boundary >= offset:
                end = boundary + 1
        yield text[offset:end]
        offset = end


class LarkAdapter(PlatformAdapter[Client]):
    """通过 AstrBot 中当前机器人的飞书 SDK 读取群聊并发送报告。"""

    platform_name = "lark"

    def __init__(
        self, bot_instance: Client, config: Mapping[str, object] | None = None
    ) -> None:
        """绑定当前飞书机器人的客户端并初始化实例私有的资料缓存。

        Args:
            bot_instance: AstrBot 持有的飞书 HTTP 客户端。
            config: 当前实例的身份配置和可选的共用头像下载连接池。
        """
        super().__init__(bot_instance, config)
        configured = self.config.get("bot_self_ids")
        identities = (
            [uid for uid in configured if isinstance(uid, str)]
            if is_object_list(configured)
            else []
        )
        app_id = lark_app_id(bot_instance)
        if app_id:
            identities.append(app_id)
        self.bot_self_ids = list(dict.fromkeys(identities))
        self._app_id = app_id
        host_id = self.config.get("bot_open_id")
        self._open_id = host_id if isinstance(host_id, str) else ""
        self._next_identity_lookup = 0.0
        self._members: dict[str, tuple[float, dict[str, UnifiedMember]]] = {}
        self._member_lock = asyncio.Lock()
        self._scope_warning_until: dict[tuple[str, int], float] = {}
        self._avatar_limit = asyncio.Semaphore(4)
        pool = self.config.get("avatar_downloads")
        self.avatar_downloads = (
            pool if isinstance(pool, AvatarDownloads) else AvatarDownloads()
        )

    @property
    def _im(self) -> V1:
        """取得当前机器人的消息服务。

        Returns:
            当前客户端的即时消息 v1 接口。

        Raises:
            RuntimeError: 客户端尚未初始化消息服务。
        """
        if self.bot.im is None:
            raise RuntimeError("飞书消息 API 客户端尚未初始化")
        return self.bot.im.v1

    def _init_capabilities(self) -> PlatformCapabilities:
        """声明飞书适配器支持的群操作。

        Returns:
            飞书平台能力。
        """
        return LARK_CAPABILITIES

    async def fetch_messages(
        self,
        group_id: str,
        days: int = 1,
        max_count: int = 1000,
        before_id: str | None = None,
        since_ts: int | float | None = None,
    ) -> list[UnifiedMessage]:
        """按时间窗口倒序分页读取飞书历史，再按时间正序交给分析器。

        Args:
            group_id: 飞书群会话 ID。
            days: 历史回溯天数。
            max_count: 返回的最大消息数。
            before_id: 可选的消息上界 ID。
            since_ts: 可选的起始时间戳（秒）。
        Returns:
            转换后的群消息列表。
        Raises:
            RuntimeError: 飞书返回历史查询错误。
        """
        start = self.calculate_effective_start_timestamp(
            days=min(days, self.capabilities.max_message_history_days),
            since_ts=since_ts,
        )
        target = self.capabilities.get_effective_count(max_count)
        end_ms: int | None = None
        if before_id:
            response = await self._im.message.aget(
                GetMessageRequest.builder().message_id(before_id).build()
            )
            if not response.success():
                raise RuntimeError(
                    f"飞书历史上界消息读取失败（{response.code}）：{response.msg}"
                )
            items = response.data.items if response.data else None
            if (
                not items
                or items[0].chat_id != group_id
                or items[0].create_time is None
            ):
                raise RuntimeError("飞书历史查询的上界消息不在当前群或不可读取")
            end_ms = int(items[0].create_time)
            if end_ms < start * 1000:
                return []

        messages: list[UnifiedMessage] = []
        token = ""
        seen_tokens: set[str] = set()
        passed_anchor = False
        while len(messages) < target:
            builder = (
                ListMessageRequest.builder()
                .container_id_type("chat")
                .container_id(group_id)
                .start_time(str(start))
                .sort_type("ByCreateTimeDesc")
                .page_size(50)
            )
            if end_ms is not None:
                builder.end_time(str(end_ms // 1000 + 1))
            if token:
                builder.page_token(token)
            request = builder.build()
            # 旧版 SDK 未提供同名 builder 方法，开放平台仍支持这个查询参数。
            request.add_query("with_sender_name", "true")
            response = await self._im.message.alist(request)
            if not response.success() or response.data is None:
                if response.code in (99991672, 99991676):
                    self._log_profile_failure("群历史", response.code, response.msg)
                    raise RuntimeError(
                        f"飞书群历史读取失败（{response.code}）：权限不足，请核对已发布版本的群消息读取权限。"
                    )
                raise RuntimeError(
                    f"飞书群历史读取失败（{response.code}）：请核对群标识、入群状态和应用配置。"
                )
            page = response.data
            for message in page.items or []:
                if before_id and message.message_id == before_id:
                    passed_anchor = True
                    continue
                sender = message.sender
                if (
                    message.deleted
                    or not message.message_id
                    or not sender
                    or not sender.id
                ):
                    continue
                created_ms = int(message.create_time or 0)
                if created_ms < start * 1000:
                    continue
                # 同一毫秒可能有多条消息，以倒序列表中的游标位置区分先后。
                if end_ms is not None and (
                    created_ms > end_ms or (created_ms == end_ms and not passed_anchor)
                ):
                    continue
                contents = _message_contents(message)
                if not contents:
                    continue
                if message.parent_id:
                    contents = (MessageContent(MessageContentType.REPLY), *contents)
                # 兼容 SDK 中尚未声明 sender_name 字段的版本。
                sender_name = getattr(sender, "sender_name", None)
                open_bot_id = getattr(sender, "open_bot_id", None)
                if (
                    self._app_id
                    and sender.id == self._app_id
                    and isinstance(open_bot_id, str)
                ):
                    self._open_id = open_bot_id
                # 本机机器人的应用 ID 在新旧 SDK 中都有，其他应用沿用可用的 Open ID。
                sender_id = (
                    open_bot_id
                    if sender.sender_type == "app"
                    and sender.id not in self.bot_self_ids
                    and isinstance(open_bot_id, str)
                    and open_bot_id
                    else sender.id
                )
                messages.append(
                    UnifiedMessage(
                        message_id=message.message_id,
                        sender_id=sender_id,
                        sender_name=sender_name
                        if isinstance(sender_name, str) and sender_name
                        else sender_id,
                        group_id=group_id,
                        text_content="".join(part.text for part in contents).strip(),
                        contents=contents,
                        timestamp=created_ms // 1000,
                        platform=self.platform_name,
                        reply_to_id=message.parent_id,
                    )
                )
                if len(messages) == target:
                    break
            if len(messages) == target or not page.has_more:
                break
            if not page.page_token or page.page_token in seen_tokens:
                raise RuntimeError("飞书群历史分页游标未前进，消息记录不完整")
            token = page.page_token
            seen_tokens.add(token)
        if (
            not self._open_id
            and self._app_id
            and any(
                "/" in msg.text_content
                and any(part.type == MessageContentType.AT for part in msg.contents)
                for msg in messages
            )
        ):
            await self._lookup_open_id()
        if self._open_id and self._open_id not in self.bot_self_ids:
            self.bot_self_ids.append(self._open_id)
        if any(message.sender_name == message.sender_id for message in messages):
            names = {
                member.user_id: member.nickname
                for member in await self.get_member_list(group_id)
            }
            messages = [
                replace(message, sender_name=names[message.sender_id])
                if message.sender_name == message.sender_id
                and message.sender_id in names
                else message
                for message in messages
            ]
        return list(reversed(messages))

    async def _lookup_open_id(self) -> None:
        """旧宿主没有机器人 open_id 时，按需查询本应用，失败后稍候再试。"""
        if monotonic() < self._next_identity_lookup:
            return
        self._next_identity_lookup = monotonic() + 300
        request = (
            BaseRequest.builder()
            .http_method(HttpMethod.GET)
            .uri("/open-apis/bot/v3/info")
            .token_types({AccessTokenType.TENANT})
            .build()
        )
        try:
            response = await self.bot.arequest(request)
            if not response.success() or not response.raw or not response.raw.content:
                return
            data: object = json.loads(response.raw.content)
        except _REQUEST_ERRORS:
            return
        except ValueError:
            return
        bot = data.get("bot") if is_string_mapping(data) else None
        uid = bot.get("open_id") if is_string_mapping(bot) else None
        if isinstance(uid, str) and uid.startswith("ou_"):
            self._open_id = uid

    async def check_group_access(self, group_id: str) -> str:
        """试读一条飞书群历史，丢弃内容并区分权限不足和空结果。

        Args:
            group_id: 当前实例已确认的群或频道标识。

        Returns:
            可确认的检测结果，缺少证据时不推断授权。

        Raises:
            Exception: 飞书客户端无法完成历史查询。
        """
        request = (
            ListMessageRequest.builder()
            .container_id_type("chat")
            .container_id(group_id)
            .sort_type("ByCreateTimeDesc")
            .page_size(1)
            .build()
        )
        response = await self._im.message.alist(request)
        if response.code in (99991672, 99991676):
            return "denied"
        if not response.success() or response.data is None:
            logger.warning(
                "飞书历史检测失败：实例=%s，错误码=%s", self.platform_id, response.code
            )
            return "unknown"
        items = response.data.items
        if items is None:
            return "unknown"
        if not items:
            return "history_empty"
        return "history_available" if items[0].message_id else "unknown"

    async def get_group_list(self) -> list[str]:
        """分页列出当前机器人所在的全部群聊。

        Returns:
            完整的飞书群 ID 列表。

        Raises:
            RuntimeError: 飞书群列表查询失败或未提供可继续翻页的游标。
        """
        groups: list[str] = []
        seen_tokens: set[str] = set()
        token = ""
        while True:
            request = ListChatRequest.builder().page_size(100)
            if token:
                request.page_token(token)
            response = await self._im.chat.alist(request.build())
            if not response.success() or response.data is None:
                raise RuntimeError(
                    f"飞书群列表读取失败（{response.code}）：{response.msg}"
                )
            groups.extend(
                item.chat_id for item in response.data.items or [] if item.chat_id
            )
            if not response.data.has_more:
                return groups
            if not response.data.page_token or response.data.page_token in seen_tokens:
                raise RuntimeError("飞书群列表分页游标未前进")
            token = response.data.page_token
            seen_tokens.add(token)

    async def get_group_info(self, group_id: str) -> UnifiedGroup | None:
        """读取飞书群资料。

        Args:
            group_id: 目标群 ID。

        Returns:
            统一格式的群资料，飞书拒绝查询时返回 None。
        """
        group = await self._get_chat(group_id)
        if group is None:
            return None
        return UnifiedGroup(
            group_id,
            group.name or group_id,
            owner_id=group.owner_id,
            description=group.description,
            platform=self.platform_name,
        )

    async def _get_chat(self, group_id: str) -> GetChatResponseBody | None:
        """读取群资料和头像共用的会话信息。

        Args:
            group_id: 目标群 ID。

        Returns:
            飞书返回的群资料，查询失败时为空。
        """
        try:
            response = await self._im.chat.aget(
                GetChatRequest.builder().chat_id(group_id).build()
            )
        except _REQUEST_ERRORS as exc:
            logger.debug("飞书群资料查询异常（%s）", type(exc).__name__)
            return None
        if not response.success():
            self._log_profile_failure("群资料", response.code, response.msg)
            return None
        return response.data

    def _log_profile_failure(
        self, operation: str, code: int | None, reason: str | None
    ) -> None:
        """记录可降级的资料查询；同一实例五分钟内只提示一次同类权限错误。

        Args:
            operation: 失败的资料查询操作名称。
            code: 飞书返回的业务错误码。
            reason: 飞书返回的错误原因。
        """
        if code in (99991672, 99991676):
            key = (operation, code)
            now = monotonic()
            if self._scope_warning_until.get(key, 0.0) > now:
                return
            self._scope_warning_until[key] = now + 300
            logger.warning(
                "飞书实例 %s 的%s查询权限不足（%s）：%s。请核对已发布版本的应用权限。",
                self.platform_id or "lark",
                operation,
                code,
                reason,
            )
        else:
            logger.debug("飞书%s查询被拒（%s）：%s", operation, code, reason)

    async def get_member_list(self, group_id: str) -> list[UnifiedMember]:
        """分页读取可见的群成员。

        Args:
            group_id: 目标群 ID。

        Returns:
            已读取的成员及昵称，权限不足时可为空或只包含已取得的页。
        """
        return list((await self._member_index(group_id)).values())

    async def _member_index(self, group_id: str) -> dict[str, UnifiedMember]:
        """复用群成员快照，并合并同一实例内的并发查询。

        Args:
            group_id: 当前机器人所在的飞书群 ID。

        Returns:
            按成员 open_id 索引的资料快照，可能只包含部分可见成员。
        """
        async with self._member_lock:
            cached = self._members.get(group_id)
            if cached and cached[0] > monotonic():
                return cached[1]
            members, complete = await self._fetch_members(group_id)
            # 短暂复用失败前拿到的成员，避免报告对每个缺失昵称重复整群翻页。
            self._members.pop(group_id, None)
            if len(self._members) >= 16:
                del self._members[next(iter(self._members))]
            ttl = 300 if complete else 5
            self._members[group_id] = (monotonic() + ttl, members)
            return members

    async def _fetch_members(
        self, group_id: str
    ) -> tuple[dict[str, UnifiedMember], bool]:
        """分页读取当前机器人可见的群成员。

        Args:
            group_id: 目标飞书群 ID。

        Returns:
            按 open_id 索引的成员资料及名单是否完整的标记。
        """
        members: dict[str, UnifiedMember] = {}
        seen_tokens: set[str] = set()
        token = ""
        while True:
            request = (
                GetChatMembersRequest.builder()
                .chat_id(group_id)
                .member_id_type("open_id")
                .page_size(100)
            )
            if token:
                request.page_token(token)
            try:
                response = await self._im.chat_members.aget(request.build())
            except _REQUEST_ERRORS as exc:
                logger.debug("飞书群成员查询异常（%s）", type(exc).__name__)
                return members, False
            page = response.data
            if not response.success():
                self._log_profile_failure("群成员", response.code, response.msg)
                return members, False
            if page is None:
                logger.debug("飞书群成员查询成功，接口未返回成员列表")
                return members, False
            for item in page.items or []:
                if item.member_id:
                    members[item.member_id] = UnifiedMember(
                        item.member_id, item.name or item.member_id
                    )
            # 旧版飞书 SDK 没有该字段。返回名单受群安全策略限制时，只短期复用已读成员。
            if getattr(page, "trigger_security_conf_limit", False):
                logger.debug("飞书群成员名单受群安全策略限制，仅保留已读取的成员")
                return members, False
            if not page.has_more:
                return members, True
            if not page.page_token or page.page_token in seen_tokens:
                return members, False
            token = page.page_token
            seen_tokens.add(token)

    async def get_group_member_list(self, group_id: str) -> list[UnifiedMember] | None:
        """读取群资料接口使用的成员列表。

        Args:
            group_id: 目标群 ID。

        Returns:
            当前机器人可见的群成员。
        """
        return await self.get_member_list(group_id)

    async def get_member_info(
        self, group_id: str, user_id: str
    ) -> UnifiedMember | None:
        """在目标群中查找成员。

        Args:
            group_id: 目标群 ID。
            user_id: 成员的 open_id。

        Returns:
            匹配的成员资料，未找到时返回 None。
        """
        return (await self._member_index(group_id)).get(user_id)

    async def get_user_avatar_url(self, user_id: str, size: int = 100) -> str | None:
        """查询成员头像链接。

        Args:
            user_id: 成员 ID。
            size: 期望的头像尺寸。

        Returns:
            通讯录可见成员的头像链接；无权限或无头像时为空。
        """
        if not user_id.startswith("ou_"):
            logger.debug("飞书成员头像跳过查询：需要用户 open_id")
            return None
        if self.bot.contact is None:
            logger.debug("飞书成员头像跳过查询：通讯录客户端未初始化")
            return None
        request = GetUserRequest.builder().user_id_type("open_id").user_id(user_id)
        try:
            response = await self.bot.contact.v3.user.aget(request.build())
        except _REQUEST_ERRORS as exc:
            if isinstance(exc, ObtainAccessTokenException):
                self._log_profile_failure("成员头像鉴权", exc.code, exc.msg)
            else:
                logger.debug("飞书成员头像查询异常（%s）", type(exc).__name__)
            return None
        if not response.success():
            self._log_profile_failure("成员头像", response.code, response.msg)
            return None
        user = response.data.user if response.data else None
        avatar = user.avatar if user else None
        if avatar is None:
            logger.debug(
                "飞书成员头像查询成功，接口未返回头像字段；可核对用户基本信息字段权限"
            )
            return None
        sizes = (
            (72, avatar.avatar_72),
            (240, avatar.avatar_240),
            (640, avatar.avatar_640),
        )
        for width, url in sizes:
            if width >= size and url:
                return url
        url = (
            avatar.avatar_origin
            or avatar.avatar_640
            or avatar.avatar_240
            or avatar.avatar_72
        )
        if not url:
            logger.debug("飞书成员头像查询成功，所有尺寸的图片地址均为空")
        return url

    async def get_user_avatar_data(self, user_id: str, size: int = 100) -> str | None:
        """查询成员头像数据。

        Args:
            user_id: 成员 ID。
            size: 期望的头像尺寸。

        Returns:
            可内嵌的头像数据，头像不可读取时为空。
        """
        url = await self.get_user_avatar_url(user_id, size)
        if not url:
            return None
        try:
            async with self.avatar_downloads.session().get(url) as response:
                response.raise_for_status()
                mime = response.content_type
                if not mime.startswith("image/"):
                    logger.debug("飞书成员头像下载失败：响应类型为 %s", mime)
                    return None
                content = await response.read()
        except aiohttp.ClientResponseError as exc:
            logger.debug("飞书成员头像下载失败：HTTP %s", exc.status)
            return None
        except (aiohttp.ClientError, TimeoutError) as exc:
            logger.debug("飞书成员头像下载失败（%s）", type(exc).__name__)
            return None
        if not content:
            logger.debug("飞书成员头像下载失败：响应为空")
            return None
        return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"

    async def get_group_avatar_url(self, group_id: str, size: int = 100) -> str | None:
        """查询群头像链接。

        Args:
            group_id: 目标群 ID。
            size: 期望的头像尺寸。

        Returns:
            群资料中的头像链接；飞书提供单一尺寸。
        """
        group = await self._get_chat(group_id)
        return group.avatar if group else None

    async def batch_get_avatar_urls(
        self, user_ids: list[str], size: int = 100
    ) -> dict[str, str | None]:
        """按用户 ID 返回头像查询结果。

        Args:
            user_ids: 要查询的成员 ID。
            size: 期望的头像尺寸。

        Returns:
            各成员 ID 对应的头像链接，不可见的成员为空。
        """

        async def lookup(uid: str) -> tuple[str, str | None]:
            async with self._avatar_limit:
                return uid, await self.get_user_avatar_url(uid, size)

        return dict(
            await asyncio.gather(*(lookup(uid) for uid in dict.fromkeys(user_ids)))
        )

    async def send_text_report(
        self, group_id: str, content: str, fallback_content: str | None = None
    ) -> bool:
        """发送纯文本报告，只有超过飞书消息大小限制时才分段。

        Args:
            group_id: 目标飞书群 ID。
            content: 待发送的报告正文。
            fallback_content: 平台通用接口提供的备用正文，飞书已使用纯文本。

        Returns:
            正文非空且每个分段均发送成功时为 True。
        """
        for chunk in _text_chunks(content):
            if not await self.send_text(group_id, chunk):
                return False
        return bool(content)

    async def _send(
        self,
        group_id: str,
        body: _TextBody | _ImageBody | _FileBody,
        *,
        reply_to: str | None = None,
        caption: str = "",
    ) -> bool:
        """按内容类型发送消息并检查飞书回执。

        Args:
            group_id: 目标飞书群 ID。
            body: 正文或已上传的图片、文件标识。
            reply_to: 要回复的消息 ID。
            caption: 随图片一起发送的说明。

        Returns:
            飞书是否接受整条消息。
        """
        payload: object = body
        if "text" in body:
            msg_type = "text"
        elif "file_key" in body:
            msg_type = "file"
        elif caption:
            msg_type = "post"
            rows = [
                [{"tag": "img", "image_key": body["image_key"]}],
                [{"tag": "text", "text": caption}],
            ]
            payload = {"zh_cn": {"title": "", "content": rows}}
        else:
            msg_type = "image"
        content = json.dumps(payload, ensure_ascii=False)
        try:
            if reply_to:
                response = await self._im.message.areply(
                    ReplyMessageRequest.builder()
                    .message_id(reply_to)
                    .request_body(
                        ReplyMessageRequestBody.builder()
                        .msg_type(msg_type)
                        .content(content)
                        .build()
                    )
                    .build()
                )
            else:
                response = await self._im.message.acreate(
                    CreateMessageRequest.builder()
                    .receive_id_type("chat_id")
                    .request_body(
                        CreateMessageRequestBody.builder()
                        .receive_id(group_id)
                        .msg_type(msg_type)
                        .content(content)
                        .build()
                    )
                    .build()
                )
        except _REQUEST_ERRORS as exc:
            logger.warning("飞书消息发送失败（%s）", type(exc).__name__)
            return False
        if not response.success():
            logger.warning("飞书报告发送失败（%s）：%s", response.code, response.msg)
        return response.success()

    async def send_text(
        self, group_id: str, text: str, reply_to: str | None = None
    ) -> bool:
        """发送群文本或回复指定消息。

        Args:
            group_id: 目标群 ID。
            text: 消息正文。
            reply_to: 要回复的消息 ID。

        Returns:
            飞书是否接受消息。
        """
        return await self._send(group_id, {"text": text}, reply_to=reply_to)

    async def send_image(
        self, group_id: str, image_path: str, caption: str = ""
    ) -> bool:
        """上传图片并将图片及可选说明投递为同一条群消息。

        Args:
            group_id: 目标群 ID。
            image_path: AstrBot 可读取的图片路径或地址。
            caption: 随图片发送的说明。

        Returns:
            上传和消息投递均成功时返回 True。
        """
        try:
            image_file = await Image(file=image_path).convert_to_file_path()
        except Exception as exc:
            # AstrBot 的图片转换接口也会对无效图片抛出普通 Exception。
            logger.warning("飞书报告图片读取失败（%s）", type(exc).__name__)
            return False
        try:
            with Path(image_file).open("rb") as file:
                response = await self._im.image.acreate(
                    CreateImageRequest.builder()
                    .request_body(
                        CreateImageRequestBody.builder()
                        .image_type("message")
                        .image(file)
                        .build()
                    )
                    .build()
                )
        except _REQUEST_ERRORS as exc:
            logger.warning("飞书报告图片上传失败（%s）", type(exc).__name__)
            return False
        if not response.success() or not response.data or not response.data.image_key:
            logger.warning(
                "飞书报告图片上传失败（%s）：%s", response.code, response.msg
            )
            return False
        return await self._send(
            group_id, {"image_key": response.data.image_key}, caption=caption
        )

    async def send_file(
        self, group_id: str, file_path: str, filename: str | None = None
    ) -> bool:
        """上传报告文件并发送到群。

        Args:
            group_id: 目标群 ID。
            file_path: 本地文件路径。
            filename: 飞书中显示的文件名，默认使用原名。

        Returns:
            上传和消息投递均成功时返回 True。
        """
        path = Path(file_path)
        try:
            with path.open("rb") as file:
                response = await self._im.file.acreate(
                    CreateFileRequest.builder()
                    .request_body(
                        CreateFileRequestBody.builder()
                        .file_type("stream")
                        .file_name(filename or path.name)
                        .file(file)
                        .build()
                    )
                    .build()
                )
        except _REQUEST_ERRORS as exc:
            logger.warning("飞书报告文件上传失败（%s）", type(exc).__name__)
            return False
        if not response.success() or not response.data or not response.data.file_key:
            logger.warning(
                "飞书报告文件上传失败（%s）：%s", response.code, response.msg
            )
            return False
        return await self._send(group_id, {"file_key": response.data.file_key})
