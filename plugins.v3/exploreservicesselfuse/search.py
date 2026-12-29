"""
联合搜索：将宿主多来源搜索结果按同一作品合并，并保留每个来源的条目信息。
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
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
    "music_type",
    "total_tracks",
    "artist",
    "artists",
    "artist_id",
    "artist_name",
    "artist_credit_name",
    "album",
    "album_artist",
    "cover_url",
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
    "音乐": "music",
    "专辑": "music",
    "单曲": "music",
}

_MUSIC_SOURCES = {"musicbrainz", "theaudiodb", "doubanmusic"}

_TYPE_DISPLAY: Dict[str, str] = {
    "movie": "电影",
    "tv": "电视剧",
    "music": "音乐",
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
    is_music: bool = False
    music_type: Optional[str] = None
    total_tracks: Optional[int] = None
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
    unavailable_sources: List[str] = Field(default_factory=list)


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


_SUBTITLE_SPLIT_RE = re.compile(r"[：:\-—–|｜/／]")
_DIGIT_RE = re.compile(r"\d+")
_PART_MARKER_RE = re.compile(
    r"(前篇|后篇|前传|续篇|续集|上集|下集|上部|下部|上篇|下篇|^[上下]$|"
    r"第[一二三四五六七八九十\d]+[部章篇集]|part\s*\d+|vol\.?\s*\d+)",
    re.IGNORECASE,
)


def _number_tokens(normalized_title: str) -> Tuple[str, ...]:
    """提取标题中的数字序号，用于避免把正传与续集误合并。"""
    return tuple(_DIGIT_RE.findall(normalized_title))


def _title_info(value: Any) -> Optional[Dict[str, Any]]:
    """拆分标题的规范化文本、副标题和主标题前缀。"""
    raw = _clean_text(value)
    normalized = _normalize_title(raw)
    if not normalized:
        return None
    parts = _SUBTITLE_SPLIT_RE.split(raw, maxsplit=1)
    base = _normalize_title(parts[0]) if len(parts) > 1 else ""
    markers = _PART_MARKER_RE.findall(normalized)
    if not markers and normalized.endswith(("上", "下")) and re.search(r"[：:\s（(【][上下][）)】]?$", raw):
        markers.append(normalized[-1])
    return {
        "norm": normalized,
        "base": base,
        "parts": tuple(markers),
        "numbers": _number_tokens(normalized),
    }


def _title_infos(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """收集条目标题、原始标题、别名标题的匹配信息。"""
    infos: List[Dict[str, Any]] = []
    seen = set()
    raw_titles: List[Any] = [
        record.get(field)
        for field in ("title", "original_title", "en_title", "hk_title", "tw_title", "sg_title")
    ]
    aliases = record.get("title_aliases")
    if isinstance(aliases, (list, tuple)):
        raw_titles.extend(aliases)
    for raw in raw_titles:
        info = _title_info(raw)
        if not info or info["norm"] in seen:
            continue
        seen.add(info["norm"])
        infos.append(info)
    return infos


def _different_parts(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    """所有模糊匹配分支都必须尊重序号和分部。"""
    return left["numbers"] != right["numbers"] or left["parts"] != right["parts"]


def _record_year(record: Dict[str, Any]) -> Optional[str]:
    """优先取年份字段，缺失时回退到上映/首播日期。"""
    for field in ("year", "release_date", "first_air_date"):
        year = _normalize_year(record.get(field))
        if year:
            return year
    return None


def _years_compatible(left: Optional[str], right: Optional[str], exact_match: bool) -> bool:
    """年份相同或相差一年视为同一年代；缺年份时仅允许标题完全一致。"""
    if left and right:
        return abs(int(left) - int(right)) <= 1
    return exact_match


def _fuzzy_title_match(left_infos: List[Dict[str, Any]], right_infos: List[Dict[str, Any]]) -> bool:
    """按前缀、带序号主标题和高相似度译名做保守的模糊标题匹配。"""
    for left in left_infos:
        for right in right_infos:
            left_norm, right_norm = left["norm"], right["norm"]
            if left_norm == right_norm:
                return True
            if _different_parts(left, right):
                continue
            shorter, longer = (
                (left_norm, right_norm) if len(left_norm) <= len(right_norm) else (right_norm, left_norm)
            )
            # 1) 标题互为前缀：要求数字序号完全一致且长度比例不过低，例如 复仇者联盟5 / 复仇者联盟5：毁灭日
            if (
                len(shorter) >= 3
                and len(shorter) / len(longer) >= 0.55
                and longer.startswith(shorter)
            ):
                return True
            # 2) 共同主标题带序号且副标题不是分部标记，兼容 复仇者联盟5：毁灭日 / 复仇者联盟5：末日之战
            left_base, right_base = left["base"], right["base"]
            if (
                left_base
                and left_base == right_base
                and len(left_base) >= 3
                and any(ch.isdigit() for ch in left_base)
                and not left["parts"]
            ):
                return True
            # 根据长度先排除相似度上限不足的组合。
            if len(shorter) >= 4 and 2 * len(shorter) >= 0.88 * (len(shorter) + len(longer)):
                if SequenceMatcher(None, left_norm, right_norm).ratio() >= 0.88:
                    return True
    return False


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


def media_kind(item: Dict[str, Any]) -> str:
    """同一个数字编号可能分别指电影和剧集，音乐也有不同的实体空间。"""
    kind = _normalize_type(item.get("type"))
    if kind == "music" or item.get("music_type") or _clean_text(item.get("media_source")).casefold() in _MUSIC_SOURCES:
        entity = _clean_text(item.get("music_type")).casefold()
        if not entity:
            entity = {"专辑": "album", "单曲": "recording"}.get(_clean_text(item.get("type")), "")
        return f"music:{entity}"
    return kind


def group_search_results(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    将多来源原始搜索结果按同一作品合并

    优先按 tmdb/imdb/tvdb/douban/bangumi/anilist/anidb 等强 ID 连通，
    没有强 ID 或强 ID 不冲突时按规范标题、近似译名、类型与年份兜底合并。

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

    kinds = [media_kind(item) for item in items]
    for item, kind in zip(items, kinds):
        if kind.startswith("music:") and not item.get("poster_path") and item.get("cover_url"):
            item["poster_path"] = item["cover_url"]
    group_kinds = kinds.copy()
    group_ids = [_strong_id_fields(item) for item in items]

    def compatible(left: int, right: int) -> bool:
        # 在整个已合并组上检查，避免无类型或无 ID 的第三条记录把冲突组串起来。
        if group_kinds[left] and group_kinds[right] and group_kinds[left] != group_kinds[right]:
            return False
        for field, value in group_ids[left].items():
            if group_ids[right].get(field, value) != value:
                return False
        return True

    def union(left: int, right: int) -> None:
        parent[right] = left
        group_ids[left].update(group_ids[right])
        group_kinds[left] = group_kinds[left] or group_kinds[right]

    # 音乐只按同来源、同实体、同编号去重，同名同年并不能证明是同一张专辑。
    key_owner: Dict[Tuple[str, str, str], int] = {}
    # 非音乐强 ID 先按编号找已有组，再检查媒体类型；不能因为某条记录缺少类型就漏掉合并。
    id_owners: Dict[Tuple[str, str], List[int]] = {}
    for index, item in enumerate(items):
        kind = kinds[index]
        mapping = group_ids[index]
        if kind.startswith("music:"):
            source = _clean_text(item.get("media_source")).casefold()
            media_id = _clean_text(item.get("media_id"))
            mapping = {source: media_id} if source and media_id and media_id != "0" else {}
            for field, value in list(mapping.items()):
                key = (kind, field, value)
                left, right = find(key_owner.setdefault(key, index)), find(index)
                if left != right and compatible(left, right):
                    union(left, right)
            continue

        for field, value in list(mapping.items()):
            key = (field, value)
            candidates = []
            for owner in id_owners.get(key, []):
                root = find(owner)
                if root != find(index) and root not in candidates:
                    candidates.append(root)
            compatible_candidates = [root for root in candidates if compatible(root, find(index))]
            if compatible_candidates:
                # 未知类型可以补进唯一的已知类型，但不能同时连接同编号的电影和剧集。
                merged_kinds = {group_kinds[find(index)]} | {
                    group_kinds[root] for root in compatible_candidates
                }
                merged_kinds.discard("")
                if len(merged_kinds) <= 1:
                    for candidate in compatible_candidates:
                        left, right = find(index), find(candidate)
                        # 前一次合并可能为当前组补上与下一候选项冲突的编号。
                        if left != right and compatible(left, right):
                            union(left, right)
            owners = id_owners.setdefault(key, [])
            root = find(index)
            if not any(find(owner) == root for owner in owners):
                owners.append(index)

    # 先排除类型、年份、强 ID 冲突，再做相对昂贵的别名和模糊标题比较。
    title_infos = [_title_infos(item) if not kind.startswith("music:") else [] for item, kind in zip(items, kinds)]
    titles = [{info["norm"] for info in infos} for infos in title_infos]
    record_years = [_record_year(item) for item in items]
    marker_fields = ("numbers", "parts")
    group_markers = [{field: set() for field in marker_fields} for _ in items]
    for index, infos in enumerate(title_infos):
        if not infos:
            continue
        markers = group_markers[find(index)]
        for field in marker_fields:
            if infos[0][field]:
                markers[field].add(infos[0][field])

    for i, left_infos in enumerate(title_infos):
        if not left_infos:
            continue
        for j in range(i + 1, len(items)):
            right_infos = title_infos[j]
            if not right_infos:
                continue
            left, right = find(i), find(j)
            if left == right or not compatible(left, right):
                continue
            exact = not titles[i].isdisjoint(titles[j])
            if not _years_compatible(record_years[i], record_years[j], exact):
                continue
            # 按组保留明确分部，避免无编号的共同别名把两个冲突组串起来。
            left_markers, right_markers = group_markers[left], group_markers[right]
            if any(
                left_markers[field] and right_markers[field] and left_markers[field] != right_markers[field]
                for field in marker_fields
            ):
                continue
            if exact or (kinds[i] in ("movie", "tv") and kinds[j] == kinds[i] and _fuzzy_title_match(left_infos, right_infos)):
                union(left, right)
                for field in marker_fields:
                    left_markers[field].update(right_markers[field])

    grouped: Dict[int, List[Tuple[int, Dict[str, Any]]]] = {}
    for index, item in enumerate(items):
        grouped.setdefault(find(index), []).append((index, item))

    groups: List[Tuple[int, UnifiedSearchGroup]] = []
    used_keys = set()
    for root, members in grouped.items():
        members.sort(
            key=lambda pair: (
                0 if _clean_text(pair[1].get("poster_path")) else 1,
                _source_priority(_clean_text(pair[1].get("media_source")).casefold()),
                0 if _clean_text(pair[1].get("overview")) else 1,
                pair[0],
            )
        )
        primary_index, primary = members[0]
        kind = group_kinds[root]
        type_norm, _, music_type = kind.partition(":")
        is_music = type_norm == "music"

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
            identity = (source, kind, media_id)
            if identity in seen_sources:
                continue
            seen_sources.add(identity)
            # 同一音乐实体的重复记录可能分别带封面和艺人等字段。
            value_for = first_value if is_music and len(members) > 1 else item.get
            media_payload = {
                field: value for field in _MEDIA_FIELDS
                if (value := value_for(field)) not in (None, "", [])
            }
            if music_type:
                media_payload["music_type"] = music_type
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
        group_key = f"{primary_source}:{kind}:{primary_id}" if primary_id else f"idx:{primary_index}"
        if group_key in used_keys:
            group_key = f"idx:{primary_index}"
        used_keys.add(group_key)
        genre_ids, genre_names = _collect_genres(members)
        languages: List[str] = []
        raw_languages = first_value("languages")
        if isinstance(raw_languages, (list, tuple)):
            languages = [str(item).strip() for item in raw_languages if str(item).strip()]
        groups.append(
            (
                min(index for index, _ in members),
                UnifiedSearchGroup(
                    key=group_key,
                    is_music=is_music,
                    music_type=music_type or None,
                    total_tracks=_to_int(first_value("total_tracks")) if is_music else None,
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
