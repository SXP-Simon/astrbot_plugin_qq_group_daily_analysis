"""验证活动安排从表格声明、指定群到真实报告的通路。"""

import base64
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from src.application.services.analysis_serializer import AnalysisResultSerializer
from src.application.services.extension_module_service import ExtensionModuleService
from src.application.services.pipeline_context import PipelineContext
from src.application.services.task_guard import TaskGuard
from src.domain.value_objects import TokenUsage
from src.domain.value_objects.extension_module import (
    ExtensionModuleRunError,
    build_extension_result,
    parse_extension_definition,
)
from src.domain.value_objects.unified_message import UnifiedMessage
from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.persistence.extension_module_store import ExtensionModuleStore
from src.infrastructure.reporting.generators import ReportGenerator
from src.infrastructure.reporting.module_preview import render_module_preview
from src.infrastructure.webui.routes import analysis_module_routes as route


def activity():
    """返回管理员在界面里能定义的三列表格。"""
    return {
        "id": "activities", "title": "学校社团活动安排",
        "instructions": "只摘录确认过的活动，不猜地点。",
        "fields": [
            {"key": key, "label": value, "kind": "text"}
            for key, value in (("time", "时间"), ("place", "地点"), ("owner", "负责人"))
        ],
        "enabled": True,
        "groups": [{"platform": "bot-qq", "group_id": "01"}],
        "output": "table",
        "presentation": {"layout": "table", "placement": "after_topics"},
    }


def result():
    """复用一份样例，通过两种渲染器输出。"""
    return build_extension_result(parse_extension_definition(activity()), {"rows": [
        {"time": "周五三点", "place": "图书馆 <script>仅文字</script>", "owner": "小雨"},
        {"time": "下周一中午", "place": "", "owner": "小周"},
    ]})


@pytest.mark.parametrize("bad_rows", [[{"time": "周五", "place": "图书馆"}], [{}] * 9, ["无效行"],
                                      [{"time": "字" * 121, "place": "", "owner": ""}]])
def test_bad_table_shape_does_not_guess_missing_columns(bad_rows):
    """超过预算或缺列返回明确错误，空白由模型表示。"""
    with pytest.raises(ExtensionModuleRunError):
        build_extension_result(parse_extension_definition(activity()), {"rows": bad_rows})


def test_table_layout_and_values_remain_in_history():
    """历史报告与后来修改的配置无关。"""
    snapshot = result()
    encoded = AnalysisResultSerializer.serialize({"extension_modules": [snapshot]})
    assert AnalysisResultSerializer.deserialize(encoded)["extension_modules"] == [snapshot]
    assert snapshot["table"]["rows"][1] == ["下周一中午", "", "小周"]
    new = activity()
    new["fields"][0]["label"] = "发布后改名"
    assert snapshot["table"]["columns"][0] == "时间"


@pytest.mark.asyncio
async def test_only_the_selected_bot_and_group_call_the_model(tmp_path):
    """即使另一机器人使用同群号，也没有读取到模块样本。"""
    store = ExtensionModuleStore(tmp_path)
    fake = AsyncMock(return_value=(result(), TokenUsage()))
    service = ExtensionModuleService(SimpleNamespace(analyze_extension_module=fake), TaskGuard(), store)
    service.save([activity()])
    messages = [UnifiedMessage("1", "author", "发言者", "01", "周五开会")]
    identity = PipelineContext(None, None, "01", "2026-12-01")
    assert await service.run_daily(identity, messages, "unused", TokenUsage(), platform="other-bot") == []
    other_group = PipelineContext(None, None, "02", "2026-12-01")
    assert await service.run_daily(other_group, messages, "unused", TokenUsage(), platform="bot-qq") == []
    fake.assert_not_called()
    assert await service.run_daily(identity, messages, "unused", TokenUsage(), platform="bot-qq") == [result()]
    fake.assert_awaited_once()
    with pytest.raises(ValueError):
        service.save([{**activity(), "groups": []}])


@pytest.mark.asyncio
@pytest.mark.parametrize(("theme", "placement"), [("spring_festival", "after_topics"), ("hack", "before_footer")])
async def test_real_html_preview_exposes_effective_slot_and_escapes_cells(tmp_path, theme, placement):
    """HTML 样张可用时，即便未装 Typst 字体仍向用户展示。"""
    config = object.__new__(ConfigManager)
    config.config = {}
    generator = ReportGenerator(config, tmp_path)
    try:
        preview = await render_module_preview(generator, result(), theme)
        assert preview["placement"] == placement
        assert preview["typst_data_url"] is None and preview["typst_error"]
        html = preview["html"]
        assert html.count('data-analysis-module-id="activities"') == 1
        assert '<th scope="col">时间</th>' in html
        assert "&lt;script&gt;仅文字&lt;/script&gt;" in html
        assert "<script>仅文字</script>" not in html
        if theme == "spring_festival":
            assert html.index("示例话题") < html.index("学校社团活动安排") < html.index("<footer>")
        assert not (tmp_path / "reports").exists()
    finally:
        await generator.close()


@pytest.mark.asyncio
async def test_render_route_does_not_call_analysis_service(monkeypatch):
    """换版式只走渲染；非法主题不应触及本地模板。"""
    analyzer = AsyncMock()
    actual = AsyncMock(return_value={"html": "<html></html>", "typst_data_url": None, "typst_error": "字体", "placement": "before_footer"})
    request = SimpleNamespace(json=AsyncMock(return_value={
        "theme": "hack", "result": result(),
        "presentation": {"layout": "cards", "placement": "after_topics"},
    }))
    monkeypatch.setattr(route, "request", request)
    monkeypatch.setattr(route, "render_module_preview", actual)
    monkeypatch.setattr(route, "json_response", lambda data, **_: data)
    monkeypatch.setattr(route, "error_response", lambda msg, **kw: {"message": msg, **kw})
    routes = route.AnalysisModuleRoutes(analyzer, object())
    assert (await routes.api_render())["data"]["placement"] == "before_footer"
    assert actual.await_args.args[1]["presentation"]["layout"] == "cards"
    analyzer.assert_not_called()
    request.json.return_value["theme"] = "../../outside"
    assert (await routes.api_render())["status_code"] == 400
    assert actual.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("theme", "layout"), [("simple", "table"), ("spring_festival", "cards")])
async def test_native_typst_table_and_cards(tmp_path, monkeypatch, theme, layout):
    """真实编译两种展示并保留结果，不调用外部截图服务。"""
    import os
    from src.infrastructure.reporting.typst_resources import TypstAssets
    configured = os.environ.get("TYPST_TEST_FONTS")
    if not configured:
        pytest.skip("需要配置本地 Typst 测试字体")
    fonts = tmp_path / "typst"
    fonts.mkdir()
    (fonts / "fonts").symlink_to(Path(configured).resolve(), target_is_directory=True)
    monkeypatch.setattr(TypstAssets, "localize", AsyncMock(return_value=""))
    config = object.__new__(ConfigManager)
    config.config = {}
    generator = ReportGenerator(config, tmp_path)
    try:
        sample = result()
        sample["presentation"]["layout"] = layout
        preview = await render_module_preview(generator, sample, theme)
        assert preview["typst_data_url"], preview["typst_error"]
        raw = base64.b64decode(preview["typst_data_url"].split(",", 1)[1])
        with Image.open(BytesIO(raw)) as image:
            assert image.width == 940 and image.height > 900
        assert not list((fonts / "jobs").iterdir())
    finally:
        await generator.close()
