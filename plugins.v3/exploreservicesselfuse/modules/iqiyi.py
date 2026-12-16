# 聚合自 LLL001a/MoviePilot-Plugins 的 plugins.v3/iqiyidiscover（上游 v2.1.5），保留原生媒体身份与风控处理
import json
import re
import threading
import time
from typing import Any, Dict, List, Optional

from app.schemas import (
    DiscoverMediaSource,
    DiscoverSourceEventData,
    MediaInfo as SchemaMediaInfo,
    Response,
)
from app.schemas.types import MediaSource, MediaType
from app.sdk.config import settings
from app.sdk.events import Event
from app.sdk.logging import logger
from app.sdk.media import MediaInfo, MetaInfo
from app.sdk.network import RequestUtils

from .base import SourceModule, build_discover_media_info, clone_recognized_media

try:
    from cloakbrowser import launch_context
except ImportError:
    launch_context = None

IQIYI_MEDIA_SOURCE = MediaSource("iqiyi")

CHANNEL_PARAMS = {
    "tv": {"channel_id": "2", "name": "电视剧"},
    "movie": {"channel_id": "1", "name": "电影"},
    "anime": {"channel_id": "4", "name": "动漫"},
    "variety": {"channel_id": "6", "name": "综艺"},
}

GROUP_MODEL_MAP = {
    "排序": "mode",
    "类型": "type",
    "地区": "area",
    "时间": "year",
    "资费": "pay",
    "付费": "pay",
    "殿堂": "hall",
    "推荐": "recommend",
    "连载": "serial",
    "版本": "version",
    "风格": "style",
    "明星": "star",
    "奖项": "award",
    "剧场": "theater",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://www.iqiyi.com/",
}

VIDEOLIB_DATA_URL = "https://mesh.if.iqiyi.com/portal/lw/videolib/data"
VIDEOLIB_TAG_URL = "https://mesh.if.iqiyi.com/portal/lw/videolib/tag"

BASE_PARAMS = {
    "uid": "",
    "passport_id": "",
    "ret_num": "60",
    "pcv": "17.084.26143",
    "version": "17.084.26143",
    "device_id": "4b0c3e7cb568d5e6ccc4bf823293e709",
    "session": "",
    "token": "",
    "os": "10.0",
    "conduit_id": "",
    "vip": "0",
    "auth": "",
    "recent_selected_tag": "",
}

BASE_UI: Optional[List[dict]] = None
_UI_BUILD_LOCK = threading.Lock()
_UI_BUILDING = False
_UI_THREAD: Optional[threading.Thread] = None


def init_base_ui() -> List[dict]:
    """
    初始化爱奇艺筛选 UI

    通过 videolib/tag 接口获取各频道的筛选标签，生成 Vuetify 筛选组件

    :return List: 筛选 UI 配置列表
    """
    ui: List[dict] = []
    for key, value in CHANNEL_PARAMS.items():
        params = {
            "channel_id": value["channel_id"],
            "tagAdd": "",
            "selected_tag_name": "免费",
            "version": "17.084.26143",
            "device": "4b0c3e7cb568d5e6ccc4bf823293e709",
            "uid": "",
        }
        try:
            res = RequestUtils(headers=HEADERS).get_res(VIDEOLIB_TAG_URL, params=params)
            if res is None or not res.ok:
                logger.warning(f"获取爱奇艺筛选标签失败: {key}")
                continue
            tag_groups = res.json()
        except Exception as err:
            logger.warning(f"获取爱奇艺筛选标签异常: {key} {err}")
            continue
        if not isinstance(tag_groups, list):
            continue
        for group in tag_groups:
            if not group.get("display"):
                continue
            group_name = group.get("group")
            tags = group.get("tags", [])
            if not tags:
                continue
            model = GROUP_MODEL_MAP.get(group_name, group_name)
            chip_data = [
                {
                    "component": "VChip",
                    "props": {
                        "filter": True,
                        "tile": True,
                        "value": tag.get("tag_param")
                        or (
                            f"{tag.get('query_param')}={tag.get('query_value')}"
                            if tag.get("query_param")
                            and tag.get("query_value") not in (None, "")
                            else ""
                        ),
                    },
                    "text": tag.get("text", ""),
                }
                for tag in tags
            ]
            ui.append(
                {
                    "component": "div",
                    "props": {
                        "class": "flex justify-start items-center",
                        "show": "{{mtype == '" + key + "'}}",
                    },
                    "content": [
                        {
                            "component": "div",
                            "props": {"class": "mr-5"},
                            "content": [{"component": "VLabel", "text": group_name}],
                        },
                        {
                            "component": "VChipGroup",
                            "props": {"model": model},
                            "content": chip_data,
                        },
                    ],
                }
            )
    return ui


