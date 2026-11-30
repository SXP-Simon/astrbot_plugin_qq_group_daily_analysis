"""随机模板的选择范围、固定回退与单任务一致性。"""

from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from src.infrastructure.config import config_manager
from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.reporting.dispatcher import ReportDispatcher
from src.shared.report_language import resolve_report_language
from src.shared.trace_context import TraceContext


@pytest.fixture
def config(tmp_path, monkeypatch):
    manager = object.__new__(ConfigManager)
    manager.config = {
        "basic": {
            "report_template": "scrapbook",
            "report_language": "en",
            "output_format": ["image", "html"],
        },
    }
    monkeypatch.setattr(config_manager.StarTools, "get_data_dir", lambda _: tmp_path)
    monkeypatch.setattr(TraceContext, "current", lambda: None)
    return manager


def test_candidates_skip_missing_and_incompatible_templates(config, tmp_path, monkeypatch):
    installed = tmp_path / "custom_t2i_templates" / "reporting_templates"
    web = installed / "web"
    native = installed / "native"
    web.mkdir(parents=True)
    native.mkdir()
    (web / "image_template.html").touch()
    (native / "report.typ").touch()
    pool = ["missing", "HatsuneMiku", "web", "web", "native", "../outside", None]
    config.config["basic"]["report_template_pool"] = pool
    choose = Mock(side_effect=lambda candidates: candidates[-1])
    monkeypatch.setattr(config_manager.random, "choice", choose)

    assert config.select_report_template(["image", "html"]) == "web"
    choose.assert_called_once_with(["HatsuneMiku", "web"])
    config.config["t2i_rendering"] = {
        "t2i_rendering_strategies": [{"__template_key": "typst"}],
    }
    assert config.select_report_template(["image", "html"]) == "HatsuneMiku"
    assert choose.call_args.args == (["HatsuneMiku"],)
    assert config.config["basic"]["report_template_pool"] == pool


@pytest.mark.parametrize("pool", [None, [], ["missing"], "HatsuneMiku"])
def test_empty_or_invalid_pool_uses_fixed_template(config, monkeypatch, pool):
    if pool is not None:
        config.config["basic"]["report_template_pool"] = pool
    choose = Mock()
    monkeypatch.setattr(config_manager.random, "choice", choose)

    assert config.select_report_template(["image"]) == "scrapbook"
    choose.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_trace", [False, True])
async def test_dispatch_draws_once_for_image_and_html(config, monkeypatch, with_trace):
    config.config["basic"]["report_template_pool"] = ["HatsuneMiku", "hack"]
    choose = Mock(side_effect=["HatsuneMiku", "hack"])
    monkeypatch.setattr(config_manager.random, "choice", choose)
    if with_trace:
        trace = TraceContext(trace_id="report")
        monkeypatch.setattr(TraceContext, "current", lambda: trace)
        assert config.select_report_template(["image", "html"]) == "HatsuneMiku"
        assert resolve_report_language(config) == "en"

    dispatcher = ReportDispatcher(config, MagicMock(), MagicMock())
    dispatcher._dispatch_image = AsyncMock(return_value=True)
    dispatcher._dispatch_html = AsyncMock(return_value=True)
    assert await dispatcher.dispatch("group", {})
    for send in (dispatcher._dispatch_image, dispatcher._dispatch_html):
        send.assert_awaited_once_with("group", {}, None, template_theme="HatsuneMiku")
    choose.assert_called_once_with(["HatsuneMiku", "hack"])

    if with_trace:
        new_trace = TraceContext(trace_id="next-report")
        monkeypatch.setattr(TraceContext, "current", lambda: new_trace)
        assert config.select_report_template(["image", "html"]) == "hack"
        assert resolve_report_language(config) is None


def test_explicit_template_wins_and_text_only_does_not_draw(config, monkeypatch):
    config.config["basic"]["report_template_pool"] = ["HatsuneMiku"]
    trace = TraceContext(trace_id="report")
    monkeypatch.setattr(TraceContext, "current", lambda: trace)
    choose = Mock()
    monkeypatch.setattr(config_manager.random, "choice", choose)

    assert config.select_report_template(["text"]) == "scrapbook"
    trace.metadata["override_template_name"] = "ATRI"
    assert config.select_report_template(["image"]) == "ATRI"
    assert resolve_report_language(config) is None
    choose.assert_not_called()
