"""番号解析与规范化（刮削核心独立实现）。

规范口径与插件既有台账保持一致：
- 展示番号：``前缀-数字``（数字不足 3 位补零），FC2 为 ``FC2-PPV-<数字>``；
- 规范键：大写字母数字，去掉数字段前导零，FC2 为 ``FC2PPV<数字>``；
- 版本后缀（中字、流出/无码、4K、CD1 等）解析到 ``version_tags``，不进入规范键。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Optional

_MEDIA_EXT = re.compile(r"\.(?:iso|mp4|mkv|avi|wmv|mov|m4v|ts|rmvb|rm|flv|mpg|mpeg|strm)$", re.I)
_SITE_PREFIX = re.compile(r"^\s*(?:\[[^\]]{1,60}\]|\([^)]{1,60}\)|【[^】]{1,60}】)\s*")
_DOMAIN_PREFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{2,60}\.[A-Za-z]{2,10}[@_\-]+")
_FC2 = re.compile(r"^FC2[-_\s]*PPV?[-_\s]*(\d{3,8})(?=$|[-_.\s\[(（])", re.I)
_PATTERNS = (
    # SSIS-001 / MIDV-946（字母前缀 + 分隔符 + 数字）
    (re.compile(r"^([A-Za-z]{2,8})-(\d{2,6})(?=$|[-_.\s\[(（])"), "std"),
    # 200GANA-1234（数字前缀 + 字母 + 分隔符 + 数字）
    (re.compile(r"^(\d{2,4}[A-Za-z]{2,6})-(\d{2,6})(?=$|[-_.\s\[(（])"), "std"),
    # T28-123（单字母 + 两位数字）
    (re.compile(r"^([A-Za-z]\d{2})-(\d{2,6})(?=$|[-_.\s\[(（])"), "std"),
    # SSIS001 / ssis001（无分隔符）
    (re.compile(r"^([A-Za-z]{2,8})(\d{2,6})(?=$|[-_.\s\[(（]|[A-Za-z](?=$|[-_.\s]))"), "std"),
)

_TAG_WORD = re.compile(
    r"(?<![A-Za-z0-9])(UC|UNCENSORED|LEAK|CN|CHS|CHT|SUB|SUBBED|C|4K|8K|2160P|1080P|720P|FHD|UHD|HD|"
    r"CD\d{1,2}|PART\d{1,2}|DISC\d{1,2})(?![A-Za-z0-9])",
    re.I,
)
_ZH_MARKERS = ("中字", "中文字幕", "中文", "简中", "繁中", "中文字幕版")
_UNCENSORED_MARKERS = ("无码", "無碼", "uncensored", "流出", "破解", "ai破解", "leak")
_RES_MAP = {"4k": "4K", "2160p": "4K", "uhd": "4K", "1080p": "1080P", "fhd": "1080P", "720p": "720P", "8k": "8K"}
_PART_RE = re.compile(r"(?:^|[-_.\s])(?:CD|PART|DISC)\s*(\d{1,2})(?=$|[-_.\s])", re.I)


@dataclass
class ParsedNumber:
    raw: str = ""
    display_number: str = ""
    key: str = ""
    matched: bool = False
    version_tags: Dict[str, object] = field(default_factory=dict)


def _strip_prefixes(text: str) -> str:
    while True:
        before = text
        text = _SITE_PREFIX.sub("", text)
        text = _DOMAIN_PREFIX.sub("", text)
        text = text.strip()
        if text == before:
            return text


def _tags_from_text(text: str, tail: str = "") -> Dict[str, object]:
    tags: Dict[str, object] = {}
    lower = f" {text.lower()} "
    if any(marker in text for marker in _ZH_MARKERS) or "简中" in text or "繁中" in text:
        tags["is_zh_sub"] = True
    for word in _TAG_WORD.findall(tail):
        upper = word.upper()
        if upper == "C" or upper in ("CN", "CHS", "CHT", "SUB", "SUBBED"):
            if upper == "C" and not re.search(r"[-_.\s]C(?=$|[-_.\s])", tail):
                continue
            tags["is_zh_sub"] = True
        elif upper in ("UC", "UNCENSORED", "LEAK"):
            tags["uncensored"] = True
        elif upper.lower() in _RES_MAP:
            tags["resolution"] = _RES_MAP[upper.lower()]
        else:
            part = re.fullmatch(r"(?:CD|PART|DISC)(\d{1,2})", upper)
            if part and int(part.group(1)) >= 1:
                tags["part_no"] = str(int(part.group(1)))
    if _ZH_MARKERS[0] in text:
        tags["is_zh_sub"] = True
    if any(marker in lower for marker in _UNCENSORED_MARKERS):
        tags["uncensored"] = True
    for marker, value in ((" 4k ", "4K"), (" 2160p ", "4K"), (" 1080p ", "1080P"), (" 720p ", "720P"), (" 8k ", "8K")):
        if marker in lower:
            tags.setdefault("resolution", value)
    part = _PART_RE.search(text)
    if part:
        tags["part_no"] = str(int(part.group(1)))
    return tags


def parse_number(raw_text: object) -> ParsedNumber:
    """从番号、文件名或标题开头解析规范番号与版本标签；无法识别时 ``matched=False``。"""
    raw = "" if raw_text is None else str(raw_text)
    parsed = ParsedNumber(raw=raw)
    text = raw.strip().replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not text:
        return parsed
    text = _strip_prefixes(text)
    text = _MEDIA_EXT.sub("", text).strip()
    if not text:
        return parsed

    fc2 = _FC2.match(text)
    if fc2:
        digits = fc2.group(1)
        parsed.display_number = f"FC2-PPV-{int(digits)}"
        parsed.key = f"FC2PPV{int(digits)}"
        parsed.matched = True
        parsed.version_tags = _tags_from_text(text, text[fc2.end():])
        return parsed

    for pattern, _kind in _PATTERNS:
        hit = pattern.match(text)
        if not hit:
            continue
        prefix, digits = hit.group(1).upper(), hit.group(2)
        if len(digits) > 6:
            continue
        display_digits = digits.zfill(3) if len(digits) < 3 else digits
        parsed.display_number = f"{prefix}-{display_digits}"
        parsed.key = f"{prefix}{int(digits)}"
        parsed.matched = True
        parsed.version_tags = _tags_from_text(text, text[hit.end():])
        return parsed
    return parsed


def key_of(raw_text: object) -> str:
    """返回规范键；解析不出时退回大写字母数字串（绝不返回 None）。"""
    parsed = parse_number(raw_text)
    if parsed.matched:
        return parsed.key
    return re.sub(r"[^A-Z0-9]", "", str(raw_text or "").upper())


def same_number(left: object, right: object) -> bool:
    """严格同号：两边都必须能解析出番号且规范键相等。"""
    a, b = parse_number(left), parse_number(right)
    return bool(a.matched and b.matched and a.key == b.key)


def zh_sub_from_tags(tags: object = None, text: object = "") -> bool:
    """元数据标签或文件名/标题是否表明中文字幕。"""
    values = []
    if isinstance(tags, (list, tuple, set)):
        values = [str(item) for item in tags]
    elif isinstance(tags, str):
        values = [tags]
    joined = " ".join(values)
    if any(marker in joined for marker in _ZH_MARKERS):
        return True
    if re.search(r"(?i)(?:^|[\s._\-\[(])(?:中字|中文字幕|简中|繁中|chs|cht|cnsub)(?:$|[\s._\-\])])", joined):
        return True
    parsed = parse_number(text)
    return bool(parsed.matched and parsed.version_tags.get("is_zh_sub"))


def normalize_release_date(value: object) -> str:
    """把常见日期写法收敛为 Emby 接受的 ``YYYY-MM-DD``；认不出返回空串。"""
    text = str(value or "").strip()
    if not text:
        return ""
    hit = re.search(r"(19\d{2}|20\d{2})[\-/年.](\d{1,2})[\-/月.](\d{1,2})", text)
    if not hit:
        return ""
    year, month, day = int(hit.group(1)), int(hit.group(2)), int(hit.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def runtime_minutes(value: object) -> int:
    """把 147 / "147" / "147分鐘" / "PT2H27M" / "2小时27分" 收敛为分钟数（0..900）。"""
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        number = int(value)
        return max(0, min(number, 900))
    text = str(value or "").strip()
    if not text:
        return 0
    iso = re.search(r"PT(?:(\d+)H)?(?:(\d+)M)?", text, re.I)
    if iso:
        minutes = int(iso.group(1) or 0) * 60 + int(iso.group(2) or 0)
        return max(0, min(minutes, 900))
    zh = re.search(r"(?:(\d+)\s*(?:小时|小時|h))?\s*(?:(\d+)\s*(?:分钟|分鐘|分|m))?", text, re.I)
    if zh and (zh.group(1) or zh.group(2)):
        minutes = int(zh.group(1) or 0) * 60 + int(zh.group(2) or 0)
        if minutes:
            return min(minutes, 900)
    digits = re.search(r"\d+", text)
    if not digits:
        return 0
    return max(0, min(int(digits.group(0)), 900))


def evidence_number(raw_text: object) -> Optional[str]:
    """返回能解析出的展示番号（用于标题/文件名提示），解析不出返回 None。"""
    parsed = parse_number(raw_text)
    return parsed.display_number if parsed.matched else None
