"""
探索源的关键词搜索适配：统一返回联合搜索使用的媒体字典记录。

正常无结果返回空列表，网络错误和无效响应交给聚合器统一处理。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import html
import re
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TIMEOUT = 8

# 芒果 TV 搜索接口前端签名密钥（公开网页 JS 常量）
_MANGO_SEARCH_SIGN_SECRET = "xHAa3YZflWLogZUOzl"
_MANGO_URI_SAFE = ";,/?:@&=+$#-_.!~*'()"


def _result_list(payload: Any, field: str) -> List[Dict[str, Any]]:
    """区分正常空列表与格式异常的结果，保留混合列表里的有效对象。"""
    if not isinstance(payload, dict) or not isinstance(payload.get(field), list):
        raise ValueError("搜索响应缺少列表")
    items = payload[field]
    rows = [row for row in items if isinstance(row, dict)]
    if items and not rows:
        raise ValueError("搜索结果条目格式异常")
    return rows


def _require_success(payload: Any, success_codes: tuple[str, ...] = ("0", "200")) -> None:
    """明确失败的业务状态不能当作空搜索；缺省状态交给列表结构校验。"""
    if not isinstance(payload, dict):
        raise ValueError("搜索响应格式异常")
    if payload.get("success") is False:
        raise ValueError("搜索请求被拒绝")
    numeric_codes = {int(code) for code in success_codes if code.isdigit()}
    for field in ("code", "ret"):
        value = payload.get(field)
        if value in (None, ""):
            continue
        text = str(value).strip()
        if text in success_codes:
            continue
        if text.isdigit() and int(text) in numeric_codes:
            continue
        raise ValueError("搜索返回业务错误")


def _strip_html(value: Any) -> str:
    """移除搜索高亮标签并还原 HTML 实体。"""
    text = re.sub(r"<[^>]+>", "", str(value or ""))
    return html.unescape(text).strip()


def _normalize_year(value: Any) -> Optional[str]:
    """从年份、日期时间或 Unix 时间戳中提取四位年份。"""
    if value is None or value == "":
        return None
    text = str(value).strip()
    if re.fullmatch(r"\d{9,16}", text):
        try:
            timestamp = float(text)
        except (TypeError, ValueError):
            timestamp = 0.0
        if timestamp > 0:
            if len(text) >= 12:
                timestamp /= 1000.0
            try:
                return str(_dt.datetime.fromtimestamp(timestamp, _dt.timezone.utc).year)
            except (OverflowError, OSError, ValueError):
                pass
    match = re.search(r"(19|20)\d{2}", text)
    return match.group(0) if match else None


def _poster_url(value: Any) -> Optional[str]:
    """规范化海报地址：补协议并把咪咕 http 图片转为 https。"""
    text = str(value or "").strip()
    if not text:
        return None
    if text.startswith("//"):
        text = f"https:{text}"
    if text.startswith("http://wapx.cmvideo.cn:8080"):
        text = text.replace("http://wapx.cmvideo.cn:8080", "https://wapx.cmvideo.cn", 1)
    return text


def _media_type(label: Any) -> str:
    """统一探索源搜索结果的媒体类型为电影/电视剧。"""
    text = str(label or "")
    if "电影" in text or text.strip().lower() in {"movie", "film"}:
        return "电影"
    return "电视剧"


def _to_float(value: Any) -> Optional[float]:
    """安全转换评分。"""
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _record(
    media_source: str,
    media_id: Any,
    title: Any,
    *,
    year: Any = None,
    media_type: Any = "电视剧",
    poster_path: Any = None,
    vote_average: Any = None,
    overview: Any = None,
    original_title: Any = None,
) -> Optional[Dict[str, Any]]:
    """构造联合搜索使用的规范媒体记录。"""
    clean_id = str(media_id or "").strip()
    clean_title = _strip_html(title)
    if not clean_id or not clean_title:
        return None
    overview_text = _strip_html(overview)
    original_text = _strip_html(original_title)
    return {
        "media_source": media_source,
        "media_id": clean_id,
        "title": clean_title,
        "original_title": original_text or None,
        "year": _normalize_year(year),
        "type": _media_type(media_type),
        "poster_path": _poster_url(poster_path),
        "vote_average": _to_float(vote_average),
        "overview": overview_text or None,
    }


def search_tencentvideo(keyword: str) -> List[Dict[str, Any]]:
    """通过腾讯视频搜索接口查找影视条目。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    url = (
        "https://pbaccess.video.qq.com/trpc.videosearch.mobile_search."
        "MultiTerminalSearch/MbSearch?vplatform=2"
    )
    payload = {
        "version": "25071701",
        "clientType": 1,
        "filterValue": "",
        "uuid": "0379274D-05A0-4EB6-A89C-878C9A460426",
        "query": keyword,
        "retry": 0,
        "pagenum": 0,
        "isPrefetch": True,
        "pagesize": 20,
        "queryFrom": 0,
        "searchDatakey": "",
        "transInfo": "",
        "isneedQc": True,
        "preQid": "",
        "adClientInfo": "",
        "extraInfo": {
            "multi_terminal_pc": "1",
            "themeType": "1",
            "sugRelatedIds": "{}",
            "appVersion": "",
        },
    }
    headers = {
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json",
        "Origin": "https://v.qq.com",
        "Referer": "https://v.qq.com/",
    }
    response = requests.post(url, json=payload, headers=headers, timeout=TIMEOUT)
    response.raise_for_status()
    data = response.json()
    _require_success(data)
    result_data = data.get("data")
    if str(data.get("ret")) != "0" or not isinstance(result_data, dict):
        raise ValueError("腾讯视频搜索失败")
    items = None
    if "areaBoxList" in result_data:
        try:
            boxes = _result_list(result_data, "areaBoxList")
            if boxes and not any(box.get("boxId") for box in boxes):
                raise ValueError("腾讯视频搜索结果分区格式异常")
            main_box = next((box for box in boxes if box.get("boxId") == "MainNeed"), None)
            items = _result_list(main_box, "itemList") if main_box is not None else []
        except ValueError:
            # 主结果有问题时仍尝试普通列表，两个路径均无效才报告失败。
            pass
    if not items and "normalList" in result_data:
        items = _result_list(result_data["normalList"], "itemList")
    if items is None:
        raise ValueError("腾讯视频搜索响应缺少有效列表")
    results: List[Dict[str, Any]] = []
    seen = set()
    allowed_types = {
        "电视剧",
        "电影",
        "动漫",
        "纪录片",
        "综艺",
        "综艺节目",
        "少儿",
    }
    for item in items[:30]:
        video = item.get("videoInfo") or {}
        cid = str((item.get("doc") or {}).get("id") or "").strip()
        if not cid or cid in seen:
            continue
        type_name = str(video.get("typeName") or "")
        if type_name not in allowed_types:
            continue
        if not _normalize_year(video.get("year")) or str(video.get("year")) == "0":
            continue
        sites = (video.get("playSites") or []) + (video.get("episodeSites") or [])
        if sites and not any(
            str(site.get("enName") or "").lower() == "qq"
            or "腾讯" in str(site.get("showName") or "")
            for site in sites
            if isinstance(site, dict)
        ):
            continue
        record = _record(
            "tencentvideo",
            cid,
            video.get("title"),
            year=video.get("year"),
            media_type=_media_type(type_name),
            poster_path=video.get("imgUrl"),
            overview=video.get("description"),
        )
        if record:
            seen.add(cid)
            results.append(record)
    return results[:20]


