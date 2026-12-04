"""将统一消息提取为模型输入，集中处理跨平台身份及消息关系。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING

from ....domain.value_objects.unified_message import MessageContentType

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from ....domain.value_objects.unified_message import (
        AnalysisTextMessage,
        UnifiedMessage,
    )


def extract_analysis_messages(
    messages: Sequence[UnifiedMessage],
    *,
    use_card: bool,
    bot_self_ids: Collection[str],
) -> list[AnalysisTextMessage]:
    """为话题、金句和聊天质量提供一致的文本输入。

    Args:
        messages: 已清洗的统一消息，保留原始发送者 ID 与消息关系。
        use_card: 是否优先使用群名片，否则优先使用昵称。
        bot_self_ids: 需要排除的机器人 ID。

    Returns:
        正文、发送者和回复关系分开保存；仅有回复关系的消息也会保留。
        提及使用内容段中的展示文字或成员引用，图片和平台原始载荷不进入提示词。
    """
    bot_ids = set(bot_self_ids)
    result: list[AnalysisTextMessage] = []
    for message in messages:
        if message.sender_id in bot_ids:
            continue

        parts: list[str] = []
        for content in message.contents:
            if content.type == MessageContentType.TEXT:
                parts.append(content.text)
            elif content.type == MessageContentType.AT:
                if content.text:
                    parts.append(content.text)
                elif content.at_user_id:
                    parts.append(f" @[{content.at_user_id}] ")
        # 旧快照可能只保存文本；有文本段时以消息段为准，避免正文重复。
        if not any(
            content.type == MessageContentType.TEXT
            or (content.type == MessageContentType.AT and content.text)
            for content in message.contents
        ):
            parts.insert(0, message.text_content)
        text = "".join(parts).strip()
        if text.startswith("/"):
            continue
        text = text.replace("\n", " ").replace("\r", " ").replace("\t", " ")
        text = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", text).strip()
        if not text and not message.reply_to_id:
            continue

        result.append(
            {
                "time": datetime.fromtimestamp(message.timestamp).strftime("%H:%M"),
                "sender": message.get_display_name(use_card=use_card),
                "content": text,
                "user_id": message.sender_id,
                "message_id": message.message_id,
                "reply_to_id": message.reply_to_id,
            }
        )
    return result


def format_analysis_transcript(
    messages: Sequence[AnalysisTextMessage], *, use_names: bool = False
) -> str:
    """用本批次的短编号串起回复关系，冒号后只保留群友原话。

    Args:
        messages: 本次实际交给模型的消息。
        use_names: 是否用显示名标注发言者，默认使用用户 ID。

    Returns:
        逐行排列的聊天记录。即使原消息不在本批次，回复同一消息也共用编号。
    """
    refs: dict[str, int] = {}
    for message in messages:
        if parent := message.get("reply_to_id"):
            refs.setdefault(parent, len(refs) + 1)

    lines: list[str] = []
    for message in messages:
        header = f"[{message['time']}]"
        if number := refs.get(message.get("message_id", "")):
            header += f" [消息#{number}]"
        if parent := message.get("reply_to_id"):
            header += f" [回复#{refs[parent]}]"
        sender = message["sender"] if use_names else message["user_id"]
        lines.append(f"{header} [{sender}]: {message['content']}")
    return "\n".join(lines)
