"""本地整理规划：命名模板渲染、特征分流规则与安全目标路径。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import numbers
from .organize_config import safe_segment
from .models import clean_line, clean_string_list

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".wmv", ".mov", ".m4v", ".ts", ".m2ts", ".rmvb", ".rm",
    ".flv", ".mpg", ".mpeg", ".vob", ".webm", ".mts", ".iso",
}
_RES_MAP = {"4K": "4K", "2160P": "4K", "UHD": "4K", "1080P": "1080P", "FHD": "1080P",
            "720P": "720P", "8K": "8K"}


class PlanError(Exception):
    """整理规划失败（错误码可安全返回 API）。"""


def _context(meta: Dict[str, Any], version_tags: Dict[str, Any], number: str) -> Dict[str, str]:
    title = clean_line(meta.get("title") or meta.get("title_zh") or meta.get("title_ja") or "", 300)
    release = numbers.normalize_release_date(meta.get("release_date"))
    actors = clean_string_list(meta.get("actors"), limit=4, item_limit=120)
    tags = clean_string_list(meta.get("tags"), limit=6, item_limit=120)
    return {
        "number": number,
        "title": title,
        "year": release[:4] if release else "",
        "date": release,
        "studio": clean_line(meta.get("studio"), 120),
        "series": clean_line(meta.get("series"), 120),
        "actors": ", ".join(actors),
        "tags": " ".join(tags),
        "version": version_text(version_tags),
    }


def version_text(version_tags: Any) -> str:
    if not isinstance(version_tags, dict):
        return ""
    parts: List[str] = []
    resolution = str(version_tags.get("resolution") or "").strip().upper()
    if resolution:
        parts.append(resolution)
    if version_tags.get("is_zh_sub"):
        parts.append("中字")
    if version_tags.get("uncensored"):
        parts.append("无码")
    part_no = str(version_tags.get("part_no") or "").strip()
    if part_no:
        parts.append(f"CD{part_no}")
    return " ".join(parts)


def render_template(template: str, context: Dict[str, Any], *, number: str, limit: int = 120) -> str:
    """渲染模板并做单段安全清洗；最终强制包含规范番号。"""
    raw = re.sub(r"\{([^{}]*)\}", lambda match: str(context.get(match.group(1), "") or ""), str(template or ""))
    raw = re.sub(r"\s+", " ", raw).strip(" .")
    rendered = safe_segment(raw, fallback=number, limit=limit)
    if number not in rendered:
        rendered = safe_segment(f"{number} {rendered}", fallback=number, limit=limit)
    if number not in rendered:
        raise PlanError("number_missing_in_rendered_name")
    return rendered


def feature_profile(meta: Dict[str, Any], version_tags: Any) -> Dict[str, Any]:
    tags = clean_string_list((meta or {}).get("tags"), limit=80, item_limit=120)
    tags = [str(item) for item in tags]
    vt = version_tags if isinstance(version_tags, dict) else {}
    title = clean_line((meta or {}).get("title") or "", 300)
    zh = bool(vt.get("is_zh_sub")) or numbers.zh_sub_from_tags(tags, title)
    uncensored = bool(vt.get("uncensored")) or any(
        marker in tag.lower() or marker in title.lower()
        for tag in tags
        for marker in ("无码", "無碼", "uncensored", "流出", "破解")
    )
    resolution = str(vt.get("resolution") or "").strip().upper()
    if not resolution:
        joined = " ".join([*tags, title]).upper()
        for marker in ("2160P", "4K", "UHD", "1080P", "FHD", "720P", "8K"):
            if re.search(rf"(?<![A-Z0-9]){marker}(?![A-Z0-9])", joined):
                resolution = _RES_MAP.get(marker, marker)
                break
    return {
        "zhsub": bool(zh),
        "uncensored": bool(uncensored),
        "resolution": resolution,
        "part_no": str(vt.get("part_no") or ""),
        "tags": tags,
        "title": title,
    }


def rule_matches(rule: Dict[str, Any], profile: Dict[str, Any], size_bytes: int = 0) -> bool:
    if not isinstance(rule, dict) or not rule.get("enabled", True):
        return False
    when = rule.get("when") if isinstance(rule.get("when"), dict) else {}
    if not when:
        return False
    for key, expected in when.items():
        if key in ("zhsub", "uncensored"):
            if bool(profile.get(key)) != bool(expected):
                return False
        elif key == "resolution":
            wanted = expected if isinstance(expected, (list, tuple)) else [expected]
            wanted = {str(item or "").strip().upper() for item in wanted if str(item or "").strip()}
            if str(profile.get("resolution") or "").upper() not in wanted:
                return False
        elif key == "tags_any":
            wanted = expected if isinstance(expected, (list, tuple)) else [expected]
            haystack = [str(tag).casefold() for tag in (profile.get("tags") or [])]
            if not any(
                str(item or "").strip()
                and any(str(item).strip().casefold() in tag for tag in haystack)
                for item in wanted
            ):
                return False
        elif key in ("size_min_mb", "size_max_mb"):
            if not size_bytes or size_bytes <= 0:
                return False
            mb = float(size_bytes) / (1024.0 * 1024.0)
            if key == "size_min_mb" and mb < float(expected):
                return False
            if key == "size_max_mb" and mb > float(expected):
                return False
        else:
            return False
    return True


def choose_route(rules: Any, profile: Dict[str, Any], size_bytes: int = 0) -> Tuple[str, Optional[int]]:
    for index, rule in enumerate(rules or []):
        if rule_matches(rule, profile, size_bytes):
            return str(rule.get("to") or "").strip("/"), index
    return "", None


def plan_target(meta: Dict[str, Any], version_tags: Any, settings: Dict[str, Any],
                source_name: str, *, size_bytes: int = 0) -> Dict[str, Any]:
    """生成整理目标（相对路径）；不访问文件系统。"""
    parsed = numbers.parse_number((meta or {}).get("number"))
    if not parsed.matched:
        raise PlanError("invalid_number")
    number = parsed.display_number
    suffix = Path(str(source_name or "")).suffix.lower()
    if suffix not in VIDEO_EXTENSIONS:
        raise PlanError("unsupported_video_extension")
    context = _context(meta or {}, version_tags if isinstance(version_tags, dict) else {}, number)
    folder = render_template(str(settings.get("folder_template") or "{number}"), context, number=number, limit=100)
    file_stem = render_template(str(settings.get("file_template") or "{number}"), context, number=number, limit=120)
    profile = feature_profile(meta or {}, version_tags)
    subdir, route_index = choose_route(settings.get("routing_rules") or [], profile, size_bytes)
    rel_dir = folder if not subdir else f"{folder}/{subdir}"
    video_name = f"{file_stem}{suffix}"
    if number not in folder or number not in file_stem:
        raise PlanError("number_missing_in_rendered_name")
    return {
        "number": number,
        "key": parsed.key,
        "folder": folder,
        "subdir": subdir,
        "route_index": route_index,
        "file_stem": file_stem,
        "file_name": video_name,
        "relative_dir": rel_dir,
        "relative_video": f"{rel_dir}/{video_name}",
        "profile": profile,
    }
