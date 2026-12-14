"""在并发任务之间隔离会话、来源及允许随任务保存的配置。"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from pydantic import Field, ValidationError

from ..domain.value_objects.group_plan import Options, PlanModel
from .type_guards import is_string_mapping

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from ..domain.value_objects.group_plan import Decision


class ProfileRun(PlanModel):
    """只保留允许按群设置的字段，认证信息、网络资源及权限不进入任务快照。"""

    sid: str
    options: Options | None = None
    provider_override: str | None = None
    template_override: str | None = None
    profiles: list[str] = Field(default_factory=list)
    sources: dict[str, str] = Field(default_factory=dict)

    @classmethod
    def capture(
        cls,
        sid: str,
        read_group: Callable[[str], dict[str, object]],
        decision: Decision | None = None,
    ) -> ProfileRun:
        """将继承项和显式覆盖合成一份独立的任务快照。

        Args:
            sid: 平台实例与群号组成的完整会话。
            read_group: 仅读取全局原始配置，避免递归解析。
            decision: 触发时刻已完成优先级判定的选择。

        Returns:
            可安全存入任务记录的配置。
        """
        values: dict[str, object] = {}
        for section in (
            "basic",
            "llm",
            "analysis_features",
            "incremental",
            "daily_comic",
        ):
            group = read_group(section)
            if is_string_mapping(group):
                for key in Options.model_fields:
                    if key in group and group[key] is not None:
                        values[key] = group[key]
        sources = dict.fromkeys(values, "插件默认")
        if decision:
            values.update(decision.options.model_dump(exclude_none=True))
            sources.update(decision.sources)
        try:
            options = Options.model_validate(values)
        except ValidationError as exc:
            # 历史全局值可能超出新编辑器范围，保留原读取逻辑，不让单一坏值阻止任务启动。
            for error in exc.errors():
                if error["loc"]:
                    key = str(error["loc"][0])
                    values.pop(key, None)
                    sources.pop(key, None)
            options = Options.model_validate(values)
        return cls(
            sid=sid,
            options=options,
            profiles=decision.profiles if decision else [],
            sources=sources,
        )


current_profile: ContextVar[ProfileRun | None] = ContextVar(
    "group_profile", default=None
)


@contextmanager
def profile_run(
    sid: str, options: Options | None = None, *, snapshot: ProfileRun | None = None
) -> Generator[None]:
    """为本次分析及子任务绑定完整会话，退出时恢复调用方上下文。

    Args:
        sid: 机器人实例和群号构成的会话标识。
        options: 触发时刻的合并配置，手动运行时按会话解析。
        snapshot: 调度或恢复时已经选定的参数及来源。

    Raises:
        ValueError: 快照来自其他平台或群聊。
    """
    if snapshot and snapshot.sid != sid:
        raise ValueError("分析配置快照与目标群聊不匹配")
    token = current_profile.set(snapshot or ProfileRun(sid=sid, options=options))
    try:
        yield
    finally:
        current_profile.reset(token)
