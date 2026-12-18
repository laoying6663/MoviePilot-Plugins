# -*- coding: utf-8 -*-
"""MoviePilot V3 插件：Mihomo 控制面板（MihomoPanelSelfUse，自用版）。

基于 LXT-A-X 的 OpenClash 控制面板二次开发，适配飞牛 fnOS Docker 容器部署的 mihomo（metacubex/mihomo）。

能力：
- 状态总览（含全部策略组）、策略组/节点切换、批量/单项测速、规则模式切换、刷新订阅；
- URLTest/Fallback（以及 OpenClash Smart）自动策略组支持手动锁定节点并守护，恢复自动选路；
- 容器部署适配：secret 可为空、实时上下行速率/内存采集（/traffic、/memory）、
  重载配置文件（PUT /configs）、重启内核（POST /restart）、清 DNS/Fake-IP 缓存、运行时快捷开关；
- 访问检查（Mihomo 内核 / MP 网络 / Mihomo 代理三种视角，后台采集 + 缓存）；
- 日志（插件日志 + 内核日志）；
- 远程命令：/mh_status、/mh_check、/mh_node、/mh_mode、/mh_auto、/mh_refresh、/mh_help；
  TG 支持按钮选择组/节点/模式，微信等渠道自动降级为纯文本查询；
- 仪表盘注册（全宽小组件：状态 / 访问检查 / 策略组与节点）。

数据面：
- Mihomo external-controller（容器部署填 http://<飞牛NAS IP>:9090，即映射出来的 9090 端口）；
- secret 即 config.yaml 中的 secret，未设置可留空。
"""
from __future__ import annotations

import asyncio
import collections
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from fastapi import Request

from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase

from .clash_client import (
    AUTO_TYPES,
    DEFAULT_DELAY_TIMEOUT,
    DEFAULT_DELAY_URL,
    ClashApiError,
    ClashClient,
    build_groups,
    build_providers,
    build_status,
    GROUP_TYPES,
    provider_node_index,
    test_delays,
)
from .netcheck import (
    DEFAULT_SITES,
    DEFAULT_TIMEOUT as NETCHECK_TIMEOUT,
    mask_proxy,
    parse_sites,
    run_netcheck,
)

try:
    from app.schemas.types import EventType
    from app.sdk.events import Event, eventmanager
except Exception:  # noqa: BLE001
    EventType = None  # type: ignore
    eventmanager = None  # type: ignore

__all__ = ["MihomoPanelSelfUse"]

_DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": True,
    # 留空：未填写前不向任何示例地址发请求
    "api_url": "",
    "secret": "",
    "timeout": 8,
    "proxy_url": "",
    "delay_test_url": DEFAULT_DELAY_URL,
    "delay_test_timeout": DEFAULT_DELAY_TIMEOUT,
    "auto_refresh": 10,
    "max_delay_concurrency": 8,
    "show_dashboard": True,
    "dashboard_url": "",
    "log_level": "info",
    "netcheck_mode": "kernel",
    "netcheck_interval": 30,
    "netcheck_timeout": 6,
    "netcheck_sites": [dict(site) for site in DEFAULT_SITES],
    "allow_commands": True,
}

_VALID_MODES = ("rule", "global", "direct")
_LOG_BUFFER_SIZE = 500

# PATCH /configs 支持的运行时快捷开关：插件 setting 名 -> mihomo 配置字段
_MANAGE_SETTINGS = {
    "allow_lan": "allow-lan",
    "ipv6": "ipv6",
    "sniffing": "sniffing",
}

# 内核视角访问检查优先寻找的“默认出口”策略组名关键词
_EXPORT_GROUP_KEYWORDS = ("默认代理", "全部节点", "节点选择", "代理", "Proxy", "PROXY", "Select", "选择")

_PM_LOG_RE = re.compile(
    r"^【(?P<level>[A-Za-z]+)】\s*"
    r"(?P<dt>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:[,.]\d+)?\s*"
    r"(?:\[[^\]]*\]\s*)?-\s*(?P<module>\S+)\s*-\s*(?P<msg>.*)$"
)


