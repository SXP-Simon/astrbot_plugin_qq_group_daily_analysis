"""
Unit tests for CrashRecoveryService (Startup crash reconciliation and dispatch staleness policy).
"""

import datetime as dt
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.application.services.crash_recovery_service import (
    CrashRecoveryService,
)
from src.domain.value_objects.task_event import TaskEvent
from src.shared.constants import (
    AnalysisStage,
    TaskStatus,
)


@pytest.fixture
def mock_trace_store():
    store = MagicMock()
    store.get_crashed_traces_on_startup.return_value = []
    store.get_task_status.return_value = TaskStatus.RUNNING
    return store


@pytest.fixture
def mock_checkpoint_store():
    store = MagicMock()
    store.get_checkpoint.return_value = None
    return store


@pytest.fixture
def mock_analysis_service():
    service = MagicMock()
    service.resume_analysis = AsyncMock()
    return service


@pytest.fixture
def mock_dispatcher():
    dispatcher = MagicMock()
    dispatcher.dispatch = AsyncMock(return_value=True)
    return dispatcher


@pytest.mark.asyncio
async def test_recover_crashed_tasks_empty(
    mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
):
    service = CrashRecoveryService(
        mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
    )
    result = await service.recover_crashed_tasks()
    assert result == {"recovered": 0, "archived": 0, "aborted": 0}


@pytest.mark.asyncio
@pytest.mark.parametrize("sent", [True, False])
async def test_recover_crashed_tasks_same_day_dispatches(
    mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher, sent
):
    """恢复分析后根据实际投递结果标记终态。"""
    mock_dispatcher.dispatch.return_value = sent
    today = dt.datetime.now()
    started_at = today.timestamp()
    today_str = today.strftime("%Y-%m-%d")

    mock_trace_store.get_crashed_traces_on_startup.return_value = [
        {
            "trace_id": "trace_today_1",
            "group_id": "123456",
            "platform": "aiocqhttp",
            "trigger_type": "auto",
            "started_at": started_at,
        }
    ]

    mock_checkpoint_store.get_checkpoint.side_effect = lambda _g, _d, stage, **_kwargs: (
        {"statistics": {}, "unified_messages": []}
        if stage == AnalysisStage.CLEAN_MESSAGES.value
        else None
    )

    mock_analysis_service.resume_analysis.return_value = {
        "success": True,
        "analysis_result": {"statistics": MagicMock(), "topics": []},
        "platform_id": "aiocqhttp",
    }

    service = CrashRecoveryService(
        mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
    )
    result = await service.recover_crashed_tasks()

    assert result == {"recovered": int(sent), "archived": 0, "aborted": int(not sent)}
    transition = mock_trace_store.transition_trace_status.call_args.kwargs
    assert transition["event"] == (TaskEvent.SUCCEED if sent else TaskEvent.FAIL)
    if not sent:
        assert transition["error_stage"] == AnalysisStage.DISPATCH_REPORT.value
    mock_analysis_service.resume_analysis.assert_awaited_once_with(
        trace_id="trace_today_1",
        group_id="123456",
        platform_id="aiocqhttp",
        date_str=today_str,
    )
    mock_dispatcher.dispatch.assert_awaited_once_with(
        "123456",
        {
            "statistics": mock_analysis_service.resume_analysis.return_value[
                "analysis_result"
            ]["statistics"],
            "topics": [],
        },
        "aiocqhttp",
    )


@pytest.mark.asyncio
async def test_confirmed_delivery_finishes_without_replaying(
    mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
):
    """发送确认已落盘时，即使快照已清理也只补记终态。"""
    mock_trace_store.get_crashed_traces_on_startup.return_value = [
        {
            "trace_id": "delivered_before_exit",
            "group_id": "123",
            "platform": "one",
            "trigger_type": "auto",
            "extra": {
                "confirmed_report_formats": ["text"],
                "report_delivery_complete": True,
            },
        }
    ]
    service = CrashRecoveryService(
        mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
    )
    result = await service.recover_crashed_tasks()
    assert result == {"recovered": 1, "archived": 0, "aborted": 0}
    mock_analysis_service.resume_analysis.assert_not_awaited()
    mock_dispatcher.dispatch.assert_not_awaited()
    assert mock_trace_store.transition_trace_status.call_args.kwargs["event"] == TaskEvent.SUCCEED


@pytest.mark.asyncio
async def test_recover_crashed_tasks_cross_day_silently_archives(
    mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
):
    yesterday = dt.datetime.now() - dt.timedelta(days=1)
    started_at = yesterday.timestamp()
    yesterday_str = yesterday.strftime("%Y-%m-%d")

    mock_trace_store.get_crashed_traces_on_startup.return_value = [
        {
            "trace_id": "trace_yesterday_1",
            "group_id": "123456",
            "platform": "aiocqhttp",
            "trigger_type": "auto",
            "started_at": started_at,
        }
    ]

    mock_checkpoint_store.get_checkpoint.side_effect = lambda _g, _d, stage, **_kwargs: (
        {"statistics": {}, "unified_messages": []}
        if stage == AnalysisStage.CLEAN_MESSAGES.value
        else None
    )

    mock_analysis_service.resume_analysis.return_value = {
        "success": True,
        "analysis_result": {"statistics": MagicMock(), "topics": []},
        "platform_id": "aiocqhttp",
    }

    service = CrashRecoveryService(
        mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
    )
    result = await service.recover_crashed_tasks()

    assert result == {"recovered": 0, "archived": 1, "aborted": 0}
    mock_analysis_service.resume_analysis.assert_awaited_once_with(
        trace_id="trace_yesterday_1",
        group_id="123456",
        platform_id="aiocqhttp",
        date_str=yesterday_str,
    )
    # Cross-day task must NOT dispatch to the group
    mock_dispatcher.dispatch.assert_not_called()


