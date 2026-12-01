"""以单个原子 JSON 文件保存自定义模块配置。"""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

from ...domain.value_objects.extension_module import parse_extension_definitions

if TYPE_CHECKING:
    from ...domain.value_objects.extension_module import ExtensionModuleDefinition


class ExtensionModuleStore:
    """只读不存在的文件为默认空列表，不覆盖损坏文件。"""

    def __init__(self, data_dir: Path) -> None:
        """根据插件数据目录定位配置。

        Args:
            data_dir: AstrBot 分配给插件的数据目录。
        """
        self.path = data_dir / "extension_modules.json"

    def load(self) -> list[ExtensionModuleDefinition]:
        """读取已保存的模块。

        Returns:
            已验证的独立模块列表。

        Raises:
            OSError: 文件无法读取。
            ValueError: 文件不是版本一格式。
        """
        try:
            with self.path.open(encoding="utf-8") as source:
                content = source.read(64 * 1024 + 1)
        except FileNotFoundError:
            return []
        if len(content) > 64 * 1024:
            raise ValueError("自定义模块配置文件过大。")
        try:
            raw: object = json.loads(content)
        except (ValueError, RecursionError) as exc:
            raise ValueError("自定义模块配置不是有效的 JSON。") from exc
        return parse_extension_definitions(raw)

    def save(self, modules: list[ExtensionModuleDefinition]) -> None:
        """原子替换模块配置，避免截断原有配置。

        Args:
            modules: 已验证模块列表。

        Raises:
            OSError: 写入或替换失败。
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        ) as temporary:
            path = Path(temporary.name)
            try:
                json.dump(modules, temporary, ensure_ascii=False, indent=2)
                temporary.close()
                path.replace(self.path)
            finally:
                path.unlink(missing_ok=True)
