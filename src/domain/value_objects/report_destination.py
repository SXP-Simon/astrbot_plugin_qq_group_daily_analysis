"""日报收件会话及投递规则格式。"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from .group_session import GroupSession, canonical_group_target

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True)
class ReportDestination:
    """用实际机器人实例和目标会话标识定位收件人。"""

    platform_id: str
    session_id: str
    private: bool

    @property
    def address(self) -> str:
        """返回供任务日志使用的收件地址。"""
        kind = "FriendMessage" if self.private else "GroupMessage"
        return f"{self.platform_id}:{kind}:{self.session_id}"


def parse_report_routes(value: object) -> dict[GroupSession, ReportDestination]:
    """解析并校验来源群到收件会话的一对一规则。

    Args:
        value: 配置中的规则列表。
    Returns:
        按来源群索引的收件会话。
    Raises:
        ValueError: 规则格式无效或来源群重复。
    """
    if not isinstance(value, list):
        raise ValueError("日报投递规则必须是列表")

    routes: dict[GroupSession, ReportDestination] = {}
    for index, rule in enumerate(cast("Sequence[object]", value), 1):
        if not isinstance(rule, str) or rule.count("=>") != 1:
            raise ValueError(f"第 {index} 条日报投递规则需要填写「来源 => 收件地址」")
        source, destination = (part.strip() for part in rule.split("=>"))
        source_parts = canonical_group_target(source).split(":", 2)
        target_parts = canonical_group_target(destination).split(":", 2)
        if (
            len(source_parts) != 3
            or len(target_parts) != 3
            or source_parts[1] != "GroupMessage"
            or target_parts[1] not in {"GroupMessage", "FriendMessage"}
            or any(
                not part or any(char.isspace() for char in part)
                for part in (*source_parts, *target_parts)
            )
        ):
            raise ValueError(f"第 {index} 条日报投递规则的会话地址无效")
        source_session = GroupSession(source_parts[0], source_parts[2])
        if source_session in routes:
            raise ValueError(f"第 {index} 条日报投递规则的来源群重复")
        routes[source_session] = ReportDestination(
            target_parts[0], target_parts[2], target_parts[1] == "FriendMessage"
        )
    return routes
