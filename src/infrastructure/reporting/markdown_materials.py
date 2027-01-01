"""让报告生成、投递和取消共用本次上传的素材清单。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from ...domain.repositories.platform_adapter_repository import (
    MarkdownImageCleanupProtocol,
    MarkdownImageSupportProtocol,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable

    from ...domain.repositories.platform_adapter_repository import (
        PlatformAdapterProtocol,
    )


@asynccontextmanager
async def markdown_image_scope(
    adapter: PlatformAdapterProtocol | None,
) -> AsyncGenerator[Callable[[bytes], Awaitable[str | None]] | None, None]:
    """将清理范围限制为当前报告上传的图片，兼容只有上传方法的适配器。

    Args:
        adapter: 负责本次报告的适配器，不使用素材时传入 None。

    Yields:
        本次报告专用的上传回调；不支持上传时返回 None。
    """
    if not isinstance(adapter, MarkdownImageCleanupProtocol):
        yield (
            adapter.upload_markdown_image
            if isinstance(adapter, MarkdownImageSupportProtocol)
            else None
        )
        return

    owner = adapter
    references: set[str] = set()
    closed = False

    async def upload(image: bytes) -> str | None:
        reference = await owner.upload_markdown_image(image)
        if reference:
            # 停止等待超时后，后台协程仍可能返回刚刚上传成功的引用。
            if closed:
                await owner.release_markdown_image(reference)
                return None
            references.add(reference)
        return reference

    try:
        yield upload
    finally:
        closed = True
        for reference in references:
            await owner.release_markdown_image(reference)
