"""公开刮削源适配器：R18.dev、JavBus、DMM/FANZA 与现有 JavDB 映射。

约束：
- 只解析公开页面/公开 JSON 接口；不处理登录凭据与 Cookie（DMM 仅发送公开年龄确认 Cookie）；
- JavDB 不发任何新 HTTP 请求，完全复用插件已注入的详情读取函数；
- 每个适配器只返回统一 ``FetchOutcome``，同号校验由聚合器统一执行。
"""
from __future__ import annotations

import io
import json
import re
import time
from html.parser import HTMLParser
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote, urlsplit

from . import numbers
from .http import HttpClient, HttpResult
from .models import (
    FetchOutcome,
    STATUS_BLOCKED,
    STATUS_ERROR,
    STATUS_NOT_FOUND,
    STATUS_OK,
    STATUS_RATE_LIMITED,
    STATUS_SKIPPED,
    clean_https_url,
    clean_line,
    clean_string_list,
    clean_text,
    normalize_record,
    scrub_secrets,
)

R18_HOSTS = ("r18.dev", "www.r18.dev")
JAVBUS_HOSTS = ("www.javbus.com", "javbus.com")
DMM_HOSTS = ("www.dmm.co.jp", "dmm.co.jp")

_CHALLENGE_MARKERS = (
    "just a moment", "cf-chl", "challenge-platform", "attention required", "captcha",
    "人机验证", "ddos-guard", "access denied", "verify you are human",
)
_IMAGE_EXT = re.compile(r"\.(?:jpe?g|png|webp|avif)(?:[?#]|$)", re.I)
_CONTENT_ID = re.compile(r"^[A-Za-z0-9_\-]{2,64}$")


def _now() -> float:
    return time.perf_counter()


def _latency_ms(started: float) -> int:
    return max(0, int((_now() - started) * 1000))


def _looks_challenge(text: str) -> bool:
    lower = str(text or "").lower()
    return any(marker in lower for marker in _CHALLENGE_MARKERS)


def _http_problem(result: HttpResult) -> Optional[str]:
    """把 HTTP 传输结果映射成失败状态；成功（2xx 且无错误）返回 None。"""
    if result.error == "cooldown":
        return STATUS_SKIPPED
    if result.error:
        if result.status == 413:
            return STATUS_ERROR
        return STATUS_ERROR
    if result.status in (404, 410):
        return STATUS_NOT_FOUND
    if result.status == 429:
        return STATUS_RATE_LIMITED
    if result.status in (403, 451):
        return STATUS_BLOCKED
    if result.status == 0:
        return STATUS_ERROR
    if 200 <= result.status < 300:
        return None
    if result.status >= 500 and _looks_challenge(result.text):
        return STATUS_BLOCKED
    return STATUS_ERROR


def _problem_error(result: HttpResult, status: str) -> str:
    if result.error:
        return result.error[:200]
    if status == STATUS_NOT_FOUND and result.status in (404, 410):
        return "not_found"
    if status == STATUS_BLOCKED:
        return f"blocked:HTTP {result.status}"
    if status == STATUS_RATE_LIMITED:
        return "rate_limited:HTTP 429"
    return f"HTTP {result.status}" if result.status else "request_failed"


def _host_of(url: str) -> str:
    try:
        return str(urlsplit(str(url or "")).hostname or "")
    except ValueError:
        return ""


class _Element:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None, parent: Optional["_Element"] = None):
        self.tag = tag
        self.attrs = {str(k).lower(): (v if v is not None else "") for k, v in (attrs or {}).items()}
        self.children: List[Any] = []
        self.parent = parent

    @property
    def classes(self) -> List[str]:
        return [item for item in str(self.attrs.get("class") or "").split() if item]

    def text(self) -> str:
        parts: List[str] = []
        for child in self.children:
            if isinstance(child, _Element):
                if child.tag not in ("script", "style"):
                    parts.append(child.text())
            else:
                parts.append(str(child))
        return " ".join(part for part in parts if part)

    def iter(self) -> Iterable["_Element"]:
        for child in self.children:
            if isinstance(child, _Element):
                yield child
                yield from child.iter()

    def find_all(self, predicate: Callable[["_Element"], bool]) -> List["_Element"]:
        return [node for node in self.iter() if predicate(node)]


