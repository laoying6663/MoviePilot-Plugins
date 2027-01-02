"""刮削核心门面：设置持久化、聚合调用、来源探测与状态统计。"""
from __future__ import annotations

import copy
import logging
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from . import numbers, writer
from .aggregator import MetadataAggregator, ScrapeInputError
from .config import (
    DEFAULT_SETTINGS,
    SETTINGS_KEY,
    SOURCE_INFO,
    SOURCE_ORDER,
    ConfigError,
    normalize_settings,
)
from .http import HttpClient
from .models import public_meta, scrub_secrets
from .repository import ScrapeRepository
from .sources import DmmSource, JavBusSource, JavDbSource, R18Source

logger = logging.getLogger("AVHelper.scraper")

_HEALTH_DEFAULTS: Dict[str, Any] = {
    "success_count": 0,
    "empty_count": 0,
    "error_count": 0,
    "blocked_count": 0,
    "consecutive_failures": 0,
    "last_status": "",
    "last_http_status": 0,
    "last_latency_ms": 0,
    "last_error": "",
    "last_success_at": 0.0,
    "last_failure_at": 0.0,
    "last_empty_at": 0.0,
    "cooldown_until": 0.0,
    "updated_at": 0.0,
}


def _text_time(value: Any) -> str:
    try:
        stamp = float(value or 0)
    except (TypeError, ValueError):
        return ""
    if stamp <= 0:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp))


