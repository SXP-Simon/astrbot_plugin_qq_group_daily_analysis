"""
消息清理服务 - 领域层
负责过滤掉机器人消息、指令、技术性内容（如原始表情代码）及敏感内容。
"""

from __future__ import annotations

import re
from dataclasses import replace

from ..value_objects.unified_message import (
    MessageContent,
    MessageContentType,
    UnifiedMessage,
)

# Discord 自定义表情正则 <:name:id> 或 <a:name:id>
_DISCORD_CUSTOM_EMOJI_PATTERN = re.compile(r"<a?:.+?:\d+>")
# 指令匹配正则：匹配以 / 开头，或者以 @某人 / 开头的消息
_COMMAND_PATTERN = re.compile(r"^\s*(?:<@\d+>\s+)?/")


class MessageCleanerService:
    """消息清理服务"""

    def clean_messages(
        self,
        messages: list[UnifiedMessage],
        bot_self_ids: list[str] | None = None,
        filter_commands: bool = True,
    ) -> list[UnifiedMessage]:
        """
        清理并过滤消息列表。

        Args:
            messages: 原始统一格式消息列表
            bot_self_ids: 机器人自身的 ID 列表
            filter_commands: 是否过滤指令消息

        Returns:
            清理后的消息列表
        """
        bot_ids = set(bot_self_ids or [])
        cleaned_list: list[UnifiedMessage] = []

        for msg in messages:
            # 1. 过滤机器人发送的消息
            if msg.sender_id in bot_ids:
                continue

            # 结构化提及可位于命令前面；遇到正文或附件就停止跳过。
            if filter_commands:
                first = next(
                    (
                        part
                        for part in msg.contents
                        if part.type != MessageContentType.AT
                        and (part.type != MessageContentType.TEXT or part.text.strip())
                    ),
                    None,
                )
                if _COMMAND_PATTERN.match(msg.text_content) or (
                    first
                    and first.type == MessageContentType.TEXT
                    and first.text.lstrip().startswith("/")
                ):
                    continue

            # 3. 清理消息内容中的技术性噪音
            cleaned_contents: list[MessageContent] = []
            has_meaningful_content = False

            for content in msg.contents:
                if content.type == MessageContentType.TEXT:
                    text = content.text or ""

                    # 移除 Discord 原始表情代码
                    text = _DISCORD_CUSTOM_EMOJI_PATTERN.sub("", text)

                    # 移除 @mentions 文本 (e.g. <@123456>)
                    text = re.sub(r"<@\d+>", "", text)

                    # 富文本的分段可能只是样式或换行，只在拼完整条消息后裁剪。
                    if text:
                        cleaned_contents.append(
                            MessageContent(type=MessageContentType.TEXT, text=text)
                        )
                        if text.strip():
                            has_meaningful_content = True
                else:
                    # 其他类型（图片、回复等）暂时保留，但由后续分析器决定是否使用
                    cleaned_contents.append(content)
                    if content.type != MessageContentType.REPLY:
                        has_meaningful_content = True

            # 4. 如果清理后仍有内容，则保留消息
            if has_meaningful_content:
                # 重新合成 text_content 用于 LLM 分析
                new_text_content = "".join(
                    [
                        c.text or ""
                        for c in cleaned_contents
                        if c.type in (MessageContentType.TEXT, MessageContentType.AT)
                    ]
                ).strip()

                # 使用 replace 创建新实例（Frozen dataclass 必须如此）
                new_msg = replace(
                    msg, contents=tuple(cleaned_contents), text_content=new_text_content
                )
                cleaned_list.append(new_msg)

        return cleaned_list
