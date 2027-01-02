"""刮削核心门面：设置持久化、聚合调用、来源探测与状态统计。"""
from __future__ import annotations

import copy
import logging
import time
from typing import Any, Callable, Dict, Optional

from . import numbers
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
from .models import scrub_secrets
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

    def _aggregator(self, settings: Dict[str, Any]) -> MetadataAggregator:
        client = HttpClient(
            proxy=self.proxy,
            limiter=self.limiter,
            timeout=settings["request_timeout_seconds"],
            min_interval_seconds=settings["min_interval_seconds"],
            transport=self._http_transport,
        )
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
