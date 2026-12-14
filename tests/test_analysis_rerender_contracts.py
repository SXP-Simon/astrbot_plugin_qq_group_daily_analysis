"""历史存取与重绘产物契约回归测试。"""

import base64
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from test_report_image import long_png as long_png

import pytest

from src.application.services.analysis_recovery_service import AnalysisRecoveryService
from src.application.services.analysis_serializer import AnalysisResultSerializer
from src.domain.value_objects import GroupStatistics, SummaryTopic
from src.shared.profile_context import ProfileRun, current_profile
from src.shared.trace_context import TraceContext


@pytest.fixture
def analysis():
    return {
        "statistics": GroupStatistics(10, 40, 2, "12:00", [], 0),
        "topics": [SummaryTopic("话题", ["成员"], "详情", ["123"])],
        "user_titles": [],
        "user_analysis": {"123": {"message_count": 10}},
        "chat_quality_review": None,
    }


@pytest.fixture
def recovery(tmp_path, monkeypatch, analysis):
    monkeypatch.setattr(
        "src.application.services.analysis_recovery_service.StarTools.get_data_dir",
        lambda _: tmp_path,
    )
    generator = MagicMock(
        generate_html_report=AsyncMock(return_value=(None, None)),
        generate_image_report=AsyncMock(return_value=(None, None)),
    )
    service = AnalysisRecoveryService(
        MagicMock(),
        MagicMock(),
        MagicMock(get_analysis=AsyncMock(return_value=analysis)),
        generator,
        MagicMock(),
        MagicMock(),
    )
    return service, generator


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["html", "image"])
@pytest.mark.parametrize("output", [None, "missing", "empty", "directory"])
async def test_rerender_rejects_missing_or_empty_artifact(
    recovery, tmp_path, fmt, output
):
    service, generator = recovery
    source = tmp_path / "source"
    if output == "empty":
        source.touch()
    elif output == "directory":
        source.mkdir()
    getattr(generator, f"generate_{fmt}_report").return_value = (
        str(source) if output else None,
        None,
    )
    result = await service.rerender_report(
        "123", "2026-10-29", "test", render_format=fmt
    )
    assert result["success"] is False
    assert result["reason"]


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["html", "image", "base64"])
async def test_rerender_returns_existing_file(recovery, tmp_path, fmt):
    service, generator = recovery
    source = tmp_path / "source"
    source.write_bytes(b"report content")
    value = (
        "base64://" + base64.b64encode(source.read_bytes()).decode()
        if fmt == "base64"
        else str(source)
    )
    report_format = "image" if fmt == "base64" else fmt
    getattr(generator, f"generate_{report_format}_report").return_value = (value, None)
    service.history_manager.get_analysis.return_value["trace_id"] = "../trace"
    result = await service.rerender_report(
        "../123",
        "2026-10-29",
        "../test",
        render_format=report_format,
        trace_id="../trace",
    )
    assert result["success"] is True
    dest = Path(result["report_path"])
    assert dest.parent == tmp_path / "reports"
    assert dest.read_bytes() == source.read_bytes()
    assert result["from_checkpoint"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["base64://", "data:image/png;base64,"])
async def test_rerender_png_artifact_matches_filename_and_format(recovery, long_png, prefix):
    service, generator = recovery
    generator.generate_image_report.return_value = (prefix + base64.b64encode(long_png).decode(), None)
    result = await service.rerender_report("123", "2026-11-04", "test")
    assert result["success"] is True
    path = Path(result["report_path"])
    assert result["filename"] == path.name
    assert path.suffix == ".png"
    assert path.read_bytes() == long_png


@pytest.mark.asyncio
async def test_rerender_skips_legacy_summary_and_uses_checkpoint(recovery, analysis):
    service, generator = recovery
    service.history_manager.get_analysis.return_value = {"message_count": 7}
    service.checkpoint_store = MagicMock(
        get_checkpoint=MagicMock(
            return_value=AnalysisResultSerializer.serialize(analysis)
        )
    )
    generator.generate_image_report.return_value = ("base64://YWJj", None)
    result = await service.rerender_report("123", "2026-10-29", "test")
    assert result["success"] is True
    assert result["from_checkpoint"] is True
    service.checkpoint_store.get_checkpoint.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["base64://!invalid!", "base64://"])
async def test_rerender_rejects_invalid_base64(recovery, value):
    service, generator = recovery
    generator.generate_image_report.return_value = (value, None)
    assert (await service.rerender_report("123", "2026-10-29", "test"))[
        "success"
    ] is False


