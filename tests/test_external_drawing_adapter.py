"""外部绘图插件接入的正常响应与失败回退契约。"""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.infrastructure.drawing.external_drawing_adapter import ExternalDrawingAdapter


CALLER = {
    "unified_msg_origin": "bot:GroupMessage:42%123",
    "group_id": "123",
    "sender_id": "42",
    "is_admin": True,
    "caller_type": "user",
}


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
        return_value=SimpleNamespace(ok=mode != "rejected", task_id="legacy")
    )
    api = SimpleNamespace(
        submit_generation_task=call,
        wait_generation_result=AsyncMock(
            return_value=SimpleNamespace(ok=True, paths=paths)
        ),
        cancel_generation_task=Mock(),
    )
    if mode == "exception":
        call.side_effect = RuntimeError("network")
    plugin = SimpleNamespace(public_api=api)
    if mode == "missing_api":
        plugin = SimpleNamespace()
    meta = SimpleNamespace(activated=mode != "inactive", star_cls=plugin)
    context = SimpleNamespace(get_registered_star=lambda name: meta)
    adapter = ExternalDrawingAdapter(context)
    scene = "The protagonist wears a blue flower."
    references = [
        (f"reference-{i}".encode(), "image/png") for i in range(reference_count)
    ]
    result = await adapter.generate_general(scene, references or None, CALLER)
    assert result == (b"rendered-image" if mode == "success" else None)
    api.cancel_generation_task.assert_not_called()
    if mode == "success":
        assert call.await_args.kwargs.items() >= CALLER.items()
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
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize(
    "mode",
    [
        "stop",
        "timeout",
        "deadline",
        "wait_error",
        "cancel_error",
        "late_accept",
        "late_result",
    ],
)
async def test_interrupt_cancels_only_the_submitted_job(legacy, mode):
    started = asyncio.Event()

    async def submit_task(**kwargs):
        if mode == "late_accept":
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                pass
        return SimpleNamespace(**submit) if legacy else submit

    async def wait(task_id, *, timeout_seconds):
        assert mode != "late_accept"
        assert task_id == "owned" and timeout_seconds == 600
        started.set()
        if mode == "timeout":
            return (
                SimpleNamespace(ok=False, code="timeout")
                if legacy
                else {"ok": False, "code": "timeout"}
            )
        if mode == "deadline":
            raise TimeoutError
        if mode == "wait_error":
            raise RuntimeError("service unloaded")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            if mode == "late_result":
                return {"ok": True, "paths": []}
            raise

    submit = {"ok": True, "task_id": "owned"}
    cancel = (
        Mock(return_value=SimpleNamespace(ok=True))
        if legacy
        else AsyncMock(return_value={"ok": True})
    )
    if mode == "cancel_error":
        cancel.side_effect = RuntimeError("unloaded")
    api = SimpleNamespace(
        submit_generation_task=AsyncMock(side_effect=submit_task),
        wait_generation_result=wait,
        cancel_generation_task=cancel,
    )
    if legacy:
        context = SimpleNamespace(
            get_registered_star=lambda _: SimpleNamespace(
                activated=True, star_cls=SimpleNamespace(public_api=api)
            )
        )
    else:
        context = SimpleNamespace(
            service=SimpleNamespace(require=AsyncMock(return_value=api))
        )
    task = asyncio.create_task(
        ExternalDrawingAdapter(context).generate_general("scene", None, CALLER)
    )
    await asyncio.wait_for(started.wait(), 1)
    if mode in ("stop", "cancel_error", "late_accept", "late_result"):
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        with pytest.raises(RuntimeError, match="owned"):
            await task
    api.submit_generation_task.assert_awaited_once()
    cancel.assert_called_once_with(
        "owned", unified_msg_origin=CALLER["unified_msg_origin"]
    )
    if not legacy:
        cancel.assert_awaited_once()


