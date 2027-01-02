"""刮削核心配置：默认值、白名单校验与数值夹取。"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

SOURCE_ORDER = ("javdb", "r18", "javbus", "dmm")
SOURCE_INFO: Dict[str, Dict[str, str]] = {
    "javdb": {
        "label": "JavDB（复用现有链路）",
        "description": "复用 AVHelper 现有 JavdbClient 详情接口，沿用登录态、代理与冷却。",
    },
    "r18": {
        "label": "R18.dev",
        "description": "公开 JSON 接口（dvd_id → combined），结构化字段完整，含 gallery 剧照。",
    },
    "javbus": {
        "label": "JavBus",
        "description": "公开 HTML 详情页，适合补充中文标题与分类，可能遇风控/年龄墙。",
    },
    "dmm": {
        "label": "DMM/FANZA",
        "description": "公开商品页（不发送 Cookie，年龄墙按 blocked 降级），优先解析 JSON-LD，适合补充日文原始信息。",
    },
}

SETTINGS_KEY = "scrape_settings"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "enabled": True,
    "sources": list(SOURCE_ORDER),
    "cache_ttl_hours": 12,
    "source_cache_ttl_days": 7,
    "request_timeout_seconds": 15,
    "min_interval_seconds": 2.0,
    "block_cooldown_hours": 6,
    "max_stills": 20,
    "output_dir": "",
    "poster_anchor": "smart",
    "badge_enabled": True,
}

POSTER_ANCHORS = ("smart", "center", "right", "left")


class ConfigError(ValueError):
    """配置值非法（API 返回可读中文原因，不写入存储）。"""


def _bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    if value in (0, 1):
        return bool(value)
    return default


def _int_range(name: str, value: Any, low: int, high: int) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        number = int(float(value))
    except (TypeError, ValueError):
        raise ConfigError(f"{name} 必须是整数")
    if number < low or number > high:
        raise ConfigError(f"{name} 必须在 {low}–{high} 之间")
    return number


def _float_range(name: str, value: Any, low: float, high: float) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{name} 必须是数字")
    if number < low or number > high:
        raise ConfigError(f"{name} 必须在 {low:g}–{high:g} 之间")
    return round(number, 3)


def normalize_sources(raw: Any) -> List[str]:
    """启用来源列表：去重保序，只接受已知来源，且至少启用一个。"""
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",")]
    if not isinstance(raw, (list, tuple)):
        raise ConfigError("sources 必须是来源名称数组")
    out: List[str] = []
    for item in raw:
        name = str(item or "").strip().lower()
        if not name:
            continue
        if name not in SOURCE_INFO:
            raise ConfigError(f"未知刮削来源：{name}")
        if name not in out:
            out.append(name)
    if not out:
        raise ConfigError("至少启用一个刮削来源")
    return out


def normalize_settings(raw: Any, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """校验并归一化整份刮削设置；未知键丢弃，类型/范围不对抛 ``ConfigError``。"""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("设置必须是 JSON 对象")
    data = copy.deepcopy(base if isinstance(base, dict) else DEFAULT_SETTINGS)
    data.update({key: value for key, value in raw.items() if key in DEFAULT_SETTINGS})
    out: Dict[str, Any] = {
        "enabled": _bool(data.get("enabled"), True),
        "sources": normalize_sources(data.get("sources")),
        "cache_ttl_hours": _int_range("cache_ttl_hours", data.get("cache_ttl_hours"), 1, 720),
        "source_cache_ttl_days": _int_range("source_cache_ttl_days", data.get("source_cache_ttl_days"), 1, 90),
        "request_timeout_seconds": _int_range("request_timeout_seconds", data.get("request_timeout_seconds"), 3, 60),
        "min_interval_seconds": _float_range("min_interval_seconds", data.get("min_interval_seconds"), 0.2, 60.0),
        "block_cooldown_hours": _int_range("block_cooldown_hours", data.get("block_cooldown_hours"), 1, 168),
        "max_stills": _int_range("max_stills", data.get("max_stills"), 1, 100),
        "output_dir": str(data.get("output_dir") or "").strip(),
        "poster_anchor": _anchor(data.get("poster_anchor")),
        "badge_enabled": _bool(data.get("badge_enabled"), True),
    }
    if out["output_dir"]:
        out["output_dir"] = _safe_output_dir(out["output_dir"])
    return out


def _anchor(value: Any) -> str:
    text = str(value or "smart").strip().lower()
    if text not in POSTER_ANCHORS:
        raise ConfigError(f"poster_anchor 只支持 {' / '.join(POSTER_ANCHORS)}")
    return text


def _safe_output_dir(text: str) -> str:
    """只允许非系统根的绝对路径，拒绝 .. 片段；实际写盘前还会再做根目录约束。"""
    from pathlib import Path

    path = Path(text).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise ConfigError("output_dir 必须是绝对路径且不能包含 ..")
    raw = text.replace("\\", "/").rstrip("/") or "/"
    if raw in ("", "/", "/config", "/app", "/media", "/mnt", "/data", "/tmp", "/etc", "/usr", "/var"):
        raise ConfigError("output_dir 不能指向系统或公共根目录")
    return str(path)


def public_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """返回可安全下发给前端/API 的设置副本。"""
    return copy.deepcopy(normalize_settings(settings))