@pytest.mark.asyncio
async def test_scoped_rerender_prefers_requested_checkpoint(recovery, analysis):
    service, generator = recovery
    old_snapshot = AnalysisResultSerializer.serialize(analysis)
    service.history_manager.get_analysis.return_value = {
        **old_snapshot,
        "statistics": {"message_count": 999},
        "trace_id": "latest-task",
    }
    service.checkpoint_store = MagicMock(
        get_checkpoint=MagicMock(return_value=old_snapshot)
    )
    generator.generate_image_report.return_value = ("base64://YWJj", None)
    result = await service.rerender_report(
        "123", "2026-10-29", "test", trace_id="requested-task"
    )
    assert result["success"] is True
    assert result["from_checkpoint"] is True
    assert (
        generator.generate_image_report.call_args.kwargs["analysis_result"][
            "statistics"
        ].message_count
        == 10
    )
    service.history_manager.get_analysis.assert_not_awaited()


@pytest.mark.asyncio
async def test_scoped_rerender_rejects_another_task_history(recovery):
    service, generator = recovery
    service.history_manager.get_analysis.return_value["trace_id"] = "latest-task"
    service.checkpoint_store = MagicMock(get_checkpoint=MagicMock(return_value=None))
    result = await service.rerender_report(
        "123", "2026-10-29", "test", trace_id="missing-old-task"
    )
    assert result["success"] is False
    generator.generate_image_report.assert_not_awaited()


@pytest.mark.asyncio
async def test_daily_rerender_inherits_history_source_trace(recovery):
    service, generator = recovery
    service.history_manager.get_analysis.return_value["trace_id"] = "daily-source"
    generator.generate_image_report.return_value = ("base64://YWJj", None)
    result = await service.rerender_report("123", "2026-10-29", "test")
    assert result["success"] is True
    assert result["trace_id"] == "daily-source"


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["image", "html"])
@pytest.mark.parametrize("control", ["\x10", "\x7f"])
async def test_rerender_cleans_only_filename_trace_and_preserves_artifact_owner(
    recovery, tmp_path, long_png, monkeypatch, fmt, control
):
    service, generator = recovery
    original_trace = f"legacy_{control}日常交流群_end"
    service.checkpoint_store = None
    service.history_manager.get_analysis.return_value["trace_id"] = original_trace
    source = tmp_path / "source.html"
    source.write_text("<html>历史报告</html>", encoding="utf-8")
    generator.generate_html_report.return_value = (str(source), None)
    generator.generate_image_report.return_value = (
        "base64://" + base64.b64encode(long_png).decode(),
        None,
    )
    register = AsyncMock()
    monkeypatch.setattr(TraceContext, "register_report", register)

    result = await service.rerender_report(
        "123", "2026-11-07", "miku", render_format=fmt, trace_id=original_trace
    )

    assert result["success"] is True
    dest = Path(result["report_path"])
    assert "legacy_日常交流群_end" in dest.name
    assert control not in dest.name
    assert dest.parent == tmp_path / "reports"
    assert dest.read_bytes() == (long_png if fmt == "image" else source.read_bytes())
    assert result["trace_id"] == original_trace
    register.assert_awaited_once_with(dest, "123", fmt, original_trace)
    if fmt == "html":
        assert (
            generator.generate_html_report.await_args.kwargs["trace_id"]
            == original_trace
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["html", "image"])
async def test_lark_rerender_uses_original_bot_and_namespace(recovery, tmp_path, fmt):
    service, generator = recovery
    original = current_profile.get()
    snapshot = ProfileRun(sid="second:GroupMessage:oc_group")
    service.config_manager.capture_profile.return_value = snapshot
    service.bot_manager.resolve_platform_id.side_effect = lambda value: value
    adapter = service.bot_manager.get_adapter.return_value
    adapter.get_platform_name.return_value = "lark"
    adapter.get_user_avatar_url = AsyncMock(return_value="avatar")
    render = getattr(generator, f"generate_{fmt}_report")
    source = tmp_path / "source"
    source.write_bytes(b"report")

    async def render_legacy(*args, **kwargs):
        """旧任务重绘要固定本次设置，结束后恢复外层上下文。"""
        assert current_profile.get() is snapshot
        return str(source), None

    render.side_effect = render_legacy
    result = await service.rerender_report(
        "oc_group", "2026-10-01", "default", platform_id="second", render_format=fmt
    )
    assert result["success"]
    service.config_manager.capture_profile.assert_called_once_with(snapshot.sid)
    assert current_profile.get() is original
    service.bot_manager.get_adapter.assert_called_once_with("second")
    options = render.await_args.kwargs
    assert options["avatar_cache_namespace"] == "second"
    assert options["allow_alphanumeric_user_ids"] and options["rich_title_mentions"]
    assert await options["avatar_url_getter"]("ou_member") == "avatar"
    adapter.get_user_avatar_url.assert_awaited_once_with("ou_member", size=40)
