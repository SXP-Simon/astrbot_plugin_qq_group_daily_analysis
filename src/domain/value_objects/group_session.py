"""群聊会话身份，供分析、任务互斥和持久化共同使用。"""

from dataclasses import dataclass


def lark_chat_id(session_id: str) -> str | None:
    """从飞书群会话或 AstrBot 的「成员%群」独立会话中取出完整群 ID。"""
    chat_id = session_id.rsplit("%", 1)[-1]
    return chat_id if chat_id.startswith("oc_") and len(chat_id) > 3 else None


@dataclass(frozen=True, order=True)
class GroupSession:
    """以真实平台实例 ID 和原始群标识定位会话。

    实例别名由接入边界解析；领域对象不负责选择机器人。
    空平台仅表示尚未归属的旧数据或明确的群级共享保护。
    """

    platform_id: str
    group_id: str
