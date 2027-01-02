"""统一元数据结构与字段级合并（刮削核心独立实现）。"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

from . import numbers

STATUS_OK = "ok"
STATUS_NOT_FOUND = "not_found"
STATUS_BLOCKED = "blocked"
STATUS_RATE_LIMITED = "rate_limited"
STATUS_ERROR = "error"
STATUS_SKIPPED = "skipped"
FAILURE_STATUSES = (STATUS_ERROR, STATUS_BLOCKED, STATUS_RATE_LIMITED)

_WS = re.compile(r"\s+")
_TAG_RE = re.compile(r"<[^>]{1,200}>")
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|apikey|access[_-]?token|token|passkey|password|passwd|secret|cookie|authorization)"
    r"(\s*[=:]\s*)([^&\s'\"<>]{2,})"
)


def clean_text(value: Any, limit: int = 4000) -> str:
    """去 HTML 标签、反转义实体、折叠空白并限制长度。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ""
    text = _html.unescape(str(value))
    text = _TAG_RE.sub(" ", text)
    text = _WS.sub(" ", text).strip()
    return text[:limit]


def clean_line(value: Any, limit: int = 300) -> str:
    return clean_text(value, limit=limit).strip(" \t\r\n-—_|")


def clean_https_url(value: Any) -> str:
    """只保留 https 绝对 URL（不带用户信息）；其他值丢弃为空串。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if text.startswith("//"):
        text = "https:" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme.lower() != "https" or not parts.hostname or parts.username or parts.password:
        return ""
    return text[:1000]


def clean_string_list(values: Any, *, limit: int = 100, item_limit: int = 200) -> List[str]:
    """字符串列表：去空、去重（忽略大小写）、保序、限长。"""
    if values is None:
        return []
    if isinstance(values, (str, bytes)):
        values = [values]
    if not isinstance(values, (list, tuple, set)):
        return []
    out: List[str] = []
    seen = set()
    for item in values:
        if isinstance(item, dict):
            item = item.get("name") or item.get("label") or item.get("title") or ""
        text = clean_line(item, item_limit)
        if not text:
            continue
        marker = text.casefold()
        if marker in seen:
            continue
        seen.add(marker)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def scrub_secrets(value: Any) -> str:
    """抹掉 URL 用户信息与常见的 key/token/cookie/authorization 键值。"""
    text = str(value or "")
    text = re.sub(r"://[^/@\s]+@", "://***@", text)
    text = _SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    return _WS.sub(" ", text).strip()


@dataclass
class FetchOutcome:
    """单源抓取结果（适配器统一返回）。"""

    source: str
    status: str
    latency_ms: int = 0
    http_status: int = 0
    error: str = ""
    record: Optional[Dict[str, Any]] = None
    host: str = ""
    url: str = ""

    def public(self, *, cached: bool = False) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "source": self.source,
            "status": self.status,
            "cached": bool(cached),
            "latencyMs": int(self.latency_ms),
            "httpStatus": int(self.http_status),
        }
        if self.error:
            out["error"] = scrub_secrets(self.error)[:240]
        if self.url:
            out["url"] = safe_log_url(self.url)
        return out


def safe_log_url(url: Any) -> str:
    """日志/API 展示用 URL：只保留 scheme://host/path，去掉查询串与用户信息。"""
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return ""
    if not parts.scheme or not parts.hostname:
        return ""
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    path = parts.path or ""
    return f"{parts.scheme}://{host}{path}"[:300]


TEXT_FIELDS = (
    "title",
    "title_zh",
    "title_ja",
    "title_en",
    "plot",
    "plot_zh",
    "plot_ja",
    "studio",
    "label",
    "series",
    "director",
    "release_date",
    "cover",
    "trailer_url",
    "source_url",
)
LIST_FIELDS = ("actors", "tags", "stills")
FIRST_NON_EMPTY_FIELDS = (
    "title",
    "title_zh",
    "title_ja",
    "title_en",
    "plot",
    "plot_zh",
    "plot_ja",
    "actors",
    "stills",
    "studio",
    "label",
    "series",
    "director",
    "release_date",
    "runtime_min",
    "cover",
    "trailer_url",
)


