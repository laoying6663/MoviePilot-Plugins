"""下载完成判定：临时后缀隔离、未完成目录隔离、两次稳定性观察与完成信号宽限期。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .planner import VIDEO_EXTENSIONS

TEMP_SUFFIXES = (
    ".part", ".!qb", ".!ut", ".downloading", ".aria2", ".crdownload", ".tmp", ".temp",
    ".partial", ".opdownload", ".bc!", ".xltd", ".td", ".dwl", ".dwl2", ".qdl", ".download",
    ".utemp",
)
TEMP_MARKERS = (".part.", ".download.", ".tmp.", ".__temp__")
IGNORED_SIDECAR_EXT = {
    ".srt", ".ass", ".ssa", ".vtt", ".sup", ".sub", ".nfo", ".txt", ".jpg", ".jpeg", ".png",
    ".webp", ".nzb", ".torrent",
}
IDENTITY_KEYS = ("dev", "ino", "size", "mtime_ns", "ctime_ns")
CORE_IDENTITY_KEYS = ("dev", "ino", "size", "mtime_ns")


def _normcase(path: Any) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(str(path))))


def lexical_within(path: Any, root: Any) -> bool:
    """词法上 path 是否位于 root 之内（含相等），不解析符号链接。"""
    if not root or not path:
        return False
    try:
        p, r = _normcase(path), _normcase(root)
        return os.path.commonpath([p, r]) == r
    except (ValueError, OSError):
        return False


def resolve_within(path: Any, root: Any) -> bool:
    """解析符号链接后是否仍位于 root 之内。"""
    try:
        p = os.path.normcase(str(Path(path).resolve(strict=False)))
        r = os.path.normcase(str(Path(root).resolve(strict=False)))
        return os.path.commonpath([p, r]) == r
    except (ValueError, OSError, RuntimeError):
        return False


def is_temporary_name(name: Any) -> bool:
    lower = str(name or "").strip().lower()
    if not lower:
        return True
    if lower.endswith("~"):
        return True
    if any(lower.endswith(suffix) for suffix in TEMP_SUFFIXES):
        return True
    if any(marker in lower for marker in TEMP_MARKERS):
        return True
    return False


def is_video_name(name: Any) -> bool:
    if is_temporary_name(name):
        return False
    return Path(str(name or "")).suffix.lower() in VIDEO_EXTENSIONS


def identity_from_stat(stat: Any) -> Dict[str, int]:
    """从 stat/fstat 结果构造文件身份（用于从实际写入句柄记录目标，不按路径二次读取）。"""
    ctime_ns = getattr(stat, "st_ctime_ns", None)
    if ctime_ns is None:
        ctime_ns = int(getattr(stat, "st_ctime", 0) * 1_000_000_000)
    return {
        "dev": int(getattr(stat, "st_dev", 0)),
        "ino": int(getattr(stat, "st_ino", 0)),
        "size": int(getattr(stat, "st_size", 0)),
        "mtime_ns": int(getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))),
        "ctime_ns": int(ctime_ns),
    }


def file_identity(path: Any) -> Optional[Dict[str, int]]:
    """文件身份（不跟随符号链接的目标）；失败返回 None。"""
    try:
        stat = os.stat(path, follow_symlinks=False)
    except OSError:
        return None
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    return identity_from_stat(stat)


def same_identity(left: Any, right: Any) -> bool:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    try:
        return all(int(left.get(key)) == int(right.get(key)) for key in IDENTITY_KEYS)
    except (TypeError, ValueError):
        return False


def same_core_identity(left: Any, right: Any) -> bool:
    """恢复/冲突判定用：忽略 ctime（rename 等元数据操作可能更新 ctime）。"""
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    try:
        return all(int(left.get(key)) == int(right.get(key)) for key in CORE_IDENTITY_KEYS)
    except (TypeError, ValueError):
        return False


def _identity_dict(stat_or_identity: Any) -> Dict[str, int]:
    if isinstance(stat_or_identity, dict):
        return {key: int(stat_or_identity.get(key, 0)) for key in IDENTITY_KEYS}
    return dict(stat_or_identity)


def _under_any(path: Any, roots: Iterable[Any], *, real: bool = False) -> bool:
    check = resolve_within if real else lexical_within
    return any(check(path, root) for root in (roots or []) if root)


def _readable(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            head = handle.read(1)
            if not head:
                return False
            handle.seek(0, os.SEEK_END)
            return handle.tell() > 0
    except OSError:
        return False


def detect_completion(path: Any, *, incoming_dirs: Iterable[Any], incomplete_dirs: Iterable[Any] = (),
                      observation: Optional[Dict[str, Any]] = None, now: float,
                      settle_seconds: float = 60, grace_seconds: float = 0,
                      finished_at: Optional[float] = None, download_active: bool = False) -> Dict[str, Any]:
    """判定一个候选视频是否完成；返回状态、原因、身份与新观察值。

    完成要求同时满足：位于收件目录、不在未完成目录、非临时/符号链接文件名、可读且非空、
    同一文件身份（dev/ino/size/mtime_ns/ctime_ns）连续保持至少 settle_seconds，
    且若带完成时间信号则已过 grace_seconds。绝不把 mtime 本身当作完成证据。
    """
    src = Path(str(path or ""))
    result: Dict[str, Any] = {
        "state": "waiting",
        "reason": "",
        "path": str(src),
        "identity": None,
        "observation": None,
        "size": 0,
        "retry_at": 0.0,
    }
    incoming = list(incoming_dirs or [])
    incomplete = list(incomplete_dirs or [])
    if not incoming or not _under_any(src, incoming):
        result.update(state="outside", reason="not_in_incoming")
        return result
    if not _under_any(src, incoming, real=True):
        # 父目录符号链接指向收件目录之外：不能靠词法前缀混进整理范围。
        result.update(state="quarantine", reason="resolved_outside_incoming")
        return result
    if _under_any(src, incomplete) or _under_any(src, incomplete, real=True):
        result.update(state="quarantine", reason="incomplete_dir")
        return result
    if is_temporary_name(src.name):
        result.update(state="quarantine", reason="temporary_name")
        return result
    if src.is_symlink():
        result.update(state="quarantine", reason="symlink")
        return result
    if src.suffix.lower() in IGNORED_SIDECAR_EXT:
        result.update(state="outside", reason="sidecar_file")
        return result
    if src.suffix.lower() not in VIDEO_EXTENSIONS:
        result.update(state="outside", reason="not_video")
        return result
    if not src.exists():
        result.update(state="invalid", reason="missing")
        return result
    if not src.is_file():
        result.update(state="invalid", reason="not_a_file")
        return result

    identity = file_identity(src)
    if not identity:
        result.update(state="waiting", reason="stat_failed", retry_at=float(now) + 2.0)
        return result
    result["identity"] = identity
    result["size"] = identity["size"]
    if identity["size"] <= 0:
        result.update(state="waiting", reason="empty_file", retry_at=float(now) + 2.0)
        return result
    if not _readable(src):
        result.update(state="waiting", reason="not_readable", retry_at=float(now) + 2.0)
        return result
    if download_active:
        result.update(state="waiting", reason="download_active", retry_at=float(now) + 5.0)
        return result

    grace_end = 0.0
    if finished_at is not None:
        try:
            grace_end = float(finished_at) + max(0.0, float(grace_seconds or 0))
        except (TypeError, ValueError):
            grace_end = 0.0
    grace_pending = grace_end > float(now)

    prev = observation if isinstance(observation, dict) else None
    prev_identity = _identity_dict(prev.get("identity")) if prev and isinstance(prev.get("identity"), dict) else None
    prev_since = 0.0
    if prev_identity:
        try:
            prev_since = float(prev.get("since") or 0)
        except (TypeError, ValueError):
            prev_since = 0.0
    changed = False
    if prev_identity and same_identity(prev_identity, identity) and prev_since > 0:
        since = prev_since
        reason_prefix = ""
    else:
        since = float(now)
        changed = bool(prev_identity)
        reason_prefix = "file_changed" if changed else "needs_settle"
        if prev_identity is None:
            reason_prefix = ""
    new_obs = {"identity": dict(identity), "since": since, "last_seen": float(now)}
    result["observation"] = new_obs
    settle_end = since + max(0.0, float(settle_seconds or 0))
    if grace_pending or changed or float(now) < settle_end:
        if grace_pending and grace_end >= settle_end:
            reason = "grace_period" if not changed else "file_changed"
            retry_at = grace_end
        elif changed:
            reason = "file_changed"
            retry_at = settle_end
        elif float(now) < settle_end:
            reason = "settling"
            retry_at = max(settle_end, grace_end) if grace_pending else settle_end
        else:
            reason = "grace_period"
            retry_at = grace_end
        result.update(state="waiting", reason=reason, retry_at=float(retry_at))
        return result
    result.update(state="stable", reason="stable", retry_at=0.0)
    return result


def scan_video_files(incoming_dirs: Iterable[Any], incomplete_dirs: Iterable[Any] = (), *,
                     max_files: int = 500) -> Dict[str, Any]:
    """遍历收件目录下的候选视频（跳过未完成目录/符号链接目录/临时文件）。"""
    files: List[Path] = []
    errors: List[Dict[str, str]] = []
    seen = set()
    incomplete = [str(root) for root in (incomplete_dirs or []) if root]
    for root_text in (incoming_dirs or []):
        if not root_text:
            continue
        root = Path(str(root_text))
        if root.is_symlink() or not root.is_dir():
            errors.append({"path": str(root), "error": "incoming_not_directory"})
            continue
        for current, dirs, names in os.walk(root, topdown=True, followlinks=False):
            current_path = Path(current)
            kept = []
            for dirname in sorted(dirs):
                child = current_path / dirname
                if child.is_symlink():
                    continue
                if _under_any(child, incomplete) or _under_any(child, incomplete, real=True):
                    continue
                kept.append(dirname)
            dirs[:] = kept
            for name in sorted(names):
                if len(files) >= max_files:
                    break
                if not is_video_name(name):
                    continue
                candidate = current_path / name
                marker = _normcase(candidate)
                if marker in seen:
                    continue
                seen.add(marker)
                files.append(candidate)
            if len(files) >= max_files:
                break
    return {"files": files, "errors": errors}