class _MiniDom(HTMLParser):
    _VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
             "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Element("root")
        self._stack: List[_Element] = [self.root]

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = str(tag or "").lower()
        node = _Element(tag, dict(attrs), self._stack[-1])
        self._stack[-1].children.append(node)
        if tag not in self._VOID:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = str(tag or "").lower()
        node = _Element(tag, dict(attrs), self._stack[-1])
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag = str(tag or "").lower()
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self._stack[-1].children.append(data)


def _parse_html(text: str) -> _Element:
    parser = _MiniDom()
    try:
        parser.feed(str(text or ""))
        parser.close()
    except Exception:
        pass
    return parser.root


def _has_class(node: _Element, word: str) -> bool:
    word = word.lower()
    return any(item.lower() == word or word in item.lower() for item in node.classes)


def _first_url(value: Any) -> str:
    """从字符串/列表/字典中取第一个 https 图片地址。"""
    if isinstance(value, str):
        return clean_https_url(value)
    if isinstance(value, dict):
        for key in ("url", "contentUrl", "large_url", "image_full", "large", "src", "@id"):
            if key in value:
                found = _first_url(value.get(key))
                if found:
                    return found
        return ""
    if isinstance(value, (list, tuple)):
        for item in value:
            found = _first_url(item)
            if found:
                return found
    return ""


def _all_urls(value: Any) -> List[str]:
    out: List[str] = []
    if isinstance(value, str):
        url = clean_https_url(value)
        if url:
            out.append(url)
    elif isinstance(value, dict):
        for key in ("url", "contentUrl", "image_full", "large_url", "image_url", "large", "src"):
            if key in value:
                out.extend(_all_urls(value.get(key)))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_all_urls(item))
    return clean_string_list(out, limit=100, item_limit=1000)


def _names(value: Any) -> List[str]:
    out: List[str] = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for key in ("name", "name_kanji", "name_romaji", "name_kana", "label", "title"):
            if value.get(key):
                out.append(str(value[key]))
                break
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_names(item))
    return clean_string_list(out, limit=80, item_limit=120)


def _single_name(value: Any) -> str:
    names = _names(value)
    return names[0] if names else ""


# ---------------------------------------------------------------- R18.dev


def _r18_stills(payload: Dict[str, Any], lookup: Dict[str, Any]) -> List[str]:
    for key in ("gallery", "sample_images", "samples"):
        value = payload.get(key) or lookup.get(key)
        urls: List[str] = []
        if isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, dict):
                    urls.append(clean_https_url(item.get("image_full") or item.get("image_url")
                                                or item.get("large_url") or item.get("url") or ""))
                elif isinstance(item, str):
                    urls.append(clean_https_url(item))
        urls = [url for url in urls if url]
        if urls:
            return urls
    return []


