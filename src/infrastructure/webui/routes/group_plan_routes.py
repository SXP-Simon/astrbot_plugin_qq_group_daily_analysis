"""群计划的预览、保存与试跑。"""

from __future__ import annotations

import asyncio
from copy import copy
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import ValidationError

from ....domain.value_objects.group_plan import (
    Book,
    Options,
    PlanRequest,
    PlanResponse,
    PreviewRow,
    Temporary,
)
from ....shared.profile_context import ProfileRun
from ....utils.logger import logger
from ...scheduler.group_plans import GroupPlans
from ..web_compat import WebApiResponse, error_response, json_response, request

if TYPE_CHECKING:
    from astrbot.api.star import Context

    from ...scheduler.auto_scheduler import AutoScheduler
    from .task_routes import TaskRoutes


def parse_minute(value: str) -> datetime:
    """只接收服务器本地日期和分钟，避免隐式时区换算。"""
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise ValueError("请选择有效的日期和时间") from exc


class GroupPlanRoutes:
    def __init__(
        self, scheduler: AutoScheduler | None, context: Context, tasks: TaskRoutes
    ):
        self.scheduler = scheduler
        self.context = context
        self.tasks = tasks

    async def manage(self) -> WebApiResponse:
        """校验写入版本，避免覆盖其他管理员的操作。"""
        try:
            command = PlanRequest.model_validate(await request.json())
            result = await self.execute(command)
            return json_response({"status": "ok", "data": result.model_dump()})
        except ValidationError as exc:
            error = exc.errors()[0]
            if error["type"] == "value_error":
                return error_response(
                    str(error["msg"]).removeprefix("Value error, "), status_code=400
                )
            return error_response(
                f"请检查计划字段 {' · '.join(map(str, error['loc']))}，群标识请粘贴完整 /sid，时间格式为 HH:MM",
                status_code=400,
            )
        except ValueError as exc:
            return error_response(str(exc), status_code=400)
        except Exception:
            logger.exception("处理群分析计划失败")
            return error_response("无法处理群计划，请刷新后重试", status_code=500)

    async def execute(self, cmd: PlanRequest) -> PlanResponse:
        """预览与启用复用同一候选快照，试跑只读常规配置。

        Args:
            cmd: 已校验的计划操作。

        Returns:
            当前配置和选定时刻的逐群结果。

        Raises:
            ValueError: 会话不可用、版本过旧或请求不完整。
        """
        scheduler = self.scheduler
        if not scheduler:
            raise ValueError("调度器未就绪")
        plans = scheduler.plans
        if not plans.loaded:
            await plans.load()
        if plans.load_error:
            raise ValueError(plans.load_error)
        action = cmd.action
        # 无指定时刻的草稿预览比较常规触发条件。避免保存时命中某个定时组
        # 或临时暂停，掩盖恢复后仍会生效的消息量规则。
        check_rules = action == "preview" and cmd.book is not None and not cmd.at
        names: dict[str, str] = {}
        if action in ("load", "preview", "activate", "trial"):
            resolver = scheduler.target_resolver
            groups = await resolver.get_all_groups()
            limit = asyncio.Semaphore(5)

            async def identify(pid: str, gid: str) -> None:
                sid = f"{pid}:GroupMessage:{gid}"
                names[sid] = gid
                # 群发现已按宿主开关过滤。管理员编辑空白名单时也需要先看到群名。
                # 分析权限仍由计划解析、激活和试跑分别校验。
                if action == "load":
                    async with limit:
                        try:
                            names[sid] = await asyncio.wait_for(
                                resolver.get_group_name_safe(gid, pid), timeout=2
                            )
                        except TimeoutError:
                            pass

            # 无法及时获取名称时仍保留完整会话标识，避免多群逐一超时。
            try:
                await asyncio.wait_for(
                    asyncio.gather(*(identify(pid, gid) for pid, gid in groups)),
                    timeout=4,
                )
            except TimeoutError:
                pass
        async with plans.lock:
            now = datetime.now()
            state = plans.state
            if action not in ("load", "status") and cmd.revision != state.revision:
                raise ValueError("计划已被修改，请重新载入后核对")
            candidate = state.model_copy()
            at = parse_minute(cmd.at) if cmd.at else now
            selected: set[str] = set()
            queued: list[str] = []
            preview_plans = plans
            if action == "save" or (action == "preview" and cmd.book is not None):
                if cmd.book is None:
                    raise ValueError("缺少计划内容")
                # 旧版控制台没有配置组字段。保留已存组并重新校验范围引用，
                # 只有显式提交空列表才表示删除全部配置组。
                if "profiles" not in cmd.book.model_fields_set and state.book.profiles:
                    candidate.book = Book.model_validate(
                        {**cmd.book.model_dump(), "profiles": state.book.profiles}
                    )
                else:
                    candidate.book = cmd.book.model_copy(deep=True)
                # 老版编辑器没有计划和单群的分析参数，缺少字段时保留已保存的值。
                for key, plan in candidate.book.plans.items():
                    if (
                        key in state.book.plans
                        and "options" not in cmd.book.plans[key].model_fields_set
                    ):
                        plan.options = state.book.plans[key].options
                for sid, binding in candidate.book.bindings.items():
                    if (
                        sid in state.book.bindings
                        and "options" not in cmd.book.bindings[sid].model_fields_set
                    ):
                        binding.options = state.book.bindings[sid].options
                previous = {p.id: p for p in state.book.profiles}
                for profile in candidate.book.profiles:
                    old = previous.get(profile.id)
                    if old:
                        # 仅继承旧编辑器未提交的字段，显式空值仍是恢复继承。
                        profile.options = old.options.model_copy(
                            update=profile.options.model_dump(exclude_unset=True)
                        )
                if action == "preview":
                    if cmd.kind != "regular":
                        raise ValueError("请先预览并保存常规配置，再启用临时调试")
                    preview_plans = GroupPlans(
                        copy(scheduler.config_manager), scheduler.bot_manager, None
                    )
                    preview_plans.install(candidate)
            elif action == "restore":
                candidate.temporary = None
            elif action in ("preview", "activate", "trial") and cmd.kind != "regular":
                scope = state.book.scopes.get(cmd.scope)
                if not scope or not scope.enabled:
                    raise ValueError("请选择已启用的群聊范围")
                selected = set(scope.members)
                if action != "preview" and any(
                    sid not in names or not plans.allowed(sid) for sid in selected
                ):
                    raise ValueError("范围中有离线或无权限的群，请核对预览")
                if cmd.kind in ("slot", "duration"):
                    if state.active(now):
                        raise ValueError("请先恢复正在调试的范围")
                    slot = cmd.kind == "slot"
                    if slot:
                        if at <= now:
                            raise ValueError("下一轮必须在当前时间之后")
                        until = at + timedelta(minutes=1)
                    else:
                        until = parse_minute(cmd.until)
                        at = now
                        if until <= now:
                            raise ValueError("请选择将来的恢复时间")
                    candidate.temporary = Temporary(
                        name=scope.name,
                        members=sorted(selected),
                        until=int(until.timestamp()),
                        slot=at.isoformat(timespec="minutes") if slot else "",
                        exclusive=slot or cmd.exclusive,
                        pause=not slot and cmd.pause,
                        rule=cmd.rule.model_copy(update={"auto": True}),
                        options=cmd.options,
                    )
            if action == "activate" and cmd.kind not in ("slot", "duration"):
                raise ValueError("请指定调试方式")
            if action == "trial":
                if cmd.kind != "trial" or not selected:
                    raise ValueError("请明确选择试跑范围")
                queued = await self.tasks.enqueue_trial(
                    {sid: names[sid] for sid in sorted(selected)},
                    send=cmd.send,
                    snapshots={
                        sid: ProfileRun.capture(
                            sid,
                            scheduler.config_manager.get_group,
                            plans.resolve(sid, at, state=candidate, trial=cmd.options),
                        )
                        for sid in selected
                    },
                )
            if action in ("save", "restore", "activate"):
                await plans.save(candidate)
                if candidate.book != state.book or action != "save":
                    scheduler.schedule_jobs(self.context)
                    if scheduler.incremental_trigger:
                        await scheduler.incremental_trigger.refresh_target_states()
            rows: list[PreviewRow] = []
            active = candidate.active(now)
            if action in ("load", "preview", "activate", "trial"):
                running = {
                    (task.get("platform"), task.get("group_id"))
                    for task in self.tasks.active_task_manager.get_active_tasks()
                }
                sids = (
                    set(names)
                    | set(candidate.book.bindings)
                    | set(state.book.bindings)
                    | set(plans.config.group_profiles or {})
                )
                for item in candidate.book.scopes.values():
                    sids.update(item.members)
                if active:
                    sids.update(active.members)
                for sid in sorted(sids):
                    pid, _, gid = sid.split(":", 2)
                    regular = plans.resolve(
                        sid,
                        at,
                        regular=True,
                        state=state,
                        for_volume=check_rules,
                    )
                    effective = preview_plans.resolve(
                        sid,
                        at,
                        state=candidate,
                        regular=check_rules,
                        for_volume=check_rules,
                        trial=cmd.options
                        if cmd.kind == "trial" and sid in selected
                        else None,
                    )
                    # 保存范围与定时触发无关，仅在展示时分别计算现状与草稿。
                    regular.save_history = plans.config.should_save_group_history(
                        sid, gid
                    )
                    effective.save_history = (
                        preview_plans.config.should_save_group_history(sid, gid)
                    )
                    rows.append(
                        PreviewRow(
                            sid=sid,
                            name=names.get(sid, gid),
                            online=sid in names,
                            running=(pid, gid) in running,
                            regular=regular,
                            effective=effective,
                            selected=sid in selected,
                        )
                    )
            return PlanResponse(
                state=plans.state,
                now=now.isoformat(timespec="seconds"),
                until=datetime.fromtimestamp(active.until).isoformat(timespec="minutes")
                if active
                else "",
                rows=rows,
                queued=queued,
                defaults=(
                    ProfileRun.capture("", scheduler.config_manager.get_group).options
                    or Options()
                )
                if rows
                else Options(),
            )