@pytest.mark.asyncio
async def test_recover_crashed_tasks_no_checkpoint_aborted(
    mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
):
    mock_trace_store.get_crashed_traces_on_startup.return_value = [
        {
            "trace_id": "trace_no_cp",
            "group_id": "999888",
            "platform": "aiocqhttp",
            "trigger_type": "manual",
            "started_at": dt.datetime.now().timestamp(),
        }
    ]

    mock_checkpoint_store.get_checkpoint.return_value = None
    mock_trace_store.get_task_status.return_value = TaskStatus.RUNNING
    mock_trace_store.transition_trace_status.return_value = True

    service = CrashRecoveryService(
        mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
    )
    result = await service.recover_crashed_tasks()

    assert result == {"recovered": 0, "archived": 0, "aborted": 1}
    mock_analysis_service.resume_analysis.assert_not_called()
    mock_dispatcher.dispatch.assert_not_called()
    mock_trace_store.transition_trace_status.assert_called_once()
    assert mock_trace_store.transition_trace_status.call_args.kwargs[
        "expected_status"
    ] == TaskStatus.RUNNING
    assert mock_trace_store.transition_trace_status.call_args.kwargs["event"] == (
        TaskEvent.ABORT
    )
    transition_metadata = mock_trace_store.transition_trace_status.call_args.kwargs
    assert transition_metadata["error_stage"] == "CRASH_RECOVERY"
    assert "自动回收" in transition_metadata["error_message"]
    assert transition_metadata["completed_at"] > 0


@pytest.mark.asyncio
async def test_recover_crashed_tasks_passes_current_boot_id(
    mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
):
    """验证 recover_crashed_tasks 会将当前 PROCESS_BOOT_ID 传递给 trace_store 进行过滤。"""
    service = CrashRecoveryService(
        mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
    )
    custom_boot_id = "test_pid_1234:boot_uuid_999"
    await service.recover_crashed_tasks(current_boot_id=custom_boot_id)

    mock_trace_store.get_crashed_traces_on_startup.assert_called_once_with(
        current_boot_id=custom_boot_id
    )


def test_sqlite_store_boot_id_filtering_and_migration(tmp_path):
    """集成验证 SQLite 仓储中的 pid / boot_id 持久化、自动增量迁移以及开机对账过滤。"""
    from src.infrastructure.persistence.trace_sqlite_store import TraceSQLiteStore
    from src.shared.constants import PROCESS_BOOT_ID, PROCESS_PID

    db_file = tmp_path / "test_trace.db"
    store = TraceSQLiteStore(db_file)

    current_boot = PROCESS_BOOT_ID
    dead_boot = "99999:dead_uuid_0000:100000"

    # 1. 插入一条属于当前进程（热重载中）的 running 任务
    store.save_trace(
        {
            "trace_id": "hot_reload_task_1",
            "group_id": "111",
            "status": "running",
            "pid": PROCESS_PID,
            "boot_id": current_boot,
        }
    )

    # 2. 插入一条属于已死亡历史进程的 running 任务
    store.save_trace(
        {
            "trace_id": "dead_process_task_2",
            "group_id": "222",
            "status": "running",
            "pid": 99999,
            "boot_id": dead_boot,
        }
    )

    # 3. 验证 get_crashed_traces_on_startup(current_boot_id=current_boot)
    #    应精准过滤掉 hot_reload_task_1，只返回 dead_process_task_2！
    crashed = store.get_crashed_traces_on_startup(current_boot_id=current_boot)
    assert len(crashed) == 1
    assert crashed[0]["trace_id"] == "dead_process_task_2"
    assert crashed[0]["pid"] == 99999
    assert crashed[0]["boot_id"] == dead_boot

    # 4. 验证 reconcile_crashed_traces_on_startup(current_boot_id=current_boot)
    #    仅将 dead_process_task_2 标记为 aborted，绝不篡改 hot_reload_task_1！
    reconciled = store.reconcile_crashed_traces_on_startup(current_boot_id=current_boot)
    assert reconciled == 1

    # 5. 验证数据库中两者的最终状态
    trace_hot = store.get_trace("hot_reload_task_1")
    trace_dead = store.get_trace("dead_process_task_2")

    assert trace_hot is not None
    assert trace_hot["status"] == "running"  # 保持 running，旧协程可正常跑完发图！

    assert trace_dead is not None
    assert trace_dead["status"] == "aborted"  # 死亡进程任务被正确回收


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["text", "image", "html"])
async def test_pending_delivery_requires_manual_check(
    mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher, fmt
):
    """未决投递既不自动重发也不标成功，说明需要核对群记录。"""
    mock_trace_store.get_crashed_traces_on_startup.return_value = [
        {"trace_id": "uncertain", "group_id": "123", "platform": "one",
         "trigger_type": "auto", "extra": {"pending_report_format": fmt}}
    ]
    service = CrashRecoveryService(
        mock_trace_store, mock_checkpoint_store, mock_analysis_service, mock_dispatcher
    )
    result = await service.recover_crashed_tasks()
    assert result == {"recovered": 0, "archived": 0, "aborted": 1}
    mock_analysis_service.resume_analysis.assert_not_awaited()
    mock_dispatcher.dispatch.assert_not_awaited()
    call = mock_trace_store.transition_trace_status.call_args.kwargs
    assert call["event"] == TaskEvent.ABORT
    assert call["error_stage"] == "DISPATCH_REPORT"
    assert "请先查看群聊记录" in call["error_message"]