@pytest.mark.asyncio
async def test_general_service_uses_serializable_references_and_fresh_handles(tmp_path):
    path = tmp_path / "comic.png"
    path.write_bytes(b"new-service-image")
    result = {"ok": True, "paths": [str(path)]}
    first, second = (
        AsyncMock(return_value={"ok": True, "task_id": key}) for key in ("a", "b")
    )
    wait = AsyncMock(return_value=result)
    cancel = AsyncMock()
    require = AsyncMock(
        side_effect=[
            SimpleNamespace(
                submit_generation_task=submit,
                wait_generation_result=wait,
                cancel_generation_task=cancel,
            )
            for submit in (first, second)
        ]
    )
    context = SimpleNamespace(service=SimpleNamespace(require=require))
    adapter = ExternalDrawingAdapter(context)
    references = [(b"\xff\x00", "image/png"), (b"second", "image/jpeg")]
    assert (
        await adapter.generate_general("scene", references, CALLER)
        == b"new-service-image"
    )
    assert await adapter.generate_general("scene", None, CALLER) == b"new-service-image"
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
        prompt="scene",
        source="群分析插件",
        aspect_ratio="16:9",
        reference_image_data=None,
        **CALLER,
    )
    assert [call.args for call in wait.await_args_list] == [("a",), ("b",)]
    cancel.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "unavailable",
        "rate_limited",
        "rejected",
        "prompt_blocked",
        "invalid",
        "exception",
        "cancel",
        "cancelled",
    ],
)
async def test_general_service_only_uses_legacy_api_before_submission(tmp_path, mode):
    path = tmp_path / "comic.png"
    path.write_bytes(b"legacy")
    legacy = AsyncMock(return_value=SimpleNamespace(ok=True, task_id="legacy"))
    legacy_api = SimpleNamespace(
        submit_generation_task=legacy,
        wait_generation_result=AsyncMock(
            return_value=SimpleNamespace(ok=True, paths=[path])
        ),
        cancel_generation_task=Mock(),
    )
    lookup = Mock(
        return_value=SimpleNamespace(
            activated=True, star_cls=SimpleNamespace(public_api=legacy_api)
        )
    )
    call = AsyncMock(return_value={"ok": False, "code": mode})
    api = SimpleNamespace(
        submit_generation_task=call,
        wait_generation_result=AsyncMock(
            return_value={"ok": False, "code": "cancelled"}
        ),
        cancel_generation_task=AsyncMock(),
    )
    require = AsyncMock(return_value=api)
    if mode == "unavailable":
        require.side_effect = RuntimeError("service unavailable")
    elif mode in ("invalid", "cancelled"):
        call.return_value = {"ok": True, "task_id": "mine"}
        if mode == "invalid":
            api.wait_generation_result.return_value = {"ok": True, "paths": "bad"}
    elif mode == "exception":
        call.side_effect = RuntimeError("service unloaded")
    elif mode == "cancel":
        call.side_effect = asyncio.CancelledError
    adapter = ExternalDrawingAdapter(
        SimpleNamespace(
            service=SimpleNamespace(require=require), get_registered_star=lookup
        )
    )
    if mode == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await adapter.generate_general("scene", None, CALLER)
    elif mode in ("rate_limited", "rejected", "prompt_blocked", "cancelled"):
        with pytest.raises(RuntimeError, match=mode):
            await adapter.generate_general("scene", None, CALLER)
    else:
        result = await adapter.generate_general("scene", None, CALLER)
        assert result == (b"legacy" if mode == "unavailable" else None)
    if mode == "unavailable":
        legacy.assert_awaited_once()
        call.assert_not_awaited()
    else:
        lookup.assert_not_called()
        call.assert_awaited_once()
    api.cancel_generation_task.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize(
    ("aspect_ratio", "resolution", "expected_ratio", "expected_resolution"),
    [
        (None, None, "16:9", None),
        ("9:16", None, "9:16", None),
        ("9:16", "auto", "9:16", None),
        ("9:16", "2K", "9:16", "2K"),
    ],
)
async def test_general_aspect_ratio_and_resolution_forwarded_for_both_apis(
    tmp_path, legacy, aspect_ratio, resolution, expected_ratio, expected_resolution
):
    """未传比例默认 16:9、未传或 auto 省略 resolution，显式传入时新旧接口均透传。"""
    path = tmp_path / "comic.png"
    path.write_bytes(b"aspect-image")
    references = [(b"\x89PNG\r\n", "image/png")]
    submit = AsyncMock(
        return_value={"ok": True, "task_id": "t1"}
        if not legacy
        else SimpleNamespace(ok=True, task_id="t1")
    )
    wait = AsyncMock(
        return_value={"ok": True, "paths": [str(path)]}
        if not legacy
        else SimpleNamespace(ok=True, paths=[path])
    )
    cancel = AsyncMock() if not legacy else Mock()
    api = SimpleNamespace(
        submit_generation_task=submit,
        wait_generation_result=wait,
        cancel_generation_task=cancel,
    )
    if legacy:
        context = SimpleNamespace(
            service=None,
            get_registered_star=Mock(
                return_value=SimpleNamespace(
                    activated=True, star_cls=SimpleNamespace(public_api=api)
                )
            ),
        )
    else:
        context = SimpleNamespace(
            service=SimpleNamespace(require=AsyncMock(return_value=api)),
            get_registered_star=Mock(),
        )

    adapter = ExternalDrawingAdapter(context)
    call_kwargs: dict[str, str] = {}
    if aspect_ratio is not None:
        call_kwargs["aspect_ratio"] = aspect_ratio
    if resolution is not None:
        call_kwargs["resolution"] = resolution
    output = await adapter.generate_general("scene", references, CALLER, **call_kwargs)
    assert output == b"aspect-image"
    submit.assert_awaited_once()
    submitted = submit.await_args.kwargs
    assert submitted["aspect_ratio"] == expected_ratio
    if expected_resolution is None:
        assert "resolution" not in submitted
    else:
        assert submitted["resolution"] == expected_resolution
    if legacy:
        assert submitted["reference_image_data"] == references
    else:
        assert submitted["reference_image_data"] == [
            {
                "data_base64": base64.b64encode(references[0][0]).decode("ascii"),
                "mime_type": "image/png",
            }
        ]
