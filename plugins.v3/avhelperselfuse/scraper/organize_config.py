"""本地整理配置：默认值、白名单校验、模板与路径约束。"""
from __future__ import annotations

import copy
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import ConfigError

ORGANIZE_SETTINGS_KEY = "organize_settings"

TEMPLATE_PLACEHOLDERS = ("number", "title", "year", "date", "studio", "series", "actors", "tags", "version")
TEMPLATE_TOKEN = re.compile(r"\{([^{}]*)\}")

DEFAULT_ORGANIZE_SETTINGS: Dict[str, Any] = {
    "enabled": True,
    "auto_from_downloads": False,
    "incoming_dirs": [],
    "incomplete_dirs": [],
    "library_dir": "",
    "folder_template": "{number} {title}",
    "file_template": "{number} {title}",
    "mode": "hardlink",
    "move_enabled": False,
    "cross_device_policy": "fail",
    "conflict_policy": "skip",
    "settle_seconds": 60,
    "grace_seconds": 60,
    "routing_rules": [],
    "write_nfo": True,
    "write_poster": True,
    "write_extrafanart": True,
    "max_attempts": 3,
    "scan_interval_minutes": 10,
}

_DANGEROUS_ROOTS = {
    "/", "/config", "/app", "/media", "/mnt", "/data", "/moviepilot", "/usr", "/etc", "/var",
    "/bin", "/sbin", "/lib", "/lib64", "/boot", "/root", "/home", "/opt", "/srv", "/tmp",
    "/proc", "/sys", "/dev", "/run",
}
_ILLEGAL_SEGMENT = re.compile(r"[<>:\"/\\|?*\x00-\x1f]")
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                      *(f"LPT{i}" for i in range(1, 10))}
ROUTE_CONDITIONS = {"zhsub", "uncensored", "resolution", "tags_any", "size_min_mb", "size_max_mb"}


def _bool(value: Any, default: bool = False) -> bool:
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
    if not low <= number <= high:
        raise ConfigError(f"{name} 必须在 {low}–{high} 之间")
    return number


def _root_key(path: Path) -> str:
    text = str(path).replace("\\", "/")
    text = re.sub(r"^[A-Za-z]:", "", text)
    text = re.sub(r"/+", "/", text)
    return text.rstrip("/") or "/"


def validate_absolute_path(value: Any, field: str) -> str:
    """目录配置：必须绝对路径、无 ..、非系统/公共根目录；只做字符串/词法检查。"""
    text = str(value or "").strip()
    if not text:
        raise ConfigError(f"{field} 不能为空")
    path = Path(text).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise ConfigError(f"{field} 必须是绝对路径且不能包含 ..")
    if _root_key(path) in _DANGEROUS_ROOTS or path == Path(path.anchor):
        raise ConfigError(f"{field} 不能指向系统或公共根目录")
    return str(path)


def _path_list(name: str, raw: Any) -> List[str]:
    if raw in (None, ""):
        return []
    if isinstance(raw, str):
        raw = [item.strip() for item in re.split(r"[\r\n,]+", raw) if item.strip()]
    if not isinstance(raw, (list, tuple)):
        raise ConfigError(f"{name} 必须是目录路径数组")
    out: List[str] = []
    seen = set()
    for item in raw:
        if not str(item or "").strip():
            continue
        path = validate_absolute_path(item, name)
        key = os.path.normcase(path)
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def _norm_parts(path: str) -> tuple:
    text = os.path.normcase(os.path.normpath(os.path.abspath(os.path.expanduser(path))))
    drive, rest = os.path.splitdrive(text)
    parts = [part for part in re.split(r"[\\/]+", rest) if part]
    return (drive, *parts)


def paths_overlap(left: str, right: str) -> bool:
    """两个绝对路径是否相同或互为父子目录（大小写不敏感平台自动归一）。"""
    if not left or not right:
        return False
    a, b = _norm_parts(left), _norm_parts(right)
    shorter = min(len(a), len(b))
    return a[:shorter] == b[:shorter]


def safe_segment(value: Any, *, fallback: str = "item", limit: int = 120) -> str:
    text = str(value or "").strip()
    text = _ILLEGAL_SEGMENT.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text or text in (".", ".."):
        text = fallback
    if text.upper() in _WINDOWS_RESERVED:
        text = "_" + text
    return text[:limit].rstrip(" .") or fallback


