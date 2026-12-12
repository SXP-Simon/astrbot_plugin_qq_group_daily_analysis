"""
活跃任务管理器与 Task Reaper 孤儿回收守护器
负责内存活跃任务追踪、主动中止 (Cancellation) 以及超时任务的自动回收清理。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ...domain.value_objects.task_event import TaskEvent
from ...domain.value_objects.task_status import TaskStatus
from ...shared.constants import AnalysisStage
from ...shared.trace_context import TraceContext
from ...utils.logger import logger

if TYPE_CHECKING:
    from ...application.services.task_lifecycle_service import TaskLifecycleService


@dataclass
class ActiveTaskInfo:
    task_id: str
    group_id: str
    group_name: str
    platform: str
    trigger_type: str
    current_stage: str
    started_at: float = field(default_factory=time.time)
    last_heartbeat: float = field(default_factory=time.time)
    asyncio_task: asyncio.Task[object] | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "group_id": self.group_id,
            "group_name": self.group_name,
            "platform": self.platform,
            "trigger_type": self.trigger_type,
            "current_stage": self.current_stage,
            "started_at": self.started_at,
            "duration_s": round(time.time() - self.started_at, 1),
            "last_heartbeat": self.last_heartbeat,
        }


class ActiveTaskManager:
    """活跃任务管理器与孤儿回收器"""

    lifecycle_service: TaskLifecycleService | None

    def __init__(
        self,
        lifecycle_service: TaskLifecycleService | None = None,
    ) -> None:
        self.lifecycle_service = lifecycle_service
        self._tasks: dict[str, ActiveTaskInfo] = {}
        self._lock = asyncio.Lock()
        self._reaper_task: asyncio.Task[None] | None = None
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._bg_tasks: set[asyncio.Task[object]] = set()

    async def register_task(
        self,
        task_id: str,
        group_id: str,
        group_name: str = "",
        platform: str = "",
        trigger_type: str = "manual",
        current_stage: str | AnalysisStage = AnalysisStage.FETCH_MESSAGES,
        asyncio_task: asyncio.Task[object] | None = None,
    ) -> None:
        """注册新运行中的任务"""
        stage_str = (
            current_stage.value
            if isinstance(current_stage, AnalysisStage)
            else str(current_stage)
        )
        async with self._lock:
            info = ActiveTaskInfo(
                task_id=task_id,
                group_id=str(group_id),
                group_name=group_name,
                platform=platform,
                trigger_type=trigger_type,
                current_stage=stage_str,
                asyncio_task=asyncio_task,
            )
            self._tasks[task_id] = info
        await self._broadcast_event({"event": "task_started", "data": info.to_dict()})

    async def update_stage(
        self,
        task_id: str,
        stage_name: str | AnalysisStage,
        *,
        asyncio_task: asyncio.Task[object] | None = None,
    ) -> bool:
        """更新阶段和心跳，必要时将取消操作移交给接手任务的协程。

        Args:
            task_id: 活跃任务标识。
            stage_name: 新阶段。
            asyncio_task: 接手的后台协程，省略时沿用当前协程。

        Returns:
            更新成功返回 True，任务已取消或移除时返回 False。
        """
        stage_str = (
            stage_name.value
            if isinstance(stage_name, AnalysisStage)
            else str(stage_name)
        )
        async with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].current_stage = stage_str
                self._tasks[task_id].last_heartbeat = time.time()
                info = self._tasks[task_id]
                if asyncio_task is not None:
                    info.asyncio_task = asyncio_task
            else:
                info = None

        if info:
            await self._broadcast_event(
                {"event": "task_progress", "data": info.to_dict()}
            )

        return info is not None

    update_task_stage = update_stage

    def update_stage_sync(self, task_id: str, stage_name: str | AnalysisStage) -> None:
        """同步更新活跃任务阶段（供 Span 上下文即时调用）"""
        stage_str = (
            stage_name.value
            if isinstance(stage_name, AnalysisStage)
            else str(stage_name)
        )
        if task_id in self._tasks:
            self._tasks[task_id].current_stage = stage_str
            self._tasks[task_id].last_heartbeat = time.time()
            info = self._tasks[task_id]
            # 群名可能在任务注册后才查到，随阶段快照同步给活跃列表和 SSE。
            trace = TraceContext.get_active_trace(task_id)
            if trace and trace.group_name:
                info.group_name = trace.group_name
            try:
                loop = asyncio.get_running_loop()
                task = loop.create_task(
                    self._broadcast_event(
                        {"event": "task_progress", "data": info.to_dict()}
                    )
                )
                self._bg_tasks.add(task)
                task.add_done_callback(self._bg_tasks.discard)
            except RuntimeError:
                pass

    def touch_heartbeat(self, task_id: str) -> bool:
        """刷新活跃任务的最后心跳时间戳（无需广播进度事件，保持极低内存开销）。

        Args:
            task_id: 任务唯一标识。

        Returns:
            bool: 是否成功找到并刷新心跳。
        """
        if task_id in self._tasks:
            self._tasks[task_id].last_heartbeat = time.time()
            return True
        return False

    async def finish_task(self, task_id: str) -> None:
        """标记任务结束并移出活跃列表"""
        async with self._lock:
            removed = self._tasks.pop(task_id, None)

        if removed:
            await self._broadcast_event(
                {
                    "event": "task_finished",
                    "data": {"task_id": task_id, "group_id": removed.group_id},
                }
            )

    async def cancel_task(self, task_id: str) -> bool:
        """主动取消任务"""
        async with self._lock:
            task_info = self._tasks.get(task_id)
            if not task_info:
                return False

            active_trace = TraceContext.get_active_trace(task_id)
            if active_trace and active_trace.status == TaskStatus.RUNNING.value:
                try:
                    (await active_trace.persist_snapshot_async())
                except Exception as e:
                    logger.warning(f"取消任务 {task_id} 前保存 Trace 快照失败: {e}")

            if self.lifecycle_service:
                try:
                    await asyncio.to_thread(
                        self.lifecycle_service.transition,
                        task_id,
                        TaskEvent.CANCEL,
                        error_message="由 WebUI 手动取消任务",
                    )
                except KeyError as e:
                    # 刚提交的协程可能尚未开始，不能因 Trace 尚未创建而放弃取消。
                    if task_info.asyncio_task is None or task_info.asyncio_task.done():
                        logger.info(f"拒绝取消缺少追踪记录的任务 {task_id}: {e}")
                        return False
                    # 查询状态的线程执行期间，后台可能已绑定但尚未落库；先补齐再取消。
                    active_trace = TraceContext.get_active_trace(task_id)
                    if active_trace is not None:
                        try:
                            await active_trace.persist_snapshot_async()
                            await asyncio.to_thread(
                                self.lifecycle_service.transition,
                                task_id,
                                TaskEvent.CANCEL,
                                error_message="由 WebUI 手动取消任务",
                            )
                        except (KeyError, ValueError, RuntimeError) as retry_error:
                            logger.info(
                                f"拒绝取消初始化状态冲突的任务 {task_id}: {retry_error}"
                            )
                            return False
                    logger.info(f"取消尚未初始化追踪记录的 WebUI 任务: {task_id}")
                except (ValueError, RuntimeError) as e:
                    logger.info(f"拒绝取消已结束或状态冲突的任务 {task_id}: {e}")
                    return False

            if task_info.asyncio_task and not task_info.asyncio_task.done():
                task_info.asyncio_task.cancel()

            self._tasks.pop(task_id, None)

        logger.info(
            f"已请求中止 WebUI 活跃任务: {task_id}，群: {task_info.group_id}，平台: {task_info.platform}"
        )
        await self._broadcast_event(
            {"event": "task_canceled", "data": {"task_id": task_id}}
        )
        return True

    def is_analysis_running(self, group_id: str, platform_id: str) -> bool:
        """检查该会话完整的手动分析流程，包含准备、渲染和发送。

        Args:
            group_id: 群标识。
            platform_id: 真实平台实例 ID。

        Returns:
            是否已有同会话的普通分析或续跑任务，其他类型保持独立。
        """
        return any(
            info.group_id == group_id
            and info.platform == platform_id
            and info.trigger_type in {"manual", "web_ui", "llm_tool", "resume"}
            for info in self._tasks.values()
        )

    def get_active_tasks(self) -> list[dict[str, object]]:
        """获取所有当前正在运行的任务快照"""
        return [t.to_dict() for t in self._tasks.values()]

    # ── SSE 实时广播支持 ──

    def subscribe(self) -> asyncio.Queue[str]:
        """订阅实时事件队列"""
        q: asyncio.Queue[str] = asyncio.Queue()
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        """取消订阅"""
        self._subscribers.discard(q)

    async def _broadcast_event(self, event_data: dict[str, object]) -> None:
        """向所有连接的 WebUI 客户端广播事件"""
        import json

        raw = json.dumps(event_data, ensure_ascii=False)
        for q in list(self._subscribers):
            try:
                q.put_nowait(raw)
            except Exception:
                self._subscribers.discard(q)

    def publish_log_sync(
        self, trace_id: str, stage: str, message: str, level: str = "INFO"
    ) -> None:
        """同步向 SSE 推送单条日志事件"""
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(
                self._broadcast_event(
                    {
                        "event": "log_emitted",
                        "data": {
                            "trace_id": trace_id,
                            "stage": stage,
                            "message": message,
                            "level": level,
                            "time": time.time(),
                        },
                    }
                )
            )
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
        except RuntimeError:
            pass

    # ── Task Reaper 守护线程 ──

    def start_reaper(
        self,
        interval_seconds: int = 30,
        timeout_seconds: int = 180,
    ) -> None:
        """启动当前进程的活跃任务超时扫描器。"""
        if self._reaper_task is None or self._reaper_task.done():
            try:
                loop = asyncio.get_running_loop()
                self._reaper_task = loop.create_task(
                    self._reaper_loop(interval_seconds, timeout_seconds)
                )
            except RuntimeError:
                self._reaper_task = None

    def stop_reaper(self) -> None:
        """停止守护协程"""
        if self._reaper_task and not self._reaper_task.done():
            self._reaper_task.cancel()

    async def _reaper_loop(self, interval_seconds: int, timeout_seconds: int) -> None:
        while True:
            try:
                await asyncio.sleep(interval_seconds)
                now = time.time()
                timed_out_tasks: list[ActiveTaskInfo] = []

                async with self._lock:
                    for info in list(self._tasks.values()):
                        if now - info.last_heartbeat > timeout_seconds:
                            timed_out_tasks.append(info)

                for info in timed_out_tasks:
                    # 停止扫描器时先完成当前任务的 CAS 与取消收尾。
                    cleanup = asyncio.create_task(
                        self._reap_task(info, timeout_seconds)
                    )
                    try:
                        await asyncio.shield(cleanup)
                    except asyncio.CancelledError:
                        await cleanup
                        raise
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"[TaskReaper] 巡检异常: {e}", exc_info=True)

    async def _reap_task(self, info: ActiveTaskInfo, timeout_seconds: int) -> None:
        """完成单个超时任务的快照、状态跃迁和运行协程回收。

        Args:
            info: 扫描到的超时任务。
            timeout_seconds: 当前任务心跳超时阈值。
        """
        # 扫描与回收之间可能已更新心跳、移交协程或注册同名任务。
        async with self._lock:
            if (
                self._tasks.get(info.task_id) is not info
                or time.time() - info.last_heartbeat <= timeout_seconds
            ):
                return
            del self._tasks[info.task_id]

            logger.warning(
                f"[TaskReaper] 任务 {info.task_id} (群 {info.group_id}) 超过 {timeout_seconds}s 未更新心跳，强制回收清理"
            )
            active_trace = TraceContext.get_active_trace(info.task_id)
            if active_trace and active_trace.status == TaskStatus.RUNNING.value:
                try:
                    await active_trace.persist_snapshot_async()
                except Exception as e:
                    logger.warning(
                        f"超时回收任务 {info.task_id} 前保存 Trace 快照失败: {e}"
                    )
            if self.lifecycle_service:
                try:
                    await asyncio.to_thread(
                        self.lifecycle_service.transition,
                        info.task_id,
                        TaskEvent.TIMEOUT,
                        error_stage=info.current_stage,
                        error_message=f"任务超过 {timeout_seconds} 秒未更新心跳，已回收",
                    )
                except KeyError as e:
                    logger.warning(f"Reaper 找不到任务 {info.task_id} 的追踪记录: {e}")
                except Exception as e:
                    logger.info(f"Reaper 未改变任务 {info.task_id} 的终态: {e}")

            if info.asyncio_task and not info.asyncio_task.done():
                info.asyncio_task.cancel()

        await self._broadcast_event(
            {
                "event": "task_timed_out",
                "data": {"task_id": info.task_id},
            }
        )
