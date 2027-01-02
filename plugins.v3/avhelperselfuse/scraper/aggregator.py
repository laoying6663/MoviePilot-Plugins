"""多源元数据聚合：字段级合并、缓存、健康统计、冷却与失败降级。"""
from __future__ import annotations

import copy
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import numbers
from .config import DEFAULT_SETTINGS, normalize_settings
from .models import (
    FetchOutcome,
    FAILURE_STATUSES,
    STATUS_BLOCKED,
    STATUS_ERROR,
    STATUS_NOT_FOUND,
    STATUS_OK,
    STATUS_RATE_LIMITED,
    STATUS_SKIPPED,
    merge_records,
    safe_log_url,
    scrub_secrets,
)


class ScrapeInputError(ValueError):
    """输入番号无法识别。"""


def _now_text(now: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))


def _degraded(entry: Dict[str, Any]) -> bool:
    status = str(entry.get("status") or "")
    if status in FAILURE_STATUSES:
        return True
    if status == STATUS_SKIPPED and str(entry.get("error") or "") != "unsupported_number":
        return True
    return False


class MetadataAggregator:
    """无全局状态的聚合器；适配器、HTTP 客户端与时钟均可注入。"""

    def __init__(self, repository: Any, adapters: Dict[str, Any], http_client: Any = None, *,
                 now: Optional[Callable[[], float]] = None, logger: Any = None):
        self.repository = repository
        self.adapters = dict(adapters or {})
        self.http_client = http_client
        self._now = now or time.time
        self._logger = logger

    def _warn(self, message: str) -> None:
        if self._logger is not None:
            try:
                self._logger.warning(message[:500])
            except Exception:
                pass

    def scrape(self, raw_number: Any, settings: Optional[Dict[str, Any]] = None, *,
               fresh: bool = False, persist: bool = True) -> Dict[str, Any]:
        """按番号聚合元数据；输入非法抛 ``ScrapeInputError``（API 层转成可读错误）。"""
        try:
            config = normalize_settings(settings or DEFAULT_SETTINGS)
        except Exception as error:
            raise ScrapeInputError(str(error))
        parsed = numbers.parse_number(raw_number)
        if not parsed.matched:
            raise ScrapeInputError("无法识别番号；请输入如 SSIS-001 / FC2-PPV-1234567 的番号")
        key, display = parsed.key, parsed.display_number
        enabled = [name for name in config["sources"]]
        if not enabled:
            raise ScrapeInputError("没有启用的刮削来源")
        now = float(self._now())

        if persist and not fresh:
            cached = self.repository.meta_cache_get(key, now)
            if cached and isinstance(cached.get("payload"), dict):
                payload = copy.deepcopy(cached["payload"])
                if payload.get("settings_sources") == enabled:
                    payload.update(success=True, cached=True, stale=False, number=display, key=key)
                    return payload

        records: List[Tuple[str, Dict[str, Any]]] = []
        statuses: List[Dict[str, Any]] = []
        max_stills = int(config["max_stills"])
        source_ttl = int(config["source_cache_ttl_days"]) * 86400
        cooldown_span = int(config["block_cooldown_hours"]) * 3600

        for source in enabled:
            adapter = self.adapters.get(source)
            if adapter is None:
                statuses.append({"source": source, "status": STATUS_SKIPPED, "cached": False,
                                 "latencyMs": 0, "httpStatus": 0, "error": "unknown_source"})
                continue
            health = self.repository.health_get(source) or {}
            cooldown_until = float(health.get("cooldown_until") or 0)
            if cooldown_until > now:
                statuses.append({
                    "source": source, "status": STATUS_SKIPPED, "cached": False,
                    "latencyMs": 0, "httpStatus": 0, "error": "cooldown",
                    "cooldownUntil": int(cooldown_until),
                    "cooldownSeconds": max(0, int(cooldown_until - now)),
                })
                continue
            if not fresh:
                cached_rec = self.repository.source_cache_get(source, key, now)
                if isinstance(cached_rec, dict):
                    cached_number = numbers.parse_number(cached_rec.get("number"))
                    if cached_number.matched and cached_number.key == key:
                        records.append((source, cached_rec))
                        statuses.append({"source": source, "status": STATUS_OK, "cached": True,
                                         "latencyMs": 0, "httpStatus": 0})
                        continue
            try:
                outcome = adapter.fetch(parsed, self.http_client, max_stills=max_stills)
            except Exception as error:
                outcome = FetchOutcome(source, STATUS_ERROR,
                                       error=scrub_secrets(f"{type(error).__name__}: {str(error)[:180]}"))
            if not isinstance(outcome, FetchOutcome):
                outcome = FetchOutcome(source, STATUS_ERROR, error="adapter_invalid")
            outcome.source = source
            if outcome.record is not None:
                outcome.record = scrub_record(outcome.record)

            if outcome.status == STATUS_OK:
                got = numbers.parse_number((outcome.record or {}).get("number") if isinstance(outcome.record, dict) else "")
                if not isinstance(outcome.record, dict) or not got.matched or got.key != key:
                    outcome = FetchOutcome(
                        source, STATUS_ERROR, latency_ms=outcome.latency_ms,
                        http_status=outcome.http_status, error="number_mismatch",
                        host=outcome.host, url=outcome.url,
                    )
                else:
                    record = dict(outcome.record)
                    record["number"] = display
                    record["key"] = key
                    outcome.record = record
                    if persist:
                        try:
                            self.repository.source_cache_put(source, key, record, source_ttl, now)
                        except Exception as error:
                            self._warn(f"AVHelper scraper 写单源缓存失败（{source}/{display}）：{scrub_secrets(error)[:160]}")

            if outcome.status in (STATUS_OK, STATUS_NOT_FOUND, STATUS_ERROR, STATUS_BLOCKED, STATUS_RATE_LIMITED):
                cooldown = now + cooldown_span if outcome.status in (STATUS_BLOCKED, STATUS_RATE_LIMITED) else 0.0
                try:
                    self.repository.note_health(
                        source, outcome.status, now=now, http_status=outcome.http_status,
                        latency_ms=outcome.latency_ms, error=outcome.error, cooldown_until=cooldown,
                    )
                except Exception as error:
                    self._warn(f"AVHelper scraper 写源健康失败（{source}）：{scrub_secrets(error)[:160]}")
                if cooldown and self.http_client is not None and outcome.url:
                    try:
                        self.http_client.note_blocked(outcome.url, outcome.error)
                    except Exception:
                        pass

            public = outcome.public(cached=False)
            if outcome.status in (STATUS_BLOCKED, STATUS_RATE_LIMITED):
                public["cooldownUntil"] = int(now + cooldown_span)
            if outcome.status == STATUS_OK:
                public.pop("error", None)
                statuses.append(public)
                records.append((source, outcome.record))
            else:
                statuses.append(public)
                if outcome.status not in (STATUS_NOT_FOUND, STATUS_SKIPPED):
                    self._warn(
                        f"AVHelper scraper {display} 来源 {source} 失败："
                        f"{public.get('error') or outcome.status}"
                    )

        partial = any(_degraded(item) for item in statuses)
        if records:
            meta, field_sources = merge_records(parsed, records, max_stills=max_stills)
            payload: Dict[str, Any] = {
                "success": True,
                "number": display,
                "key": key,
                "meta": meta,
                "field_sources": field_sources,
                "sources": statuses,
                "partial": bool(partial),
                "stale": False,
                "cached": False,
                "fetched_at": now,
                "fetched_at_text": _now_text(now),
                "settings_sources": enabled,
            }
            if persist:
                stored = {k: v for k, v in payload.items() if k not in ("success", "cached", "stale")}
                try:
                    self.repository.meta_cache_put(
                        key, display, stored, field_sources, statuses,
                        int(config["cache_ttl_hours"]) * 3600, now,
                    )
                except Exception as error:
                    self._warn(f"AVHelper scraper 写聚合缓存失败（{display}）：{scrub_secrets(error)[:160]}")
            return payload

        # 全部来源都失败/跳过：只读旧缓存降级，绝不把失败写进缓存。
        if persist:
            stale = self.repository.meta_cache_get(key, None)
            if stale and isinstance(stale.get("payload"), dict):
                payload = copy.deepcopy(stale["payload"])
                payload.update(
                    success=True, number=display, key=key, cached=True, stale=True, partial=True,
                    sources=statuses, message="全部来源失败，返回上次成功缓存",
                    fetched_at=stale.get("fetched_at", 0),
                    fetched_at_text=_now_text(float(stale.get("fetched_at") or 0)),
                )
                return payload
        return {
            "success": False,
            "error": "all_sources_failed",
            "message": "所有刮削源均失败或被跳过，且没有可用旧缓存",
            "number": display,
            "key": key,
            "sources": statuses,
            "partial": True,
            "stale": False,
            "cached": False,
            "fetched_at": now,
        }


def scrub_record(record: Any) -> Any:
    """确保单源记录里不会混入密钥形态的字符串（缓存与返回值都走这里）。"""
    if isinstance(record, dict):
        return {str(k): scrub_record(v) for k, v in record.items() if k not in ("raw", "headers", "cookies")}
    if isinstance(record, list):
        return [scrub_record(item) for item in record]
    if isinstance(record, str):
        return scrub_secrets(record) if ("token=" in record.lower() or "://" in record and "@" in record) else record
    return record