def _r18_fields(number: str, lookup: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    def pick(*keys: str) -> Any:
        for source in (payload, lookup):
            if not isinstance(source, dict):
                continue
            for key in keys:
                value = source.get(key)
                if value not in (None, "", [], {}):
                    return value
        return None

    title_ja = pick("title_ja")
    title_en = pick("title_en", "title")
    gallery = _r18_stills(payload, lookup)
    cover = (payload.get("jacket_full_url") or payload.get("jacket_thumb_url")
             or lookup.get("jacket_full_url") or lookup.get("jacket_thumb_url"))
    if not cover:
        images = payload.get("images") or lookup.get("images") or {}
        if isinstance(images, dict):
            jacket = images.get("jacket_image") or {}
            if isinstance(jacket, dict):
                cover = jacket.get("large") or jacket.get("large2") or jacket.get("thumb")
    series_val = pick("series")
    series = ""
    if isinstance(series_val, dict):
        series = clean_line(series_val.get("series_name_ja") or series_val.get("name_ja")
                            or series_val.get("name") or series_val.get("series_name_en") or "")
    elif isinstance(series_val, str):
        series = clean_line(series_val)
    studio = pick("maker_name_ja", "maker_name_en")
    if not studio:
        maker = pick("maker")
        studio = clean_line(maker.get("name") if isinstance(maker, dict) else maker or "")
    label = pick("label_name_ja", "label_name_en")
    if not label:
        label_val = pick("label")
        label = clean_line(label_val.get("name") if isinstance(label_val, dict) else label_val or "")
    directors = pick("directors")
    director = _single_name(directors) if directors else clean_line(pick("director") or "")
    actresses = pick("actresses", "actors") or []
    actors: List[str] = []
    if isinstance(actresses, list):
        for item in actresses:
            if isinstance(item, dict):
                name = (item.get("name_kanji") or item.get("name_romaji")
                        or item.get("name") or item.get("name_en") or "")
                if name:
                    actors.append(str(name))
            elif isinstance(item, str):
                actors.append(item)
    categories = pick("categories", "tags") or []
    tags: List[str] = []
    if isinstance(categories, list):
        for item in categories:
            if isinstance(item, dict):
                name = item.get("name_ja") or item.get("name_en") or item.get("name") or ""
                if name:
                    tags.append(str(name))
            elif isinstance(item, str):
                tags.append(item)
    sample = pick("sample_url")
    if not sample:
        sample_val = pick("sample")
        if isinstance(sample_val, dict):
            sample = sample_val.get("high") or sample_val.get("url")
        elif isinstance(sample_val, str):
            sample = sample_val
    return {
        "title_ja": title_ja or "",
        "title_en": title_en or "",
        "actors": actors,
        "tags": tags,
        "studio": studio or "",
        "label": label or "",
        "series": series,
        "director": director,
        "release_date": pick("release_date") or "",
        "runtime_min": pick("runtime_mins", "runtime_minutes") or 0,
        "cover": cover or "",
        "stills": gallery,
        "trailer_url": sample or "",
        "plot": pick("description", "plot") or "",
    }


class R18Source:
    name = "r18"
    allowed_hosts = R18_HOSTS

    def fetch(self, parsed: numbers.ParsedNumber, client: HttpClient, *, max_stills: int = 20) -> FetchOutcome:
        started = _now()
        dvd_id = parsed.display_number
        if not re.fullmatch(r"[A-Za-z0-9\-]{2,32}", dvd_id or ""):
            return FetchOutcome(self.name, STATUS_NOT_FOUND, error="unsupported_number")
        base = "https://r18.dev/videos/vod/movies/detail/-/"
        lookup_url = f"{base}dvd_id={quote(dvd_id)}/json/"
        lookup, first = client.get_json(lookup_url, allowed_hosts=self.allowed_hosts)
        problem = _http_problem(first)
        if problem:
            return FetchOutcome(self.name, problem, latency_ms=_latency_ms(started), http_status=first.status,
                                error=_problem_error(first, problem), host=_host_of(lookup_url), url=lookup_url)
        if not isinstance(lookup, dict):
            return FetchOutcome(self.name, STATUS_ERROR, latency_ms=_latency_ms(started),
                                http_status=first.status, error="invalid_json", host=_host_of(lookup_url),
                                url=lookup_url)
        payload = lookup
        content_id = clean_line(lookup.get("content_id"))
        if content_id and _CONTENT_ID.fullmatch(content_id):
            combined_url = f"{base}combined={quote(content_id)}/json/"
            combined, second = client.get_json(combined_url, allowed_hosts=self.allowed_hosts)
            if isinstance(combined, dict) and _http_problem(second) is None:
                payload = {**lookup, **combined}
        fields = _r18_fields(dvd_id, lookup, payload)
        number = clean_line(payload.get("dvd_id") or lookup.get("dvd_id") or dvd_id, 64)
        record = normalize_record(
            numbers.ParsedNumber(raw=dvd_id, display_number=dvd_id, key=parsed.key, matched=True),
            self.name,
            **{**fields, "source_url": f"{base}dvd_id={quote(dvd_id)}/"},
        )
        # 适配器声称的番号保留给聚合器做严格同号校验。
        record["number"] = number or dvd_id
        if not (record.get("title") or record.get("cover") or record.get("stills")):
            return FetchOutcome(self.name, STATUS_NOT_FOUND, latency_ms=_latency_ms(started),
                                http_status=first.status, error="empty_record", host=_host_of(lookup_url),
                                url=lookup_url)
        return FetchOutcome(self.name, STATUS_OK, latency_ms=_latency_ms(started), http_status=first.status,
                            record=record, host=_host_of(lookup_url), url=lookup_url)


# ---------------------------------------------------------------- JavBus


def _javbus_info_rows(root: _Element) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    info = next((node for node in root.iter() if node.tag == "div" and _has_class(node, "info")), None)
    container = info or root
    for p in container.find_all(lambda node: node.tag == "p"):
        header = next((node for node in p.iter() if node.tag == "span" and _has_class(node, "header")), None)
        if header is None:
            continue
        label = clean_line(header.text()).rstrip(":：").strip()
        full = clean_text(p.text())
        value = full
        header_text = clean_text(header.text())
        if header_text and value.startswith(header_text):
            value = value[len(header_text):]
        value = clean_line(value).lstrip(":：").strip()
        if label and value and label not in fields:
            fields[label] = value
    return fields


def parse_javbus_html(html_text: str, requested: numbers.ParsedNumber) -> Dict[str, Any]:
    """解析 JavBus 详情页公开 HTML（合成 fixture 可测）。"""
    root = _parse_html(html_text)
    fields = _javbus_info_rows(root)

    def field(*labels: str) -> str:
        for label in labels:
            if fields.get(label):
                return fields[label]
        return ""

    h3 = next((node for node in root.iter() if node.tag == "h3"), None)
    title = clean_line(h3.text() if h3 else "", 300)
    if not title:
        title_tag = next((node for node in root.iter() if node.tag == "title"), None)
        raw_title = clean_line(title_tag.text() if title_tag else "", 300)
        if raw_title and "404" not in raw_title and "not found" not in raw_title.lower():
            title = raw_title

    cover = ""
    big = next((node for node in root.iter() if node.tag == "a" and _has_class(node, "bigImage")), None)
    if big is not None:
        href = clean_https_url(big.attrs.get("href"))
        if href and _IMAGE_EXT.search(href):
            cover = href
        else:
            img = next((node for node in big.iter() if node.tag == "img"), None)
            if img is not None:
                cover = clean_https_url(img.attrs.get("src") or img.attrs.get("data-src"))
    if not cover:
        img = next((node for node in root.iter() if node.tag == "img" and _has_class(node, "video-cover")), None)
        if img is not None:
            cover = clean_https_url(img.attrs.get("src") or img.attrs.get("data-src"))

    actors: List[str] = []
    for node in root.find_all(lambda n: n.tag == "a" and "/star/" in str(n.attrs.get("href") or "")):
        text = clean_line(node.text(), 120)
        if text:
            actors.append(text)
    if not actors:
        for node in root.find_all(lambda n: n.tag == "div" and _has_class(n, "star-name")):
            for link in node.find_all(lambda n: n.tag == "a"):
                text = clean_line(link.text(), 120)
                if text:
                    actors.append(text)

    tags: List[str] = []
    for span in root.find_all(lambda n: n.tag == "span" and _has_class(n, "genre")):
        links = span.find_all(lambda n: n.tag == "a")
        if links:
            tags.extend(clean_line(link.text(), 120) for link in links)
        else:
            tags.append(clean_line(span.text(), 120))

    stills: List[str] = []
    for node in root.iter():
        if node.tag == "a":
            href = clean_https_url(node.attrs.get("href"))
            if href and _IMAGE_EXT.search(href) and (
                _has_class(node, "sample") or _has_class(node, "preview") or _has_class(node, "tile")
            ):
                stills.append(href)
        elif node.tag == "img" and (_has_class(node, "sample") or _has_class(node, "preview")):
            src = clean_https_url(node.attrs.get("src") or node.attrs.get("data-src"))
            if src and _IMAGE_EXT.search(src):
                stills.append(src)

    code = field("識別碼", "识别码", "番號", "番号") or requested.display_number
    return {
        "number": code,
        "title": title or field("標題", "标题"),
        "plot": field("簡介", "简介", "內容簡介", "内容简介"),
        "actors": actors,
        "tags": tags,
        "studio": field("製作商", "制作商", "片商"),
        "label": field("發行商", "发行商"),
        "series": field("系列"),
        "director": field("導演", "导演"),
        "release_date": field("發行日期", "发行日期", "發售日"),
        "runtime_min": field("長度", "长度", "時長", "时长"),
        "cover": cover,
        "stills": stills,
    }


class JavBusSource:
    name = "javbus"
    allowed_hosts = JAVBUS_HOSTS

    def fetch(self, parsed: numbers.ParsedNumber, client: HttpClient, *, max_stills: int = 20) -> FetchOutcome:
        started = _now()
        url = f"https://www.javbus.com/{quote(parsed.display_number)}"
        result = client.get(url, allowed_hosts=self.allowed_hosts, headers={"Referer": "https://www.javbus.com/"})
        problem = _http_problem(result)
        if problem:
            return FetchOutcome(self.name, problem, latency_ms=_latency_ms(started), http_status=result.status,
                                error=_problem_error(result, problem), host=_host_of(url), url=url)
        if _looks_challenge(result.text):
            return FetchOutcome(self.name, STATUS_BLOCKED, latency_ms=_latency_ms(started),
                                http_status=result.status, error="challenge_page", host=_host_of(url), url=url)
        lower = result.text.lower()
        if "404" in lower and ("not found" in lower or "頁面不存在" in result.text or "页面不存在" in result.text):
            return FetchOutcome(self.name, STATUS_NOT_FOUND, latency_ms=_latency_ms(started),
                                http_status=result.status, error="not_found", host=_host_of(url), url=url)
        payload = parse_javbus_html(result.text, parsed)
        if not payload.get("title") and not payload.get("cover") and not payload.get("actors"):
            return FetchOutcome(self.name, STATUS_NOT_FOUND, latency_ms=_latency_ms(started),
                                http_status=result.status, error="empty_record", host=_host_of(url), url=url)
        record = normalize_record(parsed, self.name, source_url=url, **payload)
        record["number"] = clean_line(payload.get("number") or parsed.display_number, 64)
        record["stills"] = list(record.get("stills") or [])[:max(1, int(max_stills or 20))]
        return FetchOutcome(self.name, STATUS_OK, latency_ms=_latency_ms(started), http_status=result.status,
                            record=record, host=_host_of(url), url=url)


# ---------------------------------------------------------------- DMM/FANZA


def dmm_content_id(parsed: numbers.ParsedNumber) -> str:
    """DMM 数字商品 cid：字母前缀 + 5 位补零数字（不足/超长或非纯字母前缀返回空串）。"""
    if not parsed.matched or parsed.display_number.startswith("FC2"):
        return ""
    hit = re.fullmatch(r"([A-Za-z]+)-(\d{2,6})", parsed.display_number)
    if not hit:
        return ""
    digits = hit.group(2)
    return f"{hit.group(1).lower()}{digits.zfill(5) if len(digits) <= 5 else digits}"


def _jsonld_nodes(value: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _jsonld_nodes(child)
    elif isinstance(value, list):
        for item in value:
            yield from _jsonld_nodes(item)


def _extract_jsonld(html_text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for raw in re.findall(r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", html_text, re.I | re.S):
        try:
            parsed = json.loads(raw.strip())
        except Exception:
            continue
        out.extend(_jsonld_nodes(parsed))
    return out


def _jsonld_movie(nodes: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    def score(node: Dict[str, Any]) -> int:
        keys = ("name", "datePublished", "duration", "actor", "director", "description", "image", "genre")
        return sum(1 for key in keys if node.get(key))

    candidates = [node for node in nodes if isinstance(node.get("name"), str) and score(node) >= 2]
    if not candidates:
        return None
    return max(candidates, key=score)


def parse_dmm_html(html_text: str, requested: numbers.ParsedNumber, cid: str) -> Dict[str, Any]:
    """解析 DMM/FANZA 商品页（JSON-LD 优先，HTML 标题/样图/演员链接兜底）。"""
    nodes = _extract_jsonld(html_text)
    movie = _jsonld_movie(nodes) or {}
    root = _parse_html(html_text)
    h1 = next((node for node in root.iter() if node.tag == "h1"), None)
    title = clean_line(movie.get("name") or (h1.text() if h1 else ""), 300)
    if not title:
        title_tag = next((node for node in root.iter() if node.tag == "title"), None)
        raw = clean_line(title_tag.text() if title_tag else "", 300)
        raw = re.sub(r"\s*[-|｜]\s*(?:FANZA|DMM).*$", "", raw, flags=re.I).strip()
        if raw and "404" not in raw and "not found" not in raw.lower():
            title = raw
    description = clean_text(movie.get("description") or movie.get("abstract") or "", 4000)
    actors = _names(movie.get("actor") or movie.get("actors"))
    if not actors:
        actors = [
            clean_line(node.text(), 120)
            for node in root.find_all(lambda n: n.tag == "a" and "article=actress" in str(n.attrs.get("href") or ""))
            if clean_line(node.text(), 120)
        ]
    directors = _names(movie.get("director") or movie.get("directors"))
    studio_obj = movie.get("productionCompany") or movie.get("brand") or movie.get("maker") or ""
    studio = _single_name(studio_obj)
    label = _single_name(movie.get("brand")) if movie.get("brand") else ""
    series_val = movie.get("isPartOf") or movie.get("series") or ""
    series = _single_name(series_val)
    tags = _names(movie.get("genre") or movie.get("keywords"))
    if not tags:
        tags = [
            clean_line(node.text(), 120)
            for node in root.find_all(lambda n: n.tag == "a" and "article=keyword" in str(n.attrs.get("href") or ""))
            if clean_line(node.text(), 120)
        ]
    cover = _first_url(movie.get("image") or movie.get("thumbnailUrl"))
    if not cover:
        hit = re.search(r"https://pics\.dmm\.co\.jp/[^\s\"'<>]+?pl\.jpg", html_text)
        if hit:
            cover = clean_https_url(hit.group(0))
    stills = clean_string_list(
        re.findall(r"https://pics\.dmm\.co\.jp/[^\s\"'<>]+?jp-\d+\.jpg", html_text),
        limit=100, item_limit=1000,
    )
    runtime = numbers.runtime_minutes(movie.get("duration"))
    if not runtime:
        hit = re.search(r"(?:収録時間|収录时间|再生時間)[^0-9]{0,40}(\d{1,3})\s*(?:分|min)", html_text)
        if hit:
            runtime = numbers.runtime_minutes(hit.group(1))
    video = movie.get("video")
    trailer = ""
    if isinstance(video, dict):
        trailer = clean_https_url(video.get("contentUrl") or video.get("url"))
    if not trailer:
        hit = re.search(r"https://cc3001\.dmm\.co\.jp/[^\s\"'<>]+?\.mp4", html_text)
        if hit:
            trailer = clean_https_url(hit.group(0))
    return {
        "number": requested.display_number,
        "title": title,
        "plot": description,
        "actors": actors,
        "tags": tags,
        "studio": studio,
        "label": label,
        "series": series,
        "director": directors[0] if directors else "",
        "release_date": movie.get("datePublished") or "",
        "runtime_min": runtime,
        "cover": cover,
        "stills": stills,
        "trailer_url": trailer,
        "source_url": f"https://www.dmm.co.jp/digital/videoa/-/detail/=/cid={cid}/",
    }


class DmmSource:
    name = "dmm"
    allowed_hosts = DMM_HOSTS

    def fetch(self, parsed: numbers.ParsedNumber, client: HttpClient, *, max_stills: int = 20) -> FetchOutcome:
        started = _now()
        cid = dmm_content_id(parsed)
        if not cid:
            return FetchOutcome(self.name, STATUS_SKIPPED, error="unsupported_number")
        url = f"https://www.dmm.co.jp/digital/videoa/-/detail/=/cid={quote(cid)}/"
        result = client.get(
            url,
            allowed_hosts=self.allowed_hosts,
            headers={"Cookie": "age_check_done=1", "Accept-Language": "ja-JP,ja;q=0.9"},
        )
        problem = _http_problem(result)
        if problem:
            return FetchOutcome(self.name, problem, latency_ms=_latency_ms(started), http_status=result.status,
                                error=_problem_error(result, problem), host=_host_of(url), url=url)
        if _looks_challenge(result.text):
            return FetchOutcome(self.name, STATUS_BLOCKED, latency_ms=_latency_ms(started),
                                http_status=result.status, error="challenge_page", host=_host_of(url), url=url)
        jsonld = _extract_jsonld(result.text)
        payload = parse_dmm_html(result.text, parsed, cid)
        if "年齢認証" in result.text and not jsonld and not payload.get("cover") and not payload.get("stills"):
            return FetchOutcome(self.name, STATUS_BLOCKED, latency_ms=_latency_ms(started),
                                http_status=result.status, error="age_check_page", host=_host_of(url), url=url)
        if not payload.get("title") and not payload.get("cover"):
            return FetchOutcome(self.name, STATUS_NOT_FOUND, latency_ms=_latency_ms(started),
                                http_status=result.status, error="empty_record", host=_host_of(url), url=url)
        record = normalize_record(parsed, self.name, **payload)
        record["stills"] = list(record.get("stills") or [])[:max(1, int(max_stills or 20))]
        return FetchOutcome(self.name, STATUS_OK, latency_ms=_latency_ms(started), http_status=result.status,
                            record=record, host=_host_of(url), url=url)


# ---------------------------------------------------------------- JavDB（复用现有链路）


def javdb_fields(raw: Dict[str, Any], parsed: numbers.ParsedNumber) -> Dict[str, Any]:
    """把现有 JavdbClient.detail()/javdbweb 返回映射成统一字段。"""
    title = clean_line(raw.get("title") or raw.get("origin_title") or "", 300)
    origin = clean_line(raw.get("origin_title") or "", 300)
    actors: List[str] = []
    for item in raw.get("actors") or []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("name_zht") or ""
        else:
            name = str(item or "")
        if name:
            actors.append(str(name))
    tags: List[str] = []
    for item in raw.get("tags") or []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("label") or ""
        else:
            name = str(item or "")
        if name:
            tags.append(str(name))
    stills: List[str] = []
    for item in raw.get("preview_images") or []:
        if isinstance(item, dict):
            url = item.get("large_url") or item.get("url") or item.get("thumb_url") or ""
        else:
            url = str(item or "")
        if url:
            stills.append(url)
    if not stills:
        stills = list(raw.get("stills") or raw.get("samples") or [])
    raw_id = clean_line(raw.get("id") or "", 64)
    source_url = f"https://javdb.com/v/{raw_id}" if re.fullmatch(r"[A-Za-z0-9]{2,32}", raw_id) else ""
    return {
        "number": clean_line(raw.get("number") or parsed.display_number, 64),
        "title": title,
        "title_zh": clean_line(raw.get("title_zh") or raw.get("title_cn") or "", 300),
        "title_ja": clean_line(raw.get("title_ja") or origin, 300),
        "plot": clean_text(raw.get("plot") or raw.get("summary") or raw.get("description") or "", 4000),
        "actors": actors,
        "tags": tags,
        "studio": clean_line(raw.get("maker_name") or raw.get("maker") or raw.get("studio") or "", 200),
        "label": clean_line(raw.get("label") or raw.get("distributor") or "", 200),
        "series": clean_line(raw.get("series") or "", 200),
        "director": clean_line(raw.get("director") or "", 200),
        "release_date": raw.get("release_date") or raw.get("date") or "",
        "runtime_min": raw.get("duration") or raw.get("runtime_min") or raw.get("runtime") or 0,
        "cover": raw.get("cover_url") or raw.get("cover") or raw.get("thumb_url") or "",
        "stills": stills,
        "source_url": source_url,
    }


class JavDbSource:
    """复用插件现有 JavDB 详情回调，不走新 HTTP 栈。"""

    name = "javdb"

    def __init__(self, detail_fetcher: Callable[[str], Optional[Dict[str, Any]]],
                 error_getter: Optional[Callable[[str], str]] = None):
        self._fetch = detail_fetcher
        self._error = error_getter

    def fetch(self, parsed: numbers.ParsedNumber, client: Optional[HttpClient] = None, *,
              max_stills: int = 20) -> FetchOutcome:
        started = _now()
        if not callable(self._fetch):
            return FetchOutcome(self.name, STATUS_SKIPPED, error="not_configured")
        try:
            raw = self._fetch(parsed.display_number)
        except Exception as error:
            return FetchOutcome(self.name, STATUS_ERROR, latency_ms=_latency_ms(started),
                                error=scrub_secrets(f"{type(error).__name__}: {str(error)[:160]}"))
        if not isinstance(raw, dict) or raw.get("error") or raw.get("success") is False:
            reason = ""
            if isinstance(raw, dict):
                reason = clean_text(raw.get("error") or raw.get("message") or "", 160)
            if not reason and callable(self._error):
                try:
                    reason = str(self._error(parsed.display_number) or "")
                except Exception:
                    reason = ""
            return FetchOutcome(self.name, STATUS_ERROR, latency_ms=_latency_ms(started),
                                error=scrub_secrets(reason or "no_result")[:200])
        payload = javdb_fields(raw, parsed)
        record = normalize_record(parsed, self.name, **{**payload, "number": parsed.display_number})
        # 保留 JavDB 声称番号供聚合器校验。
        record["number"] = payload.get("number") or parsed.display_number
        record["stills"] = list(record.get("stills") or [])[:max(1, int(max_stills or 20))]
        if not (record.get("title") or record.get("cover") or record.get("actors")):
            return FetchOutcome(self.name, STATUS_NOT_FOUND, latency_ms=_latency_ms(started), error="empty_record")
        return FetchOutcome(self.name, STATUS_OK, latency_ms=_latency_ms(started), record=record)


class ScrapeSourceError(Exception):
    """适配器层异常（保留给调用方注入的 fetcher 使用）。"""


DEFAULT_ADAPTERS = {
    "r18": R18Source,
    "javbus": JavBusSource,
    "dmm": DmmSource,
}
