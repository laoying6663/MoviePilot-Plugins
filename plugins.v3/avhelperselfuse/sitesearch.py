"""站点搜索适配层：把 AV 番号真正送进 PT 站点索引（插件自有索引路径）。

MP 原生站点搜索为什么搜不到 AV（2026-10-11 在真机逐条实测）：

- **馒头**：宿主 `MTorrentSpider` 搜索只带电影/剧集/音乐分类，且**不发 `mode` 参数**，
  成人区永远进不了结果集（实测 normal 模式 `keyword=SSIS-001` → 0 条；
  `mode=adult` + 同关键词 → 3 条，分类 410/429 等）。成人区必须显式 `"mode": "adult"`。
- **肉丝（Rousi）**：宿主 `RousiSpider` 会按媒体类型追加 `category` 过滤
  （实测 `category=movie` + `keyword=MIDV` → 0 条；**不带 category** → 6 条，含 9kg 区）。
  肉丝的搜索本身就同时包含成人与正常内容，所以「不带分类」才是正确用法——
  这就是要参考的肉丝逻辑：番号搜索**不要带媒体类型过滤**。
- **老师（NicePT）**：NexusPHP 全站，列表页 `torrents.php`，`search_area=0`（标题）；
  全站基本为 AV 资源，且带全站 H&R 标记。
- **PT 时间（PTTime）**：成人区在独立页面 `adults.php`，关键词搜索 `search_area=1`
  （标题&副标题）；MP 原生索引器只搜普通列表，9kg 资源进不了结果集。
- **其它站点**：仍交给 MP 原生索引器（`chain.search_site_torrents`），但同样不带 `mtype`，
  避免站点索引器按分类把成人内容排除在外。

NicePT / PTTime 的站点规则（2027-01-02 查看）：NicePT 公开规则未单列自动化条款；
PTTime 规则页需登录、robots.txt 为 `Disallow: /`，未能核实公开条款。两站适配器因此
严格遵守现有防频控：每次搜索/浏览只发一个请求，站点可用性、全局节流、单站小时上限与
403/429 冷却全部沿用 `tasks.py` / `ptsquare.py` 的 `RateLimiter`，不重试、不并发。

下载内容解析也收在这里：插件的 `self.chain` 只有 `download()`，拿不到 MP
DownloadChain 的 `download_torrent()`，因此 `[base64]{url}` 两段式 enclosure
必须由插件自己换票、取回种子字节，再交给下载链（换票协议与 MP 内部完全一致）。

站点主机名统一走 `site_host()`：宿主给的 `domain` 可能是裸域名**也可能是空**，而 `url` 一定是
完整地址（`https://rousi.pro/`）。把 `url` 当主机名拼进 enclosure 就会得到
`https://https://rousi.pro//api/v1/torrents/2335` —— 请求直接抛 `InvalidURL`，界面只看到一句
「站点换票失败，无法取得种子下载地址」（2026-10-11 真机故障，肉丝 IPZZ-236）。
`normalize_url()` 负责把**已经存进任务候选**的这类坏地址就地修回来，不必重新搜种。

模块顶只用标准库，宿主 HTTP 工具在使用处延迟导入——这样纯函数（参数构造、结果映射、
enclosure 编解码）可以在无宿主环境下单测。
"""

import base64
import json
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

# 站点适配器
ADAPTER_MTEAM = "mteam"
ADAPTER_ROUSI = "rousi"
ADAPTER_NICEPT = "nicept"
ADAPTER_PTTIME = "pttime"
ADAPTER_MP = "mp"

# 站点域名特征（命中即用对应适配器；域名可能带端口/子域，用包含判断）
MTEAM_DOMAINS = ("m-team.cc", "mteam.cc", "m-team.io")
ROUSI_DOMAINS = ("rousi.pro", "rousi.cc", "rousi.org")
NICEPT_DOMAINS = ("nicept.net",)
PTTIME_DOMAINS = ("pttime.org",)

ADAPTER_LABELS = {
    ADAPTER_MTEAM: "馒头成人区（mode=adult）",
    ADAPTER_ROUSI: "肉丝全站（不带分类过滤）",
    ADAPTER_NICEPT: "老师全站（NexusPHP）",
    ADAPTER_PTTIME: "PT时间成人区（9kg）",
    ADAPTER_MP: "MoviePilot 原生索引器（不带媒体类型）",
}

# 馒头成人区的**真人 JAV** 分类 ID（实测：有码 410/424/431/437，无码 429/430/432/426）。
# 必须限定在这 8 个分类内：`mode=adult` 下 413 韩漫、411 游戏、412 动画、440 同性等杂项
# 与真人 JAV 混在同一个列表里，不筛分类的「最新发布」会被这些内容占满。
MTEAM_JAV_CENSORED = ["410", "424", "431", "437"]
MTEAM_JAV_UNCENSORED = ["429", "430", "432", "426"]
MTEAM_JAV_ALL = MTEAM_JAV_CENSORED + MTEAM_JAV_UNCENSORED
# 成人区浏览的页大小：馒头接口按页返回，100 是实测可接受的上限
BROWSE_PAGE_SIZE = 100

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
PAGE_SIZE = 50
TIMEOUT = 20
# `[base64 换票参数]{换票地址}`，与 MP 的 enclosure 协议一致
RECIPE_RE = re.compile(r"^\[(.*)\](.*)$", re.S)
# 地址开头的一个协议头。`normalize_url` 只按「协议头写了两遍」这一种形态修坏数据，
# 不无条件按 `://` 切分——查询串里合法带着 `://` 的直链会被切坏。
_SCHEME_RE = re.compile(r"^[a-zA-Z][\w+.\-]*://")

# M-Team 促销系数（与宿主 MTorrentSpider 保持一致）
_MT_DOWNLOAD_FACTOR = {
    "FREE": 0.0, "PERCENT_50": 0.5, "PERCENT_70": 0.3,
    "_2X_FREE": 0.0, "_2X_PERCENT_50": 0.5,
}
_MT_UPLOAD_FACTOR = {"_2X": 2.0, "_2X_FREE": 2.0, "_2X_PERCENT_50": 2.0}

# 馒头自带的元数据字段映射（2026-10-11 用 240 条成人区样本交叉统计得出：
# 名字含 1080p 的 65 条全部 standard=1、含 720p 的 59 条全为 3、含 2160p/4K 的 64 条全为 6；
# 名字含 H265/x265 的样本 videoCodec=16，其余为 1）。只映射有证据的值，未验证的留空走标题正则。
MTEAM_STANDARD = {"1": "1080p", "3": "720p", "6": "2160p"}
MTEAM_VIDEO_CODEC = {"1": "H264", "16": "H265"}
_UNCENSORED_MARKERS = ("无码", "無碼", "破解", "流出", "uncensored", "leak")


def _warn(message: str) -> None:
    """写宿主日志（延迟导入，保持本模块在无宿主环境下可单测）。"""
    try:
        from app.sdk.logging import logger

        logger.warning(f"AVHelper {message}")
    except Exception:
        pass


def mteam_hints(row: Dict[str, Any]) -> Dict[str, Any]:
    """从馒头自带元数据生成打分提示（比只看种名可靠）。

    馒头成人区每条结果都带 `standard`（分辨率）、`videoCodec`、`hasChineseSubtitle`
    （中文字幕标记）与 `smallDescr`（含「[无码破解]」这类前缀），这些比种名正则准得多。
    `labelsNew` 是站点的标签数组（`AI破解` / `中字` / `4k`），命中即可直接当判据。
    """
    status_text = f"{row.get('name') or ''} {row.get('smallDescr') or ''}".lower()
    labels = row.get("labelsNew") or []
    if not isinstance(labels, list):
        labels = []
    label_text = " ".join(str(x) for x in labels)
    status = row.get("status") or {}
    dvf, _uvf, _freedate = mteam_discount(status)
    res_hint = MTEAM_STANDARD.get(str(row.get("standard") or ""), "")
    if not res_hint and "4k" in label_text.lower():
        # 标签写着 4k 但 `standard` 没映射上（老种子常见）：按 4K 认，
        # 否则本地「4K」筛选会把服务端已经筛好的结果又剔掉一遍。
        res_hint = "2160p"
    return {
        "res_hint": res_hint,
        "codec_hint": MTEAM_VIDEO_CODEC.get(str(row.get("videoCodec") or ""), ""),
        "cnsub_hint": bool(row.get("hasChineseSubtitle")) or "中字" in labels,
        "uncensored_hint": any(mark in status_text for mark in _UNCENSORED_MARKERS),
        # AI 破解（`-LTX` / `-LXT`）：标签里写着「AI破解」即认定，退一步才看文本
        "ai_uncensored_hint": ("AI破解" in label_text) or ("ai破解" in status_text),
        "category_id": str(row.get("category") or ""),
        "topping_level": int_of(status.get("toppingLevel")),
        # 促销标签直接由下载系数换算：0 → FREE、0.5 → 50%、0.3 → 30%（PERCENT_70 是「下载计 30%」）
        "discount_label": ("FREE" if dvf <= 0 else f"{int(round(dvf * 100))}%")
        if dvf < 1 else "",
        "cover_hint": _mteam_cover(row),
    }


def _mteam_cover(row: Dict[str, Any]) -> str:
    """馒头 `imageList` 里第一张能过图片代理白名单的地址；一张都不合规就返回空串。

    野图床地址必须在这里丢弃：`/img` 是匿名端点，白名单就是全部防线（见 imgproxy 的说明）。
    """
    images = row.get("imageList") or []
    if not isinstance(images, list):
        return ""
    try:
        from . import imgproxy
    except Exception:
        return ""
    for item in images:
        url = item.get("url") if isinstance(item, dict) else item
        text = str(url or "").strip()
        if text and imgproxy.is_allowed(text):
            return text
    return ""


def text_of(row: Any, key: str, default: Any = "") -> Any:
    """同时兼容 dict 与宿主对象（TorrentInfo）的取字段写法。"""
    if isinstance(row, dict):
        value = row.get(key)
    else:
        value = getattr(row, key, None)
    return default if value is None else value


