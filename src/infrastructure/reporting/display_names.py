"""HTML 与原生图片报告共用的昵称展示规则。"""

import re
import unicodedata
from collections.abc import Mapping

from ...shared.type_guards import is_string_mapping


def resolve_lark_names(text: str, members: Mapping[str, object] | None) -> str:
    """将飞书纯文本栏位中的已知成员引用换成昵称。

    Args:
        text: 报告中的纯文本，可含裸 open_id 或方括号引用。
        members: 本次分析的成员信息。

    Returns:
        保留普通文本和未知引用的展示文字。
    """
    if not members or ("ou_" not in text and "cli_" not in text):
        return text

    def replace(match: re.Match[str]) -> str:
        uid = match[1] or match[2]
        if uid not in members:
            return match[0]
        profile = members[uid]
        name = (
            normalize_display_name(
                str(profile.get("nickname") or profile.get("name") or "")
            )
            if is_string_mapping(profile)
            else ""
        )
        return "群友" if is_placeholder_display_name(name, uid) else name

    return re.sub(
        r"\[((?:ou|cli)_[\w-]+)\]|(?<![\w-])((?:ou|cli)_[\w-]+)",
        replace,
        text,
        flags=re.ASCII,
    )


def normalize_display_name(name: str) -> str:
    """清理昵称中的控制字符与换行，不改动原始身份数据。

    Args:
        name: 平台昵称或分析结果中的发言人名称。

    Returns:
        合并空白后的展示名称；保留 Emoji 连接符、变体选择符和正常文字。
    """
    return " ".join(
        "".join(
            char
            for char in name
            if char.isspace() or unicodedata.category(char) != "Cc"
        ).split()
    )


def is_placeholder_display_name(name: str | None, user_id: str) -> bool:
    """判断展示名称是否为占位值。

    Args:
        name: 待判断的昵称字符串。
        user_id: 用户唯一标识。

    Returns:
        bool: 是否为占位名称。
    """
    if not name:
        return True
    normalized = str(name).strip()
    if not normalized:
        return True
    if normalized.lower() in {
        "unknown",
        "none",
        "null",
        "nil",
        "undefined",
    }:
        return True
    return normalized == str(user_id).strip()
