"""群分析自定义模块的配置与样例试跑。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import TYPE_CHECKING

from ....domain.value_objects.extension_module import (
    ExtensionModuleRunError,
    parse_extension_results,
    parse_presentation,
)
from ....shared.type_guards import is_string_mapping
from ....utils.logger import logger
from ...reporting.module_layout import MODULE_THEMES, TOPIC_MODULE_THEMES
from ...reporting.module_preview import render_module_preview
from ..web_compat import WebApiResponse, error_response, json_response, request

if TYPE_CHECKING:
    from ....application.services.analysis_application_service import (
        AnalysisApplicationService,
    )
    from ...reporting.generators import ReportGenerator


def _revision(modules: object) -> str:
    """根据模块内容生成版本，拦截多个页面之间的覆盖。"""
    data = json.dumps(modules, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class AnalysisModuleRoutes:
    """让管理员读取、编辑和试跑数据型扩展模块。"""

    def __init__(
        self,
        analysis_service: AnalysisApplicationService | None,
        generator: ReportGenerator | None = None,
    ) -> None:
        self._service = analysis_service
        self._generator = generator
        self._preview_lock = asyncio.Lock()
        self._render_lock = asyncio.Lock()

    async def api_catalog(self) -> WebApiResponse:
        """返回平台支持的主题和跨格式位置，不承诺所有主题功能相同。"""
        return json_response(
            {
                "status": "ok",
                "data": {
                    "themes": [
                        {
                            "id": key,
                            "label": title,
                            "after_topics": key in TOPIC_MODULE_THEMES,
                        }
                        for key, title in MODULE_THEMES.items()
                    ]
                },
            }
        )

    async def api_render(self) -> WebApiResponse:
        """只重绘已完成的样例，不读取群数据、不调用模型、不保存报告。"""
        if self._generator is None:
            return error_response("报告服务尚未启动", status_code=503)
        try:
            body: object = await request.json()
        except ValueError:
            return error_response("请求不是有效的 JSON", status_code=400)
        if not is_string_mapping(body):
            return error_response("报告预览请求必须是对象", status_code=400)
        theme = body.get("theme")
        if not isinstance(theme, str) or theme not in MODULE_THEMES:
            return error_response("请选择支持预览的内置主题", status_code=400)
        results = parse_extension_results([body.get("result")])
        if len(results) != 1:
            return error_response("请先试跑得到有效的样例结果", status_code=400)
        try:
            results[0]["presentation"] = parse_presentation(body.get("presentation"))
        except ValueError as error:
            return error_response(str(error), status_code=400)
        if self._render_lock.locked():
            return error_response("已有样张正在渲染，请稍后再试", status_code=409)
        async with self._render_lock:
            try:
                preview = await render_module_preview(
                    self._generator, results[0], theme
                )
            except (ValueError, RuntimeError, OSError, TimeoutError) as error:
                logger.warning(f"自定义模块报告预览失败：{type(error).__name__}")
                return error_response(
                    "本主题暂不能生成样张，请重试或切换主题", status_code=502
                )
        return json_response(
            {"status": "ok", "data": preview}, headers={"Cache-Control": "no-store"}
        )

    async def api_list(self) -> WebApiResponse:
        """读取带版本标识的模块列表。"""
        if self._service is None:
            return error_response("分析服务尚未启动", status_code=503)
        try:
            modules = self._service.list_extension_modules()
            return json_response(
                {
                    "status": "ok",
                    "data": {"modules": modules, "revision": _revision(modules)},
                },
                headers={"Cache-Control": "no-store"},
            )
        except (OSError, ValueError) as exc:
            logger.warning(f"读取自定义分析模块失败：{type(exc).__name__}")
            return error_response("无法读取自定义模块，请查看插件日志", status_code=500)

    async def api_save(self) -> WebApiResponse:
        """在版本一致时同步替换模块列表，不修改其他插件配置。"""
        if self._service is None:
            return error_response("分析服务尚未启动", status_code=503)
        try:
            body: object = await request.json()
        except ValueError:
            return error_response("请求不是有效的 JSON", status_code=400)
        if not is_string_mapping(body):
            return error_response("保存请求必须是对象", status_code=400)
        revision = body.get("revision")
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{64}", revision):
            return error_response("模块版本无效，请刷新后再保存", status_code=400)
        try:
            current = self._service.list_extension_modules()
        except (OSError, ValueError) as exc:
            logger.warning(f"读取自定义分析模块失败：{type(exc).__name__}")
            return error_response("无法读取自定义模块，请查看插件日志", status_code=500)
        if _revision(current) != revision:
            return error_response("模块已在其他页面修改，请刷新后重试", status_code=409)
        # 同一插件进程内，版本比较至持久化之间不让出事件循环。
        try:
            modules = self._service.save_extension_modules(body.get("modules"))
        except ValueError as exc:
            return error_response(str(exc), status_code=400)
        except OSError as exc:
            logger.warning(f"保存自定义分析模块失败：{type(exc).__name__}")
            return error_response("模块没有保存成功，请查看插件日志", status_code=500)
        return json_response(
            {
                "status": "ok",
                "data": {"modules": modules, "revision": _revision(modules)},
            },
            headers={"Cache-Control": "no-store"},
        )

    async def api_preview(self) -> WebApiResponse:
        """只使用明确提交的样例，试跑不会更新配置或生成报告。"""
        if self._service is None:
            return error_response("分析服务尚未启动", status_code=503)
        try:
            body: object = await request.json()
        except ValueError:
            return error_response("请求不是有效的 JSON", status_code=400)
        if not is_string_mapping(body):
            return error_response("试跑请求必须是对象", status_code=400)
        sample = body.get("sample")
        if not isinstance(sample, str) or not sample.strip() or len(sample) > 4000:
            return error_response("请输入 1 至 4000 字的样例聊天", status_code=400)
        if self._preview_lock.locked():
            return error_response("已有试跑正在执行，请稍后重试", status_code=409)
        async with self._preview_lock:
            try:
                result = await self._service.preview_extension_module(
                    body.get("module"), sample
                )
            except ValueError as exc:
                return error_response(str(exc), status_code=400)
            except ExtensionModuleRunError as exc:
                logger.warning(f"自定义分析模块试跑失败：{type(exc).__name__}")
                return error_response(str(exc), status_code=502)
        return json_response(
            {"status": "ok", "data": {"result": result}},
            headers={"Cache-Control": "no-store"},
        )
