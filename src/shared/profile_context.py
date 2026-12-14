"""在并发任务间隔离本次触发的群与配置组。"""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from ..domain.value_objects.group_plan import Options


@dataclass(frozen=True)
class ProfileRun:
    sid: str
    options: Options | None


current_profile: ContextVar[ProfileRun | None] = ContextVar(
    "group_profile", default=None
)


@contextmanager
def profile_run(sid: str, options: Options | None = None) -> Generator[None]:
    """为本次分析及子任务绑定完整会话，退出时恢复调用方上下文。

    Args:
        sid: 机器人实例和群号构成的会话标识。
        options: 触发时刻的合并配置，手动运行时按会话解析。
    """
    token = current_profile.set(ProfileRun(sid, options))
    try:
        yield
    finally:
        current_profile.reset(token)
