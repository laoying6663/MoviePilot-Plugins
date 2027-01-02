"""本地整理队列：持久化任务、完成判定、硬链接/复制/移动、恢复与洗版/字幕边界。"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import detect, numbers, planner, writer
from .config import ConfigError
from .organize_config import (
    DEFAULT_ORGANIZE_SETTINGS,
    ORGANIZE_SETTINGS_KEY,
    normalize_organize_settings,
    paths_overlap,
    validate_absolute_path,
)
from .planner import PlanError
from .models import scrub_secrets

logger = logging.getLogger("AVHelper.scraper.organizer")

OBSERVATIONS_KEY = "organize_observations"
LEASE_SECONDS = 300
OBSERVATION_KEEP_SECONDS = 14 * 86400

_JOB_COLUMNS = (
    "id", "number_key", "number", "source_path", "source_identity_json", "target_dir", "target_path",
    "state", "reason", "attempts", "lease_until", "next_retry_at", "mode", "config_snapshot_json",
    "result_json", "created_at", "updated_at", "finished_at",
)
_LEDGER_COLUMNS = (
    "id", "job_id", "number_key", "number", "source_path", "source_identity_json", "target_dir",
    "video_path", "video_identity_json", "nfo_path", "poster_path", "extrafanart_dir", "mode",
    "state", "created_at", "updated_at",
)
_JOB_UPDATABLE = {
    "number_key", "number", "source_path", "source_identity_json", "target_dir", "target_path",
    "state", "reason", "attempts", "lease_until", "next_retry_at", "mode", "config_snapshot_json",
    "result_json", "updated_at", "finished_at",
}
_LEDGER_UPDATABLE = {
    "number_key", "number", "source_path", "source_identity_json", "target_dir", "video_path",
    "video_identity_json", "nfo_path", "poster_path", "extrafanart_dir", "mode", "state", "updated_at",
}


def _load_json(text: Any, default: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    try:
        value = json.loads(text) if text else default
    except (TypeError, ValueError):
        return default
    return value if value is not None else default


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _now_text(stamp: Any) -> str:
    try:
        value = float(stamp or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))


def _norm_path(path: Any) -> str:
    return str(Path(str(path or "")).expanduser().absolute())


def _parse_local_time(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if re.fullmatch(r"\d{9,13}", text):
        stamp = float(text)
        return stamp / 1000.0 if stamp > 1e11 else stamp
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(text[:19], fmt))
        except (ValueError, OverflowError):
            continue
    return None


class OrganizeRepository:
    """organize_job / organize_ledger 的 SQL 读写（复用 Store 连接与写锁）。"""

    def __init__(self, store: Any):
        self.store = store

    def _exec(self, sql: str, args: tuple = (), fetch: bool = False) -> Any:
        return self.store._exec(sql, args, fetch=fetch)

    def _exec_count(self, sql: str, args: tuple = ()) -> int:
        return self.store._exec_count(sql, args)

    # ---------- job ----------

    def _job_row(self, row: Any) -> Optional[Dict[str, Any]]:
        if not row:
            return None
        data = dict(zip(_JOB_COLUMNS, row))
        data["attempts"] = int(data.get("attempts") or 0)
        for key in ("lease_until", "next_retry_at", "created_at", "updated_at", "finished_at"):
            data[key] = float(data.get(key) or 0)
        data["config_snapshot"] = _load_json(data.pop("config_snapshot_json", "{}"), {})
        data["result"] = _load_json(data.pop("result_json", "{}"), {})
        return data

    def job_get(self, job_id: str) -> Optional[Dict[str, Any]]:
        rows = self._exec(
            "SELECT " + ",".join(_JOB_COLUMNS) + " FROM organize_job WHERE id=?", (str(job_id or ""),), fetch=True
        )
        return self._job_row(rows[0]) if rows else None

    def job_by_source(self, source_path: str) -> Optional[Dict[str, Any]]:
        rows = self._exec(
            "SELECT " + ",".join(_JOB_COLUMNS) + " FROM organize_job WHERE source_path=?",
            (str(source_path or ""),), fetch=True,
        )
        return self._job_row(rows[0]) if rows else None

    def job_add(self, job: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], bool]:
        args = (
            job.get("id"), job.get("number_key", ""), job.get("number", ""), job.get("source_path"),
            job.get("source_identity_json", "{}"), job.get("target_dir", ""), job.get("target_path", ""),
            job.get("state", "queued"), job.get("reason", ""), int(job.get("attempts") or 0),
            float(job.get("lease_until") or 0), float(job.get("next_retry_at") or 0),
            job.get("mode", ""), job.get("config_snapshot_json", "{}"), job.get("result_json", "{}"),
            float(job.get("created_at") or 0), float(job.get("updated_at") or 0),
            float(job.get("finished_at") or 0),
        )
        self._exec(
            "INSERT OR IGNORE INTO organize_job(" + ",".join(_JOB_COLUMNS) + ") VALUES("
            + ",".join("?" * len(_JOB_COLUMNS)) + ")", args,
        )
        stored = self.job_by_source(str(job.get("source_path") or "")) or self.job_get(str(job.get("id") or ""))
        created = bool(stored and stored.get("id") == job.get("id"))
        return stored, created

    def job_list(self, limit: int = 100, states: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit or 100), 500))
        sql = "SELECT " + ",".join(_JOB_COLUMNS) + " FROM organize_job"
        args: List[Any] = []
        if states:
            sql += " WHERE state IN (" + ",".join("?" * len(states)) + ")"
            args.extend(states)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        args.append(limit)
        rows = self._exec(sql, tuple(args), fetch=True) or []
        return [row for row in (self._job_row(item) for item in rows) if row]

    def job_counts(self) -> Dict[str, int]:
        rows = self._exec("SELECT state, COUNT(*) FROM organize_job GROUP BY state", fetch=True) or []
        out: Dict[str, int] = {
            "queued": 0, "waiting": 0, "ready": 0, "running": 0, "done": 0,
            "failed": 0, "skipped": 0, "canceled": 0,
        }
        for state, count in rows:
            out[str(state or "")] = int(count or 0)
        return out

    def claim_next(self, now: float, lease_seconds: int = LEASE_SECONDS, *, poll: bool = True) -> Optional[Dict[str, Any]]:
        """原子领取下一个可执行/可复查任务；等待中的任务只在 next_retry_at 到期后领取。"""
        now = float(now)
        for _ in range(5):
            if poll:
                rows = self._exec(
                    "SELECT id,state FROM organize_job WHERE state IN ('queued','ready','waiting') "
                    "AND next_retry_at<=? ORDER BY created_at ASC, id ASC LIMIT 1", (now,), fetch=True,
                )
            else:
                rows = self._exec(
                    "SELECT id,state FROM organize_job WHERE state IN ('queued','ready') "
                    "ORDER BY created_at ASC, id ASC LIMIT 1", (), fetch=True,
                )
            if not rows:
                return None
            job_id, state = rows[0]
            changed = self._exec_count(
                "UPDATE organize_job SET state='running', attempts=attempts+1, lease_until=?, updated_at=?, "
                "reason='' WHERE id=? AND state=?",
                (now + float(lease_seconds), now, job_id, state),
            )
            if changed:
                return self.job_get(str(job_id))
        return None

    def update_job(self, job_id: str, fields: Dict[str, Any], *, only_state: Optional[str] = None) -> bool:
        updates = {key: value for key, value in fields.items() if key in _JOB_UPDATABLE}
        if not updates:
            return False
        sql = "UPDATE organize_job SET " + ",".join(f"{key}=?" for key in updates) + " WHERE id=?"
        args: List[Any] = [*updates.values(), str(job_id)]
        if only_state:
            sql += " AND state=?"
            args.append(str(only_state))
        return bool(self._exec_count(sql, tuple(args)))

    def mark_waiting(self, job_id: str, *, reason: str, next_retry_at: float, now: float,
                     fields: Optional[Dict[str, Any]] = None) -> bool:
        # 等待复查不消耗重试次数（领取时 +1，这里减回 1）。
        sets = [
            "state='waiting'", "attempts=CASE WHEN attempts>0 THEN attempts-1 ELSE 0 END",
            "reason=?", "next_retry_at=?", "lease_until=0", "updated_at=?",
        ]
        args: List[Any] = [str(reason), float(next_retry_at), float(now)]
        for key, value in (fields or {}).items():
            if key in _JOB_UPDATABLE and key not in ("state", "reason", "next_retry_at", "lease_until"):
                sets.append(f"{key}=?")
                args.append(value)
        args.append(str(job_id))
        return bool(self._exec_count(
            "UPDATE organize_job SET " + ",".join(sets) + " WHERE id=? AND state='running'", tuple(args)
        ))

    def recover_running(self, now: float, *, force: bool = False) -> int:
        if force:
            # 插件启动时进程内不应再有活着的 worker：上一进程遗留的 running 一律回收。
            return self._exec_count(
                "UPDATE organize_job SET state='queued', reason='lease_expired', lease_until=0, "
                "next_retry_at=0, updated_at=? WHERE state='running'",
                (float(now),),
            )
        return self._exec_count(
            "UPDATE organize_job SET state='queued', reason='lease_expired', lease_until=0, "
            "next_retry_at=0, updated_at=? WHERE state='running' AND (lease_until<=? OR lease_until=0)",
            (float(now), float(now)),
        )

    def cancel_job(self, job_id: str, now: float) -> bool:
        return bool(self._exec_count(
            "UPDATE organize_job SET state='canceled', reason='canceled', lease_until=0, next_retry_at=0, "
            "finished_at=?, updated_at=? WHERE id=? AND state NOT IN ('done','canceled')",
            (float(now), float(now), str(job_id)),
        ))

    def retry_job(self, job_id: str, now: float, *, identity_json: Optional[str] = None) -> bool:
        if identity_json is not None:
            return bool(self._exec_count(
                "UPDATE organize_job SET state='queued', attempts=0, reason='', lease_until=0, "
                "next_retry_at=0, finished_at=0, result_json='{}', source_identity_json=?, updated_at=? "
                "WHERE id=? AND state IN ('failed','skipped','canceled')",
                (str(identity_json), float(now), str(job_id)),
            ))
        return bool(self._exec_count(
            "UPDATE organize_job SET state='queued', attempts=0, reason='', lease_until=0, "
            "next_retry_at=0, finished_at=0, result_json='{}', updated_at=? "
            "WHERE id=? AND state IN ('failed','skipped','canceled')",
            (float(now), str(job_id)),
        ))

    # ---------- ledger ----------

    def _ledger_row(self, row: Any) -> Optional[Dict[str, Any]]:
        if not row:
            return None
        data = dict(zip(_LEDGER_COLUMNS, row))
        data["source_identity"] = _load_json(data.pop("source_identity_json", "{}"), {})
        data["video_identity"] = _load_json(data.pop("video_identity_json", "{}"), {})
        for key in ("created_at", "updated_at"):
            data[key] = float(data.get(key) or 0)
        return data

    def ledger_get_by_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        rows = self._exec(
            "SELECT " + ",".join(_LEDGER_COLUMNS) + " FROM organize_ledger WHERE job_id=?",
            (str(job_id or ""),), fetch=True,
        )
        return self._ledger_row(rows[0]) if rows else None

    def ledger_get_by_source(self, source_path: str) -> Optional[Dict[str, Any]]:
        rows = self._exec(
            "SELECT " + ",".join(_LEDGER_COLUMNS) + " FROM organize_ledger WHERE source_path=? "
            "ORDER BY updated_at DESC, id DESC LIMIT 1", (str(source_path or ""),), fetch=True,
        )
        return self._ledger_row(rows[0]) if rows else None

    def ledger_get_by_video(self, video_path: str) -> Optional[Dict[str, Any]]:
        rows = self._exec(
            "SELECT " + ",".join(_LEDGER_COLUMNS) + " FROM organize_ledger WHERE video_path=? "
            "ORDER BY updated_at DESC, id DESC LIMIT 1", (str(video_path or ""),), fetch=True,
        )
        return self._ledger_row(rows[0]) if rows else None

    def ledger_create(self, job_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        existing = self.ledger_get_by_job(job_id)
        if existing:
            return existing
        values = {
            "job_id": str(job_id), "number_key": "", "number": "", "source_path": "",
            "source_identity_json": "{}", "target_dir": "", "video_path": "", "video_identity_json": "{}",
            "nfo_path": "", "poster_path": "", "extrafanart_dir": "", "mode": "", "state": "placing",
            "created_at": float(fields.get("now") or time.time()), "updated_at": float(fields.get("now") or time.time()),
        }
        for key in ("number_key", "number", "source_path", "target_dir", "video_path", "mode", "state"):
            if key in fields:
                values[key] = str(fields[key] or "")
        for key in ("source_identity_json", "video_identity_json"):
            source_key = key.replace("_json", "")
            if source_key in fields:
                values[key] = _json(fields[source_key] or {})
            elif key in fields:
                values[key] = fields[key]
        cols = list(values.keys())
        self._exec(
            "INSERT OR IGNORE INTO organize_ledger(" + ",".join(cols) + ") VALUES(" + ",".join("?" * len(cols)) + ")",
            tuple(values[col] for col in cols),
        )
        return self.ledger_get_by_job(job_id)

    def ledger_update(self, job_id: str, **fields: Any) -> bool:
        updates: Dict[str, Any] = {}
        for key, value in fields.items():
            if key == "now":
                updates["updated_at"] = float(value)
            elif key == "source_identity":
                updates["source_identity_json"] = _json(value or {})
            elif key == "video_identity":
                updates["video_identity_json"] = _json(value or {})
            elif key == "source_identity_json":
                updates["source_identity_json"] = str(value or "{}")
            elif key == "video_identity_json":
                updates["video_identity_json"] = str(value or "{}")
            elif key in _LEDGER_UPDATABLE:
                updates[key] = value
        if not updates:
            return False
        sql = "UPDATE organize_ledger SET " + ",".join(f"{key}=?" for key in updates) + " WHERE job_id=?"
        return bool(self._exec_count(sql, (*updates.values(), str(job_id))))

    def ledger_count(self) -> int:
        rows = self._exec("SELECT COUNT(*) FROM organize_ledger", fetch=True) or [(0,)]
        return int(rows[0][0] or 0)


class _Cancelled(Exception):
    pass


class Organizer:
    """整理队列门面：扫描、入队、处理、恢复、配置与状态。"""

    def __init__(self, store: Any, scraper: Any, *, emby_refresh: Optional[Callable[[], bool]] = None,
                 link_func: Optional[Callable[[Any, Any], None]] = None,
                 blocked_provider: Optional[Callable[[], Dict[str, Any]]] = None,
                 file_resolver: Optional[Callable[[Dict[str, Any]], Any]] = None,
                 binding_provider: Optional[Callable[[], Dict[str, Any]]] = None,
                 now: Optional[Callable[[], float]] = None, logger_obj: Any = None):
        self.store = store
        self.scraper = scraper
        self.repository = OrganizeRepository(store)
        self._emby_refresh = emby_refresh
        self._link = link_func or os.link
        self._blocked_provider = blocked_provider
        self._file_resolver = file_resolver
        self._binding_provider = binding_provider
        self._now = now or time.time
        self._logger = logger_obj or logger
        self._lock = threading.Lock()

    # ---------- settings ----------

    def raw_settings(self) -> Dict[str, Any]:
        """存储在插件 kv 里的原始整理设置（不含 MP 目录派生覆盖）。"""
        raw = None
        try:
            raw = self.store.kv_get(ORGANIZE_SETTINGS_KEY, None)
        except Exception as error:
            self._warn("读取整理设置失败，使用默认值：%s" % scrub_secrets(error)[:160])
        try:
            return normalize_organize_settings(raw or {})
        except ConfigError as error:
            self._warn("整理设置非法，回退默认值：%s" % scrub_secrets(error)[:160])
            return dict(DEFAULT_ORGANIZE_SETTINGS)

    def _binding_info(self) -> Dict[str, Any]:
        provider = self._binding_provider
        if not callable(provider):
            return {}
        try:
            info = provider()
        except Exception as error:
            self._warn("读取 MP 目录绑定失败：%s" % scrub_secrets(type(error).__name__))
            return {}
        return info if isinstance(info, dict) else {}

    def _binding_error(self) -> str:
        """显式 MP 目录绑定失效时返回可读原因（高级覆盖且旧路径可用时不阻塞）。"""
        info = self._binding_info()
        if str(info.get("mode") or "") != "explicit":
            return ""
        error = str(info.get("error") or "")
        if not error:
            return ""
        if info.get("advanced"):
            stored = self.raw_settings()
            if stored.get("library_dir") or stored.get("incoming_dirs"):
                return ""
        return str(info.get("errorMessage") or error)

    @staticmethod
    def _fill_missing_dirs(effective: Dict[str, Any], download_dir: str, library_dir: str) -> Dict[str, Any]:
        """自动匹配/高级覆盖补空：仅旧路径为空时补推导目录，并做重叠保护。"""
        add_library = not effective.get("library_dir") and bool(library_dir)
        add_incoming = not effective.get("incoming_dirs") and bool(download_dir)
        candidate_incoming = [download_dir] if add_incoming else list(effective.get("incoming_dirs") or [])
        candidate_library = library_dir if add_library else str(effective.get("library_dir") or "")
        overlap = bool(candidate_library) and any(
            paths_overlap(item, candidate_library) for item in candidate_incoming
        )
        if add_library and not overlap:
            effective["library_dir"] = library_dir
        if add_incoming and not overlap:
            effective["incoming_dirs"] = [download_dir]
        return effective

    def settings(self) -> Dict[str, Any]:
        """生效整理设置：显式 MP 目录绑定时用派生下载/整理目录，其余沿用存储设置。

        派生值只在运行时叠加，不写回 kv；save_settings 永远基于 raw_settings 合并。
        """
        stored = self.raw_settings()
        info = self._binding_info()
        mode = str(info.get("mode") or "")
        error = str(info.get("error") or "")
        download_dir = str(info.get("downloadDir") or "").strip()
        library_dir = str(info.get("libraryDir") or "").strip()
        effective = dict(stored)
        if mode == "auto" and not error:
            # 自动匹配仅补空：已有旧整理路径保持旧行为，新装/未配置时才用推荐目录。
            # 收件目录优先采用本次下载实际生效的保存路径（旧 savePath 仍生效时与之一致）。
            effective_download = str(info.get("effectiveSavePath") or download_dir or "").strip()
            return self._fill_missing_dirs(effective, effective_download, library_dir)
        if mode != "explicit":
            return stored
        advanced = bool(info.get("advanced"))
        if advanced:
            if error:
                return effective
            # 高级覆盖时旧 savePath 生效：收件目录与下载实际路径保持一致，旧路径为空才补推导。
            effective_download = str(info.get("effectiveSavePath") or download_dir or "").strip()
            return self._fill_missing_dirs(effective, effective_download, library_dir)
        if error:
            return stored
        if library_dir:
            effective["library_dir"] = library_dir
        if download_dir:
            effective["incoming_dirs"] = [download_dir]
        return effective

    def save_settings(self, patch: Any) -> Dict[str, Any]:
        if not isinstance(patch, dict):
            raise ConfigError("整理设置必须是 JSON 对象")
        base = self.raw_settings()
        merged = dict(base)
        for key in DEFAULT_ORGANIZE_SETTINGS:
            if key in patch:
                merged[key] = patch[key]
        normalized = normalize_organize_settings(merged)
        self.store.kv_set(ORGANIZE_SETTINGS_KEY, normalized)
        return self.settings()

    def reset_settings(self) -> Dict[str, Any]:
        normalized = normalize_organize_settings({})
        self.store.kv_set(ORGANIZE_SETTINGS_KEY, normalized)
        return self.settings()

    # ---------- observations ----------

    def _apply_observations(self, updates: Dict[str, Any], now: float) -> None:
        if not updates:
            return
        clean_updates = {key: value for key, value in updates.items() if isinstance(value, dict)}
        cutoff = float(now) - OBSERVATION_KEEP_SECONDS

        def mutate(current: Any) -> Dict[str, Any]:
            data = dict(current) if isinstance(current, dict) else {}
            data.update(clean_updates)
            for key in list(data.keys()):
                value = data.get(key)
                if not isinstance(value, dict) or float(value.get("last_seen") or 0) < cutoff:
                    data.pop(key, None)
            return data

        try:
            self.store.kv_update(OBSERVATIONS_KEY, mutate)
        except Exception as error:
            self._warn("保存完成判定观察失败：%s" % scrub_secrets(error)[:160])

    def _observations(self) -> Dict[str, Any]:
        try:
            data = self.store.kv_get(OBSERVATIONS_KEY, {})
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    # ---------- blocked occupancy（活动下载 / 洗版占用） ----------

    def _blocked(self) -> Dict[str, Any]:
        raw: Dict[str, Any] = {}
        failed = False
        try:
            if callable(self._blocked_provider):
                raw = self._blocked_provider()
            else:
                raw = self._queue_blocked()
            if not isinstance(raw, dict):
                failed = True
                raw = {}
        except Exception as error:
            # 读取占用状态失败时按「已占用」处理（fail closed）：宁可不整理/不删源。
            self._warn("读取活动下载/洗版占用失败（按占用处理）：%s" % scrub_secrets(type(error).__name__))
            failed = True
            raw = {}
        keys = set()
        for item in raw.get("numberKeys") or []:
            parsed = numbers.parse_number(item)
            if parsed.matched:
                keys.add(parsed.key)
            elif str(item or "").strip():
                keys.add(str(item).strip().upper())
        wash_keys = set()
        for item in raw.get("washNumberKeys") or []:
            parsed = numbers.parse_number(item)
            if parsed.matched:
                wash_keys.add(parsed.key)
            elif str(item or "").strip():
                wash_keys.add(str(item).strip().upper())
        wash_paths = {detect._normcase(item) for item in (raw.get("washPaths") or []) if str(item or "").strip()}
        return {"numberKeys": keys, "washNumberKeys": wash_keys, "washPaths": wash_paths, "error": failed}

    def _queue_blocked(self) -> Dict[str, Any]:
        """默认从插件现有下载队列 kv:queue 读取活动条目与洗版占用（不修改队列）。"""
        entries = self.store.kv_get("queue", []) or []
        keys: List[str] = []
        wash_keys: List[str] = []
        wash_paths: List[str] = []
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            state = str(entry.get("state") or "").strip().lower()
            if state in ("canceled", "failed"):
                continue
            number = str(entry.get("number") or "")
            parsed = numbers.parse_number(number)
            key = parsed.key if parsed.matched else ""
            if key:
                keys.append(key)
            if str(entry.get("wash_mode") or "").strip():
                if key:
                    wash_keys.append(key)
                for old in entry.get("replace_old_paths") or []:
                    if str(old or "").strip():
                        wash_paths.append(str(old))
        return {"numberKeys": keys, "washNumberKeys": wash_keys, "washPaths": wash_paths}

    def _blocked_reason(self, path: Path, keys: Iterable[str], blocked: Dict[str, Any]) -> str:
        if blocked.get("error"):
            return "blocked_state_unavailable"
        if detect._normcase(path) in blocked["washPaths"]:
            return "wash_occupied"
        candidate_keys = {str(item) for item in keys if item}
        if candidate_keys & blocked["washNumberKeys"]:
            return "wash_occupied"
        if candidate_keys & blocked["numberKeys"]:
            return "active_download"
        return ""

    # ---------- scanning & enqueue ----------

    def scan(self, *, enqueue: bool = True, now: Optional[float] = None) -> Dict[str, Any]:
        settings = self.settings()
        if not settings["enabled"]:
            return {"success": False, "error": "disabled", "message": "整理核心未启用"}
        binding_error = self._binding_error()
        if binding_error:
            return {"success": False, "error": "mp_directory_invalid", "message": binding_error}
        now = float(now if now is not None else self._now())
        scanned = detect.scan_video_files(settings["incoming_dirs"], settings["incomplete_dirs"])
        observations = self._observations()
        updates: Dict[str, Any] = {}
        stable: List[Dict[str, Any]] = []
        waiting: List[Dict[str, Any]] = []
        quarantined: List[Dict[str, Any]] = []
        blocked_list: List[Dict[str, Any]] = []
        enqueued: List[Dict[str, Any]] = []
        errors = list(scanned.get("errors") or [])
        blocked = self._blocked()
        for path in scanned.get("files") or []:
            key = str(path)
            parsed_name = numbers.parse_number(path.name)
            if parsed_name.matched:
                why_blocked = self._blocked_reason(path, [parsed_name.key], blocked)
                if why_blocked:
                    blocked_list.append({"path": key, "reason": why_blocked})
                    continue
            det = detect.detect_completion(
                path,
                incoming_dirs=settings["incoming_dirs"],
                incomplete_dirs=settings["incomplete_dirs"],
                observation=observations.get(key),
                now=now,
                settle_seconds=settings["settle_seconds"],
                grace_seconds=0,
            )
            if det.get("observation"):
                updates[key] = det["observation"]
            item = {"path": key, "state": det["state"], "reason": det["reason"]}
            if det["state"] == "stable":
                stable.append(item)
                if enqueue:
                    queued = self.enqueue_path(path, origin="scan", now=now)
                    if queued.get("queued") or queued.get("dedupe"):
                        enqueued.append({
                            "path": key, "jobId": (queued.get("job") or {}).get("id", ""),
                            "queued": bool(queued.get("queued")), "dedupe": bool(queued.get("dedupe")),
                        })
                    elif queued.get("error"):
                        errors.append({"path": key, "error": str(queued["error"])})
            elif det["state"] == "waiting":
                waiting.append(item)
            elif det["state"] in ("quarantine", "outside", "invalid"):
                quarantined.append(item)
        self._apply_observations(updates, now)
        return {
            "success": True,
            "scanned": len(scanned.get("files") or []),
            "stableCount": len(stable),
            "waitingCount": len(waiting),
            "quarantinedCount": len(quarantined),
            "blockedCount": len(blocked_list),
            "enqueuedCount": sum(1 for item in enqueued if item["queued"]),
            "stable": stable[:200],
            "waiting": waiting[:200],
            "quarantined": quarantined[:200],
            "blocked": blocked_list[:200],
            "enqueued": enqueued[:200],
            "errors": errors[:100],
        }

    def _under_incoming(self, path: Path, settings: Dict[str, Any]) -> bool:
        return any(detect.lexical_within(path, root) for root in settings["incoming_dirs"])

    def _under_incomplete(self, path: Path, settings: Dict[str, Any]) -> bool:
        return any(
            detect.lexical_within(path, root) or detect.resolve_within(path, root)
            for root in settings["incomplete_dirs"]
        )

    def enqueue_path(self, path: Any, *, finished_at: Optional[float] = None, download_active: bool = False,
                     origin: str = "manual", number: Any = None, now: Optional[float] = None) -> Dict[str, Any]:
        settings = self.settings()
        now = float(now if now is not None else self._now())
        if not settings["enabled"]:
            return {"queued": False, "error": "disabled", "message": "整理核心未启用"}
        binding_error = self._binding_error()
        if binding_error:
            return {"queued": False, "error": "mp_directory_invalid", "message": binding_error}
        raw = str(path or "").strip()
        if not raw:
            return {"queued": False, "error": "missing_path", "message": "缺少源文件路径"}
        src = Path(raw).expanduser()
        if not src.is_absolute():
            return {"queued": False, "error": "path_must_be_absolute", "message": "源路径必须是绝对路径"}
        if not self._under_incoming(src, settings):
            return {"queued": False, "error": "outside_incoming", "message": "源文件不在已配置的收件目录内"}
        if not any(detect.resolve_within(src, root) for root in settings["incoming_dirs"]):
            return {"queued": False, "error": "outside_incoming",
                    "message": "源文件解析符号链接后不在已配置的收件目录内"}
        if self._under_incomplete(src, settings):
            return {"queued": False, "error": "incomplete_dir", "message": "文件位于未完成隔离目录，禁止整理"}
        if src.is_symlink():
            return {"queued": False, "error": "symlink", "message": "不支持整理符号链接"}
        if not src.exists() or not src.is_file():
            return {"queued": False, "error": "missing_or_not_file", "message": "源文件不存在或不是普通文件"}
        if detect.is_temporary_name(src.name) or not detect.is_video_name(src.name):
            return {"queued": False, "error": "unsupported_file", "message": "临时文件或非视频文件不会入队"}

        parsed = numbers.parse_number(number) if number not in (None, "") else None
        if not parsed or not parsed.matched:
            parsed = numbers.parse_number(src.name)
        if not parsed.matched:
            return {"queued": False, "error": "invalid_number", "message": "无法从文件名或提示番号识别番号"}
        source_str = str(src)
        ledger = self.repository.ledger_get_by_source(source_str)
        if ledger and ledger.get("state") == "done":
            video = str(ledger.get("video_path") or "")
            if video and Path(video).is_file():
                return {"queued": False, "dedupe": True, "reason": "already_done",
                        "message": "该源文件已整理完成", "ledger": self._ledger_public(ledger)}
        existing = self.repository.job_by_source(source_str)
        if existing:
            return {"queued": False, "dedupe": True, "reason": "already_queued",
                    "message": "该源文件已有整理任务", "job": self._job_public(existing)}
        blocked = self._blocked()
        checked_keys = {parsed.key}
        filename_parsed = numbers.parse_number(src.name)
        if filename_parsed.matched:
            checked_keys.add(filename_parsed.key)
        why_blocked = self._blocked_reason(src, checked_keys, blocked)
        if why_blocked:
            message = "该番号正在下载中，暂不整理" if why_blocked == "active_download" else "该番号/文件正被洗版流程占用，暂不整理"
            return {"queued": False, "error": why_blocked, "message": message}
        identity = detect.file_identity(src) or {}
        job_id = hashlib.sha1(f"{detect._normcase(source_str)}|{parsed.key}".encode("utf-8")).hexdigest()[:16]
        snapshot = {
            "signal": {
                "finished_at": float(finished_at) if finished_at is not None else None,
                "download_active": bool(download_active),
                "origin": str(origin or "manual"),
            }
        }
        job = {
            "id": job_id, "number_key": parsed.key, "number": parsed.display_number,
            "source_path": source_str, "source_identity_json": _json(identity),
            "target_dir": "", "target_path": "", "state": "queued", "reason": "", "attempts": 0,
            "lease_until": 0, "next_retry_at": 0, "mode": settings["mode"],
            "config_snapshot_json": _json(snapshot), "result_json": "{}",
            "created_at": now, "updated_at": now, "finished_at": 0,
        }
        stored, created = self.repository.job_add(job)
        if not stored:
            return {"queued": False, "error": "enqueue_failed", "message": "写入整理队列失败"}
        if not created:
            return {"queued": False, "dedupe": True, "reason": "already_queued",
                    "message": "该源文件已有整理任务", "job": self._job_public(stored)}
        self._info("整理任务入队：%s（%s）" % (parsed.display_number, origin))
        return {"queued": True, "dedupe": False, "job": self._job_public(stored), "message": "已加入整理队列"}

    def enqueue_from_download_entry(self, entry: Any, now: Optional[float] = None) -> Dict[str, Any]:
        """下载完成钩子入口：自动整理关闭时无操作；洗版条目（merge/replace）一律交给洗版处理。"""
        settings = self.settings()
        if not isinstance(entry, dict):
            return {"queued": False, "reason": "invalid_entry"}
        if not settings["enabled"]:
            return {"queued": False, "reason": "disabled"}
        binding_error = self._binding_error()
        if binding_error:
            return {"queued": False, "reason": "mp_directory_invalid", "message": binding_error}
        if not settings.get("auto_from_downloads"):
            return {"queued": False, "reason": "auto_disabled"}
        wash_mode = str(entry.get("wash_mode") or "").strip().lower()
        if wash_mode:
            return {"queued": False, "reason": "wash_delegated", "message": "洗版条目交给现有洗版流程"}
        save_path = entry.get("savePath") or entry.get("path") or ""
        if not save_path:
            return {"queued": False, "reason": "no_path"}
        now = float(now if now is not None else self._now())
        finished_at = _parse_local_time(entry.get("finished_at"))
        if finished_at is None and entry.get("finished_at") is None:
            finished_at = now  # 下载完成钩子没有时刻时按当前时刻施加宽限期
        root = Path(str(save_path).replace("\\", "/"))
        if not root.is_absolute():
            return {"queued": False, "reason": "path_must_be_absolute"}
        hint_parsed = numbers.parse_number(entry.get("number")) if entry.get("number") else numbers.ParsedNumber()
        candidates: List[Tuple[Path, str]] = []
        if root.is_dir():
            # 下载器记录的 savePath 是保存目录，同一目录里可能还有同番号旧版本/其它任务文件。
            # 必须由调用方按种子 hash 解析出「本次下载所属文件」；无法核实归属就跳过，绝不猜。
            if not callable(self._file_resolver):
                return {"queued": False, "reason": "download_files_unverified",
                        "message": "savePath 是目录且未提供按种子 hash 核实文件列表的解析器，已跳过"}
            try:
                resolved_files = self._file_resolver(entry)
            except Exception as error:
                self._warn("按种子解析下载文件失败：%s" % scrub_secrets(type(error).__name__))
                resolved_files = None
            if not isinstance(resolved_files, (list, tuple)) or not resolved_files:
                return {"queued": False, "reason": "download_files_unverified",
                        "message": "无法根据下载任务 hash 核实所属文件，已跳过"}
            for raw_file in resolved_files:
                if not isinstance(raw_file, str) or not raw_file.strip():
                    continue
                item = Path(raw_file.strip())
                if not item.is_absolute():
                    item = root / item
                if item.is_symlink():
                    continue
                try:
                    item_resolved = item.resolve(strict=False)
                    root_resolved = root.resolve(strict=False)
                    item_resolved.relative_to(root_resolved)
                except (OSError, ValueError):
                    continue
                if not item_resolved.is_file() or item_resolved.is_symlink():
                    continue
                if not detect.is_video_name(item_resolved.name):
                    continue
                parsed_item = numbers.parse_number(item_resolved.name)
                if hint_parsed.matched:
                    if parsed_item.matched and parsed_item.key != hint_parsed.key:
                        continue
                    chosen = hint_parsed.display_number
                elif parsed_item.matched:
                    chosen = parsed_item.display_number
                else:
                    continue
                candidates.append((item_resolved, chosen))
            if not candidates:
                return {"queued": False, "reason": "download_files_unverified",
                        "message": "解析到的下载文件与任务番号/目录不匹配，已跳过"}
        else:
            if not detect.is_video_name(root.name):
                return {"queued": False, "reason": "no_video", "results": []}
            parsed_file = numbers.parse_number(root.name)
            if hint_parsed.matched and parsed_file.matched and parsed_file.key != hint_parsed.key:
                return {"queued": False, "reason": "number_mismatch",
                        "message": "文件名番号与下载条目番号不一致，已跳过"}
            chosen = entry.get("number") if hint_parsed.matched else (parsed_file.display_number if parsed_file.matched else "")
            candidates = [(root, chosen)]
        results: List[Dict[str, Any]] = []
        queued_any = False
        for candidate, chosen_number in candidates[:20]:
            res = self.enqueue_path(
                candidate, finished_at=finished_at, download_active=False, origin="download_hook",
                number=chosen_number, now=now,
            )
            results.append(res)
            queued_any = queued_any or bool(res.get("queued"))
        if not results:
            return {"queued": False, "reason": "no_video", "results": []}
        first_reason = results[0].get("reason") or results[0].get("error") or ""
        return {"queued": queued_any, "reason": first_reason, "results": results}

    # ---------- processing ----------

    def recover_stale(self, now: Optional[float] = None, *, force: bool = False) -> int:
        now = float(now if now is not None else self._now())
        count = self.repository.recover_running(now, force=force)
        if count:
            self._info("整理队列恢复过期运行任务：%d 条" % count)
        return count

    def run_pending(self, limit: int = 20, now: Optional[float] = None) -> Dict[str, Any]:
        limit = max(1, min(int(limit or 20), 100))
        if not self._lock.acquire(blocking=False):
            return {"success": True, "busy": True, "processed": 0, "results": []}
        try:
            settings = self.settings()
            if not settings["enabled"]:
                return {"success": False, "error": "disabled", "message": "整理核心未启用", "processed": 0}
            binding_error = self._binding_error()
            if binding_error:
                return {"success": False, "error": "mp_directory_invalid", "message": binding_error, "processed": 0}
            if not settings["library_dir"] and not settings["incoming_dirs"]:
                return {"success": True, "processed": 0, "results": []}
            results: List[Dict[str, Any]] = []
            for _ in range(limit):
                current = float(now if now is not None else self._now())
                # 每个任务执行前重读设置，批次中途改配置/关闭整理立即生效。
                settings = self.settings()
                if not settings["enabled"]:
                    break
                job = self.repository.claim_next(current, LEASE_SECONDS)
                if not job:
                    break
                outcome = self._process_claimed(job, settings, current)
                results.append(outcome)
            counts: Dict[str, int] = {}
            for item in results:
                state = str(item.get("state") or "unknown")
                counts[state] = counts.get(state, 0) + 1
            return {"success": True, "processed": len(results), "counts": counts, "results": results}
        finally:
            self._lock.release()

    def process_next(self, now: Optional[float] = None) -> Dict[str, Any]:
        result = self.run_pending(limit=1, now=now)
        if result.get("processed"):
            return {"processed": True, "result": result["results"][0], "state": result["results"][0].get("state")}
        return {"processed": False, **{key: value for key, value in result.items() if key != "results"}}

    def _process_claimed(self, job: Dict[str, Any], settings: Dict[str, Any], now: float) -> Dict[str, Any]:
        job_id = str(job["id"])
        source = Path(str(job["source_path"]))
        try:
            return self._execute(job, settings, now)
        except _Cancelled:
            self._update_running(job_id, {"state": "canceled", "reason": "canceled", "lease_until": 0,
                                          "next_retry_at": 0, "finished_at": now, "updated_at": now})
            return {"jobId": job_id, "state": "canceled", "reason": "canceled"}
        except Exception as error:
            reason = scrub_secrets(f"{type(error).__name__}: {error}")[:160]
            self._warn("整理任务异常（%s）：%s" % (job.get("number") or job_id, reason))
            return self._retry_or_fail(job, "exception", {"error": reason}, settings, now)

    def _update_running(self, job_id: str, fields: Dict[str, Any]) -> bool:
        return self.repository.update_job(job_id, fields, only_state="running")

    def _job_canceled(self, job_id: str) -> bool:
        current = self.repository.job_get(job_id)
        return bool(current and current.get("state") == "canceled")

    def _waiting(self, job: Dict[str, Any], reason: str, retry_at: float, now: float,
                 extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        next_retry = max(float(retry_at), now + 1.0)
        self.repository.mark_waiting(
            str(job["id"]), reason=reason, next_retry_at=next_retry, now=now, fields=extra,
        )
        current = self.repository.job_get(str(job["id"]))
        if current and current.get("state") != "waiting":
            # 运行期间被用户取消：不把结果报成 waiting
            return {"jobId": job["id"], "state": current.get("state", "canceled"),
                    "reason": current.get("reason", "canceled"), "number": job.get("number", "")}
        return {"jobId": job["id"], "state": "waiting", "reason": reason,
                "nextRetryAt": _now_text(next_retry), "number": job.get("number", "")}

    def _stop_job(self, job: Dict[str, Any], state: str, reason: str, now: float,
                  result: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._update_running(str(job["id"]), {
            "state": state, "reason": reason, "lease_until": 0, "next_retry_at": 0,
            "finished_at": now, "updated_at": now, "result_json": _json(result or {}),
        })
        current = self.repository.job_get(str(job["id"]))
        return {"jobId": job["id"], "state": (current or {}).get("state", state),
                "reason": reason, "number": job.get("number", ""), "result": result or {}}

    def _retry_or_fail(self, job: Dict[str, Any], reason: str, result: Dict[str, Any],
                       settings: Dict[str, Any], now: float) -> Dict[str, Any]:
        attempts = int(job.get("attempts") or 0)
        if attempts < int(settings["max_attempts"]):
            delay = min(3600.0, 15.0 * (2 ** max(0, attempts - 1)))
            ok = self._update_running(str(job["id"]), {
                "state": "queued", "reason": reason, "lease_until": 0, "next_retry_at": now + delay,
                "updated_at": now, "result_json": _json(result),
            })
            if ok:
                return {"jobId": job["id"], "state": "queued", "reason": reason,
                        "number": job.get("number", ""), "nextRetryAt": _now_text(now + delay)}
        stopped = self._stop_job(job, "failed", reason, now, result)
        return stopped

    def _execute(self, job: Dict[str, Any], settings: Dict[str, Any], now: float) -> Dict[str, Any]:
        job_id = str(job["id"])
        binding_error = self._binding_error()
        if binding_error:
            return self._stop_job(job, "failed", "mp_directory_invalid", now, {"message": binding_error})
        source = Path(str(job["source_path"]))
        snapshot = job.get("config_snapshot") if isinstance(job.get("config_snapshot"), dict) else {}
        signal = snapshot.get("signal") if isinstance(snapshot.get("signal"), dict) else {}
        finished_at = signal.get("finished_at")
        download_active = bool(signal.get("download_active"))

        if self._job_canceled(job_id):
            raise _Cancelled()

        ledger = self.repository.ledger_get_by_job(job_id) or self.repository.ledger_get_by_source(str(source))
        # 1) 已完成的幂等快速返回
        if ledger and ledger.get("state") == "done":
            video = str(ledger.get("video_path") or "")
            if video and Path(video).is_file():
                self._update_running(job_id, {
                    "state": "done", "reason": "", "lease_until": 0, "next_retry_at": 0,
                    "finished_at": now, "updated_at": now, "target_dir": ledger.get("target_dir", ""),
                    "target_path": video, "result_json": _json({"dedupe": True, "video": video}),
                })
                return {"jobId": job_id, "state": "done", "reason": "already_done", "number": job.get("number", "")}

        # 2) 恢复或完成判定（先于任何刮削网络请求：等待/隔离文件不触发请求）
        recovery = self._recover_from_ledger(ledger, source, settings) if ledger else None
        source_exists = source.exists() and source.is_file() and not source.is_symlink()
        if recovery is None:
            if not source_exists:
                if ledger and ledger.get("target_dir"):
                    return self._stop_job(job, "failed", "source_missing_unverified", now,
                                          {"ledgerState": ledger.get("state", "")})
                return self._stop_job(job, "skipped", "source_missing", now)
            # 入队后、首次执行前源文件被替换：不把替换后的文件当作原任务继续（尤其移动模式）。
            job_identity = _load_json(job.get("source_identity_json"), {})
            if isinstance(job_identity, dict) and job_identity:
                current_identity = detect.file_identity(source)
                if not current_identity or not detect.same_core_identity(current_identity, job_identity):
                    return self._stop_job(job, "failed", "source_changed_since_enqueue", now,
                                          {"source": str(source)})
            observations = self._observations()
            det = detect.detect_completion(
                source,
                incoming_dirs=settings["incoming_dirs"],
                incomplete_dirs=settings["incomplete_dirs"],
                observation=observations.get(str(source)),
                now=now,
                settle_seconds=settings["settle_seconds"],
                grace_seconds=settings["grace_seconds"],
                finished_at=finished_at if isinstance(finished_at, (int, float)) else None,
                download_active=download_active,
            )
            if det.get("observation"):
                self._apply_observations({str(source): det["observation"]}, now)
            if det["state"] == "waiting":
                return self._waiting(job, det["reason"], float(det.get("retry_at") or now + 5.0), now)
            if det["state"] in ("quarantine", "outside", "invalid"):
                return self._stop_job(job, "skipped", det["reason"], now)
            if det["state"] != "stable":
                return self._waiting(job, "unknown_state", now + 5.0, now)
            identity = det.get("identity") or detect.file_identity(source) or {}
        else:
            identity = detect.file_identity(source) or detect.file_identity(Path(recovery["video_path"])) or {}
        if self._job_canceled(job_id):
            raise _Cancelled()
        if recovery is None:
            # 等待/稳定判定后、发起刮削请求前再次检查占用：活动下载/洗版占用/状态不可读时继续等待。
            early = numbers.parse_number(job.get("number") or source.name)
            if not early.matched:
                early = numbers.parse_number(source.name)
            early_keys = []
            if early.matched:
                early_keys.append(early.key)
            early_file = numbers.parse_number(source.name)
            if early_file.matched:
                early_keys.append(early_file.key)
            why_blocked = self._blocked_reason(source, early_keys, self._blocked())
            if why_blocked:
                return self._waiting(job, why_blocked, now + 60.0, now)

        # 3) 解析番号并刮削元数据（恢复场景也需要元数据写 NFO）
        parsed = numbers.parse_number(job.get("number") or source.name)
        if not parsed.matched:
            parsed = numbers.parse_number(source.name)
        if not parsed.matched:
            return self._stop_job(job, "skipped", "invalid_number", now)
        scraped = self.scraper.scrape(parsed.display_number, fresh=False)
        if not scraped.get("success"):
            error = str(scraped.get("error") or "scrape_failed")
            return self._retry_or_fail(job, f"scrape:{error}", {"scrape": scraped.get("sources") or []},
                                       settings, now)
        meta = scraped["meta"]
        meta_parsed = numbers.parse_number(meta.get("number"))
        if not meta_parsed.matched or meta_parsed.key != parsed.key:
            return self._retry_or_fail(job, "scrape_number_mismatch", {}, settings, now)

        # 4) 规划目标
        version_tags: Dict[str, Any] = {}
        filename_parsed = numbers.parse_number(source.name)
        if filename_parsed.matched and filename_parsed.key == parsed.key:
            version_tags = filename_parsed.version_tags
        size_bytes = int(identity.get("size") or 0)
        library = str(settings.get("library_dir") or "").strip()
        ledger = self.repository.ledger_get_by_job(job_id)
        if not library:
            # 恢复场景同样要求当前 library_dir 有效，不再回退到台账旧路径的父目录。
            return self._stop_job(job, "failed", "library_dir_required", now)
        if recovery is not None:
            target_dir = Path(str(recovery["target_dir"]))
            target_path = Path(str(recovery["video_path"]))
            plan = {"relative_dir": str(target_dir), "route_index": None, "profile": {}}
            mode_used = str((ledger or {}).get("mode") or settings["mode"])
        else:
            try:
                plan = planner.plan_target(meta, version_tags, settings, source.name, size_bytes=size_bytes)
            except PlanError as error:
                return self._stop_job(job, "failed", f"plan:{error}", now)
            target_dir = Path(library) / plan["relative_dir"]
            target_path = target_dir / plan["file_name"]
            mode_used = settings["mode"]

        if recovery is None:
            # 放置前重查活动下载/洗版占用；占用或状态读取失败时等待，不执行硬链接/复制/移动。
            blocked = self._blocked()
            blocked_keys = [parsed.key]
            if filename_parsed.matched:
                blocked_keys.append(filename_parsed.key)
            why_blocked = self._blocked_reason(source, blocked_keys, blocked)
            if why_blocked:
                return self._waiting(job, why_blocked, now + 60.0, now)

        try:
            target_dir = self._ensure_target_dir(Path(library), target_dir)
        except FileExistsError:
            return self._stop_job(job, "failed", "target_conflict:not_directory", now)
        except OSError as error:
            return self._retry_or_fail(job, f"target_dir_error:{type(error).__name__}", {}, settings, now)
        except ValueError as error:
            reason = str(error) or "target_outside_library"
            if reason == "target_symlink":
                return self._stop_job(job, "failed", "target_conflict:symlink", now)
            return self._stop_job(job, "failed", reason, now)
        target_path = target_dir / target_path.name

        # 4.1) 恢复场景：待删源只在目标目录已校验且当前移动授权仍有效时删除，并再次核对双方身份。
        if recovery is not None:
            fresh_ledger = self.repository.ledger_get_by_job(job_id) or ledger or {}
            if recovery.get("needs_unlink"):
                expected_source = (
                    fresh_ledger.get("source_identity")
                    if isinstance(fresh_ledger.get("source_identity"), dict) and fresh_ledger.get("source_identity")
                    else recovery.get("ledger_source_id")
                )
                ok, why = self._precheck_move_unlink(
                    source, target_path, settings, expected_source, recovery.get("ledger_target_id") or None,
                    job_id=job_id, require_samefile=bool(recovery.get("same_inode")),
                )
                if not ok:
                    wait_code = why.split(":", 1)[1] if why.startswith("move_blocked:") else why
                    if wait_code in ("active_download", "wash_occupied", "blocked_state_unavailable",
                                     "move_state_unavailable"):
                        return self._waiting(job, wait_code, now + 60.0, now)
                    return self._stop_job(job, "failed", why, now, {"target": str(target_path)})
                if self._job_canceled(job_id):
                    raise _Cancelled()
                try:
                    os.unlink(source)
                except OSError as error:
                    return self._retry_or_fail(job, f"move_unlink_failed:{type(error).__name__}",
                                               {}, settings, now)
                target_identity = recovery.get("ledger_target_id") or (
                    fresh_ledger.get("source_identity") if recovery.get("same_inode") else {}
                )
                if not isinstance(target_identity, dict) or not target_identity:
                    target_identity = detect.file_identity(target_path) or {}
                self.repository.ledger_update(
                    job_id, state="video_placed", video_identity=target_identity, now=now,
                )
            elif str(recovery.get("state") or "") in ("placing", "copying"):
                target_identity = detect.file_identity(target_path) or {}
                self.repository.ledger_update(
                    job_id, state="video_placed", video_identity=target_identity, now=now,
                )

        # 5) 放置视频（恢复正常跳过）
        if recovery is None:
            if self._job_canceled(job_id):
                raise _Cancelled()
            existing_target = target_path.exists() or target_path.is_symlink()
            same_source = False
            if existing_target and not target_path.is_symlink() and source_exists and target_path.is_file():
                same_source = detect.same_core_identity(detect.file_identity(source), detect.file_identity(target_path))
            if existing_target and not same_source:
                state = "skipped" if settings["conflict_policy"] == "skip" else "failed"
                return self._stop_job(job, state, "target_conflict", now,
                                      {"target": str(target_path)})
            ledger = self.repository.ledger_create(
                job_id,
                number_key=parsed.key, number=meta_parsed.display_number, source_path=str(source),
                source_identity=identity, target_dir=str(target_dir), video_path=str(target_path),
                mode=mode_used, state="placing", now=now,
            )
            if not ledger:
                return self._retry_or_fail(job, "ledger_create_failed", {}, settings, now)
            # 失败后重试可能改了模式或模板：放置前用当前规划重置意图记录（不覆盖其他任务的台账）。
            self.repository.ledger_update(
                job_id, number_key=parsed.key, number=meta_parsed.display_number,
                source_path=str(source), source_identity=identity, target_dir=str(target_dir),
                video_path=str(target_path), mode=mode_used, state="placing",
                video_identity={}, now=now,
            )
            if not existing_target:
                try:
                    placement = self._place_video(
                        job, ledger, source, target_path, mode_used, settings, now,
                        expected_source_identity=identity,
                    )
                    mode_used = placement["mode_used"]
                    source_exists = not placement.get("source_removed", False) and source.exists()
                except OSError as error:
                    if _is_cross_device(error):
                        return self._stop_job(job, "failed", "cross_device", now,
                                              {"mode": mode_used, "target": str(target_path)})
                    return self._retry_or_fail(job, f"place_failed:{type(error).__name__}", {}, settings, now)
                except ValueError as error:
                    code = str(error)
                    wait_code = code.split(":", 1)[1] if code.startswith("move_blocked:") else code
                    if wait_code in ("active_download", "wash_occupied", "blocked_state_unavailable",
                                     "move_state_unavailable"):
                        return self._waiting(job, wait_code, now + 60.0, now)
                    return self._stop_job(job, "failed", code, now)
            else:
                # 目标已是同一硬链接（同 inode）：只补台账，继续写元数据
                tgt_id = detect.file_identity(target_path) or {}
                self.repository.ledger_update(
                    job_id, state="video_placed", video_identity=tgt_id, mode=mode_used, now=now,
                )
            self.repository.update_job(job_id, {
                "target_dir": str(target_dir), "target_path": str(target_path),
                "source_identity_json": _json(identity), "updated_at": now, "mode": mode_used,
            }, only_state="running")
            ledger = self.repository.ledger_get_by_job(job_id)

        # 6) 写 NFO/封面/剧照
        if self._job_canceled(job_id):
            raise _Cancelled()
        scrape_settings = self.scraper.settings()
        writer_options = {
            "write_nfo": settings["write_nfo"],
            "write_poster": settings["write_poster"],
            "write_extrafanart": settings["write_extrafanart"],
            "badge_enabled": scrape_settings.get("badge_enabled", True),
            "poster_anchor": scrape_settings.get("poster_anchor", "smart"),
            "max_stills": scrape_settings.get("max_stills", 20),
            "conflict_policy": settings["conflict_policy"],
        }
        write_meta = meta
        if isinstance(version_tags, dict) and version_tags.get("is_zh_sub"):
            # 文件名里的中字版本标记（如 -C）与元数据标签同等用于封面角标。
            write_meta = dict(meta)
            badge = meta.get("badge") if isinstance(meta.get("badge"), dict) else {}
            write_meta["badge"] = {**badge, "is_zh_sub": True}
        try:
            writer_obj = writer.MetadataWriter(self.scraper.http_client(scrape_settings))
            write_result = writer_obj.write(write_meta, target_dir, video_path=target_path, options=writer_options)
        except Exception as error:
            reason = f"writer_exception:{type(error).__name__}"
            return self._retry_or_fail(job, reason, {"error": scrub_secrets(str(error))[:160]}, settings, now)

        summary = self._summarize_writer(write_result)
        if not write_result.get("success"):
            reason = str(write_result.get("error") or "writer_failed")
            if reason == "conflict":
                # 预检冲突：不写任何元数据，交人工处理
                return self._stop_job(job, "failed", "metadata_conflict", now,
                                      {**summary, "video": str(target_path)})
            return self._retry_or_fail(job, f"writer:{reason}", {**summary, "video": str(target_path)},
                                       settings, now)
        if write_result.get("conflicts"):
            return self._stop_job(job, "failed", "metadata_conflict", now,
                                  {**summary, "video": str(target_path)})

        # 7) 成功收尾：更新台账与任务
        files = write_result.get("files") or {}
        nfo_path = str(target_dir / files["nfo"]) if files.get("nfo") else ""
        poster_path = str(target_dir / files["poster"]) if files.get("poster") else ""
        extra_dir = str(target_dir / "extrafanart") if files.get("extrafanart") else ""
        self.repository.ledger_update(
            job_id, state="done", target_dir=str(target_dir), video_path=str(target_path),
            nfo_path=nfo_path, poster_path=poster_path, extrafanart_dir=extra_dir, now=now,
        )
        refreshed = self._refresh_emby()
        summary["embyRefresh"] = bool(refreshed)
        ok = self._update_running(job_id, {
            "state": "done", "reason": "", "lease_until": 0, "next_retry_at": 0,
            "finished_at": now, "updated_at": now, "target_dir": str(target_dir),
            "target_path": str(target_path), "result_json": _json(summary),
        })
        if not ok:
            return {"jobId": job_id, "state": "canceled", "reason": "canceled"}
        self._info("整理完成：%s → %s" % (meta_parsed.display_number, target_path.name))
        return {"jobId": job_id, "state": "done", "reason": "", "number": meta_parsed.display_number,
                "target": str(target_path), "result": summary}

    # ---------- placement / recovery ----------

    def _ensure_target_dir(self, library: Path, target_dir: Path) -> Path:
        library = Path(library)
        target_dir = Path(target_dir)
        if library.is_symlink():
            raise ValueError("library_symlink")
        if library.exists() and not library.is_dir():
            raise ValueError("library_not_directory")
        if not library.exists():
            library.mkdir(parents=True, exist_ok=True)
        if library.is_symlink() or not library.is_dir():
            raise ValueError("library_symlink")
        try:
            rel = target_dir.relative_to(library)
        except ValueError:
            raise ValueError("target_outside_library")
        if not rel.parts:
            raise ValueError("target_outside_library")
        current = library
        for part in rel.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("target_symlink")
            if current.exists():
                if not current.is_dir():
                    raise FileExistsError(str(current))
            else:
                current.mkdir()
        lib_res = str(library.resolve())
        tgt_res = str(target_dir.resolve())
        try:
            if os.path.commonpath([lib_res, tgt_res]) != lib_res:
                raise ValueError("target_outside_library")
        except ValueError:
            raise ValueError("target_outside_library")
        return target_dir

    def _copy_atomic(self, source: Path, target: Path) -> Dict[str, int]:
        """复制到同目录临时文件、fsync 后以不覆盖方式挂到目标名，返回实际写入文件身份。"""
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() or target.is_symlink():
            raise FileExistsError(str(target))
        fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".avhelper.tmp", dir=str(target.parent))
        try:
            # 身份取自实际写入句柄的 fstat（不是关闭后按临时文件路径重读）。
            with os.fdopen(fd, "wb") as out_handle:
                with open(source, "rb") as in_handle:
                    shutil.copyfileobj(in_handle, out_handle, 1024 * 1024)
                out_handle.flush()
                os.fsync(out_handle.fileno())
                temp_identity = detect.identity_from_stat(os.fstat(out_handle.fileno()))
            src_stat = os.stat(source)
            if int(temp_identity.get("size", 0)) != int(src_stat.st_size):
                raise OSError("copy_size_mismatch")
            if target.exists() or target.is_symlink():
                raise FileExistsError(str(target))
            # 优先用硬链接把临时文件原子挂到目标名（目标已存在时绝不覆盖）。
            try:
                os.link(temp_name, target)
                target_now = detect.file_identity(target)
                if not target_now or not detect.same_core_identity(target_now, temp_identity):
                    raise OSError("copy_target_changed")
                os.unlink(temp_name)
                return temp_identity
            except FileExistsError:
                raise
            except OSError as error:
                unsupported = {
                    errno.EPERM, errno.EACCES, errno.EINVAL,
                    getattr(errno, "ENOTSUP", errno.EINVAL),
                    getattr(errno, "EOPNOTSUPP", errno.EINVAL),
                }
                if getattr(error, "errno", None) not in unsupported:
                    raise
                # 文件系统不支持硬链接（如部分 exFAT/FAT）：以 O_EXCL 排他创建目标，
                # 用实际 fd 写入并记录 fstat 身份；异常清理前核实目标仍是本函数创建的文件。
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                out_fd = os.open(str(target), flags, 0o600)
                try:
                    with open(temp_name, "rb") as in_handle:
                        while True:
                            chunk = in_handle.read(1024 * 1024)
                            if not chunk:
                                break
                            view = memoryview(chunk)
                            while view:
                                written = os.write(out_fd, view)
                                if written <= 0:
                                    raise OSError("copy_write_failed")
                                view = view[written:]
                    os.fsync(out_fd)
                    out_stat = os.fstat(out_fd)
                    out_identity = detect.identity_from_stat(out_stat)
                except Exception:
                    try:
                        fail_identity = detect.identity_from_stat(os.fstat(out_fd))
                    except OSError:
                        fail_identity = None
                    try:
                        os.close(out_fd)
                    except OSError:
                        pass
                    if fail_identity:
                        current = detect.file_identity(target)
                        if current and detect.same_core_identity(current, fail_identity):
                            try:
                                os.unlink(target)
                            except OSError:
                                pass
                    raise
                os.close(out_fd)
                os.unlink(temp_name)
                return out_identity
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    def _move_authorized(self, settings: Dict[str, Any]) -> bool:
        if not settings.get("move_enabled"):
            return False
        return str(settings.get("mode") or "") == "move" or str(settings.get("cross_device_policy") or "") == "move"

    def _precheck_source_for_move(self, source: Path, settings: Dict[str, Any],
                                  expected_source_identity: Any) -> Tuple[bool, str]:
        if not self._move_authorized(settings):
            return False, "move_not_authorized"
        if source.is_symlink() or not source.is_file():
            return False, "move_source_invalid"
        if not any(
            detect.lexical_within(source, root) and detect.resolve_within(source, root)
            for root in (settings.get("incoming_dirs") or [])
        ):
            return False, "move_source_outside_incoming"
        if self._under_incomplete(source, settings):
            return False, "move_source_incomplete"
        current = detect.file_identity(source)
        if not current:
            return False, "move_source_invalid"
        if isinstance(expected_source_identity, dict) and expected_source_identity:
            if not detect.same_core_identity(current, expected_source_identity):
                return False, "move_source_changed"
        return True, ""

    def _precheck_move_unlink(self, source: Path, target: Path, settings: Dict[str, Any],
                              expected_source_identity: Any,
                              expected_target_identity: Any = None, *,
                              job_id: Optional[str] = None,
                              require_samefile: bool = False) -> Tuple[bool, str]:
        """删源前的统一安全闸：重读当前设置/任务状态/占用，再核对源与目标身份。"""
        fresh = settings
        if job_id is not None:
            try:
                fresh = self.settings()
            except Exception:
                return False, "move_state_unavailable"
            if not fresh.get("enabled", False):
                return False, "move_not_authorized"
            job = self.repository.job_get(str(job_id))
            if not job or str(job.get("state") or "") != "running":
                return False, "job_not_running"
            parsed_job = numbers.parse_number(job.get("number") or source.name)
            parsed_file = numbers.parse_number(source.name)
            keys = []
            if parsed_job.matched:
                keys.append(parsed_job.key)
            if parsed_file.matched:
                keys.append(parsed_file.key)
            blocked = self._blocked()
            why_blocked = self._blocked_reason(source, keys, blocked)
            if why_blocked:
                return False, ("move_blocked:wash_occupied" if why_blocked == "wash_occupied"
                               else f"move_blocked:{why_blocked}")
        ok, why = self._precheck_source_for_move(source, fresh, expected_source_identity)
        if not ok:
            return False, why
        if target.is_symlink() or not target.is_file():
            return False, "move_target_invalid"
        target_now = detect.file_identity(target)
        if not target_now:
            return False, "move_target_invalid"
        if isinstance(expected_target_identity, dict) and expected_target_identity:
            if not detect.same_core_identity(target_now, expected_target_identity):
                return False, "move_target_changed"
        else:
            source_now = detect.file_identity(source)
            if not source_now or not detect.same_core_identity(source_now, target_now):
                return False, "move_target_changed"
        if require_samefile:
            try:
                if not os.path.samefile(source, target):
                    return False, "move_target_changed"
            except OSError:
                return False, "move_target_changed"
        return True, ""

    def _place_video(self, job: Dict[str, Any], ledger: Dict[str, Any], source: Path, target: Path,
                     mode: str, settings: Dict[str, Any], now: float,
                     expected_source_identity: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        job_id = str(job["id"])
        source_identity = (
            dict(expected_source_identity)
            if isinstance(expected_source_identity, dict) and expected_source_identity
            else (detect.file_identity(source) or {})
        )
        current_source = detect.file_identity(source)
        if not current_source or (
            isinstance(expected_source_identity, dict) and expected_source_identity
            and not detect.same_core_identity(current_source, expected_source_identity)
        ):
            raise ValueError("source_changed")

        def finish_placed(mode_used: str, source_removed: bool,
                          identity: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
            target_identity = identity if isinstance(identity, dict) and identity else (detect.file_identity(target) or {})
            self.repository.ledger_update(
                job_id, state="video_placed", video_identity=target_identity,
                source_identity=source_identity, mode=mode_used, now=now,
            )
            return {"mode_used": mode_used, "source_removed": source_removed, "identity": target_identity}

        def copy_then_unlink(mode_used: str) -> Dict[str, Any]:
            ok, why = self._precheck_source_for_move(source, settings, source_identity)
            if not ok:
                raise ValueError(why)
            target_identity = self._copy_atomic(source, target)
            self.repository.ledger_update(
                job_id, state="copying", video_identity=target_identity, mode=mode_used, now=now,
            )
            ok, why = self._precheck_move_unlink(
                source, target, settings, source_identity, target_identity, job_id=job_id,
            )
            if not ok:
                raise ValueError(why)
            os.unlink(source)
            self.repository.ledger_update(
                job_id, state="video_placed", video_identity=target_identity, mode=mode_used, now=now,
            )
            return {"mode_used": mode_used, "source_removed": True, "identity": target_identity}

        if mode == "copy":
            target_identity = self._copy_atomic(source, target)
            return finish_placed("copy", False, target_identity)

        if mode == "hardlink":
            try:
                self._link(source, target)
                return finish_placed("hardlink", False)
            except OSError as error:
                if not _is_cross_device(error):
                    raise
                policy = settings["cross_device_policy"]
                if policy == "copy":
                    target_identity = self._copy_atomic(source, target)
                    return finish_placed("copy", False, target_identity)
                if policy == "move" and settings.get("move_enabled"):
                    return copy_then_unlink("move")
                raise

        if mode == "move":
            ok, why = self._precheck_source_for_move(source, settings, source_identity)
            if not ok:
                raise ValueError(why)
            try:
                self._link(source, target)
            except OSError as error:
                if not _is_cross_device(error):
                    raise
                policy = settings["cross_device_policy"]
                if policy == "fail":
                    raise
                if policy == "copy":
                    target_identity = self._copy_atomic(source, target)
                    return finish_placed("copy", False, target_identity)
                if policy == "move" and settings.get("move_enabled"):
                    return copy_then_unlink("move")
                raise
            # 同盘移动：硬链接成功后必须先确认 target 仍是 source 的硬链接，再读身份/记录台账。
            # 若链接后目标被替换，samefile 失败 -> 不删源、不进 copying。
            try:
                if not os.path.samefile(source, target):
                    raise ValueError("move_target_changed")
            except OSError:
                raise ValueError("move_target_changed")
            target_identity = detect.file_identity(target) or {}
            if not target_identity or not detect.same_core_identity(target_identity, source_identity):
                raise ValueError("move_target_changed")
            self.repository.ledger_update(
                job_id, state="copying", video_identity=target_identity, mode="move", now=now,
            )
            ok, why = self._precheck_move_unlink(
                source, target, settings, source_identity, target_identity,
                job_id=job_id, require_samefile=True,
            )
            if not ok:
                raise ValueError(why)
            os.unlink(source)
            self.repository.ledger_update(
                job_id, state="video_placed", video_identity=target_identity, mode="move", now=now,
            )
            return {"mode_used": "move", "source_removed": True, "identity": target_identity}

        raise ValueError("invalid_mode")

    def _recover_from_ledger(self, ledger: Dict[str, Any], source: Path,
                             settings: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """识别「视频已放置/已复制待删源/已移动但元数据未写完」的中断任务。

        只做核验、不删文件、不改台账；待删源的恢复删除由调用方在完成目录与授权校验后再执行。
        """
        target_text = str(ledger.get("video_path") or "")
        state = str(ledger.get("state") or "")
        if not target_text or state == "done":
            return None
        target = Path(target_text)
        if target.is_symlink() or not target.exists() or not target.is_file():
            return None
        target_id = detect.file_identity(target)
        if not target_id:
            return None
        ledger_target_id = ledger.get("video_identity") if isinstance(ledger.get("video_identity"), dict) else {}
        ledger_source_id = ledger.get("source_identity") if isinstance(ledger.get("source_identity"), dict) else {}
        source_exists = source.exists() and source.is_file() and not source.is_symlink()
        source_id = detect.file_identity(source) if source_exists else None
        target_verified = False
        if ledger_target_id and detect.same_core_identity(target_id, ledger_target_id):
            target_verified = True
        elif source_id and detect.same_core_identity(target_id, source_id):
            target_verified = True
        if state == "placing" and not ledger_target_id:
            # 同盘硬链接移动在更新台账前崩溃：目标需与台账里的源身份一致
            if ledger_source_id and detect.same_core_identity(target_id, ledger_source_id):
                target_verified = True
        if not target_verified:
            return None
        mode = str(ledger.get("mode") or "")
        needs_unlink = False
        if mode == "move" and source_exists and state in ("placing", "copying"):
            current_source_id = detect.file_identity(source)
            if not current_source_id:
                return None
            if ledger_source_id and not detect.same_core_identity(current_source_id, ledger_source_id):
                return None
            if ledger_target_id and not detect.same_core_identity(target_id, ledger_target_id) \
                    and not detect.same_core_identity(target_id, current_source_id):
                return None
            needs_unlink = True
        return {
            "target_dir": str(ledger.get("target_dir") or target.parent),
            "video_path": str(target),
            "needs_unlink": bool(needs_unlink),
            "state": state,
            "ledger_target_id": ledger_target_id,
            "ledger_source_id": ledger_source_id,
            "same_inode": bool(source_id and detect.same_core_identity(target_id, source_id)),
        }

    # ---------- api helpers ----------

    def cancel_job(self, job_id: Any, now: Optional[float] = None) -> Dict[str, Any]:
        now = float(now if now is not None else self._now())
        job = self.repository.job_get(str(job_id or ""))
        if not job:
            return {"success": False, "error": "not_found", "message": "整理任务不存在"}
        if job.get("state") == "done":
            return {"success": False, "error": "already_done", "message": "已完成任务不能取消"}
        ok = self.repository.cancel_job(job["id"], now)
        current = self.repository.job_get(job["id"])
        return {"success": bool(ok), "message": "任务已取消" if ok else "当前状态不能取消",
                "job": self._job_public(current) if current else None}

    def retry_job(self, job_id: Any, now: Optional[float] = None) -> Dict[str, Any]:
        now = float(now if now is not None else self._now())
        job = self.repository.job_get(str(job_id or ""))
        if not job:
            return {"success": False, "error": "not_found", "message": "整理任务不存在"}
        # 用户手动重试时按当前源文件刷新身份（用于此前 source_changed/skipped 的人工确认）。
        source = Path(str(job.get("source_path") or ""))
        identity = detect.file_identity(source) if source.is_file() and not source.is_symlink() else None
        ok = self.repository.retry_job(job["id"], now, identity_json=_json(identity or {}))
        current = self.repository.job_get(job["id"])
        return {"success": bool(ok), "message": "已重新入队" if ok else "只有失败/跳过/已取消任务可以重试",
                "job": self._job_public(current) if current else None}

    def status(self) -> Dict[str, Any]:
        settings = self.settings()
        now = float(self._now())
        counts = self.repository.job_counts()
        jobs = [self._job_public(job) for job in self.repository.job_list(limit=50)]
        observations = self._observations()
        try:
            ledger_count = self.repository.ledger_count()
        except Exception:
            ledger_count = 0
        pending = sum(int(counts.get(key, 0)) for key in ("queued", "waiting", "ready", "running"))
        info = self._binding_info()
        return {
            "success": True,
            "settings": settings,
            "binding": info.get("public") if isinstance(info.get("public"), dict) else None,
            "counts": counts,
            "pending": pending,
            "ledgerCount": ledger_count,
            "observations": len(observations),
            "jobs": jobs,
            "generatedAt": _now_text(now),
            "generatedAtEpoch": now,
        }

    def _job_public(self, job: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": job.get("id", ""),
            "number": job.get("number", ""),
            "numberKey": job.get("number_key", ""),
            "sourcePath": job.get("source_path", ""),
            "targetDir": job.get("target_dir", ""),
            "targetPath": job.get("target_path", ""),
            "state": job.get("state", ""),
            "reason": job.get("reason", ""),
            "attempts": int(job.get("attempts") or 0),
            "mode": job.get("mode", ""),
            "result": job.get("result") if isinstance(job.get("result"), dict) else {},
            "createdAt": _now_text(job.get("created_at")),
            "updatedAt": _now_text(job.get("updated_at")),
            "finishedAt": _now_text(job.get("finished_at")),
            "nextRetryAt": _now_text(job.get("next_retry_at")),
        }

    def _ledger_public(self, ledger: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "jobId": ledger.get("job_id", ""),
            "number": ledger.get("number", ""),
            "sourcePath": ledger.get("source_path", ""),
            "targetDir": ledger.get("target_dir", ""),
            "videoPath": ledger.get("video_path", ""),
            "state": ledger.get("state", ""),
            "mode": ledger.get("mode", ""),
        }

    def _summarize_writer(self, result: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(result, dict):
            return {"error": "invalid_writer_result"}
        out: Dict[str, Any] = {
            "success": bool(result.get("success")),
            "partial": bool(result.get("partial")),
            "files": result.get("files") or {},
            "written": list(result.get("written") or [])[:100],
            "skipped": list(result.get("skipped") or [])[:100],
            "conflicts": list(result.get("conflicts") or [])[:20],
            "errors": [scrub_secrets(item)[:200] for item in (result.get("errors") or [])][:20],
            "warnings": list(result.get("warnings") or [])[:20],
            "badge": result.get("badge") or {},
            "stills": result.get("stills") or {},
        }
        if result.get("error"):
            out["error"] = str(result.get("error"))
        return out

    def _refresh_emby(self) -> bool:
        if not callable(self._emby_refresh):
            return False
        try:
            return bool(self._emby_refresh())
        except Exception as error:
            self._warn("整理完成后通知 Emby 刷新失败：%s" % scrub_secrets(type(error).__name__))
            return False

    def _info(self, message: str) -> None:
        try:
            self._logger.info(message[:300])
        except Exception:
            pass

    def _warn(self, message: str) -> None:
        try:
            self._logger.warning(message[:400])
        except Exception:
            pass


def _is_cross_device(error: OSError) -> bool:
    if getattr(error, "errno", None) == errno.EXDEV:
        return True
    return getattr(error, "winerror", None) in (17, 18)
