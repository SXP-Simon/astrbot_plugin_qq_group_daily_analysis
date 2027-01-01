"""QQ 官方机器人的单图预览与原生指令按钮。"""

from __future__ import annotations

import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, cast
from urllib.parse import urlsplit

from PIL import Image

from ....shared.comic_presets import COMIC_PRESETS
from ....shared.type_guards import is_string_mapping
from ....utils.logger import logger
from ..command_prefix import get_command_prefix
from .qq_error_diagnostics import describe_preview_error as _describe_preview_error

if TYPE_CHECKING:
    from astrbot.api.event import AstrMessageEvent, MessageEventResult
    from astrbot.api.star import Context
    from botpy import Client
    from botpy.types.inline import Button

    from ....application.services.template_command_service import TemplateCommandService
    from ...config.config_manager import ConfigManager
    from .comic_preview_cache import ComicPreviewCache
    from .image_cache import PreviewImageCache


class _PreviewSender(Protocol):
    """新版 QQ 消息接口以首个位置参数指定接收方。"""

    async def __call__(self, target: str, /, **payload: object) -> object: ...


class _PreviewMarkdown(TypedDict, total=False):
    """包含新版图片转存校验字段的官方 Markdown 请求。"""

    content: str
    force_verify_image_resource: bool


class QQOfficialTemplatePreviewHandler:
    """优先使用 Markdown 和指令按钮；权限不足时保留普通文字及 JPEG。"""

    def __init__(
        self,
        config_manager: ConfigManager,
        template_service: TemplateCommandService,
        image_cache: PreviewImageCache,
        *,
        comic_preview_cache: ComicPreviewCache | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.template_service = template_service
        self.image_cache = image_cache
        self.comic_preview_cache = comic_preview_cache
        self._context: Context | None = None

    @staticmethod
    def supports(event: AstrMessageEvent) -> bool:
        """识别 WebSocket 和 Webhook 两种官方接入。"""
        return event.get_platform_name() in {"qq_official", "qq_official_webhook"}

    def ensure_callback_handlers_registered(self, context: Context) -> None:
        """保存宿主上下文以读取会话前缀；权限仍由原命令检查。"""
        self._context = context

    def unregister_callback_handlers(self) -> None:
        """释放宿主上下文引用，无独立回调需要注销。"""
        self._context = None

    async def handle_view_templates(
        self,
        event: AstrMessageEvent,
        platform_id: str,
        available_templates: list[str],
        template_name: str = "",
        *,
        comic: bool = False,
    ) -> tuple[bool, list[MessageEventResult]]:
        """准备图片后展示预览，优先图文同卡，回退时先图后说明。

        Args:
            event: 当前 QQ 官方消息事件。
            platform_id: 平台实例标识。
            available_templates: 按显示序号排序的模板列表。
            template_name: 指定模板；留空时查看当前模板。
            comic: 是否为只读漫画风格预览。

        Returns:
            已处理标记和待发送回复，正常预览在处理器内发送完毕。
        """
        if not self.supports(event):
            return False, []
        if not available_templates:
            return True, [
                event.plain_result("没有可用模板。").use_markdown(False).use_t2i(False)
            ]
        current = "" if comic else self.config_manager.get_report_template()
        selected = template_name or current
        if selected not in available_templates:
            selected = available_templates[0]
        index = available_templates.index(selected)
        message_id = str(event.message_obj.message_id or "")
        logger.debug(
            "[模板预览] QQ 官方处理器: platform=%s platform_id=%s message_id=%s template=%s",
            event.get_platform_name(),
            platform_id,
            message_id,
            selected,
        )
        total = len(available_templates)
        if comic:
            prefix = get_command_prefix(self._context, event)
            text = (
                f"{COMIC_PRESETS[selected].name} · {index + 1}/{total}"
                f"\n\n也可发送 {prefix}查看漫画风格 序号或名称。"
            )
            source = (
                f"{self.config_manager.get_template_assets_base_url()}"
                f"/comic_previews/{selected}/preview.webp"
                if self.comic_preview_cache
                else None
            )
        else:
            text = f"{selected} · {index + 1}/{total}\n" + (
                "当前正在使用" if selected == current else f"当前使用：{current}"
            )
            source = self.template_service.resolve_template_preview_source(selected)
        text += "\n\n按钮填入命令后，请确认发送。"
        path: str | None = None
        notice = "漫画样图暂不可用。" if comic else "这个自定义模板没有附带预览图。"
        if source:
            try:
                if comic and self.comic_preview_cache is not None:
                    path = str(
                        await self.comic_preview_cache.get_preview(
                            selected, "preview", deadline=time.monotonic() + 10
                        )
                    )
                else:
                    path = await self.image_cache.get_jpeg(source)
            except Exception as exc:
                logger.warning(
                    "[模板预览] QQ 图片准备失败: message_id=%s template=%s reason=%s",
                    message_id,
                    selected,
                    _describe_preview_error(exc),
                )
                if not comic:
                    notice = "这张预览图暂时无法获取，模板仍可正常选择。"

        image_markdown = ""
        if source and path:
            # 本地内置素材可使用对应的 CDN 原图；自定义预览必须保留原图来源。
            public_url = source if source.startswith(("http://", "https://")) else ""
            if not public_url and Path(source).name in {
                f"{selected}-demo.webp",
                f"{selected}-demo.jpg",
            }:
                assets = Path(self.template_service.plugin_root) / "assets"
                if Path(source).resolve() in {
                    assets.joinpath(f"{selected}-demo.webp").resolve(),
                    assets.joinpath(f"{selected}-demo.jpg").resolve(),
                }:
                    public_url = f"{self.config_manager.get_template_assets_base_url()}/{selected}-demo.webp"
            if public_url:
                try:
                    address = urlsplit(public_url)
                    # 不将用户凭据或带签名参数的资源地址转交 QQ 拉取。
                    if (
                        address.scheme in {"http", "https"}
                        and address.hostname
                        and not (
                            address.username
                            or address.password
                            or address.query
                            or address.fragment
                        )
                    ):
                        with Image.open(path) as image:
                            width, height = image.size
                        public_url = public_url.replace("(", "%28").replace(")", "%29")
                        image_markdown = f"![img#{width}px #{height}px]({public_url})"
                except (OSError, ValueError) as exc:
                    logger.debug(
                        "[模板预览] QQ 使用独立 JPEG 预览: reason=%s",
                        _describe_preview_error(exc),
                    )

        sequence = secrets.randbelow(9998) + 10001
        if (
            image_markdown
            and getattr(event, "bot", None) is not None
            and message_id
            and await self._send_native_preview(
                event, text, index, total, sequence, image_markdown, comic=comic
            )
        ):
            logger.debug(
                "[模板预览] QQ 预览结束: message_id=%s layout=inline host_calls=0 failures=0",
                message_id,
            )
            return True, []

        # 图片上传和发送在说明卡片前完成，不让用户看着按钮等待图片。
        failures = 0
        host_calls = 0
        image_failed = False
        if path:
            host_calls += 1
            if not await self._send_host_preview(
                event, event.image_result(path), "image", selected
            ):
                failures += 1
                image_failed = True
                notice = (
                    "漫画样图发送失败，仍可浏览其他风格。"
                    if comic
                    else "预览图发送失败，仍可使用按钮选择模板。"
                )
        native_sent = await self._send_native_preview(
            event, text, index, total, sequence + 1, comic=comic
        )
        if not native_sent:
            host_calls += 1
            prefix = get_command_prefix(self._context, event)
            plain = text
            if not comic:
                plain += f"\n查看：{prefix}查看模板 序号或名称\n使用此模板：{prefix}设置模板 {index + 1}"
            if not await self._send_host_preview(
                event, event.plain_result(plain), "plain", selected
            ):
                failures += 1
        if not path or image_failed:
            host_calls += 1
            if not await self._send_host_preview(
                event, event.plain_result(notice), "plain", selected
            ):
                failures += 1
        logger.debug(
            "[模板预览] QQ 预览结束: message_id=%s layout=separate native_sent=%s host_calls=%s failures=%s",
            message_id,
            native_sent,
            host_calls,
            failures,
        )
        return True, []

    async def _send_host_preview(
        self,
        event: AstrMessageEvent,
        result: MessageEventResult,
        kind: str,
        template_name: str,
    ) -> bool:
        """等待宿主发送，图片和文字均记录可诊断且不含敏感内容的结果。

        Args:
            event: 当前 QQ 官方事件。
            result: 图片或普通文字回复。
            kind: 用于区分失败阶段的消息类型。
            template_name: 当前预览模板。

        Returns:
            发送调用是否完成；不代表客户端送达回执。
        """
        message_id = str(event.message_obj.message_id or "")
        result.use_markdown(False).use_t2i(False)
        logger.debug(
            "[模板预览] QQ 宿主发送开始: kind=%s message_id=%s", kind, message_id
        )
        try:
            await event.send(result)
            logger.debug(
                "[模板预览] QQ 宿主发送调用完成（非送达回执）: kind=%s message_id=%s",
                kind,
                message_id,
            )
            return True
        except Exception as exc:
            logger.warning(
                "[模板预览] QQ 发送失败: kind=%s message_id=%s template=%s reason=%s",
                kind,
                message_id,
                template_name,
                _describe_preview_error(exc),
            )
            return False

    async def _send_native_preview(
        self,
        event: AstrMessageEvent,
        text: str,
        index: int,
        total: int,
        sequence: int,
        image_markdown: str = "",
        *,
        comic: bool = False,
    ) -> bool:
        """发送原生卡片；图文同卡强制校验转存，失败后交给调用方回退。

        Args:
            event: 当前 QQ 官方事件。
            text: 精简预览说明。
            index: 当前模板的零基序号。
            total: 模板数量。
            sequence: 本次预览统一分配的回复序号，回退时递增以避免重复。
            image_markdown: 可公开访问的原图标记；留空时仅发送说明。
            comic: 使用漫画翻页指令，省略应用报告模板的按钮。

        Returns:
            平台是否返回有效消息 ID 或已受理审核。
        """
        bot: Client | None = getattr(event, "bot", None)
        message_id = str(event.message_obj.message_id or "")
        native_error = "缺少机器人客户端" if bot is None else "缺少被动回复消息 ID"
        if bot is not None and message_id:
            try:
                prefix = get_command_prefix(self._context, event)
                buttons: list[Button] = []
                command_name = "查看漫画风格" if comic else "查看模板"
                command = f"{prefix}{command_name}"
                actions = [
                    ("上一张", f"{command} {(index - 1) % total + 1}"),
                    ("下一张", f"{command} {(index + 1) % total + 1}"),
                ]
                if not comic:
                    actions.append(("使用此模板", f"{prefix}设置模板 {index + 1}"))
                for button_id, (label, command) in enumerate(actions):
                    buttons.append(
                        {
                            "id": f"template_{button_id}",
                            "render_data": {
                                "label": label,
                                "visited_label": label,
                                "style": 1,
                            },
                            "action": {
                                "type": 2,
                                "data": command,
                                "permission": {
                                    "type": 0,
                                    "specify_user_ids": [event.get_sender_id()],
                                    "specify_role_ids": [],
                                },
                                "click_limit": 0,
                                "at_bot_show_channel_list": False,
                            },
                        }
                    )
                markdown = _PreviewMarkdown(content="## " + text)
                raw = event.message_obj.raw_message
                group_id = str(getattr(raw, "group_openid", "") or "")
                channel_id = str(getattr(raw, "channel_id", "") or "")
                dm_guild_id = (
                    str(getattr(raw, "guild_id", "") or "")
                    if getattr(raw, "direct_message", False)
                    or getattr(raw, "name", "") == "DIRECT_MESSAGE_CREATE"
                    else ""
                )
                # 强制转存校验仅由群聊和单聊接口承诺，频道沿用独立 JPEG。
                if image_markdown and (channel_id or dm_guild_id):
                    logger.debug("[模板预览] QQ 频道预览使用独立 JPEG")
                    return False
                if image_markdown:
                    markdown["content"] = "## " + text + "\n\n" + image_markdown
                    markdown["force_verify_image_resource"] = True
                if group_id:
                    method, target = "send_group", group_id
                elif dm_guild_id:
                    method, target = "send_dm", dm_guild_id
                elif channel_id:
                    method, target = "send_channel", channel_id
                else:
                    method, target = "send_c2c", event.get_sender_id()

                messages = getattr(bot, "messages", None)
                send: object = getattr(messages, method, None)
                keyboard: object
                route = None
                if callable(send):
                    keyboard = {"content": {"rows": [{"buttons": buttons}]}}
                else:
                    # 旧版仍由 botpy 构造路由和键盘，新版无需安装该依赖。
                    from botpy.http import Route
                    from botpy.types.message import KeyboardPayload

                    keyboard = KeyboardPayload(content={"rows": [{"buttons": buttons}]})
                    if group_id:
                        route = Route(
                            "POST",
                            "/v2/groups/{group_openid}/messages",
                            group_openid=target,
                        )
                    elif dm_guild_id:
                        route = Route(
                            "POST", "/dms/{guild_id}/messages", guild_id=target
                        )
                    elif channel_id:
                        route = Route(
                            "POST", "/channels/{channel_id}/messages", channel_id=target
                        )
                    else:
                        route = Route(
                            "POST", "/v2/users/{openid}/messages", openid=target
                        )
                for with_buttons in (True,) if image_markdown else (True, False):
                    mode = (
                        "图文+按钮"
                        if image_markdown
                        else ("Markdown+按钮" if with_buttons else "Markdown")
                    )
                    payload: dict[str, object] = {
                        "markdown": markdown,
                        "msg_id": message_id,
                    }
                    if not channel_id and not dm_guild_id:
                        payload.update(msg_type=2, msg_seq=sequence)
                    if with_buttons:
                        payload["keyboard"] = keyboard
                    try:
                        started = time.monotonic()
                        logger.debug(
                            "[模板预览] QQ 原生发送开始: mode=%s message_id=%s",
                            mode,
                            message_id,
                        )
                        reply: object
                        if route is None:
                            reply = await cast("_PreviewSender", send)(
                                target, **payload
                            )
                        else:
                            http_client = getattr(bot.api, "_http", None)
                            if http_client is None:
                                raise RuntimeError("QQ 客户端未初始化 HTTP 通道")
                            reply = await http_client.request(route, json=payload)
                        # QQ 接受审核后可能暂时没有消息 ID，继续降级会重复投递。
                        if is_string_mapping(reply) and str(
                            reply.get("err_code", reply.get("code"))
                        ) in ("304023", "304024"):
                            logger.info(
                                "[模板预览] QQ 已受理，等待内容审核，停止重发: mode=%s message_id=%s",
                                mode,
                                message_id,
                            )
                            return True
                        if (
                            is_string_mapping(reply)
                            and isinstance(reply.get("id"), str)
                            and reply["id"]
                        ):
                            logger.debug(
                                "[模板预览] QQ 原生接口返回成功: mode=%s message_id=%s elapsed_ms=%s",
                                mode,
                                message_id,
                                round((time.monotonic() - started) * 1000),
                            )
                            if not with_buttons:
                                logger.warning(
                                    "[模板预览] QQ 按钮消息不可用，已使用仅 Markdown: message_id=%s reason=%s",
                                    message_id,
                                    native_error,
                                )
                            return True
                        native_error = (
                            "QQ 接口未返回结果"
                            if reply is None
                            else "QQ 接口未返回有效消息 ID"
                        )
                    except Exception as exc:
                        native_error = _describe_preview_error(exc)
                        logger.debug(
                            "[模板预览] QQ 原生发送失败: mode=%s message_id=%s reason=%s",
                            mode,
                            message_id,
                            native_error,
                        )
                    sequence += 1
            except (ImportError, AttributeError) as exc:
                native_error = _describe_preview_error(exc)
        logger.warning(
            "[模板预览] QQ 原生预览不可用，将使用%s: message_id=%s reason=%s",
            "独立 JPEG 和简短卡片" if image_markdown else "普通文字和图片",
            message_id,
            native_error,
        )
        return False
