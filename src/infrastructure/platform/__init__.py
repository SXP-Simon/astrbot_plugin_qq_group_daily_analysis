"""平台适配器模块

提供平台适配器基类和工厂。适配器类支持按需懒加载。
"""

import importlib
from typing import TYPE_CHECKING

from .base import PlatformAdapter
from .factory import PlatformAdapterFactory

if TYPE_CHECKING:
    from .adapters.discord_adapter import DiscordAdapter
    from .adapters.lark_adapter import LarkAdapter
    from .adapters.onebot_adapter import OneBotAdapter
    from .adapters.qq_official_adapter import QQOfficialAdapter
    from .adapters.satori_adapter import SatoriAdapter
    from .adapters.telegram_adapter import TelegramAdapter

__all__ = [
    "DiscordAdapter",
    "LarkAdapter",
    "OneBotAdapter",
    "PlatformAdapter",
    "PlatformAdapterFactory",
    "QQOfficialAdapter",
    "SatoriAdapter",
    "TelegramAdapter",
]

_LAZY_EXPORTS = {
    "LarkAdapter": (".adapters.lark_adapter", "LarkAdapter"),
    "OneBotAdapter": (".adapters.onebot_adapter", "OneBotAdapter"),
    "QQOfficialAdapter": (".adapters.qq_official_adapter", "QQOfficialAdapter"),
    "TelegramAdapter": (".adapters.telegram_adapter", "TelegramAdapter"),
    "DiscordAdapter": (".adapters.discord_adapter", "DiscordAdapter"),
    "SatoriAdapter": (".adapters.satori_adapter", "SatoriAdapter"),
}


def __getattr__(name: str):
    """动态懒加载平台适配器类以节省内存。"""
    if name in _LAZY_EXPORTS:
        module_path, class_name = _LAZY_EXPORTS[name]
        module = importlib.import_module(module_path, package=__package__)
        return getattr(module, class_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
