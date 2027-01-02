"""JavDB 媒体源桥接：把插件 JavDB 详情/搜索映射为 MoviePilot 通用媒体对象、NFO 与图片清单。

本模块不导入宿主 `app.*`：调用方注入 MediaInfo 工厂与图片代理函数，便于离线单测。
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

from .scraper import numbers as scraper_numbers
from .scraper import writer as scraper_writer

SOURCE_ID = "javdb"
PLUGIN_ID = "AVHelperSelfUse"


def source_value(value: Any) -> str:
    """把 MediaSource / 字符串归一成小写来源标识；空值返回空串。"""
    if value is None:
        return ""
    raw = getattr(value, "value", value)
    return str(raw or "").strip().lower()


def source_selected(media_source: Any, configured: str = "") -> bool:
    """请求级 media_source 是否选中 javdb；未指定请求级来源时看宿主配置串。"""
    if media_source is not None:
        if isinstance(media_source, (str, bytes)):
            items = [source_value(media_source)]
        else:
            try:
                items = [source_value(item) for item in media_source]
            except TypeError:
                items = [source_value(media_source)]
        return SOURCE_ID in items
    parts = [part.strip().lower() for part in str(configured or "").split(",")]
    return SOURCE_ID in [part for part in parts if part]


def meta_keyword(meta: Any) -> str:
    """从宿主 MetaBase / 字典里取用于搜索或识别的标题文本。"""
    if meta is None:
        return ""
    if isinstance(meta, dict):
        for key in ("name", "title", "org_string", "cn_name"):
            value = str(meta.get(key) or "").strip()
            if value:
                return value
        return ""
    for key in ("name", "title", "org_string", "cn_name"):
        value = str(getattr(meta, key, None) or "").strip()
        if value:
            return value
    return ""


def number_from_text(text: Any) -> str:
    """解析番号；解析不出返回空串。"""
    parsed = scraper_numbers.parse_number(text)
    return parsed.display_number if parsed.matched else ""


def detail_number(detail: Any, fallback: Any = "") -> str:
    """详情载荷里的展示番号（优先载荷，其次回退值）。"""
    if isinstance(detail, dict):
        number = number_from_text(detail.get("number"))
        if number:
            return number
    return number_from_text(fallback)


def _names(value: Any) -> List[str]:
    out: List[str] = []
    for item in value if isinstance(value, (list, tuple)) else []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("name_zht") or item.get("label") or item.get("title") or ""
        else:
            name = str(item or "")
        name = str(name).strip()
        if name and name not in out:
            out.append(name)
    return out


def _first_url(value: Any) -> str:
    for item in value if isinstance(value, (list, tuple)) else []:
        if isinstance(item, dict):
            url = item.get("large_url") or item.get("url") or item.get("thumb_url") or ""
        else:
            url = str(item or "")
        url = str(url).strip()
        if url:
            return url
    return ""


def _cover_url(detail: Dict[str, Any]) -> str:
    return str(detail.get("cover_url") or detail.get("cover") or detail.get("thumb_url") or "").strip()


def _set(obj: Any, name: str, value: Any) -> None:
    try:
        setattr(obj, name, value)
    except Exception:
        pass


def build_mediainfo(detail: Any, *, media_id: Any, info_factory: Callable[[], Any],
                    movie_type: Any = None, proxy_url: Optional[Callable[[str], str]] = None,
                    source: str = SOURCE_ID) -> Any:
    """把 JavDB 详情字典映射成 MoviePilot MediaInfo；载荷无效返回 None。"""
    if not isinstance(detail, dict) or not detail or not callable(info_factory):
        return None
    parsed = scraper_numbers.parse_number(detail.get("number") or media_id)
    display = parsed.display_number if parsed.matched else str(media_id or "").strip()
    if not display:
        return None
    # 显式身份必须与请求的 media_id 完全一致（宿主 _accepted_recognition 会核对），
    # 展示番号只用于标题/缺省值，不覆盖请求身份。
    identity = str(media_id or "").strip() or display
    title = str(detail.get("title") or detail.get("origin_title") or display).strip()
    original_title = str(detail.get("origin_title") or detail.get("title_ja") or "").strip()
    release_date = scraper_numbers.normalize_release_date(detail.get("release_date") or detail.get("date"))
    cover = _cover_url(detail)
    backdrop = _first_url(detail.get("preview_images")) or str(detail.get("backdrop_url") or "").strip()
    proxy = proxy_url if callable(proxy_url) else (lambda url: str(url or ""))
    tags = _names(detail.get("tags"))
    actors = []
    for item in detail.get("actors") or []:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("name_zht") or "").strip()
            avatar = str(item.get("avatar_url") or "").strip()
            if name:
                actors.append({"name": name, "avatar": proxy(avatar) if avatar else ""})
        elif str(item or "").strip():
            actors.append({"name": str(item).strip(), "avatar": ""})
    directors = []
    director_name = str(detail.get("director_name") or "").strip()
    if director_name:
        directors.append({"name": director_name})
    for name in _names(detail.get("directors")):
        if name != director_name:
            directors.append({"name": name})
    companies = []
    maker = str(detail.get("maker_name") or detail.get("maker") or detail.get("studio") or "").strip()
    if maker:
        companies.append({"name": maker})
    runtime_raw = detail.get("duration") or detail.get("runtime_min") or detail.get("runtime") or 0

    info = info_factory()
    _set(info, "media_source", source)
    _set(info, "media_id", identity)
    if movie_type is not None:
        _set(info, "type", movie_type)
    _set(info, "title", title)
    _set(info, "original_title", original_title)
    _set(info, "year", release_date[:4] if release_date else str(detail.get("year") or "").strip())
    _set(info, "release_date", release_date)
    _set(info, "overview", str(detail.get("summary") or detail.get("plot") or detail.get("description") or "").strip())
    _set(info, "runtime", scraper_numbers.runtime_minutes(runtime_raw))
    _set(info, "poster_path", proxy(cover) if cover else "")
    _set(info, "backdrop_path", proxy(backdrop) if backdrop else "")
    _set(info, "actors", actors)
    _set(info, "directors", directors)
    _set(info, "production_companies", companies)
    _set(info, "genres", [{"name": tag} for tag in tags])
    _set(info, "keywords", list(tags))
    _set(info, "adult", True)
    return info


def search_results(payload: Any, *, info_factory: Callable[[], Any], movie_type: Any = None,
                   proxy_url: Optional[Callable[[str], str]] = None, limit: int = 20) -> List[Any]:
    """JavDB search 结果 → 去重后的 MediaInfo 列表（保持原顺序）。"""
    rows = payload.get("movies") if isinstance(payload, dict) else payload
    if not isinstance(rows, (list, tuple)):
        return []
    out: List[Any] = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        number = detail_number(row, row.get("number"))
        if not number or number in seen:
            continue
        info = build_mediainfo(row, media_id=number, info_factory=info_factory,
                               movie_type=movie_type, proxy_url=proxy_url)
        if info is None:
            continue
        seen.add(number)
        out.append(info)
        if len(out) >= max(1, int(limit or 20)):
            break
    return out


def _item_names(value: Any) -> List[str]:
    out: List[str] = []
    for item in value if isinstance(value, (list, tuple)) else []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("name_ja") or item.get("name_en") or ""
        else:
            name = str(item or "")
        name = str(name).strip()
        if name and name not in out:
            out.append(name)
    return out


def nfo_text(mediainfo: Any, *, season: Any = None, episode: Any = None) -> Optional[str]:
    """为 javdb 来源生成 movie NFO 文本；其它来源返回 None（不拦截宿主内置刮削器）。"""
    if mediainfo is None or source_value(getattr(mediainfo, "media_source", None)) != SOURCE_ID:
        return None
    media_id = str(getattr(mediainfo, "media_id", "") or "").strip()
    title = str(getattr(mediainfo, "title", "") or "").strip()
    parsed = scraper_numbers.parse_number(media_id or title)
    number = parsed.display_number if parsed.matched else (media_id or title)
    if not number:
        return None
    release_date = scraper_numbers.normalize_release_date(
        getattr(mediainfo, "release_date", "") or getattr(mediainfo, "first_air_date", "")
    )
    year = str(getattr(mediainfo, "year", "") or "").strip()
    if not release_date and year and year.isdigit():
        release_date = f"{year}-01-01"
    actors = _item_names(getattr(mediainfo, "actors", None))
    directors = _item_names(getattr(mediainfo, "directors", None))
    companies = _item_names(getattr(mediainfo, "production_companies", None))
    genres = _item_names(getattr(mediainfo, "genres", None))
    keywords = _item_names(getattr(mediainfo, "keywords", None))
    tags: List[str] = []
    for name in (*genres, *keywords):
        if name not in tags:
            tags.append(name)
    meta = {
        "number": number,
        "title": title or number,
        "title_ja": str(getattr(mediainfo, "original_title", "") or "").strip(),
        "plot": str(getattr(mediainfo, "overview", "") or "").strip(),
        "release_date": release_date,
        "runtime_min": getattr(mediainfo, "runtime", 0) or 0,
        "studio": companies[0] if companies else "",
        "director": directors[0] if directors else "",
        "actors": actors,
        "tags": tags,
    }
    try:
        data = scraper_writer.build_nfo(meta, uniqueid=media_id or number, uniqueid_type=SOURCE_ID)
    except scraper_writer.WriterError:
        return None
    return data.decode("utf-8")


def image_map(detail: Any, *, url_builder: Callable[[str], str]) -> Optional[Dict[str, str]]:
    """把详情里的封面/首张剧照映射为宿主可识别的图片文件名 → 绝对地址。"""
    if not isinstance(detail, dict) or not detail or not callable(url_builder):
        return None
    images: Dict[str, str] = {}
    cover = _cover_url(detail)
    if cover:
        url = str(url_builder(cover) or "").strip()
        if url:
            images["poster.jpg"] = url
    still = _first_url(detail.get("preview_images"))
    if still:
        url = str(url_builder(still) or "").strip()
        if url:
            images["fanart.jpg"] = url
    return images or None


def plugin_image_url(base: str, plugin_id: str, raw_url: str, *,
                     preferred: Optional[Callable[[str], str]] = None) -> str:
    """构造宿主可回源访问的插件图片代理绝对地址（`/img?url=` 匿名白名单）。"""
    text = str(raw_url or "").strip()
    if not text:
        return ""
    target = preferred(text) if callable(preferred) else text
    root = str(base or "").rstrip("/")
    return f"{root}/api/v1/plugin/{plugin_id}/img?url={quote(target, safe='')}"


def image_map_from_info(mediainfo: Any, *,
                        url_builder: Optional[Callable[[str], str]] = None) -> Optional[Dict[str, str]]:
    """把已识别的 JavDB MediaInfo 映射成宿主可下载的图片文件名 → 地址。"""
    if mediainfo is None or source_value(getattr(mediainfo, "media_source", None)) != SOURCE_ID:
        return None
    builder = url_builder if callable(url_builder) else (lambda url: str(url or ""))
    images: Dict[str, str] = {}
    poster = str(getattr(mediainfo, "poster_path", "") or "").strip()
    if poster:
        url = str(builder(poster) or "").strip()
        if url:
            images["poster.jpg"] = url
    backdrop = str(getattr(mediainfo, "backdrop_path", "") or "").strip()
    if backdrop:
        url = str(builder(backdrop) or "").strip()
        if url:
            images["fanart.jpg"] = url
    return images or None
