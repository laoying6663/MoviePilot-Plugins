# 适配自 DDSRem-Dev/MoviePilot-Plugins 的 plugins.v3/tencentvideodiscover，保留原生媒体身份与筛选参数
import asyncio
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from app.schemas import (
    DiscoverMediaSource,
    DiscoverSourceEventData,
    MediaInfo as SchemaMediaInfo,
    Response,
)
from app.schemas.types import MediaSource, MediaType
from app.sdk.cache import cached
from app.sdk.config import settings
from app.sdk.events import Event
from app.sdk.media import MediaInfo, MetaInfo

from .base import (
    FilterUICache,
    SourceModule,
    build_discover_media_info,
    clone_recognized_media,
    require_items,
    warn_limited,
)

_FILTER_UI = FilterUICache("腾讯视频")
TENCENT_VIDEO_MEDIA_SOURCE = MediaSource("tencentvideo")

CHANNEL_PARAMS = {
    "tv": {"Id": "100113", "Name": "电视剧"},
    "movie": {"Id": "100173", "Name": "电影"},
    "variety": {"Id": "100109", "Name": "综艺"},
    "anime": {"Id": "100119", "Name": "动漫"},
    "children": {"Id": "100150", "Name": "少儿"},
    "documentary": {"Id": "100105", "Name": "纪录片"},
}

PARAMS = {
    "video_appid": "1000005",
    "vplatform": "2",
    "vversion_name": "8.9.10",
    "new_mark_label_enabled": "1",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://v.qq.com/",
}


