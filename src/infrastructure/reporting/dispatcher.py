from __future__ import annotations

import base64
import os
import tempfile
import time
from contextlib import nullcontext
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from ...domain.repositories.platform_adapter_repository import (
    MarkdownImageSupportProtocol,
)
from ...shared.constants import AnalysisStage
from ...shared.trace_context import TraceContext, strip_control_characters
from ...shared.type_guards import is_object_list, is_string_mapping
from ...utils.logger import logger
from .html_renderer import bind_group_html_renderer
from .report_identity import report_identity
from .report_image import save_report_image

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ...domain.repositories.platform_adapter_repository import (
        GroupAlbumSupportProtocol,
        GroupFileSupportProtocol,
    )
    from ...domain.value_objects import AnalysisResultPayload
    from ...domain.value_objects.report_destination import ReportDestination
    from ..config.config_manager import ConfigManager
    from ..messaging.message_sender import MessageSender
    from ..platform.adapters.onebot_adapter import OneBotAdapter
    from .generators import ReportGenerator


class ReportDispatcher:
    """
    报告分发器
    负责协调报告生成、格式选择、消息发送和失败重试
    """

    config_manager: ConfigManager
    report_generator: ReportGenerator | None
    message_sender: MessageSender

    def __init__(
        self,
        config_manager: ConfigManager,
        report_generator: ReportGenerator | None,
        message_sender: MessageSender,
        *,
        resolve_destination: Callable[[str, str | None], ReportDestination | None]
        | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.report_generator = report_generator
        self.message_sender = message_sender
        self._resolve_destination = resolve_destination
        self._html_render_func: Callable[..., Awaitable[str | bytes | None]] | None = (
            None
        )

    def set_html_render(
        self, render_func: Callable[..., Awaitable[str | bytes | None]]
    ):
        """设置 HTML 渲染函数 (运行时注入)"""
        self._html_render_func = render_func

    def _is_qq_official(self, platform_id: str | None) -> bool:
        adapter = self.message_sender.bot_manager.get_adapter(platform_id)
        return bool(adapter and adapter.get_platform_name() == "qq_official")

    # 复用多平台通用 Markdown 结构化排版的平台（如 Telegram、Discord、Satori）：
    # 身份自动降级为昵称文本，排版与结构化报告一致。
    _SHARED_MARKDOWN_PLATFORMS = frozenset({"telegram", "discord", "satori"})

    def _uses_shared_markdown_report(self, platform_id: str | None) -> bool:
        """平台是否复用 QQ 官方的 Markdown 文本排版。"""
        adapter = self.message_sender.bot_manager.get_adapter(platform_id)
        return bool(
            adapter and adapter.get_platform_name() in self._SHARED_MARKDOWN_PLATFORMS
        )

    async def dispatch(
        self,
        group_id: str,
        analysis_result: AnalysisResultPayload,
        platform_id: str | None = None,
    ) -> bool:
        """分发分析报告，并返回至少一种格式是否实际发送成功。"""
        routed = await self.dispatch_configured(group_id, analysis_result, platform_id)
        if routed is not None:
            return routed

        trace_id = TraceContext.get()
        output_formats = self.config_manager.get_output_format()
        if isinstance(output_formats, str):
            output_formats = [output_formats]

        logger.debug(
            f"[{trace_id}] 正在分发群 {group_id} 的报告 (格式: {', '.join(output_formats)})"
        )

        theme = (
            self.config_manager.select_report_template(output_formats)
            if {"image", "html"}.intersection(output_formats)
            else None
        )
        dispatch_map = {
            "image": partial(self._dispatch_image, template_theme=theme),
            "html": partial(self._dispatch_html, template_theme=theme),
            "text": self._dispatch_text,
        }
        sent_any = False
        format_results: dict[str, bool] = {}

        for fmt in output_formats:
            handler = dispatch_map.get(fmt)
            if not handler:
                logger.warning(f"[{trace_id}] 不支持的报告格式: {fmt}")
                continue
            try:
                ok = bool(await handler(group_id, analysis_result, platform_id))
                format_results[fmt] = ok
                sent_any = ok or sent_any
            except Exception as e:
                logger.error(
                    f"[{trace_id}] 群 {group_id} 的 {fmt} 报告发送异常: {e}",
                    exc_info=True,
                )
                format_results[fmt] = False

        if sent_any:
            logger.info(
                f"[{trace_id}] 群 {group_id} 的报告分发完成，至少一种格式发送成功"
            )
        else:
            logger.error(f"[{trace_id}] 群 {group_id} 的报告分发失败，未发送任何报告")
        return sent_any

    async def dispatch_configured(
        self,
        group_id: str,
        analysis_result: AnalysisResultPayload,
        platform_id: str | None,
    ) -> bool | None:
        """投递到配置中的收件地址。None 表示没有配置改址。"""
        if self._resolve_destination is None:
            return None
        try:
            destination = self._resolve_destination(group_id, platform_id)
        except ValueError as exc:
            logger.error("日报投递配置无效，取消发送：%s", exc)
            return False
        if destination is None:
            return None
        if self.report_generator is None:
            logger.error("日报投递失败，报告生成器未初始化")
            return False

        formats = list(
            dict.fromkeys(
                "text" if fmt == "html" else fmt
                for fmt in self.config_manager.get_output_format() or ["image"]
                if fmt in {"image", "text", "html"}
            )
        )
        trace = TraceContext.current()
        payload = {
            "group_id": group_id,
            "platform": platform_id or "",
            "destination": destination.address,
            "formats": formats.copy(),
        }
        sent_any = False
        image_failed = False
        async with (
            trace.span_async(AnalysisStage.DISPATCH_REPORT, payload)
            if trace
            else nullcontext()
        ) as span:
            pending = formats.copy()
            for fmt in pending:
                try:
                    if fmt == "image":
                        sent = await self._dispatch_image(
                            group_id,
                            analysis_result,
                            platform_id,
                            template_theme=self.config_manager.select_report_template(
                                ["image"]
                            ),
                            destination=destination,
                        )
                    else:
                        text = self.report_generator.generate_text_report(
                            analysis_result
                        )
                        sent = bool(
                            text.strip()
                        ) and await self.message_sender.send_report(
                            destination,
                            text=f"📊 群 {group_id} 的每日群聊分析报告\n\n{text}",
                        )
                except Exception:
                    logger.exception(
                        "日报%s投递异常，收件地址 %s", fmt, destination.address
                    )
                    sent = False
                sent_any = sent or sent_any
                if fmt == "image" and not sent:
                    image_failed = True
                    if "text" not in pending:
                        pending.append("text")
                elif fmt == "text" and image_failed:
                    fallback_warning = (
                        "图片报告发送失败，已降级发送文本报告"
                        if sent
                        else "图片报告发送失败，文本报告回退也失败"
                    )
                    logger.warning(
                        "%s（收件地址 %s）", fallback_warning, destination.address
                    )
                    if trace:
                        trace.metadata["has_warnings"] = True
                    if span:
                        span.setdefault("payload", {})["warning"] = fallback_warning
                        span["status"] = "warning"
            if span:
                span.setdefault("payload", {}).update(
                    {"success": sent_any, "formats_attempted": pending}
                )
                if not sent_any:
                    span["status"] = "warning"

        if sent_any:
            logger.info("群 %s 日报已投递到 %s", group_id, destination.address)
        else:
            logger.error("群 %s 日报未能投递到 %s", group_id, destination.address)
        return sent_any

    async def _dispatch_image(
        self,
        group_id: str,
        analysis_result: AnalysisResultPayload,
        platform_id: str | None,
        *,
        template_theme: str | None = None,
        destination: ReportDestination | None = None,
    ) -> bool:
        """为指定群和机器人实例生成并发送图片报告。

        Args:
            group_id: 报告目标群 ID。
            analysis_result: 本次分析的结果快照。
            platform_id: 发起本次分析的机器人实例 ID。
            template_theme: 可选的报告主题覆盖。
            destination: 配置的收件地址，留空时发送到来源群。

        Returns:
            图片或降级文本成功发送时为 True。
        """
        trace_id = TraceContext.get()
        trace_ctx = TraceContext.current()
        if not self.report_generator:
            logger.error(f"[{trace_id}] 报告生成器未初始化，无法生成图片报告。")
            return False

        # 1. 检查渲染函数
        if not self._html_render_func and not any(
            plan["render_service"] in ("custom", "typst")
            for plan in self.config_manager.get_t2i_rendering_strategy_config()
        ):
            if destination is not None:
                return False
            logger.warning(f"[{trace_id}] 未设置 HTML 渲染函数，回退到文本模式。")
            return await self._dispatch_text(group_id, analysis_result, platform_id)

        # 2. 生成图片
        html_render = bind_group_html_renderer(
            self._html_render_func, group_id, platform_id
        )
        image_url = None
        try:
            adapter = (
                self.message_sender.bot_manager.get_adapter(platform_id)
                if platform_id
                else None
            )
            identity = report_identity(adapter, group_id, platform_id)
            trace = TraceContext.current()
            override_theme = (
                str(trace.metadata.get("override_template_name") or "").strip()
                if trace
                else ""
            )
            template_theme = (
                template_theme
                or override_theme
                or self.config_manager.get_report_template()
                or "scrapbook"
            )

            if trace:
                async with trace.span_async(
                    AnalysisStage.RENDER_REPORT,
                    {"format": "image", "template": template_theme},
                ):
                    (
                        image_url,
                        _html_content,
                    ) = await self.report_generator.generate_image_report(
                        analysis_result,
                        group_id,
                        html_render,
                        **identity,
                        template_theme=template_theme,
                    )
            else:
                (
                    image_url,
                    _html_content,
                ) = await self.report_generator.generate_image_report(
                    analysis_result,
                    group_id,
                    html_render,
                    **identity,
                    template_theme=template_theme,
                )
        except Exception as e:
            logger.error(f"[{trace_id}] Failed to generate image report: {e}")
            # image_url and html_content remain None

        # 4. 发送图片
        sent = False
        dest_filename: str | None = None
        if image_url:
            async with (
                trace_ctx.span_async(
                    AnalysisStage.DISPATCH_REPORT,
                    {
                        "platform": platform_id or "auto",
                        "group_id": group_id,
                        "formats": ["image"],
                        "format": "image",
                    },
                )
                if trace_ctx
                else nullcontext()
            ) as dispatch_span:
                try:
                    reports_dir = self.report_generator.data_dir / "reports"
                    reports_dir.mkdir(parents=True, exist_ok=True)
                    eff_trace_id = strip_control_characters(
                        trace_id
                        or (trace_ctx.trace_id if trace_ctx else "")
                        or TraceContext.get()
                        or ""
                    )
                    ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
                    filename = (
                        f"report_{group_id}_{ts_str}_{eff_trace_id}.jpg"
                        if eff_trace_id
                        else f"report_{group_id}_{ts_str}.jpg"
                    )
                    dest = reports_dir / filename
                    dest = save_report_image(image_url, dest)
                    dest_filename = dest.name

                    # 关联到 TraceContext 并在数据库中更新元数据
                    if trace_ctx:
                        rfiles = trace_ctx.metadata.setdefault("report_files", [])
                        if is_object_list(rfiles) and not any(
                            is_string_mapping(rf) and rf.get("filename") == dest.name
                            for rf in rfiles
                        ):
                            rfiles.append(
                                {
                                    "filename": dest.name,
                                    "path": str(dest.resolve()),
                                    "format": "image",
                                    "size_bytes": dest.stat().st_size
                                    if dest.exists()
                                    else 0,
                                    "created_at": time.time(),
                                }
                            )
                        try:
                            await trace_ctx.persist_snapshot_async()
                        except Exception as e:
                            logger.warning(f"保存报告追踪快照失败: {e}")
                except Exception as e:
                    logger.warning(f"[{trace_id}] 保存历史报告副本失败: {e}")

                caption = (
                    TraceContext.make_report_caption()
                    if self.config_manager.get_show_report_caption()
                    else ""
                )
                is_b64 = image_url.startswith("base64://")
                raw_image_kb = 0.0
                base64_payload_kb = 0.0
                bloat_ratio = None
                if is_b64:
                    b64_str = image_url[9:]
                    b64_len = len(b64_str)
                    base64_payload_kb = round(b64_len / 1024, 2)
                    padding = b64_str.count("=", max(0, b64_len - 2))
                    raw_bytes_len = max(0, (b64_len * 3 // 4) - padding)
                    raw_image_kb = round(raw_bytes_len / 1024, 2)
                    bloat_pct = round(
                        ((b64_len - raw_bytes_len) / max(raw_bytes_len, 1)) * 100, 1
                    )
                    bloat_ratio = f"+{bloat_pct}%"
                elif os.path.exists(image_url):
                    raw_image_kb = round(os.path.getsize(image_url) / 1024, 2)

                dispatch_start_ts = time.perf_counter()
                try:
                    if destination is None:
                        sent = await self.message_sender.send_image_smart(
                            group_id, image_url, caption, platform_id
                        )
                    else:
                        sent = await self.message_sender.send_report(
                            destination, text=caption, image_url=image_url
                        )
                except Exception as e:
                    logger.error(f"[{trace_id}] 图片报告发送异常: {e}", exc_info=True)
                dispatch_api_ms = round(
                    (time.perf_counter() - dispatch_start_ts) * 1000, 2
                )

                # 5. 尝试上传到群文件/群相册（静默处理）
                try:
                    if destination is None:
                        await self.try_upload_image(group_id, image_url, platform_id)
                except Exception as e:
                    logger.warning(
                        f"[{trace_id}] 图片报告备份失败，不影响发送状态: {e}"
                    )

                if dispatch_span:
                    dispatch_span.setdefault("payload", {}).update(
                        {
                            "platform": platform_id or "auto",
                            "formats": ["image"],
                            "format": "image",
                            "transmission_mode": "base64" if is_b64 else "file_path",
                            "raw_image_kb": raw_image_kb,
                            "base64_payload_kb": base64_payload_kb,
                            "bloat_ratio": bloat_ratio,
                            "dispatch_api_ms": dispatch_api_ms,
                            "success": bool(sent),
                            "image_sent": bool(sent),
                            "report_file": dest_filename,
                        }
                    )
                    if not sent:
                        dispatch_span["status"] = "warning"
                        dispatch_span["payload"]["warning"] = (
                            "图片报告发送失败，将尝试降级发送文本报告"
                            if destination is None
                            else "图片报告发送失败"
                        )
                        if trace_ctx:
                            trace_ctx.metadata["has_warnings"] = True

        if sent or destination is not None:
            return sent

        # 6. 最终回退：如果图片发送失败（包括生成失败或发送接口报错），直接尝试发送文本报告
        logger.warning(
            f"[{trace_id}] Image dispatch failed, falling back to text report."
        )
        return await self._dispatch_text(group_id, analysis_result, platform_id)

    async def _dispatch_html(
        self,
        group_id: str,
        analysis_result: AnalysisResultPayload,
        platform_id: str | None,
        *,
        template_theme: str | None = None,
    ) -> bool:
        """使用报告所属实例的成员资料导出并发送 HTML。

        Args:
            group_id: 报告目标群 ID。
            analysis_result: 本次分析的结果快照。
            platform_id: 发起本次分析的机器人实例 ID。
            template_theme: 可选的报告主题覆盖。

        Returns:
            HTML 文件、报告链接或降级文本成功发送时为 True。
        """
        trace_id = TraceContext.get()
        trace_ctx = TraceContext.current()
        if not self.report_generator:
            logger.error(f"[{trace_id}] 报告生成器未初始化，无法生成 HTML 报告。")
            return False

        html_path = None
        try:
            adapter = (
                self.message_sender.bot_manager.get_adapter(platform_id)
                if platform_id
                else None
            )
            identity = report_identity(adapter, group_id, platform_id)
            trace = TraceContext.current()
            override_theme = (
                str(trace.metadata.get("override_template_name") or "").strip()
                if trace
                else ""
            )
            template_theme = (
                template_theme
                or override_theme
                or self.config_manager.get_report_template()
                or "scrapbook"
            )

            if trace:
                async with trace.span_async(
                    AnalysisStage.RENDER_REPORT,
                    {"format": "html", "template": template_theme},
                ):
                    (
                        html_path,
                        _json_path,
                    ) = await self.report_generator.generate_html_report(
                        analysis_result,
                        group_id,
                        **identity,
                        template_theme=template_theme,
                        trace_id=trace_id,
                    )
            else:
                (
                    html_path,
                    _json_path,
                ) = await self.report_generator.generate_html_report(
                    analysis_result,
                    group_id,
                    **identity,
                    template_theme=template_theme,
                    trace_id=trace_id,
                )
        except Exception as e:
            logger.error(f"[{trace_id}] Failed to generate HTML report: {e}")

        html_filename: str | None = None
        sent = False
        if html_path:
            async with (
                trace_ctx.span_async(
                    AnalysisStage.DISPATCH_REPORT,
                    {
                        "platform": platform_id or "auto",
                        "group_id": group_id,
                        "formats": ["html"],
                        "format": "html",
                    },
                )
                if trace_ctx
                else nullcontext()
            ) as dispatch_span:
                try:
                    html_file = Path(html_path)
                    html_filename = html_file.name
                    if trace_ctx:
                        rfiles = trace_ctx.metadata.setdefault("report_files", [])
                        if is_object_list(rfiles) and not any(
                            is_string_mapping(rf)
                            and rf.get("filename") == html_file.name
                            for rf in rfiles
                        ):
                            rfiles.append(
                                {
                                    "filename": html_file.name,
                                    "path": str(html_file.resolve()),
                                    "format": "html",
                                    "size_bytes": html_file.stat().st_size
                                    if html_file.exists()
                                    else 0,
                                    "created_at": time.time(),
                                }
                            )
                        try:
                            await trace_ctx.persist_snapshot_async()
                        except Exception as e:
                            logger.warning(f"保存报告追踪快照失败: {e}")
                except Exception as e:
                    logger.warning(f"[{trace_id}] 关联 HTML 报告元数据失败: {e}")

                is_only_url = self.config_manager.get_html_only_url()
                base_url = self.config_manager.get_html_base_url()

                if is_only_url:
                    if base_url and base_url.strip():
                        # 获取配置的目录
                        html_output_dir = self.config_manager.get_html_output_dir()

                        # 若用户配置为空，使用默认目录
                        if not html_output_dir:
                            html_output_dir = str(
                                self.report_generator.data_dir
                                / "self_hosted_html_reports"
                            )

                        # 计算相对路径并转换为URL
                        rel_path = os.path.relpath(html_path, html_output_dir)
                        url_path = rel_path.replace(os.sep, "/")
                        encoded_url_path = quote(url_path.lstrip("/"), safe="/")
                        report_url = f"{base_url.rstrip('/')}/{encoded_url_path}"

                        sent = await self.message_sender.send_text(
                            group_id,
                            f"📊 今日群聊分析报告已生成：\n{report_url}",
                            platform_id,
                        )
                    else:
                        logger.warning(
                            f"[{trace_id}] 群 {group_id} 开启了仅发送外链，但未配置 html_base_url，已进行降级，回退至发送 HTML 文件。"
                        )

                if not sent:
                    caption = (
                        self.report_generator.build_html_caption(html_path)
                        if self.config_manager.get_show_report_caption()
                        else ""
                    )
                    sent = await self.message_sender.send_file(
                        group_id,
                        html_path,
                        caption=caption,
                        platform_id=platform_id,
                    )

                if dispatch_span:
                    dispatch_span.setdefault("payload", {}).update(
                        {
                            "platform": platform_id or "auto",
                            "formats": ["html"],
                            "format": "html",
                            "success": bool(sent),
                            "html_sent": bool(sent),
                            "html_file": html_filename,
                        }
                    )
                    if not sent:
                        dispatch_span["status"] = "warning"
                        dispatch_span["payload"]["warning"] = (
                            "HTML 报告发送失败，已自动降级回退至文本报告"
                        )
                        if trace_ctx:
                            trace_ctx.metadata["has_warnings"] = True

                if sent:
                    return True

        logger.warning(
            f"[{trace_id}] HTML dispatch failed, falling back to text report."
        )
        return await self._dispatch_text(group_id, analysis_result, platform_id)

    async def _dispatch_text(
        self,
        group_id: str,
        analysis_result: AnalysisResultPayload,
        platform_id: str | None,
    ) -> bool:
        """分发文本报告"""
        logger.debug(f"[分发器] 正在向群组 {group_id} 分发文本报告")
        trace_ctx = TraceContext.current()
        if not self.report_generator:
            logger.error("[分发器] 报告生成器未初始化，无法生成文本报告。")
            return False
        is_qq_official = self._is_qq_official(platform_id)
        adapter = self.message_sender.bot_manager.get_adapter(platform_id)
        fallback_report = None
        if is_qq_official:
            (
                text_report,
                fallback_report,
            ) = await self.report_generator.generate_markdown_report(
                analysis_result,
                bind_group_html_renderer(self._html_render_func, group_id, platform_id),
                mention_style="qq",
                summary_image_uploader=adapter.upload_markdown_image
                if isinstance(adapter, MarkdownImageSupportProtocol)
                else None,
            )
        elif self._uses_shared_markdown_report(platform_id):
            # 支持富文本 Markdown 但无 QQ @ 提及能力的平台（如 Telegram / Discord）走通用 Markdown 排版（身份降级为昵称）
            (
                text_report,
                _,
            ) = await self.report_generator.generate_markdown_report(
                analysis_result, mention_style="name"
            )
        else:
            text_report = self.report_generator.generate_text_report(analysis_result)
        # 尝试通过适配器发送文本报告
        logger.debug(f"[分发器] 正在尝试通过适配器发送文本报告。群: {group_id}")

        async with (
            trace_ctx.span_async(
                AnalysisStage.DISPATCH_REPORT,
                {
                    "platform": platform_id or "auto",
                    "group_id": group_id,
                    "formats": ["text"],
                    "format": "text",
                },
            )
            if trace_ctx
            else nullcontext()
        ) as dispatch_span:
            sent = False
            try:
                if adapter:
                    if is_qq_official:
                        sent = bool(
                            await adapter.send_text_report(
                                group_id,
                                text_report,
                                fallback_content=fallback_report,
                            )
                        )
                    else:
                        sent = bool(
                            await adapter.send_text_report(group_id, text_report)
                        )
                if not sent and not (adapter and adapter.get_platform_name() == "lark"):
                    sent = bool(
                        await self.message_sender.send_text(
                            group_id,
                            f"📊 每日群聊分析报告：\n\n{text_report}",
                            platform_id,
                        )
                    )
            except Exception as e:
                logger.error(
                    f"[分发器] 发送文本报告最终失败。群: {group_id}, 错误: {e}"
                )
                sent = False

            if dispatch_span:
                dispatch_span.setdefault("payload", {}).update(
                    {
                        "platform": platform_id or "auto",
                        "formats": ["text"],
                        "format": "text",
                        "success": bool(sent),
                        "text_sent": bool(sent),
                    }
                )
            return sent

    # ================================================================
    # 图片报告上传到群文件 / 群相册（仅 QQ 平台 image 格式）
    # ================================================================

    async def try_upload_image(
        self,
        group_id: str,
        image_url: str,
        platform_id: str | None,
    ):
        """
        尝试将图片报告上传到群文件和/或群相册。

        仅在配置启用且平台为 OneBot 时执行，失败静默处理。
        """
        enable_file = self.config_manager.get_enable_group_file_upload()
        enable_album = self.config_manager.get_enable_group_album_upload()
        if not enable_file and not enable_album:
            return

        # 仅 OneBot 平台支持
        adapter = self._get_onebot_adapter(platform_id)
        if not adapter:
            return

        # 将图片保存为临时文件
        image_file = self._save_image_to_temp(image_url, group_id)
        if not image_file:
            return

        try:
            # 上传到群文件
            if enable_file:
                await self._do_upload_group_file(adapter, group_id, image_file)

            # 上传到群相册
            if enable_album:
                await self._do_upload_group_album(adapter, group_id, image_file)
        finally:
            try:
                os.remove(image_file)
            except OSError:
                pass

    async def _do_upload_group_file(
        self,
        adapter: GroupFileSupportProtocol | OneBotAdapter,
        group_id: str,
        file_path: str,
    ) -> None:
        """上传文件到群文件目录，失败静默"""
        try:
            folder_name = self.config_manager.get_group_file_folder()
            folder_id = None
            if folder_name:
                folder_id = await adapter.find_or_create_folder(group_id, folder_name)
            await adapter.upload_group_file_to_folder(
                group_id=group_id,
                file_path=file_path,
                folder_id=folder_id,
            )
        except Exception as e:
            logger.warning(f"群文件上传失败 (群 {group_id}): {e}")

    async def _do_upload_group_album(
        self,
        adapter: GroupAlbumSupportProtocol | OneBotAdapter,
        group_id: str,
        file_path: str,
    ) -> None:
        """上传图片到群相册，失败静默"""
        try:
            album_name = self.config_manager.get_group_album_name()
            strict_mode = self.config_manager.get_group_album_strict_mode()
            album_id = None

            if album_name:
                album_id = await adapter.find_album_id(group_id, album_name)
                if not album_id and strict_mode:
                    logger.info(
                        f"群相册严格模式开启：在群 {group_id} 中未找到名为 '{album_name}' 的相册，停止上传。"
                    )
                    return
            elif strict_mode:
                logger.info(
                    f"群相册严格模式开启：未设置目标相册名称，停止上传以防止操作群 {group_id} 的默认相册。"
                )
                return

            await adapter.upload_group_album(
                group_id,
                file_path,
                album_id=album_id,
                album_name=album_name,
                strict_mode=strict_mode,
            )
        except Exception as e:
            logger.warning(f"群相册上传失败 (群 {group_id}): {e}")

    def _save_image_to_temp(self, image_url: str, group_id: str) -> str | None:
        """将 base64 图片保存为临时 PNG 文件，返回路径。失败返回 None。"""
        try:
            image_data = None
            if image_url.startswith("base64://"):
                image_data = base64.b64decode(image_url[len("base64://") :])
            elif image_url.startswith("data:"):
                parts = image_url.split(",", 1)
                if len(parts) == 2:
                    image_data = base64.b64decode(parts[1])
            elif os.path.isfile(image_url):
                return os.path.abspath(image_url)
            elif image_url.startswith("file:///"):
                p = image_url[len("file:///") :]
                if os.path.isfile(p):
                    return os.path.abspath(p)

            if not image_data:
                return None

            with tempfile.NamedTemporaryFile(
                prefix="group_report_", suffix=".png", delete=False
            ) as f:
                f.write(image_data)
                return f.name
        except Exception as e:
            logger.debug(f"保存图片到临时文件失败: {e}")
            return None

    def _get_onebot_adapter(self, platform_id: str | None) -> OneBotAdapter | None:
        """获取 OneBot 适配器，非 OneBot 平台返回 None。"""
        if not platform_id:
            return None
        from ..platform.adapters.onebot_adapter import OneBotAdapter

        adapter = self.message_sender.bot_manager.get_adapter(platform_id)
        if isinstance(adapter, OneBotAdapter):
            return adapter
        return None
