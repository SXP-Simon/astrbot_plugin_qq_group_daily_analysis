"""手动、定时和历史重绘共用的报告身份设置。"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from ...domain.value_objects.group_session import lark_chat_id
from ...domain.value_objects.platform_capabilities import ALPHANUMERIC_USER_ID_PLATFORMS

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ...domain.repositories.platform_adapter_repository import (
        PlatformAdapterProtocol,
    )


class ReportIdentity(TypedDict):
    """传给报告生成器的本次实例身份与资料查询。"""

    avatar_url_getter: Callable[[str], Awaitable[str | None]] | None
    nickname_getter: Callable[[str], Awaitable[str | None]] | None
    avatar_cache_namespace: str | None
    allow_alphanumeric_user_ids: bool
    rich_title_mentions: bool


def report_identity(
    adapter: PlatformAdapterProtocol | None, group_id: str, platform_id: str | None
) -> ReportIdentity:
    """绑定本次报告的资料查询，使用实例 ID 隔离头像缓存。

    Args:
        adapter: 对应机器人的适配器，缺失时仅使用历史快照中的昵称。
        group_id: 报告所属群。
        platform_id: 真实平台实例 ID。

    Returns:
        可直接传给图片及 HTML 生成器的身份设置。
    """
    platform = adapter.get_platform_name() if adapter else None
    is_lark = platform == "lark" or (
        not platform and lark_chat_id(group_id) is not None
    )

    async def avatar(user_id: str, size: int | None = None) -> str | None:
        """从当前机器人读取头像，为报告默认请求较小尺寸。

        Args:
            user_id: 需要展示头像的成员 ID。
            size: 可选的期望头像尺寸。

        Returns:
            适配器提供的头像地址，暂不可用时为 None。
        """
        return (
            await adapter.get_user_avatar_url(user_id, size=size or 40)
            if adapter
            else None
        )

    async def nickname(user_id: str) -> str | None:
        """只从本次报告所属群查询成员昵称。

        Args:
            user_id: 需要补全名称的成员 ID。

        Returns:
            群名片或昵称，资料不可用时为 None。
        """
        if adapter:
            member = await adapter.get_member_info(group_id, user_id)
            if member:
                return member.card or member.nickname
        return None

    return {
        "avatar_url_getter": avatar if adapter else None,
        "nickname_getter": nickname if adapter else None,
        "avatar_cache_namespace": platform_id,
        "allow_alphanumeric_user_ids": is_lark
        or platform in ALPHANUMERIC_USER_ID_PLATFORMS,
        "rich_title_mentions": is_lark,
    }
