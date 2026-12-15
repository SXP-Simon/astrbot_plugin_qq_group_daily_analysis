"""群聊计划、调试范围与 WebUI 契约。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


Provider = Annotated[str, Field(max_length=256)]
TemplateName = Annotated[
    str, Field(pattern=r"^[^/\\:\x00-\x1f]+$", min_length=1, max_length=128)
]
ListKind = Literal[
    "basic",
    "auto_analysis",
    "incremental",
    "daily_comic",
    "history_extra_groups",
    "history_only_groups",
    "history_excluded_groups",
]
Limit = Annotated[int, Field(ge=1, le=1000)]


class Options(PlanModel):
    """可按群覆盖的分析选项。缺省继承，空模型标识明确恢复自动选择。"""

    analysis_days: int | None = Field(default=None, ge=1, le=7)
    max_messages: int | None = Field(default=None, ge=1, le=100000)
    min_messages_threshold: int | None = Field(default=None, ge=0, le=100000)
    filter_bot_messages: bool | None = None
    llm_provider_id: Provider | None = None
    topic_provider_id: Provider | None = None
    user_title_provider_id: Provider | None = None
    golden_quote_provider_id: Provider | None = None
    quality_provider_id: Provider | None = None
    drawing_prompt_provider_id: Provider | None = None
    llm_retries: int | None = Field(default=None, ge=0, le=10)
    llm_backoff: int | None = Field(default=None, ge=0, le=120)
    llm_hard_timeout: int | None = Field(default=None, ge=0, le=3600)
    enable_streaming_llm_call: bool | None = None
    topic_analysis_enabled: bool | None = None
    user_title_analysis_enabled: bool | None = None
    golden_quote_analysis_enabled: bool | None = None
    chat_quality_analysis_enabled: bool | None = None
    max_topics: Limit | None = None
    max_user_titles: Limit | None = None
    max_golden_quotes: Limit | None = None
    keep_original_persona: bool | None = None
    use_plugin_specific_persona: bool | None = None
    plugin_specific_persona_id: Provider | None = None
    incremental_topics_per_batch: Limit | None = None
    incremental_quotes_per_batch: Limit | None = None
    enable_auto_daily_comic: bool | None = None
    enable_user_card: bool | None = None
    enable_runtime_metrics: bool | None = None
    enable_analysis_reply: bool | None = None
    show_report_caption: bool | None = None
    qq_official_show_overview: bool | None = None
    telegram_send_image_as_file: bool | None = None
    output_format: list[Literal["image", "text", "html"]] | None = Field(
        default=None, min_length=1, max_length=3
    )
    report_template: TemplateName | None = None
    report_template_pool: list[TemplateName] | None = Field(
        default=None, max_length=128
    )
    report_language: Literal["auto", "zh-Hans", "zh-Hant", "en", "ja"] | None = None
    profile_display_mode: Literal["mbti", "sbti", "acgti"] | None = None
    profile_image_size_mode: Literal["contain", "cover"] | None = None
    profile_image_opacity: float | None = Field(default=None, ge=0, le=1)
    incremental_fallback_enabled: bool | None = None
    llm_fallback_policy: Literal["default", "primary", "host", "off"] | None = None
    topic_prompt_scheme: Provider | None = None
    user_title_prompt_scheme: Provider | None = None
    golden_quote_v2_prompt_scheme: Provider | None = None
    quality_v2_prompt_scheme: Provider | None = None
    quality_summary_prompt_scheme: Provider | None = None
    comic_character_name: Provider | None = None
    random_daily_comic_character: bool | None = None
    comic_style_name: Provider | None = None
    comic_style_mode: (
        Literal[
            "fixed",
            "sequential",
            "daily_sequential",
            "random",
            "daily_random",
            "shuffle",
        ]
        | None
    ) = None
    comic_style_scope: Literal["global", "group"] | None = None
    enable_group_file_upload: bool | None = None
    group_file_folder: Provider | None = None
    enable_group_album_upload: bool | None = None
    group_album_name: Provider | None = None
    group_album_strict_mode: bool | None = None
    enable_comic_album_upload: bool | None = None
    comic_album_name: Provider | None = None
    html_only_url: bool | None = None

    @field_validator("output_format", "report_template_pool", "report_template")
    @classmethod
    def validate_choices(cls, value: str | list[str] | None) -> str | list[str] | None:
        """拒绝重复候选和目录占位符。"""
        if isinstance(value, list) and len(set(value)) != len(value):
            raise ValueError("输出格式或候选模板重复")
        if any(
            name in (".", "..")
            for name in (value if isinstance(value, list) else [value])
        ):
            raise ValueError("模板名称不能是目录")
        return value


class Plan(PlanModel):
    name: Name
    rule: Rule
    options: Options = Field(default_factory=lambda: Options())


class Binding(PlanModel):
    plan: str = ""
    rule: Rule = Field(default_factory=Rule)
    options: Options = Field(default_factory=lambda: Options())


class Profile(PlanModel):
    """配置组按列表顺序从高到低排列，范围成员随保存的范围实时更新。"""

    id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
    name: Name
    enabled: bool = True
    scopes: list[Name] = Field(min_length=1)
    include: list[ListKind] = Field(default_factory=list[ListKind])
    rule: Rule = Field(default_factory=Rule)
    options: Options = Field(default_factory=lambda: Options())


MODULE_PROVIDERS = {
    "topic_analysis_enabled": "topic_provider_id",
    "user_title_analysis_enabled": "user_title_provider_id",
    "golden_quote_analysis_enabled": "golden_quote_provider_id",
    "chat_quality_analysis_enabled": "quality_provider_id",
}


def merge_options(
    profiles: list[Profile],
    sources: dict[str, str],
    conflicts: dict[str, list[str]] | None = None,
) -> Options:
    """按优先级逐项取值，同一份报告中保留任一组明确要求的模块。

    Args:
        profiles: 本轮参与的配置组，优先级从高到低。
        sources: 记录每项最终取值的来源。
        conflicts: 同项取值不同时记录被覆盖的组名。

    Returns:
        本轮稀疏配置，未设置的字段继续读取插件配置。
    """
    merged: dict[str, str | int | bool | float | list[str]] = {}
    for profile in profiles:
        values = profile.options.model_dump(exclude_none=True)
        # 固定模板同时覆盖低优先级的轮换池，同组明确设置的轮换池仍优先。
        if "report_template" in values:
            values.setdefault("report_template_pool", [])
        for switch, provider in MODULE_PROVIDERS.items():
            if values.get(switch) is True and "llm_provider_id" in values:
                values.setdefault(provider, values["llm_provider_id"])
        for key, value in values.items():
            if conflicts is not None and key in merged and value != merged[key]:
                conflicts.setdefault(key, []).append(
                    sources[key]
                    if key in MODULE_PROVIDERS and value is True
                    else profile.name
                )
            if key not in merged or (
                key in MODULE_PROVIDERS and value is True and merged[key] is False
            ):
                merged[key] = value
                sources[key] = profile.name
    return Options.model_validate(merged)


class Book(PlanModel):
    scopes: dict[Name, Scope] = Field(default_factory=dict)
    plans: dict[Name, Plan] = Field(default_factory=dict)
    bindings: dict[Session, Binding] = Field(default_factory=dict)
    profiles: list[Profile] = Field(default_factory=list[Profile])

    def active_profiles(
        self, *, analysis_only: bool = False
    ) -> dict[str, list[Profile]]:
        """构建会话索引，同一配置组通过多个范围选中同一个群时只计算一次。

        Args:
            analysis_only: 跳过只补充本地消息名单的组，避免改变定时和增量行为。

        Returns:
            按配置组优先级排列的会话索引。
        """
        result: dict[str, list[Profile]] = {}
        for profile in self.profiles:
            if (
                analysis_only
                and profile.include
                and all(key.startswith("history_") for key in profile.include)
                and not profile.rule.model_dump(exclude_none=True)
                and not profile.options.model_dump(exclude_none=True)
            ):
                continue
            if profile.enabled:
                members = {
                    sid
                    for key in profile.scopes
                    if self.scopes[key].enabled
                    for sid in self.scopes[key].members
                }
                for sid in sorted(members):
                    result.setdefault(sid, []).append(profile)
        return result

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        """禁止失效引用和同类重名。"""
        if len({p.id for p in self.profiles}) != len(self.profiles) or len(
            {p.name for p in self.profiles}
        ) != len(self.profiles):
            raise ValueError("配置组名称或标识重复")
        if any(key not in self.scopes for p in self.profiles for key in p.scopes):
            raise ValueError("配置组引用的群聊范围不存在")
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
    options: Options = Field(default_factory=lambda: Options())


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
    save_history: bool | None = None
    auto: bool
    times: list[str]
    mode: Mode
    batch: int
    immediate: bool
    due: bool = False
    volume: bool = False
    paused: bool = False
    sources: dict[str, str] = Field(default_factory=dict)
    conflicts: dict[str, list[str]] = Field(default_factory=dict)
    profiles: list[str] = Field(default_factory=list)
    options: Options = Field(default_factory=lambda: Options())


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
    options: Options = Field(default_factory=lambda: Options())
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
    defaults: Options = Field(default_factory=lambda: Options())
