"""MoviePilot 目录配置读取与 AV 目录绑定推导（只读宿主配置，不写宿主数据）。

宿主配置来源优先 `app.db.oper.systemconfig.SystemConfigOper` + `SystemConfigKey.Directories`，
读不到时回退 `app.application.directory.DirectoryHelper.get_dirs()`；两者都不可用（单测 / 旧宿主）
返回空表，插件退回旧的手填路径配置。
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

DEFAULT_DOWNLOAD_SUBDIR = "成人"
DEFAULT_LIBRARY_SUBDIR = "AV"
DIRECTORY_TOKEN_PREFIX = "idx:"
PATH_TOKEN_PREFIX = "dir:"


class BindingError(ValueError):
    """目录绑定配置非法（错误文本可安全返回 API）。"""



def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _split_file_uri(value: Any) -> Tuple[str, str]:
    """拆出存储实例与路径；`local:/x`、`C:/x` 与普通 `/x` 都归到本地。"""
    raw = _text(value).replace("\\", "/")
    if not raw:
        return "local", ""
    if re.match(r"^[A-Za-z]:/", raw):
        return "local", raw
    if ":" in raw:
        prefix, rest = raw.split(":", 1)
        if prefix and re.fullmatch(r"[A-Za-z0-9._-]+", prefix):
            return prefix.lower(), rest
    return "local", raw


def _path_text(value: Any) -> str:
    _, raw = _split_file_uri(value)
    if not raw:
        return ""
    return raw.rstrip("/") if raw != "/" else raw


def normalize_subdir(value: Any, default: str, field: str = "subdir") -> str:
    """规范化 AV 子目录：允许相对多级目录或空串（根），拒绝绝对路径与 `..`。"""
    if value is None:
        return default
    text = str(value).strip().replace("\\", "/")
    if not text:
        return ""
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise BindingError(f"{field} 必须是相对子目录")
    parts: List[str] = []
    for part in text.split("/"):
        piece = part.strip()
        if not piece or piece == ".":
            continue
        if piece == ".." or re.search(r"[\x00-\x1f<>:\"|?*]", piece):
            raise BindingError(f"{field} 含非法路径片段")
        parts.append(piece)
    if len(parts) > 8:
        raise BindingError(f"{field} 层级过深")
    return "/".join(parts)


def normalize_binding(raw: Any) -> Dict[str, Any]:
    """归一目录绑定配置；非法子目录回退默认值并记入 warnings，不抛给调用方。"""
    data = raw if isinstance(raw, dict) else {}
    warnings: List[str] = []
    try:
        download_subdir = normalize_subdir(
            data.get("av_download_subdir", DEFAULT_DOWNLOAD_SUBDIR),
            DEFAULT_DOWNLOAD_SUBDIR,
            "av_download_subdir",
        )
    except BindingError as error:
        warnings.append(str(error))
        download_subdir = DEFAULT_DOWNLOAD_SUBDIR
    try:
        library_subdir = normalize_subdir(
            data.get("av_library_subdir", DEFAULT_LIBRARY_SUBDIR),
            DEFAULT_LIBRARY_SUBDIR,
            "av_library_subdir",
        )
    except BindingError as error:
        warnings.append(str(error))
        library_subdir = DEFAULT_LIBRARY_SUBDIR
    raw_value = data.get("mp_directory", "auto")
    if raw_value is None:
        raw_value = "auto"
    raw_dir = _text(raw_value)
    if raw_dir.lower() in ("off", "none", "关闭"):
        raw_dir = ""
    return {
        "mp_directory": raw_dir,
        "av_download_subdir": download_subdir,
        "av_library_subdir": library_subdir,
        "warnings": warnings,
    }


def _clean_root(value: str) -> str:
    return value.rstrip("/") if value != "/" else value


def _entry_token(download_path: str, library_path: str, index: int) -> str:
    """稳定目录标识：优先用下载根与媒体库根路径，顺序变化也不会绑错盘。"""
    download = _clean_root(download_path)
    library = _clean_root(library_path)
    if download and library:
        return f"{PATH_TOKEN_PREFIX}{download}|{library}"
    return f"{DIRECTORY_TOKEN_PREFIX}{index}"


def _normalize_directory(obj: Any, index: int) -> Optional[Dict[str, Any]]:
    if obj is None:
        return None
    storage_raw = _text(_field(obj, "storage", "") or "local").lower()
    lib_storage_raw = _text(_field(obj, "library_storage", "") or storage_raw or "local").lower()
    download_storage, download_path = _split_file_uri(_field(obj, "download_path", ""))
    library_storage, library_path = _split_file_uri(_field(obj, "library_path", ""))
    if download_storage == "local" and storage_raw and storage_raw != "local":
        # 路径本身无前缀时以字段声明的 storage 为准
        download_storage = storage_raw
    if library_storage == "local" and lib_storage_raw and lib_storage_raw != "local":
        library_storage = lib_storage_raw
    name = _text(_field(obj, "name", ""))
    local = download_storage == "local" and library_storage == "local"
    return {
        "index": index,
        "token": _entry_token(download_path, library_path, index),
        "name": name,
        "label": name or f"目录{index + 1}",
        "downloadPath": _clean_root(download_path),
        "libraryPath": _clean_root(library_path),
        "transferType": _text(_field(obj, "transfer_type", "")).lower(),
        "storage": download_storage or "local",
        "libraryStorage": library_storage or "local",
        "local": bool(local),
        "priority": _field(obj, "priority", 0) or 0,
        "mediaType": _text(_field(obj, "media_type", "")),
        "monitorType": _text(_field(obj, "monitor_type", "")),
    }


def _default_loader() -> Any:
    """读取 MoviePilot 目录配置（只读）；宿主不可用时返回 None。"""
    try:
        from app.db.oper.systemconfig import SystemConfigOper
        from app.schemas.types import SystemConfigKey

        value = SystemConfigOper().get(SystemConfigKey.Directories)
        if value is not None:
            return value
    except Exception:
        pass
    try:
        from app.application.directory import DirectoryHelper

        return DirectoryHelper.get_dirs()
    except Exception:
        return None


def load_directories(loader: Optional[Callable[[], Any]] = None) -> List[Dict[str, Any]]:
    """返回归一后的 MP 目录清单（保持宿主配置顺序，索引与 MP 界面顺序一致）。"""
    try:
        raw = loader() if callable(loader) else _default_loader()
    except Exception:
        raw = None
    if isinstance(raw, dict):
        raw = list(raw.values())
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[Dict[str, Any]] = []
    for index, item in enumerate(raw):
        normalized = _normalize_directory(item, index)
        if normalized is not None:
            out.append(normalized)
    return out


def public_directory(entry: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(entry, dict):
        return None
    return {key: value for key, value in entry.items() if key != "raw"}


def _norm_path(value: Any) -> Tuple[str, ...]:
    text = _text(value).replace("\\", "/")
    text = re.sub(r"/+", "/", text).rstrip("/")
    drive = ""
    match = re.match(r"^([A-Za-z]):/?(.*)$", text)
    if match:
        drive = match.group(1).lower()
        text = match.group(2)
    parts = [part.lower() for part in text.split("/") if part]
    return (drive, *parts)


def _path_within(child: str, root: str) -> bool:
    c, r = _norm_path(child), _norm_path(root)
    return bool(c and r) and len(c) >= len(r) and c[: len(r)] == r


def _paths_overlap(left: str, right: str) -> bool:
    a, b = _norm_path(left), _norm_path(right)
    if not a or not b:
        return False
    shorter = min(len(a), len(b))
    return a[:shorter] == b[:shorter]


def _parts(value: Any) -> Tuple[str, ...]:
    return tuple(part for part in _norm_path(value) if part)


def _common_prefix_len(left: Tuple[str, ...], right: Tuple[str, ...]) -> int:
    count = 0
    for a, b in zip(left, right):
        if a != b:
            break
        count += 1
    return count


def _auto_match(directories: List[Dict[str, Any]], hints: Iterable[str]) -> Optional[Dict[str, Any]]:
    """按旧下载/整理路径匹配本地目录根（优先包含关系，其次同父目录近似）。"""
    candidates: List[Tuple[int, int, int, Dict[str, Any]]] = []
    for hint in hints:
        text = _text(hint)
        hint_parts = _parts(text)
        if not hint_parts:
            continue
        for entry in directories:
            if not entry.get("local"):
                continue
            roots = [root for root in (entry.get("downloadPath"), entry.get("libraryPath")) if root]
            for root in roots:
                root_parts = _parts(root)
                if not root_parts:
                    continue
                if _path_within(text, root):
                    candidates.append((2, len(root_parts), -int(entry.get("index") or 0), entry))
                    continue
                common = _common_prefix_len(hint_parts, root_parts)
                # 旧路径与目录根同父级（如 /x/qb下载2/成人 与 /x/qb下载2/download）也算命中
                if (
                    common >= max(2, len(root_parts) - 1)
                    and common >= max(1, len(hint_parts) - 1)
                ):
                    candidates.append((1, common, -int(entry.get("index") or 0), entry))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def directory_options(directories: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """给配置页/设置台用的目录选项（只含本地目录，保留 MP 顺序与索引）。"""
    dirs = list(directories) if directories is not None else load_directories()
    out: List[Dict[str, Any]] = []
    for entry in dirs:
        if not entry.get("local"):
            continue
        download_path = entry.get("downloadPath") or "未配置"
        library_path = entry.get("libraryPath") or "未配置"
        out.append({
            "value": entry.get("token", ""),
            "title": f"{entry.get('label')}：{download_path} → {library_path}",
            "index": entry.get("index", 0),
            "name": entry.get("name", ""),
            "label": entry.get("label", ""),
            "downloadPath": entry.get("downloadPath", ""),
            "libraryPath": entry.get("libraryPath", ""),
            "transferType": entry.get("transferType", ""),
        })
    return out


def select_directory(directories: List[Dict[str, Any]], token: Any,
                     hint_paths: Optional[Iterable[str]] = None,
                     hint_download_path: str = "") -> Tuple[Optional[Dict[str, Any]], str]:
    """按 token / 名称 / 路径 / 自动匹配挑选目录，返回 `(entry, matched_by)`。"""
    text = _text(token)
    dirs = list(directories or [])
    if not text or text.lower() == "auto":
        hints = [str(item or "") for item in (hint_paths or [])]
        if hint_download_path:
            hints.append(str(hint_download_path))
        entry = _auto_match(dirs, hints)
        if entry is not None:
            return entry, "auto"
        return None, ("auto_miss" if text else "")
    if text.startswith(PATH_TOKEN_PREFIX):
        raw = text[len(PATH_TOKEN_PREFIX):]
        parts = raw.split("|", 1)
        if len(parts) == 2:
            download, library = _norm_path(parts[0]), _norm_path(parts[1])
            for entry in dirs:
                if (download == _norm_path(entry.get("downloadPath"))
                        and library == _norm_path(entry.get("libraryPath"))):
                    return entry, "path"
        return None, "not_found"
    if text.startswith(DIRECTORY_TOKEN_PREFIX):
        suffix = text[len(DIRECTORY_TOKEN_PREFIX):].strip()
        if suffix.isdigit():
            index = int(suffix)
            for entry in dirs:
                if int(entry.get("index") or 0) == index:
                    return entry, "index"
        return None, "not_found"
    if text.isdigit():
        index = int(text)
        for entry in dirs:
            if int(entry.get("index") or 0) == index:
                return entry, "index"
    by_name = [entry for entry in dirs if entry.get("name") == text]
    if len(by_name) == 1:
        return by_name[0], "name"
    hint_parts = _norm_path(text)
    if hint_parts:
        for entry in dirs:
            if hint_parts in (_norm_path(entry.get("downloadPath")), _norm_path(entry.get("libraryPath"))):
                return entry, "path"
    return None, "not_found"


def _join_path(root: str, subdir: str) -> str:
    base = _text(root).replace("\\", "/").rstrip("/")
    if not base:
        return ""
    if not subdir:
        return base
    return f"{base}/{subdir}"


def resolve_binding(binding: Any, *, directories: Optional[List[Dict[str, Any]]] = None,
                    hint_paths: Optional[Iterable[str]] = None,
                    hint_download_path: str = "") -> Dict[str, Any]:
    """解析目录绑定，产出推导的下载目录与整理库目录（不访问文件系统）。"""
    config = normalize_binding(binding)
    dirs = list(directories) if directories is not None else load_directories()
    entry: Optional[Dict[str, Any]] = None
    matched_by = ""
    if config["mp_directory"]:
        entry, matched_by = select_directory(
            dirs, config["mp_directory"], hint_paths=hint_paths, hint_download_path=hint_download_path,
        )
    result: Dict[str, Any] = {
        "config": {
            "mp_directory": config["mp_directory"],
            "av_download_subdir": config["av_download_subdir"],
            "av_library_subdir": config["av_library_subdir"],
        },
        "selected": public_directory(entry),
        "matchedBy": matched_by,
        "downloadRoot": entry.get("downloadPath", "") if entry else "",
        "libraryRoot": entry.get("libraryPath", "") if entry else "",
        "downloadDir": "",
        "libraryDir": "",
        "transferType": entry.get("transferType", "") if entry else "",
        "error": "",
        "warnings": list(config["warnings"]),
    }
    if config["mp_directory"] and entry is None:
        if matched_by != "auto_miss":
            result["error"] = "directory_not_found"
        return result
    if entry is not None and not entry.get("local"):
        result["error"] = "non_local_storage"
        return result
    if entry is not None and not entry.get("downloadPath"):
        result["error"] = "download_path_missing"
        return result
    if entry is not None and not entry.get("libraryPath"):
        result["error"] = "library_path_missing"
        return result
    if entry is not None:
        download_dir = _join_path(entry.get("downloadPath", ""), config["av_download_subdir"])
        library_dir = _join_path(entry.get("libraryPath", ""), config["av_library_subdir"])
        if download_dir and library_dir and _paths_overlap(download_dir, library_dir):
            result["error"] = "download_library_overlap"
            return result
        result["downloadDir"] = download_dir
        result["libraryDir"] = library_dir
    return result


def public_binding(binding: Any) -> Dict[str, Any]:
    """给 API/前端的状态摘要（不暴露宿主原始配置结构）。"""
    data = binding if isinstance(binding, dict) else {}
    return {
        "config": dict(data.get("config") or {}),
        "selected": public_directory(data.get("selected")),
        "matchedBy": str(data.get("matchedBy") or ""),
        "mode": str(data.get("mode") or ""),
        "active": bool(data.get("active")),
        "downloadRoot": str(data.get("downloadRoot") or ""),
        "libraryRoot": str(data.get("libraryRoot") or ""),
        "downloadDir": str(data.get("downloadDir") or ""),
        "libraryDir": str(data.get("libraryDir") or ""),
        "transferType": str(data.get("transferType") or ""),
        "error": str(data.get("error") or ""),
        "errorMessage": error_message(data.get("error")) if data.get("error") else "",
        "warnings": list(data.get("warnings") or []),
    }


ERROR_MESSAGES: Dict[str, str] = {
    "directory_not_found": "所选 MoviePilot 目录不存在或已被修改，请刷新后重新选择",
    "non_local_storage": "所选目录使用远程存储，AV 下载与整理仅支持本地存储",
    "download_path_missing": "所选 MoviePilot 目录未配置下载路径",
    "library_path_missing": "所选 MoviePilot 目录未配置媒体库路径",
    "download_library_overlap": "推导出的下载目录与整理目录重叠，请调整子目录或更换 MP 目录",
}


def error_message(code: Any) -> str:
    key = _text(code)
    return ERROR_MESSAGES.get(key, f"MP 目录绑定无效：{key}" if key else "MP 目录绑定无效")


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = _text(value).lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("", "0", "false", "no", "off", "none"):
        return False
    return False


def rule_binding(rule: Any) -> Dict[str, Any]:
    """从全局规则字典取目录绑定配置（camelCase 字段）。"""
    data = rule if isinstance(rule, dict) else {}
    return {
        "mp_directory": data.get("mpDirectory", "auto"),
        "av_download_subdir": data.get("avDownloadSubdir", DEFAULT_DOWNLOAD_SUBDIR),
        "av_library_subdir": data.get("avLibrarySubdir", DEFAULT_LIBRARY_SUBDIR),
    }


def validate_binding(raw: Any) -> Dict[str, Any]:
    """严格校验绑定配置（非法子目录抛 BindingError，供 API 保存前校验）。"""
    data = raw if isinstance(raw, dict) else {}
    value = data.get("mp_directory", data.get("mpDirectory", "auto"))
    if value is None:
        value = "auto"
    raw_dir = _text(value)
    if raw_dir.lower() in ("off", "none", "关闭"):
        raw_dir = ""
    download_raw = data.get("av_download_subdir", data.get("avDownloadSubdir", DEFAULT_DOWNLOAD_SUBDIR))
    library_raw = data.get("av_library_subdir", data.get("avLibrarySubdir", DEFAULT_LIBRARY_SUBDIR))
    return {
        "mp_directory": raw_dir,
        "av_download_subdir": normalize_subdir(download_raw, DEFAULT_DOWNLOAD_SUBDIR, "av_download_subdir"),
        "av_library_subdir": normalize_subdir(library_raw, DEFAULT_LIBRARY_SUBDIR, "av_library_subdir"),
    }


def resolve_for_rule(rule: Any, *, directories: Optional[List[Dict[str, Any]]] = None,
                     hint_paths: Optional[Iterable[str]] = None,
                     hint_download_path: str = "") -> Dict[str, Any]:
    """解析规则对应的目录绑定，并标出模式：explicit / auto / off。"""
    binding = rule_binding(rule)
    result = resolve_binding(binding, directories=directories, hint_paths=hint_paths,
                             hint_download_path=hint_download_path)
    raw_dir = str(result.get("config", {}).get("mp_directory") or "").strip()
    lowered = raw_dir.lower()
    if not raw_dir or lowered == "off":
        mode = "off"
    elif lowered == "auto":
        mode = "auto"
    else:
        mode = "explicit"
    result["mode"] = mode
    result["explicit"] = mode == "explicit"
    result["active"] = bool(mode == "explicit" and not result.get("error")
                            and result.get("downloadDir") and result.get("libraryDir"))
    return result


def resolve_save_path(rule: Any, override_save_path: Any = None,
                      storage: Optional[Dict[str, Any]] = None) -> str:
    """一次下载投递实际使用的保存目录（空串 = 交由下载器默认）。

    优先级：单次覆盖 > 高级覆盖的旧 savePath > 显式 MP 目录推导 > 旧 savePath。
    - 显式选择 MP 目录且未开启高级覆盖时，推导目录生效；绑定失效抛 BindingError，
      不会静默落回旧路径。
    - auto 仅作推荐：旧 savePath 非空时保持旧行为；旧路径为空且自动匹配成功才使用推导。
    - advancedPaths 为真且旧 savePath 非空时，旧路径覆盖推导；旧路径为空仍用推导。
    """
    if override_save_path is not None:
        return str(override_save_path).strip()
    data = rule if isinstance(rule, dict) else {}
    legacy = _text(data.get("savePath"))
    advanced = _truthy(data.get("advancedPaths"))
    info = storage if isinstance(storage, dict) else {}
    mode = str(info.get("mode") or "")
    error = str(info.get("error") or "")
    derived = _text(info.get("downloadDir"))
    if mode == "explicit":
        if advanced and legacy:
            return legacy
        if error:
            raise BindingError(error_message(error))
        return derived or legacy
    if legacy:
        return legacy
    if mode == "auto" and not error and derived:
        return derived
    return legacy


def effective_save_path(rule_save_path: Any, override_save_path: Any,
                        fallback_save_path: Any = "") -> str:
    """一次投递的保存目录：单次覆盖 > 规则手填 > MP 目录推导。"""
    if override_save_path is not None:
        value = str(override_save_path).strip()
    else:
        value = str(rule_save_path or "").strip()
    if not value:
        value = str(fallback_save_path or "").strip()
    return value