def validate_template(value: Any, field: str) -> str:
    """模板必须包含 ``{number}``，占位符必须在白名单内，花括号必须配对。"""
    text = str(value or "").strip()
    if not text:
        raise ConfigError(f"{field} 不能为空")
    if len(text) > 160:
        raise ConfigError(f"{field} 过长")
    if "{" not in text or "}" not in text:
        raise ConfigError(f"{field} 必须包含 {{number}} 占位符")
    if re.sub(r"\{[^{}]*\}", "", text).find("{") >= 0 or re.sub(r"\{[^{}]*\}", "", text).find("}") >= 0:
        raise ConfigError(f"{field} 花括号不配对")
    placeholders = TEMPLATE_TOKEN.findall(text)
    if "number" not in placeholders:
        raise ConfigError(f"{field} 必须包含 {{number}} 以保留番号")
    unknown = [name for name in placeholders if name not in TEMPLATE_PLACEHOLDERS]
    if unknown:
        raise ConfigError(f"{field} 含未知占位符：{', '.join(unknown)}")
    if any(name == "" for name in placeholders):
        raise ConfigError(f"{field} 不能包含空占位符")
    return text


def _route_subdir(raw: Any) -> str:
    text = str(raw or "").strip().replace("\\", "/")
    if not text:
        return ""
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise ConfigError("routing_rules[].to 必须是整理库内的相对子目录")
    parts = [part for part in text.split("/") if part != ""]
    if not parts or any(part in (".", "..") for part in parts):
        raise ConfigError("routing_rules[].to 不能包含 . 或 ..")
    safe_parts = []
    for part in parts:
        cleaned = safe_segment(part, fallback="")
        if not cleaned:
            raise ConfigError("routing_rules[].to 含非法路径片段")
        safe_parts.append(cleaned)
    return "/".join(safe_parts)


def _normalize_when(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict) or not raw:
        raise ConfigError("routing_rules[].when 必须是非空对象")
    out: Dict[str, Any] = {}
    for key, value in raw.items():
        name = str(key or "").strip().lower()
        if name not in ROUTE_CONDITIONS:
            raise ConfigError(f"routing_rules[].when 含不支持的条件：{name}")
        if name in ("zhsub", "uncensored"):
            out[name] = _bool(value, False)
        elif name == "resolution":
            values = value if isinstance(value, (list, tuple)) else [value]
            cleaned = [str(item or "").strip().upper() for item in values if str(item or "").strip()]
            if not cleaned:
                raise ConfigError(f"routing_rules[].when.{name} 不能为空")
            out[name] = cleaned
        elif name == "tags_any":
            values = value if isinstance(value, (list, tuple)) else [value]
            cleaned = [str(item or "").strip() for item in values if str(item or "").strip()]
            if not cleaned:
                raise ConfigError("routing_rules[].when.tags_any 不能为空")
            out[name] = cleaned
        else:  # size_min_mb / size_max_mb
            try:
                if isinstance(value, bool):
                    raise ValueError
                number = float(value)
            except (TypeError, ValueError):
                raise ConfigError(f"routing_rules[].when.{name} 必须是数字")
            if number < 0:
                raise ConfigError(f"routing_rules[].when.{name} 不能为负数")
            out[name] = round(number, 3)
    if "size_min_mb" in out and "size_max_mb" in out and out["size_min_mb"] > out["size_max_mb"]:
        raise ConfigError("routing_rules[].when 的 size_min_mb 不能大于 size_max_mb")
    return out


def _normalize_rules(raw: Any) -> List[Dict[str, Any]]:
    if raw in (None, ""):
        return []
    if not isinstance(raw, (list, tuple)):
        raise ConfigError("routing_rules 必须是数组")
    if len(raw) > 200:
        raise ConfigError("routing_rules 最多 200 条")
    out: List[Dict[str, Any]] = []
    for index, rule in enumerate(raw):
        if not isinstance(rule, dict):
            raise ConfigError(f"routing_rules[{index}] 必须是对象")
        when = _normalize_when(rule.get("when"))
        out.append({
            "enabled": _bool(rule.get("enabled", True), True),
            "when": when,
            "to": _route_subdir(rule.get("to")),
        })
    return out


