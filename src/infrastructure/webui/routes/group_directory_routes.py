"""按平台实例查看群发现、接收设置和本地消息，不改动调度目标。"""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ....shared.type_guards import is_string_mapping
from ....utils.logger import logger
from ...platform.adapters.qq_official_adapter import QQOfficialAdapter
from ..web_compat import WebApiResponse, error_response, json_response, request

if TYPE_CHECKING:
    from astrbot.api.star import Context

    from ...scheduler.auto_scheduler import AutoScheduler
    from .task_routes import TaskRoutes


_LOCAL_HISTORY = {"telegram", "qq_official", "qq_official_webhook", "satori"}


class DirectoryCommand(BaseModel):
    """按精确实例检测单个群，仅 QQ 官方机器人支持手动登记。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["register", "remove", "check"]
    platform: str = Field(min_length=1, max_length=256)
    group_id: str = Field(min_length=1, max_length=128)


class HistoryTarget(BaseModel):
    """按完整实例与群标识定位，不拆分话题。"""

    model_config = ConfigDict(extra="forbid")
    platform: str = Field(min_length=1, max_length=256)
    group_id: str = Field(min_length=1, max_length=256)


class HistoryBatch(BaseModel):
    """每次最多提交一个并发窗口的统计请求。"""

    targets: list[HistoryTarget] = Field(min_length=1, max_length=4)


class HistorySummary(TypedDict):
    """仅返回时间和数量，不暴露原始消息。"""

    platform: str
    group_id: str
    today: int | None
    last_at: float | None
    history_status: Literal["pending", "ok", "timeout", "failed", "unavailable"] | None


class DirectoryEntry(HistorySummary):
    """会话和本地历史概要，不返回聊天内容。"""

    platform_type: str
    group_name: str
    manual: bool
    discovered: bool
    plugin_enabled: bool
    allowed: bool
    auto: bool | None
    saving: bool


class GroupDirectoryRoutes:
    """使用独立的手动登记簿，避免把输入的标识直接加入定时任务。"""

    _KEY = "qq_directory_manual_v1"

    def __init__(
        self, scheduler: AutoScheduler | None, context: Context, tasks: TaskRoutes
    ):
        self.scheduler = scheduler
        self.context = context
        self.tasks = tasks
        self._lock = asyncio.Lock()
        self._checks: dict[str, deque[float]] = {}
        self._reads = asyncio.Semaphore(4)
        self._targets: dict[str, set[str]] = {}
        self._last_warning: dict[str, float] = {}

    async def _manual(self) -> dict[str, object]:
        """读取仅用于展示的手动登记记录。

        Args:
            无。

        Returns:
            以会话标识为键的副本，避免原地修改宿主缓存。

        Raises:
            ValueError: 登记服务未就绪或存储的记录格式异常。
        """
        service = self.tasks.analysis_service
        plugin = service.bot_manager.plugin_instance if service else None
        if not plugin:
            raise ValueError("群聊登记服务尚未就绪")
        raw = await plugin.get_kv_data(self._KEY, {})
        if not is_string_mapping(raw):
            raise ValueError("手动登记记录格式异常，请检查插件数据")
        return dict(raw)

    async def _history(self, row: HistorySummary, midnight: float) -> None:
        """仅取最近 201 条记录判断今日数量下限和最近缓存时间。

        Args:
            row: 接收统计结果的目录行。
            midnight: 本地当日零点的 Unix 时间戳。

        Returns:
            无。就地更新目录行，读取失败时保留未知状态。

        Raises:
            无。读取失败时记录状态并按实例限频告警。
        """
        try:
            async with self._reads, asyncio.timeout(6):
                # 排队或等待宿主读取时，群名单和会话的插件开关都可能发生变化。
                pid, gid = row["platform"], row["group_id"]
                service = self.tasks.analysis_service
                if not service or not service.is_target_allowed(gid, pid):
                    row["history_status"] = "unavailable"
                    return
                records = await self.context.message_history_manager.get(
                    platform_id=pid,
                    user_id=gid,
                    page=1,
                    page_size=201,
                )
                if (
                    self.tasks.analysis_service is not service
                    or not service.is_target_allowed(gid, pid)
                ):
                    row["history_status"] = "unavailable"
                    return
            # 宿主 SQLite 以 UTC 写入，读回的时间可能不带时区。
            times = [
                (stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).timestamp()
                for stamp in (record.created_at for record in records)
            ]
            row["today"] = sum(ts >= midnight for ts in times)
            row["last_at"] = max(times, default=None)
            row["history_status"] = "ok"
        except Exception as exc:
            row["history_status"] = (
                "timeout" if isinstance(exc, TimeoutError) else "failed"
            )
            pid = row["platform"]
            now = time.monotonic()
            if now - self._last_warning.get(pid, -60) >= 60:
                self._last_warning[pid] = now
                logger.warning(
                    "读取群缓存统计失败：实例=%s，原因=%s。请检查宿主消息存储，同实例一分钟内不重复提醒。",
                    pid,
                    type(exc).__name__,
                )

    async def history(self) -> WebApiResponse:
        """按页补查缓存数据，逐项验证发现记录与当前授权。

        Args:
            无。请求体提供一至四个目标会话。

        Returns:
            各会话的统计或失败状态，未授权的目标不查询历史。

        Raises:
            无。服务未就绪或请求无效时返回对应的错误响应。
        """
        service = self.tasks.analysis_service
        if not service:
            return error_response("分析服务尚未就绪", status_code=503)
        try:
            batch = HistoryBatch.model_validate(await request.json())
        except (ValueError, TypeError):
            return error_response("请选择一至四个会话", status_code=400)
        adapters = service.bot_manager.get_all_adapters()
        rows: list[HistorySummary] = []
        midnight = (
            datetime.now()
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
        for target in batch.targets:
            pid, gid = target.platform, target.group_id
            adapter = adapters.get(pid)
            allowed = (
                adapter is not None
                and adapter.get_platform_name() in _LOCAL_HISTORY
                and gid in self._targets.get(pid, set())
                and service.is_target_allowed(gid, pid)
            )
            rows.append(
                HistorySummary(
                    platform=pid,
                    group_id=gid,
                    today=None,
                    last_at=None,
                    history_status="pending" if allowed else "unavailable",
                )
            )
        await asyncio.gather(
            *(
                self._history(row, midnight)
                for row in rows
                if row["history_status"] == "pending"
            )
        )
        return json_response({"status": "ok", "data": {"groups": rows}})

    async def list_groups(self) -> WebApiResponse:
        """列出已发现的群及手动登记，分别标明分析许可、计划和消息缓存。

        Args:
            无。

        Returns:
            仅有群标识和汇总信息的目录，单个平台读取失败时保留其他实例。

        Raises:
            无。读取异常转换为目录警告或错误响应。
        """
        service = self.tasks.analysis_service
        if not service:
            return error_response("分析服务尚未就绪", status_code=503)
        try:
            manager = service.bot_manager
            adapters = manager.get_all_adapters()
            compact = request.query.get("view") == "compact"
            platform = request.query.get("platform") if compact else None
            if platform:
                if platform not in adapters:
                    return error_response("实例已断开，请刷新目录", status_code=400)
                adapters = {platform: adapters[platform]}
            discovered: set[tuple[str, str]] = set()
            warnings: list[str] = []
            manual: dict[str, object] = {}
            if any(
                isinstance(adapter, QQOfficialAdapter) for adapter in adapters.values()
            ):
                try:
                    manual = await self._manual()
                except Exception as exc:
                    warnings.append("手动登记暂时无法读取，已保留自动发现的群聊。")
                    logger.warning("读取手动登记失败：%s", type(exc).__name__)

            failures: list[str] = []
            issues: list[dict[str, str]] = []
            if not adapters:
                warnings.append("未找到可用的机器人实例，请检查平台连接并刷新。")

            async def collect(pid: str) -> None:
                kind = adapters[pid].get_platform_name()
                try:
                    async with asyncio.timeout(5):
                        ids = await adapters[pid].get_directory_groups()
                    discovered.update((pid, gid) for gid in ids if gid)
                except Exception as exc:
                    failures.append(pid)
                    reason = "超时" if isinstance(exc, TimeoutError) else "失败"
                    hint = {
                        "onebot": "请检查协议端连接及 get_group_list 支持情况。",
                        "discord": "请检查机器人连接、服务器和频道可见性。",
                        "lark": "请检查飞书应用的群列表权限和网络连接。",
                    }.get(
                        kind,
                        "请检查插件数据存储和群注册表。"
                        if kind in _LOCAL_HISTORY
                        else "请检查平台连接。",
                    )
                    if compact:
                        issues.append(
                            {
                                "platform": pid,
                                "code": "timeout"
                                if isinstance(exc, TimeoutError)
                                else "failed",
                                "hint": hint,
                            }
                        )
                    else:
                        warnings.append(f"{pid} 的群列表读取{reason}。{hint}")
                    logger.warning(
                        "群列表读取%s：实例=%s，平台=%s，原因=%s。%s",
                        reason,
                        pid,
                        kind,
                        type(exc).__name__,
                        hint,
                    )

            await asyncio.gather(*(collect(pid) for pid in adapters))
            saved: set[tuple[str, str]] = set()
            for sid in manual:
                pid, sep, gid = sid.partition(":GroupMessage:")
                if sep and gid and isinstance(adapters.get(pid), QQOfficialAdapter):
                    saved.add((pid, gid))
            try:
                history = await asyncio.to_thread(
                    self.tasks.trace_store.get_distinct_groups, by_session=True
                )
            except Exception as exc:
                history = []
                warnings.append("历史群名暂时无法读取，已显示群标识。")
                logger.warning("读取历史群名失败：%s", type(exc).__name__)
            names = {
                (item["platform"], item["group_id"]): item["group_name"]
                for item in history
            }
            now = datetime.now()
            midnight = now.replace(
                hour=0, minute=0, second=0, microsecond=0
            ).timestamp()
            plans = self.scheduler.plans if self.scheduler else None
            rows: list[DirectoryEntry] = []
            for pid, gid in sorted(discovered | saved):
                sid = f"{pid}:GroupMessage:{gid}"
                enabled = manager.is_plugin_enabled(pid, group_id=gid)
                allowed = enabled and service.is_target_allowed(gid, pid)
                seen = (pid, gid) in discovered
                kind = adapters[pid].get_platform_name()
                auto: bool | None = None if allowed and seen else False
                if allowed and seen and plans and plans.loaded and not plans.load_error:
                    decision = plans.resolve(sid, now, for_volume=True)
                    auto = (
                        decision.allowed
                        and decision.auto
                        and (
                            (not decision.paused and bool(decision.times))
                            or decision.volume
                        )
                    )
                rows.append(
                    DirectoryEntry(
                        platform=pid,
                        platform_type=kind,
                        group_id=gid,
                        group_name=names.get((pid, gid), gid) if enabled else gid,
                        manual=(pid, gid) in saved,
                        discovered=seen,
                        plugin_enabled=enabled,
                        allowed=allowed,
                        auto=auto,
                        saving=enabled
                        and kind in _LOCAL_HISTORY
                        and service.config_manager.should_save_group_history(sid, gid),
                        today=None,
                        last_at=None,
                        history_status=None,
                    )
                )
            local = [
                row
                for row in rows
                if row["platform_type"] in _LOCAL_HISTORY
                and row["discovered"]
                and row["allowed"]
            ]
            if compact:
                if not platform:
                    self._targets.clear()
                for pid in adapters:
                    self._targets[pid] = set()
                for row in local:
                    self._targets[row["platform"]].add(row["group_id"])
                    row["history_status"] = "pending"
            else:
                await asyncio.gather(*(self._history(row, midnight) for row in local))
                if any(row["today"] is None for row in local):
                    warnings.append("部分群的缓存统计暂时不可用，请刷新重试。")
            return json_response(
                {
                    "status": "ok",
                    "data": {
                        "groups": rows,
                        "qq_platforms": [
                            pid
                            for pid, adapter in adapters.items()
                            if isinstance(adapter, QQOfficialAdapter)
                        ],
                        "warnings": warnings,
                        "issues": issues,
                        "failed_platforms": sorted(failures),
                    },
                }
            )
        except Exception as exc:
            logger.warning("读取群聊目录失败：%s", type(exc).__name__)
            return error_response("群聊目录暂时不可用，请稍后刷新", status_code=500)

    async def manage(self) -> WebApiResponse:
        """登记、移除 QQ 手动登记或按需检测目标群的消息能力。

        Args:
            无。

        Returns:
            操作回执。权限不足或接口暂不可用时不推断接收设置。

        Raises:
            无。参数、授权及平台错误通过操作回执或错误响应返回。
        """
        try:
            cmd = DirectoryCommand.model_validate(await request.json())
            pid, gid = cmd.platform, cmd.group_id
            service = self.tasks.analysis_service
            if not service:
                raise ValueError("分析服务尚未就绪")
            manager = service.bot_manager
            adapter = manager.get_all_adapters().get(pid)
            if adapter is None:
                raise ValueError("该机器人实例已断开，请刷新群聊列表")
            if isinstance(adapter, QQOfficialAdapter):
                if not re.fullmatch(r"[A-Za-z0-9_-]+", gid) or re.fullmatch(
                    r"[0-9]{5,12}", gid
                ):
                    raise ValueError("请填写群 OpenID，可在目标群发送 /sid 查看")
            elif cmd.action != "check":
                raise ValueError("仅 QQ 官方机器人支持手动登记")
            sid = f"{pid}:GroupMessage:{gid}"
            if cmd.action != "remove" and not service.is_target_allowed(gid, pid):
                return error_response(
                    "当前群未获分析授权，请检查基础名单和宿主插件开关", status_code=403
                )
            if cmd.action == "check":
                now = time.monotonic()
                recent = self._checks.setdefault(pid, deque())
                while recent and recent[0] <= now - 60:
                    recent.popleft()
                if len(recent) >= 30:
                    logger.debug("实例 %s 的群消息检测已达每分钟上限", pid)
                    return error_response(
                        "该实例检测频繁，请一分钟后重试", status_code=429
                    )
                recent.append(now)
                name = gid
                kind = adapter.get_platform_name()
                stage = "核对群列表"
                try:
                    async with asyncio.timeout(6):
                        # 不能仅凭客户端提供的群号向平台请求历史。
                        manual = (
                            isinstance(adapter, QQOfficialAdapter)
                            and sid in await self._manual()
                        )
                        if (
                            not manual
                            and gid not in await adapter.get_directory_groups()
                        ):
                            return error_response(
                                "该群尚未登记或已不在群列表中，请刷新后重试",
                                status_code=400,
                            )
                    stage = "检测消息接收与读取能力"
                    async with asyncio.timeout(6):
                        setting = await adapter.check_group_access(gid)
                    if isinstance(adapter, QQOfficialAdapter) and setting in (
                        "all",
                        "only_mention",
                        "mention_and_context",
                    ):
                        info = await adapter.get_group_info(gid)
                        if info and info.group_name:
                            name = info.group_name
                except Exception as exc:
                    setting = "timeout" if isinstance(exc, TimeoutError) else "unknown"
                    logger.warning(
                        "%s失败：实例=%s，平台=%s，群=%s，原因=%s，请核对连接、群标识和接口权限。",
                        stage,
                        pid,
                        kind,
                        gid,
                        type(exc).__name__,
                    )
                else:
                    if setting in (
                        "denied",
                        "rate_limited",
                        "auth_failed",
                        "not_found",
                        "unknown",
                        "not_member",
                    ):
                        logger.warning(
                            "群消息检测未通过：实例=%s，平台=%s，群=%s，结果=%s，请检查入群状态、权限和请求频率。",
                            pid,
                            kind,
                            gid,
                            setting,
                        )
                    else:
                        logger.debug(
                            "群消息检测完成：实例=%s，平台=%s，群=%s，结果=%s",
                            pid,
                            kind,
                            gid,
                            setting,
                        )
                return json_response(
                    {"status": "ok", "data": {"setting": setting, "group_name": name}}
                )
            async with self._lock:
                plugin = manager.plugin_instance
                if not plugin:
                    raise ValueError("群聊登记服务尚未就绪")
                entries = await self._manual()
                if cmd.action == "register":
                    entries[sid] = True
                else:
                    entries.pop(sid, None)
                await plugin.put_kv_data(self._KEY, entries)
            return json_response({"status": "ok", "data": {"saved": True}})
        except ValidationError:
            return error_response("请检查平台、操作类型和群标识", status_code=400)
        except ValueError as exc:
            return error_response(str(exc), status_code=400)
        except Exception as exc:
            logger.warning("操作群聊目录失败：%s", type(exc).__name__)
            return error_response("操作失败，请刷新群聊目录", status_code=500)