def _build_base_ui() -> None:
    """
    后台构建爱奇艺筛选 UI
    """
    global BASE_UI, _UI_BUILDING
    try:
        BASE_UI = init_base_ui()
    except Exception as err:
        logger.warning(f"构建爱奇艺筛选 UI 失败：{err}")
        BASE_UI = []
    finally:
        _UI_BUILDING = False


def ensure_base_ui(timeout: float = 0.0) -> List[dict]:
    """
    返回爱奇艺筛选 UI

    缓存缺失时在后台构建，探索页请求不等待网络，只有插件初始化阶段允许短时等待

    :param timeout (float): 初始化阶段等待构建完成的最长秒数

    :return List: 筛选 UI 配置列表
    """
    global BASE_UI, _UI_BUILDING, _UI_THREAD
    if BASE_UI is not None:
        return BASE_UI
    with _UI_BUILD_LOCK:
        if BASE_UI is not None:
            return BASE_UI
        if not _UI_BUILDING:
            _UI_BUILDING = True
            _UI_THREAD = threading.Thread(
                target=_build_base_ui,
                daemon=True,
                name="iqiyi-filter-ui",
            )
            _UI_THREAD.start()
    if timeout > 0 and _UI_THREAD is not None:
        _UI_THREAD.join(timeout)
    return BASE_UI or []


