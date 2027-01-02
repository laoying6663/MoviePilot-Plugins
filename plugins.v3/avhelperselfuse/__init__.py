"""AV 资源助手（自用版）：JAV 榜单/演员/详情浏览 + 番号订阅、PT 选种下载、通知与缓存治理。

本插件复制自 https://github.com/ssmengyan/MoviePilot-Plugins-AV 的 plugins.v3/avhelper（v1.2.7），
修改日期：2027-01-03（显示名改为「AV 资源助手（自用版）」、调整作者署名顺序、同步索引与文档；v1.2.9 新增老师/PT时间站点适配器；v1.4.0 插件 ID 改为 AVHelperSelfUse 独立统计并迁移旧 AVHelper 配置与数据；v1.5.0 复用 MoviePilot「存储与目录」绑定下载与硬链接整理目录并注册 JavDB 媒体源；v1.6.0 下载投递支持标签（默认 AV）并注册主界面左侧导航栏入口）。
遵循 GNU GPL v3.0（见同目录 license），原作者 ssmengyan；自用版由 laoying6663 维护。

后端为 2026-10 的前端重写版。数据根、javdb 二进制路径都不写死，由 `paths.py` 按「插件配置 →
历史固定路径 → MoviePilot 插件数据目录」解析，别人装到自己机器上也能直接跑（详见仓库
README 的「安装」一节）。

界面说明：**只有 Vue 联邦界面**（`get_render_mode()` 返回 `vue`，宿主加载
`frontend/dist/assets/remoteEntry.js`）。旧的自带静态应用（`ui/` 与单文件 `webui.html`）
2026-11-01 已删除；`get_page()` 只回一句降级提示。

安全边界：只有 `/img` 匿名（仅反代白名单图床，且无写能力），其余数据接口一律 bear 鉴权。
`API_TOKEN` 不出现在任何 URL 或页面里，前端从同源 localStorage 取会话 JWT。
"""

import asyncio
import functools
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import quote

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.sdk.config import settings
from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase
from app.sdk.scheduler import add_plugin_once_job, remove_plugin_once_job

from . import (btsources, cache, emby, imgsign, imgproxy, javdbauth, javdbweb, mpdirs, mpsource, notify, paths,
               projection, ptsquare, ranking, recipevault, scoring, subtitles, librarysubs)
from .client import (JavdbClient, PreviewWebModeError, clear_auth_expired as clear_javdb_auth_expired, mask,
                     reset as reset_javdb_state)
from .notify import CHANNELS, DEFAULT_SUBCHECK_CRON, PUSH_KINDS, Notifier, parse_cron
from .ratelimit import RateLimiter
from .schedule import host_kwargs
from .scraper.organizer import Organizer
from .scraper.service import ScraperService
from .store import Store
from .tasks import DEFAULT_MEDIA_ROOTS, TaskEngine, merge_rule, wash_mode_of

PLUGIN_ID = "AVHelperSelfUse"
DEFAULT_PROXY = ""
GLOBAL_RULE_KEY = "global_rule"
THUMB_KEY = cache.THUMB_KEY

TTL_RANK = cache.TTL_RANK
TTL_DETAIL = cache.TTL_DETAIL
TTL_ACTOR = cache.TTL_ACTOR
TTL_LONG = cache.TTL_LONG
FAIL_TTL = cache.FAIL_TTL
CACHE_SIZE_TTL = cache.CACHE_SIZE_TTL

ACTOR_PAGE = 30
ACTOR_PAGE_MAX = 50
ONCE_JOB_ID = "subcheck_now"
# 洗版合并的延迟秒数：等 Emby 实时监控把新下载的文件收进库再查条目，早查只会看到一个条目
MERGE_DELAY_SECONDS = 20
JAVDB_AUTH_TTL = 60

WARM_RANK_PERIODS = cache.WARM_RANK_PERIODS
WARM_KIND = cache.WARM_KIND
WARM_MIN_INTERVAL = cache.WARM_MIN_INTERVAL
WARM_KV_KEY = cache.WARM_KV_KEY

DOWNLOAD_KEYS_TTL = projection.DOWNLOAD_KEYS_TTL
DOWNLOADING_KEYS_TTL = projection.DOWNLOADING_KEYS_TTL
FILM_VIEW_TTL = projection.FILM_VIEW_TTL
DOWNLOAD_STATES = projection.DOWNLOAD_STATES
LIBRARY_STATES = projection.LIBRARY_STATES

# Re-export pure helpers kept in cache/projection for callers & unit tests
num_key = projection.num_key
canon_of = projection.canon_of
shown_of = projection.shown_of
pick_choice = projection.pick_choice
pick_bool = projection.pick_bool
to_int = projection.to_int
version_labels = projection.version_labels
json_tags = projection.json_tags
download_state_name = projection.download_state_name
size_text = cache.size_text
is_keep_file = cache.is_keep_file
_unique_size = cache.unique_size
public_tasks = projection.public_tasks
public_task = projection.public_task
_big_cover = projection.big_cover

_NAMEMAP_TRIED = False
_NAMEMAP_LOCK = threading.Lock()


def pick_channels(value: Any) -> List[str]:
    """`notifyChannels` → 渠道中文标签清单（只留 `notify.CHANNELS` 里认得的，去重保序）。"""
    if not isinstance(value, (list, tuple, set)):
        return []
    allowed = set(notify.CHANNELS)
    out: List[str] = []
    for item in value:
        name = str(item or "").strip()
        if name in allowed and name not in out:
            out.append(name)
    return out


def pick_kinds(value: Any) -> List[str]:
    """`notifyKinds` → 推送哪几类通知（只留 `notify.PUSH_KINDS` 里认得的 + 通配 `*`）。"""
    if not isinstance(value, (list, tuple, set)):
        return []
    allowed = set(notify.PUSH_KINDS) | {notify.PUSH_ALL}
    out: List[str] = []
    for item in value:
        name = str(item or "").strip()
        if name in allowed and name not in out:
            out.append(name)
    return out


def delivery_override(payload: Any) -> Optional[Dict[str, str]]:
    """请求体里的「单次投递覆盖」（`downloader` / `savePath` / `category`）。

    三个键都不在（或全是 `None`）时返回 `None` —— 完全按已存的规则投递，行为与以前一致。
    只收字符串化后的值（`None` 表示「这次不覆盖这个键」）；去首尾空白与
    `Path` 归一统一在 `tasks.resolve_delivery()` 一处做，接口层只负责把这三个键提出来。
    """
    if not isinstance(payload, dict):
        return None
    out: Dict[str, str] = {}
    for key in ("downloader", "savePath", "category"):
        value = payload.get(key)
        if value is None:
            continue
        out[key] = str(value)
    return out or None


def pick_cron(value: Any) -> str:
    """`notifyCron` → 订阅检查的时间表（标准 5 段 cron，非法回落 `DEFAULT_SUBCHECK_CRON`）。"""
    text = str(value or "").strip()
    if not text or len(text.split()) != 5:
        return DEFAULT_SUBCHECK_CRON
    try:
        parse_cron(text)
    except ValueError:
        return DEFAULT_SUBCHECK_CRON
    return " ".join(text.split())


#: `/img` 响应统一带的头（`nosniff`）：浏览器不嗅探内容类型，免得一份被篡改/被缓存的响应被当 HTML 执行
#: （图片端点回的是任意字节，M-4 决策页的「低成本建议」之一）。
IMG_RESPONSE_HEADERS = {"X-Content-Type-Options": "nosniff"}


def _img_refusal(status: int, message: str, **headers: str) -> Response:
    """`/img` 的拒绝响应：明确的 4xx + 一行纯文本。

    `<img>` 会直接忽略正文（界面看到的是破图 / 占位），但 `curl -i` 与反代日志等一眼能看出
    是「签名不对」还是「被限流」，而不是一个白白空空的状态码。
    """
    return Response(
        content=message,
        media_type="text/plain; charset=utf-8",
        status_code=int(status),
        headers={**IMG_RESPONSE_HEADERS, **headers},
    )


def _client_ip(request: Any) -> str:
    """请求来源 IP（限流键）：**只认直连对端，不看 `X-Forwarded-For`**。

    不信 XFF 的理由：客户端能自己伪造它，一伪造就绕开每 IP 限流；而反代后面所有请求都是同一个
    代理地址 ⇒ 限流自然退化成「全站配额」，这是保守的一边（不会误伤、也不会被绕过）。
    要真按客户端分桶，得先把反代与受信代理列表一起配置进来（见 README「部署前提」）。
    """
    client = getattr(request, "client", None)
    host = str(getattr(client, "host", "") or "").strip()
    return host or "-"


def _etag_matches(request: Any, etag: str) -> bool:
    """请求的 `If-None-Match` 是否命中这个 ETag（支持 `W/` 弱校验前缀与逗号列表）。

    `/img` 是浏览器每张图都发的协商请求，比对逻辑必须宽松且**绝不抛异常**：
    拿不到请求头就当成未命中（回 200 正常给图）。
    """
    try:
        raw = str(request.headers.get("if-none-match") or "")
    except Exception:
        return False
    if not raw or not etag:
        return False
    target = etag.strip()
    for piece in raw.split(","):
        value = piece.strip()
        if value == "*":
            return True
        if value.startswith("W/"):
            value = value[2:].strip()
        if value == target:
            return True
    return False


