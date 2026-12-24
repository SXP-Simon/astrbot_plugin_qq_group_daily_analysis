"""漫画专用生图模型的配置、单次提交和控制台只读查询。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from test_comic_regressions import _comic_config_manager, _comic_service

from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.config.config_validation import validate_config_for_save
from src.infrastructure.drawing.external_drawing_adapter import ExternalDrawingAdapter
from src.infrastructure.webui.routes import config_routes
from src.infrastructure.webui.routes.config_routes import ConfigRoutes


@pytest.mark.asyncio
@pytest.mark.parametrize("manual", [True, False])
@pytest.mark.parametrize("model", ["  ComfyUI/MOSS-Comic  ", "  ", ""])
async def test_comic_model_only_overrides_current_task(tmp_path, manual, model):
    """手动与定时任务只覆盖当次模型，保留调用身份和默认模型行为。"""
    config = object.__new__(ConfigManager)
    config.config = {"daily_comic": {"drawing_backend": "general_plugin"}}
    if model:
        config.config["daily_comic"]["drawing_general_model"] = model
    validate_config_for_save(config.config)
    path = tmp_path / "comic.png"
    path.write_bytes(b"comic")
    api = SimpleNamespace(
        submit_generation_task=AsyncMock(return_value={"ok": True, "task_id": "id"}),
        wait_generation_result=AsyncMock(return_value={"ok": True, "paths": [str(path)]}),
        cancel_generation_task=AsyncMock(),
        list_models=AsyncMock(),
    )
    context = SimpleNamespace(service=SimpleNamespace(require=AsyncMock(return_value=api)))
    service = _comic_service(
        _comic_config_manager(
            get_drawing_backend=config.get_drawing_backend,
            get_drawing_general_model=config.get_drawing_general_model,
        ),
        SimpleNamespace(generate_image=AsyncMock()),
    )
    service.external_drawing = ExternalDrawingAdapter(context)
    identity = {
        "caller_type": "user" if manual else "system",
        "unified_msg_origin": "bot:GroupMessage:42",
        "group_id": "42",
        "sender_id": "123" if manual else None,
        "is_admin": manual,
    }
    result = await service.generate_comic(
        [{"topic": "话题"}], "42", "bot:GroupMessage:42", caller=identity if manual else None
    )
    assert result == (b"comic", None)
    api.submit_generation_task.assert_awaited_once()
    kwargs = api.submit_generation_task.await_args.kwargs
    assert kwargs.items() >= identity.items()
    if model.strip():
        assert kwargs["model"] == "ComfyUI/MOSS-Comic"
    else:
        assert "model" not in kwargs
    api.list_models.assert_not_called()
    service.drawing_client.generate_image.assert_not_called()


@pytest.mark.parametrize("model", ["无供应商", "/模型", "供应商/  "])
def test_only_validate_model_for_general_backend(model):
    """隐藏的专用模型不影响其他后端保存。"""
    comic = {"drawing_backend": "general_plugin", "drawing_general_model": model}
    with pytest.raises(ValueError, match="供应商/模型"):
        validate_config_for_save({"daily_comic": comic})
    for backend in ("builtin", "big_banana"):
        comic["drawing_backend"] = backend
        validate_config_for_save({"daily_comic": comic})


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("fallback", [True, False])
async def test_unavailable_model_never_resubmits_with_default(legacy, fallback):
    """模型缺失或仅有旧接口时，只按回退开关决定是否调用内置后端。"""
    api = SimpleNamespace(
        submit_generation_task=AsyncMock(return_value={"ok": False, "code": "model_not_found"}),
        wait_generation_result=AsyncMock(),
        cancel_generation_task=AsyncMock(),
    )
    context = SimpleNamespace(
        service=None if legacy else SimpleNamespace(require=AsyncMock(return_value=api)),
        get_registered_star=Mock(),
    )
    service = _comic_service(
        _comic_config_manager(
            get_drawing_backend=lambda: "general_plugin",
            get_drawing_general_model=lambda: "本地/已删除",
            get_drawing_external_fallback=lambda: fallback,
        ),
        SimpleNamespace(generate_image=AsyncMock(return_value=(b"builtin", None))),
    )
    service.external_drawing = ExternalDrawingAdapter(context)
    result = await service.generate_comic([{"topic": "话题"}], "42")
    assert result == (b"builtin" if fallback else None, None)
    assert service.drawing_client.generate_image.await_count == int(fallback)
    assert api.submit_generation_task.await_count == int(not legacy)
    context.get_registered_star.assert_not_called()
    api.wait_generation_result.assert_not_called()


@pytest.mark.asyncio
async def test_comic_models_only_exports_ordered_identifiers():
    """控制台仅获得可用标识，不暴露原始响应或修改模型。"""
    api = SimpleNamespace(
        list_models=AsyncMock(return_value={
            "available_models": ["本地/漫画", None, " ", "本地/漫画", "云端/图像"],
            "global_default_model": "其他/默认",
            "api_key": "私密数据",
        }),
        submit_generation_task=AsyncMock(),
    )
    context = SimpleNamespace(service=SimpleNamespace(require=AsyncMock(return_value=api)))
    response = await ConfigRoutes(None, context=context).api_comic_models()
    assert response["data"] == {"status": "ok", "data": ["本地/漫画", "云端/图像"]}
    api.list_models.assert_awaited_once_with()
    api.submit_generation_task.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("api", "reason"),
    [
        (None, "服务不可用"),
        (SimpleNamespace(), "不支持查询模型"),
        (SimpleNamespace(list_models=Mock(return_value=[])), "未返回异步任务"),
        (SimpleNamespace(list_models=AsyncMock(return_value={})), "格式不正确"),
        (SimpleNamespace(list_models=AsyncMock(side_effect=TimeoutError("私密数据"))), "查询超时"),
        (SimpleNamespace(list_models=AsyncMock(side_effect=ValueError("私密数据"))), "ValueError"),
    ],
)
async def test_comic_model_list_error_is_safe(api, reason, monkeypatch):
    """日志区分失败原因，日志与页面均不透出上游异常正文。"""
    warning = Mock()
    monkeypatch.setattr(config_routes.logger, "warning", warning)
    context = SimpleNamespace(service=SimpleNamespace(require=AsyncMock(return_value=api)))
    response = await ConfigRoutes(None, context=context).api_comic_models()
    assert response["status_code"] == 503
    assert "私密数据" not in str(response)
    warning.assert_called_once()
    assert reason in warning.call_args.args[0]
    assert "私密数据" not in str(warning.call_args)


@pytest.mark.asyncio
async def test_dynamic_drawing_service_checks_all_methods_before_submit(tmp_path):
    """兼容宿主动态代理，缺少取消能力时不能提前提交任务。"""
    output = tmp_path / "comic.png"
    output.write_bytes(b"comic")
    methods = {
        "list_models": AsyncMock(return_value={"available_models": ["本地/漫画"]}),
        "submit_generation_task": AsyncMock(return_value={"ok": True, "task_id": "id"}),
        "wait_generation_result": AsyncMock(return_value={"ok": True, "paths": [output]}),
    }

    class Handle:
        """按方法名动态解析，模拟 AstrBot 服务句柄。"""

        def __getattr__(self, name):
            if name not in methods:
                raise AttributeError(name)
            return methods[name]

    adapter = ExternalDrawingAdapter(
        SimpleNamespace(service=SimpleNamespace(require=AsyncMock(return_value=Handle())))
    )
    caller = {
        "caller_type": "system",
        "unified_msg_origin": "bot:GroupMessage:42",
        "group_id": "42",
        "sender_id": None,
        "is_admin": False,
    }
    assert await adapter.list_general_models() == ["本地/漫画"]
    assert await adapter.generate_general("分镜", None, caller, model="本地/漫画") is None
    methods["submit_generation_task"].assert_not_called()
    methods["cancel_generation_task"] = AsyncMock()
    assert await adapter.generate_general("分镜", None, caller, model="本地/漫画") == b"comic"
    methods["submit_generation_task"].assert_awaited_once()
    assert methods["submit_generation_task"].await_args.kwargs["model"] == "本地/漫画"


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize(
    ("configured_ratio", "configured_resolution", "expected_ratio", "expected_resolution"),
    [
        (None, None, "16:9", None),
        ("16:9", "auto", "16:9", None),
        ("9:16", None, "9:16", None),
        ("9:16", "2K", "9:16", "2K"),
        ("9:16", "1.5K", "9:16", "1.5K"),
    ],
)
async def test_comic_general_aspect_ratio_and_resolution_independent_from_builtin(
    tmp_path,
    legacy,
    configured_ratio,
    configured_resolution,
    expected_ratio,
    expected_resolution,
):
    """未配置保留 16:9 且省略分辨率（不受内置供应商影响），显式配置时新旧接口均透传。"""
    config = object.__new__(ConfigManager)
    daily_comic: dict[str, object] = {
        "drawing_backend": "general_plugin",
        "drawing_provider_overrides": [
            {"__template_key": "google", "aspect_ratio": "9:16", "image_size": "4K"}
        ],
    }
    if configured_ratio is not None:
        daily_comic["drawing_general_aspect_ratio"] = configured_ratio
    if configured_resolution is not None:
        daily_comic["drawing_general_resolution"] = configured_resolution
    config.config = {"daily_comic": daily_comic}
    validate_config_for_save(config.config)

    path = tmp_path / "comic.png"
    path.write_bytes(b"comic-ratio")
    submit = AsyncMock(
        return_value=SimpleNamespace(ok=True, task_id="id")
        if legacy
        else {"ok": True, "task_id": "id"}
    )
    wait = AsyncMock(
        return_value=SimpleNamespace(ok=True, paths=[path])
        if legacy
        else {"ok": True, "paths": [str(path)]}
    )
    api = SimpleNamespace(
        submit_generation_task=submit,
        wait_generation_result=wait,
        cancel_generation_task=Mock() if legacy else AsyncMock(),
    )
    context = (
        SimpleNamespace(
            service=None,
            get_registered_star=Mock(
                return_value=SimpleNamespace(
                    activated=True, star_cls=SimpleNamespace(public_api=api)
                )
            ),
        )
        if legacy
        else SimpleNamespace(service=SimpleNamespace(require=AsyncMock(return_value=api)))
    )
    service = _comic_service(
        _comic_config_manager(
            get_drawing_backend=config.get_drawing_backend,
            get_drawing_general_model=config.get_drawing_general_model,
            get_drawing_general_aspect_ratio=config.get_drawing_general_aspect_ratio,
            get_drawing_general_resolution=config.get_drawing_general_resolution,
        ),
        SimpleNamespace(generate_image=AsyncMock()),
    )
    service.external_drawing = ExternalDrawingAdapter(context)
    result = await service.generate_comic([{"topic": "话题"}], "42")
    assert result == (b"comic-ratio", None)
    submit.assert_awaited_once()
    submitted = submit.await_args.kwargs
    assert submitted["aspect_ratio"] == expected_ratio
    if expected_resolution is None:
        assert "resolution" not in submitted
    else:
        assert submitted["resolution"] == expected_resolution
    service.drawing_client.generate_image.assert_not_called()


def test_only_validate_general_aspect_ratio_and_resolution_for_general_backend():
    """通用生图后端校验合法宽高比与分辨率，切换其他后端时隐藏并放行原值。"""
    for field, bad_value in (
        ("drawing_general_aspect_ratio", "21:9"),
        ("drawing_general_resolution", "8K"),
    ):
        comic = {"drawing_backend": "general_plugin", field: bad_value}
        with pytest.raises(ValueError, match="预设选项"):
            validate_config_for_save({"daily_comic": comic})
        for backend in ("builtin", "big_banana"):
            comic["drawing_backend"] = backend
            validate_config_for_save({"daily_comic": comic})
