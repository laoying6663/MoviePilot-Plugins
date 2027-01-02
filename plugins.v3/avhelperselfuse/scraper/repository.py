"""刮削缓存与源健康统计的 SQLite 读写（复用插件 Store 的连接/锁）。"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from .models import (
    STATUS_BLOCKED,
    STATUS_ERROR,
    STATUS_NOT_FOUND,
    STATUS_OK,
    STATUS_RATE_LIMITED,
    scrub_secrets,
)

_HEALTH_COLUMNS = (
    "source", "success_count", "empty_count", "error_count", "blocked_count",
    "consecutive_failures", "last_status", "last_http_status", "last_latency_ms",
    "last_error", "last_success_at", "last_failure_at", "last_empty_at",
    "cooldown_until", "updated_at",
)


def _json_load(text: Any, default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


class ScrapeRepository:
    """所有新表的 SQL 都集中在这里；不修改既有业务表。"""

    def __init__(self, store: Any):
        self.store = store

    def _exec(self, sql: str, args: tuple = (), fetch: bool = False) -> Any:
        return self.store._exec(sql, args, fetch=fetch)

    def _exec_count(self, sql: str, args: tuple = ()) -> int:
        return self.store._exec_count(sql, args)

    # ---------- 单源缓存 ----------

    def source_cache_get(self, source: str, key: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        now = time.time() if now is None else float(now)
        rows = self._exec(
            "SELECT payload_json, fetched_at, expires_at FROM scrape_source_cache "
            "WHERE cache_key=? AND expires_at>?",
            (f"{source}:{key}", now), fetch=True,
        )
        if not rows:
            return None
        payload = _json_load(rows[0][0], None)
        return payload if isinstance(payload, dict) else None

    def source_cache_put(self, source: str, key: str, payload: Dict[str, Any],
                         ttl_seconds: int, now: Optional[float] = None) -> None:
        now = time.time() if now is None else float(now)
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        self._exec(
            "INSERT INTO scrape_source_cache(cache_key, source, number_key, payload_json, fetched_at, expires_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET "
            "source=excluded.source, number_key=excluded.number_key, payload_json=excluded.payload_json, "
            "fetched_at=excluded.fetched_at, expires_at=excluded.expires_at",
            (f"{source}:{key}", source, key, text, now, now + max(1, int(ttl_seconds))),
        )

    # ---------- 聚合缓存 ----------

    def meta_cache_get(self, key: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """``now=None`` 时忽略过期时间（用于全部源失败后的旧缓存降级）。"""
        rows = self._exec(
            "SELECT number, payload_json, field_sources_json, source_status_json, fetched_at, expires_at "
            "FROM scrape_meta_cache WHERE number_key=?",
            (key,), fetch=True,
        )
        if not rows:
            return None
        number, payload_raw, fields_raw, status_raw, fetched_at, expires_at = rows[0]
        if now is not None and float(expires_at or 0) <= float(now):
            return None
        payload = _json_load(payload_raw, None)
        if not isinstance(payload, dict):
            return None
        return {
            "number": str(number or ""),
            "payload": payload,
            "field_sources": _json_load(fields_raw, {}),
            "source_status": _json_load(status_raw, []),
            "fetched_at": float(fetched_at or 0),
            "expires_at": float(expires_at or 0),
        }

    def meta_cache_put(self, key: str, number: str, payload: Dict[str, Any],
                       field_sources: Dict[str, str], source_status: List[Dict[str, Any]],
                       ttl_seconds: int, now: Optional[float] = None) -> None:
        now = time.time() if now is None else float(now)
        self._exec(
            "INSERT INTO scrape_meta_cache(number_key, number, payload_json, field_sources_json, "
            "source_status_json, fetched_at, expires_at) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(number_key) DO UPDATE SET number=excluded.number, payload_json=excluded.payload_json, "
            "field_sources_json=excluded.field_sources_json, source_status_json=excluded.source_status_json, "
            "fetched_at=excluded.fetched_at, expires_at=excluded.expires_at",
            (
                key, str(number or ""),
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                json.dumps(field_sources or {}, ensure_ascii=False, separators=(",", ":")),
                json.dumps(source_status or [], ensure_ascii=False, separators=(",", ":")),
                now, now + max(1, int(ttl_seconds)),
            ),
        )

    # ---------- 源健康统计 ----------

    def note_health(self, source: str, status: str, *, now: Optional[float] = None,
                    http_status: int = 0, latency_ms: int = 0, error: str = "",
                    cooldown_until: float = 0.0) -> None:
        source = str(source or "").strip()
        if not source or status not in (STATUS_OK, STATUS_NOT_FOUND, STATUS_ERROR, STATUS_BLOCKED, STATUS_RATE_LIMITED):
            return
        now = time.time() if now is None else float(now)
        error_text = scrub_secrets(error)[:240] if status not in (STATUS_OK, STATUS_NOT_FOUND) else ""
        success_inc = 1 if status == STATUS_OK else 0
        empty_inc = 1 if status == STATUS_NOT_FOUND else 0
        error_inc = 1 if status == STATUS_ERROR else 0
        blocked_inc = 1 if status in (STATUS_BLOCKED, STATUS_RATE_LIMITED) else 0
        ok_like = status in (STATUS_OK, STATUS_NOT_FOUND)
        consecutive = 0 if ok_like else 1
        cooldown = 0.0 if ok_like else max(0.0, float(cooldown_until or 0.0))
        last_ok = now if status == STATUS_OK else 0.0
        last_fail = now if not ok_like else 0.0
        last_empty = now if status == STATUS_NOT_FOUND else 0.0
        # 成功/无结果时时间字段用 excluded 覆盖（0 表示不适用）；失败时保留原有成功时间。
        sql = (
            "INSERT INTO scrape_health(" + ",".join(_HEALTH_COLUMNS) + ") "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(source) DO UPDATE SET "
            "success_count=scrape_health.success_count+excluded.success_count, "
            "empty_count=scrape_health.empty_count+excluded.empty_count, "
            "error_count=scrape_health.error_count+excluded.error_count, "
            "blocked_count=scrape_health.blocked_count+excluded.blocked_count, "
            "consecutive_failures=CASE WHEN excluded.last_status IN ('ok','not_found') THEN 0 "
            "ELSE scrape_health.consecutive_failures+1 END, "
            "last_status=excluded.last_status, last_http_status=excluded.last_http_status, "
            "last_latency_ms=excluded.last_latency_ms, last_error=excluded.last_error, "
            "last_success_at=CASE WHEN excluded.last_success_at>0 THEN excluded.last_success_at "
            "ELSE scrape_health.last_success_at END, "
            "last_failure_at=CASE WHEN excluded.last_failure_at>0 THEN excluded.last_failure_at "
            "ELSE scrape_health.last_failure_at END, "
            "last_empty_at=CASE WHEN excluded.last_empty_at>0 THEN excluded.last_empty_at "
            "ELSE scrape_health.last_empty_at END, "
            "cooldown_until=CASE WHEN excluded.last_status IN ('ok','not_found') THEN 0 "
            "WHEN excluded.cooldown_until>scrape_health.cooldown_until THEN excluded.cooldown_until "
            "ELSE scrape_health.cooldown_until END, "
            "updated_at=excluded.updated_at"
        )
        self._exec(sql, (
            source, success_inc, empty_inc, error_inc, blocked_inc, consecutive, status,
            max(0, int(http_status or 0)), max(0, int(latency_ms or 0)), error_text,
            last_ok, last_fail, last_empty, cooldown, now,
        ))

    def health_get(self, source: str) -> Optional[Dict[str, Any]]:
        rows = self._exec(
            "SELECT " + ",".join(_HEALTH_COLUMNS) + " FROM scrape_health WHERE source=?", (source,), fetch=True
        )
        if not rows:
            return None
        return dict(zip(_HEALTH_COLUMNS, rows[0]))

    def health_all(self) -> List[Dict[str, Any]]:
        rows = self._exec(
            "SELECT " + ",".join(_HEALTH_COLUMNS) + " FROM scrape_health ORDER BY source", (), fetch=True
        ) or []
        return [dict(zip(_HEALTH_COLUMNS, row)) for row in rows]

    # ---------- 维护 ----------

    def purge_expired(self, now: Optional[float] = None) -> Dict[str, int]:
        now = time.time() if now is None else float(now)
        source_removed = self._exec_count("DELETE FROM scrape_source_cache WHERE expires_at<=?", (now,))
        meta_removed = self._exec_count("DELETE FROM scrape_meta_cache WHERE expires_at<=?", (now,))
        return {"sourceCache": int(source_removed), "metaCache": int(meta_removed)}

    def stats(self) -> Dict[str, int]:
        source_rows = self._exec("SELECT COUNT(*) FROM scrape_source_cache", fetch=True) or [(0,)]
        meta_rows = self._exec("SELECT COUNT(*) FROM scrape_meta_cache", fetch=True) or [(0,)]
        return {
            "sourceEntries": int(source_rows[0][0] or 0),
            "metaEntries": int(meta_rows[0][0] or 0),
        }
