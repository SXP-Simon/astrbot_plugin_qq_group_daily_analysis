"""Web API 兼容层 (Web Compatibility Layer)

封装 AstrBot 核心 Web 接口导入与单测环境回退实现，并提供动态测试 Mock 代理与请求协议契约。
"""

from __future__ import annotations

import inspect
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, Protocol, TypeAlias, runtime_checkable

from ...shared.type_guards import is_string_mapping

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fastapi.responses import FileResponse, JSONResponse, Response
    from starlette.responses import StreamingResponse

    WebApiResponse: TypeAlias = (
        JSONResponse | StreamingResponse | FileResponse | Response | dict[str, object]
    )
else:
    try:
        from fastapi.responses import FileResponse, JSONResponse, Response
        from starlette.responses import StreamingResponse

        WebApiResponse = (
            JSONResponse
            | StreamingResponse
            | FileResponse
            | Response
            | dict[str, object]
        )
    except ImportError:
        WebApiResponse = dict[str, object]


_real_json_response: object = None
_real_error_response: object = None
_real_request: object = None
_real_stream_response: object = None

try:
    from astrbot.api.web import (
        error_response as _core_error_response,
    )
    from astrbot.api.web import (
        json_response as _core_json_response,
    )
    from astrbot.api.web import (
        request as _core_request,
    )
    from astrbot.api.web import (
        stream_response as _core_stream_response,
    )

    _real_json_response = _core_json_response
    _real_error_response = _core_error_response
    _real_request = _core_request
    _real_stream_response = _core_stream_response
except (ImportError, AttributeError):
    pass


@runtime_checkable
class UploadedFileMapping(Protocol):
    """宿主多值文件映射的读取契约。"""

    def items(self) -> Iterable[tuple[str, object]]: ...


@runtime_checkable
class RequestProtocol(Protocol):
    """Web 请求对象结构化契约协议。"""

    @property
    def query(self) -> dict[str, str]:
        """查询参数字典。"""
        ...

    @property
    def headers(self) -> dict[str, str]:
        """HTTP 请求标头字典。"""
        ...

    @property
    def query_params(self) -> dict[str, str]:
        """Starlette/FastAPI 查询参数兼容字典。"""
        ...

    async def files(self) -> dict[str, object]:
        """上传文件映射字典。"""
        ...

    async def json(self) -> dict[str, object]:
        """异步解析 JSON 请求体。"""
        ...