def normalize_api_url(value: str) -> str:
    """把用户可能填错的地址纠正成 external-controller 根地址。"""
    text = (value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    if not parts.hostname:
        return text
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


def _tail_lines(path: Path, limit: int) -> List[str]:
    """从文件尾部读最后 limit 行（避免整文件加载）。"""
    if limit <= 0 or not path.is_file():
        return []
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            block = 64 * 1024
            data = b""
            while size > 0 and data.count(b"\n") <= limit:
                step = min(block, size)
                size -= step
                handle.seek(size)
                data = handle.read(step) + data
        lines = data.splitlines()[-limit:]
        return [line.decode("utf-8", "replace") for line in lines]
    except OSError:
        return []


def parse_plugin_log_lines(lines: List[str]) -> List[Dict[str, str]]:
    """把 MP 插件日志文本行解析成前端用的 {time, level, text}。"""
    items: List[Dict[str, str]] = []
    for raw in lines:
        text = (raw or "").rstrip()
        if not text:
            continue
        match = _PM_LOG_RE.match(text)
        if not match:
            items.append({"time": "", "level": "info", "text": text})
            continue
        stamp = match.group("dt")
        items.append(
            {
                "time": stamp.split(" ")[-1],
                "level": match.group("level").lower(),
                "text": match.group("msg"),
            }
        )
    return items


def _fmt_bytes(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while number >= 1024 and index < len(units) - 1:
        number /= 1024
        index += 1
    return f"{number:.1f} {units[index]}" if index else f"{int(number)} {units[index]}"


class MihomoPanelSelfUse(_PluginBase):
    """Mihomo 控制面板插件（自用版，适配容器部署的 mihomo）。"""

    plugin_name = "Mihomo 控制面板（自用版）"
    plugin_desc = (
        "在 MoviePilot 里查看和管理容器部署的 Mihomo：状态总览、策略组与节点切换、"
        "批量/单项测速、规则模式切换、刷新订阅、访问检查（内核/MP/Mihomo 三视角）、"
        "重载配置/重启内核/清 DNS 与 Fake-IP 缓存/快捷设置、日志查看；支持自动组锁定、"
        "TG 按钮命令与仪表盘全宽组件。"
    )
    plugin_icon = "https://raw.githubusercontent.com/laoying6663/MoviePilot-Plugins/main/icons/MihomoPanel.png"
    plugin_version = "1.1.0"
    plugin_author = "laoying6663, LXT-A-X"
    author_url = "https://github.com/laoying6663"
    plugin_readme = "https://github.com/laoying6663/MoviePilot-Plugins/blob/main/plugins.v3/mihomopanelselfuse/README.md"
    plugin_config_prefix = "mihomopanelselfuse_"
    plugin_order = 110
    auth_level = 2

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self._config: Dict[str, Any] = dict(_DEFAULT_CONFIG)
        self._enabled = False
        self._log_buffer: Deque[Dict[str, str]] = collections.deque(maxlen=_LOG_BUFFER_SIZE)
        self._log_stop = threading.Event()
        self._log_thread: Optional[threading.Thread] = None
        self._api_ok: Optional[bool] = None
        # 访问检查后台采集
        self._net_cache: Dict[str, Dict[str, Any]] = {}
        self._net_stop = threading.Event()
        self._net_thread: Optional[threading.Thread] = None
        self._net_event = threading.Event()
        self._net_target: Optional[str] = None
        # 自动策略组（URLTest/Fallback/Smart）锁定守护：group -> node
        self._auto_locks: Dict[str, str] = {}
        self._smart_lock_stop = threading.Event()
        self._smart_lock_thread: Optional[threading.Thread] = None
        self._net_progress: Dict[str, Dict[str, Any]] = {}
        # 实时速率 / 内存（/traffic、/memory 流采集缓存）
        self._traffic: Dict[str, Any] = {}
        self._memory_bytes: Optional[int] = None
        self._stats_stop = threading.Event()
        self._stats_thread: Optional[threading.Thread] = None
        # 命令交互缓存（TG 按钮用索引，避免 callback_data 超长）
        self._cmd_groups: List[Dict[str, Any]] = []
        self._cmd_nodes: Dict[str, List[Dict[str, Any]]] = {}
        self._cmd_current_group = ""
        self._cmd_ts = 0.0
        self._cmd_page = 0
        self._cmd_node_page = 0
        self._cmd_current_group_index = -1

    # ------------------------------------------------------------------ 生命周期
    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        merged = dict(_DEFAULT_CONFIG)
        if config:
            merged.update({k: v for k, v in config.items() if v is not None})
        merged["api_url"] = normalize_api_url(str(merged.get("api_url") or ""))
        self._config = merged
        self._enabled = bool(merged.get("enabled"))
        self._api_ok = None
        try:
            logger.info(
                f"插件初始化：enabled={self._enabled}，API={self._config.get('api_url') or '未配置'}，"
                f"命令={'开' if self._config.get('allow_commands') else '关'}"
            )
        except Exception:  # noqa: BLE001
            pass
        self._restart_log_worker()
        self._restart_net_worker()
        self._restart_stats_worker()
        self._restart_smart_lock_worker()

    def get_state(self) -> bool:
        return self._enabled

    def stop_service(self) -> None:
        self._stop_log_worker()
        self._stop_net_worker()
        self._stop_stats_worker()
        self._stop_smart_lock_worker()
        self._enabled = False
        try:
            logger.info("插件已停用")
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 自动策略组锁定守护
    def _restart_smart_lock_worker(self) -> None:
        self._stop_smart_lock_worker()
        if not self._enabled:
            return
        self._smart_lock_stop = threading.Event()
        self._smart_lock_thread = threading.Thread(
            target=self._smart_lock_worker, name="MihomoPanelSelfUse-AutoLock", daemon=True
        )
        self._smart_lock_thread.start()
        logger.info("自动策略组锁定守护线程已启动")

    def _stop_smart_lock_worker(self) -> None:
        try:
            self._smart_lock_stop.set()
        except Exception:  # noqa: BLE001
            pass
        thread = self._smart_lock_thread
        self._smart_lock_thread = None
        if thread and thread.is_alive():
            thread.join(timeout=3)

    def _smart_lock_worker(self) -> None:
        while not self._smart_lock_stop.is_set():
            try:
                asyncio.run(self._smart_lock_check())
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"自动策略组锁定守护失败：{exc}")
            self._smart_lock_stop.wait(15)

    async def _smart_lock_check(self) -> None:
        if not self._auto_locks:
            return
        client = self._client()
        for group, node in list(self._auto_locks.items()):
            try:
                item = await client.proxy(group)
            except ClashApiError:
                continue
            fixed = str(item.get("fixed") or "")
            if fixed != node:
                try:
                    await client.switch(group, node)
                    logger.info(f"自动策略组锁定守护：重新锁定 {group} -> {node}")
                except ClashApiError as exc:
                    logger.warning(f"自动策略组锁定守护恢复失败：{group} -> {node}：{exc.message}")

    # ------------------------------------------------------------------ 访问检查后台采集
    def _restart_net_worker(self) -> None:
        self._stop_net_worker()
        cfg = self._current_config()
        if not self._enabled or not cfg.get("api_url"):
            return
        self._net_stop = threading.Event()
        self._net_event = threading.Event()
        self._net_thread = threading.Thread(
            target=self._net_worker, name="MihomoPanelSelfUse-Netcheck", daemon=True
        )
        self._net_thread.start()
        try:
            logger.info("访问检查采集线程已启动")
        except Exception:  # noqa: BLE001
            pass

    def _stop_net_worker(self) -> None:
        had_thread = bool(self._net_thread and self._net_thread.is_alive())
        try:
            self._net_stop.set()
            self._net_event.set()
        except Exception:  # noqa: BLE001
            pass
        thread = self._net_thread
        self._net_thread = None
        if thread and thread.is_alive():
            thread.join(timeout=3)
        if had_thread:
            try:
                logger.info("访问检查采集线程已停止")
            except Exception:  # noqa: BLE001
                pass

    def _net_worker(self) -> None:
        try:
            asyncio.run(self._net_loop())
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"访问检查采集线程退出：{exc}")

    async def _net_loop(self) -> None:
        stop = self._net_stop
        while not stop.is_set():
            cfg = self._current_config()
            try:
                interval_raw = int(cfg.get("netcheck_interval") or 0)
            except (TypeError, ValueError):
                interval_raw = 30
            target = self._net_target or str(cfg.get("netcheck_mode") or "kernel")
            self._net_target = None
            try:
                data = await self._run_netcheck_once(target)
                self._net_cache[data["mode"]] = {**data, "ts": time.time()}
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"访问检查失败：{exc}")
            if interval_raw > 0:
                self._net_event.wait(max(10, interval_raw))
            else:
                # 0 表示只手动检查：等待刷新事件（api_netcheck refresh=1）
                self._net_event.wait()
            self._net_event.clear()

    def _cached_netcheck(self, mode: str) -> Optional[Dict[str, Any]]:
        data = self._net_cache.get(mode)
        if not data:
            return None
        try:
            interval = int(self._current_config().get("netcheck_interval") or 0)
        except (TypeError, ValueError):
            interval = 30
        if interval <= 0:
            # 只手动检查模式：缓存一直有效，直到用户点刷新
            return {**data, "checking": False, "updated_at": float(data.get("ts") or 0)}
        if time.time() - float(data.get("ts") or 0) > max(10, interval) + 5:
            return None
        return {**data, "checking": False, "updated_at": float(data.get("ts") or 0)}

    # ------------------------------------------------------------------ 插件日志文件
    def _plugin_log_file(self) -> Optional[Path]:
        """返回 MP 为本插件写的日志文件（config/logs/plugins/mihomopanelselfuse.log）。"""
        try:
            from app.sdk.config import settings

            log_path = Path(settings.LOG_PATH)
        except Exception:  # noqa: BLE001
            try:
                from app.runtime.settings import get_runtime_setting

                log_path = Path(get_runtime_setting("LOG_PATH"))
            except Exception:  # noqa: BLE001
                return None
        plugin_dir_name = Path(__file__).resolve().parent.name
        return log_path / "plugins" / f"{plugin_dir_name}.log"

    # ------------------------------------------------------------------ 内核日志采集
    def _restart_log_worker(self) -> None:
        self._stop_log_worker()
        cfg = self._current_config()
        if not self._enabled or not cfg.get("api_url"):
            return
        self._log_stop = threading.Event()
        self._log_thread = threading.Thread(
            target=self._log_worker, name="MihomoPanelSelfUse-Logs", daemon=True
        )
        self._log_thread.start()
        try:
            logger.info("内核日志采集线程已启动")
        except Exception:  # noqa: BLE001
            pass

    def _stop_log_worker(self) -> None:
        had_thread = bool(self._log_thread and self._log_thread.is_alive())
        try:
            self._log_stop.set()
        except Exception:  # noqa: BLE001
            pass
        thread = self._log_thread
        self._log_thread = None
        if thread and thread.is_alive():
            thread.join(timeout=3)
        if had_thread:
            try:
                logger.info("内核日志采集线程已停止")
            except Exception:  # noqa: BLE001
                pass

    def _log_worker(self) -> None:
        try:
            asyncio.run(self._log_loop())
        except Exception as exc:  # noqa: BLE001
            try:
                logger.warning(f"内核日志线程退出：{exc}")
            except Exception:  # noqa: BLE001
                pass

    async def _log_loop(self) -> None:
        import httpx

        stop = self._log_stop
        while not stop.is_set():
            cfg = self._current_config()
            api_url = normalize_api_url(str(cfg.get("api_url") or ""))
            secret = str(cfg.get("secret") or "")
            level = str(cfg.get("log_level") or "info")
            if not api_url:
                stop.wait(5)
                continue
            headers = {"Authorization": f"Bearer {secret}"} if secret else {}
            connected = False
            try:
                async with httpx.AsyncClient(
                    base_url=api_url,
                    headers=headers,
                    timeout=httpx.Timeout(connect=5, read=None, write=5, pool=5),
                    trust_env=False,
                ) as client:
                    async with client.stream("GET", "/logs", params={"level": level}) as response:
                        if response.status_code >= 400:
                            stop.wait(5)
                            continue
                        connected = True
                        try:
                            logger.info(f"内核日志已连接：{api_url}（level={level}）")
                        except Exception:  # noqa: BLE001
                            pass
                        async for line in response.aiter_lines():
                            if stop.is_set():
                                return
                            line = (line or "").strip()
                            if not line:
                                continue
                            try:
                                item = json.loads(line)
                            except ValueError:
                                item = {"type": "info", "payload": line}
                            self._log_buffer.append(
                                {
                                    "time": datetime.now().strftime("%H:%M:%S"),
                                    "level": str(item.get("type") or "info").lower(),
                                    "text": str(item.get("payload") or ""),
                                }
                            )
            except Exception as exc:  # noqa: BLE001
                if not connected:
                    try:
                        logger.warning(f"内核日志连接失败，3 秒后重试：{exc}")
                    except Exception:  # noqa: BLE001
                        pass
                stop.wait(3)

    # ------------------------------------------------------------------ 实时速率 / 内存采集
    def _restart_stats_worker(self) -> None:
        self._stop_stats_worker()
        cfg = self._current_config()
        if not self._enabled or not cfg.get("api_url"):
            return
        self._stats_stop = threading.Event()
        self._stats_thread = threading.Thread(
            target=self._stats_worker, name="MihomoPanelSelfUse-Stats", daemon=True
        )
        self._stats_thread.start()
        try:
            logger.info("实时速率/内存采集线程已启动")
        except Exception:  # noqa: BLE001
            pass

    def _stop_stats_worker(self) -> None:
        try:
            self._stats_stop.set()
        except Exception:  # noqa: BLE001
            pass
        thread = self._stats_thread
        self._stats_thread = None
        if thread and thread.is_alive():
            thread.join(timeout=3)

    def _stats_worker(self) -> None:
        try:
            asyncio.run(self._stats_loop())
        except Exception as exc:  # noqa: BLE001
            try:
                logger.warning(f"实时速率/内存采集线程退出：{exc}")
            except Exception:  # noqa: BLE001
                pass

    async def _stats_loop(self) -> None:
        """并发流式读取 mihomo 的 /traffic 与 /memory（HTTP 分块 JSON 行，每秒一行）。

        mihomo 的 /traffic、/memory 在非 WebSocket 请求下也会按行持续输出 JSON，
        因此不需要额外的 websocket 依赖；两条流各自独立重连（互不阻塞），断线 3 秒后重试。
        """
        import httpx

        stop = self._stats_stop
        while not stop.is_set():
            cfg = self._current_config()
            api_url = normalize_api_url(str(cfg.get("api_url") or ""))
            secret = str(cfg.get("secret") or "")
            if not api_url:
                stop.wait(5)
                continue
            headers = {"Authorization": f"Bearer {secret}"} if secret else {}

            async def pump(name: str) -> None:
                while not stop.is_set():
                    try:
                        async with httpx.AsyncClient(
                            base_url=api_url,
                            headers=headers,
                            timeout=httpx.Timeout(connect=5, read=None, write=5, pool=5),
                            trust_env=False,
                        ) as client:
                            async with client.stream("GET", f"/{name}") as response:
                                if response.status_code < 400:
                                    async for line in response.aiter_lines():
                                        if stop.is_set():
                                            return
                                        line = (line or "").strip()
                                        if not line:
                                            continue
                                        try:
                                            item = json.loads(line)
                                        except ValueError:
                                            continue
                                        if not isinstance(item, dict):
                                            continue
                                        if name == "traffic":
                                            self._traffic = {
                                                "up": item.get("up"),
                                                "down": item.get("down"),
                                                "up_total": item.get("upTotal"),
                                                "down_total": item.get("downTotal"),
                                                "ts": time.time(),
                                            }
                                        else:
                                            inuse = item.get("inuse")
                                            if isinstance(inuse, (int, float)) and inuse > 0:
                                                self._memory_bytes = int(inuse)
                    except Exception:  # noqa: BLE001
                        pass
                    if stop.is_set():
                        return
                    await asyncio.sleep(3)

            try:
                await asyncio.gather(pump("traffic"), pump("memory"))
            except Exception:  # noqa: BLE001
                pass
            if not stop.is_set():
                stop.wait(3)

    # ------------------------------------------------------------------ 渲染模式 / 页面
    @staticmethod
    def get_render_mode() -> Tuple[str, Optional[str]]:
        return "vue", "dist/assets"

    def _current_config(self) -> Dict[str, Any]:
        cfg = {**_DEFAULT_CONFIG, **(self._config or {})}
        cfg["api_url"] = normalize_api_url(str(cfg.get("api_url") or ""))
        return cfg

    def get_form(self) -> Tuple[Optional[List[dict]], Dict[str, Any]]:
        return [], self._current_config()

    def get_page(self) -> Optional[List[dict]]:
        return []

    @staticmethod
    def get_sidebar_nav() -> List[Dict[str, Any]]:
        return [
            {
                "nav_key": "main",
                "title": "Mihomo",
                "icon": "mdi-shield-network",
                "section": "system",
                "permission": "admin",
                "order": 55,
            }
        ]

    # ------------------------------------------------------------------ 仪表盘注册（全宽）
    def get_dashboard_meta(self) -> Optional[List[Dict[str, str]]]:
        return [{"key": "main", "name": "Mihomo 状态"}]

    def get_dashboard(self, key: str = "", **kwargs: Any) -> Optional[Tuple[Dict[str, Any], Dict[str, Any], None]]:
        if key not in ("", "main"):
            return None
        return (
            {"cols": 12},
            {"refresh": 30, "border": True, "title": "Mihomo", "subtitle": "状态 · 访问检查 · 策略组"},
            None,
        )

    # ------------------------------------------------------------------ 远程命令
    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        if EventType is None:
            return []
        return [
            {"cmd": "/mh_status", "event": EventType.PluginAction, "desc": "查看 Mihomo 状态与全部策略组", "category": "工具", "data": {"action": "mh_status"}},
            {"cmd": "/mh_check", "event": EventType.PluginAction, "desc": "Mihomo 访问检查", "category": "工具", "data": {"action": "mh_check"}},
            {"cmd": "/mh_node", "event": EventType.PluginAction, "desc": "切换策略组节点（无参数会列出组）", "category": "工具", "data": {"action": "mh_node"}},
            {"cmd": "/mh_mode", "event": EventType.PluginAction, "desc": "切换规则模式（无参数会列出模式）", "category": "工具", "data": {"action": "mh_mode"}},
            {"cmd": "/mh_auto", "event": EventType.PluginAction, "desc": "恢复自动策略组自动选路（/mh_auto 组名）", "category": "工具", "data": {"action": "mh_auto"}},
            {"cmd": "/mh_refresh", "event": EventType.PluginAction, "desc": "刷新订阅节点", "category": "工具", "data": {"action": "mh_refresh"}},
            {"cmd": "/mh_help", "event": EventType.PluginAction, "desc": "Mihomo 命令帮助", "category": "工具", "data": {"action": "mh_help"}},
        ]

    @staticmethod
    def _run_async(coro: Any) -> Any:
        """在独立线程里跑协程，避免事件处理线程已有事件循环时冲突。"""
        box: Dict[str, Any] = {}

        def worker() -> None:
            try:
                box["value"] = asyncio.run(coro)
            except Exception as exc:  # noqa: BLE001
                box["error"] = exc

        thread = threading.Thread(target=worker, daemon=True, name="MihomoPanelSelfUse-Cmd")
        thread.start()
        thread.join(timeout=40)
        if "error" in box:
            raise box["error"]
        return box.get("value")

    @staticmethod
    def _is_telegram(channel: Any) -> bool:
        value = getattr(channel, "value", channel)
        return "telegram" in str(value or "").lower()

    def _send_reply(
        self,
        channel: Any,
        title: str,
        text: str,
        buttons: Optional[List[List[dict]]] = None,
        original_message_id: Any = None,
        original_chat_id: Any = None,
    ) -> None:
        base: Dict[str, Any] = {"title": title, "text": text}
        if buttons:
            base["buttons"] = buttons
        if original_message_id:
            edit_kwargs: Dict[str, Any] = {**base, "original_message_id": original_message_id}
            if original_chat_id:
                edit_kwargs["original_chat_id"] = original_chat_id
            try:
                self.post_message(channel=channel, **edit_kwargs)
                return
            except Exception:  # noqa: BLE001
                pass
        try:
            self.post_message(channel=channel, **base)
            return
        except Exception:  # noqa: BLE001
            pass
        try:
            self.post_message(**base)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"命令回复发送失败：{exc}")

    def _handle_plugin_action(self, event: Any) -> None:
        try:
            data = getattr(event, "event_data", None) or {}
            action = str(data.get("action") or "")
            if not action.startswith("mh_"):
                return
            arg = str(data.get("arg_str") or "").strip()
            channel = data.get("channel")
            cfg = self._current_config()
            if action in ("mh_node", "mh_mode", "mh_auto", "mh_refresh") and not cfg.get("allow_commands", True):
                self._send_reply(channel, "Mihomo", "操作命令已在插件设置中关闭（allow_commands=false）")
                return
            if action == "mh_status":
                self._send_reply(channel, "Mihomo 状态", self._run_async(self._build_status_text()))
            elif action == "mh_check":
                self._send_reply(channel, "Mihomo 访问检查", self._run_async(self._build_netcheck_text()))
            elif action == "mh_node":
                if arg:
                    if len(arg.split()) == 1:
                        self._send_reply(channel, "Mihomo 节点", self._build_group_nodes_text(arg))
                    else:
                        self._send_reply(channel, "Mihomo 切换节点", self._run_async(self._build_node_text(arg)))
                else:
                    groups = self._run_async(build_groups(self._client()))
                    self._cmd_groups = groups
                    self._cmd_ts = time.time()
                    text, buttons = self._group_list_page(0, channel)
                    self._send_reply(channel, "Mihomo 策略组", text, buttons)
            elif action == "mh_mode":
                if arg:
                    self._send_reply(channel, "Mihomo 规则模式", self._run_async(self._build_mode_text(arg)))
                else:
                    text, buttons = self._mode_menu(channel)
                    self._send_reply(channel, "Mihomo 规则模式", text, buttons)
            elif action == "mh_auto":
                self._send_reply(channel, "Mihomo 恢复自动", self._run_async(self._build_auto_text(arg)))
            elif action == "mh_refresh":
                self._send_reply(channel, "Mihomo 刷新订阅", self._run_async(self._build_refresh_text()))
            elif action == "mh_help":
                self._send_reply(channel, "Mihomo 命令帮助", self._help_text())
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"处理 Mihomo 命令失败：{exc}")
            self._send_reply(None, "Mihomo", f"命令执行失败：{exc}")

    def _handle_message_action(self, event: Any) -> None:
        """处理 TG 按钮回调（[PLUGIN]MihomoPanelSelfUse|mh:...），尽量编辑原消息。"""
        try:
            data = getattr(event, "event_data", None) or {}
            if str(data.get("plugin_id") or "") != self.__class__.__name__:
                return
            content = str(data.get("text") or "")
            channel = data.get("channel")
            original_message_id = data.get("original_message_id")
            original_chat_id = data.get("original_chat_id")
            if not content.startswith("mh:"):
                return

            def reply(title: str, text: str, buttons: Optional[List[List[dict]]] = None) -> None:
                self._send_reply(
                    channel, title, text, buttons,
                    original_message_id=original_message_id,
                    original_chat_id=original_chat_id,
                )

            parts = content.split(":")
            if (
                len(parts) == 3
                and parts[1] in ("nn", "m")
                and not self._current_config().get("allow_commands", True)
            ):
                reply("Mihomo", "操作命令已在插件设置中关闭（allow_commands=false）")
                return
            if len(parts) == 3 and parts[1] == "gp":
                text, buttons = self._group_list_page(int(parts[2]), channel)
                reply("Mihomo 策略组", text, buttons)
            elif len(parts) == 3 and parts[1] == "ng":
                text, buttons = self._group_nodes_page(int(parts[2]), 0, channel)
                reply("Mihomo 节点", text, buttons)
            elif len(parts) == 3 and parts[1] == "np":
                text, buttons = self._group_nodes_page(self._cmd_current_group_index, int(parts[2]), channel)
                reply("Mihomo 节点", text, buttons)
            elif len(parts) == 3 and parts[1] == "nn":
                text = self._run_async(self._switch_by_index(int(parts[2])))
                reply("Mihomo 切换节点", text, self._result_buttons())
            elif len(parts) == 2 and parts[1] == "back":
                text, buttons = self._group_list_page(self._cmd_page, channel)
                reply("Mihomo 策略组", text, buttons)
            elif len(parts) == 2 and parts[1] == "close":
                reply("Mihomo", "已退出。发送 /mh_node 可再次打开。", None)
            elif len(parts) == 3 and parts[1] == "m":
                text = self._run_async(self._build_mode_text(parts[2]))
                self._send_reply(channel, "Mihomo 规则模式", text)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"处理 Mihomo 按钮回调失败：{exc}")
            self._send_reply(None, "Mihomo", f"操作失败：{exc}")

    if eventmanager is not None:
        _handle_plugin_action = eventmanager.register(EventType.PluginAction)(_handle_plugin_action)
        _handle_message_action = eventmanager.register(EventType.MessageAction)(_handle_message_action)

    @staticmethod
    def _help_text() -> str:
        return "\n".join(
            [
                "【Mihomo 命令帮助】",
                "/mh_status - 查看状态与全部策略组",
                "/mh_check - 访问检查（按插件设置里的通道）",
                "/mh_node - 列出策略组；/mh_node 组名 节点名 切换",
                "/mh_mode - 列出规则模式；/mh_mode rule|global|direct 切换",
                "/mh_auto 组名 - 恢复自动策略组（URLTest/Fallback/Smart）自动选路",
                "/mh_refresh - 刷新订阅节点",
                "/mh_help - 显示本帮助",
                "",
                "TG 里可直接点按钮选组/节点/模式；微信等渠道用文本命令。",
            ]
        )

    # ------------------------------------------------------------------ 命令内容构建
    async def _build_status_text(self) -> str:
        client = self._client()
        status = await build_status(client)
        groups = await build_groups(client)
        self._cmd_groups = groups
        self._cmd_ts = time.time()
        default_group = next((g for g in groups if "默认代理" in str(g.get("name"))), None)
        if default_group is None:
            default_group = next((g for g in groups if g.get("type") == "Selector"), groups[0] if groups else None)
        lines = [
            "【Mihomo 状态】",
            f"内核：{status.get('version')}（{'Mihomo' if status.get('meta') else 'Clash'}）",
            f"模式：{status.get('mode')}",
        ]
        if default_group:
            now = default_group.get("now")
            if default_group.get("type") == "Smart":
                now = "智能自动选路"
            elif default_group.get("fixed"):
                now = f"已锁定：{default_group.get('fixed')}"
            lines.append(f"默认组：{default_group.get('name')} → {now}")
        lines.extend(
            [
                f"连接：{status.get('active_connections')}",
                f"流量：{_fmt_bytes(status.get('download_total'))} ↓ / {_fmt_bytes(status.get('upload_total'))} ↑",
                "",
                f"策略组（{len(groups)}）：",
            ]
        )
        for group in groups:
            now = group.get("now") or ""
            if group.get("type") == "Smart":
                now = "智能自动选路"
            elif group.get("fixed"):
                now = f"已锁定：{group.get('fixed')}"
            lines.append(f"· {group.get('name')} [{group.get('type')}] → {now}")
        return "\n".join(lines)

    async def _build_netcheck_text(self) -> str:
        data = await self._run_netcheck_once(self._current_config().get("netcheck_mode") or "mp")
        mode_label = "MP 网络" if data.get("mode") == "mp" else "Mihomo 代理"
        lines = [f"【Mihomo 访问检查 · {mode_label}】"]
        for item in data.get("results") or []:
            if item.get("delay") is None:
                lines.append(f"{item.get('name')}：失败")
            else:
                lines.append(f"{item.get('name')}：{item.get('delay')}ms")
        if data.get("note"):
            lines.append(f"（{data['note']}）")
        return "\n".join(lines)

    _GROUPS_PER_PAGE = 10
    _NODES_PER_PAGE = 8

    @staticmethod
    def _nav_buttons(prefix: str, page: int, total_pages: int, rows: Optional[List[List[dict]]] = None) -> List[List[dict]]:
        result: List[List[dict]] = list(rows or [])
        nav: List[dict] = []
        if page > 0:
            nav.append({"text": "◀ 上一页", "callback_data": f"[PLUGIN]MihomoPanelSelfUse|mh:{prefix}:{page - 1}"})
        if page + 1 < total_pages:
            nav.append({"text": "下一页 ▶", "callback_data": f"[PLUGIN]MihomoPanelSelfUse|mh:{prefix}:{page + 1}"})
        if nav:
            result.append(nav)
        return result

    def _group_list_page(self, page: int, channel: Any) -> Tuple[str, Optional[List[List[dict]]]]:
        groups = self._cmd_groups
        total_pages = max(1, (len(groups) + self._GROUPS_PER_PAGE - 1) // self._GROUPS_PER_PAGE)
        page = max(0, min(int(page), total_pages - 1))
        self._cmd_page = page
        lines = [f"【Mihomo 策略组】第 {page + 1}/{total_pages} 页"]
        start = page * self._GROUPS_PER_PAGE
        end = min(len(groups), start + self._GROUPS_PER_PAGE)
        for index in range(start, end):
            group = groups[index]
            if group.get("type") == "Smart":
                now = "智能自动选路"
            elif group.get("fixed"):
                now = f"已锁定：{group.get('fixed')}"
            else:
                now = group.get("now") or "—"
            lines.append(f"{index + 1}. {group.get('name')}（{group.get('type')}，{group.get('count')} 项）→ {now}")
        lines.append("点组名展开节点；微信请用 /mh_node 组序号 节点序号")
        if not self._is_telegram(channel):
            return "\n".join(lines), None
        buttons = [
            [{"text": f"{index + 1}. {groups[index].get('name')}"[:60],
              "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:ng:{index}"}]
            for index in range(start, end)
        ]
        buttons = self._nav_buttons("gp", page, total_pages, buttons)
        buttons.append([{"text": "✖ 退出", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:close"}])
        return "\n".join(lines), buttons

    def _group_nodes_page(self, group_index: int, page: int, channel: Any) -> Tuple[str, Optional[List[List[dict]]]]:
        if time.time() - self._cmd_ts > 300 or not (0 <= group_index < len(self._cmd_groups)):
            return "列表已过期，请重新发送 /mh_node", None
        group = self._cmd_groups[group_index]
        members = group.get("members") or []
        self._cmd_nodes = {str(group.get("name")): members}
        self._cmd_current_group = str(group.get("name"))
        self._cmd_current_group_index = group_index
        total_pages = max(1, (len(members) + self._NODES_PER_PAGE - 1) // self._NODES_PER_PAGE)
        page = max(0, min(int(page), total_pages - 1))
        self._cmd_node_page = page
        lines = [f"【{group.get('name')}】当前：{group.get('now') or '—'}（第 {page + 1}/{total_pages} 页）"]
        start = page * self._NODES_PER_PAGE
        end = min(len(members), start + self._NODES_PER_PAGE)
        for index in range(start, end):
            member = members[index]
            flags = []
            if member.get("is_group"):
                flags.append("组")
            if member.get("provider"):
                flags.append(str(member.get("provider")))
            suffix = f"（{'/'.join(flags)}）" if flags else ""
            mark = "✅ " if member.get("selected") else ""
            lines.append(f"{mark}{index + 1}. {member.get('name')}{suffix}")
        lines.append(f"微信切换：/mh_node {group.get('name')} 节点名")
        if not self._is_telegram(channel):
            return "\n".join(lines), None
        buttons = [
            [{"text": f"{'✅ ' if members[index].get('selected') else ''}{index + 1}. {members[index].get('name')[:40]}",
              "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:nn:{index}"}]
            for index in range(start, end)
        ]
        buttons = self._nav_buttons("np", page, total_pages, buttons)
        buttons.append([
            {"text": "↩ 返回组列表", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:back"},
            {"text": "✖ 退出", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:close"},
        ])
        return "\n".join(lines), buttons

    def _result_buttons(self) -> List[List[dict]]:
        return [[
            {"text": "↩ 返回组列表", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:back"},
            {"text": "✖ 退出", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:close"},
        ]]

    def _build_group_nodes_text(self, group_token: str) -> str:
        groups = self._cmd_groups
        if group_token.isdigit():
            index = int(group_token) - 1
        else:
            index = next((i for i, g in enumerate(groups) if str(g.get("name")) == group_token), -1)
        if time.time() - self._cmd_ts > 300 or not (0 <= index < len(groups)):
            return "组未找到或列表已过期，请先发送 /mh_node（或 /mh_status）刷新组列表"
        group = groups[index]
        members = group.get("members") or []
        lines = [f"【{group.get('name')}】当前：{group.get('now') or '—'}（{len(members)} 项）"]
        for i, member in enumerate(members):
            mark = "✅ " if member.get("selected") else ""
            lines.append(f"{mark}{i + 1}. {member.get('name')}")
        lines.append(f"切换：/mh_node {group.get('name')} 节点名（或 /mh_node {index + 1} 节点序号）")
        return "\n".join(lines)

    def _mode_menu(self, channel: Any) -> Tuple[str, Optional[List[List[dict]]]]:
        current = self._run_async(build_status(self._client())).get("mode") or "—"
        lines = [
            "【Mihomo 规则模式】",
            f"当前：{current}",
            "1. rule - 规则",
            "2. global - 全局",
            "3. direct - 直连",
            "用法：/mh_mode rule|global|direct",
        ]
        buttons = None
        if self._is_telegram(channel):
            buttons = [
                [{"text": "规则 rule", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:m:rule"}],
                [{"text": "全局 global", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:m:global"}],
                [{"text": "直连 direct", "callback_data": f"[PLUGIN]{self.__class__.__name__}|mh:m:direct"}],
            ]
        return "\n".join(lines), buttons

    async def _build_node_text(self, arg: str) -> str:
        parts = arg.split(None, 1)
        if len(parts) < 2:
            return "用法：/mh_node 组名 节点名（或 /mh_node 组序号 节点序号）"
        group_token, node_token = parts[0], parts[1].strip()
        client = self._client()
        proxies = await client.proxies()
        group = group_token
        if group_token.isdigit():
            index = int(group_token) - 1
            if time.time() - self._cmd_ts > 300 or not (0 <= index < len(self._cmd_groups)):
                return "组序号无效或列表已过期，请先发送 /mh_node 查看列表"
            group = str(self._cmd_groups[index].get("name"))
        if node_token.lower() == "auto":
            return await self._build_auto_text(group)
        if node_token.isdigit() and group_token.isdigit():
            members = [str(m.get("name")) for m in (self._cmd_groups[int(group_token) - 1].get("members") or [])]
            index = int(node_token) - 1
            if not (0 <= index < len(members)):
                return f"节点序号无效（{group} 共 {len(members)} 项）"
            node_token = members[index]
        await client.switch(group, node_token)
        logger.info(f"命令切换节点：{group} -> {node_token}")
        group_type = (proxies.get(group) or {}).get("type")
        if group_type in AUTO_TYPES:
            self._auto_locks[group] = node_token
            return f"已锁定节点：{group} → {node_token}（插件会守护锁定，可用 /mh_auto {group} 恢复自动）"
        return f"已切换：{group} → {node_token}"

    async def _switch_by_index(self, node_index: int) -> str:
        group = self._cmd_current_group
        members = self._cmd_nodes.get(group) or []
        if not group or time.time() - self._cmd_ts > 300 or not (0 <= node_index < len(members)):
            return "列表已过期，请重新发送 /mh_node"
        name = str(members[node_index].get("name"))
        client = self._client()
        proxies = await client.proxies()
        await client.switch(group, name)
        logger.info(f"按钮切换节点：{group} -> {name}")
        group_type = (proxies.get(group) or {}).get("type")
        if group_type in AUTO_TYPES:
            self._auto_locks[group] = name
            return f"已锁定节点：{group} → {name}（插件会守护锁定，可用 /mh_auto {group} 恢复自动）"
        return f"已切换：{group} → {name}"

    async def _build_auto_text(self, group: str) -> str:
        """恢复自动策略组自动选路：先 DELETE /proxies/{group} 清除 fixed，失败再组测速兜底。"""
        client = self._client()
        cfg = self._current_config()
        self._auto_locks.pop(group, None)
        try:
            try:
                await client.unfix(group)
            except ClashApiError:
                pass
            await asyncio.sleep(0.2)
            data = await client.proxies()
            item = data.get(group) or {}
            if not str(item.get("fixed") or ""):
                logger.info(f"命令恢复自动选路：{group}")
                return f"已恢复自动选路：{group}"
            # 兜底：mihomo 对自动策略组做组测速也会清除 fixed
            try:
                await client.delay(
                    group,
                    url=str(cfg.get("delay_test_url") or DEFAULT_DELAY_URL),
                    timeout=int(cfg.get("delay_test_timeout") or DEFAULT_DELAY_TIMEOUT),
                    is_group=True,
                )
            except ClashApiError:
                pass
            await asyncio.sleep(0.6)
            data = await client.proxies()
            item = data.get(group) or {}
            if not str(item.get("fixed") or ""):
                logger.info(f"命令恢复自动选路（重新测速）：{group}")
                return f"已恢复自动选路：{group}（已重新测速）"
            return f"「{group}」仍处于锁定：请重启 Mihomo 后重试"
        except Exception as exc:  # noqa: BLE001
            return f"恢复自动选路失败：{exc}"

    async def _build_mode_text(self, arg: str) -> str:
        mode = arg.strip().lower()
        if mode not in _VALID_MODES:
            return "用法：/mh_mode rule|global|direct"
        await self._client().set_mode(mode)
        logger.info(f"命令切换规则模式：{mode}")
        return f"规则模式已切换为 {mode}"

    async def _build_refresh_text(self) -> str:
        client = self._client()
        providers = await build_providers(client)
        if not providers:
            return "没有可刷新的订阅源"
        names = []
        for provider in providers:
            await client.refresh_provider(str(provider.get("name")))
            names.append(str(provider.get("name")))
        logger.info(f"命令刷新订阅：{names}")
        return "已触发订阅更新：" + "、".join(names)

    # ------------------------------------------------------------------ 内部工具
    def _client(self) -> ClashClient:
        cfg = self._current_config()
        return ClashClient(
            api_url=str(cfg.get("api_url") or ""),
            secret=str(cfg.get("secret") or ""),
            timeout=float(cfg.get("timeout") or 8),
        )

    @staticmethod
    def _ok(data: Any = None, message: str = "success") -> Dict[str, Any]:
        return {"success": True, "message": message, "data": data}

    @staticmethod
    def _err(message: str = "error", code: int = 500) -> Dict[str, Any]:
        return {"success": False, "message": message, "code": code}

    @staticmethod
    async def _json_body(request: Request) -> Dict[str, Any]:
        try:
            body = await request.json()
        except Exception:
            return {}
        return body if isinstance(body, dict) else {}

    # ------------------------------------------------------------------ 访问检查
    @staticmethod
    def _mp_proxy_url() -> Optional[str]:
        """读取 MoviePilot 自己配置的代理。"""
        try:
            from app.sdk.config import settings

            proxies = getattr(settings, "PROXY", None)
            if isinstance(proxies, dict):
                return proxies.get("https") or proxies.get("http")
            host = getattr(settings, "PROXY_HOST", None)
            if host and str(host).strip():
                return str(host).strip()
        except Exception:  # noqa: BLE001
            return None
        return None

    async def _clash_proxy_url(self) -> Optional[str]:
        """Mihomo 代理视角测速使用的代理地址。

        优先使用设置里的 proxy_url（容器端口映射与容器内端口不一致时填写）；
        留空则用 API 主机 + mihomo 的 mixed-port/port 自动拼接（论坛 compose 的 7890/7891/7892/9090 一一映射可直接用）。
        """
        cfg = self._current_config()
        override = str(cfg.get("proxy_url") or "").strip()
        if override:
            if "://" not in override:
                override = "http://" + override
            return override.rstrip("/")
        api_url = normalize_api_url(str(cfg.get("api_url") or ""))
        if not api_url:
            return None
        parts = urlsplit(api_url)
        if not parts.hostname:
            return None
        try:
            configs = await self._client().configs()
        except Exception:  # noqa: BLE001
            return None
        port = configs.get("mixed-port") or configs.get("port")
        if not port:
            return None
        try:
            host = parts.hostname
            if ":" in host and not host.startswith("["):
                host = f"[{host}]"
            return f"http://{host}:{int(port)}"
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _resolve_export(proxies: Dict[str, Any], name: str, depth: int = 0) -> str:
        """把一个策略组名解析到最终出口节点（最多递归 5 层，避免循环引用）。"""
        if not name or depth > 5:
            return name or "DIRECT"
        item = proxies.get(name) or {}
        if item.get("type") not in GROUP_TYPES:
            return name
        nxt = item.get("fixed") or item.get("now")
        if not nxt or nxt == name:
            return name
        return MihomoPanelSelfUse._resolve_export(proxies, str(nxt), depth + 1)

    async def _kernel_export(self) -> str:
        """内核视角的国外站点出口：优先“默认代理/全部节点/节点选择”等主策略组当前选中的节点。"""
        try:
            proxies = await self._client().proxies()
        except Exception:  # noqa: BLE001
            return "DIRECT"
        candidates: List[str] = []
        for keyword in _EXPORT_GROUP_KEYWORDS:
            candidates.extend(
                name
                for name, value in proxies.items()
                if isinstance(value, dict)
                and value.get("type") in GROUP_TYPES
                and name != "GLOBAL"
                and keyword in name
            )
        # 常见默认组名精确匹配优先
        for preferred in ("🚀 默认代理", "默认代理", "节点选择", "Proxy", "PROXY", "全部节点"):
            if preferred in proxies and isinstance(proxies.get(preferred), dict):
                if proxies[preferred].get("type") in GROUP_TYPES:
                    candidates.insert(0, preferred)
        seen = set()
        for name in candidates:
            if name in seen:
                continue
            seen.add(name)
            group = proxies.get(name) or {}
            target = group.get("fixed") or group.get("now")
            if target:
                resolved = self._resolve_export(proxies, str(target))
                if resolved and resolved.upper() not in ("REJECT", "REJECT-DROP"):
                    return resolved
        # 兜底：GLOBAL 当前选中项 / 第一个 Selector 组当前选中项
        for fallback in ("GLOBAL",):
            group = proxies.get(fallback) or {}
            if group.get("now"):
                return self._resolve_export(proxies, str(group.get("now")))
        for value in proxies.values():
            if isinstance(value, dict) and value.get("type") == "Selector" and value.get("now"):
                return self._resolve_export(proxies, str(value.get("now")))
        return "DIRECT"

    async def _kernel_probe(self, target: str, url: str, timeout: float) -> Dict[str, Any]:
        """用 mihomo 内核测速（/proxies/{name}/delay 或 /group/{name}/delay；订阅节点走 provider healthcheck）。"""
        client = self._client()
        try:
            proxies, providers = await asyncio.gather(client.proxies(), client.providers())
        except Exception:  # noqa: BLE001
            proxies, providers = {}, {}
        target_type = (proxies.get(target) or {}).get("type")
        provider = (provider_node_index(providers).get(target) or {}).get("provider")
        is_group = target_type in GROUP_TYPES
        locked_node = self._auto_locks.get(target) if target_type in AUTO_TYPES else None
        result = await client.delay(
            target,
            provider,
            url=url,
            timeout=int(max(timeout, 3) * 1000),
            is_group=is_group,
        )
        if result.get("delay") is None:
            await asyncio.sleep(0.4)
            result = await client.delay(
                target,
                provider,
                url=url,
                timeout=int(max(timeout, 3) * 1000),
                is_group=is_group,
            )
        if locked_node:
            # 组测速会清除自动策略组的手动锁定，测完立即恢复
            try:
                await client.switch(target, locked_node)
                logger.info(f"访问检查后恢复自动策略组锁定：{target} -> {locked_node}")
            except ClashApiError:
                pass
        return result

    async def _run_kernel_netcheck(self, sites: List[Dict[str, str]], timeout: float) -> List[Dict[str, Any]]:
        export = await self._kernel_export()
        semaphore = asyncio.Semaphore(4)

        async def one(site: Dict[str, str]) -> Dict[str, Any]:
            async with semaphore:
                target = "DIRECT" if site.get("via") != "proxy" else export
                result = await self._kernel_probe(target, str(site.get("url") or ""), timeout)
                return {
                    **site,
                    "target": target,
                    "delay": result.get("delay"),
                    "error": result.get("error"),
                }

        return list(await asyncio.gather(*(one(site) for site in sites)))

    async def _run_netcheck_once(self, mode: str = "") -> Dict[str, Any]:
        cfg = self._current_config()
        mode = (mode or cfg.get("netcheck_mode") or "kernel").strip().lower()
        if mode not in ("kernel", "mp", "clash"):
            mode = "kernel"
        sites = parse_sites(cfg.get("netcheck_sites"))
        timeout = float(cfg.get("netcheck_timeout") or NETCHECK_TIMEOUT)
        progress: Dict[str, Any] = {
            "mode": mode,
            "proxy": "",
            "note": "",
            "results": [],
            "done": 0,
            "total": len(sites),
            "checking": True,
            "ts": time.time(),
        }
        self._net_progress[mode] = progress
        try:
            tasks: List[Any] = []
            if mode == "kernel":
                export = await self._kernel_export()
                progress["proxy"] = f"内核出口：{export}"
                progress["note"] = "经 mihomo 内核直接测速（内核视角）"

                async def one(site: Dict[str, str]) -> Dict[str, Any]:
                    target = "DIRECT" if site.get("via") != "proxy" else export
                    result = await self._kernel_probe(target, str(site.get("url") or ""), timeout)
                    return {**site, "target": target, "delay": result.get("delay"), "error": result.get("error")}

                tasks = [one(site) for site in sites]
            else:
                proxy_url: Optional[str] = None
                if mode == "mp":
                    proxy_url = self._mp_proxy_url()
                    if not proxy_url:
                        progress["note"] = "MP 未配置代理，国外站点将直连"
                else:
                    proxy_url = await self._clash_proxy_url()
                    if not proxy_url:
                        proxy_url = self._mp_proxy_url()
                        progress["note"] = (
                            "Mihomo 代理端口不可用，已回退 MP 代理"
                            if proxy_url
                            else "Mihomo 代理端口不可用，国外站点将直连"
                        )
                progress["proxy"] = mask_proxy(proxy_url)

                async def one(site: Dict[str, str]) -> Dict[str, Any]:
                    use_proxy = proxy_url if site.get("via") == "proxy" else None
                    result = await run_netcheck([site], use_proxy, timeout=timeout, concurrency=1)
                    return result[0] if result else {**site, "delay": None, "error": "no result"}

                tasks = [one(site) for site in sites]
            for coro in asyncio.as_completed(tasks):
                item = await coro
                progress["results"].append(item)
                progress["done"] = len(progress["results"])
        finally:
            self._net_progress.pop(mode, None)
        return {
            "mode": mode,
            "proxy": progress.get("proxy") or "",
            "note": progress.get("note") or "",
            "results": progress["results"],
        }

    # ------------------------------------------------------------------ API 注册
    def get_api(self) -> List[Dict[str, Any]]:
        return [
            {"path": "/config", "endpoint": self.api_get_config, "methods": ["GET"], "auth": "bear", "summary": "读取插件配置"},
            {"path": "/config", "endpoint": self.api_save_config, "methods": ["POST"], "auth": "bear", "summary": "保存插件配置"},
            {"path": "/status", "endpoint": self.api_status, "methods": ["GET"], "auth": "bear", "summary": "Mihomo 运行状态"},
            {"path": "/groups", "endpoint": self.api_groups, "methods": ["GET"], "auth": "bear", "summary": "策略组与节点"},
            {"path": "/providers", "endpoint": self.api_providers, "methods": ["GET"], "auth": "bear", "summary": "订阅源列表"},
            {"path": "/switch", "endpoint": self.api_switch, "methods": ["POST"], "auth": "bear", "summary": "切换策略组节点"},
            {"path": "/unlock", "endpoint": self.api_unlock, "methods": ["POST"], "auth": "bear", "summary": "恢复自动策略组自动选路"},
            {"path": "/mode", "endpoint": self.api_mode, "methods": ["POST"], "auth": "bear", "summary": "切换规则模式"},
            {"path": "/delay", "endpoint": self.api_delay, "methods": ["POST"], "auth": "bear", "summary": "批量/单项测速"},
            {"path": "/providers/refresh", "endpoint": self.api_refresh_provider, "methods": ["POST"], "auth": "bear", "summary": "刷新订阅节点"},
            {"path": "/logs", "endpoint": self.api_logs, "methods": ["GET"], "auth": "bear", "summary": "插件日志 / 内核日志"},
            {"path": "/netcheck", "endpoint": self.api_netcheck, "methods": ["GET"], "auth": "bear", "summary": "站点访问检查"},
            {"path": "/manage", "endpoint": self.api_manage, "methods": ["POST"], "auth": "bear", "summary": "Mihomo 操作（断开连接/重载配置/重启内核/清缓存/快捷设置）"},
        ]

    # ------------------------------------------------------------------ 配置接口
    def api_get_config(self) -> Dict[str, Any]:
        return self._ok(self._current_config())

    async def api_save_config(self, request: Request) -> Dict[str, Any]:
        body = await self._json_body(request)
        if not body:
            return self._err("无效的配置数据", 400)
        new_cfg = {**self._current_config(), **body}
        new_cfg["api_url"] = normalize_api_url(str(new_cfg.get("api_url") or ""))
        try:
            self.update_config(new_cfg)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"写回宿主配置失败：{exc}")
        self._config = new_cfg
        self._enabled = bool(new_cfg.get("enabled"))
        self._restart_log_worker()
        self._restart_net_worker()
        self._restart_stats_worker()
        self._restart_smart_lock_worker()
        logger.info(f"配置已保存：enabled={self._enabled}，API={new_cfg.get('api_url') or '未配置'}")
        return self._ok(None, "配置已保存并生效")

    # ------------------------------------------------------------------ 业务接口
    async def api_status(self) -> Dict[str, Any]:
        try:
            data = await build_status(self._client())
            traffic = dict(self._traffic or {})
            if traffic:
                data["traffic"] = {
                    "up": traffic.get("up"),
                    "down": traffic.get("down"),
                    "up_total": traffic.get("up_total"),
                    "down_total": traffic.get("down_total"),
                }
                if traffic.get("down_total") is not None:
                    data["download_total"] = traffic.get("down_total")
                if traffic.get("up_total") is not None:
                    data["upload_total"] = traffic.get("up_total")
            memory = self._memory_bytes
            if memory is None:
                memory = data.get("memory_bytes")
            if memory is not None:
                data["memory_bytes"] = memory
            if self._api_ok is False:
                logger.info("Mihomo API 已恢复")
            self._api_ok = True
            return self._ok(data)
        except ClashApiError as exc:
            if self._api_ok is not False:
                logger.warning(f"Mihomo API 不可用：{exc.message}")
            self._api_ok = False
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"读取状态失败：{exc}")
            self._api_ok = False
            return self._err(f"读取状态失败：{exc}")

    async def api_groups(self) -> Dict[str, Any]:
        try:
            return self._ok({"groups": await build_groups(self._client())})
        except ClashApiError as exc:
            logger.warning(f"读取策略组失败：{exc.message}")
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"读取策略组失败：{exc}")
            return self._err(f"读取策略组失败：{exc}")

    async def api_providers(self) -> Dict[str, Any]:
        try:
            return self._ok({"providers": await build_providers(self._client())})
        except ClashApiError as exc:
            logger.warning(f"读取订阅源失败：{exc.message}")
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"读取订阅源失败：{exc}")
            return self._err(f"读取订阅源失败：{exc}")

    async def api_netcheck(self, mode: str = "", refresh: int = 0) -> Dict[str, Any]:
        """访问检查：优先返回后台采集的缓存；refresh=1 或缓存过期时触发后台立刻重测。"""
        try:
            cfg = self._current_config()
            mode = (mode or cfg.get("netcheck_mode") or "kernel").strip().lower()
            if mode not in ("kernel", "mp", "clash"):
                mode = "kernel"
            progress = self._net_progress.get(mode)
            if progress and progress.get("checking"):
                return self._ok({
                    "mode": mode,
                    "proxy": progress.get("proxy") or "",
                    "note": progress.get("note") or "",
                    "results": list(progress.get("results") or []),
                    "checking": True,
                    "done": progress.get("done"),
                    "total": progress.get("total"),
                })
            if refresh:
                self._net_target = mode
                self._net_event.set()
                return self._ok(
                    {"mode": mode, "proxy": "", "note": "", "results": [], "checking": True}
                )
            # 已触发但后台还没建进度时，继续返回 checking（轮询不会重复触发）
            if self._net_target == mode:
                return self._ok(
                    {"mode": mode, "proxy": "", "note": "", "results": [], "checking": True}
                )
            cached = self._cached_netcheck(mode)
            if cached:
                return self._ok(cached)
            return self._ok({"mode": mode, "proxy": "", "note": "", "results": [], "checking": True})
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"访问检查失败：{exc}")
            return self._err(f"访问检查失败：{exc}")

    # ------------------------------------------------------------------ Mihomo 管理操作（容器部署适配）
    async def api_manage(self, request: Request) -> Dict[str, Any]:
        """Mihomo 原生管理操作（不再依赖 OpenWrt LuCI）。

        op:
        - close_connections: DELETE /connections
        - reload_config: PUT /configs?force=true {"path": ""}（按容器内默认配置文件热重载）
        - restart_core: POST /restart（mihomo 原地 re-exec；容器 ENTRYPOINT 为 /mihomo 时无需重建容器）
        - flush_dns: POST /cache/dns/flush
        - flush_fakeip: POST /cache/fakeip/flush
        - setting: PATCH /configs，支持 allow_lan / ipv6 / sniffing
        """
        body = await self._json_body(request)
        op = str(body.get("op") or "").strip().lower()
        client = self._client()
        try:
            if op == "close_connections":
                await client.close_connections()
                logger.info("Mihomo 操作：断开全部连接")
                return self._ok(None, "已断开全部代理连接")
            if op == "reload_config":
                await client.reload_config()
                logger.info("Mihomo 操作：重载配置文件")
                return self._ok(None, "已重新加载 mihomo 配置文件")
            if op == "restart_core":
                await client.restart_core()
                logger.info("Mihomo 操作：重启内核")
                return self._ok(None, "已发送重启指令，内核会短暂中断后恢复")
            if op == "flush_dns":
                await client.flush_dns_cache()
                logger.info("Mihomo 操作：清空 DNS 缓存")
                return self._ok(None, "已清空 DNS 缓存")
            if op == "flush_fakeip":
                await client.flush_fakeip_cache()
                logger.info("Mihomo 操作：清空 Fake-IP 缓存")
                return self._ok(None, "已清空 Fake-IP 缓存")
            if op == "setting":
                setting = str(body.get("setting") or "").strip().lower()
                field = _MANAGE_SETTINGS.get(setting)
                if not field:
                    return self._err("不支持的 setting（allow_lan/ipv6/sniffing）", 400)
                raw = body.get("value")
                if isinstance(raw, bool):
                    value = raw
                else:
                    value = str(raw or "").strip().lower() in ("1", "true", "on", "yes")
                await client.patch_configs({field: value})
                logger.info(f"Mihomo 操作：设置 {field}={value}")
                return self._ok({"setting": setting, "value": value}, "设置已更新")
            return self._err(f"未知操作：{op}", 400)
        except ClashApiError as exc:
            logger.warning(f"Mihomo 操作失败：{op} {exc.message}")
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"Mihomo 操作失败：{op} {exc}")
            return self._err(f"操作失败：{exc}")

    async def api_logs(self, lines: int = 200, level: str = "", source: str = "plugin") -> Dict[str, Any]:
        try:
            size = max(1, min(int(lines or 200), _LOG_BUFFER_SIZE))
        except (TypeError, ValueError):
            size = 200
        src = (source or "plugin").strip().lower()
        wanted = {part.strip().lower() for part in str(level or "").split(",") if part.strip()}

        if src == "kernel":
            items = list(self._log_buffer)
            if wanted:
                items = [item for item in items if item.get("level") in wanted]
            items = items[-size:]
            return self._ok(
                {
                    "logs": items,
                    "source": "kernel",
                    "exists": True,
                    "path": "",
                    "running": bool(self._log_thread and self._log_thread.is_alive()),
                    "level": self._current_config().get("log_level"),
                }
            )

        path = self._plugin_log_file()
        exists = bool(path and path.is_file())
        items: List[Dict[str, str]] = []
        if exists and path is not None:
            raw_lines = _tail_lines(path, max(size * 4, size))
            items = parse_plugin_log_lines(raw_lines)
        if wanted:
            items = [item for item in items if item.get("level") in wanted]
        items = items[-size:]
        return self._ok(
            {
                "logs": items,
                "source": "plugin",
                "exists": exists,
                "path": str(path) if path else "",
                "running": bool(self._log_thread and self._log_thread.is_alive()),
            }
        )

    async def api_switch(self, request: Request) -> Dict[str, Any]:
        body = await self._json_body(request)
        group = str(body.get("group") or "").strip()
        name = str(body.get("name") or "").strip()
        if not group or not name:
            return self._err("缺少 group 或 name 参数", 400)
        try:
            client = self._client()
            proxies = await client.proxies()
            group_type = (proxies.get(group) or {}).get("type")
            await client.switch(group, name)
            logger.info(f"切换节点：{group} -> {name}")
            if group_type in AUTO_TYPES:
                self._auto_locks[group] = name
                return self._ok({"group": group, "name": name}, f"已锁定节点：{name}（插件会守护锁定）")
            self._auto_locks.pop(group, None)
            return self._ok({"group": group, "name": name}, f"已切换到 {name}")
        except ClashApiError as exc:
            logger.warning(f"切换节点失败：{group} -> {name}：{exc.message}")
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"切换节点失败：{exc}")
            return self._err(f"切换节点失败：{exc}")

    async def api_unlock(self, request: Request) -> Dict[str, Any]:
        """恢复自动策略组自动选路：DELETE /proxies/{group} 清除 fixed，失败再组测速兜底。"""
        body = await self._json_body(request)
        group = str(body.get("group") or "").strip()
        if not group:
            return self._err("缺少 group 参数", 400)
        client = self._client()
        cfg = self._current_config()
        self._auto_locks.pop(group, None)
        try:
            # mihomo：DELETE /proxies/{name} 清除 URLTest/Fallback（及 OpenClash Smart）的 fixed 锁定
            try:
                await client.unfix(group)
            except ClashApiError:
                pass
            await asyncio.sleep(0.2)
            data = await client.proxies()
            item = data.get(group) or {}
            if not str(item.get("fixed") or ""):
                logger.info(f"恢复自动选路：{group}")
                return self._ok({"group": group}, "已恢复自动选路")
            # 兜底：对自动策略组做一次组测速也会清除 fixed
            try:
                await client.delay(
                    group,
                    url=str(cfg.get("delay_test_url") or DEFAULT_DELAY_URL),
                    timeout=int(cfg.get("delay_test_timeout") or DEFAULT_DELAY_TIMEOUT),
                    is_group=True,
                )
            except ClashApiError:
                pass
            await asyncio.sleep(0.6)
            data = await client.proxies()
            item = data.get(group) or {}
            if not str(item.get("fixed") or ""):
                logger.info(f"恢复自动选路（重新测速）：{group}")
                return self._ok({"group": group}, "已恢复自动选路（已重新测速）")
            return self._ok(
                {"group": group, "fixed": item.get("fixed")},
                "仍处于锁定：请稍后重试或重启 Mihomo",
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"恢复自动选路失败：{exc}")
            return self._err(f"恢复自动选路失败：{exc}")

    async def api_mode(self, request: Request) -> Dict[str, Any]:
        body = await self._json_body(request)
        mode = str(body.get("mode") or "").strip().lower()
        if mode not in _VALID_MODES:
            return self._err("mode 必须是 rule / global / direct 之一", 400)
        try:
            await self._client().set_mode(mode)
            logger.info(f"规则模式切换：{mode}")
            return self._ok({"mode": mode}, f"规则模式已切换为 {mode}")
        except ClashApiError as exc:
            logger.warning(f"规则模式切换失败：{mode}：{exc.message}")
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"切换规则模式失败：{exc}")
            return self._err(f"切换规则模式失败：{exc}")

    async def api_delay(self, request: Request) -> Dict[str, Any]:
        body = await self._json_body(request)
        names = body.get("names") or []
        if not isinstance(names, list) or not names:
            return self._err("缺少 names 参数（节点名数组）", 400)
        cfg = self._current_config()
        try:
            results = await test_delays(
                self._client(),
                [str(item) for item in names],
                url=str(body.get("url") or cfg.get("delay_test_url") or DEFAULT_DELAY_URL),
                timeout=int(body.get("timeout") or cfg.get("delay_test_timeout") or DEFAULT_DELAY_TIMEOUT),
                concurrency=int(cfg.get("max_delay_concurrency") or 8) if len(names) > 1 else 1,
            )
            ok = sum(1 for item in results.values() if item.get("delay") is not None)
            if len(names) > 1:
                logger.info(f"批量测速完成：{len(names)} 项，成功 {ok} 项")
            return self._ok({"results": results})
        except ClashApiError as exc:
            logger.warning(f"测速失败：{exc.message}")
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"测速失败：{exc}")
            return self._err(f"测速失败：{exc}")

    async def api_refresh_provider(self, request: Request) -> Dict[str, Any]:
        body = await self._json_body(request)
        name = str(body.get("name") or "").strip()
        if not name:
            return self._err("缺少 name 参数（订阅源名称）", 400)
        try:
            await self._client().refresh_provider(name)
            logger.info(f"刷新订阅：{name}")
            return self._ok({"name": name}, f"已触发 {name} 订阅更新，节点稍后刷新")
        except ClashApiError as exc:
            logger.warning(f"刷新订阅失败：{name}：{exc.message}")
            return self._err(exc.message, exc.status or 500)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"刷新订阅失败：{exc}")
            return self._err(f"刷新订阅失败：{exc}")
