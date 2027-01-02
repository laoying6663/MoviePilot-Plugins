"""AVHelper 刮削整理核心（干净室独立实现）。

阶段 1：多源元数据聚合、缓存、源健康统计与配置/状态门面。
后续阶段在此子包内补齐落盘与本地整理模块。
"""
from .config import DEFAULT_SETTINGS, SETTINGS_KEY, SOURCE_INFO, SOURCE_ORDER, ConfigError
from .service import ScraperService

__all__ = [
    "ConfigError",
    "DEFAULT_SETTINGS",
    "SETTINGS_KEY",
    "SOURCE_INFO",
    "SOURCE_ORDER",
    "ScraperService",
]