class AVHelperSelfUse(_PluginBase):
    """AV 资源助手（自用版）：JAV 番号订阅、榜单浏览、PT 自动选种下载。"""

    PLUGIN_ID = PLUGIN_ID
    plugin_name = "AV 资源助手（自用版）"
    plugin_desc = "JAV 榜单/演员/详情浏览，番号与演员订阅，字幕搜索与补全，PT 选种下载与 Telegram 通知"
    # v3 已安装卡片以 ./plugin_icon/ 为基址。使用同源静态标志，市场封面仍由清单提供。
    plugin_icon = "../api/v1/plugin/AVHelperSelfUse/img?brand=avh2"
    _brand = """<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 36 36">
  <defs><linearGradient id="a" x1="0" y1="0" x2=".84" y2="1"><stop stop-color="#9971ff"/><stop offset="1" stop-color="#6033db"/></linearGradient></defs>
  <rect width="36" height="36" rx="10" fill="url(#a)"/>
  <g transform="translate(5 5) scale(.9285714)">
    <path d="M2 23 11 5h5L7 23Z" fill="white"/>
    <path d="m14.4 15.4 3.1-6.2L24.6 23h-6.1z" fill="#e2d6ff"/>
    <path d="m10 23 3.3-6.1 3.1 6.1Z" fill="#baa1ff"/>
  </g>
</svg>""".encode("utf-8")
    plugin_version = "1.6.0"
    plugin_label = "发现"
    plugin_author = "laoying6663, ssmengyan"
    plugin_config_prefix = "avhelperselfuse_"
    plugin_order = 100
    auth_level = 1

    _enabled = False
    _proxy = DEFAULT_PROXY
    _subtitle_config = subtitles.settings({})
    _subtitle_auto = True
    _subtitle_roots = ()
    _subtitle_batch = None
    _preview_url = cache.PREVIEW_URL
    _preview_lock = threading.Lock()
    _preview_until: Dict[str, float] = {}
    _preview_slots = threading.BoundedSemaphore(3)
    _subtitle_batch_lock = threading.Lock()
    _javdb_bin = ""
    _data_root = ""
    #: `data_root` 配置被拒收时的原因（空串 = 配置可用）；`init_plugin()` 写日志 + 发通知
    _data_root_warning = ""
    _cache_max_gb = paths.DEFAULT_CACHE_MAX_GB
    #: 图片代理的每 IP 限速（次/秒）与全局回源并发上限；`None` = 用默认值（`imgproxy` 里夹取）
    _img_rate_limit: Optional[float] = None
    _img_concurrency: Optional[int] = None
    #: `/img` 准入闸门（懒建；`init_plugin()` 按配置重建）
    _img_gate_obj: Optional[imgproxy.ImageGate] = None
    #: 上次「签名无效」日志的时刻（monotonic，日志节流用）
    _img_sign_warned = 0.0
    _client: Optional[JavdbClient] = None
    _store: Optional[Store] = None
    _limiter: Optional[RateLimiter] = None
    _notifier: Optional[Notifier] = None
    _engine: Optional[TaskEngine] = None
    _scrape_service: Optional[ScraperService] = None
    _organizer: Optional[Organizer] = None
    _emby_host = ""
    _emby_apikey = ""
    #: 媒体服务器协议：`auto` / `emby` / `jellyfin`（`auto` = 存量行为：先按 Emby 说，探测失败再换）
    _media_server_type = "auto"
    #: 自定义媒体库筛选（空串 = 按库名/路径自动认库；非空 = 只要命中的库）
    _media_library_filter = ""
    _emby_lib: Optional[emby.EmbyLibrary] = None
    _emby_sig: Optional[Tuple[str, str, str, str]] = None
    _emby_client: Optional[Any] = None
    _emby_client_sig: Optional[Tuple[str, str, str]] = None
    _cache_size_cache: Tuple[float, int] = (0.0, 0)
    _download_keys: Tuple[float, Set[str]] = (0.0, set())
    _downloading_keys_cache: Tuple[float, Set[str]] = (0.0, set())
    _batch_index_cache: Tuple[float, Dict[str, Any]] = (0.0, {})
    _detail_summary_cache: Optional[projection.BoundedTTLCache] = None
    _javdb_auth_cache: Tuple[float, Dict[str, Any]] = (0.0, {})
    #: 上一次「取验证码」用的 host：验证码 key 是那边发的，登录必须回到同一个 host
    _javdb_captcha_host = ""
    _ranks: Optional[ranking.RankWarmer] = None
    _warm_thread: Optional[threading.Thread] = None
    _warm_stop: Optional[threading.Event] = None
    #: 老台账 → 影片记忆的回填是否已在本进程跑过（`seed_memory()`，每个进程只做一次）
    _memory_seeded = False

    # ---------- 生命周期 ----------

    def _migrate_legacy_state(
        self, config: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """从旧插件 ID AVHelper 迁移配置与默认数据目录，不覆盖新 ID 已有配置或数据。"""
        current = config if isinstance(config, dict) else {}
        if not current:
            try:
                legacy_config = self.get_config("AVHelper")
            except Exception as error:
                logger.warning(f"AVHelperSelfUse 读取旧插件配置失败：{type(error).__name__}")
                legacy_config = None
            if isinstance(legacy_config, dict) and legacy_config:
                try:
                    self.update_config(legacy_config)
                    logger.info("AVHelperSelfUse 已迁移旧插件 AVHelper 的配置")
                except Exception as error:
                    logger.warning(f"AVHelperSelfUse 保存迁移配置失败：{type(error).__name__}")
                current = legacy_config
        if not current.get("data_root"):
            try:
                new_root = self.get_data_path()
                legacy_root = new_root.parent / "AVHelper"
                if (
                    legacy_root.is_dir()
                    and not any(new_root.iterdir())
                    and (legacy_root / "meta").is_dir()
                ):
                    self._copy_legacy_data(legacy_root, new_root)
            except Exception as error:
                logger.warning(f"AVHelperSelfUse 迁移旧插件数据失败：{type(error).__name__}")
        return current or None

    @staticmethod
    def _copy_legacy_data(source_root: Path, target_root: Path) -> None:
        """复制旧插件的数据目录（跳过图片缓存，SQLite 使用备份接口保证一致性）。"""
        for name in ("meta", "bin", "sessions", "resources"):
            source = source_root / name
            if not source.exists():
                continue
            target = target_root / name
            if source.is_dir() and name == "meta":
                target.mkdir(parents=True, exist_ok=True)
                for item in source.iterdir():
                    if item.name.startswith("avhelper.db"):
                        continue
                    if item.is_dir():
                        shutil.copytree(item, target / item.name, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, target / item.name)
                db = source / "avhelper.db"
                if db.is_file():
                    src = sqlite3.connect(str(db))
                    dst = sqlite3.connect(str(target / db.name))
                    try:
                        src.backup(dst)
                    finally:
                        dst.close()
                        src.close()
            elif source.is_dir():
                shutil.copytree(source, target, dirs_exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        logger.info(f"AVHelperSelfUse 已迁移旧插件数据目录：{source_root} -> {target_root}")

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        """读取配置并装配存储、限流、通知与任务引擎；允许重复调用。"""
        self.stop_service()
        self._enabled = False
        self._emby_host = ""
        self._emby_apikey = ""
        self._media_server_type = "auto"
        self._media_library_filter = ""
        self._data_root = ""
        self._data_root_warning = ""
        self._cache_max_gb = paths.DEFAULT_CACHE_MAX_GB
        self._img_rate_limit = None
        self._img_concurrency = None
        config = self._migrate_legacy_state(config)
        self._subtitle_config = subtitles.settings(config or {})
        self._subtitle_auto = pick_bool((config or {}).get("subtitle_auto"), True)
        self._subtitle_roots = librarysubs.configured_roots((config or {}).get("subtitle_roots"))
        if config:
            self._enabled = bool(config.get("enabled"))
            self._proxy = str(config.get("proxy") or "")
            self._javdb_bin = str(config.get("javdb_bin") or "").strip()
            self._data_root = str(config.get("data_root") or "").strip()
            self._emby_host = str(config.get("emby_host") or "").strip()
            self._emby_apikey = str(config.get("emby_apikey") or "").strip()
            self._media_server_type = emby.normalize_server_type(config.get("media_server_type"))
            self._media_library_filter = str(config.get("media_library_filter") or "").strip()
            self._cache_max_gb = paths.cache_limit_gb(config.get("cache_max_gb"))
            # `/img` 的两道闸（M-4 方案 c）：每 IP 速率与全局回源并发；归一/夹取在 `imgproxy` 里
            self._img_rate_limit = imgproxy.rate_of(config.get("img_rate_limit"))
            self._img_concurrency = imgproxy.concurrency_of(config.get("img_concurrency"))
            self._img_gate_obj = imgproxy.ImageGate(
                rate=self._img_rate_limit, concurrency=self._img_concurrency,
            )
        else:
            self._img_gate_obj = imgproxy.ImageGate()
        # 安全批次一 M-7：`data_root` 不再原样接受 —— 危险目录（`/config`、`/app`…）与被拒时
        # 静默回落都收在 `paths.root_issue()` / `paths.configure()` 一处，返回的原因要告警。
        self._data_root_warning = paths.configure(
            data_root=self._data_root,
            javdb_bin=self._javdb_bin,
            fallback_root=self.get_data_path(),
            protect=DEFAULT_MEDIA_ROOTS,
        )
        recipevault.reset()
        imgsign.reset()

        self._store = Store()
        self._store.init()
        self._limiter = RateLimiter(self._store)
        self._notifier = Notifier(self, self._store)
        self._engine = TaskEngine(self, self._store, self._limiter, self._notifier)
        self._scrape_service = None
        self._organizer = None
        self._recover_stale_submitting()
        if self._enabled:
            try:
                self.organizer().recover_stale(force=True)
            except Exception as error:
                logger.warning(f"AVHelper 恢复整理队列中断任务失败（下次任务会再试）：{type(error).__name__}")

        self._emby_lib = None
        self._emby_sig = None
        self._emby_client = None
        self._emby_client_sig = None
        self._javdb_auth_cache = (0.0, {})
        self._javdb_captcha_host = ""
        self.film_cache_forget()
        self._client = JavdbClient(bin_path=self._javdb_bin or None, proxy=self._proxy)
        reset_javdb_state()
        logger.info(
            f"AVHelper 启动：数据根 {paths.data_root()}；javdb {paths.javdb_bin()}"
            f"（{'可执行' if paths.javdb_ready() else '不存在'}）；"
            f"代理 {mask(self._proxy) if self._proxy else '未配置（直连）'}"
        )
        self.drop_fail_cache()
        if self._data_root_warning:
            # 只写日志不够：用户看不到容器日志。设置台「通知」抽屉里的这条记录就是告警落点。
            try:
                self._notifier.info("数据目录配置被拒绝", self._data_root_warning)
            except Exception as error:
                logger.warning(f"AVHelper 数据目录告警推送失败：{error}")
        try:
            self.namemap_module()
        except Exception as error:
            logger.warning(f"AVHelper 映射表预热失败（端点首次访问会再试一次）：{error}")
        self.start_javdb_bootstrap()
        self.start_warm_up()
        if self._enabled:
            self._ranks = ranking.RankWarmer(self)
            self._ranks.start()

    #: 认领下载后多久还算「正在提交」（秒）
    SUBMITTING_STALE_SECONDS = 600

    def _recover_stale_submitting(self) -> int:
        """把卡在 `submitting` 超过 10 分钟的任务放回待确认，并提醒用户去下载器核对。"""
        stamp = time.strftime(
            "%Y-%m-%d %H:%M:%S",
            time.localtime(time.time() - self.SUBMITTING_STALE_SECONDS),
        )
        try:
            rows = self.store.task_recover_submitting(before=stamp)
        except Exception as error:
            logger.warning(f"AVHelper 恢复提交中断的任务失败（下轮启动会再试）：{error}")
            return 0
        for row in rows:
            number = str(row.get("number") or row.get("id") or "")
            logger.warning(f"AVHelper 提交中断：{number} 卡在 submitting，已放回待确认")
            try:
                self._notifier.info(
                    "下载提交中断",
                    f"{number}：上次提交下载没写下结果。请到下载器里核对有没有这个种子 —— "
                    f"没下成的话，到「任务」页再点一次下载即可。",
                )
            except Exception as error:
                logger.warning(f"AVHelper 提交中断的通知发送失败：{error}")
        return len(rows)

    def drop_fail_cache(self) -> int:
        """删掉所有 `fail:` 负缓存，返回清掉的条数。"""
        return cache.drop_fail_cache(self)

    def get_state(self) -> bool:
        """获取插件启用状态。"""
        return self._enabled

    def stop_service(self) -> None:
        """释放后台资源：取消挂起的立即检查任务、让启动预热收手。"""
        if self._subtitle_batch is not None:
            self._subtitle_batch.cancel()
        if self._ranks is not None:
            self._ranks.close()
            self._ranks = None
        if self._warm_stop is not None:
            self._warm_stop.set()
        self._warm_thread = None
        try:
            remove_plugin_once_job(self.__class__.__name__, ONCE_JOB_ID)
            remove_plugin_once_job(self.__class__.__name__, "subtitle_fill")
        except Exception:
            pass

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        """本插件不注册远程命令。"""
        return []

    # ---------- 宿主扩展点 ----------

    def get_service(self) -> List[Dict[str, Any]]:
        """注册定时服务：订阅检查、队列同步与缓存清理。"""
        return [
            {
                "id": "subcheck",
                "name": "AV 订阅检查",
                "trigger": "cron",
                "kwargs": host_kwargs(pick_cron(self.notify_conf().get("notifyCron"))),
                "func": self.job_subcheck,
            },
            {
                # 影片记忆 §3.2：没开下载页也要把下完的条目落账（cron 字段必须是**字符串**）
                "id": "queue_sync",
                "name": "AV 下载队列同步",
                "trigger": "cron",
                "kwargs": {"minute": "*/10"},
                "func": self.job_queue_sync,
            },
            {
                "id": "cacheclean",
                "name": "AV 缓存清理",
                "trigger": "cron",
                "kwargs": {"hour": 4, "minute": 0},
                "func": self.job_cacheclean,
            },
            {
                "id": "organize_worker",
                "name": "AV 本地整理队列",
                "trigger": "cron",
                "kwargs": host_kwargs("*/10 * * * *"),
                "func": self.job_organize,
            },
        ]

    def get_media_source(self) -> Optional[List[Dict[str, Any]]]:
        """注册插件提供的 JAVDB 媒体数据源。"""
        return [{"name": "JAVDB", "media_source": mpsource.SOURCE_ID, "media_types": ["电影"]}]

    def get_module(self) -> Optional[Dict[str, Any]]:
        """注册 MP 媒体模块钩子：只处理 javdb 来源，其它来源一律透传不劫持。"""
        return {
            "recognize_media": self._recognize_sync,
            "async_recognize_media": self._recognize_media,
            "search_medias": self._search_medias_sync,
            "async_search_medias": self._search_medias,
            "metadata_nfo": self._metadata_nfo,
            "metadata_img": self._metadata_img,
        }

    @staticmethod
    def _host_setting(name: str) -> str:
        """读取宿主运行时配置（识别/搜索来源与插件优先开关）；不可用时返回空串。"""
        try:
            return str(getattr(settings, name, "") or "")
        except Exception:
            return ""

    def _media_source_enabled(self, media_source: Any, attr: str) -> bool:
        """请求级来源优先；未指定时看宿主配置是否包含 javdb。"""
        try:
            return mpsource.source_selected(media_source, self._host_setting(attr))
        except Exception:
            return False

    def _mp_image_absolute(self, path: Any) -> str:
        """把插件内相对图片地址转成宿主可回源下载的绝对地址。"""
        url = str(path or "").strip()
        if not url:
            return ""
        if url.startswith("http://") or url.startswith("https://"):
            return url
        try:
            domain = settings.MP_DOMAIN(url)
            if domain:
                return str(domain)
        except Exception:
            pass
        try:
            port = getattr(settings, "NGINX_PORT", None) or getattr(settings, "PORT", None) or 3000
            return f"http://127.0.0.1:{int(port)}{url if url.startswith('/') else '/' + url}"
        except Exception:
            return url

    def _mp_proxy_image(self, raw_url: Any) -> str:
        """MediaInfo 里的封面/头像走插件图片代理（浏览器同源相对地址）。"""
        text = str(raw_url or "").strip()
        if not text:
            return ""
        return self.image_url(text)

    def _media_type_movie(self) -> Any:
        try:
            from app.schemas.types import MediaType
            return MediaType.MOVIE
        except Exception:
            return None

    def _media_source_javdb(self) -> Any:
        try:
            from app.schemas.types import MediaSource
            return MediaSource(mpsource.SOURCE_ID)
        except Exception:
            return mpsource.SOURCE_ID

    def _recognize_sync(
        self,
        meta: Any = None,
        mtype: Any = None,
        media_source: Any = None,
        media_id: Any = None,
        episode_group: Any = None,
        cache: bool = True,
        **kwargs: Any,
    ) -> Any:
        """JavDB 识别：只在来源选中 javdb 时响应，其它来源返回 None 交给宿主内置源。"""
        if not self._media_source_enabled(media_source, "RECOGNIZE_SOURCE"):
            return None
        requested = str(media_id or "").strip()
        number = mpsource.number_from_text(requested) or mpsource.number_from_text(mpsource.meta_keyword(meta))
        lookup = number or requested
        if not lookup:
            return None
        detail = self._cached(f"detail:{lookup}", TTL_DETAIL, lambda: self.cli().detail(lookup))
        if not detail:
            return None
        try:
            from app.sdk.media import MediaInfo

            info = mpsource.build_mediainfo(
                detail,
                media_id=requested or number,
                info_factory=MediaInfo,
                movie_type=mtype if mtype is not None else self._media_type_movie(),
                proxy_url=self._mp_proxy_image,
                source=self._media_source_javdb(),
            )
            if info is None:
                return None
            try:
                self.remember_actor(
                    [str(getattr(info, "media_id", "") or lookup)],
                    (getattr(info, "actors", None) or [{}])[0].get("name") or "",
                )
            except Exception:
                pass
            return info
        except Exception as error:
            logger.error(f"AVHelper 识别 {lookup} 失败：{type(error).__name__}")
            return None

    async def _recognize_media(
        self,
        meta: Any = None,
        mtype: Any = None,
        media_source: Any = None,
        media_id: Any = None,
        episode_group: Any = None,
        cache: bool = True,
        **kwargs: Any,
    ) -> Any:
        """异步识别钩子：转发到同步实现，避免在事件循环里阻塞 CLI。"""
        return await asyncio.to_thread(
            self._recognize_sync, meta=meta, mtype=mtype, media_source=media_source,
            media_id=media_id, episode_group=episode_group, cache=cache, **kwargs,
        )

    def _search_medias_sync(self, meta: Any = None, media_source: Any = None, **kwargs: Any) -> List[Any]:
        """JavDB 搜索：仅当来源选中 javdb 时返回候选，否则返回空表不污染内置搜索。"""
        if not self._media_source_enabled(media_source, "SEARCH_SOURCE"):
            return []
        keyword = mpsource.number_from_text(mpsource.meta_keyword(meta)) or mpsource.meta_keyword(meta)
        keyword = str(keyword or "").strip()
        if not keyword:
            return []
        payload = self._cached(f"search:{keyword}", TTL_DETAIL, lambda: self.cli().search(keyword))
        if not payload:
            return []
        try:
            from app.sdk.media import MediaInfo

            return mpsource.search_results(
                payload, info_factory=MediaInfo, movie_type=self._media_type_movie(),
                proxy_url=self._mp_proxy_image, limit=20,
            )
        except Exception as error:
            logger.warning(f"AVHelper 搜索 {keyword} 结果映射失败：{type(error).__name__}")
            return []

    async def _search_medias(self, meta: Any = None, media_source: Any = None, **kwargs: Any) -> List[Any]:
        return await asyncio.to_thread(self._search_medias_sync, meta=meta, media_source=media_source, **kwargs)

    def _metadata_nfo(self, meta: Any = None, mediainfo: Any = None,
                      season: Any = None, episode: Any = None, **kwargs: Any) -> Optional[str]:
        """宿主刮削 NFO 钩子：只给 javdb 来源生成 NFO，其它来源返回 None。"""
        try:
            return mpsource.nfo_text(mediainfo, season=season, episode=episode)
        except Exception as error:
            logger.warning(f"AVHelper 生成 NFO 失败：{type(error).__name__}")
            return None

    def _metadata_img(self, mediainfo: Any = None, season: Any = None, episode: Any = None,
                      **kwargs: Any) -> Optional[Dict[str, str]]:
        """宿主刮削图片钩子：返回 poster.jpg / fanart.jpg 的绝对代理地址。"""
        if mpsource.source_value(getattr(mediainfo, "media_source", None)) != mpsource.SOURCE_ID:
            return None
        try:
            images = mpsource.image_map_from_info(mediainfo, url_builder=self._mp_image_absolute)
            if images:
                return images
            media_id = str(getattr(mediainfo, "media_id", "") or "").strip()
            if not media_id:
                return None
            detail = self._cached(f"detail:{media_id}", TTL_DETAIL, lambda: self.cli().detail(media_id))
            if not detail:
                return None
            return mpsource.image_map(
                detail,
                url_builder=lambda raw: self._mp_image_absolute(self._mp_proxy_image(raw)),
            )
        except Exception as error:
            logger.warning(f"AVHelper 获取图片失败：{type(error).__name__}")
            return None

    # ---------- 配置与页面 ----------

    def get_form(self) -> Tuple[Optional[List[dict]], Dict[str, Any]]:
        """配置页：启用开关、javdb 代理、javdb 二进制路径、数据根、缓存上限与 Emby 覆盖项。"""
        form = [
            {
                "component": "VForm",
                "content": [
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {"model": "enabled", "label": "启用插件"},
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "proxy",
                                            "label": "代理地址（可留空）",
                                            "placeholder": "http://host:port，留空 = 直连",
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "javdb_bin",
                                            "label": "javdb 路径（可留空）",
                                            "placeholder": "留空 = 自动下载 / 自动查找",
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "data_root",
                                            "label": "数据目录（可留空）",
                                            "placeholder": "留空 = MP 插件数据目录（/config/plugins/AVHelperSelfUse）",
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "emby_host",
                                            "label": "媒体服务器地址（可留空）",
                                            "placeholder": "留空则用 MoviePilot 已配置的媒体服务器",
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "emby_apikey",
                                            "label": "媒体服务器 API 密钥（可留空）",
                                            "placeholder": "留空则用 MoviePilot 已配置的媒体服务器",
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VSelect",
                                        "props": {
                                            "model": "media_server_type",
                                            "label": "媒体服务器类型",
                                            "items": [
                                                {"title": "自动识别（复用 MoviePilot）",
                                                 "value": "auto"},
                                                {"title": "Emby", "value": "emby"},
                                                {"title": "Jellyfin", "value": "jellyfin"},
                                            ],
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "media_library_filter",
                                            "label": "目标媒体库筛选（可留空）",
                                            "placeholder": "库名 / 库 ID / 路径前缀，逗号分隔；留空自动识别专用库",
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "cache_max_gb",
                                            "label": "缓存上限 GB（默认 1）",
                                            "placeholder": "留空 = 1G；实测长期占用 < 0.3G",
                                            "type": "number",
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VAlert",
                                        "props": {
                                            "type": "info",
                                            "variant": "tonal",
                                            "density": "compact",
                                            "class": "mt-1",
                                        },
                                        "text": (
                                            "图片与番号元数据的缓存总量上限：超过就按最旧淘汰"
                                            "（每天 4 点跑一次，也可随时在设置台点「清理缓存」）。"
                                            "默认 1G 够用；填 0.1 以下会按 0.1 处理。"
                                        ),
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "img_rate_limit",
                                            "label": "图片代理每 IP 限速（次/秒，默认 20）",
                                            "placeholder": "留空 = 20；突发额度 = 速率 × 6 秒",
                                            "type": "number",
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "img_concurrency",
                                            "label": "图片代理同时回源上限（默认 8）",
                                            "placeholder": "留空 = 8；超限回 429，不排队",
                                            "type": "number",
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VAlert",
                        "props": {"type": "info", "variant": "tonal", "class": "mt-2"},
                        "text": (
                            "图片代理 `/img` 是匿名端点，但它仍是公开可访问的：每 IP 一个令牌桶"
                            "（默认 20 次/秒、突发 = 速率 × 6 秒 = 120 张，够库页一次铺满一屏），"
                            "另加全局同时回源上限（默认 8，超限直接 429）。放在反代后面时，所有"
                            "请求都来自同一个代理地址 ⇒ 这两个值实际就是全站配额。"
                        ),
                    },
                    {
                        "component": "VAlert",
                        "props": {"type": "info", "variant": "tonal", "class": "mt-2"},
                        "text": "完整界面在插件详情页内（内嵌应用）：榜单、演员、订阅、任务、通知与站点检索都在里面。",
                    },
                    {
                        "component": "VAlert",
                        "props": {"type": "info", "variant": "tonal", "class": "mt-2"},
                        "text": (
                            "刮削整理核心（v1.3）以 API 驱动：/scrape/settings、/scrape/meta、/scrape/status、"
                            "/scrape/source/test、/scrape/write 与 /organize/settings、/organize/status、/organize/scan、"
                            "/organize/enqueue、/organize/run、/organize/cancel、/organize/retry；"
                            "设置保存在插件数据库，不修改现有代理配置；设置页与状态页待前端构建环境就绪后再接入。"
                        ),
                    },
                    {
                        "component": "VAlert",
                        "props": {"type": "info", "variant": "tonal", "class": "mt-2"},
                        "text": (
                            "javdb 是发现层依赖（javdb-cli 单文件二进制）。留空时插件会在后台自动下载一份"
                            "到数据目录；网络不通就手工放一份并在上面填路径。"
                        ),
                    },
                    {
                        "component": "VAlert",
                        "props": {"type": "info", "variant": "tonal", "class": "mt-2"},
                        "text": (
                            "媒体服务器（Emby / Jellyfin）用于给界面里的番号打「已入库」标记。"
                            "两栏都留空时自动复用 MoviePilot「设置 → 媒体服务器」里已启用的一台；"
                            "「目标媒体库筛选」留空时按库名/路径自动认专用库。"
                        ),
                    },
                ],
            }
        ]
        return form, {
            "enabled": self._enabled,
            "proxy": self._proxy,
            "subtitle_sites": self._subtitle_config["sites"],
            "subtitle_mp_sites": self._subtitle_config["moviePilotSites"],
            "subtitle_external_sources": self._subtitle_config["externalSources"],
            "subtitle_languages": self._subtitle_config["languages"],
            "subtitle_auto": self._subtitle_auto,
            "subtitle_roots": list(self._subtitle_roots),
            "javdb_bin": self._javdb_bin,
            "data_root": self._data_root,
            "emby_host": self._emby_host,
            "emby_apikey": self._emby_apikey,
            "media_server_type": self._media_server_type,
            "media_library_filter": self._media_library_filter,
            "cache_max_gb": self._cache_max_gb,
            "img_rate_limit": imgproxy.rate_of(self._img_rate_limit),
            "img_concurrency": imgproxy.concurrency_of(self._img_concurrency),
        }

    def get_page(self) -> Optional[List[dict]]:
        """详情页降级提示（界面由 Vue 联邦组件渲染）。"""
        if not self._enabled:
            return [
                {
                    "component": "VAlert",
                    "props": {"type": "warning", "variant": "tonal", "class": "ma-2"},
                    "text": "插件尚未启用：请先在插件设置中开启。",
                }
            ]
        return [
            {
                "component": "VAlert",
                "props": {"type": "info", "variant": "tonal", "class": "ma-2"},
                "text": (
                    "界面由 Vue 联邦组件提供（需要 MoviePilot ≥ 3.1.0）。看到这条说明宿主没有"
                    "加载到 remoteEntry.js：请先在插件页点「重载」，仍不行就确认 "
                    "frontend/dist/assets/remoteEntry.js 已随插件同步。"
                ),
            }
        ]

    def get_render_mode(self) -> Tuple[str, Optional[str]]:
        """使用 Vue 联邦模式。"""
        return "vue", "frontend/dist/assets"

    def get_sidebar_nav(self) -> List[Dict[str, Any]]:
        """声明主界面左侧导航栏「发现」分组入口（与联合搜索同组）。

        官方依据：MoviePilot-Plugins docs/faq/17-register-plugin-sidebar-nav.md。
        宿主通过 GET /api/v1/plugin/sidebar_nav 聚合已启用 Vue 插件的入口，点击后
        跳转 `#/plugin-app/AVHelperSelfUse/main` 并加载前端联邦暴露的 `./AppPage`
        （本插件只声明入口与组件，不修改宿主代码）。

        :return: 侧栏入口列表（nav_key / title / icon / section / permission / order）
        """
        return [
            {
                "nav_key": "main",
                "title": "AV 资源助手",
                "icon": "mdi-movie-open",
                "section": "discovery",
                "permission": "discovery",
                "order": 31,
            }
        ]

    # ---------- API 注册 ----------

    def get_api(self) -> List[Dict[str, Any]]:
        """返回插件 API 列表：只有 `/img` 匿名，其余一律 bear 鉴权。

        `/img` 虽然匿名，但两条分支都有门：`?url=` 只取白名单公图 + 每 IP 限流 + 全局回源并发
        上限（`imgproxy.ImageGate`），`?emby=` 的 URL 还带短期签名（`imgsign.py`）—— 这条分支能
        取到媒体服务器里**任意条目**的原图，不能只靠 id 猜不出来。

        **返回体统一出口**（安全批次一 H-1）：注册时给每条端点的 endpoint 包一层
        `_public_response()`，返回体里任何 `task` / `tasks` 都先过 `projection.public_tasks()`。
        换票配方（`_enclosure`）只该留在服务端；新增端点自动覆盖，不必再记一次。
        """
        return [
            {**api, "endpoint": self._public_response(api.get("endpoint"))}
            for api in self._routes()
        ]

    @staticmethod
    def _public_response(endpoint: Any) -> Any:
        """把端点包成「返回体剥掉服务端字段」的版本（幂等，已包过就原样返回）。

        `functools.wraps` 不只为了名字：FastAPI 用 `inspect.signature(endpoint)` 定参数表，
        它认 `__wrapped__`，所以包一层不会把 `request: Request` 变成查询参数；同步端点包同步、
        异步端点包异步，`/img` 这类直接返回 `Response` 的端点由 `sanitize_payload()` 透传。
        """
        if not callable(endpoint):
            return endpoint
        if getattr(endpoint, "__avh_public__", False):
            return endpoint
        sanitize = projection.sanitize_payload
        if asyncio.iscoroutinefunction(endpoint):
            @functools.wraps(endpoint)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                return sanitize(await endpoint(*args, **kwargs))

            wrapper: Any = async_wrapper
        else:
            @functools.wraps(endpoint)
            def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
                return sanitize(endpoint(*args, **kwargs))

            wrapper = sync_wrapper
        wrapper.__avh_public__ = True
        return wrapper

    def _routes(self) -> List[Dict[str, Any]]:
        """端点定义清单（`get_api()` 会再给每条包上统一响应出口）。"""
        return [
            {
                "path": "/img",
                "endpoint": self.api_img,
                "methods": ["GET"],
                "allow_anonymous": True,
                "summary": "图片代理(XOR解包)",
                "description": (
                    "白名单图床匿名开放（带每 IP 限速）；媒体服务器原图 `?emby=` 需短期签名"
                ),
            },
            {
                "path": "/bootstrap",
                "endpoint": self.api_bootstrap,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "首屏状态聚合",
            },
            {
                "path": "/rankings",
                "endpoint": self.api_rankings,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "榜单",
                "description": "日/周/月 × 有码/无码/FC2。fresh=1 跳过榜单缓存。",
            },
            {
                "path": "/actors",
                "endpoint": self.api_actors,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "演员榜",
            },
            {
                "path": "/actor",
                "endpoint": self.api_actor,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "演员档案+作品史",
            },
            {
                "path": "/search",
                "endpoint": self.api_search,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "番号/演员搜索",
            },
            {
                "path": "/detail",
                "endpoint": self.api_detail,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "影片详情",
            },
            {
                "path": "/detail/trailer",
                "endpoint": self.api_trailer,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "实时获取预告片地址",
            },
            {
                "path": "/longimage",
                "endpoint": self.api_longimage,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "长缩略图 URL",
            },
            {
                "path": "/favs",
                "endpoint": self.api_favs,
                "methods": ["GET", "POST", "DELETE"],
                "auth": "bear",
                "summary": "收藏演员",
            },
            {
                "path": "/aliases",
                "endpoint": self.api_aliases,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "演员自定义备注",
                "description": "GET 列出全部非空备注；POST {name,alias} 写入，alias 空串 = 清除",
            },
            {
                "path": "/subs",
                "endpoint": self.api_subs,
                "methods": ["GET", "POST", "DELETE"],
                "auth": "bear",
                "summary": "订阅管理",
            },
            {
                "path": "/rule",
                "endpoint": self.api_rule,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "全局默认规则",
            },
            {
                "path": "/storage",
                "endpoint": self.api_storage,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "MP 目录与 AV 存储绑定",
                "description": (
                    "GET 读取 MP「存储与目录」清单、当前绑定推导与整理设置；"
                    "POST 保存目录选择、AV 子目录、高级路径覆盖与整理开关（只读宿主目录，不改 MP 配置）。"
                ),
            },
            {
                "path": "/tasks",
                "endpoint": self.api_tasks,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "任务与下载队列",
            },
            {
                "path": "/scrape/settings",
                "endpoint": self.api_scrape_settings,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "刮削核心设置",
                "description": "GET 读取；POST 合并并保存刮削来源顺序、缓存/超时/限流/冷却与落盘目录。",
            },
            {
                "path": "/scrape/meta",
                "endpoint": self.api_scrape_meta,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "多源刮削番号元数据",
                "description": "GET ?number=&fresh=1 或 POST {number,fresh}；返回字段级合并结果、各源状态与降级缓存标记。",
            },
            {
                "path": "/scrape/status",
                "endpoint": self.api_scrape_status,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "刮削核心状态与源健康统计",
            },
            {
                "path": "/scrape/source/test",
                "endpoint": self.api_scrape_source_test,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "单源低频连通性探测",
                "description": "POST {source, number?}：只对指定来源做一次真实请求，受冷却与限流约束。",
            },
            {
                "path": "/scrape/write",
                "endpoint": self.api_scrape_write,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "刮削并落盘元数据",
                "description": (
                    "POST {number, fresh?, options?}：先按 /scrape/meta 聚合，再写到刮削设置 output_dir/<番号>/；"
                    "输出 NFO、2:3 封面（可选中字角标）与 extrafanart 剧照。"
                ),
            },
            {
                "path": "/organize/settings",
                "endpoint": self.api_organize_settings,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "本地整理设置",
                "description": "GET 读取；POST 合并保存收件/隔离/整理库目录、命名模板、分流规则、硬链接/复制/移动与完成判定参数。",
            },
            {
                "path": "/organize/status",
                "endpoint": self.api_organize_status,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "本地整理队列状态",
            },
            {
                "path": "/organize/scan",
                "endpoint": self.api_organize_scan,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "扫描收件目录并可选入队",
                "description": "POST {enqueue?}：按未完成隔离与两次稳定性观察筛选；默认把已稳定视频入队。",
            },
            {
                "path": "/organize/enqueue",
                "endpoint": self.api_organize_enqueue,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "手工入队收件目录内的视频",
                "description": "POST {path, number?}：path 必须位于已配置的 incoming_dirs 且不在 incomplete_dirs。",
            },
            {
                "path": "/organize/run",
                "endpoint": self.api_organize_run,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "立即处理整理队列",
                "description": "POST {limit?}：按队列顺序处理到期任务（与定时 worker 互斥）。",
            },
            {
                "path": "/organize/cancel",
                "endpoint": self.api_organize_cancel,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "取消整理任务",
                "description": "POST {id}",
            },
            {
                "path": "/organize/retry",
                "endpoint": self.api_organize_retry,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "重试失败/跳过/取消的整理任务",
                "description": "POST {id}",
            },
            {
                "path": "/subtitles/options",
                "endpoint": self.api_subtitles_options,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "字幕搜索站点及语言选项",
            },
            {
                "path": "/subtitles/search",
                "endpoint": self.api_subtitles_search,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "按番号或关键词搜索字幕",
            },
            {
                "path": "/subtitles/validate-source",
                "endpoint": self.api_subtitles_validate_source,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "校验自定义字幕源搜索地址",
            },
            {
                "path": "/subtitles/continue",
                "endpoint": self.api_subtitles_continue,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "继续检查字幕搜索结果",
            },
            {
                "path": "/library/subtitles/roots",
                "endpoint": self.api_subtitle_roots,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "检查已保存的补字幕目录",
            },
            {
                "path": "/library/subtitles/batch",
                "endpoint": self.api_subtitle_batch,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "启动或停止批量补字幕",
            },
            {
                "path": "/library/subtitles/progress",
                "endpoint": self.api_subtitle_progress,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "查看批量补字幕进度",
            },
            {
                "path": "/library/subtitles",
                "endpoint": self.api_library_subtitles,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "搜索并保存指定影片版本的外挂字幕",
            },
            {
                "path": "/subtitles/download",
                "endpoint": self.api_subtitles_download,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "下载字幕文件",
            },
            {
                "path": "/tasks/search",
                "endpoint": self.api_task_search,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "搜种并打分",
            },
            {
                "path": "/tasks/acquire",
                "endpoint": self.api_task_acquire,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "下载该影片(按规则自动下载或转待确认)",
            },
            {
                "path": "/tasks/download",
                "endpoint": self.api_task_download,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "提交下载",
            },
            {
                "path": "/tasks/cancel",
                "endpoint": self.api_task_cancel,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "取消任务／不要了",
            },
            {
                "path": "/queue/cancel",
                "endpoint": self.api_queue_cancel,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "取消下载(删种子含文件, 条目留在原位)",
            },
            {
                "path": "/queue/return",
                "endpoint": self.api_queue_return,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "换资源(回到任务页重挑)",
            },
            {
                "path": "/queue/discard",
                "endpoint": self.api_queue_discard,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "不要了(彻底取消)",
            },
            {
                "path": "/queue",
                "endpoint": self.api_queue_drop,
                "methods": ["DELETE"],
                "auth": "bear",
                "summary": "移除已取消的灰行",
            },
            {
                "path": "/downloads",
                "endpoint": self.api_downloads,
                "methods": ["GET", "DELETE"],
                "auth": "bear",
                "summary": "下载台账(下载历史)",
            },
            {
                "path": "/memory",
                "endpoint": self.api_memory,
                "methods": ["GET", "POST", "DELETE"],
                "auth": "bear",
                "summary": "影片记忆(看过/曾拥有/不收藏)",
                "description": "GET 列表；POST {number,status?,note?,title?,actor?,thumb?,version?} 标记；"
                               "DELETE ?key=&clear_download=0|1 忘掉记录",
            },
            {
                "path": "/library/refresh",
                "endpoint": self.api_library_refresh,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "通知 Emby 重刷元数据",
                "description": "POST {id, replace?}：调 Emby FullRefresh 并清理缓存",
            },
            {
                "path": "/library",
                "endpoint": self.api_library,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "已入库的番号",
                "description": "媒体服务器实时列表；?fresh=1 丢掉索引缓存重抓",
            },
            {
                "path": "/media-libraries",
                "endpoint": self.api_media_libraries,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "媒体服务器库列表探测",
                "description": "POST {server_type?, host?, library_filter?}：host 必须是已保存的地址；"
                               "密钥一律用已保存的（不接受客户端传入，也不进查询串）",
            },
            {
                "path": "/magnet-download",
                "endpoint": self.api_magnet_download,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "详情页磁力直接下载",
            },
            {
                "path": "/pt-square",
                "endpoint": self.api_pt_square,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "PT 广场最新发布(同番号聚合)",
                "description": "馒头/Rousi/老师/PT时间 成人区浏览，按番号聚合并带库内版本画像",
            },
            {
                "path": "/pt-square/download",
                "endpoint": self.api_pt_square_download,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "PT 广场选种直下",
                "description": "POST {token, washMode}：票据 30 分钟有效，过期要求刷新列表",
            },
            {
                "path": "/check",
                "endpoint": self.api_check,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "手动检查订阅(受限流)",
            },
            {
                "path": "/notices",
                "endpoint": self.api_notices,
                "methods": ["GET", "DELETE"],
                "auth": "bear",
                "summary": "通知列表/清空",
            },
            {
                "path": "/notify",
                "endpoint": self.api_notify,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "通知设置(渠道/分类/时间表)",
            },
            {
                "path": "/notify/test",
                "endpoint": self.api_notify_test,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "给某个渠道发测试通知",
            },
            {
                "path": "/sites",
                "endpoint": self.api_sites,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "已配置站点",
            },
            {
                "path": "/bt-sources",
                "endpoint": self.api_bt_sources,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "外部 BT / 资源库源",
                "description": "GET 读取；POST {sources:[...]} 归一化保存到 kv",
            },
            {
                "path": "/bt-sources/test",
                "endpoint": self.api_bt_sources_test,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "外部 BT 源连通性测试",
                "description": "POST {source:{...}} 或 {id}：发一次真实探活，回耗时与命中条数",
            },
            {
                "path": "/cache/clean",
                "endpoint": self.api_cache_clean,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "清理缓存",
            },
            {
                "path": "/javdb/auth",
                "endpoint": self.api_javdb_auth,
                "methods": ["GET", "POST"],
                "auth": "bear",
                "summary": "检测 JavDB 登录态",
                "description": "GET 缓存 60 秒，fresh=1 或 POST 强制复核当前官网或 App 会话。",
            },
            {
                "path": "/javdb/login",
                "endpoint": self.api_javdb_login,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "登录 JavDB 账号",
                "description": (
                    "POST {username, password, captchaKey, captcha, autoRelogin?, proxy?}：带验证码时走 "
                    "发图时选择的 App 或官网登录流程并复核；不带验证码时使用 javdb auth login"
                ),
            },
            {
                "path": "/javdb/captcha",
                "endpoint": self.api_javdb_captcha,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "取 JavDB 图形验证码",
                "description": "POST {source?, proxy?} 指定 web 或 app 取图，省略来源时自动选择。图片不落盘。",
            },
            {
                "path": "/javdb/token",
                "endpoint": self.api_javdb_token,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "导入 JavDB token",
                "description": "POST {token}：本地解 user_id 后按账号 upsert 写 auth.json，跑一次 auth check 复核；失败还原原有登录态",
            },
        ]

    # ---------- 基础设施 ----------

    @property
    def store(self) -> Store:
        """存储入口。"""
        if self._store is None:
            self._store = Store()
            self._store.init()
        return self._store

    @property
    def limiter(self) -> RateLimiter:
        """限流器入口。"""
        if self._limiter is None:
            self._limiter = RateLimiter(self.store)
        return self._limiter

    @property
    def notifier(self) -> Notifier:
        """通知入口。"""
        if self._notifier is None:
            self._notifier = Notifier(self, self.store)
        return self._notifier

    @property
    def engine(self) -> TaskEngine:
        """任务引擎入口。"""
        if self._engine is None:
            self._engine = TaskEngine(self, self.store, self.limiter, self.notifier)
        return self._engine

    def cli(self) -> JavdbClient:
        """取 javdb 客户端。"""
        if self._client is None:
            self._client = JavdbClient(bin_path=self._javdb_bin or None, proxy=self._proxy)
        return self._client

    def scrape_service(self) -> ScraperService:
        """刮削核心门面（懒加载；复用 store/limiter/proxy 与现有 JavDB 详情链路）。"""
        if self._scrape_service is None:
            self._scrape_service = ScraperService(
                self.store,
                proxy=self._proxy,
                limiter=self.limiter,
                javdb_detail=lambda number: self.cli().detail(number, with_magnets=False),
                javdb_error=lambda number: self.cli().last_error(f"detail:{number}"),
            )
        return self._scrape_service

    def _organizer_binding(self) -> Dict[str, Any]:
        """给整理器的 MP 目录绑定视图（派生值只在运行时叠加，不写回旧配置）。"""
        rule = self.global_rule()
        try:
            org = self._organizer
            stored = org.raw_settings() if org is not None and hasattr(org, "raw_settings") else {}
        except Exception:
            stored = {}
        hints = self._storage_hints(rule, stored if isinstance(stored, dict) else {})
        resolved = mpdirs.resolve_for_rule(rule, hint_paths=hints)
        error = str(resolved.get("error") or "")
        try:
            effective_save = mpdirs.resolve_save_path(rule, None, resolved)
        except mpdirs.BindingError:
            effective_save = ""
        return {
            "mode": resolved.get("mode", ""),
            "error": error,
            "errorMessage": mpdirs.error_message(error) if error else "",
            "downloadDir": resolved.get("downloadDir", ""),
            "libraryDir": resolved.get("libraryDir", ""),
            "effectiveSavePath": effective_save,
            "advanced": pick_bool(rule.get("advancedPaths"), False),
            "public": mpdirs.public_binding(resolved),
        }

    def organizer(self) -> Organizer:
        """本地整理队列门面（懒加载；复用 store 与刮削门面）。"""
        if self._organizer is None:
            self._organizer = Organizer(
                self.store,
                self.scrape_service(),
                emby_refresh=self._refresh_emby_after_organize,
                file_resolver=self._resolve_organize_download_files,
                binding_provider=self._organizer_binding,
            )
        return self._organizer

    def _resolve_organize_download_files(self, entry: Dict[str, Any]) -> List[str]:
        """按下载条目自身字段或种子 hash 向下载器核实所属文件；无法确定归属返回空表（调用方跳过）。"""
        if not isinstance(entry, dict):
            return []
        from .scraper.planner import VIDEO_EXTENSIONS

        root_raw = str(entry.get("savePath") or "").replace("\\", "/").strip()
        raw_paths: List[str] = []
        for key in ("contentPath", "content_path", "filePath", "file_path"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                raw_paths.append(value.strip())
        for key in ("files", "filePaths", "file_paths"):
            value = entry.get(key)
            if isinstance(value, (list, tuple)):
                for item in value:
                    if isinstance(item, str) and item.strip():
                        raw_paths.append(item.strip())
                    elif isinstance(item, dict):
                        candidate = item.get("path") or item.get("name") or item.get("file")
                        if isinstance(candidate, str) and candidate.strip():
                            raw_paths.append(candidate.strip())

        def video_files(paths: List[str]) -> List[str]:
            out: List[str] = []
            for raw_path in paths:
                candidate = Path(raw_path)
                if not candidate.is_absolute() and root_raw:
                    candidate = Path(root_raw) / candidate
                try:
                    if candidate.suffix.lower() not in VIDEO_EXTENSIONS or candidate.is_symlink() or not candidate.is_file():
                        continue
                    out.append(str(candidate))
                except OSError:
                    continue
            return list(dict.fromkeys(out))

        direct = video_files(raw_paths)
        if direct:
            return direct
        digest = str(entry.get("hash") or "").strip().lower()
        if not digest:
            return []
        # 只在内存里按 hash 询问一次下载器，最多等 2 秒；失败/超时按无法核实处理。
        box: Dict[str, Any] = {}
        try:
            engine = self.engine

            def work() -> None:
                try:
                    box["items"] = engine._list_torrents([digest])
                except Exception as error:  # noqa: BLE001 - 线程内异常带回主流程
                    box["error"] = error

            worker = threading.Thread(target=work, name="avhelper-organize-resolve", daemon=True)
            worker.start()
            worker.join(2.0)
            if worker.is_alive() or "error" in box:
                return []
            items = list(box.get("items") or [])
        except Exception:
            return []
        discovered: List[str] = []
        for torrent in items:
            torrent_hash = str(
                getattr(torrent, "hash", "") or getattr(torrent, "hashString", "")
                or getattr(torrent, "info_hash", "") or ""
            ).lower()
            if not torrent_hash or torrent_hash != digest:
                continue
            for attr in ("content_path", "contentPath", "file_path"):
                value = getattr(torrent, attr, None)
                if isinstance(value, str) and value.strip():
                    discovered.append(value.strip())
            files = getattr(torrent, "files", None)
            if isinstance(files, (list, tuple)):
                for item in files:
                    if isinstance(item, str) and item.strip():
                        discovered.append(item.strip())
                    elif isinstance(item, dict):
                        value = item.get("path") or item.get("name")
                        if isinstance(value, str) and value.strip():
                            discovered.append(value.strip())
                    else:
                        value = getattr(item, "path", None) or getattr(item, "name", None)
                        if isinstance(value, str) and value.strip():
                            discovered.append(value.strip())
        return video_files(discovered)

    def _refresh_emby_after_organize(self) -> bool:
        """整理完成后尽力通知媒体库刷新；失败只记日志，不影响任务完成状态。"""
        try:
            client = self.emby_client()
            if client is None or not client.ready():
                return False
            return bool(client.refresh_library())
        except Exception as error:
            logger.warning(f"AVHelper 整理后通知媒体库刷新失败：{type(error).__name__}")
            return False

    def schedule_organize(self, entry: Dict[str, Any]) -> bool:
        """下载完成钩子：自动整理开关开启时把收件目录内的完成文件入队；不触碰洗版/字幕文件。"""
        try:
            result = self.organizer().enqueue_from_download_entry(entry)
            queued = bool(result.get("queued"))
            if queued:
                number = entry.get("number") or ""
                logger.info(f"AVHelper 下载完成自动整理已入队：{number}")
            return queued
        except Exception as error:
            logger.warning(f"AVHelper 自动整理入队失败（不影响下载/字幕流程）：{type(error).__name__}")
            return False

    def job_organize(self) -> bool:
        """定时处理整理队列：先恢复租约过期的运行任务，再按上限处理到期任务。"""
        try:
            organizer = self.organizer()
            organizer.recover_stale()
            summary = organizer.run_pending(limit=5)
            return bool(summary.get("processed"))
        except Exception as error:
            logger.warning(f"AVHelper 整理队列处理失败（下轮再试）：{type(error).__name__}")
            return False

    @property
    def proxy_kwargs(self) -> Dict[str, str]:
        """`RequestUtils` 要的代理参数。"""
        if not self._proxy:
            return {}
        return {"http": self._proxy, "https": self._proxy}

    def bt_sources(self) -> List[Dict[str, Any]]:
        """已保存的外部 BT / 资源库源（含 apikey，**只给服务端用**；透出前须 `public_sources()`）。"""
        return btsources.load_sources(self.store)

    def emby(self) -> emby.EmbyLibrary:
        """媒体库只读查询入口（索引重建成功时顺带把「此刻在库的番号」写进影片记忆）。"""
        server_type, host, apikey = self._media_conn()
        sig = self._media_sig()
        if self._emby_lib is None or self._emby_sig != sig:
            self._emby_lib = emby.EmbyLibrary(
                host, apikey,
                on_index_built=self._on_emby_index_built,
                server_type=server_type,
                library_filter=self._media_library_filter,
            )
            self._emby_sig = sig
        return self._emby_lib

    def _on_emby_index_built(self, index: Dict[str, Dict[str, Any]]) -> None:
        """影片记忆 §3.1：Emby 索引重建成功 → 被动快照（无论是否插件下载，出现过就记住）。

        `emby.py` 那边已经兜住异常；这里只在「有片子从库里消失」时失效读侧缓存
        （`seen` 徽标要立刻变成「曾入库已删」），单纯的在库刷新不动缓存。
        """
        result = self.store.memory_sync_emby(emby.memory_rows(index)) or {}
        if int(result.get("deleted") or 0):
            self.film_cache_forget()

    def _media_conn(self) -> Tuple[str, str, str]:
        """媒体服务器连接：返回 `(协议类型, host, apikey)`。

        优先级：插件手填的地址+密钥 > MoviePilot「设置 → 媒体服务器」。
        手填时 `media_server_type == "jellyfin"` 才算 Jellyfin，其余（`emby` / `auto`）
        一律按 Emby 说 —— 存量手填 Emby 配置的升级用户 100% 无感（`auto` 还有索引层面的
        自动探测兼底，见 `emby.EmbyLibrary._folders()`）。
        """
        if self._emby_host and self._emby_apikey:
            kind = "jellyfin" if self._media_server_type == "jellyfin" else "emby"
            return kind, self._emby_host, self._emby_apikey
        kind, host, apikey = emby.mp_media_server_conf(self._media_server_type)
        # 没取到配置时也要给一个稳定的协议类型（否则缓存签名会随空串漂），供签名比较用
        return emby.resolve_server_type(kind or self._media_server_type), host, apikey

    def _emby_conn(self) -> Tuple[str, str]:
        """媒体服务器地址与密钥（两元组；兼容既有内部调用与单测）。"""
        _kind, host, apikey = self._media_conn()
        return host, apikey

    def _media_sig(self) -> Tuple[str, str, str, str]:
        """只读接口实例的缓存签名（`emby()` 用它判断要不要重建实例）。"""
        kind, host, apikey = self._media_conn()
        return (kind, host, apikey, self._media_library_filter)

    def emby_client(self) -> Any:
        """媒体服务器轻量控制客户端（用于重刷元数据）。"""
        server_type, host, apikey = self._media_conn()
        cls = getattr(emby, "EmbyClient", None)
        if not host or not apikey or not callable(cls):
            self._emby_client = None
            self._emby_client_sig = None
            return None
        sig = (server_type, host, apikey)
        if self._emby_client is None or self._emby_client_sig != sig:
            try:
                # 带上只读索引：合并多版本 / 触发扫描成功后由客户端直接失效索引缓存
                self._emby_client = cls(host, apikey, library=self.emby(), server_type=server_type)
                self._emby_client_sig = sig
            except Exception as error:
                logger.error(f"AVHelper 创建媒体服务器客户端失败：{error}")
                self._emby_client = None
                self._emby_client_sig = None
        return self._emby_client

    # ---------- 图片与缓存代理 ----------

    def image_url(self, url: Any) -> str:
        """把图床地址转成本插件图片代理地址。"""
        if not url:
            return ""
        # 生成代理链接时就换源，浏览器不再复用旧网页封面的 24 小时缓存。
        return f"/api/v1/plugin/{PLUGIN_ID}/img?url={quote(imgproxy.preferred_cover(str(url)), safe='')}"

    def emby_image_url(self, item_id: Any, img_type: str = "Primary") -> str:
        """Emby 原图的插件代理地址（带短期签名，M-4 方案 c）。

        `?emby=` 能取媒体服务器里**任意条目**的原图（不只 AV 库），所以这条 URL 必须自带签名：
        `e` = 过期秒、`s` = HMAC（`imgsign.py`）。**前端从不自己拼这个地址**（都是后端下发），
        所以加签名不影响前端；`?url=` 那条分支仍匿名（只能取白名单图床的公开图 + 限流）。
        """
        target = str(item_id or "").strip()
        if not target:
            return ""
        kind = str(img_type or "Primary").strip() or "Primary"
        return (
            f"/api/v1/plugin/{PLUGIN_ID}/img?emby={quote(target, safe='')}"
            f"&type={quote(kind, safe='')}{imgsign.query(target, kind)}"
        )

    def _raw_image(self, url: Any) -> str:
        return cache.raw_image(PLUGIN_ID, url)

    def remember_thumbs(self, movies: Any) -> None:
        cache.remember_thumbs(self, movies)

    def thumbs_of(self, numbers: Iterable[str]) -> Dict[str, str]:
        return cache.thumbs_of(self, numbers)

    def fill_thumbs(self, *groups: Any) -> bool:
        return cache.fill_thumbs(self, *groups)

    def remember_actor(self, numbers: List[str], actor: str) -> None:
        cache.remember_actor(self, numbers, actor)

    def _actor_of(self, number: str) -> str:
        return cache.actor_of(self, number)

    def _cache_file(self, key: str) -> Path:
        return cache.cache_file(key)

    def _cache_read(self, key: str, ttl: int) -> Any:
        return cache.cache_read(key, ttl)

    def _cache_write(self, key: str, data: Any, ttl: int) -> None:
        cache.cache_write(self, key, data, ttl)

    def _cache_forget(self, key: str) -> None:
        cache.cache_forget(self, key)

    def _cached(self, key: str, ttl: int, loader: Any) -> Any:
        return cache.cached(self, key, ttl, loader)

    def fetch_error(self, key: str, default: str) -> str:
        return cache.fetch_error(self, key, default)

    def start_javdb_bootstrap(self) -> bool:
        return cache.start_javdb_bootstrap(self)

    def _javdb_bootstrap(self) -> None:
        cache.javdb_bootstrap(self)

    def start_warm_up(self) -> bool:
        return cache.start_warm_up(self)

    def warm_up(self, stop: threading.Event) -> None:
        cache.warm_up(self, stop)

    def cache_size(self, force: bool = False) -> int:
        return cache.cache_size(self, force=force)

    def cache_size_forget(self) -> None:
        cache.cache_size_forget(self)

    def long_cached(self, number: str) -> str:
        return cache.long_cached(self, number)

    def _long_url(self, number: str, force: bool = False) -> str:
        return cache.long_url(self, number, force=force)

    # ---------- 规则、通知配置与映射表 ----------

    def global_rule(self) -> Dict[str, Any]:
        """全局默认规则。"""
        rule = self.store.kv_get(GLOBAL_RULE_KEY) or {}
        return merge_rule(rule)

    def notify_conf(self) -> Dict[str, Any]:
        """通知设置：推送总开关、渠道、分类与 cron 时间表。"""
        rule = self.global_rule() or {}
        return {
            "notifyPush": pick_bool(rule.get("notifyPush"), True),
            "notifyChannels": pick_channels(rule.get("notifyChannels")),
            "notifyKinds": pick_kinds(rule.get("notifyKinds")),
            "notifyCron": pick_cron(rule.get("notifyCron")),
            "available": Notifier.available_channels(),
        }

    def notify_test(self, channel: str) -> Dict[str, Any]:
        """给点名渠道发测试通知。"""
        name = str(channel or "").strip()
        if name not in CHANNELS:
            return {"success": False, "message": f"未知渠道：{name or '（空）'}"}
        ok = self.notifier.send_to_channel(
            name,
            "AV 资源助手（自用版） · 测试通知",
            f"这条来自插件设置台「通知」栏：渠道「{name}」的测试消息。收到即说明 MoviePilot 把这个渠道配对了。",
        )
        return {
            "success": True,
            "delivered": bool(ok),
            "channel": name,
            "message": (
                f"已交给 MoviePilot 推送（{name}）"
                if ok
                else f"提交给宿主时出错（{name}），请检查宿主日志"
            ),
        }

    def magnets_cached(self, number: str) -> Optional[List[Dict[str, Any]]]:
        """磁力列表（优先 7 天文件缓存）。"""
        data = self._cached(
            f"magnets:{number}",
            TTL_DETAIL,
            lambda: self.cli().magnets(number, cnsub=False),
        )
        if not isinstance(data, dict):
            return None
        return list(data.get("magnets") or [])

    def magnets_failed_recently(self, number: str) -> bool:
        """磁力抓取是否处于失败负缓存期内。"""
        return self._cache_read(f"fail:magnets:{number}", FAIL_TTL) is not None

    def namemap_module(self) -> Any:
        """延迟加载方案 A 的纯内存演员映射表，进程内只初始化一次。"""
        global _NAMEMAP_TRIED
        try:
            from . import namemap  # noqa: F401
        except Exception as error:
            logger.warning(f"AVHelper 映射表模块不可用（延迟导入 namemap 失败）：{error}")
            return None
        if not _NAMEMAP_TRIED:
            with _NAMEMAP_LOCK:
                if not _NAMEMAP_TRIED:
                    _NAMEMAP_TRIED = True
                    self.prepare_namemap(namemap)
        return namemap

    def prepare_namemap(self, mod: Any) -> bool:
        """运行一次 `namemap.load()`（方案 A 纯内存只读）。"""
        loader = getattr(mod, "load", None)
        if not callable(loader):
            return False
        try:
            loader()
            return True
        except Exception as error:
            logger.warning(f"AVHelper 加载映射表失败（演员中文名展示将回退原名）：{error}")
            return False

    def actor_zh(self, name: Any) -> str:
        """演员中文名：仅走纯内存 `namemap.actor_display()`，查不到返回空串。"""
        text = str(name or "").strip()
        if not text:
            return ""
        mod = self.namemap_module()
        if mod is not None and callable(getattr(mod, "actor_display", None)):
            try:
                info = mod.actor_display(text) or {}
                zh = str(info.get("zh") or "").strip()
                if zh:
                    return zh
            except Exception as error:
                logger.warning(f"AVHelper 查演员中文名失败（{text}）：{error}")
        return ""

    def resolve_actor_zh(self, name: Any, raw_zh: Any = "") -> str:
        """演员中文名的统一出口：内存 `namemap` 简体标准名优先，未命中回退原始值。

        javdb-cli 返回的 `name_zht` 是繁体且常为空，而 `namemap` 是方案 A 的简体标准名。
        详情页、演员榜、演员档案、搜索演员区与收藏列表都走这一处，同一演员在各栏显示
        同一个名字。
        """
        zh = self.actor_zh(name)
        if zh:
            return zh
        return str(raw_zh or "").strip()

    def _enriched_favs(self) -> List[Dict[str, Any]]:
        """收藏列表补中文名：入库时 `zh` 为空的条目按内存映射表回填。

        纯内存字典查找，不写数据库；返回新字典，不改动 `store.fav_list()` 的对象。
        """
        favs: List[Dict[str, Any]] = []
        for row in self.store.fav_list() or []:
            item = dict(row) if isinstance(row, dict) else row
            if isinstance(item, dict) and not str(item.get("zh") or "").strip():
                item["zh"] = self.actor_zh(item.get("name"))
            favs.append(item)
        return favs

    # ---------- 读侧投影委托 ----------

    def film_cache_forget(self) -> None:
        projection.forget_all(self)

    def invalidate_detail(self, number: Any = "") -> None:
        projection.invalidate_detail(self, number)

    def film_views(self, numbers: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
        return projection.project_films(self, numbers)

    def _film_extra(
        self,
        view: Any,
        number: Any = "",
        emby_id: str = "",
        download_state: str = "",
    ) -> Dict[str, Any]:
        return projection.film_extra(
            self,
            view,
            number=number,
            emby_id=emby_id,
            download_state=download_state,
        )

    def _movie(self, raw: Dict[str, Any], kind: str = "", actor: str = "") -> Dict[str, Any]:
        return projection.movie(self, raw, kind=kind, actor=actor)

    def _downloading_keys(self) -> Set[str]:
        return projection.downloading_keys(self)

    def _downloaded_keys(self) -> Set[str]:
        return projection.downloaded_keys(self)

    def seed_downloads(self) -> None:
        try:
            moved = int(self.engine.migrate_queue_to_ledger() or 0)
            if moved:
                logger.info(f"AVHelper 老下载队列迁移台账：{moved} 条")
                self.film_cache_forget()
        except Exception as error:
            logger.error(f"AVHelper 迁移老下载队列失败：{error}")
        self.seed_memory()

    def seed_memory(self, force: bool = False) -> int:
        """老台账 → 影片记忆的幂等回填（每个进程只做一次，`force=True` 可重跑）；返回新插入条数。

        影片记忆表比台账晚：升级前用插件下过、后来删掉的老片在 `film_memory` 里没有行，
        不回填就进不了「全部记忆足迹」。`seed_downloads()` 与 `GET /memory` 都会调它。
        """
        if not force and getattr(self, "_memory_seeded", False):
            return 0
        self._memory_seeded = True
        try:
            seeded = int(self.store.memory_seed_downloads() or 0)
        except Exception as error:
            self._memory_seeded = False
            logger.error(f"AVHelper 回填老台账到影片记忆失败：{error}")
            return 0
        if seeded:
            logger.info(f"AVHelper 老台账回填影片记忆：{seeded} 条")
            self.film_cache_forget()
        return seeded

    def _duplicate_note(self, number: Any) -> str:
        return projection.duplicate_note(self, number)

    def _library_items(self) -> List[Dict[str, Any]]:
        return projection.library_items(self)

    def _downloads_payload(self) -> Dict[str, Any]:
        return projection.downloads_payload(self)

    def fill_posters(self, *groups: Any) -> bool:
        return projection.fill_posters(self, *groups)

    _big_cover = staticmethod(projection.big_cover)

    @staticmethod
    def _detail_matches_number(data: Any, number: str) -> bool:
        """校验详情载荷里的番号是否与请求番号一致（防历史脏缓存或错误 --id 串片）。"""
        if not isinstance(data, dict):
            return False
        want = num_key(number)
        got = num_key(data.get("number"))
        if want and got and got != want:
            return False
        return True

    def _refresh_pair(self, number: str, mid: str):
        """持有番号锁时直接回源。先验证完整响应，再替换共享缓存。"""
        try:
            data = self.cli().detail(number, mid=mid, with_magnets=True)
        except Exception:
            return None, None
        if (not isinstance(data, dict) or data.get("error") or data.get("success", True) is not True
                or not data.get("number") or not self._detail_matches_number(data, number)
                or (mid and str(data.get("id") or "") != mid)
                or (data.get("source") == "web" and not isinstance(data.get("tags"), list))
                or not isinstance(data.get("magnets"), list)):
            return None, None
        magnets = {"number": number, "magnets": data["magnets"]}
        for key, value in (("detail:" + number, data), ("magnets:" + number, magnets)):
            self._cache_write(key, value, TTL_DETAIL)
            cache.cache_forget(self, "fail:" + key)
        return data, magnets

    def _detail_pair(self, number: str, mid: str = "", *, force: bool = False) -> Tuple[Optional[Dict], Optional[Dict]]:
        """同一部影片与预热共享在途请求，避免重复回源。"""
        with ranking.detail_lock(number):
            if force:
                return self._refresh_pair(number, mid)
            if self._ranks is not None:
                data, _ = ranking.local_detail(self, number, mid, promote=True)
                if data.get("source") == "web" and "tags" not in data:
                    return self._refresh_pair(number, mid)
                if isinstance(data.get("magnets"), list):
                    return data, {"number": number, "magnets": data["magnets"]}
            return self._load_pair(number, mid)

    def _load_pair(self, number: str, mid: str) -> Tuple[Optional[Dict], Optional[Dict]]:
        """取「详情 + 磁力」，能合并就合并成一次子进程调用。"""
        detail_key, magnet_key = f"detail:{number}", f"magnets:{number}"
        detail = self._cache_read(detail_key, TTL_DETAIL)
        if isinstance(detail, dict) and detail.get("source") == "web" and "tags" not in detail:
            return self._refresh_pair(number, mid)
        if detail is not None and not self._detail_matches_number(detail, number):
            logger.warning(
                f"AVHelper 发现串片脏缓存 {detail_key}（内容番号={detail.get('number')}），已自动作废并重抓"
            )
            cache.cache_forget(self, detail_key)
            cache.cache_forget(self, f"fail:{detail_key}")
            detail = None
        magnets = self._cache_read(magnet_key, TTL_DETAIL)
        had_detail = detail is not None

        def _load_detail(with_magnets: bool) -> Optional[Dict]:
            fetched = self.cli().detail(number, mid=mid, with_magnets=with_magnets)
            if not isinstance(fetched, dict):
                return None
            if not self._detail_matches_number(fetched, number):
                logger.warning(
                    f"AVHelper 拒绝缓存串片详情：请求 {number} 但返回 {fetched.get('number')}"
                )
                return None
            return fetched

        if detail is None and magnets is None:
            data = self._cached(detail_key, TTL_DETAIL, lambda: _load_detail(True))
            if isinstance(data, dict):
                raw = data.get("magnets")
                detail = data
                if isinstance(raw, list):
                    magnets = {"number": number, "magnets": raw}
                    self._cache_write(magnet_key, magnets, TTL_DETAIL)
        elif detail is None:
            detail = self._cached(detail_key, TTL_DETAIL, lambda: _load_detail(False))
        elif magnets is None:
            magnets = self._cached(
                magnet_key,
                TTL_DETAIL,
                lambda: self.cli().magnets(number, cnsub=False),
            )
        if not had_detail and isinstance(detail, dict):
            self.invalidate_detail(number)
        return detail, magnets

    # ---------- 运行概况 & API ----------

    def _next_schedule(self) -> str:
        """只采信宿主已注册任务的结果，未启用、旧 SDK 或正在执行时可能没有时间。"""
        try:
            from app.sdk.scheduler import list_scheduler_jobs
            sid = f"{self.PLUGIN_ID}_subcheck"
            for job in list_scheduler_jobs():
                data = job if isinstance(job, dict) else vars(job)
                if data.get("id") == sid:
                    return str(data.get("next_run") or "")
        except Exception:
            return ""
        return ""

    def check_state(self, rule: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """订阅检查的限流状态快照。"""
        rule = rule if isinstance(rule, dict) else self.global_rule()
        rules = [merge_rule(s.get("rule")) for s in self.store.sub_list()] or [merge_rule(rule)]
        max_per_day = max(int(r["maxPerDay"]) for r in rules)
        min_interval = max(int(r["minIntervalMin"]) for r in rules)
        allowed, reason = self.limiter.check_allowed(max_per_day, min_interval)
        state = self.limiter.state()
        checked_today = int(state.get("checked_today") or 0)
        last_check = float(state.get("last_check") or 0)
        next_at = 0
        if not allowed:
            if checked_today >= max_per_day:
                next_at = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d")) + 86400
            if last_check:
                next_at = max(next_at, last_check + min_interval * 60)
        return {
            "allowed": bool(allowed),
            "reason": "" if allowed else str(reason),
            "nextAt": int(next_at),
            "scheduled": self._next_schedule(),
            "checkedToday": checked_today,
            "lastCheck": int(last_check),
            "maxPerDay": max_per_day,
            "minIntervalMin": min_interval,
        }

    def api_bootstrap(self, fresh: int = 0, rev: str = "") -> Dict[str, Any]:
        """首屏状态聚合；支持 `?rev=` 轻量指纹与 `unchanged:true` 短路返回。"""
        is_fresh = bool(to_int(fresh))
        queue = self.engine.queue(fresh=is_fresh)
        rule = self.global_rule()
        size = self.cache_size()
        cache_limit = paths.cache_limit_bytes(self._cache_max_gb)
        saved_bt_sources = self.bt_sources()
        payload = {
            "success": True,
            "enabled": self._enabled,
            "libraryConfigured": self.emby().ready(),
            "version": self.plugin_version,
            "sites": self.engine.site_options(),
            # 宿主已启用的下载器清单（v1.1.0 §1）：设置台「下载规则」的下拉框直接用这一份，
            # 没配置 / 读不到时是空表（下拉框仍保留「跟随 MoviePilot 默认下载器」那一项）。
            "downloaders": self.engine.downloader_options(),
            # 外部 BT / 资源库源摘要（v1.1.0 阶段三）：只给计数与脱敏条目（**不含 apikey**）
            "btSourcesCount": len(btsources.enabled_sources(saved_bt_sources)),
            "btSources": btsources.public_sources(saved_bt_sources),
            "favs": self._enriched_favs(),
            "aliases": self.store.alias_map(),
            "subs": self.store.sub_list(),
            "checkSummary": (self.store.kv_get("sub_results_v2", {}) or {}).get("summary"),
            "known": self.store.known_all(),
            "notices": self.store.notice_list(),
            "tasks": public_tasks(self.engine.task_list()),
            "queue": queue,
            "defaultRule": rule,
            "cacheSize": size,
            "cacheSizeText": size_text(size),
            "cacheLimit": cache_limit,
            "cacheLimitText": f"{self._cache_max_gb:g} GB",
            "check": self.check_state(rule),
        }
        fp_src = {
            "enabled": payload["enabled"],
            "libraryConfigured": payload["libraryConfigured"],
            "sites": payload["sites"],
            "downloaders": payload["downloaders"],
            "btSources": payload["btSources"],
            "favs": payload["favs"],
            "aliases": payload["aliases"],
            "subs": payload["subs"],
            "checkSummary": payload["checkSummary"],
            "known": payload["known"],
            "notices": payload["notices"],
            "tasks": payload["tasks"],
            "queue": payload["queue"],
            "defaultRule": payload["defaultRule"],
            "cacheSize": payload["cacheSize"],
            "cacheLimit": payload["cacheLimit"],
            "check": payload["check"],
        }
        raw_fp = json.dumps(fp_src, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
        current_rev = hashlib.sha1(raw_fp).hexdigest()[:12]
        client_rev = str(rev or "").strip()
        if not is_fresh and client_rev and client_rev == current_rev:
            return {"success": True, "unchanged": True, "rev": current_rev}
        payload["rev"] = current_rev
        return payload

    def api_rankings(self, period: str = "week", kind: str = "censored", fresh: int = 0) -> Dict[str, Any]:
        """榜单：period=day/week/month，kind=censored/uncensored/fc2。"""
        key = f"rank:{period}:{kind}"
        ranks = self._ranks
        data = (ranks.get((period, kind), fresh=bool(fresh)) if ranks
                else ranking.load(self, period, kind, bool(fresh)))
        if data is None:
            message = self.fetch_error(key, "榜单抓取失败（站点超时或代理不可达）")
            logger.warning(f"AVHelper 榜单抓取失败（{period}/{kind}）：{message}")
            return {"success": False, "message": message, "movies": []}
        raw_movies = [m for m in (data.get("movies") or []) if isinstance(m, dict)]
        if not ranks:
            self.remember_thumbs(raw_movies)
        movies = []
        for raw in raw_movies:
            row, stamp = ranking.card(self, raw)
            movies.append({**self._movie(row, kind), "detailAt": stamp})
        return {"success": True, "movies": movies, "period": period, "kind": kind,
                "updatedAt": int(data.get("at") or 0),
                "stale": bool(data.get("at") and time.time() - data["at"] > TTL_RANK)}

    def api_actors(self) -> Dict[str, Any]:
        """演员榜。"""
        data = self._cached("actors", TTL_RANK, lambda: self.cli().actors_rank())
        if data is None:
            message = self.fetch_error("actors", "演员榜抓取失败")
            logger.warning(f"AVHelper 演员榜抓取失败：{message}")
            return {"success": False, "message": message, "actors": []}
        actors = [
            {
                "name": a.get("name") or "",
                "zh": self.resolve_actor_zh(a.get("name"), a.get("name_zht")),
                "avatar": self.image_url(a.get("avatar_url")),
                "id": a.get("id") or "",
            }
            for a in (data.get("actors") or [])
        ]
        return {"success": True, "actors": actors}

    def api_actor(self, name: str, page: int = 1, limit: int = ACTOR_PAGE) -> Dict[str, Any]:
        """演员档案 + 作品史（分页）。"""
        if not name:
            return {"success": False, "message": "缺少演员名", "movies": []}
        page = max(1, int(page or 1))
        limit = min(max(int(limit or ACTOR_PAGE), 1), ACTOR_PAGE_MAX)
        data = self._cached(
            f"actor:{name}:p{page}:l{limit}",
            TTL_ACTOR,
            lambda: self.cli().actor(name, page=page, limit=limit),
        )
        if data is None:
            message = self.fetch_error(f"actor:{name}:p{page}:l{limit}", "演员数据抓取失败")
            logger.warning(f"AVHelper 演员数据抓取失败（{name} p{page}）：{message}")
            return {"success": False, "message": message, "movies": []}
        raw_entity = data.get("entity") or {}
        raw_movies = [m for m in (data.get("movies") or []) if isinstance(m, dict)]
        self.remember_thumbs(raw_movies)
        movies = [self._movie(m, actor=name) for m in raw_movies]
        self.remember_actor([m["number"] for m in movies], name)
        total = int(raw_entity.get("videos_count") or 0)
        entity_name = raw_entity.get("name") or name
        entity = {
            "name": entity_name,
            "zh": self.resolve_actor_zh(
                entity_name, raw_entity.get("name_zht") or raw_entity.get("zh")
            ),
            "avatar": self.image_url(raw_entity.get("avatar_url") or raw_entity.get("avatar")),
            "videos_count": total or len(movies),
            "age": raw_entity.get("age") or "",
            "birthday": raw_entity.get("birthday") or "",
            "height": raw_entity.get("height") or "",
            "cup": raw_entity.get("cup") or "",
            "birthplace": raw_entity.get("birthplace") or "",
            "instagram": raw_entity.get("instagram") or "",
        }
        has_more = len(movies) >= limit and (not total or page * limit < total)
        return {
            "success": True,
            "entity": entity,
            "movies": movies,
            "page": page,
            "limit": limit,
            "total": total,
            "hasMore": has_more,
        }

    def api_search(self, keyword: str) -> Dict[str, Any]:
        """番号/关键词搜索。"""
        if not keyword:
            return {"success": False, "message": "搜索词为空", "movies": [], "actors": []}
        data = self.cli().search(keyword)
        if data is None:
            message = self.fetch_error(f"search:{keyword}", "搜索失败")
            logger.warning(f"AVHelper 搜索失败（{keyword}）：{message}")
            return {"success": False, "message": message, "movies": [], "actors": []}
        raw_movies = [m for m in (data.get("movies") or []) if isinstance(m, dict)]
        self.remember_thumbs(raw_movies)
        movies = [self._movie(m) for m in raw_movies]
        actors = [
            {
                "name": a.get("name") or "",
                "zh": self.resolve_actor_zh(a.get("name"), a.get("name_zht")),
                "avatar": self.image_url(a.get("avatar_url")),
                "id": a.get("id") or "",
            }
            for a in (data.get("actors") or [])
        ]
        return {"success": True, "movies": movies[:24], "actors": actors[:24]}

    @staticmethod
    def _content_tags(raw: Any) -> List[str]:
        names: Dict[str, None] = {}
        for item in raw if isinstance(raw, list) else []:
            value = item.get("name") if isinstance(item, dict) else item
            if isinstance(value, str):
                name = value.strip()[:80].rstrip()
                if name:
                    names[name] = None
                    if len(names) == 64:
                        break
        return list(names)

    def api_detail(self, number: str, id: str = "", force: bool = False) -> Dict[str, Any]:
        """影片详情：归一化信息 + 演员 + 预览图 + 磁力。"""
        if not number:
            return {"success": False, "message": "缺少番号"}
        if force and (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", number)
                      or not re.fullmatch(r"[A-Za-z0-9]{0,64}", id)):
            return {"success": False, "message": "番号或影片 ID 无效"}
        if force:
            data, magnets_raw = self._detail_pair(number, str(id or ""), force=True)
        else:
            data, magnets_raw = self._detail_pair(number, str(id or ""))
        if data is None:
            message = self.fetch_error(f"detail:{number}", "详情抓取失败，请稍后重试")
            logger.warning(f"AVHelper 详情抓取失败（{number}）：{message}")
            return {"success": False, "message": message}
        self.remember_thumbs(data)
        actors = [
            {
                "name": a.get("name") or "",
                "zh": self.resolve_actor_zh(a.get("name"), a.get("name_zht")),
                "avatar": self.image_url(a.get("avatar_url")),
                "id": a.get("id") or "",
            }
            for a in (data.get("actors") or [])
            if isinstance(a, dict) and a.get("name")
        ]
        movie = self._movie(data, actor=(actors[0]["name"] if actors else ""))
        video = data.get("preview_video_url")
        movie["web_detail"] = data.get("source") == "web"
        movie["has_trailer"] = not movie["web_detail"] and (
            data.get("_preview_available") is True if "preview_video_url" not in data
            else isinstance(video, str) and bool(self._preview_url.fullmatch(video))
        )
        movie["content_tags"] = self._content_tags(data.get("tags"))
        # 只从详情自身的 ID 构造站点页，签名视频地址不随详情下发。
        mid = data.get("id")
        if isinstance(mid, str) and mid.isascii() and mid.isalnum():
            movie["javdb_url"] = f"{javdbweb.ORIGIN}/v/{mid}"
        if actors:
            movie["actor_avatar"] = actors[0]["avatar"]
            self.remember_actor([movie["number"]], actors[0]["name"])
        previews = [
            self.image_url(p.get("large_url") or p.get("thumb_url"))
            for p in (data.get("preview_images") or [])
            if isinstance(p, dict)
        ]
        magnets = []
        if isinstance(magnets_raw, dict):
            for item in (magnets_raw.get("magnets") or []):
                if isinstance(item, dict) and item.get("hash"):
                    magnets.append(
                        {
                            "hash": item["hash"],
                            "name": item.get("name") or "",
                            "size": scoring.human_size(float(item.get("size") or 0) * 1024 * 1024)
                            if item.get("size")
                            else "",
                            "cnsub": bool(item.get("cnsub")),
                            "hd": bool(item.get("hd")),
                        }
                    )
        payload: Dict[str, Any] = {
            "success": True,
            "movie": movie,
            "actors": actors,
            "previews": previews,
            "magnets": magnets,
            "longimage": self.long_cached(number),
        }
        try:
            lib = self.emby().lookup(number) or {}
        except Exception as error:
            logger.error(f"AVHelper 查详情入库状态失败（按未入库处理）：{error}")
            lib = {}
        if lib:
            payload["emby_id"] = str(lib.get("id") or "")
            payload["cover"] = self.emby_image_url(lib.get("id"))
            payload["lib"] = lib
        return payload

    def api_trailer(self, number: str = "", id: str = ""):
        def reply(message="", url=""):
            payload = {"success": True, "url": url} if url else {"success": False, "message": message}
            return JSONResponse(content=payload, headers={"Cache-Control": "private, no-store"})

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", number) or not re.fullmatch(
            r"[A-Za-z0-9]{0,64}", id
        ):
            return reply("番号或影片 ID 无效")
        key = num_key(number)
        with self._preview_lock:
            now = time.monotonic()
            limits = self._preview_until
            for expired in [k for k, end in limits.items() if end <= now]:
                del limits[expired]
            if key in limits or len(limits) >= 128 or not self._preview_slots.acquire(blocking=False):
                return reply("请求过频，请稍后重试")
            limits[key] = float("inf")
        try:
            data = self.cli().fresh_preview(number, id)
            if not isinstance(data, dict) or data.get("error") or data.get("success", True) is not True:
                return reply("预告片抓取失败，请稍后重试")
            if num_key(data.get("number")) != key or (id and data.get("id") != id):
                return reply("影片信息不匹配，请刷新详情")
            url = data.get("preview_video_url")
            if not url:
                return reply("暂无预告片")
            if not isinstance(url, str) or not self._preview_url.fullmatch(url):
                return reply("预告片链接校验未通过")
            return reply(url=url)
        except PreviewWebModeError:
            return reply("当前为官网模式，暂不支持获取预告片")
        except (subprocess.TimeoutExpired, TimeoutError):
            return reply("预告片抓取超时，请稍后重试")
        except Exception:
            return reply("预告片抓取失败，请稍后重试")
        finally:
            with self._preview_lock:
                limits[key] = time.monotonic() + 10
                self._preview_slots.release()

    def api_longimage(self, number: str, force: bool = False) -> Dict[str, Any]:
        """只取长图 URL；`force=1` 绕过缓存重新解析。"""
        if not number:
            return {"success": False, "message": "缺少番号", "url": ""}
        return {"success": True, "url": self._long_url(number, force)}

    def api_sites(self) -> Dict[str, Any]:
        """返回 MoviePilot 已配置的站点清单。"""
        return {"success": True, "sites": self.engine.site_options()}

    async def api_bt_sources(self, request: Request) -> Dict[str, Any]:
        """`GET/POST /bt-sources`：读取或保存外部 BT / 资源库源配置。"""
        if str(getattr(request, "method", "GET") or "GET").upper() == "POST":
            payload = await self._json_body(request)
            raw = payload.get("sources") if isinstance(payload, dict) else None
            return await asyncio.to_thread(self._save_bt_sources, raw)
        return await asyncio.to_thread(self._bt_sources_payload)

    def _bt_sources_payload(self) -> Dict[str, Any]:
        """读全部外部源（含 `apikey`：设置台要能继续编辑；`/bootstrap` 走的是脱敏那一份）。"""
        rows = self.bt_sources()
        return {
            "success": True,
            "sources": rows,
            "count": len(rows),
            "enabledCount": len(btsources.enabled_sources(rows)),
            "protocols": list(btsources.PROTOCOLS),
            "protocolLabels": dict(btsources.PROTOCOL_LABELS),
        }

    def _save_bt_sources(self, raw: Any) -> Dict[str, Any]:
        """归一化并落盘（`kv:bt_sources`）；失败只回错误消息，不抛给宿主。"""
        try:
            rows = btsources.save_sources(self.store, raw)
        except Exception as error:
            logger.error(f"AVHelper 保存外部 BT 源失败：{error}")
            return {"success": False, "sources": [], "message": f"保存失败：{str(error)[:120]}"}
        # 归一化会丢掉不合法的条目（非法地址 / 占位符进了 host / 危险请求头）：
        # 界面已先做字段级拦截，这里只在真丢了东西时如实说明，不再弹一句「已保存」。
        submitted = len(raw) if isinstance(raw, (list, tuple, dict)) else 0
        skipped = max(0, submitted - len(rows))
        message = "外部 BT 源已保存"
        if skipped:
            message = f"外部 BT 源已保存（{skipped} 条不合法，未保存）"
        return {"success": True, "sources": rows, "count": len(rows),
                "enabledCount": len(btsources.enabled_sources(rows)),
                "skipped": skipped, "message": message}

    async def api_bt_sources_test(self, request: Request) -> Dict[str, Any]:
        """`POST /bt-sources/test`：对单个源做一次真实连通性探活（`to_thread` 里跑）。"""
        payload = await self._json_body(request)
        return await asyncio.to_thread(self._bt_source_test, payload)

    def _bt_source_test(self, payload: Any) -> Dict[str, Any]:
        """同步执行探活：优先用请求体里的草稿源，否则按 `id` 取已保存的那一条。"""
        data = payload if isinstance(payload, dict) else {}
        source = data.get("source") if isinstance(data.get("source"), dict) else None
        if not source:
            ident = str(data.get("id") or "").strip()
            source = next((item for item in self.bt_sources()
                           if str(item.get("id") or "") == ident), None)
        if not isinstance(source, dict) or not source:
            return {"success": False, "ok": False, "count": 0, "elapsedMs": 0,
                    "message": "缺少要测试的源配置"}
        keyword = str(data.get("keyword") or "").strip() or btsources.DEFAULT_TEST_KEYWORD
        result = btsources.test_source(source, keyword, proxy=self._proxy)
        result["success"] = bool(result.get("ok"))
        return result

    def api_downloads(self, request: Request) -> Dict[str, Any]:
        """下载台账：GET 列表 / DELETE 移除记录。"""
        if request.method == "DELETE":
            key = str(request.query_params.get("key") or "").strip()
            if not key:
                payload = self._downloads_payload()
                payload["success"] = False
                payload["message"] = "缺少 key"
                return payload
            cancel_sub = pick_bool(request.query_params.get("cancel_sub"), False)
            steps: Dict[str, Any] = {}
            if cancel_sub:
                try:
                    result = self.engine.cancel_all(key, cancel_sub=True) or {}
                    steps = result.get("steps") or {}
                    message = self._cancel_message(key, result)
                except Exception as error:
                    logger.error(f"AVHelper「不要了」执行失败（{key}）：{error}")
                    try:
                        removed = bool(self.store.download_delete(key))
                    except Exception as inner:
                        logger.error(f"AVHelper 移除台账记录失败 {key}：{inner}")
                        removed = False
                    message = "已移除记录（清种子/订阅失败）" if removed else f"取消失败：{error}"
            else:
                try:
                    removed = bool(self.store.download_delete(key))
                except Exception as error:
                    logger.error(f"AVHelper 移除台账记录失败 {key}：{error}")
                    removed = False
                message = "已移除记录" if removed else f"台账里没有 {key} 这条记录"
            self.film_cache_forget()
            payload = self._downloads_payload()
            payload["steps"] = steps
            payload["message"] = message
            return payload
        if request.query_params.get("fresh") == "1":
            self.emby().retry_index()
        self.seed_downloads()
        return self._downloads_payload()

    #: 影片记忆允许手动写入的状态（`seen` / `discarded`，见 `store.memory_upsert()`）
    MEMORY_STATUSES = ("seen", "discarded")

    def _memory_payload(self) -> Dict[str, Any]:
        return projection.memory_payload(self)

    async def api_memory(self, request: Request) -> Dict[str, Any]:
        """影片记忆：GET 列表 / POST 标记（已看 / 不收藏 + 备注）/ DELETE 忘掉记录。"""
        method = str(getattr(request, "method", "GET") or "GET").upper()
        if method == "POST":
            payload = await self._json_body(request)
            number = str(payload.get("number") or payload.get("key") or "").strip()
            if not number:
                return {"success": False, "message": "缺少番号", "items": [], "counts": {},
                        "seen": None, "item": None}
            status = str(payload.get("status") or "").strip().lower()
            if status not in self.MEMORY_STATUSES:
                return {"success": False,
                        "message": f"状态只认 {' / '.join(self.MEMORY_STATUSES)}",
                        "items": [], "counts": {}, "seen": None, "item": None}
            note = payload.get("note")
            note_text = None if note is None else str(note or "").strip()[:200]
            written = await asyncio.to_thread(
                self.store.memory_upsert,
                number,
                status=status,
                source="manual",
                title=str(payload.get("title") or ""),
                actor=str(payload.get("actor") or ""),
                # 前端给的是插件代理地址，表里存图床**原地址**（读侧再包一次代理）
                thumb=self._raw_image(payload.get("thumb") or "") or "",
                last_version=str(payload.get("version") or payload.get("lastVersion") or ""),
                note=note_text,
                unhide=True,
            )
            self.film_cache_forget()
            fresh = await asyncio.to_thread(self._memory_payload)
            key = emby.canon_key(number)
            item = next((row for row in fresh.get("items") or [] if row.get("key") == key), None)
            seen = (item or {}).get("seen")
            if not seen:
                seen = await asyncio.to_thread(projection.seen_info, self, number)
            return {
                "success": True,
                "message": ("已标记为不收藏" if status == "discarded" else "已标记为看过")
                + ("（写入失败，请查看日志）" if not written else ""),
                "seen": seen,
                "item": item,
                "items": fresh.get("items") or [],
                "counts": fresh.get("counts") or {},
            }
        if method == "DELETE":
            key = str(request.query_params.get("key") or "").strip()
            if not key:
                fresh = await asyncio.to_thread(self._memory_payload)
                fresh["success"] = False
                fresh["message"] = "缺少 key"
                return fresh
            clear_download = pick_bool(request.query_params.get("clear_download"), False)

            def do_delete() -> Dict[str, Any]:
                hidden = bool(self.store.memory_hide(key))
                cleared = False
                if clear_download:
                    # 台账主键是带后缀的 `norm_key`（`IPZZ912UC`），与记忆的 `canon_key` 不同口径：
                    # 按 canon 把同号的所有台账行一起移除，别只删归一后字面相等的那一条。
                    try:
                        canon = emby.canon_key(key)
                        ledger_keys = [str(k) for k in (self.store.download_map() or {})
                                       if projection.canon_of(k) == canon]
                        results = [bool(self.store.download_delete(k)) for k in ledger_keys]
                        cleared = bool(ledger_keys) and all(results)
                    except Exception as error:
                        logger.error(f"AVHelper 移除台账记录失败 {key}：{error}")
                self.film_cache_forget()
                return {"hidden": hidden, "cleared": cleared}

            done = await asyncio.to_thread(do_delete)
            fresh = await asyncio.to_thread(self._memory_payload)
            fresh["success"] = bool(done["hidden"])
            fresh["message"] = ("已忘掉记录" if done["hidden"] else f"记忆里没有 {key} 这条记录") + (
                "，并已从下载历史移除" if done["cleared"] else "")
            fresh["clear_download"] = done["cleared"]
            return fresh
        # 首次读取：先把升级前的老台账幂等回填进记忆（之后进程内不再重复）
        await asyncio.to_thread(self.seed_memory)
        return await asyncio.to_thread(self._memory_payload)

    def _refresh_library_item(self, item_id: str, replace: bool = False) -> Dict[str, Any]:
        """同步执行媒体服务器重刷并清理对应缓存。"""
        client = self.emby_client()
        if client is None or not client.ready():
            return {"success": False, "id": item_id, "message": "媒体服务器未配置"}
        ok, err = client.refresh_item(item_id, replace=replace)
        if not ok:
            return {"success": False, "id": item_id,
                    "message": err or "通知媒体服务器重刷失败"}
        imgproxy.forget_emby(item_id)
        try:
            self.emby().invalidate()
        except Exception as error:
            logger.error(f"AVHelper 丢弃 Emby 索引缓存失败：{error}")
        self.film_cache_forget()
        return {"success": True, "id": item_id, "message": "已通知媒体服务器重刷元数据"}

    async def api_library_refresh(self, request: Request) -> Dict[str, Any]:
        """`POST /library/refresh`：通知媒体服务器对指定条目重刷元数据。"""
        payload = await self._json_body(request)
        item_id = str(payload.get("id") or payload.get("item_id") or "").strip()
        replace = pick_bool(payload.get("replace"), False)
        if not item_id or not imgproxy.image_id_ok(item_id):
            return {"success": False, "id": item_id, "message": "item_id 无效"}
        return await asyncio.to_thread(self._refresh_library_item, item_id, replace)

    async def api_media_libraries(self, request: Request) -> Any:
        """`POST /media-libraries`：探测媒体服务器上的库列表（Emby / Jellyfin 通用）。

        安全批次一（H-2 / M-2）之后的请求契约：

        * **只接受 POST + 请求体**。以前是 `GET ?apikey=…`，媒体服务器密钥会跟着 uvicorn /
          反代的访问日志、浏览器历史一起落盘（旧前端打 GET 会得到 405，不会再写出密钥）；
        * **不从请求里读密钥**，一律用已保存的那一份 —— 客户端因此不需要（也不允许）预填；
        * `host` 只能是与已保存配置一致的那个地址（或留空）：以前任意 host 都可以，插件会
          带着已保存的 Emby 密钥去访问它（内网 SSRF + 密钥外泄）。

        请求体 `{server_type?, host?, library_filter?}`，缺的项回落当前已生效的配置；
        内部网络调用一律 `to_thread`。
        """
        payload = await self._json_body(request)
        result = await asyncio.to_thread(
            self._probe_media_libraries,
            str(payload.get("server_type") or "") or None,
            str(payload.get("host") or "") or None,
            None,
            (str(payload.get("library_filter")) if "library_filter" in payload
             and payload.get("library_filter") is not None else None),
        )
        status = int(result.pop("_status", 200) or 200)
        if status != 200:
            # 明确的 4xx：旧前端 / 手工调用能看懂原因，不需要去看日志
            return JSONResponse(status_code=status, content=result)
        return result

    def _probe_media_libraries(self, server_type: Optional[str] = None,
                               host: Optional[str] = None, apikey: Optional[str] = None,
                               library_filter: Optional[str] = None) -> Dict[str, Any]:
        """同步探测媒体库清单（`/media-libraries` 的实现；不碰索引缓存）。

        `apikey` 参数**保留但不再使用**：接口层不传客户端给的值（见 `api_media_libraries()`
        的说明），旧调用方也传不进来 —— 这里只为了不破坏信号与既有单测的调用形状。
        校验失败时在返回体里带 `_status`，由接口层转成真 4xx。
        """
        kind, cur_host, cur_key = self._media_conn()
        want = emby.normalize_server_type(server_type) if str(server_type or "").strip() else kind
        resolved = emby.resolve_server_type(want)
        raw_host = str(host or "").strip()
        issue = emby.host_issue(raw_host)
        if issue:
            return {
                "success": False, "ready": False, "serverType": resolved, "libraries": [],
                "_status": 400,
                "message": f"媒体服务器地址不合规（{issue}）：请填形如 http://emby.example:8096 的地址",
            }
        if raw_host and not emby.same_host(raw_host, cur_host, want):
            # 已保存的 host 是唯一可信目标：对不上就不发请求，已保存的密钥一步都不出网
            return {
                "success": False, "ready": False, "serverType": resolved, "libraries": [],
                "_status": 400,
                "message": ("还没有可用的已保存地址：请先保存媒体服务器地址与密钥，"
                            "「读取媒体库」不会带着密钥去探测未保存的主机"
                            if not str(cur_host or "").strip() else
                            "地址与已保存的配置不一致：请先点「保存修改」，"
                            "「读取媒体库」只会用已保存的地址与密钥"),
            }
        use_host = cur_host or raw_host
        use_key = cur_key
        use_filter = (str(library_filter).strip() if library_filter is not None
                      else self._media_library_filter)
        if not use_host or not use_key:
            return {
                "success": False,
                "ready": False,
                "serverType": resolved,
                "libraries": [],
                "message": "媒体服务器未配置：请填地址与 API 密钥，或复用 MoviePilot 媒体服务器",
            }
        try:
            library = emby.EmbyLibrary(emby.normalize_host(use_host, want), use_key,
                                       server_type=want, library_filter=use_filter)
            rows = library.list_libraries()
        except Exception as error:
            logger.error(f"AVHelper 探测媒体库失败：{error}")
            return {"success": False, "ready": False, "serverType": resolved, "libraries": [],
                    "message": f"探测媒体库失败：{str(error)[:120]}"}
        return {
            "success": True,
            "ready": bool(rows),
            "serverType": library.server_type,
            "libraries": rows,
            "message": "" if rows else "没有读到媒体库：请检查地址、密钥与类型（或服务器上确实没有库）",
        }

    def _current_javdb_session(self) -> Dict[str, Any]:
        """用户状态可以来自官网。写入 App 凭据时仍只允许 CLI 复核。"""
        cli = self.cli()
        saved = javdbweb.has_session()
        if saved:
            web = javdbweb.check(self._javdb_proxy())
            if web.get("logged_in"):
                clear_javdb_auth_expired()
            return web
        return cli.auth_check()

    def _check_javdb_auth(self, fresh: bool = False) -> Dict[str, Any]:
        """检测当前官网或 App 登录态（默认 60s 内存缓存，`fresh=True` 强制实测）。"""
        now = time.time()
        cli = self.cli()
        state_of = getattr(cli, "state", None)
        state_of = state_of if callable(state_of) else (lambda: {})
        stamp, cached = getattr(self, "_javdb_auth_cache", (0.0, {}))
        if (
            not fresh
            and stamp
            and now - stamp < JAVDB_AUTH_TTL
            and isinstance(cached, dict)
            and cached
            and not (cached.get("logged_in") and cli.auth_expired())
        ):
            return dict(cached)

        res = self._current_javdb_session()
        checked_at = int(time.time())
        reason = str(res.get("reason") or "")
        logged_in = bool(res.get("logged_in"))
        javdb_ready = reason not in ("bin_missing", "permission_denied")
        unknown = not logged_in and javdb_ready and reason != "auth_expired"
        detail = str(res.get("detail") or "").strip()
        if logged_in:
            self.drop_fail_cache()
            message = "JavDB 官网已登录" if res.get("source") == "web" else "JavDB 已登录"
        elif not javdb_ready:
            message = "javdb 二进制未就绪"
        elif reason == "auth_expired":
            message = "JavDB 未登录或登录已失效，请使用图形验证码登录"
        else:
            message = res.get("message") or javdbauth.MESSAGES.get(reason) or "暂时无法确认 JavDB 登录态，请稍后重新检测。"
        out = {
            "success": not unknown,
            "reason": reason,
            "source": res.get("source", "app"),
            "logged_in": logged_in,
            "javdb_ready": javdb_ready,
            "checked_at": checked_at,
            "message": message,
            "detail": detail,
            # 失败快照（报告 §7 的观测点）：哪条命令被拒、冷却剩多少、是否被当成登录失效
            "client": state_of(),
        }
        if logged_in:
            # 0.8.5 的 `auth check` 会输出 `ok\t<user_id>\t<username>`（见 `JavdbClient.auth_check`）
            user_id = int(res.get("user_id") or 0)
            username = str(res.get("username") or "")
            if user_id or username:
                out["user_id"] = user_id
                out["username"] = username
        self._javdb_auth_cache = (0.0, {}) if unknown else (time.time(), dict(out))
        return out

    async def api_javdb_auth(self, request: Request, fresh: int = 0) -> Dict[str, Any]:
        """`GET / POST /javdb/auth`：检测 JavDB 登录态。"""
        force = (str(getattr(request, "method", "GET") or "GET").upper() == "POST") or bool(
            to_int(fresh) or to_int(request.query_params.get("fresh"))
        )
        return await asyncio.to_thread(self._check_javdb_auth, force)

    def _javdb_proxy(self, proxy: str = "") -> str:
        """登录相关请求实际用的代理：请求体草稿优先，其次已保存配置。"""
        return str(proxy or "").strip() or str(self._proxy or "")

    def _javdb_probe_client(self, proxy: str = "") -> JavdbClient:
        """按草稿代理取客户端，**不写回** `self._client`（代理还没保存，不能改运行期配置）。"""
        cli = self.cli()
        value = self._javdb_proxy(proxy)
        if value and str(getattr(cli, "proxy", "") or "") != value:
            return JavdbClient(bin_path=getattr(cli, "bin_path", None), proxy=value)
        return cli

    def _auth_snapshot(self, message: str, detail: str = "", *, user_id: int = 0,
                       username: str = "") -> Dict[str, Any]:
        """写进程内登录态快照（界面不必再手动点一次检测），并返回同一份 payload。"""
        out = {
            "success": True,
            "logged_in": True,
            "javdb_ready": True,
            "checked_at": int(time.time()),
            "message": message,
            "detail": str(detail or ""),
        }
        if user_id or username:
            out["user_id"] = int(user_id or 0)
            out["username"] = str(username or "")
        self._javdb_auth_cache = (time.time(), dict(out))
        return out

    def _activate_app(self) -> bool:
        """仅在 App 登录成功后切换来源，清除之前的临时官网路由。"""
        try:
            javdbweb.deactivate()
        except OSError:
            logger.warning("AVHelper 无法停用旧的 JavDB 网页会话，请检查数据目录写入权限")
            return False
        if isinstance(self.cli(), JavdbClient):
            self.cli().use_app()
        return True

    def _login_javdb(self, username: str, password: str,
                     auto_relogin: Optional[bool] = None, proxy: str = "") -> Dict[str, Any]:
        """命令行账号登录（`javdb auth login` 回退分支），并刷新进程内登录态缓存。

        请求体可选带 `proxy` 草稿：用户在设置台改了代理还没保存时，也能用这一份实际生效的
        代理立刻登录，省掉先保存再登录的两步。
        """
        result = self._javdb_probe_client(proxy).auth_login(
            username, password, auto_relogin=auto_relogin,
        )
        if result.get("ok") and result.get("logged_in"):
            if not self._activate_app():
                return {"ok": False, "reason": "write_failed", "message": "无法切换到 App，请检查数据目录写入权限。"}
            # 登录成功即清掉既有 `fail:` 负缓存，并写入最新登录态快照
            self.drop_fail_cache()
            self._auth_snapshot("JavDB 登录成功", str(result.get("detail") or ""))
        return result

    def _login_javdb_captcha(self, username: str, password: str, captcha_key: str, code: str,
                             auto_relogin: Optional[bool] = None,
                             proxy: str = "") -> Dict[str, Any]:
        """官网验证码独立复核和保存。App 验证码换取 token 后写入 auth.json 并运行 auth check。

        复核不过就把 `auth.json` 还原成写之前的样子（不能因为一次失败把原本能用的登录态换掉）；
        复核通过才算成功，并清负缓存、刷新登录态快照。
        """
        if captcha_key.startswith(javdbweb.KEY_PREFIX):
            result = javdbweb.login(username, password, captcha_key, code, self._javdb_proxy(proxy))
            if not result.get("ok"):
                return result
            self.drop_fail_cache()
            clear_javdb_auth_expired()
            out = self._auth_snapshot("JavDB 官网已登录", username=username)
            out.update(ok=True, source="web")
            self._javdb_auth_cache = (time.time(), dict(out))
            return out
        host = str(getattr(self, "_javdb_captcha_host", "") or "")
        result = javdbauth.login(
            username, password, captcha_key, code, proxy=self._javdb_proxy(proxy), host=host,
        )
        if not result.get("ok"):
            reason = str(result.get("reason") or "login_failed")
            detail = javdbauth.redact(result.get("detail"), password)
            logger.warning(f"AVHelper JavDB 验证码登录失败（{reason}）：{detail}")
            return {"success": False, "ok": False, "logged_in": False, "reason": reason,
                    "message": javdbauth.message_for(reason, detail), "detail": detail}
        token = str(result.get("token") or "")
        user_id, account = javdbauth.user_from_token(token)
        account = account or str(username or "").strip()
        target = javdbauth.auth_path()
        before = javdbauth.snapshot(target)
        try:
            javdbauth.write_auth(target, user_id, account, token, password=password)
        except OSError as error:
            detail = javdbauth.redact(f"写入 {target} 失败：{error}", password, token)
            logger.warning(f"AVHelper JavDB 登录态写入失败：{detail}")
            return {"success": False, "ok": False, "logged_in": False, "reason": "write_failed",
                    "message": javdbauth.message_for("write_failed", detail), "detail": detail}
        check = self._javdb_probe_client(proxy).auth_check()
        if not check.get("logged_in"):
            javdbauth.restore(target, before)
            detail = javdbauth.redact(
                str(check.get("detail") or check.get("reason") or "javdb auth check 未通过"),
                password, token,
            )
            if check.get("reason") == "upgrade_required":
                return {"ok": False, "reason": "upgrade_required", "detail": detail}
            logger.warning(f"AVHelper JavDB 登录态复核未通过（已还原 auth.json）：{detail}")
            return {"success": False, "ok": False, "logged_in": False, "reason": "write_failed",
                    "message": javdbauth.message_for("write_failed", detail), "detail": detail}
        if not self._activate_app():
            javdbauth.restore(target, before)
            return {"ok": False, "reason": "write_failed", "message": "无法切换到 App，请检查数据目录写入权限。"}
        if isinstance(auto_relogin, bool):
            self._javdb_probe_client(proxy).set_auto_relogin(auto_relogin)
        self.drop_fail_cache()
        clear_javdb_auth_expired()
        out = self._auth_snapshot("JavDB 登录成功", f"登录态已写入 {target}",
                                  user_id=user_id, username=account)
        out["ok"] = True
        return out

    def _import_javdb_token(self, token: str, auto_relogin: Optional[bool] = None,
                            proxy: str = "") -> Dict[str, Any]:
        """粘贴 token 导入（与验证码登录共用写盘器与复核）：写前粗检 JWT，复核失败还原。"""
        value = str(token or "").strip()
        if not value:
            return {"success": False, "ok": False, "logged_in": False, "reason": "invalid_input",
                    "message": "请粘贴 JavDB 登录 token", "detail": ""}
        if not javdbauth.is_jwt(value):
            return {"success": False, "ok": False, "logged_in": False, "reason": "invalid_token",
                    "message": javdbauth.message_for("invalid_token"), "detail": ""}
        user_id, account = javdbauth.user_from_token(value)
        target = javdbauth.auth_path()
        before = javdbauth.snapshot(target)
        try:
            javdbauth.write_auth(target, user_id, account, value)
        except OSError as error:
            detail = javdbauth.redact(f"写入 {target} 失败：{error}", value)
            logger.warning(f"AVHelper JavDB token 写入失败：{detail}")
            return {"success": False, "ok": False, "logged_in": False, "reason": "write_failed",
                    "message": javdbauth.message_for("write_failed", detail), "detail": detail}
        check = self._javdb_probe_client(proxy).auth_check()
        if not check.get("logged_in"):
            javdbauth.restore(target, before)
            detail = javdbauth.redact(
                str(check.get("detail") or check.get("reason") or "javdb auth check 未通过"), value,
            )
            if check.get("reason") == "upgrade_required":
                return {"success": False, "ok": False, "logged_in": False, "reason": "upgrade_required",
                        "message": javdbauth.message_for("upgrade_required"), "detail": detail}
            logger.warning(f"AVHelper JavDB token 复核未通过（已还原 auth.json）：{detail}")
            return {"success": False, "ok": False, "logged_in": False, "reason": "invalid_token",
                    "message": f"{javdbauth.message_for('invalid_token')}复核未通过：{detail}",
                    "detail": detail}
        if not self._activate_app():
            javdbauth.restore(target, before)
            return {"success": False, "ok": False, "logged_in": False, "reason": "write_failed",
                    "message": "无法切换到 App，请检查数据目录写入权限。"}
        if isinstance(auto_relogin, bool):
            self._javdb_probe_client(proxy).set_auto_relogin(auto_relogin)
        self.drop_fail_cache()
        clear_javdb_auth_expired()
        out = self._auth_snapshot("JavDB 登录成功", f"登录态已写入 {target}",
                                  user_id=user_id, username=account)
        out["ok"] = True
        return out

    def _fetch_javdb_captcha(self, proxy: str = "", source: str = "") -> Dict[str, Any]:
        """取一张验证码并记住发图的 host（登录必须回到同一个 host）。"""
        value = self._javdb_proxy(proxy)
        cli = self.cli()
        same_route = isinstance(cli, JavdbClient) and cli.proxy == value
        if source not in ("", "web", "app"):
            return {"success": False, "reason": "invalid_input", "message": "请选择官网或 App 验证码。"}
        use_web = source == "web" or (not source and same_route and cli.prefer_web())
        result = {} if use_web else javdbauth.captcha(proxy=value)
        if use_web or (not source and result.get("reason") == "upgrade_required"):
            if not use_web and same_route:
                cli.use_web_temporarily()
            web = javdbweb.captcha(value)
            if web.get("ok"):
                return {"success": True, **{k: web[k] for k in ("captchaKey", "image", "expiresIn", "host", "source")}}
            prefix = "" if source == "web" else "JavDB App 要求升级，官网取图也未完成。"
            return {"success": False, "reason": web["reason"], "source": "web",
                    "message": prefix + web["message"],
                    "detail": web["detail"]}
        if result.get("ok"):
            self._javdb_captcha_host = str(result.get("host") or "")
            return {
                "success": True,
                "captchaKey": result.get("captchaKey"),
                "image": result.get("image"),
                "expiresIn": int(result.get("expiresIn") or javdbauth.CAPTCHA_TTL),
                "host": self._javdb_captcha_host,
            }
        reason = str(result.get("reason") or "protocol")
        detail = javdbauth.redact(result.get("detail"))
        logger.warning(f"AVHelper JavDB 取验证码失败（{reason}）：{detail}")
        return {"success": False, "reason": reason,
                "message": javdbauth.message_for(reason, detail), "detail": detail}

    @staticmethod
    async def _javdb_body(request: Request) -> Dict[str, Any]:
        """读 JSON 请求体；读不到/不是对象一律当空对象（端点自己判缺字段）。"""
        try:
            body = await request.json()
        except Exception:
            body = {}
        return body if isinstance(body, dict) else {}

    @staticmethod
    def _pick_bool(value: Any) -> Optional[bool]:
        """可选布尔：`None` 保持 `None`（不动 CLI 配置），字符串也认。"""
        if isinstance(value, bool):
            return value
        if value is None:
            return None
        return str(value).strip().lower() in ("1", "true", "yes", "on")

    async def api_javdb_captcha(self, request: Request) -> Dict[str, Any]:
        """`POST /javdb/captcha`：取一张图形验证码（不缓存、不落盘、不做 OCR）。"""
        body = await self._javdb_body(request)
        proxy = str(body.get("proxy") or "").strip()
        source = str(body.get("source") or "").strip()
        return await asyncio.to_thread(self._fetch_javdb_captcha, proxy, source)

    async def api_javdb_token(self, request: Request) -> Dict[str, Any]:
        """`POST /javdb/token`：粘贴 token 导入（高级回退；与验证码登录共用写盘器）。"""
        body = await self._javdb_body(request)
        token = str(body.get("token") or "")
        proxy = str(body.get("proxy") or "").strip()
        auto_relogin = self._pick_bool(body.get("autoRelogin"))
        return await asyncio.to_thread(self._import_javdb_token, token, auto_relogin, proxy)

    async def api_javdb_login(self, request: Request) -> Dict[str, Any]:
        """`POST /javdb/login`：登录 JavDB（密码绝不落日志/配置/响应）。

        请求体带 `captchaKey` + `captcha` 时走两步验证码登录（JavDB 现在强制要求）；
        两个字段都不带时**保持旧行为**（`javdb auth login` 回退分支），旧前端与旧单测不受影响。
        """
        body = await self._javdb_body(request)
        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")
        auto_relogin = self._pick_bool(body.get("autoRelogin"))
        proxy = str(body.get("proxy") or "").strip()
        captcha_key = str(body.get("captchaKey") or "").strip()
        captcha_code = str(body.get("captcha") or "").strip()
        if "captchaKey" in body or "captcha" in body:
            if not captcha_key or not captcha_code:
                # 只带一半时绝不能落到 CLI 分支：那会把「验证码过期」误报成账号密码问题
                return {"success": False, "ok": False, "logged_in": False,
                        "reason": "invalid_captcha",
                        "message": "验证码不完整，请点「换一张」重新取图后再登录",
                        "detail": ""}
        if not username or not password:
            # 空入参在端点就拦住：不白跑一次工作线程，也不让子进程带着空口令启动
            return {"success": False, "ok": False, "logged_in": False,
                    "reason": "invalid_input",
                    "message": "请填写账号和密码", "detail": "请填写账号和密码"}
        if captcha_key and captcha_code:
            result = await asyncio.to_thread(
                self._login_javdb_captcha, username, password, captcha_key, captcha_code,
                auto_relogin, proxy,
            )
        else:
            result = await asyncio.to_thread(
                self._login_javdb, username, password, auto_relogin, proxy,
            )
        if result.get("ok") and result.get("logged_in"):
            out = {
                "success": True,
                "ok": True,
                "logged_in": True,
                "javdb_ready": True,
                "checked_at": int(result.get("checked_at") or time.time()),
                "message": "JavDB 官网已登录" if result.get("source") == "web" else "JavDB 登录成功",
                "detail": str(result.get("detail") or ""),
            }
            for key in ("user_id", "username", "source"):
                if result.get(key):
                    out[key] = result[key]
            return out
        detail = str(result.get("detail") or "").strip()
        reason = str(result.get("reason") or "login_failed")
        return {
            "success": False,
            "ok": False,
            "logged_in": False,
            "reason": reason,
            "message": result.get("message") or javdbauth.message_for(reason, detail),
            "detail": detail,
        }

    def api_library(self, fresh: int = 0) -> Dict[str, Any]:
        """`/library`：已入库的番号（Emby 库实时列表）。"""
        if fresh:
            try:
                self.emby().invalidate()
            except Exception as error:
                logger.error(f"AVHelper 丢弃 Emby 索引缓存失败：{error}")
            self.film_cache_forget()
        try:
            items = self._library_items()
            if items:
                librarysubs.annotate(self, items)
        except Exception as error:
            logger.error(f"AVHelper 组装已入库列表失败：{error}")
            return {"success": False, "message": "已入库列表读取失败", "items": [], "total": 0}
        if not items:
            ready = False
            try:
                ready = bool(self.emby().ready())
            except Exception:
                ready = False
            return {"success": True, "items": [], "total": 0, "libraryReady": ready}
        return {"success": True, "items": items, "total": len(items), "libraryReady": True}

    def api_pt_square(self, site: str = "", kind: str = "all", ai: int = 0, cnsub: int = 0,
                      res4k: int = 0, free: int = 0, libFilter: str = "all",
                      keyword: str = "", page: int = 1, fresh: int = 0,
                      include_pack: int = 0) -> Dict[str, Any]:
        """`GET /pt-square`：PT 广场一页（成人区最新发布，按番号聚合后的卡片墙）。"""
        try:
            return ptsquare.square_payload(
                self,
                site=site,
                kind=kind,
                ai=bool(to_int(ai)),
                cnsub=bool(to_int(cnsub)),
                res4k=bool(to_int(res4k)),
                free=bool(to_int(free)),
                lib_filter=libFilter,
                keyword=keyword,
                page=to_int(page) or 1,
                fresh=bool(to_int(fresh)),
                include_pack=bool(to_int(include_pack)),
            )
        except Exception as error:
            logger.error(f"AVHelper PT 广场读取失败：{error}")
            return {"success": False, "sites": [], "site": "", "items": [], "page": 1,
                    "hasMore": False, "cachedAt": "",
                    "message": f"PT 广场读取失败：{str(error)[:160]}"}

    async def api_pt_square_download(self, request: Request) -> Dict[str, Any]:
        """`POST /pt-square/download`：用服务端票据直接提交下载（票据过期要求刷新列表）。"""
        payload = await self._json_body(request)
        token = str(payload.get("token") or "").strip()
        if not token:
            return {"success": False, "ok": False, "message": "缺少下载票据，请刷新列表重试"}
        ticket = ptsquare.take_ticket(token)
        if not ticket:
            return {"success": False, "ok": False, "expired": True, "message": "票据已过期，请更新此组资源后重新选择"}
        result = await asyncio.to_thread(
            self.engine.download_direct,
            ticket,
            wash_mode=wash_mode_of(payload.get("washMode")),
            image_base=str(request.base_url).rstrip("/"),
            delivery=delivery_override(payload),
        )
        message = str(result.get("message") or "")
        if result.get("ok"):
            message += self._duplicate_note(result.get("number"))
        return {
            "success": bool(result.get("ok")),
            "ok": bool(result.get("ok")),
            "message": message,
            "hash": result.get("hash"),
            "downloader": result.get("downloader"),
            "number": result.get("number"),
            "site": result.get("site"),
            "spec": result.get("spec"),
            "queue": await self._queue_snapshot(),
        }

    def api_img(
        self,
        request: Request,
        url: str = "",
        emby: str = "",
        emby_person: str = "",
        type: str = "Primary",
        e: str = "",
        s: str = "",
        brand: str = "",
    ) -> Response:
        """图片代理：白名单内 URL（XOR 解包）与媒体服务器原图直取。

        三条硬约束（两条性能、一条安全）：

        1. **缓存命中时不读盘**：先拿一次 `imgproxy.cached_etag()`（内部只有一次 `os.stat()`），
           `If-None-Match` 命中就直接回 304 —— 0 字节文件读取、0 次 SHA1。以前每次都要把
           整张图读进内存再算摘要，切一次栏重挂视图就是几十 MB 的无用读盘；
        2. **分级 `Cache-Control`**：图床 URL 图内容不可变（同一 URL 永远同一张图）→
           `max-age=86400`，浏览器 24 小时内本地直取、切栏 0 请求；媒体库原图会因
           「重刷元数据」换封面 → 保持 `no-cache`，靠轻量 stat ETag 做协商，
           `imgproxy.forget_emby()` 删文件后 ETag 立刻变，绝不会把旧图当成新的；
        3. **`?emby=` 带短期签名**（M-4 方案 c，`imgsign.py`）：这条分支能取媒体服务器里
           **任意条目**的原图（不只 AV 库），而端点匿名。校验顺序是
           「id 形状 → type 白名单 → 签名 → 限流 → 304 探针 → 回源」：
           非法 id/type 仍是 404、没签名一律 403，签名与限流都排在 304 探针**之前**，
           否则 ETag 就成了「这张图存不存在」的无凭据预言机，浏览器缓存也会继续供图。

        `e` / `s` 是签名参数（`e`=过期秒，`s`=签名），由 `emby_image_url()` 生成，
        前端从不自己拼 `?emby=` 地址。

        取不到图时的错误分档（1.1.7）：上游瞬断重试耗尽 → **502**；上游真没有 / 白名单外 /
        非法入参 → **404**；签名过期 → **403**；限流与并发槽满 → **429**。后三者与 502 都带
        `Cache-Control: no-store`，前端 `Thumb.vue` 据此决定「退避重试」还是「直接放弃」。
        """
        if brand == "avh2":
            return Response(content=self._brand, media_type="image/svg+xml",
                            headers={"Cache-Control": "public, max-age=86400",
                                     "Content-Security-Policy": "default-src 'none'"})
        target = str(emby_person or emby or "").strip()
        kind = ""
        if target:
            if not imgproxy.image_id_ok(target):
                return _img_refusal(404, "invalid image id", **{"Cache-Control": "no-store"})
            kind = imgproxy.normalize_image_type(type)
            if not kind:
                return _img_refusal(404, "invalid image type", **{"Cache-Control": "no-store"})
            if not imgsign.verify(target, kind, e, s):
                self._note_img_sign_failure()
                return _img_refusal(403, "image signature invalid or expired",
                                    **{"Cache-Control": "no-store"})
            cache_control = "public, no-cache"
        else:
            cache_control = "public, max-age=86400"
        # 限流排在 304 探针之前：被限的请求一张图也不该拿到（既包括字节，也包括「缓存里有」这个事实）。
        allowed, retry_after = self.img_gate().allow(_client_ip(request))
        if not allowed:
            return _img_refusal(429, "too many image requests",
                                **{"Retry-After": str(retry_after), "Cache-Control": "no-store"})
        # 先做一次纯 stat 探针：命中就 304 收工，连图都不读（热路径的主体）。
        disk_etag = imgproxy.cached_etag(url="" if target else url, emby_id=target, img_type=kind)
        if disk_etag and _etag_matches(request, disk_etag):
            return Response(status_code=304, headers={
                "Cache-Control": cache_control,
                "ETag": disk_etag,
                **IMG_RESPONSE_HEADERS,
            })

        def _fetch() -> Optional[bytes]:
            """真正的取图（缓存未命中时才会出网）。"""
            if not target:
                # 先清掉本线程上一次的结论：`fetch()` 被替身换掉时也能落回 404 而不是误报 502。
                imgproxy.clear_fetch_error()
                return imgproxy.fetch(url or "", proxy=self._proxy)
            server_type, host, apikey = self._media_conn()
            if not (host and apikey):
                return None
            return imgproxy.emby_image(host, apikey, target, kind, server_type=server_type)

        retry_primary = False
        if disk_etag is None:
            # 回源段才占并发槽（命中磁盘缓存的一律不占）；拿不到槽就 429，不排队等。
            with self.img_gate().slot() as slot:
                if not slot:
                    return _img_refusal(429, "too many concurrent image fetches",
                                        **{"Retry-After": "1", "Cache-Control": "no-store"})
                blob = _fetch()
                if blob is None and not target:
                    thumb = imgproxy.cover_thumbnail(url or "")
                    if thumb:
                        retry_primary = imgproxy.last_fetch_error() == imgproxy.FETCH_UPSTREAM_ERROR
                        preview = imgproxy.fetch(thumb, proxy=self._proxy)
                        if preview is not None:
                            # 竖图只缓存到自己的地址，主源恢复后仍可取回高清封面。
                            return Response(content=preview, media_type=imgproxy.media_type(preview),
                                            headers={"Cache-Control": "no-store", **IMG_RESPONSE_HEADERS})
        else:
            blob = _fetch()
        if blob is None:
            # 错误分档（1.1.7）：上游瞬断重试耗尽回 502，前端据此自动退避重试；
            # 真失败（白名单外 / 上游 404 / 非法入参）仍是 404，前端不白重试。
            if not target and (retry_primary or imgproxy.last_fetch_error() == imgproxy.FETCH_UPSTREAM_ERROR):
                return _img_refusal(502, "upstream image fetch failed",
                                    **{"Cache-Control": "no-store"})
            return _img_refusal(404, "image not found", **{"Cache-Control": "no-store"})
        # 落盘之后再看一次 stat：命中缓存时它与上面的探针一致；首次抓取也能直接给出同口径 ETag。
        etag = imgproxy.cached_etag(
            url="" if target else url, emby_id=target, img_type=kind,
        ) or f'"{hashlib.sha1(blob).hexdigest()[:16]}"'
        headers = {"Cache-Control": cache_control, "ETag": etag, **IMG_RESPONSE_HEADERS}
        if _etag_matches(request, etag):
            return Response(status_code=304, headers=headers)
        return Response(content=blob, media_type=imgproxy.media_type(blob), headers=headers)

    def img_gate(self) -> imgproxy.ImageGate:
        """`/img` 的准入闸门（懒建；`init_plugin()` 按配置重建，不跑 `init_plugin()` 的单测也能用）。"""
        gate = getattr(self, "_img_gate_obj", None)
        if not isinstance(gate, imgproxy.ImageGate):
            gate = imgproxy.ImageGate()
            self._img_gate_obj = gate
        return gate

    def _note_img_sign_failure(self) -> None:
        """签名失败日志节流（每分钟至多一条）：没有它，封面变占位时根本无从排障。

        **不打 IP、不打 id**：这条日志会进容器日志，而 item id 泄露正是签名要治的问题。
        """
        now = time.monotonic()
        if now - float(getattr(self, "_img_sign_warned", 0.0) or 0.0) < 60:
            return
        self._img_sign_warned = now
        logger.warning("AVHelper /img 的 ?emby= 签名无效或已过期（封面会显示占位，刷新页面即恢复）")

    # ---------- API：收藏 / 订阅 / 任务 / 通知 ----------

    async def api_favs(self, request: Request) -> Dict[str, Any]:
        """收藏演员：GET 列表、POST 新增、DELETE 取消。

        `POST` 收到空的 `zh` 时先按内存映射表兜底再落库：`actor_fav` 的冲突更新是
        `zh=excluded.zh`，空串会把已存的中文名一起清掉。
        """
        if request.method == "POST":
            payload = await self._json_body(request)
            name = str(payload.get("name") or "").strip()
            if not name:
                return {"success": False, "message": "缺少演员名"}
            zh = str(payload.get("zh") or "").strip() or self.actor_zh(name)
            await asyncio.to_thread(
                self.store.fav_add,
                name,
                zh,
                str(payload.get("avatar") or ""),
            )
            favs = await asyncio.to_thread(self._enriched_favs)
            return {"success": True, "favs": favs, "message": f"已收藏 {name}"}
        if request.method == "DELETE":
            name = str(request.query_params.get("name") or "").strip()
            if not name:
                return {"success": False, "message": "缺少演员名"}
            await asyncio.to_thread(self.store.fav_del, name)
            favs = await asyncio.to_thread(self._enriched_favs)
            return {"success": True, "favs": favs, "message": f"已取消收藏 {name}"}
        return {"success": True, "favs": await asyncio.to_thread(self._enriched_favs)}

    async def api_aliases(self, request: Request) -> Dict[str, Any]:
        """演员自定义备注：GET 全表、POST 写一位。"""
        if request.method == "POST":
            payload = await self._json_body(request)
            name = str(payload.get("name") or "").strip()
            if not name:
                aliases = await asyncio.to_thread(self.store.alias_map)
                return {"success": False, "message": "缺少演员名", "aliases": aliases}
            alias = str(payload.get("alias") or "").strip()
            await asyncio.to_thread(self.store.alias_set, name, alias)
            action = f"已保存备注 {alias}" if alias else f"已清除备注 {name}"
            aliases = await asyncio.to_thread(self.store.alias_map)
            return {"success": True, "aliases": aliases, "message": action}
        return {"success": True, "aliases": await asyncio.to_thread(self.store.alias_map)}

    def _subscription_rule(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """在同一份历史候选上重算，不创建任务、不发请求，也不写默认规则。"""
        sid = str(payload.get("id") or "")
        sub = next((s for s in self.store.sub_list() if str(s["id"]) == sid), None)
        if not sub or not isinstance(payload.get("rule"), dict):
            return {"success": False, "message": "订阅已移除或规则无效"}
        before = merge_rule(sub["rule"])
        proposed = merge_rule({**before, **payload["rule"]})
        if payload["action"] == "update":
            if not self.store.sub_update_rule(sub["id"], proposed):
                return {"success": False, "message": "订阅不存在"}
            return {"success": True, "subs": self.store.sub_list()}
        rows = self.store.sub_samples(sub["type"], sub["name"])

        def evaluate(rule):
            reasons = {}
            passed = 0
            picks = []
            for sample in rows:
                choices = []
                for original in sample:
                    item = dict(original)
                    item["pref"] = item.get("site") in (rule.get("prefSites") or [])
                    if (item.get("src") == "PT" and rule.get("sites")
                            and item.get("site") not in rule["sites"]):
                        reasons["站点未选"] = reasons.get("站点未选", 0) + 1
                        continue
                    choices.append(item)
                ranked = scoring.rank_candidates(choices, rule)
                pt_hit = any(c.get("src") == "PT" and c.get("pass") for c in ranked)
                if rule.get("btMode") == "always":
                    active = [c for c in ranked if c.get("src") == "PT" or c.get("sourceType") == "external_bt"]
                elif pt_hit or not rule.get("btFallback"):
                    active = [c for c in ranked if c.get("src") == "PT"]
                else:
                    active = ranked
                if len(active) < len(ranked):
                    reasons["未启用此 BT 来源"] = reasons.get("未启用此 BT 来源", 0) + len(ranked) - len(active)
                    ranked = scoring.rank_candidates(active, rule)
                for cand in ranked:
                    if cand.get("pass"):
                        passed += 1
                        if cand.get("picked"):
                            picks.append(" · ".join(str(cand.get(k) or "") for k in ("site", "spec", "size")))
                        continue
                    for bit in cand.get("breakdown", "").split(" · "):
                        if "✗" in bit:
                            reasons[bit] = reasons.get(bit, 0) + 1
            return {"passed": passed, "reasons": reasons, "pick": next(iter(picks), "")}

        return {"success": True, "total": sum(map(len, rows)),
                "before": evaluate(before), "after": evaluate(proposed)}

    async def api_subs(self, request: Request) -> Dict[str, Any]:
        """订阅：GET 列表、POST 新增、DELETE 删除。"""
        if request.method == "POST":
            payload = await self._json_body(request)
            if payload.get("action") in ("preview", "update"):
                return await asyncio.to_thread(self._subscription_rule, payload)
            sub_type = str(payload.get("type") or "actor")
            name = str(payload.get("name") or "").strip()
            if sub_type not in ("actor", "number") or not name:
                return {"success": False, "message": "订阅参数不完整"}
            rule = merge_rule({**self.global_rule(), **(payload.get("rule") or {})})
            await asyncio.to_thread(self.store.sub_add, sub_type, name, rule)
            if sub_type == "actor":
                # 订阅演员会顺带收藏：中文名同样按映射表兜底，空串会清掉已存的名字。
                await asyncio.to_thread(self.store.fav_add, name, self.actor_zh(name), "")
            subs = await asyncio.to_thread(self.store.sub_list)
            return {"success": True, "subs": subs, "message": f"已订阅 {name}"}
        if request.method == "DELETE":
            sid = str(request.query_params.get("id") or "")
            if not sid.isdigit():
                return {"success": False, "message": "订阅 id 无效"}
            await asyncio.to_thread(self.store.sub_del, int(sid))
            subs = await asyncio.to_thread(self.store.sub_list)
            return {"success": True, "subs": subs, "message": "已取消订阅"}
        return {"success": True, "subs": await asyncio.to_thread(self.store.sub_list)}

    def api_tasks(self) -> Dict[str, Any]:
        """任务列表 + 下载队列（均补上轻量读侧投影）。"""
        tasks = self.engine.task_list()
        queue = self.engine.queue(fresh=True)
        try:
            self.fill_posters(tasks, queue)
        except Exception as error:
            logger.error(f"AVHelper 补任务封面失败：{error}")
        return {"success": True, "tasks": public_tasks(tasks), "queue": queue}

    async def api_rule(self, request: Request) -> Dict[str, Any]:
        """全局默认规则：GET 读取、POST 保存。"""
        if request.method == "POST":
            payload = await self._json_body(request)
            patch = dict(payload.get("rule") or {})
            merged_input = {**self.global_rule(), **patch}
            binding_keys = ("mpDirectory", "avDownloadSubdir", "avLibrarySubdir")
            if any(key in patch for key in binding_keys):
                try:
                    mpdirs.validate_binding(mpdirs.rule_binding(merged_input))
                except mpdirs.BindingError as error:
                    return {"success": False, "message": str(error), "rule": self.global_rule()}
            rule = merge_rule(merged_input)
            if any(key in patch for key in binding_keys):
                try:
                    dirs = mpdirs.load_directories()
                    hints = self._storage_hints(rule, self.organizer().raw_settings())
                    resolved = mpdirs.resolve_for_rule(rule, directories=dirs, hint_paths=hints)
                except Exception:
                    resolved = {}
                if resolved.get("mode") == "explicit" and resolved.get("error") and not pick_bool(
                        rule.get("advancedPaths"), False):
                    return {
                        "success": False,
                        "message": mpdirs.error_message(resolved.get("error")),
                        "binding": mpdirs.public_binding(resolved),
                        "rule": self.global_rule(),
                    }
            await asyncio.to_thread(self.store.kv_set, GLOBAL_RULE_KEY, rule)
            return {"success": True, "rule": self.global_rule(), "message": "默认规则已保存"}
        return {"success": True, "rule": self.global_rule()}

    def _storage_hints(self, rule: Dict[str, Any], stored_org: Dict[str, Any]) -> List[str]:
        """自动匹配/推荐目录时使用的旧路径线索（不改变旧配置）。"""
        hints: List[str] = []
        for item in [rule.get("savePath")]:
            text = str(item or "").strip()
            if text and text not in hints:
                hints.append(text)
        if isinstance(stored_org, dict):
            for item in [stored_org.get("library_dir"), *(stored_org.get("incoming_dirs") or [])]:
                text = str(item or "").strip()
                if text and text not in hints:
                    hints.append(text)
        return hints

    def _storage_payload(self, *, rule: Optional[Dict[str, Any]] = None,
                         dirs: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """存储与目录页/API 的统一返回：MP 目录清单 + 绑定推导 + 整理设置摘要。"""
        rule = rule if isinstance(rule, dict) else self.global_rule()
        dirs = dirs if isinstance(dirs, list) else mpdirs.load_directories()
        organizer = self.organizer()
        try:
            stored_org = organizer.raw_settings()
        except Exception:
            stored_org = organizer.settings()
        try:
            effective_org = organizer.settings()
        except Exception:
            effective_org = stored_org
        hints = self._storage_hints(rule, stored_org)
        resolved = mpdirs.resolve_for_rule(rule, directories=dirs, hint_paths=hints)
        recommended = mpdirs.resolve_for_rule(
            {
                "mpDirectory": "auto",
                "avDownloadSubdir": rule.get("avDownloadSubdir"),
                "avLibrarySubdir": rule.get("avLibrarySubdir"),
            },
            directories=dirs,
            hint_paths=hints,
        )
        org_keys = ("enabled", "auto_from_downloads", "library_dir", "incoming_dirs", "incomplete_dirs",
                    "mode", "move_enabled", "cross_device_policy")
        return {
            "success": True,
            "directories": mpdirs.directory_options(dirs),
            "binding": mpdirs.public_binding(resolved),
            "recommended": mpdirs.public_binding(recommended),
            "rule": {key: rule.get(key) for key in (
                "savePath", "mpDirectory", "avDownloadSubdir", "avLibrarySubdir", "advancedPaths")},
            "organizer": {
                "stored": {key: stored_org.get(key) for key in org_keys},
                "effective": {key: effective_org.get(key) for key in org_keys},
            },
            "mediaSource": {
                "id": mpsource.SOURCE_ID,
                "name": "JAVDB",
                "registered": True,
                "recognizeSource": self._host_setting("RECOGNIZE_SOURCE"),
                "searchSource": self._host_setting("SEARCH_SOURCE"),
                "scrapSource": self._host_setting("SCRAP_SOURCE"),
                "pluginFirst": pick_bool(self._host_setting("RECOGNIZE_PLUGIN_FIRST"), False),
            },
        }

    async def api_storage(self, request: Request) -> Dict[str, Any]:
        """存储与目录：GET 读取；POST 保存 MP 目录绑定、高级覆盖与整理开关。"""
        if str(getattr(request, "method", "GET") or "GET").upper() == "POST":
            payload = await self._json_body(request)
            current = self.global_rule()

            def pick(camel: str, snake: str, default: Any) -> Any:
                """只覆盖请求里出现的字段；部分提交不会重置已有绑定。"""
                if camel in payload:
                    return payload.get(camel)
                if snake in payload:
                    return payload.get(snake)
                return default

            raw_binding = {
                "mp_directory": pick("mpDirectory", "mp_directory", current.get("mpDirectory", "auto")),
                "av_download_subdir": pick(
                    "avDownloadSubdir", "av_download_subdir",
                    current.get("avDownloadSubdir", mpdirs.DEFAULT_DOWNLOAD_SUBDIR)),
                "av_library_subdir": pick(
                    "avLibrarySubdir", "av_library_subdir",
                    current.get("avLibrarySubdir", mpdirs.DEFAULT_LIBRARY_SUBDIR)),
            }
            try:
                binding_cfg = mpdirs.validate_binding(raw_binding)
            except mpdirs.BindingError as error:
                return {"success": False, "message": str(error)}
            rule_patch: Dict[str, Any] = {
                "mpDirectory": binding_cfg["mp_directory"],
                "avDownloadSubdir": binding_cfg["av_download_subdir"],
                "avLibrarySubdir": binding_cfg["av_library_subdir"],
            }
            if "advancedPaths" in payload or "advanced_paths" in payload:
                rule_patch["advancedPaths"] = pick_bool(
                    payload.get("advancedPaths", payload.get("advanced_paths")), False)
            if "savePath" in payload or "save_path" in payload:
                rule_patch["savePath"] = str(payload.get("savePath", payload.get("save_path")) or "").strip()
            dirs = mpdirs.load_directories()
            candidate = merge_rule({**self.global_rule(), **rule_patch})
            hints = self._storage_hints(candidate, self.organizer().raw_settings())
            resolved = mpdirs.resolve_for_rule(candidate, directories=dirs, hint_paths=hints)
            advanced = pick_bool(candidate.get("advancedPaths"), False)
            if resolved.get("mode") == "explicit" and resolved.get("error") and not advanced:
                return {
                    "success": False,
                    "message": mpdirs.error_message(resolved.get("error")),
                    "binding": mpdirs.public_binding(resolved),
                }
            organizer_patch = payload.get("organizer") if isinstance(payload.get("organizer"), dict) else {}
            allowed_org = {"enabled", "auto_from_downloads", "library_dir", "incoming_dirs", "incomplete_dirs"}
            patch_org = {key: organizer_patch.get(key) for key in allowed_org if key in organizer_patch}
            try:
                if patch_org:
                    await asyncio.to_thread(self.organizer().save_settings, patch_org)
                await asyncio.to_thread(self.store.kv_set, GLOBAL_RULE_KEY, candidate)
            except ValueError as error:
                return {"success": False, "message": str(error)}
            except Exception as error:
                logger.warning(f"AVHelper 保存存储设置失败：{type(error).__name__}")
                return {"success": False, "message": "保存存储设置失败，请查看日志"}
            result = await asyncio.to_thread(self._storage_payload, rule=candidate, dirs=dirs)
            result["message"] = "存储与目录设置已保存"
            return result
        return await asyncio.to_thread(self._storage_payload)

    async def api_subtitles_options(self) -> Dict[str, Any]:
        return {"success": True, "data": await asyncio.to_thread(subtitles.options, self._subtitle_config, chain=self.chain)}

    async def api_subtitles_validate_source(self, request: Request) -> Dict[str, Any]:
        payload = await self._json_body(request)
        try:
            url = subtitles.subtitlejson.normalize_search_url(payload.get("searchUrl"))
        except subtitles.SubtitleError as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "data": {"searchUrl": url}}

    async def api_subtitles_search(self, number: str = "", sites: Optional[str] = None) -> Dict[str, Any]:
        try:
            data = await subtitles.search_all(
                number, self._subtitle_config,
                requested=sites.split(",") if sites is not None else None, proxy=self._proxy,
                chain=self.chain, limiter=self.limiter,
            )
        except subtitles.SubtitleError as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "data": data}

    async def api_subtitles_continue(self, request: Request) -> Dict[str, Any]:
        payload = await self._json_body(request)
        try:
            data = await asyncio.to_thread(
                subtitles.continue_search, payload.get("site"), payload.get("cursor"),
                self._subtitle_config, proxy=self._proxy, limiter=self.limiter,
            )
        except subtitles.SubtitleError as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "data": data}

    def _batch_runner(self):
        with self._subtitle_batch_lock:
            if self._subtitle_batch is None:
                self._subtitle_batch = librarysubs.SubtitleBatch()
            return self._subtitle_batch

    def api_subtitle_roots(self) -> Dict[str, Any]:
        return {"success": True, "roots": librarysubs.root_status(self)}

    def api_subtitle_progress(self) -> Dict[str, Any]:
        return {"success": True, "data": self._batch_runner().snapshot()}

    async def api_subtitle_batch(self, request: Request) -> Dict[str, Any]:
        payload = await self._json_body(request)
        try:
            return {"success": True, "data": self._batch_runner().command(self, payload)}
        except subtitles.SubtitleError as error:
            return {"success": False, "message": str(error)}

    async def api_library_subtitles(self, request: Request) -> Dict[str, Any]:
        payload = await self._json_body(request)
        try:
            message = await asyncio.to_thread(librarysubs.manual, self, payload)
            return {"success": True, "message": message}
        except subtitles.SubtitleError as error:
            return {"success": False, "message": str(error)}
        except Exception as error:
            logger.warning(f"AVHelper 补字幕失败：{type(error).__name__}")
            return {"success": False, "message": "补字幕失败，请检查字幕源和媒体目录权限。"}

    async def api_subtitles_download(self, request: Request) -> Dict[str, Any]:
        payload = await self._json_body(request)
        path = payload.get("path")
        try:
            data = await asyncio.to_thread(
                subtitles.download, payload.get("site", "subtitlecat"),
                path if isinstance(path, str) else "", self._subtitle_config, proxy=self._proxy, chain=self.chain,
                limiter=self.limiter,
            )
        except subtitles.SubtitleError as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "data": data}

    async def api_task_search(self, request: Request) -> Dict[str, Any]:
        """按番号/关键词搜索站点并打分。"""
        payload = await self._json_body(request)
        keyword = str(payload.get("keyword") or payload.get("number") or "").strip()
        if not keyword:
            return {"success": False, "message": "缺少搜索词"}
        actor = str(payload.get("actor") or "")
        rule = merge_rule({**self.global_rule(), **(payload.get("rule") or {})})
        thumb = str(payload.get("thumb") or "")
        sites = payload.get("sites")
        only_sites = [str(x) for x in sites] if isinstance(sites, list) and sites else None
        task = await asyncio.to_thread(
            self.engine.build_task,
            keyword,
            actor,
            rule,
            False,
            thumb,
            only_sites,
        )
        return {
            "success": True,
            "task": public_task(task),
            "message": f"搜到 {len(task.get('cands') or [])} 个候选",
        }

    async def api_task_acquire(self, request: Request) -> Dict[str, Any]:
        """下载该影片：搜种后按规则当场决定直接下载或落待确认任务。"""
        payload = await self._json_body(request)
        number = str(payload.get("number") or payload.get("keyword") or "").strip()
        if not number:
            return {"success": False, "message": "缺少番号"}
        rule = merge_rule({**self.global_rule(), **(payload.get("rule") or {})})
        result = await asyncio.to_thread(
            self.engine.acquire,
            number,
            str(payload.get("actor") or ""),
            rule,
            str(payload.get("thumb") or ""),
            str(request.base_url).rstrip("/"),
        )
        message = str(result.get("message") or "")
        task_body = result.get("task")
        if isinstance(task_body, dict):
            result = {**result, "task": public_tasks([task_body])[0]}
        if result.get("outcome") == "downloaded":
            message += self._duplicate_note((result.get("task") or {}).get("number"))
        return {
            **result,
            "success": True,
            "message": message,
            "queue": await self._queue_snapshot(),
        }

    async def api_task_download(self, request: Request) -> Dict[str, Any]:
        """提交下载（`washMode` 为洗版方式：`merge` 合并保留多版本 / `replace` 下完删旧文件）。

        `cid` 是用户点的那一行候选的唯一键（`c2` 这种，见 `tasks.candidate_key()`）；
        缺省 = 老前端 / 老任务，按 `site` 回退。
        """
        payload = await self._json_body(request)
        tid = str(payload.get("id") or "").strip()
        if not tid:
            return {"success": False, "message": "缺少任务 id"}
        result = await asyncio.to_thread(
            self.engine.download,
            tid,
            str(payload.get("site") or ""),
            str(request.base_url).rstrip("/"),
            bool(payload.get("force")),
            wash_mode_of(payload.get("washMode")),
            delivery=delivery_override(payload),
            cid=str(payload.get("cid") or "").strip(),
        )
        message = str(result.get("message") or "")
        if result.get("ok"):
            message += self._duplicate_note(result.get("number"))
        return {
            "success": bool(result.get("ok")),
            "message": message,
            "receipt": result.get("receipt", "queued" if result.get("ok") else "rejected"),
            "queueId": result.get("queueId", ""),
            "notice": result.get("notice"),
            "hash": result.get("hash"),
            "downloader": result.get("downloader"),
            "queue": await self._queue_snapshot(),
        }

    async def api_task_cancel(self, request: Request) -> Dict[str, Any]:
        """取消任务或三出口联动。"""
        payload = await self._json_body(request)
        cancel_sub = pick_bool(
            payload.get("cancel_sub")
            if payload.get("cancel_sub") is not None
            else request.query_params.get("cancel_sub"),
            False,
        )
        number = str(payload.get("number") or payload.get("key") or "").strip()
        if cancel_sub and number:
            try:
                result = await asyncio.to_thread(self.engine.cancel_all, number, cancel_sub=True)
            except Exception as error:
                logger.error(f"AVHelper「不要了」执行失败（{number}）：{error}")
                snap = await self._snapshot()
                return {
                    "success": False,
                    "message": f"取消失败：{error}",
                    "steps": {},
                    "tasks": snap["tasks"],
                    "queue": snap["queue"],
                }
            snap = await self._snapshot()
            return {
                "success": bool(result.get("ok")),
                "message": self._cancel_message(number, result),
                "steps": result.get("steps") or {},
                "error": str(result.get("error") or ""),
                "tasks": snap["tasks"],
                "queue": snap["queue"],
            }
        tid = str(payload.get("id") or "").strip()
        if not tid:
            snap = await self._snapshot()
            return {
                "success": False,
                "message": (
                    "缺少任务 id（三出口联动请带 number/key + cancel_sub=true）"
                    if number
                    else "缺少任务 id 或番号"
                ),
                "tasks": snap["tasks"],
                "queue": snap["queue"],
            }
        result = await asyncio.to_thread(self.engine.cancel_task, tid)
        snap = await self._snapshot()
        return {
            "success": bool(result.get("ok")),
            "message": result.get("message") or "",
            "tasks": snap["tasks"],
            "queue": snap["queue"],
        }

    async def _snapshot(self, fresh: bool = False) -> Dict[str, Any]:
        """任务列表 + 下载队列的工作线程快照。"""

        def collect() -> Dict[str, Any]:
            return {
                "tasks": public_tasks(self.engine.task_list()),
                "queue": self.engine.queue(fresh=fresh),
            }

        return await asyncio.to_thread(collect)

    async def _queue_snapshot(self, fresh: bool = False) -> Optional[List[Dict[str, Any]]]:
        """下单回执不等下载器刷新。快照暂不可读时让前端保留已有列表。"""
        try:
            return await asyncio.to_thread(self.engine.queue, fresh)
        except Exception as error:
            logger.warning(f"AVHelper 读取提交后队列失败：{error}")
            return None

    @staticmethod
    def _cancel_message(number: str, result: Dict[str, Any]) -> str:
        steps = result.get("steps") if isinstance(result.get("steps"), dict) else {}
        failed = [
            f"{name}：{str((step or {}).get('detail') or '未完成')}"
            for name, step in steps.items()
            if not (step or {}).get("ok")
        ]
        if not failed:
            return f"已取消 {number}"
        return f"已取消 {number}（{len(failed)} 步未完成：{'；'.join(failed)}）"

    async def api_queue_cancel(self, request: Request) -> Dict[str, Any]:
        """取消下载（删种子含文件，条目留在原位）。"""
        payload = await self._json_body(request)
        tid = str(payload.get("id") or "").strip()
        if not tid:
            snap = await self._snapshot()
            return {"success": False, "message": "缺少 id", "tasks": snap["tasks"], "queue": snap["queue"]}
        result = await asyncio.to_thread(self.engine.cancel_entry, tid)
        snap = await self._snapshot()
        return {
            "success": bool(result.get("ok")),
            "message": str(result.get("message") or ""),
            "details": str(result.get("detail") or ""),
            "tasks": snap["tasks"],
            "queue": snap["queue"],
        }

    async def api_queue_return(self, request: Request) -> Dict[str, Any]:
        """重选资源，保留原下载记录。"""
        payload = await self._json_body(request)
        tid = str(payload.get("id") or "").strip()
        if not tid:
            snap = await self._snapshot()
            return {"success": False, "message": "缺少 id", "tasks": snap["tasks"], "queue": snap["queue"]}
        result = await asyncio.to_thread(self.engine.return_entry, tid)
        snap = await self._snapshot()
        return {
            "taskId": result.get("taskId", ""),
            "searchNumber": result.get("searchNumber", ""),
            "success": bool(result.get("ok")),
            "message": str(result.get("message") or ""),
            "tasks": snap["tasks"],
            "queue": snap["queue"],
        }

    async def api_queue_discard(self, request: Request) -> Dict[str, Any]:
        """不要了（彻底取消）。"""
        payload = await self._json_body(request)
        tid = str(payload.get("id") or "").strip()
        if not tid:
            snap = await self._snapshot()
            return {"success": False, "message": "缺少 id", "tasks": snap["tasks"], "queue": snap["queue"]}
        unsubscribe = pick_bool(
            payload.get("unsubscribe")
            if payload.get("unsubscribe") is not None
            else request.query_params.get("unsubscribe"),
            True,
        )
        result = await asyncio.to_thread(self.engine.discard_entry, tid, unsubscribe)
        snap = await self._snapshot()
        return {
            "success": bool(result.get("ok")),
            "message": str(result.get("message") or ""),
            "steps": result.get("steps") or {},
            "error": str(result.get("error") or ""),
            "tasks": snap["tasks"],
            "queue": snap["queue"],
        }

    async def api_queue_drop(self, request: Request) -> Dict[str, Any]:
        """移除已取消的灰行。"""
        tid = str(request.query_params.get("id") or "").strip()
        if not tid:
            payload = await self._json_body(request)
            tid = str(payload.get("id") or "").strip()
        if not tid:
            snap = await self._snapshot()
            return {"success": False, "message": "缺少 id", "tasks": snap["tasks"], "queue": snap["queue"]}
        result = await asyncio.to_thread(self.engine.drop_entry, tid)
        snap = await self._snapshot()
        return {
            "success": bool(result.get("ok")),
            "message": str(result.get("message") or ""),
            "tasks": snap["tasks"],
            "queue": snap["queue"],
        }

    async def api_magnet_download(self, request: Request) -> Dict[str, Any]:
        """详情页磁力直接下载。"""
        payload = await self._json_body(request)
        info_hash = str(payload.get("hash") or "").strip()
        if not info_hash:
            return {"success": False, "message": "缺少磁力 Hash"}
        result = await asyncio.to_thread(
            self.engine.download_magnet,
            str(payload.get("number") or ""),
            info_hash,
            str(payload.get("name") or ""),
            delivery=delivery_override(payload),
        )
        message = str(result.get("message") or "")
        if result.get("ok"):
            message += self._duplicate_note(payload.get("number"))
        return {
            "success": bool(result.get("ok")),
            "message": message,
            "hash": result.get("hash"),
            "downloader": result.get("downloader"),
            "queue": await self._queue_snapshot(),
        }

    async def api_check(self, request: Request) -> Dict[str, Any]:
        """手动检查订阅。"""
        payload = await self._json_body(request)
        name = str(payload.get("name") or "").strip() or None
        result = await asyncio.to_thread(self.engine.check, name)
        snap = await self._snapshot(fresh=True)
        subs = await asyncio.to_thread(self.store.sub_list)
        return {
            "success": True,
            "limited": bool(result.get("limited")),
            "checkSummary": (await asyncio.to_thread(self.store.kv_get, "sub_results_v2", {}) or {}).get("summary"),
            "notices": result.get("notices") or [],
            "message": result.get("message") or "",
            "subs": subs,
            "tasks": snap["tasks"],
            "queue": snap["queue"],
        }

    async def api_notices(self, request: Request) -> Dict[str, Any]:
        """通知列表 / 清空。"""
        if request.method == "DELETE":
            await asyncio.to_thread(self.store.notice_clear)
            return {"success": True, "notices": [], "message": "已清空通知"}
        return {"success": True, "notices": await asyncio.to_thread(self.store.notice_list)}

    def api_notify(self) -> Dict[str, Any]:
        """设置台通知配置与可用渠道。"""
        conf = self.notify_conf()
        try:
            kwargs = host_kwargs(pick_cron(conf.get("notifyCron")))
        except ValueError:
            kwargs = host_kwargs(DEFAULT_SUBCHECK_CRON)
        return {
            "success": True,
            "channels": [
                {"name": item["name"], "label": item["label"], "enabled": True}
                for item in conf.get("available") or []
            ],
            "kinds": [{"name": name, "label": label} for name, label in PUSH_KINDS.items()],
            "conf": {
                "notifyPush": conf.get("notifyPush", True),
                "notifyChannels": conf.get("notifyChannels") or [],
                "notifyKinds": conf.get("notifyKinds") or [],
                "notifyCron": pick_cron(conf.get("notifyCron")),
                "notifyCronDefault": DEFAULT_SUBCHECK_CRON,
            },
            "cron": kwargs,
        }

    async def api_notify_test(self, request: Request) -> Dict[str, Any]:
        """给指定渠道发测试通知。"""
        payload = await self._json_body(request)
        return await asyncio.to_thread(self.notify_test, str(payload.get("channel") or ""))

    @staticmethod
    async def _json_body(request: Request) -> Dict[str, Any]:
        """安全读取 JSON 请求体。"""
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    # ---------- 缓存维护 & 定时任务 ----------

    async def api_scrape_settings(self, request: Request) -> Dict[str, Any]:
        """刮削设置：GET 读取，POST 合并保存（只接受白名单键，不接收代理/密钥）。"""
        service = self.scrape_service()
        if str(getattr(request, "method", "GET") or "GET").upper() == "POST":
            payload = await self._json_body(request)
            patch = payload.get("settings") if isinstance(payload.get("settings"), dict) else payload
            try:
                await asyncio.to_thread(service.save_settings, patch)
            except ValueError as error:
                result = await asyncio.to_thread(service.status)
                result["success"] = False
                result["message"] = str(error)
                return result
            except Exception as error:
                logger.warning(f"AVHelper 保存刮削设置失败：{type(error).__name__}")
                return {"success": False, "message": "保存刮削设置失败，请查看日志", "settings": service.settings()}
            result = await asyncio.to_thread(service.status)
            result["message"] = "刮削设置已保存"
            return result
        return await asyncio.to_thread(service.status)

    async def api_scrape_meta(self, request: Request) -> Dict[str, Any]:
        """多源刮削：GET ?number=&fresh=1 或 POST {number,fresh}。"""
        method = str(getattr(request, "method", "GET") or "GET").upper()
        if method == "POST":
            payload = await self._json_body(request)
            number = payload.get("number") or payload.get("code") or ""
            fresh = pick_bool(payload.get("fresh"), False)
        else:
            number = request.query_params.get("number") or ""
            fresh = pick_bool(request.query_params.get("fresh"), False)
        number = str(number or "").strip()
        if not number:
            return {"success": False, "error": "missing_number", "message": "缺少番号", "sources": []}
        return await asyncio.to_thread(self.scrape_service().scrape, number, fresh=bool(fresh))

    def api_scrape_status(self) -> Dict[str, Any]:
        """刮削核心状态：设置、来源健康统计与缓存计数（不发起网络请求）。"""
        return self.scrape_service().status()

    async def api_scrape_source_test(self, request: Request) -> Dict[str, Any]:
        """单源低频探测：POST {source, number?}；受冷却/限流约束，不会并发批量请求。"""
        payload = await self._json_body(request)
        source = str(payload.get("source") or "").strip()
        number = str(payload.get("number") or "SSIS-001").strip() or "SSIS-001"
        if not source:
            return {"success": False, "error": "missing_source", "message": "缺少要测试的刮削来源"}
        return await asyncio.to_thread(self.scrape_service().probe_source, source, number)

    async def api_scrape_write(self, request: Request) -> Dict[str, Any]:
        """刮削并落盘：POST {number, fresh?, options?}；绑定 MP 目录时写到实际生效的整理库目录。"""
        payload = await self._json_body(request)
        number = str(payload.get("number") or payload.get("code") or "").strip()
        if not number:
            return {"success": False, "error": "missing_number", "message": "缺少番号"}
        fresh = bool(pick_bool(payload.get("fresh"), False))
        options = payload.get("options") if isinstance(payload.get("options"), dict) else None
        rule = self.global_rule()
        organizer = self.organizer()
        try:
            stored_org = organizer.raw_settings()
        except Exception:
            stored_org = {}
        binding = mpdirs.resolve_for_rule(rule, hint_paths=self._storage_hints(rule, stored_org))
        advanced = pick_bool(rule.get("advancedPaths"), False)
        override: Optional[str] = None
        if binding.get("mode") == "explicit" and not advanced:
            if binding.get("error"):
                return {"success": False, "error": "mp_directory_invalid",
                        "message": mpdirs.error_message(binding.get("error"))}
            override = str(binding.get("libraryDir") or "").strip() or None
        if override is None:
            try:
                scrape_out = str(self.scrape_service().settings().get("output_dir") or "").strip()
            except Exception:
                scrape_out = ""
            if not scrape_out:
                # 高级覆盖/自动匹配时以整理器实际生效的库目录为准（可能是旧 library_dir）。
                try:
                    effective_library = str(organizer.settings().get("library_dir") or "").strip()
                except Exception:
                    effective_library = ""
                override = effective_library or None
        return await asyncio.to_thread(
            self.scrape_service().write_metadata, number, fresh=fresh, options=options, output_dir=override,
        )

    async def api_organize_settings(self, request: Request) -> Dict[str, Any]:
        """整理设置：GET 读取，POST 合并保存；路径/模板/规则在服务端校验。"""
        organizer = self.organizer()
        if str(getattr(request, "method", "GET") or "GET").upper() == "POST":
            payload = await self._json_body(request)
            patch = payload.get("settings") if isinstance(payload.get("settings"), dict) else payload
            try:
                await asyncio.to_thread(organizer.save_settings, patch)
            except ValueError as error:
                result = await asyncio.to_thread(organizer.status)
                result["success"] = False
                result["message"] = str(error)
                return result
            except Exception as error:
                logger.warning(f"AVHelper 保存整理设置失败：{type(error).__name__}")
                return {"success": False, "message": "保存整理设置失败，请查看日志", "settings": organizer.settings()}
            result = await asyncio.to_thread(organizer.status)
            result["message"] = "整理设置已保存"
            return result
        return await asyncio.to_thread(organizer.status)

    def api_organize_status(self) -> Dict[str, Any]:
        """整理队列状态：设置、队列计数、最近 50 条任务与观察数（不触发文件操作）。"""
        return self.organizer().status()

    async def api_organize_scan(self, request: Request) -> Dict[str, Any]:
        """扫描收件目录：POST {enqueue?}（默认 true）。"""
        payload = await self._json_body(request)
        enqueue = pick_bool(payload.get("enqueue"), True)
        return await asyncio.to_thread(self.organizer().scan, enqueue=bool(enqueue))

    async def api_organize_enqueue(self, request: Request) -> Dict[str, Any]:
        """手工入队：POST {path, number?}；只接受收件目录内的绝对路径。"""
        payload = await self._json_body(request)
        path = str(payload.get("path") or payload.get("sourcePath") or "").strip()
        if not path:
            return {"queued": False, "error": "missing_path", "message": "缺少源文件路径"}
        return await asyncio.to_thread(
            self.organizer().enqueue_path, path,
            number=payload.get("number") or None, origin="api",
        )

    async def api_organize_run(self, request: Request) -> Dict[str, Any]:
        """立即处理整理队列：POST {limit?}（1–50）。"""
        payload = await self._json_body(request)
        raw_limit = payload.get("limit", 5)
        try:
            limit = max(1, min(int(raw_limit), 50))
        except (TypeError, ValueError):
            limit = 5
        return await asyncio.to_thread(self.organizer().run_pending, limit=limit)

    async def api_organize_cancel(self, request: Request) -> Dict[str, Any]:
        """取消整理任务：POST {id}。"""
        payload = await self._json_body(request)
        job_id = str(payload.get("id") or "").strip()
        if not job_id:
            return {"success": False, "error": "missing_id", "message": "缺少任务 id"}
        return await asyncio.to_thread(self.organizer().cancel_job, job_id)

    async def api_organize_retry(self, request: Request) -> Dict[str, Any]:
        """重试整理任务：POST {id}（仅失败/跳过/已取消）。"""
        payload = await self._json_body(request)
        job_id = str(payload.get("id") or "").strip()
        if not job_id:
            return {"success": False, "error": "missing_id", "message": "缺少任务 id"}
        return await asyncio.to_thread(self.organizer().retry_job, job_id)

    def api_cache_clean(self) -> Dict[str, Any]:
        """手动清理缓存：清空图片缓存与 JSON 缓存（保留 SQLite 库与备份）。"""
        active = self._ranks
        if active:
            active.close()
            self._ranks = None
        freed = cache.purge_cache(self)
        if active and self._enabled:
            self._ranks = ranking.RankWarmer(self)
            self._ranks.start()
        size = self.cache_size(force=True)
        return {
            "success": True,
            "message": f"已清理，释放 {size_text(freed)}",
            "freed": int(freed),
            "freedText": size_text(freed),
            "cacheSize": int(size),
            "cacheSizeText": size_text(size),
        }

    def job_subcheck(self) -> None:
        """定时订阅检查；没有订阅时也探一次登录态（否则「每天最多一条」的通知永远发不出来）。"""
        if not self._enabled:
            return
        try:
            subs = self.store.sub_list()
        except Exception as error:
            logger.warning(f"AVHelper 读订阅列表失败（本轮跳过）：{error}")
            return
        if not subs:
            self._probe_javdb_auth_idle()
            return
        result = self.engine.check()
        logger.info(f"AVHelper 订阅检查：{result.get('message')}")
        if result.get("limited"):
            logger.info(f"AVHelper 订阅检查被限流：{result.get('message')}")

    def _probe_javdb_auth_idle(self) -> None:
        """无订阅时的登录态探测：失效就交给引擎的「每天最多一条」通知（只探网络校验这一种）。"""
        res = self._current_javdb_session()
        if res.get("logged_in") or str(res.get("reason") or "") != "auth_expired":
            return
        detail = str(res.get("detail") or "")
        logger.warning(f"AVHelper 定时登录态探测：JavDB 登录已失效（{detail}）")
        self.engine.notify_auth_expired_once(detail)

    def job_cacheclean(self) -> int:
        """缓存清理：过期文件 → 元数据孤儿文件 → 容量上限淘汰。"""
        return cache.job_cacheclean(self)

    def job_queue_sync(self) -> bool:
        """下载队列同步（影片记忆 §3.2）：有活动条目才问一次下载器并把下完的落账。"""
        try:
            refreshed = bool(self.engine.sync_queue())
        except Exception as error:
            logger.error(f"AVHelper 下载队列同步失败（下轮再试）：{error}")
            return False
        if refreshed:
            self.film_cache_forget()
        self.job_subtitles()
        return refreshed

    def schedule_subtitles(self, entry: Dict[str, Any]) -> None:
        if self._subtitle_auto and librarysubs.enqueue(self, entry):
            add_plugin_once_job(self.__class__.__name__, "subtitle_fill", self.job_subtitles,
                                name="AV 新片补字幕", delay_seconds=30)

    def job_subtitles(self) -> None:
        try:
            librarysubs.process(self)
        except Exception as error:
            logger.warning(f"AVHelper 自动补字幕失败，下轮再试：{type(error).__name__}")

    def schedule_merge_versions(self, number: str, old_ids: Any = None) -> bool:
        """洗版「合并保留多版本」的延迟收尾：`MERGE_DELAY_SECONDS` 后重查条目并合并。

        `old_ids` 只用于日志（真正要合并的 id 在延迟任务里重查 —— 新文件入库后 Emby 会多出
        一个条目，下单瞬间那份快照里没有它）。
        """
        target = str(number or "").strip()
        if not target:
            return False
        job_id = "merge_" + hashlib.sha1(target.encode("utf-8")).hexdigest()[:10]
        try:
            ok = add_plugin_once_job(
                self.__class__.__name__,
                job_id,
                self.job_merge_versions,
                name=f"AV 洗版合并 {target}",
                delay_seconds=MERGE_DELAY_SECONDS,
                func_kwargs={"number": target},
            )
        except Exception as error:
            logger.error(f"AVHelper 排期合并多版本失败（{target}）：{error}")
            return False
        logger.info(f"AVHelper 洗版合并已排期：{target}（{len(old_ids or [])} 个旧条目，"
                    f"{MERGE_DELAY_SECONDS}s 后执行）")
        return bool(ok)

    def job_merge_versions(self, number: str = "") -> None:
        """延迟任务：把该番号在 Emby 里的多个独立条目合并为一个多版本条目。"""
        target = str(number or "").strip()
        if not target:
            return
        client = self.emby_client()
        if client is None or not client.ready():
            logger.info(f"AVHelper 洗版合并跳过：Emby 未配置（{target}）")
            return
        try:
            self.emby().invalidate()
            entry = self.emby().lookup(target) or {}
        except Exception as error:
            logger.error(f"AVHelper 洗版合并读取库内条目失败（{target}）：{error}")
            return
        ids = [str(item) for item in (entry.get("item_ids") or []) if str(item)]
        if len(ids) < 2:
            logger.info(f"AVHelper 洗版合并跳过：{target} 库内只有 {len(ids)} 个条目")
            return
        ok = client.merge_versions(ids)
        logger.info(f"AVHelper 洗版合并 {target}：{'成功' if ok else '失败'}"
                    f"（{len(ids)} 个条目）")
        if ok:
            imgproxy.forget_emby(ids[0])
            self.film_cache_forget()

    def trigger_check_now(self) -> None:
        """界面“立即检查”入口。"""
        try:
            add_plugin_once_job(
                self.__class__.__name__,
                ONCE_JOB_ID,
                self.job_subcheck,
                name="AV 订阅立即检查",
            )
        except Exception as error:
            logger.error(f"AVHelper 挂起立即检查任务失败：{error}")
