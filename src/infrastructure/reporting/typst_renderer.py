"""与 AstrBot/custom 并列的独立 Typst 渲染入口。"""

from __future__ import annotations

import asyncio
import json
import shutil
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import aiohttp
from PIL import Image

from ...shared.constants import IMAGE_RENDER_TOTAL_TIMEOUT_SECONDS
from ...shared.trace_context import TraceContext
from ...utils.logger import logger
from .render_trace import publish_typst_memory
from .render_trace import render_span as _span
from .template_asset_catalog import THEME_DECORATION_OPACITIES, THEME_DECORATIONS
from .template_installer import is_path_within, validate_template_name
from .template_resources import TemplateResourceStore
from .typst_contracts import TypstIdentityOptions
from .typst_data import TypstDataPreparer
from .typst_process import TypstWorkerError, TypstWorkerTimeoutError, run_typst_worker
from .typst_resources import TypstAssets
from .typst_worker import CUSTOM_TEMPLATE_MARKER, REPORT_PPI, REPORT_WIDTH

if TYPE_CHECKING:
    from ...domain.value_objects import AnalysisResultPayload
    from ..config.config_manager import ConfigManager
    from ..config.rendering_config import RenderingStrategyOptions
    from .avatar_service import AvatarService
    from .typst_contracts import TypstReportData


REPORT_TEMPLATES = Path(__file__).parent / "templates"


async def render_typst_probe(
    data_dir: Path, options: RenderingStrategyOptions
) -> bytes:
    """使用同一独立编译进程测试受管理字体和 PNG 输出。

    Args:
        data_dir: 插件数据根目录。
        options: 当前未保存的 Typst 方案。

    Returns:
        固定测试图片，不读取群聊、不调用模型也不发送消息。
    """
    jobs = data_dir / "typst" / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="probe-", dir=jobs) as directory:
        job_dir = Path(directory)
        (job_dir / "main.typ").write_text(
            f"""#let u = {72 / REPORT_PPI}pt
#set page(width:{REPORT_WIDTH}*u,height:180*u,margin:28*u,fill:rgb("f0fafa"))
#set text(font:"Noto Sans SC",size:18*u,fill:rgb("2c3e50"))
#text(weight:"bold",fill:rgb("2a9d95"))[Typst 独立排版测试]
#v(12*u)
中文、English、日本語 · 0123456789
#v(8*u)
受管理字体 → 原生 PNG
#metadata((height:180*u/1pt))<report-size>
""",
            encoding="utf-8",
        )
        async with asyncio.timeout(IMAGE_RENDER_TOTAL_TIMEOUT_SECONDS):
            await run_typst_worker(
                job_dir,
                data_dir / "typst" / "fonts",
                options.get("timeout", 30000) / 1000,
                options.get("raster_ppi", 144),
            )
        return await asyncio.to_thread((job_dir / "report.png").read_bytes)