def search_bilibili(keyword: str) -> List[Dict[str, Any]]:
    """通过哔哩哔哩搜索接口查找番剧与影视条目。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    results: List[Dict[str, Any]] = []
    seen = set()
    successful = 0
    with requests.Session() as session:
        session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Referer": "https://search.bilibili.com/",
                "Accept": "application/json, text/plain, */*",
            }
        )
        try:
            session.get("https://www.bilibili.com/", timeout=1.5)
        except requests.RequestException:
            pass
        for search_type in ("media_bangumi", "media_ft"):
            try:
                response = session.get(
                    "https://api.bilibili.com/x/web-interface/search/type",
                    params={"search_type": search_type, "keyword": keyword, "page": 1},
                    timeout=3.5,
                )
                response.raise_for_status()
                data = response.json() or {}
                _require_success(data, ("0",))
                if str(data.get("code")) != "0":
                    continue
                rows = _result_list(data.get("data"), "result")
            except (requests.RequestException, ValueError, AttributeError):
                continue
            successful += 1
            for row in rows[:15]:
                # 详情接口只接受 media_id，不能把 season_id 当成同一个编号。
                media_id = str(row.get("media_id") or "").strip()
                if not media_id or media_id == "0" or media_id in seen:
                    continue
                season_type_name = str(row.get("season_type_name") or "")
                score_info = row.get("media_score") or {}
                record = _record(
                    "bilibili",
                    media_id,
                    row.get("title") or row.get("org_title"),
                    year=row.get("pubtime") or row.get("pubdate"),
                    media_type=_media_type(season_type_name),
                    poster_path=row.get("cover"),
                    vote_average=score_info.get("score"),
                    overview=row.get("desc"),
                    original_title=row.get("org_title"),
                )
                if record:
                    seen.add(media_id)
                    results.append(record)
    if not successful:
        raise ValueError("哔哩哔哩搜索失败")
    return results[:20]


def search_iqiyi(keyword: str) -> List[Dict[str, Any]]:
    """通过爱奇艺搜索接口查找专辑条目。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    response = requests.get(
        "https://mesh.if.iqiyi.com/portal/lw/search/homePageV3",
        params={
            "key": keyword,
            "pageNum": 1,
            "pageSize": 15,
            "source": "default",
            "version": "17.084.26143",
            "device_id": "4b0c3e7cb568d5e6ccc4bf823293e709",
        },
        headers={
            "User-Agent": USER_AGENT,
            "Referer": "https://www.iqiyi.com/",
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json() or {}
    _require_success(payload, ("0", "200", "A00000"))
    templates = _result_list(payload.get("data"), "templates")
    results: List[Dict[str, Any]] = []
    seen = set()
    for template in templates:
        if template.get("template") != 101:
            continue
        album = template.get("albumInfo") or {}
        album_id = album.get("qipuId") or album.get("playQipuId")
        if not album_id:
            continue
        media_id = str(album_id).strip()
        if media_id in seen:
            continue
        channel = str(album.get("channel") or "")
        year_info = album.get("year")
        year = year_info.get("value") if isinstance(year_info, dict) else year_info
        record = _record(
            "iqiyi",
            media_id,
            album.get("title"),
            year=year,
            media_type=_media_type(channel),
            poster_path=album.get("img") or album.get("imgH"),
            overview=album.get("introduction") or album.get("brief"),
        )
        if record:
            seen.add(media_id)
            results.append(record)
        if len(results) >= 15:
            break
    return results


def search_cctv(keyword: str) -> List[Dict[str, Any]]:
    """通过央视搜索接口查找标题完全匹配的条目。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    normalized_keyword = _normalize_title(keyword)
    if not normalized_keyword:
        return []
    response = requests.get(
        "https://search.cctv.com/ifsearch.php",
        params={
            "qtext": keyword,
            "type": "video",
            "page": 1,
            "sort": "relevance",
            "pageSize": 20,
        },
        headers={
            "User-Agent": USER_AGENT,
            "Referer": "https://search.cctv.com/",
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json() or {}
    _require_success(payload)
    rows = _result_list(payload, "list")
    results: List[Dict[str, Any]] = []
    seen = set()
    for row in rows:
        title = _strip_html(row.get("all_title") or row.get("title"))
        if _normalize_title(title) != normalized_keyword:
            continue
        media_id = str(row.get("id") or "").strip()
        if not media_id or media_id in seen:
            continue
        record = _record(
            "cctv",
            media_id,
            title,
            year=row.get("uploadtime"),
            media_type="电视剧",
            poster_path=row.get("imglink"),
        )
        if record:
            seen.add(media_id)
            results.append(record)
    return results[:10]


def search_mangguo(keyword: str) -> List[Dict[str, Any]]:
    """通过芒果 TV 签名搜索接口查找芒果自有条目。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    params: Dict[str, str] = {
        "allowedRC": "1",
        "src": "mgtv",
        "did": str(uuid.uuid4()),
        "timestamp": _dt.datetime.now(_dt.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "signVersion": "1",
        "signNonce": uuid.uuid4().hex,
        "q": keyword,
        "pn": "1",
        "pc": "15",
        "uid": "",
        "corr": "0",
        "_support": "10000000",
    }
    sign_query = "&".join(
        f"{urllib.parse.quote(key, safe=_MANGO_URI_SAFE)}="
        f"{urllib.parse.quote(value, safe=_MANGO_URI_SAFE)}"
        for key, value in sorted(params.items())
        if value
    )
    signature = hashlib.md5(
        (_MANGO_SEARCH_SIGN_SECRET + sign_query + _MANGO_SEARCH_SIGN_SECRET).encode(
            "utf-8"
        )
    ).hexdigest()
    url = (
        "https://mobileso.bz.mgtv.com/pc/search/v2?"
        + urllib.parse.urlencode(params)
        + "&signature="
        + signature
    )
    response = requests.get(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Referer": "https://www.mgtv.com/",
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json() or {}
    _require_success(payload)
    contents = _result_list(payload.get("data"), "contents")
    results: List[Dict[str, Any]] = []
    seen = set()
    for content in contents:
        data = content.get("data") or {}
        source_list = data.get("sourceList") or []
        # 搜索接口聚合了其它站点，只有芒果自有源才计入芒果 TV 标签
        if not any(
            str(site.get("source") or "").lower() == "imgo"
            or "芒果" in str(site.get("name") or "")
            for site in source_list
            if isinstance(site, dict)
        ):
            continue
        title = (
            data.get("hitTitle")
            or content.get("title")
            or content.get("name")
            or data.get("title")
        )
        rpt = str(data.get("rpt") or "")
        id_match = re.search(r"[?&]id=([^&]+)", rpt)
        media_id = (
            (id_match.group(1) if id_match else None)
            or data.get("id")
            or data.get("clipId")
            or content.get("id")
        )
        if not media_id:
            continue
        media_id = str(media_id).strip()
        if media_id in seen:
            continue
        type_label = ""
        for desc in data.get("desc") or []:
            if isinstance(desc, dict) and desc.get("label") == "类型":
                type_label = desc.get("text") or ""
                break
        if not type_label:
            type_label = content.get("type") or ""
        record = _record(
            "mangguo",
            media_id,
            title,
            year=data.get("playTime"),
            media_type=_media_type(type_label),
            poster_path=data.get("pic"),
            overview=data.get("story"),
            vote_average=data.get("score"),
        )
        if record:
            seen.add(media_id)
            results.append(record)
    return results[:15]


def search_migu(keyword: str) -> List[Dict[str, Any]]:
    """通过咪咕视频开放搜索接口查找长视频条目。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    pack_id = (
        "1002581,1002601,1003861,1003862,1003863,1003864,1003865,1003866,"
        "1004041,1004121,1004261,1004262,1004281,1004321,1004262,1004281,"
        "1004322,1004421,1004422,1002781,1004301,1004641,1004761,1005061,"
        "1005261,1005301,1005321,1005361,1005362,1005341,1005342,1005521,"
        "1005722,1005721,1015749,1015761,1015760,1015762,1015763,1015768,"
        "1015786,1015790,1015812,1015813,1015814,1015815,1015816,1015817,"
        "1015820,1015819,1015821"
    )
    payload = {
        "appVersion": "6.1.1.00",
        "ct": 101,
        "isCorrectWord": 1,
        "k": keyword,
        "mediaSource": 9000000,
        "packId": pack_id,
        "pageIdx": 1,
        "pageSize": 15,
        "sid": "1X4A395AL3XS3UV5MT8PQ1L5JUYK6KFM8VKDSDD48S5Y7YX5WY1MOUHRT6512988",
        "copyrightTerminal": 3,
        "searchScene": 2,
        "uiVersion": "A3.26.0",
    }
    response = requests.post(
        "https://jadeite.migu.cn/search/v3/open-search",
        json=payload,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Origin": "https://www.miguvideo.com",
            "Referer": "https://www.miguvideo.com/",
            "appId": "miguvideo",
            "terminalId": "www",
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload_data = response.json() or {}
    _require_success(payload_data)
    rows = _result_list(payload_data.get("body"), "contentInfoList")
    results: List[Dict[str, Any]] = []
    seen = set()
    for row in rows:
        asset = row.get("shortMediaAsset") or {}
        if not asset.get("isLong"):
            continue
        media_id = str(asset.get("pID") or "").strip()
        if not media_id or media_id in seen:
            continue
        h5_pics = asset.get("h5pics") or {}
        pics = asset.get("pics") or {}
        poster = (
            (h5_pics.get("highResolutionV") if isinstance(h5_pics, dict) else None)
            or (h5_pics.get("lowResolutionV") if isinstance(h5_pics, dict) else None)
            or (pics.get("highResolutionV") if isinstance(pics, dict) else None)
            or (pics.get("lowResolutionV") if isinstance(pics, dict) else None)
        )
        record = _record(
            "migu",
            media_id,
            asset.get("name"),
            year=asset.get("year"),
            media_type=_media_type(asset.get("contDisplayName")),
            poster_path=poster,
            overview=asset.get("subTitle"),
        )
        if record:
            seen.add(media_id)
            results.append(record)
    return results[:15]


def _normalize_title(value: Any) -> str:
    """生成仅保留字母数字和汉字的标题匹配键。"""
    text = str(value or "").casefold()
    return "".join(ch for ch in text if ch.isalnum())


EXPLORE_SEARCH_ADAPTERS = {
    "tencentvideo": search_tencentvideo,
    "bilibili": search_bilibili,
    "cctv": search_cctv,
    "mangguo": search_mangguo,
    "migu": search_migu,
    "iqiyi": search_iqiyi,
}
