"""群聊计划、调试范围与 WebUI 契约。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

if TYPE_CHECKING:
    from datetime import datetime

Session = Annotated[str, Field(pattern=r"^[^:\s]+:GroupMessage:\S+$", max_length=512)]
Name = Annotated[str, Field(min_length=1, max_length=64)]
Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
Mode = Literal["traditional", "incremental"]


class PlanModel(BaseModel):
    """关闭隐式类型转换，避免把字符串误判为开关。"""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class Rule(PlanModel):
    """缺省或空值继承，空时间数组明确关闭定时。"""

    auto: bool | None = None
    times: list[Clock] | None = None
    mode: Mode | None = None
    batch: int | None = Field(default=None, ge=1, le=100000)
    immediate: bool | None = None


class Scope(PlanModel):
    name: Name
    members: list[Session] = Field(min_length=1)
    enabled: bool = True


class Plan(PlanModel):
    name: Name
    rule: Rule


class Binding(PlanModel):
    plan: str = ""
    rule: Rule = Field(default_factory=Rule)


class Book(PlanModel):
    scopes: dict[Name, Scope] = Field(default_factory=dict)
    plans: dict[Name, Plan] = Field(default_factory=dict)
    bindings: dict[Session, Binding] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        """禁止失效引用和同类重名。"""
        if any(b.plan and b.plan not in self.plans for b in self.bindings.values()):
            raise ValueError("仍有群使用待移除的计划")
        if len({p.name for p in self.plans.values()}) != len(self.plans) or len(
            {g.name for g in self.scopes.values()}
        ) != len(self.scopes):
            raise ValueError("范围或计划名称重复")
        return self


class Temporary(PlanModel):
    """启用时冻结成员，后续重命名、编辑范围不改变已确认的目标。"""

    name: Name
    members: list[Session] = Field(min_length=1)
    until: int
    slot: str = ""
    exclusive: bool = False
    pause: bool = False
    rule: Rule = Field(default_factory=Rule)


class State(PlanModel):
    revision: int = 0
    book: Book = Field(default_factory=Book)
    temporary: Temporary | None = None

    def active(self, at: datetime) -> Temporary | None:
        """按服务器时钟判定有效期，不依赖清理回调。"""
        return (
            self.temporary
            if self.temporary and at.timestamp() < self.temporary.until
            else None
        )


class Decision(PlanModel):
    allowed: bool
    auto: bool
    times: list[str]
    mode: Mode
    batch: int
    immediate: bool
    due: bool = False
    volume: bool = False
    paused: bool = False
    sources: dict[str, str] = Field(default_factory=dict)


class PlanRequest(PlanModel):
    """只有显式试跑请求可以选择投递。"""

    action: Literal["load", "status", "save", "preview", "activate", "restore", "trial"]
    revision: int = 0
    book: Book | None = None
    scope: str = ""
    kind: Literal["regular", "trial", "slot", "duration"] = "regular"
    at: str = ""
    until: str = ""
    rule: Rule = Field(default_factory=Rule)
    exclusive: bool = False
    pause: bool = False
    send: bool = False


class PreviewRow(PlanModel):
    sid: Session
    name: str
    online: bool
    running: bool
    regular: Decision
    effective: Decision
    selected: bool


class PlanResponse(PlanModel):
    state: State
    now: str
    until: str
    rows: list[PreviewRow]
    queued: list[str]