def int_of(value: Any, default: int = 0) -> int:
    """把接口里的数字字段安全转成整数（可能是字符串）。"""
    try:
        return default if value in (None, "") else int(value)
    except (TypeError, ValueError):
        return default


def _site_hostnames(site: Dict[str, Any]) -> List[str]:
    hosts: List[str] = []
    for value in (site.get("domain"), site.get("url")):
        host = host_of(value).lower()
        if host and not host.startswith("["):
            host = host.split(":", 1)[0]
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def _host_matches(hosts: List[str], domains: Tuple[str, ...]) -> bool:
    for host in hosts:
        for domain in domains:
            if host == domain or host.endswith("." + domain):
                return True
    return False


def detect_adapter(site: Dict[str, Any]) -> str:
    """按域名判断站点该走哪个适配器（匹配目标域名或真实子域名，不做子串匹配）。"""
    hosts = _site_hostnames(site or {})
    if _host_matches(hosts, MTEAM_DOMAINS):
        return ADAPTER_MTEAM
    if _host_matches(hosts, ROUSI_DOMAINS):
        return ADAPTER_ROUSI
    if _host_matches(hosts, NICEPT_DOMAINS):
        return ADAPTER_NICEPT
    if _host_matches(hosts, PTTIME_DOMAINS):
        return ADAPTER_PTTIME
    return ADAPTER_MP


def adapter_label(site: Dict[str, Any]) -> str:
    """给界面看的适配器说明。"""
    return ADAPTER_LABELS.get(detect_adapter(site), ADAPTER_LABELS[ADAPTER_MP])


def host_of(value: Any) -> str:
    """从站点配置字段里取纯主机名（容忍完整地址 / 协议头重复 / 带端口与路径）。

    宿主两个字段的形状并不统一：`domain` 通常是裸域名（实测 `m-team.cc`、`rousi.pro`）
    但可能为空，`url` 则一定是完整地址。这个函数也用于日志，所以绝不能把可能带 token 的
    路径或查询串带出去。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" in text:
        text = text.split("://")[-1]        # 协议头被写了两遍时取最后一段
    return re.split(r"[/?#]", text)[0].rsplit("@", 1)[-1].strip()


def site_host(site: Dict[str, Any]) -> str:
    """站点主机名：优先 `domain`，为空时退回 `url`。

    搜索与下载必须用同一个口径，否则会出现「搜得到、下不了」——2026-10-11 肉丝真机故障：
    搜索那侧自己剥了协议头，enclosure 那侧没有，`domain` 一为空就拼出坏地址。
    """
    site = site or {}
    return host_of(site.get("domain")) or host_of(site.get("url"))


def registered_domain(host: str) -> str:
    """按 MoviePilot 的站点规则取注册域名（≤3 段取末两段，>3 段原样）。

    宿主给插件的索引器配置里 `domain` 可能是入口子域（实测馒头是 `kp.m-team.cc`），
    直接拼 `api.` 会得到不存在的 `api.kp.m-team.cc`。
    """
    labels = [part for part in host_of(host).split(".") if part]
    if not labels:
        return ""
    if len(labels) <= 3:
        return ".".join(labels[-2:]) if len(labels) >= 2 else labels[0]
    return ".".join(labels)


def mteam_api_host(site: Dict[str, Any]) -> str:
    """解析 M-Team API 主机：优先站点配置，其次 `api.<注册域>`。"""
    for key in ("api_domain", "api_host"):
        value = str(site.get(key) or "").strip()
        if value:
            host = value.split("://")[-1].split("/")[0]
            if host:
                return host
    raw = str(site.get("domain") or site.get("url") or "")
    host = raw.split("://")[-1].split("/")[0]
    if host.startswith("api."):
        return host
    base = registered_domain(host)
    return f"api.{base}" if base else "api.m-team.cc"


def mteam_search_payload(keyword: str, mode: Optional[str] = "adult",
                         page: int = 0) -> Dict[str, Any]:
    """构造馒头搜索请求体：成人区必须显式带 mode=adult，且不带分类过滤。"""
    payload: Dict[str, Any] = {
        "keyword": keyword or "",
        "categories": [],
        "pageNumber": int(page or 0) + 1,
        "pageSize": PAGE_SIZE,
        "visible": 1,
    }
    if mode:
        payload["mode"] = mode
    return payload


def mteam_browse_payload(*, categories: Optional[List[str]] = None,
                         labels: Optional[List[str]] = None,
                         keyword: str = "", page: int = 1,
                         page_size: int = BROWSE_PAGE_SIZE) -> Dict[str, Any]:
    """构造馒头成人区「最新发布」请求体（纯函数，便于单测）。

    与 `mteam_search_payload()` 的区别：这里**必须**带分类集合（真人 JAV 的 8 个 ID），
    并按创建时间倒序；标签筛选（`AI破解` / `中字` / `4k`）交给服务端直筛，
    所以有筛选时请求体里会多一个 `labelsNew` 数组。
    """
    payload: Dict[str, Any] = {
        "mode": "adult",
        "categories": list(categories if categories is not None else MTEAM_JAV_ALL),
        "pageNumber": max(1, int(page or 1)),
        "pageSize": max(1, int(page_size or BROWSE_PAGE_SIZE)),
        "sortField": "CREATED_DATE",
        "sortDirection": "DESC",
        "visible": 1,
    }
    if keyword:
        payload["keyword"] = str(keyword)
    if labels:
        payload["labelsNew"] = list(labels)
    return payload


def drop_toppings(rows: List[Dict[str, Any]], keyword: str = "") -> List[Dict[str, Any]]:
    """无关键词浏览时剔除全站历史置顶帖。

    馒头按 `sortField=CREATED_DATE&sortDirection=DESC` 返回的前若干条仍会带上
    `status.toppingLevel > 0` 的全站置顶（2013–2025 年的老帖）。有关键词时保留 ——
    用户就是在找那一部片，置顶与否不影响命中。
    """
    items = [row for row in (rows or []) if isinstance(row, dict)]
    if str(keyword or "").strip():
        return items
    return [row for row in items if int_of(row.get("topping_level")) <= 0]


def browse_result(rows: List[Dict[str, Any]], page: int = 1, *, has_more: bool = False,
                  total: int = 0, note: str = "", adapter: str = "") -> Dict[str, Any]:
    """浏览或检索结果。仅在请求失败时填写 note，正常空页保留分页信息。"""
    return {
        "rows": list(rows or []),
        "page": max(1, int(page or 1)),
        "hasMore": bool(has_more),
        "total": int(total or 0),
        "note": str(note or ""),
        "adapter": str(adapter or ""),
    }


def mteam_discount(status: Dict[str, Any]) -> Tuple[float, float, Optional[str]]:
    """从馒头 status 里取（下载系数, 上传系数, 免费截止时间）。"""
    discount = str((status or {}).get("discount") or "")
    dvf = _MT_DOWNLOAD_FACTOR.get(discount, 1.0)
    uvf = _MT_UPLOAD_FACTOR.get(discount, 1.0)
    freedate = (status or {}).get("discountEndTime") or None
    rule = (status or {}).get("promotionRule") or {}
    if rule:
        dvf = _MT_DOWNLOAD_FACTOR.get(str(rule.get("discount") or ""), dvf)
        uvf = _MT_UPLOAD_FACTOR.get(str(rule.get("discount") or ""), uvf)
        freedate = rule.get("endTime") or freedate
    single_free = (status or {}).get("mallSingleFree") or {}
    if str(single_free.get("status") or "") == "ONGOING":
        dvf = 0.0
        freedate = single_free.get("endDate") or freedate
    return dvf, uvf, freedate


def mteam_recipe(api_host: str, apikey: str, torrent_id: Any,
                 use_proxy: bool = False, ua: str = UA) -> str:
    """馒头下载换票 enclosure：[base64 参数]https://api.../api/torrent/genDlToken。"""
    recipe = {
        "method": "post",
        "cookie": False,
        "params": {"id": str(torrent_id)},
        "header": {
            "User-Agent": ua,
            "Accept": "application/json, text/plain, */*",
            "x-api-key": apikey,
        },
        "proxy": bool(use_proxy),
        "result": "data",
    }
    return f"[{_encode_recipe(recipe)}]https://{api_host}/api/torrent/genDlToken"


def rousi_recipe(api_host: str, apikey: str, torrent_id: Any,
                 use_proxy: bool = False, ua: str = UA) -> str:
    """肉丝下载换票 enclosure：详情接口返回短时 download_url。"""
    recipe = {
        "method": "get",
        "cookie": False,
        "header": {
            "Authorization": f"Bearer {apikey}",
            "Accept": "application/json",
            "User-Agent": ua,
        },
        "proxy": bool(use_proxy),
        "result": "data.download_url",
    }
    return f"[{_encode_recipe(recipe)}]https://{api_host}/api/v1/torrents/{torrent_id}"


def _encode_recipe(recipe: Dict[str, Any]) -> str:
    """把换票参数编码成 base64（与 MP 的 enclosure 协议一致）。"""
    raw = json.dumps(recipe, ensure_ascii=False).encode("utf-8")
    return base64.b64encode(raw).decode("utf-8")


def normalize_url(url: Any) -> str:
    """修掉历史坏数据里的下载地址（协议头重复 / 主机后多余斜杠），其余原样返回。

    旧版构造肉丝 enclosure 时会把站点 `url`（`https://rousi.pro/`）当主机名拼进去，存下来的
    地址是 `https://https://rousi.pro//api/v1/torrents/2335`；这类坏地址已经躺在已有任务的
    候选里，重新搜种才会消失，所以取地址时就地修一次（真机实测修好后能正常取回种子）。
    """
    text = str(url or "").strip()
    for _ in range(3):                      # 极端情况可能叠了多层协议头
        stripped = _SCHEME_RE.sub("", text, count=1)
        if stripped == text or not _SCHEME_RE.match(stripped):
            break
        text = stripped
    match = re.match(r"^(?P<base>[a-zA-Z][\w+.\-]*://[^/?#]+)/{2,}(?P<next>[^/])", text)
    if match:
        text = f"{match.group('base')}/{match.group('next')}{text[match.end():]}"
    return text