class IqiyiDiscover(SourceModule):
    """
    爱奇艺探索模块，让聚合插件提供爱奇艺数据浏览
    """

    plugin_name = "爱奇艺"

    MEDIA_IDENTITY_KEY = "media_identity"
    COOKIE_KEY = "iqiyi_cookie"

    def __init__(self, owner: Any, module_key: str) -> None:
        super().__init__(owner, module_key)
        self._cookie = ""
        self._cookie_refresh_time = 0.0
        self._refresh_cron = ""
        self._cookie_lock = threading.Lock()
        self._cookie_task: Optional[threading.Thread] = None
        self._closed = False

    def init_plugin(self, config: Optional[dict] = None) -> None:
        """
        根据配置初始化爱奇艺探索模块

        :param config (dict): 模块配置，包含 enabled、cookie、refresh_cron
        """
        config = config or {}
        self._closed = False
        self._enabled = bool(config.get("enabled", False))
        self._cookie = self._parse_cookie(config.get("cookie") or "")
        self._refresh_cron = config.get("refresh_cron") or ""
        if "iqiyipic.com" not in settings.SECURITY_IMAGE_DOMAINS:
            settings.SECURITY_IMAGE_DOMAINS.append("iqiyipic.com")
        if not self._enabled:
            return
        if not self._cookie:
            self._cookie = self.get_data(self.COOKIE_KEY) or ""
        if self._cookie:
            logger.info(
                f"已加载爱奇艺 Cookie（{'含' if '__dfp=' in self._cookie else '未含'} __dfp，{len(self._cookie)} 字符）"
            )
        if not self._cookie:
            self._schedule_cookie_refresh("iqiyi-cookie-prewarm")
        ensure_base_ui(timeout=2.0)

    def get_state(self) -> bool:
        """
        返回模块是否已启用

        :return bool: 启用状态
        """
        return bool(self._enabled)

    def get_media_source(self) -> List[Dict[str, Any]]:
        """
        返回爱奇艺媒体数据源声明

        :return List: 媒体数据源声明列表
        """
        return [
            {
                "name": "爱奇艺",
                "media_source": IQIYI_MEDIA_SOURCE,
                "media_types": [MediaType.MOVIE, MediaType.TV],
            }
        ]

    def get_api(self) -> List[Dict[str, Any]]:
        """
        返回爱奇艺探索数据源 API

        :return List: API 端点列表
        """
        return [
            {
                "path": "/iqiyi_discover",
                "endpoint": self.iqiyi_discover,
                "methods": ["GET"],
                "summary": "爱奇艺探索数据源",
                "description": "获取爱奇艺探索数据",
                "response_model": Response[List[SchemaMediaInfo]],
            }
        ]

    def get_service(self) -> List[Dict[str, Any]]:
        """
        返回爱奇艺 Cookie 定时刷新服务

        :return List: 定时服务列表
        """
        if not self.get_state() or not self._refresh_cron:
            return []
        from apscheduler.triggers.cron import CronTrigger

        try:
            trigger = CronTrigger.from_crontab(self._refresh_cron)
        except Exception as err:
            logger.warning(
                f"爱奇艺探索定时刷新周期配置无效：{self._refresh_cron} - {err}"
            )
            return []
        return [
            {
                "id": "IqiyiDiscover.RefreshCookie",
                "name": "爱奇艺探索Cookie定时刷新",
                "trigger": trigger,
                "func": self.refresh_cookie,
                "kwargs": {},
            }
        ]

    def refresh_cookie(self) -> bool:
        """
        刷新爱奇艺 Cookie，供宿主定时服务调用

        :return bool: 是否刷新成功
        """
        return self._auto_refresh_cookie()

    @staticmethod
    def _parse_cookie(raw: str) -> str:
        """
        解析用户提供的 Cookie，转换为标准请求头格式

        支持标准格式、浏览器开发者工具表格格式、JSON 数组格式，
        以及直接粘贴单个 __dfp 的值（会自动补全为 __dfp=值）

        :param raw (str): 用户提供的原始 Cookie 字符串

        :return str: 标准 Cookie 字符串
        """
        if not raw:
            return ""
        text = raw.strip()
        if text.startswith("[") and text.endswith("]"):
            try:
                items = json.loads(text)
                pairs = [
                    f"{item.get('name')}={item.get('value')}"
                    for item in items
                    if isinstance(item, dict)
                    and item.get("name")
                    and item.get("value") is not None
                ]
                if pairs:
                    return "; ".join(pairs)
            except (ValueError, TypeError):
                pass
        if "\t" in text:
            pairs = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                cols = line.split("\t")
                if len(cols) >= 2 and cols[0].strip() and cols[1].strip():
                    pairs.append(f"{cols[0].strip()}={cols[1].strip()}")
            if pairs:
                return "; ".join(pairs)
        normalized = " ".join(text.split())
        if normalized and "=" not in normalized and ";" not in normalized:
            return f"__dfp={normalized}"
        return normalized

    @staticmethod
    def _extract_device_id(cookie: str) -> Optional[str]:
        """
        从 Cookie 中提取设备 ID

        :param cookie (str): Cookie 字符串

        :return str: 设备 ID，未找到时返回 None
        """
        if not cookie:
            return None
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("QC005="):
                return part.split("=", 1)[1].strip()
        return None

    @staticmethod
    def _launch_browser() -> Any:
        """
        启动浏览器上下文

        优先使用 cloakbrowser 生成设备指纹，缺失时回退到宿主浏览器 SDK

        :return Any: 浏览器上下文
        """
        if launch_context is not None:
            return launch_context(headless=True)
        from app.sdk.browser import launch_browser_context

        return launch_browser_context(headless=True)

    def _collect_browser_cookies(self, context: Any) -> List[Dict[str, Any]]:
        """在已启动的浏览器上下文中访问爱奇艺并收集 Cookie，避免长时间等待页面资源完全空闲。"""
        page = None
        tried_home = False
        try:
            page = context.new_page()
            try:
                page.set_default_timeout(15000)
            except Exception:
                pass
            try:
                page.goto(
                    "https://www.iqiyi.com/list/tv/",
                    wait_until="domcontentloaded",
                    timeout=15000,
                )
            except Exception as err:  # noqa: BLE001 - 片库页加载失败时回退到首页
                logger.debug(f"爱奇艺片库页加载失败，改试首页：{err}")
                page.goto(
                    "https://www.iqiyi.com/",
                    wait_until="domcontentloaded",
                    timeout=12000,
                )
                tried_home = True
            cookies: List[Dict[str, Any]] = []
            for index, wait_seconds in enumerate((2.0, 2.5)):
                if self._closed:
                    break
                time.sleep(wait_seconds)
                cookies = context.cookies() or []
                names = {
                    str(item.get("name") or "")
                    for item in cookies
                    if isinstance(item, dict)
                }
                if "__dfp" in names:
                    return cookies
                if index == 0 and not tried_home:
                    tried_home = True
                    try:
                        page.goto(
                            "https://www.iqiyi.com/",
                            wait_until="domcontentloaded",
                            timeout=12000,
                        )
                    except Exception as err:  # noqa: BLE001 - 首页回退失败继续等待现有页面 Cookie
                        logger.debug(f"爱奇艺首页回退加载失败：{err}")
            return [item for item in cookies if isinstance(item, dict)]
        finally:
            if page:
                try:
                    page.close()
                except Exception:
                    pass

    def _fetch_browser_cookies(self) -> List[Dict[str, Any]]:
        """优先通过宿主 V3 浏览器调度上下文获取 Cookie，失败时回退到直接启动。"""
        try:
            from app.sdk.browser import browser_context as host_browser_context
        except Exception:
            host_browser_context = None
        if host_browser_context is not None:
            with host_browser_context(
                headless=True,
                cancelled=lambda: self._closed,
                queue_timeout=10,
            ) as context:
                return self._collect_browser_cookies(context)
        context = self._launch_browser()
        try:
            return self._collect_browser_cookies(context)
        finally:
            if context:
                try:
                    context.close()
                except Exception:
                    pass

    def _auto_refresh_cookie(self) -> bool:
        """
        通过浏览器访问爱奇艺片库页面获取 Cookie

        爱奇艺接口有风控，需要携带 __dfp 设备指纹；并发锁保证同一时间只有一个刷新任务

        :return bool: 是否成功获取 Cookie
        """
        if not self._cookie_lock.acquire(blocking=False):
            logger.info("已有爱奇艺 Cookie 获取任务在运行，跳过本次刷新")
            return bool(self._cookie)
        started = time.monotonic()
        self._cookie_refresh_time = time.time()
        try:
            if self._closed:
                return False
            logger.info("正在通过浏览器自动获取爱奇艺 Cookie")
            cookies = self._fetch_browser_cookies()
            elapsed = time.monotonic() - started
            if not cookies:
                logger.warning(f"未获取到爱奇艺 Cookie（耗时 {elapsed:.1f} 秒）")
                return False
            cookie_str = "; ".join(
                f"{item.get('name')}={item.get('value')}"
                for item in cookies
                if item.get("name") and item.get("value")
            )
            if not cookie_str:
                logger.warning(f"爱奇艺 Cookie 为空（耗时 {elapsed:.1f} 秒）")
                return False
            cookie_names = {
                str(item.get("name") or "")
                for item in cookies
                if isinstance(item, dict)
            }
            if "__dfp" not in cookie_names:
                logger.warning(
                    f"已获取 {len(cookies)} 项 Cookie 但缺少 __dfp 设备指纹（耗时 {elapsed:.1f} 秒），"
                    "未覆盖现有 Cookie；若自动获取持续失败，请手动复制含 __dfp 的 Cookie"
                )
                return False
            if self._closed:
                logger.info("爱奇艺探索模块已停止，放弃本次 Cookie 获取结果")
                return False
            self._cookie = cookie_str
            self._cookie_refresh_time = time.time()
            self.save_data(self.COOKIE_KEY, cookie_str)
            logger.info(
                f"成功获取爱奇艺 Cookie（{len(cookies)} 项，含 __dfp，耗时 {elapsed:.1f} 秒）"
            )
            return True
        except Exception as err:
            elapsed = time.monotonic() - started
            logger.error(
                f"自动获取爱奇艺 Cookie 失败（耗时 {elapsed:.1f} 秒）: {err}",
                exc_info=True,
            )
            return False
        finally:
            try:
                self._cookie_lock.release()
            except RuntimeError:
                pass

    def _schedule_cookie_refresh(
        self, thread_name: str = "iqiyi-cookie-refresh"
    ) -> None:
        """
        在后台线程刷新爱奇艺 Cookie，避免阻塞探索请求

        :param thread_name (str): 后台线程名称
        """
        if self._closed:
            return
        if self._cookie_task and self._cookie_task.is_alive():
            return
        if self._cookie_lock.locked():
            return
        self._cookie_task = threading.Thread(
            target=self._auto_refresh_cookie,
            daemon=True,
            name=thread_name,
        )
        self._cookie_task.start()

    def _ensure_cookie(self) -> None:
        """
        确保请求前存在可用 Cookie

        已有预热/刷新任务时做有限等待，否则安排后台刷新，不再在请求线程同步启动浏览器
        """
        if not self._cookie:
            self._cookie = self.get_data(self.COOKIE_KEY) or ""
        thread = self._cookie_task
        if thread and thread.is_alive():
            thread.join(timeout=10)
            if self._cookie:
                return
            if thread.is_alive():
                logger.warning("爱奇艺 Cookie 后台获取仍在进行，本次请求先使用无 Cookie 状态重试")
                return
            self._cookie = self.get_data(self.COOKIE_KEY) or ""
        elif not self._cookie:
            self._schedule_cookie_refresh()

    def _request(self, channel_id: str, page: int, filter_params: str) -> List[dict]:
        """
        请求爱奇艺筛选数据接口

        :param channel_id (str): 频道 ID
        :param page (int): 页码
        :param filter_params (str): 筛选参数 JSON 字符串

        :return List: 媒体数据列表
        """
        params = dict(BASE_PARAMS)
        params["channel_id"] = channel_id
        params["page_id"] = str(page)
        params["filter"] = filter_params or '{"mode":"11"}'
        self._ensure_cookie()

        def send() -> Dict[str, Any]:
            headers = dict(HEADERS)
            device_id = self._extract_device_id(self._cookie)
            if device_id:
                params["device_id"] = device_id
            if self._cookie:
                headers["Cookie"] = self._cookie
            res = RequestUtils(headers=headers).get_res(
                VIDEOLIB_DATA_URL, params=params
            )
            if res is None:
                raise ConnectionError("无法连接爱奇艺，请检查网络连接！")
            if not res.ok:
                raise ValueError(f"请求爱奇艺 API失败：{res.text}")
            return res.json() or {}

        data = send()
        if data.get("code") == 0 and not data.get("data"):
            logger.warning("爱奇艺接口返回空数据，可能被风控拦截")
            previous_cookie = self._cookie
            if time.time() - self._cookie_refresh_time >= 60:
                self._schedule_cookie_refresh()
            thread = self._cookie_task
            if previous_cookie and thread and thread.is_alive():
                thread.join(timeout=10)
            if self._cookie and self._cookie != previous_cookie:
                data = send()
        return data.get("data") or []

    def _save_media_identities(self, items: List[dict]) -> None:
        """
        保存媒体身份缓存，供后续媒体识别使用

        :param items (List): 爱奇艺媒体数据列表
        """
        identities = self.get_data(self.MEDIA_IDENTITY_KEY) or {}
        for item in items:
            media_id = str(item.get("album_id") or item.get("entity_id") or "")
            title = item.get("display_name") or item.get("title")
            if not media_id or not title:
                continue
            identities[media_id] = {"title": title, "year": self._get_year(item)}
        self.save_data(
            self.MEDIA_IDENTITY_KEY, dict(list(identities.items())[-2000:])
        )

    def _get_media_identity(self, media_id: str) -> Dict[str, Any]:
        """
        获取媒体身份缓存

        :param media_id (str): 爱奇艺媒体 ID

        :return Dict: 媒体身份字典
        """
        identities = self.get_data(self.MEDIA_IDENTITY_KEY) or {}
        return identities.get(str(media_id)) or {}

    def _remember_media_identity(
        self, media_id: str, title: str, year: Optional[str]
    ) -> None:
        """
        记录媒体身份

        :param media_id (str): 爱奇艺媒体 ID
        :param title (str): 标题
        :param year (str): 年份
        """
        identities = self.get_data(self.MEDIA_IDENTITY_KEY) or {}
        identities[str(media_id)] = {"title": title, "year": year}
        self.save_data(
            self.MEDIA_IDENTITY_KEY, dict(list(identities.items())[-2000:])
        )

    @staticmethod
    def _normalize_media_type(mtype: Any) -> Optional[MediaType]:
        """
        规范化媒体类型

        :param mtype (Any): 媒体类型

        :return MediaType: 媒体类型枚举，无法识别时返回 None
        """
        if isinstance(mtype, MediaType):
            return mtype
        try:
            return MediaType(mtype) if mtype else None
        except (TypeError, ValueError):
            return None

    def recognize_media(
        self,
        meta: Any = None,
        mtype: Any = None,
        media_source: Optional[MediaSource] = None,
        media_id: Optional[str] = None,
        episode_group: Optional[str] = None,
        cache: bool = True,
        **kwargs: Any,
    ) -> Any:
        """
        通过爱奇艺媒体 ID 识别媒体信息

        :param meta (Any): 已知媒体元数据
        :param mtype (MediaType): 媒体类型
        :param media_source (MediaSource): 媒体来源
        :param media_id (str): 爱奇艺媒体 ID
        :param episode_group (str): 剧集组
        :param cache (bool): 是否使用 MoviePilot 识别缓存
        :param kwargs (Any): 兼容 MoviePilot 模块参数

        :return Any: 识别成功返回媒体信息，否则返回 None
        """
        if str(media_source or "").lower() not in {"iqiyi", "iqiyidiscover"}:
            return None
        if not media_id:
            return None
        media_type = self._normalize_media_type(mtype or getattr(meta, "type", None))
        source_media = self._get_media_identity(str(media_id))
        title = source_media.get("title") or getattr(meta, "title", None)
        year = source_media.get("year") or getattr(meta, "year", None)
        if not title:
            return None
        self._remember_media_identity(
            str(media_id), title, str(year) if year else None
        )
        recognize_meta = MetaInfo(title=title)
        recognize_meta.year = str(year) if year else None
        recognize_meta.type = media_type
        mediainfo = self.chain.run_module(
            "recognize_media",
            meta=recognize_meta,
            mtype=media_type,
            media_source=MediaSource.TMDB,
            media_id=None,
            episode_group=episode_group,
            cache=cache,
        )
        if not mediainfo:
            return None
        return clone_recognized_media(
            mediainfo,
            media_source=IQIYI_MEDIA_SOURCE,
            media_id=media_id,
        )

    async def async_recognize_media(
        self,
        meta: Any = None,
        mtype: Any = None,
        media_source: Optional[MediaSource] = None,
        media_id: Optional[str] = None,
        episode_group: Optional[str] = None,
        cache: bool = True,
        **kwargs: Any,
    ) -> Any:
        """
        异步通过爱奇艺媒体 ID 识别媒体信息

        :param meta (Any): 已知媒体元数据
        :param mtype (MediaType): 媒体类型
        :param media_source (MediaSource): 媒体来源
        :param media_id (str): 爱奇艺媒体 ID
        :param episode_group (str): 剧集组
        :param cache (bool): 是否使用 MoviePilot 识别缓存
        :param kwargs (Any): 兼容 MoviePilot 模块参数

        :return Any: 识别成功返回媒体信息，否则返回 None
        """
        if str(media_source or "").lower() not in {"iqiyi", "iqiyidiscover"}:
            return None
        if not media_id:
            return None
        media_type = self._normalize_media_type(mtype or getattr(meta, "type", None))
        source_media = self._get_media_identity(str(media_id))
        title = source_media.get("title") or getattr(meta, "title", None)
        year = source_media.get("year") or getattr(meta, "year", None)
        if not title:
            return None
        identities = await self.async_get_data(self.MEDIA_IDENTITY_KEY) or {}
        identities[str(media_id)] = {
            "title": title,
            "year": str(year) if year else None,
        }
        await self.async_save_data(
            self.MEDIA_IDENTITY_KEY, dict(list(identities.items())[-2000:])
        )
        recognize_meta = MetaInfo(title=title)
        recognize_meta.year = str(year) if year else None
        recognize_meta.type = media_type
        mediainfo = await self.chain.async_run_module(
            "async_recognize_media",
            meta=recognize_meta,
            mtype=media_type,
            media_source=MediaSource.TMDB,
            media_id=None,
            episode_group=episode_group,
            cache=cache,
        )
        if not mediainfo:
            return None
        return clone_recognized_media(
            mediainfo,
            media_source=IQIYI_MEDIA_SOURCE,
            media_id=media_id,
        )

    _LEGACY_FILTER_KEYS = {
        "mode": "mode",
        "type": "three_category_id_v2",
        "area": "three_category_id_v2",
        "year": "market_release_date_level",
        "pay": "is_purchase",
        "hall": "smart_tag_v2",
        "recommend": "smart_tag_v2",
        "award": "structure_id",
        "theater": "smart_tag_v2",
        "serial": "is_album_finished",
        "version": "three_category_id_v2",
        "style": "three_category_id_v2",
        "star": "smart_tag_v2",
    }

    @staticmethod
    def _clean_param(value: Optional[str]) -> Optional[str]:
        """
        清理探索页传入的空参数

        :param value (str): 原始参数

        :return str: 清理后的参数，空值返回 None
        """
        if value is None or value == "None" or value == "null" or value == "":
            return None
        return value

    @classmethod
    def _append_filter_param(
        cls, filter_params: Dict[str, str], name: str, value: Optional[str]
    ) -> None:
        """
        将前端筛选参数写入爱奇艺 filter JSON

        优先解析标签接口返回的 tag_param（形如 key=value 或 key=value,key2=value2），
        兼容旧 UI 直接提交 query_value 的情况

        :param filter_params (Dict): 待提交的筛选参数字典
        :param name (str): 前端参数名
        :param value (str): 前端参数值
        """
        if not value:
            return
        value = value.strip()
        if not value:
            return
        applied = False
        if "=" in value:
            for part in value.split(","):
                key, sep, val = part.partition("=")
                key = key.strip()
                val = val.strip()
                if sep and key and val:
                    filter_params[key] = val
                    applied = True
        if not applied:
            key = cls._LEGACY_FILTER_KEYS.get(name)
            if key:
                filter_params[key] = value

    def iqiyi_discover(
        self,
        mtype: str = "tv",
        mode: Optional[str] = None,
        type: Optional[str] = None,
        area: Optional[str] = None,
        year: Optional[str] = None,
        pay: Optional[str] = None,
        hall: Optional[str] = None,
        recommend: Optional[str] = None,
        award: Optional[str] = None,
        theater: Optional[str] = None,
        serial: Optional[str] = None,
        version: Optional[str] = None,
        style: Optional[str] = None,
        star: Optional[str] = None,
        page: int = 1,
        count: int = 60,
    ) -> Response[List[SchemaMediaInfo]]:
        """
        获取爱奇艺探索数据

        :param mtype (str): 频道类型，tv/movie/anime/variety
        :param mode (str): 排序方式
        :param type (str): 类型筛选
        :param area (str): 地区筛选
        :param year (str): 年份筛选
        :param pay (str): 资费筛选
        :param hall (str): 殿堂筛选
        :param recommend (str): 推荐筛选
        :param award (str): 奖项筛选
        :param theater (str): 剧场筛选
        :param serial (str): 连载状态筛选
        :param version (str): 版本筛选
        :param style (str): 风格筛选
        :param star (str): 明星筛选
        :param page (int): 页码
        :param count (int): 每页数量

        :return Response: 探索数据响应
        """
        if mtype not in CHANNEL_PARAMS:
            logger.warning(f"未知的爱奇艺频道类型: {mtype}")
            return Response(success=False, message="未知的爱奇艺频道类型")

        filter_params: Dict[str, str] = {}
        for name, value in (
            ("mode", mode),
            ("type", type),
            ("area", area),
            ("year", year),
            ("pay", pay),
            ("hall", hall),
            ("recommend", recommend),
            ("award", award),
            ("theater", theater),
            ("serial", serial),
            ("version", version),
            ("style", style),
            ("star", star),
        ):
            self._append_filter_param(
                filter_params, name, self._clean_param(value)
            )
        if not filter_params:
            filter_params = {"mode": "11"}

        try:
            result = self._request(
                CHANNEL_PARAMS[mtype]["channel_id"],
                page,
                json.dumps(filter_params, ensure_ascii=False),
            )
        except Exception as err:
            logger.error(str(err))
            return Response(success=False, message="获取爱奇艺探索数据失败")

        if not result:
            if not self._cookie:
                return Response(
                    success=False,
                    message="未能获取爱奇艺 Cookie（可能浏览器自动获取失败或仍在后台获取），请稍后重试或在插件配置中手动填写包含 __dfp 的 Cookie",
                )
            return Response(success=True, data=[])
        target_channel_id = CHANNEL_PARAMS[mtype]["channel_id"]
        result = [
            item
            for item in result
            if str(item.get("channel_id")) == target_channel_id
            and not self._is_episode_item(item)
        ]
        self._save_media_identities(result)
        if mtype == "movie":
            results = [
                media
                for item in result
                if (media := self._movie_to_media(item)) is not None
            ]
        else:
            results = [
                media
                for item in result
                if (media := self._series_to_media(item)) is not None
            ]
        return Response(success=True, data=results[:count])

    @staticmethod
    def _is_episode_item(media_info: dict) -> bool:
        """
        判断是否为爱奇艺单集更新条目，避免混入剧集列表造成重复卡片与横版剧照
        """
        title = media_info.get("title") or ""
        if re.search(r"第\s*\d+\s*集", title):
            return True
        cover = media_info.get("image_cover") or ""
        if not (media_info.get("image_url_2x") or media_info.get("image_url_normal")) and "/v_" in cover:
            return True
        album_id = media_info.get("album_id")
        entity_id = media_info.get("entity_id")
        if album_id and entity_id and str(album_id) != str(entity_id):
            return True
        return False

    def _movie_to_media(self, movie_info: dict) -> Optional[SchemaMediaInfo]:
        """
        爱奇艺电影数据转换为 schemas.MediaInfo

        :param movie_info (dict): 爱奇艺媒体数据

        :return SchemaMediaInfo: 媒体信息
        """
        return build_discover_media_info(
            media_type=MediaType.MOVIE,
            media_source=IQIYI_MEDIA_SOURCE,
            title=movie_info.get("display_name") or movie_info.get("title"),
            year=self._get_year(movie_info),
            media_id=movie_info.get("album_id") or movie_info.get("entity_id"),
            poster_path=self._get_poster(movie_info),
        )

    def _series_to_media(self, series_info: dict) -> Optional[SchemaMediaInfo]:
        """
        爱奇艺剧集数据转换为 schemas.MediaInfo

        :param series_info (dict): 爱奇艺媒体数据

        :return SchemaMediaInfo: 媒体信息
        """
        return build_discover_media_info(
            media_type=MediaType.TV,
            media_source=IQIYI_MEDIA_SOURCE,
            title=series_info.get("display_name") or series_info.get("title"),
            year=self._get_year(series_info),
            media_id=series_info.get("album_id") or series_info.get("entity_id"),
            poster_path=self._get_poster(series_info),
        )

    @staticmethod
    def _get_year(media_info: dict) -> Optional[str]:
        """
        从媒体数据中提取年份

        :param media_info (dict): 爱奇艺媒体数据

        :return str: 年份字符串
        """
        date = media_info.get("date") or {}
        if isinstance(date, dict) and date.get("year"):
            return str(date.get("year"))
        if media_info.get("showDate"):
            return str(media_info.get("showDate")).split("-")[0]
        return None

    @staticmethod
    def _get_poster(media_info: dict) -> Optional[str]:
        """
        获取高清海报地址

        优先使用接口返回的高清字段，其次从封面基础地址构造 300x450 竖版海报

        :param media_info (dict): 爱奇艺媒体数据

        :return str: 海报地址
        """
        poster = media_info.get("image_url_2x") or media_info.get("image_url_normal")
        if poster:
            return poster
        cover = media_info.get("image_cover")
        if cover:
            base = re.sub(r"_\d+_\d+\.\w+$", "", cover)
            base = re.sub(r"\.\w+$", "", base)
            if base:
                return f"{base}_300_450.jpg"
        return cover

    @staticmethod
    def iqiyi_filter_ui() -> List[dict]:
        """
        爱奇艺过滤参数 UI 配置

        :return List: 前端表单组件列表
        """
        mtype_ui = [
            {
                "component": "VChip",
                "props": {"filter": True, "tile": True, "value": key},
                "text": value["name"],
            }
            for key, value in CHANNEL_PARAMS.items()
        ]
        ui: List[dict] = [
            {
                "component": "div",
                "props": {"class": "flex justify-start items-center"},
                "content": [
                    {
                        "component": "div",
                        "props": {"class": "mr-5"},
                        "content": [{"component": "VLabel", "text": "种类"}],
                    },
                    {
                        "component": "VChipGroup",
                        "props": {"model": "mtype"},
                        "content": mtype_ui,
                    },
                ],
            },
        ]
        ui.extend(ensure_base_ui())
        return ui

    def discover_source(self, event: Event) -> None:
        """
        向探索事件注册爱奇艺数据源

        :param event (Event): 探索数据源事件
        """
        if not self._enabled:
            return
        event_data: DiscoverSourceEventData = event.event_data
        iqiyi_source = DiscoverMediaSource(
            name="爱奇艺",
            media_source=IQIYI_MEDIA_SOURCE,
            mediaid_prefix="iqiyi",
            api_path=f"plugin/{self.plugin_id}/iqiyi_discover?apikey={settings.API_TOKEN}",
            filter_params={
                "mtype": "tv",
                "mode": None,
                "type": None,
                "area": None,
                "year": None,
                "pay": None,
                "hall": None,
                "recommend": None,
                "award": None,
                "theater": None,
                "serial": None,
                "version": None,
                "style": None,
                "star": None,
            },
            filter_ui=self.iqiyi_filter_ui(),
            depends={
                "mode": ["mtype"],
                "type": ["mtype"],
                "area": ["mtype"],
                "year": ["mtype"],
                "pay": ["mtype"],
                "hall": ["mtype"],
                "recommend": ["mtype"],
                "award": ["mtype"],
                "theater": ["mtype"],
                "serial": ["mtype"],
                "version": ["mtype"],
                "style": ["mtype"],
                "star": ["mtype"],
            },
        )
        if not event_data.extra_sources:
            event_data.extra_sources = [iqiyi_source]
        else:
            event_data.extra_sources.append(iqiyi_source)

    def stop_service(self) -> None:
        """
        停止爱奇艺探索模块，标记停用状态以阻止后台 Cookie 线程继续写回数据
        """
        self._closed = True
        self._cookie = ""
        self._cookie_task = None
