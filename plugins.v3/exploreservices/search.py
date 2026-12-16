"""
联合搜索：将宿主多来源搜索结果按同一作品合并，并保留每个来源的条目信息。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

# 来源显示名，前端徽标与详情列表统一使用
SOURCE_LABELS: Dict[str, str] = {
    "themoviedb": "TheMovieDb",
    "douban": "豆瓣",
    "bangumi": "Bangumi",
    "anilist": "AniList",
    "imdb": "IMDb",
    "tvdb": "TVDB",
    "tencentvideo": "腾讯视频",
    "mangguo": "芒果TV",
    "cctv": "CCTV",
    "bilibili": "哔哩哔哩",
    "migu": "咪咕视频",
    "iqiyi": "爱奇艺",
    "musicbrainz": "MusicBrainz",
    "theaudiodb": "TheAudioDB",
    "doubanmusic": "豆瓣音乐",
}

# 主卡片优先采用信息更完整的来源
_SOURCE_PRIORITY: Dict[str, int] = {
    "themoviedb": 0,
    "douban": 1,
    "bangumi": 2,
    "anilist": 3,
    "imdb": 4,
    "tvdb": 5,
    "tencentvideo": 10,
    "mangguo": 11,
    "cctv": 12,
    "bilibili": 13,
    "migu": 14,
    "iqiyi": 15,
}

_ID_FIELDS: Tuple[str, ...] = (
    "tmdb_id",
    "imdb_id",
    "tvdb_id",
    "douban_id",
    "bangumi_id",
    "anilist_id",
    "anidb_id",
)

_SOURCE_ID_FIELDS: Dict[str, str] = {
    "themoviedb": "tmdb_id",
    "imdb": "imdb_id",
    "tvdb": "tvdb_id",
    "douban": "douban_id",
    "bangumi": "bangumi_id",
    "anilist": "anilist_id",
}

_MEDIA_FIELDS: Tuple[str, ...] = (
    "media_source",
    "media_id",
    "type",
    "title",
    "original_title",
    "year",
    "season",
    "poster_path",
    "backdrop_path",
    "vote_average",
    "overview",
    "tmdb_id",
    "imdb_id",
    "tvdb_id",
    "douban_id",
    "bangumi_id",
    "anilist_id",
    "anidb_id",
    "release_date",
    "first_air_date",
    "genres",
    "genre_ids",
    "original_language",
    "languages",
    "popularity",
    "vote_count",
)

_TYPE_ALIASES: Dict[str, str] = {
    "movie": "movie",
    "film": "movie",
    "电影": "movie",
    "tv": "tv",
    "series": "tv",
    "电视剧": "tv",
    "剧集": "tv",
    "番剧": "tv",
    "动画": "tv",
    "动漫": "tv",
    "纪录片": "tv",
    "综艺": "tv",
}

_TYPE_DISPLAY: Dict[str, str] = {
    "movie": "电影",
    "tv": "电视剧",
}


class UnifiedSearchSource(BaseModel):
    """同一作品在单个来源中的条目信息。"""

    media_source: str
    media_id: str = ""
    label: str = ""
    title: Optional[str] = None
    original_title: Optional[str] = None
    year: Optional[str] = None
    type: Optional[str] = None
    poster_path: Optional[str] = None
    vote_average: Optional[float] = None
    overview: Optional[str] = None
    media: Dict[str, Any] = Field(default_factory=dict)


class UnifiedSearchGroup(BaseModel):
    """按作品合并后的联合搜索卡片。"""

    key: str
    title: str = ""
    original_title: Optional[str] = None
    year: Optional[str] = None
    type: Optional[str] = None
    poster_path: Optional[str] = None
    vote_average: Optional[float] = None
    overview: Optional[str] = None
    genres: List[str] = Field(default_factory=list)
    genre_ids: List[int] = Field(default_factory=list)
    original_language: Optional[str] = None
    languages: List[str] = Field(default_factory=list)
    popularity: Optional[float] = None
    vote_count: Optional[int] = None
    release_date: Optional[str] = None
    first_air_date: Optional[str] = None
    sources: List[UnifiedSearchSource] = Field(default_factory=list)


class UnifiedSearchResult(BaseModel):
    """联合搜索响应数据。"""

    keyword: str = ""
    total: int = 0
    items: List[UnifiedSearchGroup] = Field(default_factory=list)


def _clean_text(value: Any) -> str:
    """将任意值规范为去除首尾空白的字符串。"""
    if value is None:
        return ""
    return str(value).strip()


def _normalize_year(value: Any) -> Optional[str]:
    """提取四位年份。"""
    text = _clean_text(value)
    if not text:
        return None
    match = re.search(r"(19|20)\d{2}", text)
    return match.group(0) if match else None


def _normalize_type(value: Any) -> str:
    """将各来源的媒体类型别名规范为 movie/tv。"""
    text = _clean_text(value).casefold()
    if not text:
        return ""
    return _TYPE_ALIASES.get(text, text)


def _normalize_title(value: Any) -> str:
    """生成用于近似匹配的标题键，忽略大小写、空白与标点。"""
    text = unicodedata.normalize("NFKC", _clean_text(value)).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def _to_int(value: Any) -> Optional[int]:
    """安全转换整数。"""
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _collect_genres(
    members: List[Tuple[int, Dict[str, Any]]],
) -> Tuple[List[int], List[str]]:
    """汇总作品下所有来源的模式 ID 与名称。"""
    genre_ids: List[int] = []
    genre_names: List[str] = []
    for _, item in members:
        raw_ids = item.get("genre_ids")
        if isinstance(raw_ids, (list, tuple)):
            for raw in raw_ids:
                genre_id = _to_int(raw)
                if genre_id is not None and genre_id not in genre_ids:
                    genre_ids.append(genre_id)
        genres = item.get("genres")
        if isinstance(genres, (list, tuple)):
            for genre in genres:
                if isinstance(genre, dict):
                    genre_id = _to_int(genre.get("id"))
                    name = _clean_text(genre.get("name"))
                else:
                    genre_id = None
                    name = _clean_text(genre)
                if genre_id is not None and genre_id not in genre_ids:
                    genre_ids.append(genre_id)
                if name and name not in genre_names:
                    genre_names.append(name)
    return genre_ids, genre_names


def _to_float(value: Any) -> Optional[float]:
    """安全转换评分为浮点数。"""
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _source_priority(source: str) -> int:
    """返回来源排序优先级。"""
    return _SOURCE_PRIORITY.get(source, 50)


def _strong_id_fields(record: Dict[str, Any]) -> Dict[str, str]:
    """提取记录中的强身份字段，来源自身 media_id 视为对应 ID。"""
    values: Dict[str, str] = {}
    for field in _ID_FIELDS:
        raw = record.get(field)
        text = _clean_text(raw)
        if text and text not in {"0", "none", "null"}:
            values[field] = text.casefold()
    source = _clean_text(record.get("media_source")).casefold()
    media_id = _clean_text(record.get("media_id"))
    source_field = _SOURCE_ID_FIELDS.get(source)
    if source_field and media_id and media_id not in {"0", "none", "null"}:
        values.setdefault(source_field, media_id.casefold())
    return values


def _title_match_keys(record: Dict[str, Any]) -> List[str]:
    """提取用于兜底匹配的标题+类型+年份键。"""
    type_norm = _normalize_type(record.get("type"))
    year = _normalize_year(record.get("year")) or ""
    keys: List[str] = []
    for field in ("title", "original_title"):
        normalized = _normalize_title(record.get(field))
        if normalized:
            keys.append(f"{type_norm}|{year}|{normalized}")
    return keys


def group_search_results(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    将多来源原始搜索结果按同一作品合并

    优先按 tmdb/imdb/tvdb/douban/bangumi/anilist/anidb 等强 ID 连通，
    没有强 ID 或强 ID 不冲突时按规范化标题+类型+年份兜底合并。

    :param records: 宿主搜索接口返回的媒体字典列表
    :return List[Dict]: 合并后的作品卡片列表
    """
    items = [dict(record) for record in records if isinstance(record, dict)]
    if not items:
        return []

    parent = list(range(len(items)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    strong_maps = [_strong_id_fields(item) for item in items]
    group_ids: Dict[int, Dict[str, str]] = {index: dict(mapping) for index, mapping in enumerate(strong_maps)}

    def union(left: int, right: int, *, allow_conflict: bool = False) -> None:
        root_left, root_right = find(left), find(right)
        if root_left == root_right:
            return
        left_ids = group_ids.get(root_left, {})
        right_ids = group_ids.get(root_right, {})
        if not allow_conflict:
            for field, value in left_ids.items():
                other = right_ids.get(field)
                if other and other != value:
                    return
        parent[root_right] = root_left
        merged = dict(left_ids)
        merged.update(right_ids)
        group_ids[root_left] = merged

    # 1) 强 ID 合并
    key_owner: Dict[str, int] = {}
    for index, mapping in enumerate(strong_maps):
        for field, value in mapping.items():
            key = f"{field}:{value}"
            if key in key_owner:
                union(key_owner[key], index)
            else:
                key_owner[key] = index

    # 2) 标题+类型+年份兜底合并（存在同字段不同强 ID 时不合并）
    title_owner: Dict[str, int] = {}
    for index, item in enumerate(items):
        for key in _title_match_keys(item):
            if key in title_owner:
                union(title_owner[key], index)
            else:
                title_owner[key] = index

    grouped: Dict[int, List[Tuple[int, Dict[str, Any]]]] = {}
    for index, item in enumerate(items):
        grouped.setdefault(find(index), []).append((index, item))

    groups: List[Tuple[int, UnifiedSearchGroup]] = []
    for members in grouped.values():
        members.sort(
            key=lambda pair: (
                0 if _clean_text(pair[1].get("poster_path")) else 1,
                _source_priority(_clean_text(pair[1].get("media_source")).casefold()),
                0 if _clean_text(pair[1].get("overview")) else 1,
                pair[0],
            )
        )
        primary_index, primary = members[0]
        type_norm = _normalize_type(primary.get("type")) or next(
            (_normalize_type(item.get("type")) for _, item in members if _normalize_type(item.get("type"))),
            "",
        )

        def first_value(field: str) -> Any:
            for _, item in members:
                value = item.get(field)
                if value not in (None, "", []):
                    return value
            return None

        sources: List[UnifiedSearchSource] = []
        seen_sources = set()
        for _, item in members:
            source = _clean_text(item.get("media_source")).casefold()
            media_id = _clean_text(item.get("media_id"))
            identity = (source, media_id)
            if identity in seen_sources:
                continue
            seen_sources.add(identity)
            media_payload = {
                field: item.get(field)
                for field in _MEDIA_FIELDS
                if item.get(field) not in (None, "", [])
            }
            sources.append(
                UnifiedSearchSource(
                    media_source=source,
                    media_id=media_id,
                    label=SOURCE_LABELS.get(source, source or "未知来源"),
                    title=_clean_text(item.get("title")) or None,
                    original_title=_clean_text(item.get("original_title")) or None,
                    year=_normalize_year(item.get("year")),
                    type=_clean_text(item.get("type")) or None,
                    poster_path=_clean_text(item.get("poster_path")) or None,
                    vote_average=_to_float(item.get("vote_average")),
                    overview=_clean_text(item.get("overview")) or None,
                    media=media_payload,
                )
            )
        sources.sort(
            key=lambda source: (
                _source_priority(source.media_source),
                source.label,
                source.media_id,
            )
        )
        primary_source = _clean_text(primary.get("media_source")).casefold()
        primary_id = _clean_text(primary.get("media_id"))
        group_key = f"{primary_source}:{primary_id}" if primary_id else f"idx:{primary_index}"
        genre_ids, genre_names = _collect_genres(members)
        languages: List[str] = []
        raw_languages = first_value("languages")
        if isinstance(raw_languages, (list, tuple)):
            languages = [str(item).strip() for item in raw_languages if str(item).strip()]
        groups.append(
            (
                members[0][0] if not members else min(index for index, _ in members),
                UnifiedSearchGroup(
                    key=group_key,
                    title=_clean_text(first_value("title")),
                    original_title=_clean_text(first_value("original_title")) or None,
                    year=_normalize_year(first_value("year")),
                    type=_TYPE_DISPLAY.get(type_norm, _clean_text(first_value("type")) or None),
                    poster_path=_clean_text(first_value("poster_path")) or None,
                    vote_average=_to_float(first_value("vote_average")),
                    overview=_clean_text(first_value("overview")) or None,
                    genres=genre_names,
                    genre_ids=genre_ids,
                    original_language=_clean_text(first_value("original_language")) or None,
                    languages=languages,
                    popularity=_to_float(first_value("popularity")),
                    vote_count=_to_int(first_value("vote_count")),
                    release_date=_clean_text(first_value("release_date")) or None,
                    first_air_date=_clean_text(first_value("first_air_date")) or None,
                    sources=sources,
                ),
            )
        )

    groups.sort(key=lambda pair: pair[0])
    return [group.model_dump() for _, group in groups]
