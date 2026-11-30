"""字体管理与独立渲染测试入口的实际行为检查。"""

import asyncio
from io import BytesIO
from unittest.mock import ANY, AsyncMock

import pytest
from PIL import Image
from test_t2i_probe import probe as probe

from src.infrastructure.webui.routes import config_routes


@pytest.mark.asyncio
@pytest.mark.parametrize("ppi", [144, 180, 216])
async def test_typst_probe_uses_plugin_data_and_no_host(probe, tmp_path, monkeypatch, ppi):
    routes, request, _ = probe
    monkeypatch.setattr(config_routes.StarTools, "get_data_dir", lambda name: tmp_path)
    output = BytesIO()
    Image.new("RGB", (480, 180), "#39c5bb").save(output, format="PNG")
    renderer = AsyncMock(return_value=output.getvalue())
    monkeypatch.setattr(config_routes, "render_typst_probe", renderer)
    request.json.return_value = {"render_service": "typst", "typst_ppi": 120, "timeout": 30000, "raster_ppi": ppi}
    result = await routes.api_test_t2i()
    assert result["data"]["status"] == "ok"
    assert renderer.await_args.args == (tmp_path, {"render_service": "typst", "timeout": 30000, "raster_ppi": ppi})
    routes.analysis_service.html_render.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["cdn", "github"])
async def test_font_download_is_serialized_and_uses_managed_directory(probe, tmp_path, monkeypatch, source):
    routes, request, _ = probe
    monkeypatch.setattr(config_routes.StarTools, "get_data_dir", lambda name: tmp_path)
    entered, finish = asyncio.Event(), asyncio.Event()
    calls = []
    async def download(directory, cdn, theme=None, *, name=None, source="cdn", on_progress=None):
        calls.append((directory, cdn, theme, source))
        entered.set()
        await finish.wait()
        return {"directory": str(directory / "typst/fonts"), "files": ["Noto.ttf"], "missing": [], "ready": True}
    monkeypatch.setattr(config_routes, "download_typst_fonts", download)
    request.json.return_value = {"cdn_base_url": "invalid" if source == "github" else "https://cdn.jsdelivr.net/", "source": source, "path": "/not/allowed"}
    task = asyncio.create_task(routes.api_download_typst_fonts())
    await asyncio.wait_for(entered.wait(), 5)
    duplicate = await routes.api_download_typst_fonts()
    assert duplicate["status_code"] == 409
    finish.set()
    assert (await task)["data"]["data"]["ready"] is True
    assert calls == [(tmp_path, config_routes.DEFAULT_CDN_HOST if source == "github" else "https://cdn.jsdelivr.net", None, source)]


@pytest.mark.asyncio
async def test_font_download_rejects_url_credentials(probe, monkeypatch):
    routes, request, _ = probe
    download = AsyncMock()
    monkeypatch.setattr(config_routes, "download_typst_fonts", download)
    request.json.return_value = {"cdn_base_url": "https://user:secret@example.com"}
    assert (await routes.api_download_typst_fonts())["status_code"] == 400
    download.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("engine,output,expected", [
    ("typst", "image", ["both", "native"]),
    ("astrbot", "image", ["both", "web"]),
    ("typst", "html", ["both", "web"]),
    ("typst", "configured", ["both"]),
    ("typst", "all", ["both", "native", "web"]),
])
async def test_template_list_filters_actual_capabilities(monkeypatch, tmp_path, engine, output, expected):
    from unittest.mock import MagicMock
    from src.infrastructure.reporting.templates import HTMLTemplates
    from src.infrastructure.webui.routes import template_routes

    service = MagicMock()
    service.config_manager.get_output_format.return_value = ["image", "html"]
    service.config_manager.get_t2i_rendering_strategy_config.return_value = [{"render_service": engine}]
    service.config_manager.get_custom_report_template_dir.return_value = None
    manager = HTMLTemplates(service.config_manager)
    manager.base_dir = str(tmp_path)
    for name, entries in {
        "web": ("image_template.html", "html_template.html"),
        "native": ("report.typ",),
        "both": ("image_template.html", "html_template.html", "report.typ"),
    }.items():
        directory = tmp_path / name
        directory.mkdir()
        for entry in entries:
            (directory / entry).touch()
    routes = template_routes.TemplateRoutes(service)
    monkeypatch.setattr(routes, "_get_html_templates", lambda: manager)
    monkeypatch.setattr(template_routes, "request", MagicMock(query={"render_format": output}))
    monkeypatch.setattr(template_routes, "json_response", lambda value: value)
    response = await routes.api_get_report_templates()
    assert [item["id"] for item in response["data"]] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("theme,valid", [("HatsuneMiku", True), ("../../outside", False), ([], False)])
async def test_font_download_selects_only_known_theme(probe, tmp_path, monkeypatch, theme, valid):
    routes, request, _ = probe
    monkeypatch.setattr(config_routes.StarTools, "get_data_dir", lambda name: tmp_path)
    download = AsyncMock(return_value={"ready": False})
    monkeypatch.setattr(config_routes, "download_typst_fonts", download)
    request.json.return_value = {"cdn_base_url": "https://cdn.jsdelivr.net", "theme": theme}
    result = await routes.api_download_typst_fonts()
    if valid:
        download.assert_awaited_once_with(tmp_path, "https://cdn.jsdelivr.net", theme=theme, name=None, source="cdn", on_progress=ANY)
    else:
        assert result["status_code"] == 400
        download.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,valid", [("Outfit.ttf", True), ("BlueakaBeta2GBK-Bold.ttf", False), ("Cinzel.ttf", False), ("../outside.ttf", False), ([], False)])
async def test_font_file_route_validates_theme_membership(probe, tmp_path, monkeypatch, name, valid):
    routes, request, _ = probe
    monkeypatch.setattr(config_routes.StarTools, "get_data_dir", lambda _: tmp_path)
    download = AsyncMock(return_value={"ready": False})
    monkeypatch.setattr(config_routes, "download_typst_fonts", download)
    request.json.return_value = {"cdn_base_url": "https://cdn.jsdelivr.net", "theme": "HatsuneMiku", "name": name}
    result = await routes.api_download_typst_fonts()
    if valid:
        download.assert_awaited_once_with(tmp_path, "https://cdn.jsdelivr.net", theme="HatsuneMiku", name=name, source="cdn", on_progress=ANY)
    else:
        assert result["status_code"] == 400
        download.assert_not_called()