def normalize_organize_settings(raw: Any, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """校验并归一化整理设置；默认安全：硬链接、禁止移动、禁止覆盖未知文件。"""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("整理设置必须是 JSON 对象")
    data = copy.deepcopy(base if isinstance(base, dict) else DEFAULT_ORGANIZE_SETTINGS)
    data.update({key: value for key, value in raw.items() if key in DEFAULT_ORGANIZE_SETTINGS})
    enabled = _bool(data.get("enabled"), True)
    auto = _bool(data.get("auto_from_downloads"), False)
    incoming = _path_list("incoming_dirs", data.get("incoming_dirs"))
    incomplete = _path_list("incomplete_dirs", data.get("incomplete_dirs"))
    library = str(data.get("library_dir") or "").strip()
    library = validate_absolute_path(library, "library_dir") if library else ""
    folder_template = validate_template(data.get("folder_template"), "folder_template")
    file_template = validate_template(data.get("file_template"), "file_template")
    mode = str(data.get("mode") or "hardlink").strip().lower()
    if mode not in ("hardlink", "copy", "move"):
        raise ConfigError("mode 只支持 hardlink / copy / move")
    move_enabled = _bool(data.get("move_enabled"), False)
    if mode == "move" and not move_enabled:
        raise ConfigError("mode=move 需要同时显式开启 move_enabled")
    cross = str(data.get("cross_device_policy") or "fail").strip().lower()
    if cross not in ("fail", "copy", "move"):
        raise ConfigError("cross_device_policy 只支持 fail / copy / move")
    if cross == "move" and not move_enabled:
        raise ConfigError("cross_device_policy=move 需要同时显式开启 move_enabled")
    conflict = str(data.get("conflict_policy") or "skip").strip().lower()
    if conflict not in ("skip", "fail"):
        raise ConfigError("conflict_policy 只支持 skip / fail")

    if library:
        for folder in incoming:
            if paths_overlap(folder, library):
                raise ConfigError("library_dir 不能与 incoming_dirs 相同或互相嵌套")
        for folder in incomplete:
            if paths_overlap(folder, library):
                raise ConfigError("library_dir 不能与 incomplete_dirs 相同或互相嵌套")
    for inc in incoming:
        for sub in incomplete:
            if _norm_parts(inc) == _norm_parts(sub):
                raise ConfigError("incomplete_dirs 不能与 incoming_dirs 相同")
            # incomplete 可以位于 incoming 之下（常见布局），但 incoming 不能位于 incomplete 之下。
            if paths_overlap(inc, sub) and _norm_parts(inc) != _norm_parts(sub):
                inc_n, sub_n = _norm_parts(inc), _norm_parts(sub)
                if inc_n[:len(sub_n)] == sub_n:  # incoming 在 incomplete 里面 → 整目录会被隔离
                    raise ConfigError("incoming_dirs 不能位于 incomplete_dirs 之下")

    return {
        "enabled": enabled,
        "auto_from_downloads": auto,
        "incoming_dirs": incoming,
        "incomplete_dirs": incomplete,
        "library_dir": library,
        "folder_template": folder_template,
        "file_template": file_template,
        "mode": mode,
        "move_enabled": move_enabled,
        "cross_device_policy": cross,
        "conflict_policy": conflict,
        "settle_seconds": _int_range("settle_seconds", data.get("settle_seconds"), 1, 86400),
        "grace_seconds": _int_range("grace_seconds", data.get("grace_seconds"), 0, 86400),
        "routing_rules": _normalize_rules(data.get("routing_rules")),
        "write_nfo": _bool(data.get("write_nfo"), True),
        "write_poster": _bool(data.get("write_poster"), True),
        "write_extrafanart": _bool(data.get("write_extrafanart"), True),
        "max_attempts": _int_range("max_attempts", data.get("max_attempts"), 1, 10),
        "scan_interval_minutes": _int_range("scan_interval_minutes", data.get("scan_interval_minutes"), 1, 1440),
    }


def public_organize_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    return copy.deepcopy(normalize_organize_settings(settings))
