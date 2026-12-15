"""按机器人会话解析定时计划。临时范围独立于常规配置和消息计数。"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING

from ...domain.value_objects.group_plan import (
    Decision,
    Options,
    Profile,
    Rule,
    State,
    merge_options,
)
from ...shared.constants import PLUGIN_NAME
from ...shared.type_guards import is_string_mapping
from ...utils.logger import logger

if TYPE_CHECKING:
    from ...entrypoints.plugin_host import PluginHostProtocol
    from ..config.config_manager import ConfigManager
    from ..platform.bot_manager import BotManager


class GroupPlans:
    """计划、预览和自动触发共享的规则入口。"""

    KEY = "group_plans_v1"

    def __init__(
        self, config: ConfigManager, bots: BotManager, host: PluginHostProtocol | None
    ):
        self.config = config
        self.config.resolve_profile = lambda sid, at: self.resolve(sid, at, manual=True)
        self.bots = bots
        self.host = host
        self.lock = asyncio.Lock()
        self.state = State()
        self.loaded = False
        self.load_error = ""
        self.profiles: dict[str, list[Profile]] = {}

    def install(self, state: State) -> None:
        """在同一个事件循环步内切换调度、名单和执行配置。"""
        self.state = state
        self.profiles = state.book.active_profiles(analysis_only=True)
        self.config.group_profiles = state.book.active_profiles()
        self.config.group_profiles_unavailable = False

    async def load(self) -> None:
        """从插件 KV 恢复，不重新计算截止时间。"""
        async with self.lock:
            if not self.host:
                return
            try:
                raw = await self.host.get_kv_data(self.KEY, None)
                if isinstance(raw, (str, bytes)):
                    self.install(State.model_validate_json(raw))
                elif is_string_mapping(raw):
                    self.install(State.model_validate(raw))
                elif raw is not None:
                    raise ValueError("群计划存储格式不受支持")
            except Exception as exc:
                # 不把无法读取的旧数据当成新安装，也不在日志输出配置正文。
                self.config.group_profiles_unavailable = True
                self.load_error = "群计划读取失败，已暂停自动分析并保留原数据。若按排除名单保存消息，也将暂停写入。请检查插件存储后重新加载插件"
                logger.error(f"{self.load_error}（{type(exc).__name__}）")
            else:
                self.config.group_profiles_unavailable = False
                self.load_error = ""
            self.loaded = True

    async def save(self, state: State) -> None:
        """持锁写入，持久化成功后再替换运行时快照。"""
        if self.load_error:
            raise ValueError(self.load_error)
        if not self.host:
            raise RuntimeError("无法访问插件存储")
        state.revision = self.state.revision + 1
        await self.host.put_kv_data(self.KEY, state.model_dump_json(exclude_none=True))
        self.install(state)
        self.loaded = True

    @property
    def configured(self) -> bool:
        """过期后仍需过滤尚未注销的额外定时点。"""
        return bool(self.state.book.bindings or self.state.temporary or self.profiles)

    def allowed(self, sid: str) -> bool:
        """基础权限和宿主开关不能通过计划覆盖。"""
        platform, separator, group = sid.partition(":GroupMessage:")
        if not separator or not platform or not group:
            return False
        return self.config.is_group_allowed(sid) and self.bots.is_plugin_enabled(
            platform, PLUGIN_NAME, group_id=group
        )

    def default_times(self) -> list[str]:
        """与旧版 Cron 注册一样接受单数字小时和全角冒号。"""
        result: set[str] = set()
        for item in self.config.get_auto_analysis_time():
            try:
                result.add(
                    datetime.strptime(
                        item.strip().replace("：", ":"), "%H:%M"
                    ).strftime("%H:%M")
                )
            except ValueError:
                continue
        return sorted(result)

    def schedule_times(self) -> list[str]:
        """常规时刻与临时时刻取并集，同一分钟只注册一次。"""
        times = set(
            self.default_times() if self.config.is_auto_analysis_enabled() else []
        )
        now = datetime.now()
        for sid in self.state.book.bindings.keys() | self.profiles.keys():
            regular = self.resolve(sid, now, regular=True)
            if regular.auto:
                times.update(regular.times)
        temp = self.state.active(now)
        if temp:
            if temp.slot:
                times.add(temp.slot[-5:])
            else:
                for sid in temp.members:
                    times.update(self.resolve(sid, now).times)
        return sorted(times)

    def resolve(
        self,
        sid: str,
        at: datetime,
        *,
        regular: bool = False,
        manual: bool = False,
        for_volume: bool = False,
        state: State | None = None,
        trial: Options | None = None,
    ) -> Decision:
        """逐项计算会话的生效值，独立判定定时和消息量入口。

        Args:
            sid: 包含实例名的完整群会话。
            at: 服务器本地时间。
            regular: 清理计数时忽略临时暂停。
            manual: 手动调用合并启用组，不按定时触发点过滤。
            for_volume: 消息量入口按群共用计数，不随当前分钟切换批次参数。
            state: 预览使用的候选快照。
            trial: 仅本次试跑指定的参数。

        Returns:
            合并后的字段、来源和触发判定。
        """
        state = state or self.state
        config = self.config
        result = Decision(
            allowed=self.allowed(sid),
            auto=config.is_scheduled_group_allowed(sid),
            times=self.default_times(),
            mode="incremental"
            if config.is_incremental_group_allowed(sid)
            else "traditional",
            batch=config.get_incremental_min_messages(),
            immediate=config.get_incremental_report_immediately(),
            sources=dict.fromkeys(Rule.model_fields, "插件默认"),
        )
        layers: list[tuple[str, Rule]] = []
        options: list[tuple[dict[str, str], Options]] = []
        binding = state.book.bindings.get(sid)
        if binding and binding.plan:
            plan = state.book.plans[binding.plan]
            layers.append((plan.name, plan.rule))
            options.append(
                (dict.fromkeys(Options.model_fields, plan.name), plan.options)
            )
        profiles = self.profiles.get(sid, [])
        if profiles:
            inherited_auto = result.auto
            if layers and layers[0][1].auto is not None:
                inherited_auto = layers[0][1].auto
            if not result.auto and config.matches_incremental_list(sid) is True:
                result.mode = "incremental"
            explicit = [p for p in profiles if p.rule.auto is True]
            automatic = bool(explicit) or (
                inherited_auto and profiles[0].rule.auto is not False
            )
            participating = [
                p for p in profiles if automatic and p.rule.auto is not False
            ]
            timed = [p for p in participating if p.rule.times is not None]
            clocks = sorted(
                {clock for p in participating for clock in p.rule.times or []}
            )
            minute = at.strftime("%H:%M")
            active = participating or profiles
            if manual:
                active = profiles
            elif for_volume:
                incremental = [p for p in participating if p.rule.mode == "incremental"]
                if incremental:
                    active = [p for p in participating if p.rule.mode != "traditional"]
            elif minute in clocks:
                active = [
                    p
                    for p in participating
                    if p.rule.times is None or minute in p.rule.times
                ]
            result.profiles = [p.name for p in active]
            origins: dict[str, str] = {}
            options.append((origins, merge_options(active, origins, result.conflicts)))
            for profile in reversed(active):
                layers.append(
                    (profile.name, profile.rule.model_copy(update={"times": None}))
                )
            if timed:
                layers.append(("、".join(p.name for p in timed), Rule(times=clocks)))
            if explicit:
                layers.append(("、".join(p.name for p in explicit), Rule(auto=True)))
        if binding:
            layers.append(("本群", binding.rule))
            options.append(
                (dict.fromkeys(Options.model_fields, "本群"), binding.options)
            )
        temp = None if regular else state.active(at)
        selected = bool(temp and sid in temp.members)
        if temp and not temp.slot and selected:
            layers.append(("临时", temp.rule))
        if (
            temp
            and selected
            and (not temp.slot or temp.slot == at.isoformat(timespec="minutes"))
        ):
            options.append((dict.fromkeys(Options.model_fields, "临时"), temp.options))
            if temp.slot:
                layers.append(("仅下一轮", temp.rule))
        if trial:
            options.append((dict.fromkeys(Options.model_fields, "试跑"), trial))
        effective: dict[str, str | int | float | bool | list[str]] = {}
        for labels, option in options:
            overrides = option.model_dump(exclude_none=True)
            if (
                "report_template" in overrides
                and "report_template_pool" not in overrides
            ):
                overrides["report_template_pool"] = []
                labels["report_template_pool"] = labels["report_template"]
            for key, value in overrides.items():
                if key in effective and effective[key] != value:
                    result.conflicts.setdefault(key, []).append(result.sources[key])
                effective[key] = value
                result.sources[key] = labels[key]
        result.options = Options.model_validate(effective)
        for label, rule in layers:
            values = rule.model_dump(exclude_none=True)
            current = result.model_dump(include=set(values))
            for key, value in values.items():
                source = result.sources[key]
                if source != "插件默认" and current[key] != value:
                    result.conflicts.setdefault(key, []).append(source)
            result = result.model_copy(update=values)
            result.sources.update(dict.fromkeys(values, label))
        result.volume = result.allowed and result.auto and result.mode == "incremental"
        if temp and not selected and temp.pause:
            result.volume = False
        if temp and temp.slot:
            if temp.slot == at.isoformat(timespec="minutes"):
                if selected:
                    result.auto = True
                    result.times = [temp.slot[-5:]]
                    result.sources.update(auto="仅下一轮", times="仅下一轮")
                else:
                    result.paused = True
        elif temp and temp.exclusive and not selected:
            result.paused = True
        result.due = (
            result.allowed
            and result.auto
            and not result.paused
            and at.strftime("%H:%M") in result.times
        )
        return result
