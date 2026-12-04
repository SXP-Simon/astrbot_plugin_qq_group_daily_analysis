"""飞书群历史与报告发送适配器。"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, runtime_checkable

import aiohttp
import httpx
from astrbot.api.message_components import Image
from lark_oapi import Client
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
    from lark_oapi.api.im.v1 import GetChatResponseBody, Message
    from lark_oapi.api.im.v1.version import V1

    from ....domain.value_objects.platform_capabilities import PlatformCapabilities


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
    if isinstance(title, str) and title:
        parts.append(MessageContent(MessageContentType.TEXT, text=title + "\n"))
    if is_object_list(rows):
        for row in rows:
            if not is_object_list(row):
                continue
            for item in row:
                if not is_string_mapping(item):
                    continue
                if item.get("tag") == "at":
                    user = item.get("user_id")
                    if isinstance(user, str):
                        parts.append(
                            mentions.get(user)
                            or MessageContent(
                                MessageContentType.AT,
                                text=f"@{item.get('user_name') or user}",
                                at_user_id=user,
                            )
                        )
                elif item.get("tag") == "img":
                    parts.append(MessageContent(MessageContentType.IMAGE))
                else:
                    text = item.get("text")
                    if isinstance(text, str):
                        parts.append(MessageContent(MessageContentType.TEXT, text=text))
            parts.append(MessageContent(MessageContentType.TEXT, text="\n"))
    return tuple(parts)


class LarkAdapter(PlatformAdapter[Client]):
    """通过 AstrBot 中当前机器人的飞书 SDK 读取群聊并发送报告。"""

    platform_name = "lark"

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
            items = (
                response.data.items if response.success() and response.data else None
            )
            if (
                not items
                or items[0].chat_id != group_id
                or items[0].create_time is None
            ):
                raise RuntimeError("飞书历史查询的上界消息不在当前群或不可读取")
            end_ms = int(items[0].create_time)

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
                .page_size(min(50, target - len(messages)))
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
                raise RuntimeError(
                    f"飞书群历史读取失败（{response.code}）：{response.msg}"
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
                # 兼容 SDK 中尚未声明 sender_name 字段的版本。
                sender_name = getattr(sender, "sender_name", None)
                open_bot_id = getattr(sender, "open_bot_id", None)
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

    async def get_group_list(self) -> list[str]:
        """分页列出当前机器人所在的全部群聊。

        Returns:
            完整的飞书群 ID 列表。

        Raises:
            RuntimeError: 飞书群列表查询失败或未提供可继续翻页的游标。
        """
        groups: list[str] = []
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
            if not response.data.page_token or response.data.page_token == token:
                raise RuntimeError("飞书群列表分页游标未前进")
            token = response.data.page_token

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
        response = await self._im.chat.aget(
            GetChatRequest.builder().chat_id(group_id).build()
        )
        return response.data if response.success() else None

    async def get_member_list(self, group_id: str) -> list[UnifiedMember]:
        """分页读取可见的群成员。

        Args:
            group_id: 目标群 ID。

        Returns:
            已读取的成员及昵称，权限不足时可为空或只包含已取得的页。
        """
        members: list[UnifiedMember] = []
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
            response = await self._im.chat_members.aget(request.build())
            page = response.data
            if not response.success() or page is None:
                logger.debug(
                    "飞书群成员读取失败（%s）：%s", response.code, response.msg
                )
                return members
            members.extend(
                UnifiedMember(item.member_id, item.name or item.member_id)
                for item in page.items or []
                if item.member_id
            )
            if not page.has_more or not page.page_token or page.page_token == token:
                return members
            token = page.page_token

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
        return next(
            (
                member
                for member in await self.get_member_list(group_id)
                if member.user_id == user_id
            ),
            None,
        )

    async def get_user_avatar_url(self, user_id: str, size: int = 100) -> str | None:
        """查询成员头像链接。

        Args:
            user_id: 成员 ID。
            size: 期望的头像尺寸。

        Returns:
            通讯录可见成员的头像链接；无权限或无头像时为空。
        """
        if not user_id.startswith("ou_") or self.bot.contact is None:
            return None
        request = GetUserRequest.builder().user_id_type("open_id").user_id(user_id)
        try:
            response = await self.bot.contact.v3.user.aget(request.build())
        except httpx.RequestError:
            return None
        if not response.success() or not response.data or not response.data.user:
            return None
        avatar = response.data.user.avatar
        if avatar is None:
            return None
        sizes = (
            (72, avatar.avatar_72),
            (240, avatar.avatar_240),
            (640, avatar.avatar_640),
        )
        for width, url in sizes:
            if width >= size and url:
                return url
        return (
            avatar.avatar_origin
            or avatar.avatar_640
            or avatar.avatar_240
            or avatar.avatar_72
        )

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
            async with (
                aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=15), trust_env=True
                ) as session,
                session.get(url) as response,
            ):
                response.raise_for_status()
                mime = response.content_type
                if not mime.startswith("image/"):
                    return None
                content = await response.read()
        except (aiohttp.ClientError, TimeoutError):
            return None
        if not content:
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
        return {
            uid: await self.get_user_avatar_url(uid, size)
            for uid in dict.fromkeys(user_ids)
        }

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

        Raises:
            OSError: 读取待上传的图片失败。
        """
        image = Image(file=image_path)
        with Path(await image.convert_to_file_path()).open("rb") as file:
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

        Raises:
            OSError: 无法打开或读取本地文件。
        """
        path = Path(file_path)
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
        if not response.success() or not response.data or not response.data.file_key:
            logger.warning(
                "飞书报告文件上传失败（%s）：%s", response.code, response.msg
            )
            return False
        return await self._send(group_id, {"file_key": response.data.file_key})
