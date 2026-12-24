"""外部绘图插件接入，隔离注册发现、动态 SDK 和响应校验。"""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Literal,
    NotRequired,
    Protocol,
    TypedDict,
    TypeGuard,
    Unpack,
)

from ...shared.type_guards import is_object_awaitable, is_object_list, is_string_mapping
from ...utils.logger import logger
from .character_reference import format_character_prompt

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from astrbot.api.star import Context
    from astrbot.core.star.plugin_service import PluginServiceRegistry


class DrawingCaller(TypedDict):
    """通用生图队列的会话与额度身份。"""

    unified_msg_origin: str
    group_id: str
    sender_id: str | None
    is_admin: bool
    caller_type: Literal["user", "system", "legacy"]


class _ReferenceImage(TypedDict):
    """通用生图服务接收的可序列化参考图。"""

    data_base64: str
    mime_type: str


class _DrawingRequest(DrawingCaller):
    """新服务使用编码参考图，旧接口接收原始字节且要求省略模型参数。"""

    prompt: str
    source: str
    aspect_ratio: str
    reference_image_data: list[_ReferenceImage] | list[tuple[bytes, str]] | None
    model: NotRequired[str]
    resolution: NotRequired[str]


class _DrawingTasks(Protocol):
    """通用生图新旧接口的任务方法，响应在适配器内逐项校验。"""

    async def submit_generation_task(
        self, **kwargs: Unpack[_DrawingRequest]
    ) -> object: ...

    async def wait_generation_result(
        self, task_id: str, *, timeout_seconds: int
    ) -> object: ...

    def cancel_generation_task(
        self, task_id: str, *, unified_msg_origin: str
    ) -> object: ...


def _supports_drawing_tasks(api: object) -> TypeGuard[_DrawingTasks]:
    """检查服务代理动态暴露的方法，避免静态属性查找误判。

    Args:
        api: AstrBot 动态服务句柄或旧版公共接口。

    Returns:
        提交前确认等待、取消和提交方法均可调用。
    """
    # Python 3.12 的运行时协议检查不会触发宿主服务句柄的 __getattr__。
    return all(
        callable(getattr(api, method, None))
        for method in (
            "submit_generation_task",
            "wait_generation_result",
            "cancel_generation_task",
        )
    )


class GeneralModelListError(RuntimeError):
    """只携带本地诊断信息的模型查询异常，避免记录上游响应正文。"""


def _field(response: object, name: str) -> object:
    """读取服务字典或旧版对象的返回字段。

    Args:
        response: 通用生图接口响应。
        name: 字段名称。

    Returns:
        字段值，缺失时为 None。
    """
    if is_string_mapping(response):
        return response.get(name)
    return getattr(response, name, None)