def _request_page(channel_id: str, filters: str = "", context: dict | None = None) -> dict:
    page_params = {
        "channel_id": channel_id,
        "page_type": "channel_operation",
        "page_id": "channel_list_second_page",
    }
    if filters:
        page_params["filter_params"] = filters
    body = {"page_params": page_params}
    if context:
        body["page_context"] = context
    response = requests.post(
        "https://pbaccess.video.qq.com/trpc.universal_backend_service.page_server_rpc.PageServer/GetPageData",
        params=PARAMS,
        json=body,
        headers=HEADERS,
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("腾讯视频返回业务错误")
    raw_ret = payload.get("ret")
    raw_code = payload.get("code")
    if (
        payload.get("success") is False
        or (raw_ret not in (None, "") and str(raw_ret).strip() not in ("0", "200"))
        or (raw_code not in (None, "") and str(raw_code).strip() not in ("0", "200"))
    ):
        raise ValueError("腾讯视频返回业务错误")
    data = payload.get("data")
    if not isinstance(data, dict) or not data:
        raise ValueError("腾讯视频返回数据异常")
    return data


def init_base_ui() -> List[Dict[str, Any]]:
    """获取腾讯视频动态筛选 UI。"""
    ui = []
    for _key, channel in CHANNEL_PARAMS.items():
        try:
            page = _request_page(channel["Id"])
            module = page["module_list_datas"][1]["module_datas"][0]
            items = require_items(module["item_data_lists"]["item_datas"])
        except Exception as err:
            _FILTER_UI.failed(err)
            continue
        all_index = {}
        for item in items:
            if str(item.get("item_type")) == "11":
                all_index.setdefault(item["item_params"]["index_name"], []).append(item)

        for value in all_index.values():
            data = [
                {
                    "component": "VChip",
                    "props": {
                        "filter": True,
                        "tile": True,
                        "value": j["item_params"]["option_value"],
                    },
                    "text": j["item_params"]["option_name"],
                }
                for j in value
                if str(j["item_params"].get("option_value", "")) != "-1"
            ]
            if str(value[0]["item_params"].get("option_value", "")) == "-1":
                text = value[0]["item_params"]["option_name"]
            else:
                text = value[0]["item_params"]["index_name"]
            ui.append(
                {
                    "component": "div",
                    "props": {
                        "class": "flex justify-start items-center",
                        "show": "{{mtype == '" + _key + "'}}",
                    },
                    "content": [
                        {
                            "component": "div",
                            "props": {"class": "mr-5"},
                            "content": [
                                {
                                    "component": "VLabel",
                                    "text": text,
                                }
                            ],
                        },
                        {
                            "component": "VChipGroup",
                            "props": {
                                "model": value[0]["item_params"]["index_item_key"]
                            },
                            "content": data,
                        },
                    ],
                }
            )

    return ui


def ensure_base_ui(timeout: float = 0.0) -> List[Dict[str, Any]]:
    return _FILTER_UI.get(init_base_ui, timeout)


class TencentVideoDiscover(SourceModule):
    """
    腾讯视频探索插件，让探索支持腾讯视频的数据浏览
    """

    # 插件名称
    plugin_name = "腾讯视频探索"
    # 插件描述
    plugin_desc = "让探索支持腾讯视频的数据浏览。"
    # 插件图标
    plugin_icon = "https://raw.githubusercontent.com/DDSRem-Dev/MoviePilot-Plugins/main/icons/tencentvideo_A.png"
    # 插件版本
    plugin_version = "3.0.1"
    # 插件作者
    plugin_author = "DDSRem"
    # 作者主页
    author_url = "https://github.com/DDSRem"
    # 插件配置项ID前缀
    plugin_config_prefix = "tencentvideodiscover_"
    # 加载顺序
    plugin_order = 99
    # 可使用的用户级别
    auth_level = 1

    # 私有属性
    _enabled = False

    def __init__(self, owner: Any, module_key: str) -> None:
        super().__init__(owner, module_key)
        self._page_keys: dict[tuple[str, str], tuple[str, float]] = {}
        self._page_lock = threading.Lock()

    def init_plugin(self, config: dict = None):
        """
        根据配置初始化插件启用状态

        :param config: 插件配置字典
        """
        if config:
            self._enabled = config.get("enabled")
        if "puui.qpic.cn" not in settings.SECURITY_IMAGE_DOMAINS:
            settings.SECURITY_IMAGE_DOMAINS.append("puui.qpic.cn")
        if self._enabled:
            ensure_base_ui()

    def get_state(self) -> bool:
        """
        返回插件是否已启用

        :return: 插件启用状态
        """
        return self._enabled

    def get_module(self) -> Dict[str, Any]:
        """
        返回腾讯视频媒体识别模块

        :return Dict: 模块方法映射
        """
        return {
            "recognize_media": self.recognize_media,
            "async_recognize_media": self.async_recognize_media,
        }

    @staticmethod
    def get_media_source() -> List[Dict[str, Any]]:
        """
        返回腾讯视频媒体数据源声明

        :return List: 媒体数据源声明列表
        """
        return [
            {
                "name": "腾讯视频",
                "media_source": TENCENT_VIDEO_MEDIA_SOURCE,
                "media_types": [MediaType.MOVIE, MediaType.TV],
            }
        ]

    def _save_media_identities(self, items: List[Dict[str, Any]]) -> None:
        updates = {
            str(item["cid"]): {
                "title": item["title"],
                "year": str(item.get("year") or "").strip() or None,
            }
            for item in items if item.get("cid") and item.get("title")
        }
        self.merge_identities(self._identity_cache_key, updates)

    def _remember_media_identity(
        self, media_id: str, title: str, year: Optional[str]
    ) -> None:
        updates = {str(media_id): {"title": title, "year": year}}
        self.merge_identities(self._identity_cache_key, updates)

    @staticmethod
    def _normalize_media_type(mtype: Any) -> Optional[MediaType]:
        if isinstance(mtype, MediaType):
            return mtype
        try:
            return MediaType(mtype) if mtype else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _fetch_tencent_media(media_id: str) -> Optional[Dict[str, Any]]:
        try:
            response = requests.get(
                "https://node.video.qq.com/x/api/float_vinfo2",
                params={"cid": media_id},
                headers=HEADERS,
                timeout=15,
            )
            response.raise_for_status()
            data = response.json().get("c") or {}
            if not data.get("title"):
                return None
            return {
                "title": data.get("title"),
                "year": str(data.get("year") or "").strip() or None,
                "overview": data.get("description"),
            }
        except Exception as err:
            warn_limited("tencentvideo:detail", "腾讯视频媒体详情查询失败", err)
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
        通过腾讯视频 CID 识别媒体信息

        :param meta (Any): 已知媒体元数据
        :param mtype (MediaType): 媒体类型
        :param media_source (MediaSource): 媒体来源
        :param media_id (str): 腾讯视频 CID
        :param episode_group (str): 剧集组
        :param cache (bool): 是否使用 MoviePilot 识别缓存
        :param kwargs (Any): 兼容 MoviePilot 模块参数

        :return Any: 识别成功返回媒体信息，否则返回 None
        """
        if (
            str(media_source or "").lower()
            not in {
                "tencentvideo",
                "tencentvideodiscover",
            }
            or not media_id
        ):
            return None
        media_type = self._normalize_media_type(mtype or getattr(meta, "type", None))
        source_media = self._fetch_tencent_media(
            str(media_id)
        ) or self._get_media_identity(str(media_id))
        title = source_media.get("title") or getattr(meta, "title", None)
        year = source_media.get("year") or getattr(meta, "year", None)
        if not title:
            return None
        self._remember_media_identity(str(media_id), title, str(year) if year else None)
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
            media_source=TENCENT_VIDEO_MEDIA_SOURCE,
            media_id=media_id,
            overview=source_media.get("overview"),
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
        异步通过腾讯视频 CID 识别媒体信息

        :param meta (Any): 已知媒体元数据
        :param mtype (MediaType): 媒体类型
        :param media_source (MediaSource): 媒体来源
        :param media_id (str): 腾讯视频 CID
        :param episode_group (str): 剧集组
        :param cache (bool): 是否使用 MoviePilot 识别缓存
        :param kwargs (Any): 兼容 MoviePilot 模块参数

        :return Any: 识别成功返回媒体信息，否则返回 None
        """
        if (
            str(media_source or "").lower()
            not in {
                "tencentvideo",
                "tencentvideodiscover",
            }
            or not media_id
        ):
            return None
        media_type = self._normalize_media_type(mtype or getattr(meta, "type", None))
        source_media = await asyncio.to_thread(self._fetch_tencent_media, str(media_id))
        source_media = source_media or await self._async_get_media_identity(media_id)
        title = source_media.get("title") or getattr(meta, "title", None)
        year = source_media.get("year") or getattr(meta, "year", None)
        if not title:
            return None
        updates = {str(media_id): {"title": title, "year": str(year) if year else None}}
        await asyncio.to_thread(self.merge_identities, self._identity_cache_key, updates)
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
            media_source=TENCENT_VIDEO_MEDIA_SOURCE,
            media_id=media_id,
            overview=source_media.get("overview"),
        )

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        """
        返回插件命令列表

        :return: 命令列表
        """
        pass

    def get_api(self) -> List[Dict[str, Any]]:
        """
        返回插件 API 端点列表

        :return: API 端点列表
        """
        return [
            {
                "path": "/tencentvideo_discover",
                "endpoint": self.tencentvideo_discover,
                "methods": ["GET"],
                "summary": "腾讯视频探索数据源",
                "description": "获取腾讯视频探索数据",
                "response_model": Response[List[SchemaMediaInfo]],
            }
        ]

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        """
        拼装插件配置页面，需要返回两块数据：1、页面配置；2、数据结构
        """
        return [
            {
                "component": "VForm",
                "content": [
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "enabled",
                                            "label": "启用插件",
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ], {"enabled": False}

    def get_page(self) -> List[dict]:
        """
        返回插件静态页面列表

        :return: 静态页面列表
        """
        pass

    @staticmethod
    def _page_key(data: dict) -> str | None:
        context = data.get("next_page_context") or {}
        if not isinstance(context, dict):
            raise ValueError("腾讯视频分页信息异常")
        return next(
            (k for k in context if k.startswith("_ds_cli_") and k.endswith("_page")),
            None,
        )

    @staticmethod
    def _media_items(data: dict) -> List[Dict]:
        for group in require_items(data.get("module_list_datas")):
            for module in require_items(group.get("module_datas", [])):
                items = require_items(
                    module.get("item_data_lists", {}).get("item_datas", [])
                )
                media = [
                    item.get("item_params", {})
                    for item in items
                    if str(item.get("item_type")) == "2"
                ]
                if require_items(media):
                    return items
        return []

    @cached(region="tencentvideo_discover", ttl=1800, skip_none=True)
    def __request(self, page: int, mtype: str, **kwargs: Any) -> List[Dict]:
        """只复用相同频道、相同实际筛选串的分页键，页码仍按原接口计算。"""
        page = max(int(page), 1)
        filters = "&".join(f"{k}={v}" for k, v in kwargs.items())
        query = (CHANNEL_PARAMS[mtype]["Id"], filters)
        offset = str(page - 1)
        if page > 1:
            with self._page_lock:
                cached_key = self._page_keys.get(query)
            if cached_key and time.monotonic() < cached_key[1]:
                key = cached_key[0]
                try:
                    data = _request_page(*query, {key: offset})
                    if self._page_key(data) in (None, key):
                        return self._media_items(data)
                except ValueError:
                    # 业务拒绝或返回结构失效才尝试刷新，网络异常由外层统一处理。
                    pass
                # 避免移除并发请求刚写入的新键。
                with self._page_lock:
                    if self._page_keys.get(query) == cached_key:
                        self._page_keys.pop(query, None)

        first = _request_page(*query)
        key = self._page_key(first)
        if page == 1:
            items = self._media_items(first)
        elif key:
            items = self._media_items(_request_page(*query, {key: offset}))
        else:
            if first.get("next_page_context") or not isinstance(first.get("module_list_datas"), list):
                raise ValueError("腾讯视频分页信息异常")
            items = []
        with self._page_lock:
            self._page_keys.pop(query, None)
            if key:
                if len(self._page_keys) >= 128:
                    self._page_keys.pop(next(iter(self._page_keys)))
                self._page_keys[query] = (key, time.monotonic() + 120.0)
        return items

    def tencentvideo_discover(
        self,
        mtype: str = "tv",
        recommend_3: str = None,
        itrailer: str = None,
        exclusive: str = None,
        child_ip: str = None,
        characteristic: str = None,
        anime_status: str = None,
        recommend: str = None,
        language: str = None,
        iregion: str = None,
        iyear: str = None,
        all: str = None,
        sort: str = None,
        ipay: str = None,
        producer: str = None,
        iarea: str = None,
        pay: str = None,
        attr: str = None,
        item: str = None,
        itype: str = None,
        recommend_2: str = None,
        recommend_1: str = None,
        award: str = None,
        theater: str = None,
        gender: str = None,
        page: int = 1,
        count: int = 10,
    ) -> Response[List[SchemaMediaInfo]]:
        """
        获取腾讯视频探索数据

        :return Response: 媒体信息响应
        """

        def _extract_poster(media_info: dict) -> Optional[str]:
            poster_url = media_info.get("new_pic_vt", "")
            if not poster_url or not poster_url.startswith(("http://", "https://")):
                fallback = (media_info.get("item_params") or {}).get("pic_url") or (
                    media_info.get("item_params") or {}
                ).get("image_url")
                return (
                    fallback
                    if fallback and str(fallback).startswith(("http://", "https://"))
                    else None
                )
            cleaned = re.sub(r"/350", "", poster_url)
            return cleaned if cleaned.startswith(("http://", "https://")) else None

        def __movie_to_media(movie_info: dict) -> Optional[SchemaMediaInfo]:
            """
            电影数据转换为 schemas.MediaInfo
            """
            return build_discover_media_info(
                media_type=MediaType.MOVIE,
                media_source=TENCENT_VIDEO_MEDIA_SOURCE,
                title=movie_info.get("title"),
                year=movie_info.get("year"),
                media_id=movie_info.get("cid"),
                poster_path=_extract_poster(movie_info),
            )

        def __series_to_media(series_info: dict) -> Optional[SchemaMediaInfo]:
            """
            电视剧数据转换为 schemas.MediaInfo
            """
            return build_discover_media_info(
                media_type=MediaType.TV,
                media_source=TENCENT_VIDEO_MEDIA_SOURCE,
                title=series_info.get("title"),
                year=series_info.get("year"),
                media_id=series_info.get("cid"),
                poster_path=_extract_poster(series_info),
            )

        try:
            params = {}
            if recommend_3:
                params.update({"recommend_3": recommend_3})
            if itrailer:
                params.update({"itrailer": itrailer})
            if exclusive:
                params.update({"exclusive": exclusive})
            if child_ip:
                params.update({"child_ip": child_ip})
            if characteristic:
                params.update({"characteristic": characteristic})
            if anime_status:
                params.update({"anime_status": anime_status})
            if recommend:
                params.update({"recommend": recommend})
            if language:
                params.update({"language": language})
            if iregion:
                params.update({"iregion": iregion})
            if iyear:
                params.update({"iyear": iyear})
            if all:
                params.update({"all": all})
            if sort:
                params.update({"sort": sort})
            if ipay:
                params.update({"ipay": ipay})
            if producer:
                params.update({"producer": producer})
            if iarea:
                params.update({"iarea": iarea})
            if pay:
                params.update({"pay": pay})
            if attr:
                params.update({"attr": attr})
            if item:
                params.update({"item": item})
            if itype:
                params.update({"itype": itype})
            if recommend_2:
                params.update({"recommend_2": recommend_2})
            if recommend_1:
                params.update({"recommend_1": recommend_1})
            if award:
                params.update({"award": award})
            if theater:
                params.update({"theater": theater})
            if gender:
                params.update({"gender": gender})
            result = self.__request(page, mtype, **params)
        except Exception as err:
            warn_limited("tencentvideo:list", "获取腾讯视频探索数据失败", err)
            return Response(success=False, message="获取腾讯视频探索数据失败")
        if not result:
            return Response(success=True, data=[])
        media_items = [
            item.get("item_params", {})
            for item in result
            if str(item.get("item_type", "")) == "2"
        ]
        self._save_media_identities(media_items)
        if mtype == "movie":
            results = [
                media
                for movie_info in media_items
                if (media := __movie_to_media(movie_info)) is not None
            ]
        else:
            results = [
                media
                for series_info in media_items
                if (media := __series_to_media(series_info)) is not None
            ]
        return Response(success=True, data=results)

    @staticmethod
    def tencentvideo_filter_ui() -> List[dict]:
        """
        腾讯视频过滤参数UI配置
        """
        mtype_ui = [
            {
                "component": "VChip",
                "props": {"filter": True, "tile": True, "value": key},
                "text": value["Name"],
            }
            for key, value in CHANNEL_PARAMS.items()
        ]
        ui = [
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
            }
        ]
        for i in ensure_base_ui():
            ui.append(i)

        return ui

    def discover_source(self, event: Event):
        """
        监听识别事件，使用ChatGPT辅助识别名称
        """
        if not self._enabled:
            return
        event_data: DiscoverSourceEventData = event.event_data
        tencentvideo_source = DiscoverMediaSource(
            name="腾讯视频",
            media_source=TENCENT_VIDEO_MEDIA_SOURCE,
            mediaid_prefix="tencentvideo",
            api_path=f"plugin/{self.plugin_id}/tencentvideo_discover?apikey={settings.API_TOKEN}",
            filter_params={
                "mtype": "tv",
                "recommend_3": None,
                "itrailer": None,
                "exclusive": None,
                "child_ip": None,
                "characteristic": None,
                "anime_status": None,
                "recommend": None,
                "language": None,
                "iregion": None,
                "iyear": None,
                "all": None,
                "sort": None,
                "ipay": None,
                "producer": None,
                "iarea": None,
                "pay": None,
                "attr": None,
                "item": None,
                "itype": None,
                "recommend_2": None,
                "recommend_1": None,
                "award": None,
                "theater": None,
                "gender": None,
            },
            filter_ui=self.tencentvideo_filter_ui(),
            depends={
                "recommend_3": ["mtype"],
                "itrailer": ["mtype"],
                "exclusive": ["mtype"],
                "child_ip": ["mtype"],
                "characteristic": ["mtype"],
                "anime_status": ["mtype"],
                "recommend": ["mtype"],
                "language": ["mtype"],
                "iregion": ["mtype"],
                "iyear": ["mtype"],
                "all": ["mtype"],
                "sort": ["mtype"],
                "ipay": ["mtype"],
                "producer": ["mtype"],
                "iarea": ["mtype"],
                "pay": ["mtype"],
                "attr": ["mtype"],
                "item": ["mtype"],
                "itype": ["mtype"],
                "recommend_2": ["mtype"],
                "recommend_1": ["mtype"],
                "award": ["mtype"],
                "theater": ["mtype"],
                "gender": ["mtype"],
            },
        )
        if not event_data.extra_sources:
            event_data.extra_sources = [tencentvideo_source]
        else:
            event_data.extra_sources.append(tencentvideo_source)

    def stop_service(self):
        """
        退出插件
        """
        pass
