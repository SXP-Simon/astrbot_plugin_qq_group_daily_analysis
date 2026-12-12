"""外部绘图插件接入的正常响应与失败回退契约。"""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.infrastructure.drawing.external_drawing_adapter import ExternalDrawingAdapter


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "reference_count"),
    [
        ("success", 0),
        ("success", 1),
        ("success", 2),
        ("inactive", 1),
        ("missing_api", 1),
        ("exception", 1),
        ("rejected", 1),
        ("empty", 1),
        ("bad_paths", 1),
        ("missing_file", 1),
    ],
)
async def test_general_drawing_plugin_returns_bytes_or_none(
    tmp_path, mode, reference_count
):
    output = tmp_path / "comic.png"
    output.write_bytes(b"rendered-image")
    paths = [str(output)]
    if mode == "empty":
        paths = []
    elif mode == "bad_paths":
        paths = 42
    elif mode == "missing_file":
        paths = [str(tmp_path / "missing.png")]
    call = AsyncMock(
        return_value=SimpleNamespace(ok=mode != "rejected", code="timeout", paths=paths)
    )
    if mode == "exception":
        call.side_effect = RuntimeError("network")
    plugin = SimpleNamespace(public_api=SimpleNamespace(generate_image_files=call))
    if mode == "missing_api":
        plugin = SimpleNamespace()
    meta = SimpleNamespace(activated=mode != "inactive", star_cls=plugin)
    context = SimpleNamespace(get_registered_star=lambda name: meta)
    adapter = ExternalDrawingAdapter(context)
    scene = "The protagonist wears a blue flower."
    references = [(f"reference-{i}".encode(), "image/png") for i in range(reference_count)]
    result = await adapter.generate_general(scene, references or None)
    assert result == (b"rendered-image" if mode == "success" else None)
    if mode == "success":
        assert call.await_args.kwargs["reference_image_data"] == (references or None)
        prompt = call.await_args.kwargs["prompt"]
        if not references:
            assert prompt == scene
        else:
            prefix = (
                "The attached image shows"
                if reference_count == 1
                else "The attached images show"
            )
            assert prompt.startswith(f"{prefix} the recurring protagonist")
            assert scene in prompt


@pytest.mark.asyncio
async def test_cancelled_external_render_propagates_cancellation():
    call = AsyncMock(side_effect=asyncio.CancelledError)
    context = SimpleNamespace(
        get_registered_star=lambda name: SimpleNamespace(
            activated=True,
            star_cls=SimpleNamespace(
                public_api=SimpleNamespace(generate_image_files=call)
            ),
        )
    )
    with pytest.raises(asyncio.CancelledError):
        await ExternalDrawingAdapter(context).generate_general("scene", None)


@pytest.mark.asyncio
async def test_general_service_uses_serializable_references_and_fresh_handles(tmp_path):
    path = tmp_path / "comic.png"
    path.write_bytes(b"new-service-image")
    result = {"ok": True, "paths": [str(path)]}
    first = AsyncMock(return_value=result)
    second = AsyncMock(return_value=result)
    require = AsyncMock(side_effect=[
        SimpleNamespace(generate_image_files=first),
        SimpleNamespace(generate_image_files=second),
    ])
    context = SimpleNamespace(service=SimpleNamespace(require=require))
    adapter = ExternalDrawingAdapter(context)
    references = [(b"\xff\x00", "image/png"), (b"second", "image/jpeg")]
    assert await adapter.generate_general("scene", references) == b"new-service-image"
    assert await adapter.generate_general("scene", None) == b"new-service-image"
    assert require.await_count == 2
    require.assert_awaited_with(
        "railgun19457/astrbot_plugin_image_generation", "image-generation", timeout=0
    )
    kwargs = first.await_args.kwargs
    assert kwargs["reference_image_data"] == [
        {"data_base64": base64.b64encode(data).decode("ascii"), "mime_type": mime}
        for data, mime in references
    ]
    assert kwargs["prompt"].startswith("The attached images show")
    assert "scene" in kwargs["prompt"]
    second.assert_awaited_once_with(
        prompt="scene", source="群分析插件", aspect_ratio="16:9",
        reference_image_data=None, timeout_seconds=600,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["unavailable", "timeout", "invalid", "exception", "cancel"])
async def test_general_service_only_uses_legacy_api_before_submission(tmp_path, mode):
    path = tmp_path / "comic.png"
    path.write_bytes(b"legacy")
    legacy = AsyncMock(return_value=SimpleNamespace(ok=True, paths=[path]))
    lookup = Mock(return_value=SimpleNamespace(
        activated=True, star_cls=SimpleNamespace(public_api=SimpleNamespace(generate_image_files=legacy))
    ))
    call = AsyncMock(return_value={"ok": False, "code": "timeout", "paths": [str(path)]})
    require = AsyncMock(return_value=SimpleNamespace(generate_image_files=call))
    if mode == "unavailable":
        require.side_effect = RuntimeError("service unavailable")
    elif mode == "invalid":
        call.return_value = {"ok": True, "paths": "bad"}
    elif mode == "exception":
        call.side_effect = RuntimeError("service unloaded")
    elif mode == "cancel":
        call.side_effect = asyncio.CancelledError
    adapter = ExternalDrawingAdapter(SimpleNamespace(
        service=SimpleNamespace(require=require), get_registered_star=lookup
    ))
    if mode == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await adapter.generate_general("scene", None)
    else:
        result = await adapter.generate_general("scene", None)
        assert result == (b"legacy" if mode == "unavailable" else None)
    if mode == "unavailable":
        legacy.assert_awaited_once()
        call.assert_not_awaited()
    else:
        lookup.assert_not_called()
        call.assert_awaited_once()