def parse_recipe(enclosure: str) -> Optional[Tuple[Dict[str, Any], str]]:
    """解析 `[base64]{url}`：返回（换票参数, 换票地址）；不是该格式返回 None。"""
    match = RECIPE_RE.match(str(enclosure or ""))
    if not match:
        return None
    encoded, url = match.groups()
    if not encoded or not url:
        return None
    try:
        recipe = json.loads(base64.b64decode(encoded.encode("utf-8")).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(recipe, dict):
        return None
    return recipe, url


def pick_result(payload: Any, path: str) -> Any:
    """按 `a.b.c` 取响应里的值（与 MP 的 result 语义一致）。"""
    data = payload
    for key in str(path or "").split("."):
        if not key:
            continue
        if not isinstance(data, dict):
            return None
        data = data.get(key)
        if data is None:
            return None
    return data


def mteam_rows(site: Dict[str, Any], payload: Any, apikey: str,
               use_proxy: bool = False) -> List[Dict[str, Any]]:
    """把馒头搜索响应映射成本插件的种子结构（纯函数，便于单测）。"""
    rows = ((payload or {}).get("data") or {}).get("data") or []
    if not isinstance(rows, list):
        return []
    api_host = mteam_api_host(site)
    site_url = str(site.get("url") or "").rstrip("/")
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        status = row.get("status") or {}
        dvf, uvf, freedate = mteam_discount(status)
        labels = row.get("labelsNew") or []
        if not isinstance(labels, list):
            labels = []
        hints = mteam_hints(row)
        entry = {
            "site": site.get("id"),
            "site_name": site.get("name") or "",
            "site_cookie": "",
            "site_ua": site.get("ua") or UA,
            "title": str(row.get("name") or ""),
            "description": str(row.get("smallDescr") or ""),
            "enclosure": mteam_recipe(api_host, apikey, row.get("id"), use_proxy,
                                      str(site.get("ua") or UA)),
            "page_url": f"{site_url}/detail/{row.get('id')}",
            "size": int_of(row.get("size")),
            "seeders": int_of(status.get("seeders")),
            "peers": int_of(status.get("leechers")),
            "grabs": int_of(status.get("timesCompleted")),
            "pubdate": str(status.get("createdDate") or ""),
            "freedate": freedate,
            "downloadvolumefactor": dvf,
            "uploadvolumefactor": uvf,
            "category": "电影",
            "labels": labels,
            "adapter": ADAPTER_MTEAM,
            # 站点侧种子 id（PT 广场的票据用它做稳定哈希，不参与打分）
            "torrent_id": str(row.get("id") or ""),
        }
        entry.update(hints)
        out.append(entry)
    return out


def rousi_rows(site: Dict[str, Any], payload: Any, apikey: str,
               use_proxy: bool = False) -> List[Dict[str, Any]]:
    """把肉丝搜索响应映射成本插件的种子结构（纯函数）。"""
    rows = ((payload or {}).get("data") or {}).get("torrents") or []
    if not isinstance(rows, list):
        return []
    host = site_host(site)
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("id") is None:
            continue
        promotion = row.get("promotion") or {}
        dvf, uvf, freedate = 1.0, 1.0, None
        if promotion.get("is_active"):
            try:
                dvf = float(promotion.get("down_multiplier", 1.0))
                uvf = float(promotion.get("up_multiplier", 1.0))
            except (TypeError, ValueError):
                dvf, uvf = 1.0, 1.0
            freedate = promotion.get("until") or None
        raw_cat = row.get("category")
        if isinstance(raw_cat, dict):
            raw_cat = raw_cat.get("slug") or raw_cat.get("name")
        out.append({
            "site": site.get("id"),
            "site_name": site.get("name") or "",
            "site_cookie": str(site.get("cookie") or ""),
            "site_ua": site.get("ua") or UA,
            "title": str(row.get("title") or ""),
            "description": str(row.get("subtitle") or ""),
            "enclosure": rousi_recipe(host, apikey, row.get("id"), use_proxy,
                                      str(site.get("ua") or UA)),
            "page_url": f"https://{host}/torrents/{row.get('id')}",
            "size": int_of(row.get("size")),
            "seeders": int_of(row.get("seeders")),
            "peers": int_of(row.get("leechers")),
            "grabs": int_of(row.get("downloads")),
            "pubdate": str(row.get("created_at") or ""),
            "freedate": freedate,
            "downloadvolumefactor": dvf,
            "uploadvolumefactor": uvf,
            "discount_label": ("FREE" if dvf <= 0 else f"{dvf:.0%}") if dvf < 1 else "",
            "category": "电影",
            "labels": [str(raw_cat)] if raw_cat else [],
            "adapter": ADAPTER_ROUSI,
            # 站点侧种子 id（PT 广场的票据用它做稳定哈希，不参与打分）
            "torrent_id": str(row.get("id") or ""),
        })
    return out


# ---------- NexusPHP 列表解析（NicePT / PTTime）----------

_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
_AUTO_CLOSE_TAGS = {
    "tr": ("tr", "td", "th"),
    "td": ("td", "th"),
    "th": ("td", "th"),
    "thead": ("thead", "tbody", "tfoot"),
    "tbody": ("thead", "tbody", "tfoot"),
    "tfoot": ("thead", "tbody", "tfoot"),
    "li": ("li",),
    "option": ("option",),
    "p": ("p",),
}
_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(KiB|MiB|GiB|TiB|KB|MB|GB|TB|PB|B)\b", re.IGNORECASE)
_DATE_RE = re.compile(
    r"\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?"
    r"|\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}"
    r"|\d+\s*(?:秒|分钟|分鐘|小时|小時|天|周|週|个月|個月|月|年|sec|min|hour|day|week|month|year)s?\s*(?:前|ago)?",
    re.IGNORECASE,
)
_PROMO_CLASS_HINTS = (
    "promotion", "pro_free", "pro_2up", "pro_50pctdown", "pro_30pctdown",
    "free_bg", "twoupfree_bg", "twoup_bg", "twouphalfdown_bg",
    "thirtypercentdown_bg", "halfdown_bg", "twoup", "halfdown",
    "thirtypercent", "zeroupzerodown", "hitandrun",
)
_PROMO_CLASS_EXACT = {
    "free", "free2up", "twoup", "twoupfree", "halfdown", "twouphalfdown",
    "thirtypercent", "zeroupzerodown", "promotion", "tags",
}


class _HtmlNode:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None,
                 parent: Optional["_HtmlNode"] = None):
        self.tag = str(tag or "").lower()
        self.attrs = dict(attrs or {})
        self.children: List[Any] = []
        self.parent = parent

    def attr(self, name: str, default: str = "") -> str:
        value = self.attrs.get(name)
        return default if value is None else str(value)

    def classes(self) -> Set[str]:
        return {part for part in self.attr("class").lower().split() if part}


