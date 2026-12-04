"""群聊会话身份，供分析、任务互斥和持久化共同使用。"""

from dataclasses import dataclass


def lark_chat_id(session_id: str) -> str | None:
    """从普通或独立会话中取出飞书群 ID。

    Args:
        session_id: 群 ID 或 AstrBot 的「成员%群」会话标识。

    Returns:
        完整的飞书群 ID，其他会话返回 None。
    """
    chat_id = session_id.rsplit("%", 1)[-1]
    return chat_id if chat_id.startswith("oc_") and len(chat_id) > 3 else None


def canonical_group_target(target: str) -> str:
    """飞书独立会话按群管理，保留平台实例前缀及其他平台的原始会话。

    Args:
        target: 纯群 ID 或包含平台实例前缀的 AstrBot 会话标识。

    Returns:
        供群名单保存和查询使用的会话标识。
    """
    prefix, separator, session = target.rpartition(":")
    return prefix + separator + (lark_chat_id(session) or session)


@dataclass(frozen=True, order=True)
class GroupSession:
    """以真实平台实例 ID 和原始群标识定位会话。

    实例别名由接入边界解析；领域对象不负责选择机器人。
    空平台仅表示尚未归属的旧数据或明确的群级共享保护。
    """

    platform_id: str
    group_id: str
