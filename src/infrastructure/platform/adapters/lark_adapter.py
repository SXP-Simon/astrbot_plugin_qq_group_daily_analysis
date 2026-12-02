"""飞书群历史与报告发送适配器。"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from astrbot.api.message_components import Image
from lark_oapi import Client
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
    from lark_oapi.api.im.v1 import Message
    from lark_oapi.api.im.v1.version import V1

    from ....domain.value_objects.platform_capabilities import PlatformCapabilities


def _message_contents(message: Message) -> tuple[MessageContent, ...]:
    """提取文本与平台可以识别的附件类型。"""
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

    names = {m.key: f"@{m.name}" for m in message.mentions or [] if m.key and m.name}
    if message.msg_type == "text":
        text = body.get("text")
        if not isinstance(text, str):
            return ()
        text = re.sub(r"@_user_\d+", lambda m: names.get(m[0], m[0]), text)
        return (MessageContent(type=MessageContentType.TEXT, text=text),)

    rows = body.get("content")
    parts: list[MessageContent] = []
    title = body.get("title")
    if isinstance(title, str) and title:
        parts.append(MessageContent(type=MessageContentType.TEXT, text=title + "\n"))
    if is_object_list(rows):
        for row in rows:
            if not is_object_list(row):
                continue
            for item in row:
                if not is_string_mapping(item):
                    continue
                text = item.get("text")
                if item.get("tag") == "at":
                    user = item.get("user_name") or item.get("user_id")
                    if isinstance(user, str):
                        text = names.get(user, f"@{user}")
                if isinstance(text, str):
                    parts.append(
                        MessageContent(type=MessageContentType.TEXT, text=text)
                    )
                elif item.get("tag") == "img":
                    parts.append(MessageContent(type=MessageContentType.IMAGE))
            parts.append(MessageContent(type=MessageContentType.TEXT, text="\n"))
    return tuple(parts)


class LarkAdapter(PlatformAdapter[Client]):
    """通过 AstrBot 中当前机器人的飞书 SDK 读取群聊并发送报告。"""

    platform_name = "lark"

    @property
    def _im(self) -> V1:
        if self.bot.im is None:
            raise RuntimeError("飞书消息 API 客户端尚未初始化")
        return self.bot.im.v1

    def _init_capabilities(self) -> PlatformCapabilities:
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
                sender_id = (
                    open_bot_id
                    if sender.sender_type == "app"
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
            if not page.has_more or not page.page_token or page.page_token == token:
                break
            token = page.page_token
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
        """列出当前飞书机器人加入的群聊。"""
        groups: list[str] = []
        token = ""
        while True:
            request = ListChatRequest.builder().page_size(100)
            if token:
                request.page_token(token)
            response = await self._im.chat.alist(request.build())
            if not response.success() or response.data is None:
                logger.warning(
                    "飞书群列表读取失败（%s）：%s", response.code, response.msg
                )
                return groups
            groups.extend(
                item.chat_id for item in response.data.items or [] if item.chat_id
            )
            if (
                not response.data.has_more
                or not response.data.page_token
                or response.data.page_token == token
            ):
                return groups
            token = response.data.page_token

    async def get_group_info(self, group_id: str) -> UnifiedGroup | None:
        """读取飞书群名称与基本资料。"""
        response = await self._im.chat.aget(
            GetChatRequest.builder().chat_id(group_id).build()
        )
        if not response.success() or response.data is None:
            return None
        group = response.data
        return UnifiedGroup(
            group_id,
            group.name or group_id,
            owner_id=group.owner_id,
            description=group.description,
            platform=self.platform_name,
        )

    async def get_member_list(self, group_id: str) -> list[UnifiedMember]:
        """分页读取群成员昵称。"""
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
        return await self.get_member_list(group_id)

    async def get_member_info(
        self, group_id: str, user_id: str
    ) -> UnifiedMember | None:
        return next(
            (
                member
                for member in await self.get_member_list(group_id)
                if member.user_id == user_id
            ),
            None,
        )

    async def get_user_avatar_url(self, user_id: str, size: int = 100) -> str | None:
        return None

    async def get_user_avatar_data(self, user_id: str, size: int = 100) -> str | None:
        return None

    async def get_group_avatar_url(self, group_id: str, size: int = 100) -> str | None:
        return None

    async def batch_get_avatar_urls(
        self, user_ids: list[str], size: int = 100
    ) -> dict[str, str | None]:
        return dict.fromkeys(user_ids)

    async def _send(
        self,
        group_id: str,
        msg_type: str,
        body: dict[str, str],
        reply_to: str | None = None,
    ) -> bool:
        content = json.dumps(body, ensure_ascii=False)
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
        return await self._send(group_id, "text", {"text": text}, reply_to)

    async def send_image(
        self, group_id: str, image_path: str, caption: str = ""
    ) -> bool:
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
        if not await self._send(
            group_id, "image", {"image_key": response.data.image_key}
        ):
            return False
        if caption:
            await self.send_text(group_id, caption)
        return True

    async def send_file(
        self, group_id: str, file_path: str, filename: str | None = None
    ) -> bool:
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
        return await self._send(group_id, "file", {"file_key": response.data.file_key})