class _NexusHtmlParser(HTMLParser):
    """把 HTML 转成轻量节点树；只用标准库，无宿主环境也能单测。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _HtmlNode("root")
        self._stack = [self.root]

    @staticmethod
    def _attrs(attrs: Any) -> Dict[str, str]:
        return {str(key).lower(): ("" if value is None else str(value)) for key, value in attrs}

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        tag = str(tag or "").lower()
        auto = _AUTO_CLOSE_TAGS.get(tag)
        if auto:
            while len(self._stack) > 1 and self._stack[-1].tag in auto:
                self._stack.pop()
        node = _HtmlNode(tag, self._attrs(attrs), self._stack[-1])
        self._stack[-1].children.append(node)
        if tag not in _VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        node = _HtmlNode(str(tag or "").lower(), self._attrs(attrs), self._stack[-1])
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag = str(tag or "").lower()
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self._stack[-1].children.append(str(data))


def _parse_html_tree(text: Any) -> _HtmlNode:
    parser = _NexusHtmlParser()
    try:
        parser.feed(str(text or ""))
        parser.close()
    except Exception:
        pass
    return parser.root


def _walk(node: _HtmlNode):
    for child in node.children:
        if isinstance(child, _HtmlNode):
            yield child
            yield from _walk(child)


def _clean_text(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").replace("\xa0", " ")).strip()


def _text(node: _HtmlNode, *, skip: Optional[Any] = None) -> str:
    parts: List[str] = []

    def visit(current: Any) -> None:
        if isinstance(current, str):
            parts.append(current)
            return
        if current is not node and skip is not None and skip(current):
            return
        if current.tag in ("script", "style", "noscript"):
            return
        for child in current.children:
            visit(child)

    visit(node)
    return _clean_text(" ".join(parts))


def _nearest_table(node: _HtmlNode) -> Optional[_HtmlNode]:
    current = node.parent
    while current is not None:
        if current.tag == "table":
            return current
        current = current.parent
    return None


def _nearest_tag(node: _HtmlNode, names: Tuple[str, ...]) -> Optional[_HtmlNode]:
    current = node.parent
    while current is not None:
        if current.tag in names:
            return current
        current = current.parent
    return None


def _direct_cells(row: _HtmlNode) -> List[_HtmlNode]:
    return [child for child in row.children
            if isinstance(child, _HtmlNode) and child.tag in ("td", "th")]


def _first_query_value(href: Any, name: str) -> str:
    text = str(href or "").strip()
    if not text:
        return ""
    try:
        values = parse_qs(urlsplit(text).query).get(name) or []
    except Exception:
        return ""
    return str(values[0]).strip() if values else ""


def _valid_torrent_id(value: Any) -> str:
    """种子 ID 只接受唯一正整数，防止把编码后的额外参数拼回链接。"""
    text = str(value or "").strip()
    return text if re.fullmatch(r"[1-9]\d*", text) else ""


def _abs_url(base_url: Any, href: Any) -> str:
    text = str(href or "").strip()
    if not text:
        return ""
    if text.lower().startswith(("http://", "https://")):
        return text
    base = str(base_url or "").strip()
    if text.startswith("//"):
        scheme = urlsplit(base).scheme or "https"
        return f"{scheme}:{text}"
    if not base:
        return text
    return urljoin(base if base.endswith("/") else base + "/", text)


def _safe_site_link(base_url: Any, href: Any,
                    endpoint: str) -> Tuple[Optional[str], Dict[str, List[str]]]:
    """只接受同源、精确指向 `/<endpoint>` 的站点链接，返回（绝对地址, 查询参数）。

    下载换票/取种子会带站点 Cookie 请求真实地址，因此不能信任页面里任意
    `download.php` 链接（跨域或路径伪装会把 Cookie 发给外域）。
    """
    raw = str(href or "").strip()
    if not raw:
        return None, {}
    base_text = str(base_url or "").strip()
    if base_text:
        try:
            base = urlsplit(base_text)
        except Exception:
            return None, {}
        if base.scheme.lower() not in ("http", "https") or not base.netloc:
            return None, {}
        resolved = _abs_url(base_text, raw)
        try:
            parts = urlsplit(resolved)
        except Exception:
            return None, {}
        if parts.scheme.lower() not in ("http", "https"):
            return None, {}
        if parts.scheme.lower() != base.scheme.lower():
            return None, {}
        if parts.netloc.lower() != base.netloc.lower():
            return None, {}
        if parts.username or parts.password:
            return None, {}
    else:
        if raw.lower().startswith(("http://", "https://", "//")):
            return None, {}
        resolved = raw
        try:
            parts = urlsplit(resolved)
        except Exception:
            return None, {}
    path = "/" + str(parts.path or "").lstrip("/").lower()
    if path != "/" + endpoint.lower():
        return None, {}
    try:
        query = parse_qs(parts.query, keep_blank_values=True)
    except Exception:
        query = {}
    return resolved, query


def _canonical_page_url(base_url: Any, torrent_id: str) -> str:
    """详情页只保留 `details.php?id=<id>`，不携带 hit/passkey 等附加参数。"""
    tid = _valid_torrent_id(torrent_id)
    if not tid:
        return ""
    origin = str(base_url or "").strip().rstrip("/")
    return f"{origin}/details.php?id={tid}" if origin else f"details.php?id={tid}"


def _canonical_download_url(base_url: Any, href: Any, torrent_id: str) -> str:
    """校验并重建下载地址：同协议同源 `download.php` + 正整数 id，仅保留必要参数。"""
    tid = _valid_torrent_id(torrent_id)
    resolved, query = _safe_site_link(base_url, href, "download.php")
    if not resolved:
        return ""
    qid = _valid_torrent_id((query.get("id") or [""])[0])
    if tid:
        if qid != tid:
            return ""
    elif qid:
        tid = qid
    else:
        return ""
    if not tid:
        return ""
    pairs: List[Tuple[str, str]] = [("id", tid)]
    for key in ("passkey", "uid", "downhash"):
        values = query.get(key) or []
        value = str(values[0]).strip() if values else ""
        if value:
            pairs.append((key, value))
    base_text = str(base_url or "").strip()
    if not base_text:
        return f"download.php?{urlencode(pairs)}"
    try:
        base = urlsplit(base_text)
    except Exception:
        return ""
    if base.scheme.lower() not in ("http", "https") or not base.netloc:
        return ""
    origin = f"{base.scheme.lower()}://{base.netloc}"
    return f"{origin}/download.php?{urlencode(pairs)}"


def site_origin(site: Dict[str, Any]) -> str:
    """站点根地址：优先配置里的完整 url，否则按主机名拼 https。"""
    raw = str((site or {}).get("url") or "").strip()
    if raw:
        if not re.match(r"^https?://", raw, re.IGNORECASE):
            raw = "https://" + raw
        try:
            parts = urlsplit(raw)
            if parts.netloc:
                return f"{parts.scheme}://{parts.netloc}"
        except Exception:
            pass
    host = site_host(site or {})
    return f"https://{host}" if host else ""


def _list_base_params(page: int) -> Dict[str, str]:
    """NexusPHP 列表通用参数。

    NexusPHP 的 `pager()` 使用 0 基页码：省略 `page` 即第一页（0），第二页为 `page=1`。
    插件内的页码是 1 基（page=1 首页），这里统一换算，首页不带 `page` 参数。
    """
    plugin_page = max(1, int(page or 1))
    params = {
        "incldead": "0",
        "spstate": "0",
        "sort": "4",
        "type": "desc",
    }
    if plugin_page > 1:
        params["page"] = str(plugin_page - 1)
    return params


def nicept_search_params(keyword: str, page: int = 1) -> Dict[str, str]:
    """NicePT 搜索参数：torrents.php + search_area=0（标题）。"""
    params = _list_base_params(page)
    params.update({"search": str(keyword or ""), "search_area": "0",
                   "search_mode": "0", "notnewword": "1"})
    return params


def nicept_browse_params(page: int = 1) -> Dict[str, str]:
    """NicePT 最新发布：torrents.php 按创建时间倒序。"""
    return _list_base_params(page)


def pttime_search_params(keyword: str, page: int = 1) -> Dict[str, str]:
    """PTTime 成人区搜索：adults.php + search_area=1（标题&副标题）。

    `search_area` 映射依据公开的 Jackett pttime 定义注释（1=标题&副标题，2=仅标题，
    3=简介；Jackett 普通搜索实际取 2，这里取更宽的 1）；站点未登录实测。
    """
    params = _list_base_params(page)
    params.update({"search": str(keyword or ""), "search_area": "1",
                   "search_mode": "0", "inclbookmarked": "0", "notnewword": "1"})
    return params


def pttime_browse_params(page: int = 1) -> Dict[str, str]:
    """PTTime 成人区最新发布：adults.php 按创建时间倒序。"""
    params = _list_base_params(page)
    params["inclbookmarked"] = "0"
    return params


def _classify_header_cell(hint: str) -> str:
    low = str(hint or "").lower()
    if any(word in low for word in ("snatched", "completed", "完成數", "完成数")):
        return "grabs"
    if any(word in low for word in ("seeders", "seeder", "做種", "做种", "保種", "保种")):
        return "seeders"
    if any(word in low for word in ("leechers", "leecher", "下載數", "下载数")):
        return "leechers"
    if re.search(r"\bsize\b|大小|體積|体积", low):
        return "size"
    if re.search(r"\btime\b|時間|时间|發佈|发布", low):
        return "time"
    return ""


def _header_columns(table_rows: List[_HtmlNode]) -> Dict[str, int]:
    mapping: Dict[str, int] = {}
    for row in table_rows:
        cells = _direct_cells(row)
        if not cells:
            continue
        found = False
        for index, cell in enumerate(cells):
            hints = [_text(cell).lower()]
            for element in _walk(cell):
                if element.tag in ("img", "svg", "i", "span", "div"):
                    hints.extend([
                        element.attr("class").lower(),
                        element.attr("alt").lower(),
                        element.attr("title").lower(),
                    ])
            field = _classify_header_cell(" ".join(hints))
            if field and field not in mapping:
                mapping[field] = index
                found = True
        if found:
            break
    return mapping


def parse_size_bytes(text: Any) -> int:
    """NexusPHP 大小文本（如 `41.57<br>GB`）→ 字节数；认不出返回 0。"""
    cleaned = str(text or "").replace(",", "")
    match = _SIZE_RE.search(cleaned)
    if not match:
        return 0
    try:
        number = float(match.group(1))
    except (TypeError, ValueError):
        return 0
    unit = match.group(2).upper()
    power = {
        "B": 0, "KB": 1, "KIB": 1, "MB": 2, "MIB": 2,
        "GB": 3, "GIB": 3, "TB": 4, "TIB": 4, "PB": 5,
    }.get(unit, 0)
    return int(round(number * (1024 ** power)))


def _int_text(value: Any) -> Optional[int]:
    match = re.search(r"-?\d[\d,]*", str(value or ""))
    if not match:
        return None
    try:
        return int(match.group(0).replace(",", ""))
    except ValueError:
        return None


def _torrent_rows(table: _HtmlNode) -> List[_HtmlNode]:
    return [node for node in _walk(table)
            if node.tag == "tr" and _nearest_table(node) is table]


def _details_link(row: _HtmlNode, base_url: str = "") -> Optional[_HtmlNode]:
    candidates: List[_HtmlNode] = []
    for element in _walk(row):
        if element.tag != "a":
            continue
        href = element.attr("href")
        low = href.lower()
        if "details.php" not in low:
            continue
        # 统计行也会用 details.php?id=...#seeders 这类锚点，不能当成标题行
        try:
            fragment = urlsplit(href).fragment.lower()
        except Exception:
            fragment = ""
        if fragment in ("seeders", "leechers", "snatches", "comments", "thanks") \
                or "seeders=" in low or "leechers=" in low:
            continue
        resolved, query = _safe_site_link(base_url, href, "details.php")
        if not resolved:
            continue
        if not _valid_torrent_id((query.get("id") or [""])[0]):
            continue
        candidates.append(element)
    if not candidates:
        return None
    for element in candidates:
        if element.attr("title").strip() or _text(element):
            return element
    return candidates[0]


def _download_href(rows: List[_HtmlNode], torrent_id: str, base_url: str = "") -> str:
    found: List[str] = []
    for row in rows:
        for element in _walk(row):
            if element.tag != "a":
                continue
            href = element.attr("href").strip()
            if "download.php" in href.lower():
                found.append(href)
    if not found:
        return ""
    if torrent_id:
        for href in found:
            if _canonical_download_url(base_url, href, torrent_id):
                return href
    return ""


def _cell_contains(cell: _HtmlNode, target: _HtmlNode) -> bool:
    for element in _walk(cell):
        if element is target:
            return True
    return False


def _title_of(link: _HtmlNode) -> str:
    title = _clean_text(link.attr("title"))
    return title or _text(link)


def _skip_for_description(node: _HtmlNode) -> bool:
    if node.tag in ("a", "img", "script", "style", "noscript"):
        return True
    if node.tag == "span":
        badge = node.attr("title").strip().lower()
        if badge in ("通过", "通過", "未审", "未審", "拒绝", "拒絕",
                     "allowed", "not reviewed", "denied"):
            return True
    for cls in node.classes():
        low = cls.lower()
        if low in _PROMO_CLASS_EXACT or low.startswith("pro_"):
            return True
        if any(hint in low for hint in _PROMO_CLASS_HINTS):
            return True
    return False


def _description_of(details_row: _HtmlNode, details_link: _HtmlNode) -> str:
    cell = _nearest_tag(details_link, ("td", "th"))
    candidates: List[_HtmlNode] = []
    seen: Set[int] = set()
    while cell is not None:
        if id(cell) not in seen:
            candidates.append(cell)
            seen.add(id(cell))
        if cell.parent is details_row:
            break
        parent_cell = _nearest_tag(cell, ("td", "th"))
        if parent_cell is None:
            break
        cell = parent_cell
    for candidate in candidates:
        text = _text(candidate, skip=_skip_for_description)
        if text:
            return text
    return ""


def _apply_promo_text(text: str, state: Dict[str, bool]) -> None:
    """从促销标签文字推断类型；百分比折扣优先，避免「50%免费」被当成全免。"""
    low = str(text or "").lower()
    if not low:
        return
    if "0流量" in low or "0 traffic" in low or "zeroupzerodown" in low:
        state["zero"] = True
        return
    has_2x = any(word in low for word in ("2x", "2×", "双倍", "雙倍", "twoup"))
    has_free = "免费" in low or "免費" in low or "free" in low
    has_half = any(word in low for word in ("50%", "50％", "半价", "半價", "halfdown"))
    has_thirty = "30%" in low or "30％" in low or "thirtypercent" in low
    if has_half:
        state["half"] = True
        if has_2x:
            state["twoup"] = True
            state["twouphalf"] = True
        return
    if has_thirty:
        state["thirty"] = True
        return
    if has_free:
        if has_2x or "2xfree" in low or "twoupfree" in low or "free2up" in low:
            state["free2up"] = True
        else:
            state["free"] = True
        if has_2x:
            state["twoup"] = True
        return
    if has_2x:
        state["twoup"] = True


def _promo_and_hr(rows: List[_HtmlNode]) -> Tuple[float, float, str, bool, List[str]]:
    state = {
        "free": False, "free2up": False, "twoup": False, "half": False,
        "twouphalf": False, "thirty": False, "zero": False, "hr": False,
    }
    labels: List[str] = []

    def add_label(value: Any) -> None:
        text = str(value or "").strip()
        if text and text not in labels:
            labels.append(text)

    for row in rows:
        for element in _walk(row):
            classes = element.classes()
            cls_text = " ".join(sorted(classes)).lower()
            alt_title = " ".join(
                part for part in (
                    element.attr("alt").strip(), element.attr("title").strip(),
                ) if part
            )
            marker = f"{cls_text} {alt_title}".lower()
            if "hitandrun" in marker or "hit_and_run" in marker or "hit and run" in marker \
                    or "h&r" in marker or "hr" in classes:
                state["hr"] = True
            if "zeroupzerodown" in marker or "zero_up_zero_down" in marker:
                state["zero"] = True
            if "free2up" in marker or "twoupfree" in marker or "pro_free2up" in marker:
                state["free2up"] = True
            elif "pro_free" in marker or "free" in classes or "free_bg" in classes:
                state["free"] = True
            if "twouphalfdown" in marker or "halfdown2up" in marker or "50pctdown2up" in marker:
                state["twouphalf"] = True
            elif "halfdown" in marker or "50pctdown" in marker:
                state["half"] = True
            if "thirtypercent" in marker or "30pctdown" in marker:
                state["thirty"] = True
            if ("twoup" in marker or "pro_2up" in marker) \
                    and "twoupfree" not in marker and "twouphalfdown" not in marker:
                state["twoup"] = True
            if element.tag in ("font", "span", "b", "strong") and len(element.children) == 1 \
                    and isinstance(element.children[0], str):
                bare = element.children[0].strip().lower()
                if bare in ("h&r", "hit and run", "hitandrun", "hr"):
                    state["hr"] = True
            if any(hint in cls_text for hint in _PROMO_CLASS_HINTS) or "promotion" in classes \
                    or element.tag == "img" and alt_title:
                _apply_promo_text(f"{alt_title} {_text(element)}", state)
            if "tags" in classes:
                add_label(_text(element))

    zero = state["zero"]
    free = state["free"] or state["free2up"]
    half = state["half"] or state["twouphalf"]
    if zero:
        dvf, uvf, discount_label = 0.0, 0.0, "0流量"
    elif free:
        dvf, uvf = 0.0, 2.0 if (state["free2up"] or state["twoup"]) else 1.0
        discount_label = "FREE"
    elif half:
        dvf = 0.5
        uvf = 2.0 if (state["twouphalf"] or state["twoup"]) else 1.0
        discount_label = "50%"
    elif state["thirty"]:
        dvf, uvf, discount_label = 0.3, 1.0, "30%"
    else:
        dvf, uvf, discount_label = 1.0, 2.0 if state["twoup"] else 1.0, ""
    if discount_label:
        add_label(discount_label)
    if uvf == 2.0:
        add_label("2x上传")
    if state["hr"]:
        add_label("H&R")
    return dvf, uvf, discount_label, bool(state["hr"]), labels


def _inside_promo(node: _HtmlNode) -> bool:
    current = node
    while current is not None and current.tag not in ("tr", "table", "root"):
        classes = current.classes()
        joined = " ".join(sorted(classes)).lower()
        if "promotion" in classes or any(hint in joined for hint in _PROMO_CLASS_HINTS):
            return True
        current = current.parent
    return False


def _cell_date(cell: _HtmlNode) -> str:
    for element in _walk(cell):
        if element.tag in ("span", "time"):
            if _inside_promo(element):
                continue
            title = element.attr("title").strip()
            if title and _DATE_RE.search(title):
                return title
    title = cell.attr("title").strip()
    if title and _DATE_RE.search(title):
        return title
    text = _text(cell)
    return text if text and _DATE_RE.search(text) else ""


def _pubdate_of(rows: List[_HtmlNode], title_cells: List[_HtmlNode],
                all_cells: List[_HtmlNode], header_map: Dict[str, int]) -> str:
    # 优先取表头标记的时间列，避免标题区的促销截止时间被误当成发布时间
    index = header_map.get("time")
    if index is not None and 0 <= index < len(title_cells):
        found = _cell_date(title_cells[index])
        if found:
            return found
    for row in rows:
        for cell in _direct_cells(row):
            if "embedded" in cell.classes():
                continue
            found = _cell_date(cell)
            if found:
                return found
    return ""


def _seed_count(rows: List[_HtmlNode], markers: Tuple[str, ...]) -> Optional[int]:
    for row in rows:
        for element in _walk(row):
            if element.tag != "a":
                continue
            href = element.attr("href").lower()
            if any(marker in href for marker in markers):
                value = _int_text(_text(element))
                if value is not None:
                    return value
    return None


def _header_int(title_cells: List[_HtmlNode], header_map: Dict[str, int],
                field: str) -> Optional[int]:
    index = header_map.get(field)
    if index is None or not (0 <= index < len(title_cells)):
        return None
    return _int_text(_text(title_cells[index]))


def _category_of(row: _HtmlNode) -> str:
    for element in _walk(row):
        if element.tag == "a" and "cat=" in element.attr("href").lower():
            for child in _walk(element):
                if child.tag == "img":
                    label = child.attr("title").strip() or child.attr("alt").strip()
                    if label:
                        return label
            text = _text(element)
            if text:
                return text
    cells = _direct_cells(row)
    if cells:
        for element in _walk(cells[0]):
            if element.tag == "img":
                label = element.attr("title").strip() or element.attr("alt").strip()
                if label:
                    return label
    return ""


def _looks_like_stats_row(row: _HtmlNode) -> bool:
    cells = _direct_cells(row)
    if not cells:
        return False
    if any(cell.attr("colspan") not in ("", "1") for cell in cells):
        return False
    classes = " ".join(" ".join(cell.classes()) for cell in cells).lower()
    if "rowfollow" in classes:
        return True
    if len(cells) >= 3:
        texts = [_text(cell) for cell in cells]
        if any(parse_size_bytes(text) for text in texts):
            return True
        if sum(1 for text in texts if _int_text(text) is not None) >= 2:
            return True
    return False


def _build_nexus_item(rows: List[_HtmlNode], header_map: Dict[str, int],
                      base_url: str) -> Optional[Dict[str, Any]]:
    details_link = None
    details_row = None
    for row in rows:
        link = _details_link(row, base_url)
        if link is not None:
            details_link = link
            details_row = row
            break
    if details_link is None or details_row is None:
        return None
    title = _title_of(details_link)
    if not title:
        return None
    details_href = details_link.attr("href").strip()
    torrent_id = _valid_torrent_id(_first_query_value(details_href, "id"))
    if not torrent_id:
        torrent_id = _valid_torrent_id(details_row.attr("data").strip())
    details_url = _canonical_page_url(base_url, torrent_id)
    download_href = _download_href(rows, torrent_id, base_url)
    download_url = _canonical_download_url(base_url, download_href, torrent_id) if download_href else ""
    if not download_url and torrent_id:
        origin = str(base_url or "").strip().rstrip("/")
        download_url = (f"{origin}/download.php?id={torrent_id}" if origin
                        else f"download.php?id={torrent_id}")

    title_cells = _direct_cells(details_row)
    all_cells: List[_HtmlNode] = []
    for row in rows:
        all_cells.extend(_direct_cells(row))

    size = 0
    size_pos = -1
    # 表头有明确大小列时优先用它，避免标题里的 "10GB" 等字样覆盖真实大小
    header_size_index = header_map.get("size")
    if header_size_index is not None and 0 <= header_size_index < len(title_cells):
        header_size_cell = title_cells[header_size_index]
        header_size = parse_size_bytes(_text(header_size_cell))
        if header_size:
            size = header_size
            for position, cell in enumerate(all_cells):
                if cell is header_size_cell:
                    size_pos = position
                    break
    if not size:
        for position, cell in enumerate(all_cells):
            if _cell_contains(cell, details_link) or "embedded" in cell.classes():
                continue
            candidate = parse_size_bytes(_text(cell))
            if candidate:
                size = candidate
                size_pos = position
                break

    seeders = _seed_count(rows, ("#seeders",))
    leechers = _seed_count(rows, ("#leechers",))
    grabs = _seed_count(rows, ("#snatches", "viewsnatches.php"))
    if seeders is None:
        seeders = _header_int(title_cells, header_map, "seeders")
    if leechers is None:
        leechers = _header_int(title_cells, header_map, "leechers")
    if grabs is None:
        grabs = _header_int(title_cells, header_map, "grabs")
    if size_pos >= 0 and (seeders is None or leechers is None or grabs is None):
        numbers: List[int] = []
        for cell in all_cells[size_pos + 1:]:
            value = _int_text(_text(cell))
            if value is not None:
                numbers.append(value)
        if seeders is None:
            seeders = numbers[0] if len(numbers) > 0 else 0
        if leechers is None:
            leechers = numbers[1] if len(numbers) > 1 else 0
        if grabs is None:
            grabs = numbers[2] if len(numbers) > 2 else 0

    dvf, uvf, discount_label, hr, labels = _promo_and_hr(rows)
    return {
        "title": title,
        "description": _description_of(details_row, details_link),
        "size": size,
        "seeders": int(seeders or 0),
        "leechers": int(leechers or 0),
        "grabs": int(grabs or 0),
        "pubdate": _pubdate_of(rows, title_cells, all_cells, header_map),
        "downloadvolumefactor": dvf,
        "uploadvolumefactor": uvf,
        "discount_label": discount_label,
        "hr": hr,
        "labels": labels,
        "details_url": details_url,
        "download_url": download_url,
        "torrent_id": str(torrent_id or ""),
        "category": _category_of(details_row),
    }


def parse_nexusphp_list(html_text: Any, base_url: str = "") -> List[Dict[str, Any]]:
    """解析 NexusPHP 种子列表（纯函数）。

    同时兼容两种常见布局：单行完整表格（NicePT）与标题行+后续统计行（PTTime）。
    """
    root = _parse_html_tree(html_text)
    tables = [node for node in _walk(root)
              if node.tag == "table" and "torrents" in node.classes()]
    items: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for table in tables:
        rows = _torrent_rows(table)
        header_map = _header_columns(rows)
        pending: Optional[Dict[str, Any]] = None

        def flush() -> None:
            nonlocal pending
            if pending is None:
                return
            item = _build_nexus_item(pending["rows"], header_map, base_url)
            pending = None
            if not item:
                return
            key = item.get("download_url") or item.get("details_url") or item.get("title") or ""
            if key in seen:
                return
            seen.add(key)
            items.append(item)

        for row in rows:
            if _details_link(row, base_url) is not None:
                flush()
                pending = {"rows": [row]}
            elif pending is not None and _looks_like_stats_row(row):
                pending["rows"].append(row)
        flush()
    return items


def _nexusphp_rows(site: Dict[str, Any], html_text: Any, adapter: str) -> List[Dict[str, Any]]:
    site = site or {}
    ua = str(site.get("ua") or UA)
    base_url = site_origin(site)
    out: List[Dict[str, Any]] = []
    for item in parse_nexusphp_list(html_text, base_url):
        if not item.get("title") or not item.get("download_url"):
            continue
        out.append({
            "site": site.get("id"),
            "site_name": site.get("name") or "",
            # Cookie 只在请求层使用，不复制到结果结构里
            "site_cookie": "",
            "site_ua": ua,
            "title": item["title"],
            "description": item.get("description") or "",
            "enclosure": item["download_url"],
            "page_url": item.get("details_url") or "",
            "size": int(item.get("size") or 0),
            "seeders": int(item.get("seeders") or 0),
            "peers": int(item.get("leechers") or 0),
            "grabs": int(item.get("grabs") or 0),
            "pubdate": str(item.get("pubdate") or ""),
            "freedate": None,
            "downloadvolumefactor": float(item.get("downloadvolumefactor", 1.0)),
            "uploadvolumefactor": float(item.get("uploadvolumefactor", 1.0)),
            "discount_label": str(item.get("discount_label") or ""),
            "category": item.get("category") or "电影",
            "labels": list(item.get("labels") or []),
            "hr": bool(item.get("hr")),
            "adapter": adapter,
            "torrent_id": str(item.get("torrent_id") or ""),
        })
    return out


def nicept_rows(site: Dict[str, Any], html_text: Any,
                use_proxy: bool = False) -> List[Dict[str, Any]]:
    """NicePT 页面 → 本插件种子结构（纯函数）。"""
    return _nexusphp_rows(site, html_text, ADAPTER_NICEPT)


def pttime_rows(site: Dict[str, Any], html_text: Any,
                use_proxy: bool = False) -> List[Dict[str, Any]]:
    """PTTime 成人区页面 → 本插件种子结构（纯函数）。"""
    return _nexusphp_rows(site, html_text, ADAPTER_PTTIME)


def nexusphp_has_more(html_text: Any, page: int = 1) -> bool:
    """页面分页里出现大于当前页的 page 链接即认为还有下一页。

    NexusPHP 分页链接是 0 基页码：插件 page=1 对应站点 page=0（首页），
    因此比较对象是 `page - 1`。
    """
    root = _parse_html_tree(html_text)
    current = max(1, int(page or 1)) - 1
    for element in _walk(root):
        if element.tag != "a":
            continue
        href = element.attr("href").strip()
        if not href:
            continue
        values: List[str] = []
        try:
            values.extend(parse_qs(urlsplit(href).query).get("page") or [])
        except Exception:
            pass
        values.extend(re.findall(r"[?&]page=(\d+)", href))
        for value in values:
            try:
                if int(value) > current:
                    return True
            except (TypeError, ValueError):
                continue
    return False


def looks_like_login_page(html_text: Any) -> bool:
    """判断响应是否落到登录页（Cookie 失效 / 未登录）。"""
    text = str(html_text or "")
    low = text.lower()
    if "takelogin.php" in low:
        return True
    if re.search(r"<input[^>]+type=[\"']?password", low):
        return True
    return any(mark in text for mark in (
        "该页面必须在登录后才能访问", "該頁面必須在登錄後才能訪問",
        "必须在登录后才能访问", "必須在登錄後才能訪問",
    ))


class SiteSearcher:
    """按站点策略搜索种子并解析下载内容。"""

    def __init__(self, chain: Any = None, proxy: str = ""):
        self.chain = chain
        self.proxy = proxy or ""

    # ---------- 站点策略 ----------

    def describe(self, site: Dict[str, Any]) -> Dict[str, Any]:
        """给界面用的站点能力描述。"""
        adapter = detect_adapter(site)
        return {
            "id": site.get("id"),
            "name": site.get("name") or "",
            "adapter": adapter,
            "adapterLabel": ADAPTER_LABELS.get(adapter, ""),
        }

    def _proxies(self, site: Dict[str, Any]) -> Optional[Dict[str, str]]:
        """站点开了代理时才走插件代理（与宿主索引器行为一致）。"""
        if site.get("proxy") and self.proxy:
            return {"http": self.proxy, "https": self.proxy}
        return None

    # ---------- 搜索 ----------

    def search(self, site: Dict[str, Any], keyword: str) -> Tuple[List[Dict[str, Any]], str]:
        """搜索一个站点，返回（种子列表, 过程说明）。单站失败不抛异常。"""
        adapter = detect_adapter(site)
        try:
            if adapter == ADAPTER_MTEAM:
                return self._search_mteam(site, keyword)
            if adapter == ADAPTER_ROUSI:
                return self._search_rousi(site, keyword)
            if adapter == ADAPTER_NICEPT:
                return self._search_nexusphp(site, keyword, ADAPTER_NICEPT)
            if adapter == ADAPTER_PTTIME:
                return self._search_nexusphp(site, keyword, ADAPTER_PTTIME)
            return self._search_mp(site, keyword)
        except Exception as error:  # 站点异常不该打断整轮搜索
            _warn(f"{site.get('name')} 搜索异常：{error}")
            return [], f"{site.get('name')} 搜索异常：{str(error)[:120]}"

    def _search_mteam(self, site: Dict[str, Any], keyword: str) -> Tuple[List[Dict[str, Any]], str]:
        """馒头：先搜成人区，成人区没有再看常规区（常规区不带分类过滤）。"""
        name = site.get("name") or ""
        apikey = str(site.get("apikey") or "")
        if not apikey:
            return [], f"{name} 未配置 API Key，无法搜索"
        host = mteam_api_host(site)
        url = f"https://{host}/api/torrent/search"
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": str(site.get("ua") or UA),
            "x-api-key": apikey,
        }
        client = self._http(headers=headers, site=site)
        response, error = self._call(client, "post", url,
                                     json=mteam_search_payload(keyword, "adult"))
        if response is None:
            return [], f"{name} 成人区搜索失败：{error or '无响应'}"
        payload = self._json(response)
        if payload is None:
            return [], f"{name} 成人区搜索失败（HTTP {getattr(response, 'status_code', '—')}）"
        rows = mteam_rows(site, payload, apikey, bool(site.get("proxy")))
        if rows:
            return rows, f"{name} 成人区命中 {len(rows)} 条"
        # 成人区没有 → 常规区兜底（同样不带分类，避免漏掉放在常规区的 AV）
        response, error = self._call(client, "post", url,
                                     json=mteam_search_payload(keyword, None))
        payload = self._json(response) if response is not None else None
        rows = mteam_rows(site, payload, apikey, bool(site.get("proxy"))) if payload else []
        if rows:
            return rows, f"{name} 常规区命中 {len(rows)} 条（成人区无结果）"
        return [], f"{name} 未命中（成人区 + 常规区都为空）{('：' + error) if error else ''}"

    def _search_rousi(self, site: Dict[str, Any], keyword: str) -> Tuple[List[Dict[str, Any]], str]:
        """肉丝：不带 category 搜索（带上分类会把 9kg 区过滤掉）。"""
        name = site.get("name") or ""
        apikey = str(site.get("apikey") or "")
        if not apikey:
            return [], f"{name} 未配置 API Key，无法搜索"
        host = site_host(site)
        if not host:
            return [], f"{name} 未配置站点域名，无法搜索"
        headers = {
            "Authorization": f"Bearer {apikey}",
            "Accept": "application/json",
            "User-Agent": str(site.get("ua") or UA),
        }
        client = self._http(headers=headers, site=site)
        response, error = self._call(client, "get", f"https://{host}/api/v1/torrents",
                                     params={"keyword": keyword, "page": 1,
                                             "page_size": PAGE_SIZE})
        if response is None:
            return [], f"{name} 搜索失败：{error or '无响应'}"
        payload = self._json(response)
        if payload is None:
            return [], f"{name} 搜索失败（HTTP {getattr(response, 'status_code', '—')}）"
        rows = rousi_rows(site, payload, apikey, bool(site.get("proxy")))
        if rows:
            return rows, f"{name} 命中 {len(rows)} 条"
        return [], f"{name} 未命中"

    def _nexusphp_request(self, site: Dict[str, Any], adapter: str, *,
                          keyword: str = "", page: int = 1) -> Tuple[Optional[str], str]:
        """向 NicePT / PTTime 列表页发一次请求，返回（HTML, 失败说明）。"""
        name = str(site.get("name") or "")
        keyword = str(keyword or "").strip()
        action = "搜索" if keyword else "浏览"
        if not str(site.get("cookie") or "").strip():
            return None, f"{name} 未配置 Cookie，无法{action}"
        origin = site_origin(site)
        if not origin:
            return None, f"{name} 未配置站点域名，无法{action}"
        is_pttime = adapter == ADAPTER_PTTIME
        path = "/adults.php" if is_pttime else "/torrents.php"
        if keyword:
            params = (pttime_search_params(keyword, page) if is_pttime
                      else nicept_search_params(keyword, page))
        else:
            params = pttime_browse_params(page) if is_pttime else nicept_browse_params(page)
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "User-Agent": str(site.get("ua") or UA),
            "Referer": f"{origin}/",
        }
        client = self._http(headers=headers, site=site, cookies=site.get("cookie"))
        response, error = self._call(client, "get", f"{origin}{path}", params=params)
        if response is None:
            return None, f"{name} 请求失败：{error or '无响应'}"
        status = getattr(response, "status_code", 0)
        if status != 200:
            return None, f"{name} 请求失败（HTTP {status}）"
        text = getattr(response, "text", "")
        if not isinstance(text, str) or not text:
            content = getattr(response, "content", b"")
            text = content.decode("utf-8", "replace") if isinstance(content, bytes) else ""
        if looks_like_login_page(text):
            return None, f"{name} Cookie 无效或已过期（返回登录页）"
        return text, ""

    def _search_nexusphp(self, site: Dict[str, Any], keyword: str,
                         adapter: str) -> Tuple[List[Dict[str, Any]], str]:
        """老师 / PT时间：Cookie 请求列表页并解析 NexusPHP 表格。"""
        name = str(site.get("name") or "")
        html, note = self._nexusphp_request(site, adapter, keyword=keyword, page=1)
        if note:
            return [], note
        rows = _nexusphp_rows(site, html or "", adapter)
        if rows:
            return rows, f"{name} 命中 {len(rows)} 条"
        return [], f"{name} 未命中"

    def _search_mp(self, site: Dict[str, Any], keyword: str) -> Tuple[List[Dict[str, Any]], str]:
        """其它站点：走 MP 原生索引器，但不带媒体类型（等价肉丝的“不带分类”逻辑）。"""
        name = site.get("name") or ""
        if self.chain is None:
            return [], f"{name} 缺少宿主搜索链"
        results = self.chain.search_site_torrents(site=site, keyword=keyword, mtype=None) or []
        rows = []
        for item in results:
            row = {key: text_of(item, key, None) for key in (
                "site", "site_name", "site_cookie", "site_ua", "title", "description",
                "enclosure", "page_url", "size", "seeders", "peers", "grabs", "pubdate",
                "freedate", "downloadvolumefactor", "uploadvolumefactor", "category", "labels",
            )}
            row["site"] = site.get("id")
            row["site_name"] = site.get("name") or row.get("site_name") or ""
            row["adapter"] = ADAPTER_MP
            if row.get("title"):
                rows.append(row)
        if rows:
            return rows, f"{name} 原生索引器命中 {len(rows)} 条"
        return [], f"{name} 未命中"

    # ---------- 成人区浏览（PT 广场）----------

    def browse(self, site: Dict[str, Any], *, kind: str = "all", ai_only: bool = False,
               cnsub_only: bool = False, res_4k: bool = False, keyword: str = "",
               page: int = 1) -> Dict[str, Any]:
        """浏览最新发布或按演员名、番号等关键词检索单站资源。

        这里**不做**打分与标签过滤：标签位由调用方按候选字段（`scoring` 那一套）统一判定，
        否则「服务端按标签筛过一遍、本地又按另一套口径筛一遍」会把两边口径的差集悄悄吃掉。
        唯一在这里做的过滤是**置顶帖**：馒头按创建时间倒序返回的前若干条仍是全站历史置顶
        （2013–2025 年的老帖），无关键词浏览最新列表时必须剔除。
        """
        adapter = detect_adapter(site)
        name = str(site.get("name") or "")
        try:
            if adapter == ADAPTER_MTEAM:
                return self._browse_mteam(site, kind=kind, ai_only=ai_only,
                                          cnsub_only=cnsub_only, res_4k=res_4k,
                                          keyword=keyword, page=page)
            if adapter == ADAPTER_ROUSI:
                return self._browse_rousi(site, ai_only=ai_only, keyword=keyword, page=page)
            if adapter in (ADAPTER_NICEPT, ADAPTER_PTTIME):
                return self._browse_nexusphp(site, adapter, keyword=keyword, page=page)
            if keyword.strip() and self.chain is not None:
                # 原生索引器没有统一的总页数字段，只展示一次检索返回的结果。
                rows, _ = self._search_mp(site, keyword)
                return browse_result(rows, page, adapter=adapter)
        except Exception as error:              # 站点异常不该让整页空白
            _warn(f"{name} 检索异常：{type(error).__name__}")
            return browse_result([], page, note=f"{name} 请求失败，请检查站点配置后重试",
                                 adapter=adapter)
        return browse_result([], page, note=f"{name} 不支持成人区浏览", adapter=adapter)

    def _browse_mteam(self, site: Dict[str, Any], *, kind: str, ai_only: bool,
                      cnsub_only: bool, res_4k: bool, keyword: str,
                      page: int) -> Dict[str, Any]:
        """馒头：成人区 + 真人 JAV 分类 + 创建时间倒序，标签交给服务端直筛。"""
        name = str(site.get("name") or "")
        apikey = str(site.get("apikey") or "")
        if not apikey:
            return browse_result([], page, note=f"{name} 未配置 API Key，无法浏览",
                                 adapter=ADAPTER_MTEAM)
        cats = {"censored": MTEAM_JAV_CENSORED,
                "uncensored": MTEAM_JAV_UNCENSORED}.get(str(kind or "all"), MTEAM_JAV_ALL)
        labels: List[str] = []
        if ai_only:
            labels.append("AI破解")
        if cnsub_only:
            labels.append("中字")
        if res_4k:
            labels.append("4k")             # 馒头 4K 标签是小写
        payload = mteam_browse_payload(categories=cats, labels=labels,
                                       keyword=keyword, page=page)
        host = mteam_api_host(site)
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": str(site.get("ua") or UA),
            "x-api-key": apikey,
        }
        client = self._http(headers=headers, site=site)
        response, error = self._call(client, "post", f"https://{host}/api/torrent/search",
                                     json=payload)
        if response is None:
            return browse_result([], page, note=f"{name} 浏览失败：{error or '无响应'}",
                                 adapter=ADAPTER_MTEAM)
        body = self._json(response)
        if body is None:
            return browse_result(
                [], page, adapter=ADAPTER_MTEAM,
                note=f"{name} 浏览失败（HTTP {getattr(response, 'status_code', '—')}）")
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        raw_rows = data.get("data")
        if not isinstance(raw_rows, list):
            return browse_result([], page, adapter=ADAPTER_MTEAM, note=f"{name} 未返回有效的资源列表")
        rows = mteam_rows(site, body, apikey, bool(site.get("proxy")))
        rows = drop_toppings(rows, keyword)
        total_pages = int_of(data.get("totalPages"), 0)
        total = int_of(data.get("total"), 0) or int_of(data.get("totalCount"), 0)
        has_more = (int(page) < total_pages if total_pages else
                    page * payload["pageSize"] < total if total else len(raw_rows) >= payload["pageSize"])
        return browse_result(rows, page, has_more=has_more, total=total,
                             adapter=ADAPTER_MTEAM)

    def _browse_rousi(self, site: Dict[str, Any], *, ai_only: bool, keyword: str,
                      page: int) -> Dict[str, Any]:
        """肉丝按关键词全站检索。只有浏览最新发布时限定 9kg 分类。"""
        name = str(site.get("name") or "")
        apikey = str(site.get("apikey") or "")
        if not apikey:
            return browse_result([], page, note=f"{name} 未配置 API Key，无法浏览",
                                 adapter=ADAPTER_ROUSI)
        host = site_host(site)
        if not host:
            return browse_result([], page, note=f"{name} 未配置站点域名，无法浏览",
                                 adapter=ADAPTER_ROUSI)
        params: Dict[str, Any] = {"page": max(1, int(page or 1)), "page_size": BROWSE_PAGE_SIZE}
        if keyword:
            params["keyword"] = str(keyword)
        else:
            params["category"] = "9kg"
            if ai_only:
                params["keyword"] = "LTX"
        headers = {
            "Authorization": f"Bearer {apikey}",
            "Accept": "application/json",
            "User-Agent": str(site.get("ua") or UA),
        }
        client = self._http(headers=headers, site=site)
        response, error = self._call(client, "get", f"https://{host}/api/v1/torrents",
                                     params=params)
        if response is None:
            return browse_result([], page, note=f"{name} 浏览失败：{error or '无响应'}",
                                 adapter=ADAPTER_ROUSI)
        body = self._json(response)
        if body is None:
            return browse_result(
                [], page, adapter=ADAPTER_ROUSI,
                note=f"{name} 浏览失败（HTTP {getattr(response, 'status_code', '—')}）")
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        if not isinstance(data.get("torrents"), list):
            return browse_result([], page, adapter=ADAPTER_ROUSI, note=f"{name} 未返回有效的资源列表")
        rows = rousi_rows(site, body, apikey, bool(site.get("proxy")))
        total_pages = int_of(data.get("total_pages"), 0) or int_of(data.get("totalPages"), 0)
        total = int_of(data.get("total"), 0) or int_of(data.get("total_count"), 0)
        has_more = (int(page) < total_pages if total_pages else
                    page * BROWSE_PAGE_SIZE < total if total else len(rows) >= BROWSE_PAGE_SIZE)
        return browse_result(rows, page, has_more=has_more, total=total,
                             adapter=ADAPTER_ROUSI)

    def _browse_nexusphp(self, site: Dict[str, Any], adapter: str, *,
                         keyword: str, page: int) -> Dict[str, Any]:
        """老师 / PT时间：最新发布或关键词检索（PT 广场）。"""
        html, note = self._nexusphp_request(site, adapter, keyword=keyword, page=page)
        if note:
            return browse_result([], page, note=note, adapter=adapter)
        rows = _nexusphp_rows(site, html or "", adapter)
        has_more = nexusphp_has_more(html or "", page)
        return browse_result(rows, page, has_more=has_more, adapter=adapter)

    # ---------- 下载内容 ----------

    def resolve(self, enclosure: str, site: Optional[Dict[str, Any]] = None,
                *, external: Optional[Dict[str, Any]] = None
                ) -> Tuple[Optional[Any], str]:
        """把 enclosure 变成下载器能吃的内容：种子字节 / 磁力 / 直链。

        返回（内容, 失败原因）；内容为 None 表示彻底失败。

        `external` 是**外部 BT / 资源库源**的配置（`btsources` 的行）：给了它，HTTP(S)
        `.torrent` 直链就按该源存着的请求头（`X-API-Key` / `Authorization` / 自定义头）
        在插件侧取字节。否则只能把直链交给下载器，而下载器不知道这个源配了什么鉴权头，
        需要鉴权的地址只会得到 401。鉴权失败时明确回「种子地址需要鉴权」，不是笼统的下载失败。
        """
        content = str(enclosure or "")
        if not content:
            return None, "候选缺少下载地址"
        if content.startswith("magnet:"):
            return content, ""
        parsed = parse_recipe(content)
        if parsed is None:
            if isinstance(external, dict) and external:
                blob, why, fatal = self._fetch_source_torrent(content, external)
                if blob:
                    return blob, ""
                if fatal:
                    name = str(external.get("name") or "外部源")
                    return None, f"外部源 {name}：{why}"
                # 非鉴权失败（超时 / 5xx / 不是种子）仍按旧行为把直链交给下载器
            blob = self._fetch_bytes(content, site)
            if blob:
                return blob, ""
            # 取不回字节就把直链交给下载器（由下载器带 Cookie 去取）
            return normalize_url(content), ""
        recipe, request_url = parsed
        real_url, why = self._redeem(recipe, request_url, site)
        if not real_url:
            return None, f"站点换票失败（{why}）" if why else "站点换票失败，无法取得种子下载地址"
        blob = self._fetch_bytes(real_url, site, recipe=recipe)
        if blob:
            return blob, ""
        return None, "种子文件下载失败"

    def _redeem(self, recipe: Dict[str, Any], request_url: str,
                site: Optional[Dict[str, Any]]) -> Tuple[Optional[str], str]:
        """执行换票请求并取出真实下载地址；第二个返回值是失败原因（成功时为空串）。

        失败原因必须带出去：旧版只回一句「换票失败」，坏地址（`InvalidURL`）、接口 4xx、
        响应缺字段在界面上长得一模一样，排查只能靠进容器复现。
        """
        headers = recipe.get("header") if isinstance(recipe.get("header"), dict) else None
        params = recipe.get("params") if isinstance(recipe.get("params"), dict) else None
        cookies = (site or {}).get("cookie") if recipe.get("cookie") else None
        request_url = normalize_url(request_url)
        client = self._http(headers=headers, site=site or {}, cookies=cookies)
        method = "get" if str(recipe.get("method") or "get").lower() == "get" else "post"
        response, error = self._call(client, method, request_url, params=params)
        if response is None:
            reason = error or "无响应"
            _warn(f"换票请求失败：{host_of(request_url) or '—'}（{reason}）")
            return None, reason
        status = getattr(response, "status_code", 0)
        if status != 200:
            _warn(f"换票请求返回 HTTP {status}：{host_of(request_url) or '—'}")
            return None, f"站点返回 HTTP {status}"
        payload = self._json(response)
        if payload is None:
            _warn(f"换票响应不是 JSON：{host_of(request_url) or '—'}")
            return None, "换票响应不是 JSON"
        result_path = str(recipe.get("result") or "")
        value = pick_result(payload, result_path)
        if not isinstance(value, str) or not value:
            message = str(payload.get("message") or payload.get("msg") or "").strip()[:80]
            return None, f"响应里没有 {result_path or '下载地址'}" + (f"：{message}" if message else "")
        return normalize_url(value), ""

    def _fetch_source_torrent(self, url: str, source: Dict[str, Any]
                              ) -> Tuple[Optional[bytes], str, bool]:
        """按外部源配置取回 `.torrent` 字节：(字节, 失败原因, 是否鉴权失败)。

        延迟导入 `btsources`：本模块顶只依赖标准库，纯函数单测不需要宿主与插件配置。
        代理与「同源才带密钥」的口径都在 `btsources.torrent_headers()` / `fetch_torrent_bytes()`。
        """
        try:
            from . import btsources

            blob, why = btsources.fetch_torrent_bytes(
                source, url, proxy=str(source.get("_proxy") or ""))
            fatal = bool(why) and btsources.AUTH_HINT in why
            return blob, why, fatal
        except Exception as error:              # 旁路功能，绝不拖垮下载链
            _warn(f"外部源取种子字节异常：{type(error).__name__}")
            return None, f"{type(error).__name__}", False

    def _fetch_bytes(self, url: str, site: Optional[Dict[str, Any]] = None,
                     recipe: Optional[Dict[str, Any]] = None) -> Optional[bytes]:
        """取回种子文件字节（换过票的地址不再带站点 Cookie，与 MP 行为一致）。"""
        headers = {"User-Agent": str((site or {}).get("ua") or UA),
                   "Accept": "application/x-bittorrent, application/octet-stream, */*"}
        cookies = None if recipe else (site or {}).get("cookie")
        url = normalize_url(url)
        try:
            client = self._http(headers=headers, site=site or {}, cookies=cookies)
            response, _ = self._call(client, "get", url)
            if response is None or response.status_code != 200:
                if recipe:      # 直链这条只是回落给下载器取，不算失败，别刷日志
                    # 只记主机名：换过票的地址常带短时 token，不该进日志
                    _warn(f"取种子字节失败（HTTP {getattr(response, 'status_code', '—')}）："
                          f"{host_of(url) or '—'}")
                return None
            blob = response.content or b""
            return blob if len(blob) > 100 else None
        except Exception:
            return None

    # ---------- 基础设施 ----------

    def _http(self, headers: Optional[Dict[str, Any]] = None,
              site: Optional[Dict[str, Any]] = None, cookies: Any = None) -> Any:
        """构造宿主 HTTP 工具（延迟导入，便于无宿主环境下单测纯函数）。

        **默认校验证书**（0.9.4 B2）：老实现恒 `verify=False`，而这条通道带着站点的 Cookie ——
        等于把登录态交给任何能中间人的一方。个别站点真需要放宽时，在它的站点配置里写
        `verify_tls: false`（默认不写 = 校验）。
        """
        from app.sdk.network import RequestUtils

        verify = bool((site or {}).get("verify_tls", True))
        return RequestUtils(headers=headers, cookies=cookies, proxies=self._proxies(site or {}),
                            timeout=TIMEOUT, verify=verify)

    @staticmethod
    def _call(client: Any, method: str, url: str, **kwargs: Any) -> Tuple[Any, str]:
        """发一次请求；失败时把异常类型与文本带回来（不抛给上层，便于写进任务说明）。"""
        try:
            if str(method).lower() == "post":
                return client.post_res(url=url, raise_exception=True, **kwargs), ""
            return client.get_res(url=url, raise_exception=True, **kwargs), ""
        except Exception as error:
            return None, f"{type(error).__name__}: {str(error)[:160]}"

    @staticmethod
    def _json(response: Any) -> Optional[Dict[str, Any]]:
        """安全解析 JSON 响应，失败返回 None。"""
        if response is None or getattr(response, "status_code", 0) != 200:
            return None
        try:
            payload = response.json()
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None