class ScraperService:
    """插件与刮削核心之间的唯一衔接点；不依赖 MoviePilot 宿主即可构造测试。"""

    def __init__(self, store: Any, *, proxy: str = "", limiter: Any = None,
                 javdb_detail: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
                 javdb_error: Optional[Callable[[str], str]] = None,
                 http_transport: Optional[Callable[..., Any]] = None,
                 now: Optional[Callable[[], float]] = None):
        self.store = store
        self.repository = ScrapeRepository(store)
        self.proxy = str(proxy or "")
        self.limiter = limiter
        self._javdb_detail = javdb_detail
        self._javdb_error = javdb_error
        self._http_transport = http_transport
        self._now = now or time.time

    # ---------- 设置 ----------

    def settings(self) -> Dict[str, Any]:
        raw = None
        try:
            raw = self.store.kv_get(SETTINGS_KEY, None)
        except Exception as error:
            logger.warning("AVHelper scraper 读取设置失败，使用默认值：%s", scrub_secrets(error)[:160])
        try:
            return normalize_settings(raw or {})
        except ConfigError as error:
            logger.warning("AVHelper scraper 设置非法，回退默认值：%s", scrub_secrets(error)[:160])
            return copy.deepcopy(DEFAULT_SETTINGS)

    def save_settings(self, patch: Any) -> Dict[str, Any]:
        if not isinstance(patch, dict):
            raise ConfigError("设置必须是 JSON 对象")
        base = self.settings()
        merged = dict(base)
        for key in DEFAULT_SETTINGS:
            if key in patch:
                merged[key] = patch[key]
        normalized = normalize_settings(merged)
        self.store.kv_set(SETTINGS_KEY, normalized)
        return normalized

    def reset_settings(self) -> Dict[str, Any]:
        normalized = copy.deepcopy(DEFAULT_SETTINGS)
        self.store.kv_set(SETTINGS_KEY, normalized)
        return normalized

    # ---------- 聚合调用 ----------

    def _adapters(self) -> Dict[str, Any]:
        return {
            "javdb": JavDbSource(self._javdb_detail, self._javdb_error),
            "r18": R18Source(),
            "javbus": JavBusSource(),
            "dmm": DmmSource(),
        }

    def _http_client(self, settings: Dict[str, Any]) -> HttpClient:
        return HttpClient(
            proxy=self.proxy,
            limiter=self.limiter,
            timeout=settings["request_timeout_seconds"],
            min_interval_seconds=settings["min_interval_seconds"],
            transport=self._http_transport,
        )

    def http_client(self, settings: Optional[Dict[str, Any]] = None) -> HttpClient:
        """供落盘/整理复用同一代理、限流与白名单配置的 HTTP 客户端。"""
        return self._http_client(settings if settings is not None else self.settings())

    def _aggregator(self, settings: Dict[str, Any]) -> MetadataAggregator:
        client = self._http_client(settings)
        return MetadataAggregator(self.repository, self._adapters(), client, now=self._now, logger=logger)

    def scrape(self, number: Any, *, fresh: bool = False,
               settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        active = normalize_settings(settings) if settings is not None else self.settings()
        if not active.get("enabled", True):
            return {
                "success": False,
                "error": "disabled",
                "message": "刮削核心未启用，请先在刮削设置中开启",
                "sources": [],
            }
        try:
            return self._aggregator(active).scrape(number, active, fresh=bool(fresh), persist=True)
        except ScrapeInputError as error:
            return {"success": False, "error": "invalid_number", "message": str(error), "sources": []}
        except Exception as error:
            logger.warning("AVHelper scraper 聚合异常：%s", scrub_secrets(f"{type(error).__name__}: {error}")[:200])
            return {"success": False, "error": "internal_error", "message": "刮削聚合失败，请查看日志", "sources": []}

    def probe_source(self, source: Any, number: Any = "SSIS-001") -> Dict[str, Any]:
        name = str(source or "").strip().lower()
        if name not in SOURCE_INFO:
            return {"success": False, "error": "unknown_source", "message": f"未知刮削来源：{name or '空'}"}
        base = self.settings()
        override = dict(base)
        override["enabled"] = True
        override["sources"] = [name]
        try:
            result = self._aggregator(normalize_settings(override)).scrape(
                number, override, fresh=True, persist=False,
            )
        except ScrapeInputError as error:
            return {"success": False, "error": "invalid_number", "message": str(error)}
        except Exception as error:
            logger.warning("AVHelper scraper 来源探测异常：%s", scrub_secrets(f"{type(error).__name__}: {error}")[:200])
            return {"success": False, "error": "internal_error", "message": "来源探测失败，请查看日志"}
        result["probeSource"] = name
        return result

    def write_metadata(self, number: Any, *, fresh: bool = False,
                       options: Optional[Dict[str, Any]] = None,
                       output_dir: Optional[str] = None) -> Dict[str, Any]:
        """刮削后写到 ``output_dir/<展示番号>/``。

        ``output_dir`` 只由插件内部按 MoviePilot 目录绑定推导后传入，API 不接受任意目标路径；
        未传入时沿用刮削设置里的手动 ``output_dir``。
        """
        settings = self.settings()
        if not settings.get("enabled", True):
            return {"success": False, "error": "disabled", "message": "刮削核心未启用，请先在刮削设置中开启"}
        output_dir = str(output_dir or settings.get("output_dir") or "").strip()
        if not output_dir:
            return {
                "success": False,
                "error": "output_dir_required",
                "message": "请先在「存储与目录」绑定 MoviePilot 目录，或在刮削设置中配置 output_dir（绝对路径）",
                "number": str(number or ""),
            }
        target_path = Path(output_dir).expanduser()
        if not target_path.is_absolute() or ".." in target_path.parts:
            return {"success": False, "error": "invalid_output_dir", "message": "output_dir 必须是绝对路径且不能包含 .."}
        if options is not None and not isinstance(options, dict):
            return {"success": False, "error": "invalid_options", "message": "落盘选项必须是 JSON 对象"}
        base = {
            "write_nfo": True,
            "write_poster": True,
            "write_extrafanart": True,
            "badge_enabled": settings.get("badge_enabled", True),
            "poster_anchor": settings.get("poster_anchor", "smart"),
            "max_stills": settings.get("max_stills", 20),
        }
        if options is not None:
            for key in writer.DEFAULT_WRITE_OPTIONS:
                if key in options:
                    base[key] = options[key]
        try:
            opts = writer.normalize_write_options(base)
        except writer.WriterError as error:
            return {"success": False, "error": "invalid_options", "message": str(error)}
        scraped = self.scrape(number, fresh=bool(fresh), settings=settings)
        if not scraped.get("success"):
            return {
                "success": False,
                "error": scraped.get("error", "scrape_failed"),
                "message": scraped.get("message", "刮削失败，未落盘"),
                "scrape": scraped,
            }
        parsed = numbers.parse_number(scraped.get("number"))
        if not parsed.matched:
            return {"success": False, "error": "invalid_number", "message": "番号无法识别，未落盘"}
        target_dir = target_path / parsed.display_number
        writer_obj = writer.MetadataWriter(self._http_client(settings))
        written = writer_obj.write(scraped["meta"], target_dir, stem=parsed.display_number, options=opts)
        result = dict(written)
        result["number"] = scraped.get("number", "")
        result["key"] = parsed.key
        result["meta"] = public_meta(scraped["meta"])
        result["scrape"] = {
            "sources": scraped.get("sources") or [],
            "partial": bool(scraped.get("partial")),
            "cached": bool(scraped.get("cached")),
            "stale": bool(scraped.get("stale")),
        }
        return result

    # ---------- 状态 ----------

    def _health_public(self, source: str, row: Optional[Dict[str, Any]], now: float) -> Dict[str, Any]:
        data = dict(_HEALTH_DEFAULTS)
        if isinstance(row, dict):
            data.update({key: row.get(key, value) for key, value in _HEALTH_DEFAULTS.items()})
        cooldown_until = float(data.get("cooldown_until") or 0)
        cooling = max(0, int(cooldown_until - now)) if cooldown_until > now else 0
        return {
            "successCount": int(data.get("success_count") or 0),
            "emptyCount": int(data.get("empty_count") or 0),
            "errorCount": int(data.get("error_count") or 0),
            "blockedCount": int(data.get("blocked_count") or 0),
            "consecutiveFailures": int(data.get("consecutive_failures") or 0),
            "lastStatus": str(data.get("last_status") or ""),
            "lastHttpStatus": int(data.get("last_http_status") or 0),
            "lastLatencyMs": int(data.get("last_latency_ms") or 0),
            "lastError": str(data.get("last_error") or ""),
            "lastSuccessAt": _text_time(data.get("last_success_at")),
            "lastFailureAt": _text_time(data.get("last_failure_at")),
            "lastEmptyAt": _text_time(data.get("last_empty_at")),
            "cooldownUntil": _text_time(cooldown_until),
            "coolingSeconds": cooling,
            "available": cooling <= 0,
        }

    def status(self) -> Dict[str, Any]:
        settings = self.settings()
        now = float(self._now())
        rows: Dict[str, Dict[str, Any]] = {}
        try:
            rows = {str(row.get("source")): row for row in self.repository.health_all()}
        except Exception as error:
            logger.warning("AVHelper scraper 读取源健康失败：%s", scrub_secrets(error)[:160])
        catalog = []
        for index, name in enumerate(SOURCE_ORDER):
            info = SOURCE_INFO[name]
            health = self._health_public(name, rows.get(name), now)
            catalog.append({
                "name": name,
                "label": info["label"],
                "description": info["description"],
                "enabled": name in settings["sources"],
                "priority": settings["sources"].index(name) + 1 if name in settings["sources"] else 0,
                "health": health,
            })
        try:
            cache = self.repository.stats()
        except Exception:
            cache = {"sourceEntries": 0, "metaEntries": 0}
        return {
            "success": True,
            "settings": settings,
            "sources": catalog,
            "cache": cache,
            "writer": writer.writer_status(),
            "supportedFields": [
                "number", "title", "title_zh", "title_ja", "title_en", "plot", "actors", "studio",
                "label", "series", "director", "release_date", "runtime_min", "tags", "cover",
                "stills", "trailer_url", "source_url",
            ],
            "generatedAt": _text_time(now),
            "generatedAtEpoch": now,
        }

    def purge_expired(self) -> Dict[str, int]:
        return self.repository.purge_expired(float(self._now()))