class TypstReportRenderer:
    """独立报告适配器，分离任务输入、编译恢复与输出编码。

    Args:
        config: 插件配置，布局尺寸不从配置读取。
        data_dir: 插件受管理数据目录。
        avatars: 平台隔离的头像服务。
        profile_manifest: 人格装饰清单。
    """

    def __init__(
        self,
        config: ConfigManager,
        data_dir: Path,
        avatars: AvatarService,
        profile_manifest: dict[str, dict[str, dict[str, object]]],
    ) -> None:
        self.config = config
        self.data_dir = data_dir
        self.avatars = avatars
        self.profile_manifest = profile_manifest

    def _resolve_template(self, theme: str) -> Path:
        """解析真实模板入口，内置目录优先并拒绝自定义符号链接。

        Args:
            theme: 已校验的主题名。

        Returns:
            内置或用户安装的 report.typ 路径。

        Raises:
            ValueError: 模板不存在、不支持 Typst 或目录包含符号链接。
        """
        directory = REPORT_TEMPLATES / theme
        if not directory.is_dir():
            custom = self.config.get_custom_report_template_dir(theme)
            if (
                not custom
                or custom.is_symlink()
                or not is_path_within(custom, custom.parent)
            ):
                raise ValueError(
                    f"未找到 Typst 主题「{theme}」，请重新安装或选择其他模板"
                )
            if any(path.is_symlink() for path in custom.rglob("*")):
                raise ValueError("Typst 自定义模板包含符号链接，请重新上传独立文件")
            directory = custom
        template = directory / "report.typ"
        if not template.is_file():
            raise ValueError(
                f"主题「{theme}」没有 Typst 模板，请选择支持 Typst 的主题或切换渲染方案"
            )
        return template

    async def render(
        self,
        result: AnalysisResultPayload,
        theme: str,
        options: RenderingStrategyOptions,
        identity: TypstIdentityOptions | None = None,
        *,
        allow_recovery: bool = True,
    ) -> bytes:
        """按阶段分别限时准备、编译、恢复并导出静态报告。

        Args:
            result: 完整领域分析结果。
            theme: 内置或已安装的主题名。
            options: 本轮输出和网络方案，不含动态版心参数。
            identity: 身份展示与平台回调，均不进入模板代码。
            allow_recovery: 样张预览可拒绝用基础排版冒充选定主题。

        Returns:
            PNG 或 JPEG 字节。

        Raises:
            ValueError: 缺少主题入口或受管理字体。
            RuntimeError: 主题和基础恢复均编译失败。
            TimeoutError: 准备或编译超过本轮预算。
        """
        async with _span("TYPST_VALIDATE", {"template": theme, "width": REPORT_WIDTH}):
            template = self._resolve_template(validate_template_name(theme))
            font_dir = self.data_dir / "typst/fonts"
            if not font_dir.is_dir() or not any(
                p.suffix.lower() in (".ttf", ".otf", ".ttc") for p in font_dir.iterdir()
            ):
                raise ValueError(
                    "请先在 WebUI 下载 Typst 字体，字体保存在插件数据目录 typst/fonts"
                )
        jobs = self.data_dir / "typst/jobs"
        jobs.mkdir(parents=True, exist_ok=True)
        overall = asyncio.timeout(IMAGE_RENDER_TOTAL_TIMEOUT_SECONDS)
        try:
            async with overall:
                with TemporaryDirectory(prefix="report-", dir=jobs) as directory:
                    job = Path(directory)
                    await self._prepare(
                        result,
                        template,
                        job,
                        options,
                        identity or TypstIdentityOptions(),
                        asyncio.get_running_loop().time() + 15,
                    )
                    await self._compile(
                        job,
                        options.get("timeout", 30000) / 1000,
                        template.parent.name,
                        options.get("raster_ppi", 144),
                        allow_recovery=allow_recovery,
                    )
                    async with _span(
                        "TYPST_ENCODE", {"format": options.get("type", "png")}
                    ) as span:
                        if options.get("type", "png") == "jpeg":
                            image = await asyncio.to_thread(
                                _encode_jpeg,
                                job / "report.png",
                                options.get("quality", 90),
                            )
                        else:
                            image = await asyncio.to_thread(
                                (job / "report.png").read_bytes
                            )
                        if span:
                            span["payload"]["image_bytes"] = len(image)
                    return image
        except TimeoutError as error:
            if overall.expired():
                raise TimeoutError(
                    "Typst 图片生成达到整体等待上限，已停止并回收编译进程"
                ) from error
            raise

    async def _prepare(
        self,
        result: AnalysisResultPayload,
        template: Path,
        job: Path,
        options: RenderingStrategyOptions,
        identity: TypstIdentityOptions,
        deadline: float,
    ) -> None:
        """组装隔离任务输入：结构化数据、资源和主模板。

        Args:
            result: 原始领域分析结果。
            template: 已解析的真实入口。
            job: 本次专用编译目录。
            options: 已固定的资源方案。
            identity: 平台身份与匿名选项。
            deadline: 可选网络资源共用的截止时间，过期后继续保留正文和本地资源。
        """
        theme = template.parent.name
        resources = options.get("resource_urls")
        cdn = (
            resources["cdn_base_url"]
            if resources
            else self.config.get_t2i_cdn_base_url()
        )
        base = self.config.get_template_assets_base_url(
            options.get("resource_environment"), cdn_base_url=cdn
        )
        network_deadline = deadline
        store = TemplateResourceStore(
            self.data_dir, base, network_deadline=network_deadline
        )
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=15), trust_env=True
        ) as session:
            assets = TypstAssets(self.data_dir, job, session, resource_store=store)
            preparer = TypstDataPreparer(
                self.config, self.avatars, assets, result, identity
            )
            async with _span("TYPST_DATA") as span:
                data = await preparer.prepare(self.profile_manifest, cdn, theme)
                if span:
                    span["payload"].update(
                        topics=len(data["topics"]),
                        portraits=len(data["portraits"]),
                        quotes=len(data["quotes"]),
                    )
                    if assets.network_budget_exhausted:
                        span["payload"]["warning"] = (
                            "头像或昵称查询超时，保留正文继续生成"
                        )
            await self._prepare_resources(template, job, data, assets, store)

    async def _prepare_resources(
        self,
        template: Path,
        job: Path,
        data: TypstReportData,
        assets: TypstAssets,
        store: TemplateResourceStore,
    ) -> None:
        """本地化主题资源并写入隔离编译输入，缺图按现有占位规则继续。

        Args:
            template: 已解析的主题入口。
            job: 本轮隔离目录。
            data: 已净化的结构化报告内容。
            assets: 本轮图片缓存与解码器。
            store: 固定素材清单的本地优先存储。
        """
        theme = template.parent.name
        builtin = template.parent.parent == REPORT_TEMPLATES
        base = store.base_url
        async with _span("TYPST_RESOURCES", {"template": theme}) as span:
            opacities = THEME_DECORATION_OPACITIES.get(theme, {})
            data["decorations"] = await asyncio.gather(
                *(
                    assets.localize(f"{base}/{name}", opacity=opacities.get(index, 1.0))
                    for index, name in enumerate(THEME_DECORATIONS.get(theme, ()))
                )
            )
            shutil.copyfile(REPORT_TEMPLATES / "common.typ", job / "common.typ")
            if builtin:
                for resource in template.parent.iterdir():
                    if resource.suffix in (".svg", ".typ") and resource != template:
                        shutil.copyfile(resource, job / resource.name)
                await store.stage_vectors(theme, job)
            else:
                # 保留相对导入，上传包不能覆盖运行时生成的数据和入口。
                shutil.copytree(template.parent, job, dirs_exist_ok=True)
                (job / CUSTOM_TEMPLATE_MARKER).touch()
            if builtin and theme == "HatsuneMiku":
                # 新子集优先；已有完整版继续可用，不主动删除用户字体。
                fonts = self.data_dir / "typst/fonts"
                data["miku_title_font"] = (
                    "Miku AllSeto Title"
                    if (fonts / "cjkFonts-AllSeto-Title-v1.11.ttf").is_file()
                    else "cjkFonts"
                    if (fonts / "cjkFonts_allseto_v1.11.ttf").is_file()
                    else None
                )
            shutil.copyfile(template, job / "main.typ")
            (job / "data.json").write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
            if span:
                span["payload"].update(
                    local_resources=store.local_hits,
                    downloaded_resources=store.downloads,
                    missing_resources=len(store.failed),
                    missing_images=len(assets.failed),
                    image_cache_hits=assets.cache_hits,
                    network_budget_exhausted=assets.network_budget_exhausted
                    or store.network_budget_exhausted,
                )
                if store.failed or assets.failed:
                    span["payload"]["warning"] = (
                        "部分图片或图标缺失，已使用占位；可在配置中心下载主题素材或切换 CDN"
                    )
            if (
                builtin
                and theme == "HatsuneMiku"
                and data["language"] in ("zh-Hans", "zh-Hant")
            ):
                title_font = data.get("miku_title_font")
                if span:
                    span["payload"]["title_font"] = (
                        title_font
                        if title_font
                        else "Noto Sans TC"
                        if data["font_language"] == "zh-Hant"
                        else "Noto Sans SC"
                    )
                if not title_font:
                    warning = "初音标题字体尚未下载，中文标题暂用 Noto；可在 WebUI 补齐 Miku 模板字体"
                    if span:
                        previous = span["payload"].get("warning")
                        span["payload"]["warning"] = (
                            f"{previous}；{warning}" if previous else warning
                        )
                    trace = TraceContext.current()
                    if trace:
                        trace.metadata["has_warnings"] = True
        if assets.network_budget_exhausted or store.network_budget_exhausted:
            logger.warning(
                "Typst 部分可选网络资源超时，保留正文并继续排版；可检查网络或在 WebUI 补齐主题素材"
            )
            trace = TraceContext.current()
            if trace:
                trace.metadata["has_warnings"] = True
                trace.metadata["typst_network_budget_exhausted"] = True

    async def _compile(
        self,
        job: Path,
        timeout_seconds: float,
        theme: str,
        raster_ppi: int,
        *,
        allow_recovery: bool = True,
    ) -> None:
        """主题与基础恢复分别使用同一个编译时限。

        Args:
            job: 本次隔离编译目录。
            timeout_seconds: 主题编译的独立时限，不含输入准备、排队和恢复。
            theme: 本轮主题，用于诊断记录。
            raster_ppi: 原方案请求的导出密度。
            allow_recovery: 是否允许降级为基础排版。

        Raises:
            RuntimeError: 主题和基础排版均编译失败。
            TimeoutError: 恢复预算仍不足以完成图片。
        """
        theme_budget = max(0.0, timeout_seconds)
        compile_span = None
        try:
            async with _span(
                "TYPST_COMPILE",
                {
                    "template": theme,
                    "width": REPORT_WIDTH,
                    "requested_raster_ppi": raster_ppi,
                    "compile_budget_ms": round(theme_budget * 1000, 2),
                },
            ) as compile_span:
                metrics = await run_typst_worker(
                    job, self.data_dir / "typst/fonts", theme_budget, raster_ppi
                )
                if compile_span and metrics:
                    compile_span["payload"].update(metrics)
        except (RuntimeError, TimeoutError) as error:
            if (
                compile_span
                and isinstance(error, (TypstWorkerError, TypstWorkerTimeoutError))
                and error.metrics
            ):
                compile_span["payload"].update(error.metrics)
            if not allow_recovery:
                raise
            reason = str(error).strip() or (
                f"主题编译超过 {theme_budget:.2f} 秒预算（请求 {raster_ppi} PPI）"
                if isinstance(error, TimeoutError)
                else type(error).__name__
            )
            logger.warning(
                f"Typst 主题 {theme} 渲染失败，改用 {REPORT_PPI} PPI 基础排版：{reason}"
            )
            trace = TraceContext.current()
            if trace:
                trace.metadata["typst_recovery"] = {
                    "theme": theme,
                    "reason": reason[:1800],
                    "mode": "basic",
                }
                trace.metadata["has_warnings"] = True
            await self._recover(job, reason, raster_ppi, theme_budget)
            if compile_span:
                compile_span["status"] = "warning"
                compile_span["payload"].pop("error", None)
                compile_span["payload"]["failure_reason"] = reason
                compile_span["payload"]["warning"] = (
                    "主题编译失败，基础排版已恢复完整报告"
                )
        finally:
            # 主题错误的部分测量值在阶段退出后才补入；再次汇总仍取最大值。
            publish_typst_memory(compile_span)

    async def _recover(
        self, job: Path, reason: str, original_ppi: int, timeout_seconds: float
    ) -> None:
        """使用标准密度恢复图片，不再承担原主题和高密度的开销。

        Args:
            job: 保留原始报告数据的隔离目录。
            reason: 主编译的可读失败原因。
            original_ppi: 原方案密度，仅用于解释恢复行为。
            timeout_seconds: 与主题相同的单次编译上限。

        Raises:
            RuntimeError: 基础排版自身编译失败。
            TimeoutError: 恢复编译仍超时，异常包含两次失败原因。
        """
        budget = timeout_seconds
        async with _span(
            "TYPST_RECOVERY",
            {
                "mode": "basic",
                "reason": reason,
                "requested_raster_ppi": REPORT_PPI,
                "original_raster_ppi": original_ppi,
                "compile_budget_ms": round(budget * 1000, 2),
            },
        ) as recovery_span:
            # 恢复入口不导入主题、组件或图片，原始结构化文字保持完整。
            shutil.copyfile(REPORT_TEMPLATES / "recovery.typ", job / "main.typ")
            (job / "report.png").unlink(missing_ok=True)
            (job / CUSTOM_TEMPLATE_MARKER).unlink(missing_ok=True)
            try:
                metrics = await run_typst_worker(
                    job, self.data_dir / "typst/fonts", budget, REPORT_PPI
                )
                if recovery_span and metrics:
                    recovery_span["payload"].update(metrics)
            except (RuntimeError, TimeoutError) as error:
                if (
                    recovery_span
                    and isinstance(error, (TypstWorkerError, TypstWorkerTimeoutError))
                    and error.metrics
                ):
                    recovery_span["payload"].update(error.metrics)
                detail = str(error).strip() or type(error).__name__
                message = (
                    f"Typst 主题失败：{reason}；基础排版（{REPORT_PPI} PPI，编译时限 {budget:.2f} 秒）"
                    f"也未完成：{detail}。可降低导出 PPI 或适当增加本方案编译超时。"
                )
                if isinstance(error, TimeoutError):
                    raise TimeoutError(message) from error
                raise RuntimeError(message) from error


def _encode_jpeg(payload: bytes | Path, quality: int) -> bytes:
    """在工作线程中将编译结果转为 JPEG，避免压缩阻塞事件循环。

    Args:
        payload: 已校验的 PNG。
        quality: JPEG 质量。

    Returns:
        JPEG 文件字节。
    """
    with Image.open(
        BytesIO(payload) if isinstance(payload, bytes) else payload
    ) as image:
        output = BytesIO()
        image.convert("RGB").save(output, format="JPEG", quality=quality)
        return output.getvalue()