class ExternalDrawingAdapter:
    """将外部绘图插件的成功结果统一为图片字节，允许回退时返回 None。"""

    def __init__(self, context: Context | None) -> None:
        self.context = context

    async def _general_service(self) -> object | None:
        """按需获取通用生图服务，避免插件重载后复用失效句柄。

        Returns:
            宿主提供的动态服务句柄，旧版宿主或服务未注册时返回 None。
        """
        registry: PluginServiceRegistry | None = getattr(self.context, "service", None)
        if registry is None:
            return None
        try:
            return await registry.require(
                "railgun19457/astrbot_plugin_image_generation",
                "image-generation",
                timeout=0,
            )
        except RuntimeError as exc:
            logger.debug(f"[Comic] 通用生图服务不可用: {type(exc).__name__}")
            return None

    async def list_general_models(self) -> list[str]:
        """只读取通用生图公开的模型标识，不查询或修改会话模型。

        Returns:
            按供应商配置顺序去重的模型标识。

        Raises:
            GeneralModelListError: 服务不可用或返回的模型列表格式不正确。
            TimeoutError: 服务未及时响应。
        """
        async with asyncio.timeout(5):
            api = await self._general_service()
            if api is None:
                raise GeneralModelListError("通用生图服务不可用")
            list_models: Callable[[], Awaitable[object]] | None = getattr(
                api, "list_models", None
            )
            if not callable(list_models):
                raise GeneralModelListError("通用生图服务不支持查询模型")
            pending = list_models()
            if not is_object_awaitable(pending):
                raise GeneralModelListError("通用生图查询接口未返回异步任务")
            result = await pending
        models = _field(result, "available_models")
        if not is_object_list(models):
            raise GeneralModelListError("通用生图返回的模型列表格式不正确")
        return list(
            dict.fromkeys(
                item.strip()
                for item in models
                if isinstance(item, str) and item.strip()
            )
        )

    async def generate_general(
        self,
        scene_prompt: str,
        images_data: list[tuple[bytes, str]] | None,
        caller: DrawingCaller,
        *,
        model: str = "",
        aspect_ratio: str = "16:9",
        resolution: str = "",
    ) -> bytes | None:
        """通过「通用生图」插件的公共 API 生成漫画。

        每次绘图重新获取服务句柄，兼容旧版 public_api。失败时由调用方决定是否回退。

        Args:
            scene_prompt: 已生成的漫画场景提示词。
            images_data: 可选的参考图字节及 MIME 类型。
            caller: 触发时记录的身份，取消任务时沿用同一会话。
            model: 本次漫画指定的供应商/模型标识，留空时不传给通用生图。
            aspect_ratio: 期望输出宽高比，默认 16:9。
            resolution: 期望输出分辨率（如 1K/1.5K/2K/4K），留空或 auto 时不传该参数。

        Returns:
            生成图片的二进制数据；可回退的失败返回 None。

        Raises:
            asyncio.CancelledError: 本地任务被取消。
            RuntimeError: 任务中断或被策略拒绝，禁止重复出图。
        """
        if self.context is None:
            logger.debug("[Comic] 未注入插件 Context，跳过通用生图后端。")
            return None
        api = await self._general_service()

        # 仅在获取不到服务时查找旧版接口，避免服务已接单后重复提交。
        references: list[_ReferenceImage] | list[tuple[bytes, str]] | None
        if api is None:
            if model:
                logger.warning(
                    f"[Comic] 无法指定漫画模型 {model}，请启用通用生图 v2.2.0 及以上版本或清空漫画专用生图模型。"
                )
                return None
            try:
                meta = self.context.get_registered_star(
                    "astrbot_plugin_image_generation"
                )
            except Exception as exc:
                logger.debug(f"[Comic] 获取通用生图插件注册信息失败: {exc}")
                return None
            image_plugin = meta.star_cls if meta and meta.activated else None
            api = getattr(image_plugin, "public_api", None)
            if api is None:
                logger.warning(
                    "[Comic] 通用生图服务与旧版接口均不可用，请检查插件是否已启用。"
                )
                return None
            references = images_data
        else:
            references = [
                {
                    "data_base64": base64.b64encode(data).decode("ascii"),
                    "mime_type": mime,
                }
                for data, mime in images_data or []
            ] or None

        worker = asyncio.current_task()
        if worker and worker.cancelling():
            raise asyncio.CancelledError
        try:
            if not _supports_drawing_tasks(api):
                logger.warning("[Comic] 通用生图缺少提交、等待或取消任务的接口。")
                return None
            effective_ratio = aspect_ratio.strip() or "16:9"
            request: _DrawingRequest = {
                **caller,
                "prompt": format_character_prompt(scene_prompt, len(images_data or [])),
                "source": "群分析插件",
                "aspect_ratio": effective_ratio,
                "reference_image_data": references,
            }
            if model:
                request["model"] = model
            effective_resolution = resolution.strip()
            if effective_resolution and effective_resolution != "auto":
                request["resolution"] = effective_resolution
            submission = api.submit_generation_task(**request)
            if not is_object_awaitable(submission):
                raise TypeError("通用生图提交接口未返回异步任务")
            result = await submission
        except Exception as exc:
            logger.error(f"[Comic] 通用生图提交失败: {exc}")
            return None

        if _field(result, "ok") is True:
            task_id = _field(result, "task_id")
            if not isinstance(task_id, str) or not task_id.strip():
                raise RuntimeError("通用生图接单后未返回任务 ID，停止重复出图")
            try:
                if worker and worker.cancelling():
                    raise asyncio.CancelledError
                async with asyncio.timeout(600) as deadline:
                    pending = api.wait_generation_result(task_id, timeout_seconds=600)
                    if not is_object_awaitable(pending):
                        raise TypeError("通用生图等待接口未返回异步任务")
                    result = await pending
                if worker and worker.cancelling():
                    raise asyncio.CancelledError
                if deadline.expired() or _field(result, "code") == "timeout":
                    raise TimeoutError
            except (asyncio.CancelledError, Exception) as exc:
                try:
                    async with asyncio.timeout(5):
                        ack = api.cancel_generation_task(
                            task_id, unified_msg_origin=caller["unified_msg_origin"]
                        )
                        if is_object_awaitable(ack):
                            ack = await ack
                        if _field(ack, "ok") is not True:
                            logger.warning(
                                f"[Comic] 通用生图未接受取消请求 {task_id}: {_field(ack, 'message')}"
                            )
                except Exception as cancel_error:
                    logger.warning(
                        f"[Comic] 通用生图取消任务 {task_id} 异常: {cancel_error}"
                    )
                if isinstance(exc, asyncio.CancelledError):
                    raise
                reason = "超时" if isinstance(exc, TimeoutError) else "异常"
                raise RuntimeError(
                    f"等待通用生图任务 {task_id} {reason}，已尝试取消"
                ) from exc

        if _field(result, "ok") is not True:
            code = _field(result, "code")
            message = _field(result, "message") or _field(result, "error")
            if code in ("rate_limited", "prompt_blocked", "rejected", "cancelled"):
                raise RuntimeError(f"通用生图任务中止 [{code}]: {message}")
            if code == "model_not_found" and model:
                logger.warning(
                    f"[Comic] 通用生图找不到漫画专用模型 {model}，请检查供应商和模型名称。"
                )
                return None
            hint = (
                "（请在通用生图插件中配置 API Key）"
                if code == "api_key_missing"
                else ""
            )
            logger.warning(f"[Comic] 通用生图后端失败 [{code}]: {message}{hint}")
            return None

        paths = _field(result, "paths")
        if (
            not is_object_list(paths)
            or not paths
            or not isinstance(paths[0], (str, Path))
        ):
            logger.warning(
                "[Comic] 通用生图后端未返回图片路径（可能参考图被忽略或结果为空，请检查通用生图插件配置与参考图大小限制）。"
            )
            return None
        try:
            return Path(paths[0]).read_bytes()
        except (OSError, ValueError) as exc:
            logger.warning(f"[Comic] 读取通用生图后端结果失败: {exc}")
            return None

    async def generate_big_banana(
        self,
        scene_prompt: str,
        images_data: list[tuple[bytes, str]] | None,
    ) -> bytes | None:
        """通过「大香蕉」插件的绘图管线生成漫画。

        大香蕉支持 Gemini、SiliconFlow、OpenAI 等多家提供商。

        Args:
            scene_prompt: 已生成的漫画场景提示词。
            images_data: 可选的参考图字节及 MIME 类型。

        Returns:
            生成图片的二进制数据；失败时返回 None。
        """
        if self.context is None:
            logger.debug("[Comic] 未注入插件 Context，跳过「大香蕉」后端。")
            return None
        try:
            meta = self.context.get_registered_star("astrbot_plugin_big_banana")
        except Exception as exc:
            logger.debug(f"[Comic] 获取「大香蕉」插件注册信息失败: {exc}")
            return None
        plugin = meta.star_cls if meta and meta.activated else None
        if plugin is None:
            logger.warning("[Comic] 未检测到已激活的「大香蕉」插件，回退内置绘图后端。")
            return None

        drawing_pipeline = getattr(plugin, "drawing_pipeline", None)
        if drawing_pipeline is None:
            logger.warning("[Comic] 「大香蕉」插件未初始化绘图管线，回退内置绘图后端。")
            return None

        ImageResource = self._import_big_banana_image_resource(plugin)
        from_bytes = getattr(ImageResource, "from_bytes", None)
        if not callable(from_bytes):
            logger.warning("[Comic] 无法导入「大香蕉」图片资源类型，回退内置绘图后端。")
            return None

        image_list: list[object] | None = None
        if images_data:
            image_list = []
            for img_bytes, _mime in images_data:
                resource: object = from_bytes(img_bytes)
                if resource:
                    image_list.append(resource)
            if not image_list:
                logger.warning(
                    "[Comic] 参考图无法解析为「大香蕉」图片资源，将不带参考图生成。"
                )

        params: dict[str, object] = {
            "prompt": format_character_prompt(scene_prompt, len(image_list or [])),
            "capability": "image_generation",
            "sub_brain": False,
            "url": False,
            "aspect_ratio": "16:9",
            "image_size": "1K",
        }

        try:
            logger.info("[Comic] 通过「大香蕉」插件绘图管线生成漫画...")
            result = await drawing_pipeline.run(params, image_list)
        except Exception as exc:
            logger.error(f"[Comic] 「大香蕉」绘图管线调用异常: {exc}")
            return None

        if getattr(result, "error_message", None):
            logger.warning(f"[Comic] 「大香蕉」生成失败: {result.error_message}")
            return None

        images: object = getattr(result, "images", None)
        if not is_object_list(images):
            images = []
        if not images:
            logger.warning("[Comic] 「大香蕉」未返回图片。")
            return None
        try:
            image_bytes: object = getattr(images[0], "bytes", None)
        except Exception as exc:
            logger.warning(f"[Comic] 读取「大香蕉」生成结果失败: {exc}")
            return None
        if not isinstance(image_bytes, bytes) or not image_bytes:
            logger.warning("[Comic] 「大香蕉」返回的图片为空。")
            return None
        return image_bytes

    @staticmethod
    def _import_big_banana_image_resource(plugin: object) -> object | None:
        """导入「大香蕉」插件的 ImageResource 类型。

        AstrBot 以 ``data.plugins.<插件名>.main`` 形式加载插件，模块名并非
        ``astrbot_plugin_big_banana``，因此先从插件类的模块路径推导包名导入；
        推导失败时回退直接导入，兼容 pip 安装或测试环境注入的场景。

        Args:
            plugin: 已激活的大香蕉插件实例。

        Returns:
            ImageResource 类型；无法导入时返回 None。
        """
        import importlib

        module_name = getattr(type(plugin), "__module__", "") or ""
        candidate_modules: list[str] = []
        if module_name and "." in module_name:
            candidate_modules.append(module_name.rsplit(".", 1)[0] + ".core.schemas")
        candidate_modules.append("astrbot_plugin_big_banana.core.schemas")

        for module_path in candidate_modules:
            try:
                schemas_module = importlib.import_module(module_path)
            except Exception:
                continue
            image_resource = getattr(schemas_module, "ImageResource", None)
            if image_resource is not None:
                return image_resource
        return None