def normalize_record(parsed: "numbers.ParsedNumber", source: str, **fields: Any) -> Dict[str, Any]:
    """把适配器字段收敛为统一单源记录（不编造缺失字段）。"""
    record: Dict[str, Any] = {
        "number": parsed.display_number,
        "key": parsed.key,
        "source": source,
    }
    for name in TEXT_FIELDS:
        value = fields.get(name)
        if name in ("cover", "trailer_url", "source_url"):
            record[name] = clean_https_url(value)
        elif name == "release_date":
            record[name] = numbers.normalize_release_date(value)
        elif name in ("title_zh", "title_ja", "title_en"):
            record[name] = clean_line(value, 300)
        elif name in ("plot", "plot_zh", "plot_ja"):
            record[name] = clean_text(value, 4000)
        else:
            record[name] = clean_line(value, 300)
    record["runtime_min"] = numbers.runtime_minutes(fields.get("runtime_min"))
    record["actors"] = clean_string_list(fields.get("actors"), limit=80, item_limit=120)
    record["tags"] = clean_string_list(fields.get("tags"), limit=80, item_limit=120)
    record["stills"] = [
        url for url in (clean_https_url(item) for item in (fields.get("stills") or []))
        if url
    ][:100]
    # 单源主标题兜底：适配器可只给 title_ja/title_en/title_zh。
    if not record["title"]:
        record["title"] = record["title_zh"] or record["title_ja"] or record["title_en"]
    if source in ("javbus",) and record["title"] and not record["title_zh"]:
        record["title_zh"] = record["title"]
    if source in ("r18", "dmm") and record["title"] and not record["title_ja"]:
        record["title_ja"] = record["title"]
    # 保持字段顺序稳定，缓存 JSON 可读。
    ordered: Dict[str, Any] = {"number": record["number"], "key": record["key"], "source": source}
    for name in (*TEXT_FIELDS, "runtime_min", "actors", "tags", "stills"):
        ordered[name] = record.get(name, [] if name in LIST_FIELDS else (0 if name == "runtime_min" else ""))
    return ordered


def _non_empty(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    if isinstance(value, (int, float)):
        return value > 0
    return value is not None


def merge_records(
    number: "numbers.ParsedNumber",
    records: Iterable[Tuple[str, Dict[str, Any]]],
    *,
    max_stills: int = 20,
) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """按传入顺序（即来源优先级）逐字段合并；返回 ``(meta, field_sources)``。"""
    ordered: List[Tuple[str, Dict[str, Any]]] = [(str(name), rec) for name, rec in records if isinstance(rec, dict)]
    meta: Dict[str, Any] = {
        "number": number.display_number,
        "key": number.key,
        "badge": {"is_zh_sub": False},
    }
    field_sources: Dict[str, str] = {}

    def first(name: str) -> Tuple[Any, str]:
        for source, rec in ordered:
            value = rec.get(name)
            if _non_empty(value):
                return value, source
        return ([] if name in LIST_FIELDS else 0 if name == "runtime_min" else ""), ""

    for name in FIRST_NON_EMPTY_FIELDS:
        value, source = first(name)
        if source:
            meta[name] = value
            field_sources[name] = source
        elif name in ("actors", "stills"):
            meta[name] = []
        elif name == "runtime_min":
            meta[name] = 0
        else:
            meta[name] = ""

    # 标题兜底：不把标题冒充简介（plot 只接受简介类字段）。
    if not meta.get("title"):
        for name in ("title_zh", "title_ja", "title_en"):
            value, source = first(name)
            if source:
                meta["title"] = value
                field_sources["title"] = source
                break
    if not meta.get("plot"):
        for name in ("plot_zh", "plot_ja"):
            value, source = first(name)
            if source:
                meta["plot"] = value
                field_sources["plot"] = source
                break

    # 标签按优先级并集去重。
    tags: List[str] = []
    tag_seen = set()
    tag_sources: List[str] = []
    for source, rec in ordered:
        added = False
        for tag in clean_string_list(rec.get("tags"), limit=80, item_limit=120):
            marker = tag.casefold()
            if marker in tag_seen:
                continue
            tag_seen.add(marker)
            tags.append(tag)
            added = True
        if added and source not in tag_sources:
            tag_sources.append(source)
    meta["tags"] = tags[:120]
    if tag_sources:
        field_sources["tags"] = "+".join(tag_sources)

    stills = list(meta.get("stills") or [])
    meta["stills"] = stills[: max(1, int(max_stills or 20))]
    if meta["stills"]:
        field_sources["stills"] = field_sources.get("stills", "")

    is_zh = numbers.zh_sub_from_tags(meta.get("tags"), meta.get("title") or "")
    meta["badge"] = {"is_zh_sub": bool(is_zh)}
    return meta, {key: value for key, value in field_sources.items() if value}


def public_meta(meta: Dict[str, Any]) -> Dict[str, Any]:
    """输出给 API 的元数据副本（不公开内部 raw/凭据）。"""
    allowed = ("number", "key", "title", "title_zh", "title_ja", "title_en", "plot", "plot_zh", "plot_ja",
               "actors", "studio", "label", "series", "director", "release_date", "runtime_min", "tags",
               "cover", "stills", "trailer_url", "source_url", "badge")
    return {key: meta.get(key) for key in allowed if key in meta}


def empty_meta(number: "numbers.ParsedNumber") -> Dict[str, Any]:
    return {
        "number": number.display_number,
        "key": number.key,
        "title": "",
        "title_zh": "",
        "title_ja": "",
        "title_en": "",
        "plot": "",
        "actors": [],
        "studio": "",
        "label": "",
        "series": "",
        "director": "",
        "release_date": "",
        "runtime_min": 0,
        "tags": [],
        "cover": "",
        "stills": [],
        "trailer_url": "",
        "source_url": "",
        "badge": {"is_zh_sub": False},
    }
