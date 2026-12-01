"""验证自定义分析模块的 WebUI HTTP 行为。"""

from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from src.domain.value_objects.extension_module import ExtensionModuleRunError
from src.infrastructure.webui.routes import analysis_module_routes as route


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch):
    """保存用内存替身，试跑只通过独立的服务方法。"""
    service = Mock()
    sample_request = AsyncMock()
    monkeypatch.setattr(route, "request", sample_request)
    monkeypatch.setattr(
        route,
        "json_response",
        lambda data, **kwargs: {
            "code": kwargs.get("status_code", 200),
            "body": data,
            "headers": kwargs.get("headers", {}),
        },
    )
    monkeypatch.setattr(
        route,
        "error_response",
        lambda message, **kwargs: {"code": kwargs["status_code"], "message": message},
    )
    service.list_extension_modules.return_value = []
    service.preview_extension_module = AsyncMock()
    return route.AnalysisModuleRoutes(service), service, sample_request


@pytest.mark.asyncio
async def test_ignores_stale_save_but_accepts_matching_version(services):
    """两个页面不能静默覆盖彼此；有效版本才触发保存。"""
    routes, service, request = services
    response = await routes.api_list()
    revision = response["body"]["data"]["revision"]
    assert response["headers"]["Cache-Control"] == "no-store"
    request.json.return_value = {"modules": [], "revision": "0" * 64}
    assert (await routes.api_save())["code"] == 409
    service.save_extension_modules.assert_not_called()
    request.json.return_value["revision"] = revision
    service.save_extension_modules.return_value = []
    assert (await routes.api_save())["body"]["data"]["revision"] == revision
    service.save_extension_modules.assert_called_once_with([])


@pytest.mark.asyncio
async def test_preview_accepts_only_pasted_sample_and_never_saves(services):
    """空样例不会发给模型，成功试跑也不更新配置。"""
    routes, service, request = services
    request.json.return_value = {"module": {}, "sample": "  "}
    assert (await routes.api_preview())["code"] == 400
    service.preview_extension_module.assert_not_called()
    request.json.return_value["sample"] = "示例：周六一起去图书馆"
    service.preview_extension_module.return_value = {
        "id": "activity", "title": "活动", "fields": [{"label": "时间", "value": "周六"}]
    }
    response = await routes.api_preview()
    assert response["body"]["data"]["result"]["fields"][0]["value"] == "周六"
    assert response["headers"]["Cache-Control"] == "no-store"
    service.preview_extension_module.assert_awaited_once_with(
        {}, "示例：周六一起去图书馆"
    )
    service.save_extension_modules.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_provider_output_is_actionable(services):
    """无效模型结果提示重试，不显示原始模型回复。"""
    routes, service, request = services
    request.json.return_value = {"module": {}, "sample": "周六"}
    service.preview_extension_module.side_effect = ExtensionModuleRunError(
        "模型回复不符合字段要求"
    )
    assert (await routes.api_preview()) == {
        "code": 502,
        "message": "模型回复不符合字段要求",
    }


@pytest.mark.asyncio
async def test_missing_service_and_bad_json(services):
    """宿主未启动及损坏请求应得到可区分的错误。"""
    routes, _service, request = services
    assert (await route.AnalysisModuleRoutes(None).api_list())["code"] == 503
    request.json.side_effect = ValueError("非 JSON")
    assert (await routes.api_save())["code"] == 400
    assert (await routes.api_preview())["code"] == 400
