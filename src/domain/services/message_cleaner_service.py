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
_DISCORD_MENTION = re.compile(r"<@!?(\d+)>")


def message_bot_ids(configured: list[str], detected: list[str]) -> list[str]:
    """合并配置和本机器人实例的身份，供各分析入口共同使用。

    Args:
        configured: 管理员为消息过滤配置的补充 ID。
        detected: 当前机器人实例检测到的自身 ID。

    Returns:
        按首次出现顺序去重的机器人 ID。
    """
    return list(dict.fromkeys([*configured, *detected]))


def is_command(message: UnifiedMessage, bot_ids: set[str]) -> bool:
    """识别直接命令或明确发给本机器人的命令，忽略引用段和前导空白。

    Args:
        message: 已统一成消息段的群聊消息。
        bot_ids: 当前机器人实例和配置提供的 ID。

    Returns:
        正文直接以斜杠开头，或在提及本机器人后出现斜杠时为 True。
    """
    for part in message.contents:
        if part.type == MessageContentType.REPLY:
            continue
        if part.type == MessageContentType.AT:
            if part.at_user_id in bot_ids:
                continue
            return False
        if part.type != MessageContentType.TEXT:
            return False
        text = part.text.lstrip()
        if not text:
            continue
        mention = _DISCORD_MENTION.match(text)
        if mention and mention[1] in bot_ids:
            text = text[mention.end() :].lstrip()
            if not text:
                continue
        return text.startswith("/")
    return message.text_content.lstrip().startswith("/")


class MessageCleanerService:
    """消息清理服务"""

    def clean_messages(
        self,
        messages: list[UnifiedMessage],
        bot_self_ids: list[str] | None = None,
        filter_commands: bool = True,
        *,
        filter_bot_messages: bool = True,
    ) -> list[UnifiedMessage]:
        """
        清理并过滤消息列表。

        Args:
            messages: 原始统一格式消息列表
            bot_self_ids: 机器人自身的 ID 列表
            filter_commands: 是否过滤指令消息
            filter_bot_messages: 是否排除机器人的普通发言

        Returns:
            清理后的消息列表
        """
        bot_ids = set(bot_self_ids or [])
        cleaned_list: list[UnifiedMessage] = []

        for msg in messages:
            # 1. 过滤机器人发送的消息
            if filter_bot_messages and msg.sender_id in bot_ids:
                continue

            # 2. 在清理提及或引用之前识别命令，保留判断命令对象所需的信息。
            if filter_commands and is_command(msg, bot_ids):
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
                    text = re.sub(r"<@!?(\d+)>(?=\s*/)", r"@[\1]", text)
                    text = _DISCORD_MENTION.sub("", text)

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