class _RequestProxy:
    """动态 Request 代理对象，自动路由至真实环境或测试 Mock 目标。"""

    def _get_target(self) -> object:
        """获取当前活跃的底层请求对象。

        Returns:
            优先返回核心代理，其次使用旧版宿主的 Quart 请求上下文。
            离线测试可使用插件的模拟请求。
        """
        # 正式请求必须直接使用宿主上下文，避免扫描全局模块及误选其他插件。
        if _real_request is not None:
            return _real_request

        # 4.24.1 由 Quart 直接调用处理器。只使用已加载的宿主和当前请求，
        # 避免引入对 Quart 的强依赖或在不同请求间缓存代理。
        quart = sys.modules.get("quart")
        has_context = getattr(quart, "has_request_context", None)
        if callable(has_context) and has_context():
            legacy = getattr(quart, "request", None)
            if legacy is not None:
                # 仅桥接查询参数和 JSON。旧宿主不能返回由压缩请求头触发的 Starlette 响应。
                return SimpleNamespace(query=legacy.args, json=legacy.get_json)

        # 仅离线测试保留桥接模块 Mock，兼容完整包名和 src 两种导入路径。
        bridge_modules = (
            f"{__package__}.plugin_page_bridge",
            "src.infrastructure.webui.plugin_page_bridge",
            "astrbot_plugin_qq_group_daily_analysis.src.infrastructure.webui.plugin_page_bridge",
        )
        for module_name in bridge_modules:
            mod = sys.modules.get(module_name)
            if mod:
                req = getattr(mod, "request", None)
                if req is not None and type(req).__name__ != "_RequestProxy":
                    return req
        return None

    @property
    def query(self) -> dict[str, str]:
        """获取查询参数字典。"""
        target = self._get_target()
        if target is None:
            return {}
        res = getattr(target, "query", None)
        if res is not None:
            if is_string_mapping(res):
                return {k: str(v) for k, v in res.items()}
            if hasattr(res, "items"):
                return {str(k): str(v) for k, v in res.items()}
            if hasattr(res, "_pairs"):
                pairs = getattr(res, "_pairs", [])
                return {str(k): str(v) for k, v in pairs}
            try:
                return dict(res)
            except Exception:
                pass
        res_params = getattr(target, "query_params", None)
        if res_params is not None:
            if is_string_mapping(res_params):
                return {k: str(v) for k, v in res_params.items()}
            if hasattr(res_params, "items"):
                return {str(k): str(v) for k, v in res_params.items()}
            try:
                return dict(res_params)
            except Exception:
                pass
        return {}

    @property
    def query_params(self) -> dict[str, str]:
        """获取兼容的查询参数字典。"""
        return self.query

    @property
    def headers(self) -> dict[str, str]:
        """获取请求标头字典。"""
        target = self._get_target()
        if target is None:
            return {}
        res = getattr(target, "headers", None)
        if res is not None:
            if is_string_mapping(res):
                return {k: str(v) for k, v in res.items()}
            if hasattr(res, "items"):
                return {str(k): str(v) for k, v in res.items()}
            try:
                return dict(res)
            except Exception:
                pass
        return {}

    async def files(self) -> dict[str, object]:
        """读取宿主异步上传文件，同时兼容旧版文件映射。

        Returns:
            表单字段名与宿主文件对象；读取错误由上传接口处理。
        """
        target = self._get_target()
        if target is None:
            return {}
        res = getattr(target, "files", None)
        if callable(res):
            res = res()
        if inspect.isawaitable(res):
            res = await res
        if res is not None:
            if is_string_mapping(res):
                return dict(res)
            if isinstance(res, UploadedFileMapping):
                return dict(res.items())
        return {}

    async def json(self) -> dict[str, object]:
        """异步读取 JSON 请求体。"""
        target = self._get_target()
        if target is None:
            return {}
        fn = getattr(target, "json", None)
        if callable(fn):
            import inspect

            try:
                res = fn()
                if inspect.isawaitable(res):
                    res = await res
                if is_string_mapping(res):
                    return dict(res)
            except Exception:
                pass
        body_attr = getattr(target, "body", None) or getattr(target, "_body", None)
        if body_attr is not None:
            try:
                import inspect
                import json

                if callable(body_attr):
                    b = body_attr()
                    if inspect.isawaitable(b):
                        b = await b
                else:
                    b = body_attr
                if isinstance(b, bytes):
                    b = b.decode("utf-8", errors="replace")
                if isinstance(b, str) and b.strip():
                    parsed = json.loads(b)
                    if is_string_mapping(parsed):
                        return parsed
            except Exception:
                pass
        return {}

    def __getattr__(self, name: str) -> object:
        """拦截并代理请求对象的未知属性访问。

        Args:
            name: 属性名。

        Returns:
            底层请求对象对应的属性值。

        Raises:
            AttributeError: 当属性名以私有前缀开头或底层目标不存在时抛出。
        """
        if name.startswith("_"):
            raise AttributeError(name)
        target = self._get_target()
        if target is None:
            raise AttributeError(f"'NoneType' object has no attribute '{name}'")
        return getattr(target, name)

    def __bool__(self) -> bool:
        """判定当前代理是否已绑定有效请求目标。

        Returns:
            若目标存在则为 True，否则为 False。
        """
        return bool(self._get_target())


request: RequestProtocol = _RequestProxy()


def json_response(
    data: object = None,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
    compress: bool = False,
) -> WebApiResponse:
    """构造 JSON HTTP 响应。

    Args:
        data: 响应数据载荷。
        status_code: HTTP 状态码。
        headers: 附加 HTTP 响应标头字典。
        compress: 对支持 gzip 的客户端压缩较大的文件内容响应。

    Returns:
        AstrBot Web 响应对象或兼容字典结构。
    """
    if compress:
        # 只压缩明确的文件读取响应；不改变其他业务接口或宿主 Bridge 协议。
        import gzip
        import hashlib
        import json

        accepted = False
        for option in request.headers.get("accept-encoding", "").split(","):
            name, *parameters = option.strip().lower().split(";")
            if name != "gzip":
                continue
            quality = 1.0
            for parameter in parameters:
                if parameter.strip().startswith("q="):
                    try:
                        quality = float(parameter.strip()[2:])
                    except ValueError:
                        quality = 0.0
            accepted = 0 < quality <= 1
            break
        if accepted:
            payload = json.dumps(
                data, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            if len(payload) >= 65536:
                try:
                    from fastapi.responses import Response
                except ImportError:
                    pass
                else:
                    response_headers = dict(headers or {})
                    # 浏览器可复用原响应，但每次都校验内容，文件替换后不会读到旧图。
                    etag = '"' + hashlib.sha256(payload).hexdigest() + '"'
                    response_headers["ETag"] = etag
                    response_headers["Cache-Control"] = "private, no-cache"
                    response_headers["Vary"] = ", ".join(
                        filter(None, [response_headers.get("Vary"), "Accept-Encoding"])
                    )
                    if request.headers.get("if-none-match") == etag:
                        return Response(status_code=304, headers=response_headers)
                    response_headers["Content-Encoding"] = "gzip"
                    return Response(
                        content=gzip.compress(payload, compresslevel=1, mtime=0),
                        status_code=status_code,
                        media_type="application/json",
                        headers=response_headers,
                    )
    if _real_json_response is not None and callable(_real_json_response):
        try:
            return _real_json_response(data, status_code=status_code, headers=headers)  # type: ignore[no-any-return, return-value]
        except TypeError:
            return _real_json_response(data)  # type: ignore[no-any-return, return-value]
    return {"status_code": status_code, "data": data}


def error_response(
    message: str = "",
    *,
    status_code: int = 400,
    data: object = None,
    headers: dict[str, str] | None = None,
) -> WebApiResponse:
    """构造 Error HTTP 响应。

    Args:
        message: 错误描述文本。
        status_code: HTTP 错误状态码。
        data: 可选的附加错误载荷。
        headers: 附加 HTTP 响应标头字典。

    Returns:
        AstrBot Web 错误响应对象或兼容字典结构。
    """
    if _real_error_response is not None and callable(_real_error_response):
        try:
            return _real_error_response(  # type: ignore[no-any-return, return-value]
                message, status_code=status_code, data=data, headers=headers
            )
        except TypeError:
            return _real_error_response(message)  # type: ignore[no-any-return, return-value]
    return {"status_code": status_code, "message": message, "data": data}


def stream_response(
    content: object = None,
    *,
    content_type: str = "text/event-stream",
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> WebApiResponse:
    """构造流式 HTTP 响应（如 SSE 事件流）。

    Args:
        content: 异步生成器或流式迭代数据源。
        content_type: MIME 类型，默认为 text/event-stream。
        status_code: HTTP 状态码。
        headers: 附加 HTTP 响应标头字典。

    Returns:
        AstrBot Web 流式响应对象或原始数据源。
    """
    if _real_stream_response is not None and callable(_real_stream_response):
        try:
            return _real_stream_response(  # type: ignore[no-any-return, return-value]
                content,
                content_type=content_type,
                status_code=status_code,
                headers=headers,
            )
        except TypeError:
            return _real_stream_response(content)  # type: ignore[no-any-return, return-value]
    return {"status_code": status_code, "content": content}
