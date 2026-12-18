"""Offline checks for MihomoPanelSelfUse (container-deployed mihomo adaptation).

Runs against a small in-process fake mihomo external-controller so the plugin's
HTTP behaviour, management operations and auto-group locking are exercised
without touching a real mihomo instance.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest

pytest.importorskip("httpx")

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "plugins.v3" / "mihomopanelselfuse"


class FakeRequest:
    def __init__(self, body=None):
        self._body = body if body is not None else {}

    async def json(self):
        return self._body


class FakeMihomoState:
    def __init__(self):
        self.secret = ""
        self.calls = []
        self.version = {"meta": True, "version": "v1.19.0"}
        self.configs = {
            "port": 7890,
            "socks-port": 7891,
            "redir-port": 0,
            "tproxy-port": 0,
            "mixed-port": 7892,
            "allow-lan": True,
            "bind-address": "*",
            "mode": "rule",
            "log-level": "info",
            "ipv6": False,
            "sniffing": True,
            "tun": {"enable": False},
        }
        self.proxies = {
            "🚀 默认代理": {
                "name": "🚀 默认代理",
                "type": "Selector",
                "now": "Auto",
                "all": ["Auto", "HK", "DIRECT"],
            },
            "Auto": {
                "name": "Auto",
                "type": "URLTest",
                "now": "HK",
                "all": ["HK", "JP"],
            },
            "HK": {"name": "HK", "type": "Shadowsocks"},
            "JP": {"name": "JP", "type": "Shadowsocks"},
            "DIRECT": {"name": "DIRECT", "type": "Direct"},
            "GLOBAL": {
                "name": "GLOBAL",
                "type": "Selector",
                "now": "🚀 默认代理",
                "all": ["🚀 默认代理", "Auto"],
            },
        }
        self.providers = {
            "sub": {
                "name": "sub",
                "vehicleType": "Http",
                "type": "Proxy",
                "updatedAt": "2026-01-01T00:00:00Z",
                "proxies": [
                    {"name": "HK", "type": "Shadowsocks"},
                    {"name": "JP", "type": "Shadowsocks"},
                ],
            },
            "default": {
                "name": "default",
                "vehicleType": "Compatible",
                "type": "Proxy",
                "proxies": [{"name": "DIRECT", "type": "Direct"}],
            },
        }
        self.connections = {
            "downloadTotal": 1024,
            "uploadTotal": 512,
            "memory": 204800,
            "connections": [{"id": "c1"}, {"id": "c2"}],
        }

    def record(self, method, path, query=None, body=None):
        self.calls.append(
            {"method": method, "path": path, "query": query or {}, "body": body}
        )

    def has_call(self, method, path):
        return any(c["method"] == method and c["path"] == path for c in self.calls)


class _Handler(BaseHTTPRequestHandler):
    server_version = "FakeMihomo/1.0"

    def log_message(self, fmt, *args):  # keep pytest output clean
        return

    @property
    def state(self) -> FakeMihomoState:
        return self.server.state  # type: ignore[attr-defined]

    def _send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_empty(self, status=204):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return None

    def _authorized(self):
        if not self.state.secret:
            return True
        return self.headers.get("Authorization") == f"Bearer {self.state.secret}"

    def _dispatch(self, method):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        body = self._read_json() if method in ("PUT", "PATCH", "POST") else None
        if not self._authorized():
            self._send_json({"message": "Unauthorized"}, 401)
            return
        self.state.record(method, path, query, body)

        if method == "GET" and path == "/version":
            return self._send_json(self.state.version)
        if method == "GET" and path == "/configs":
            return self._send_json(self.state.configs)
        if method == "PATCH" and path == "/configs":
            for key, value in (body or {}).items():
                self.state.configs[key] = value
            return self._send_empty(204)
        if method == "PUT" and path == "/configs":
            return self._send_empty(204)
        if method == "POST" and path == "/restart":
            return self._send_json({"status": "ok"})
        if method == "POST" and path in ("/cache/dns/flush", "/cache/fakeip/flush"):
            return self._send_empty(204)
        if method == "GET" and path == "/proxies":
            return self._send_json({"proxies": self.state.proxies})
        if method == "GET" and path == "/providers/proxies":
            return self._send_json({"providers": self.state.providers})
        if method == "GET" and path == "/connections":
            return self._send_json(self.state.connections)
        if method == "DELETE" and path == "/connections":
            return self._send_empty(204)
        if path.startswith("/proxies/"):
            rest = path[len("/proxies/"):]
            if rest.endswith("/delay"):
                name = rest[: -len("/delay")]
                if name == "HK":
                    return self._send_json({"delay": 42})
                if name == "JP":
                    return self._send_json({"delay": 88})
                if name in self.state.proxies:
                    return self._send_json({"delay": 20})
                return self._send_json({"message": "not found"}, 404)
            name = rest
            item = self.state.proxies.get(name)
            if item is None:
                return self._send_json({"message": "not found"}, 404)
            if method == "GET":
                return self._send_json(item)
            if method == "PUT":
                target = str((body or {}).get("name") or "")
                if item.get("type") == "Selector":
                    item["now"] = target
                elif item.get("type") in ("URLTest", "Fallback"):
                    item["fixed"] = target
                else:
                    return self._send_json({"message": "Must be a Selector"}, 400)
                return self._send_empty(204)
            if method == "DELETE":
                if item.get("type") in ("URLTest", "Fallback"):
                    item.pop("fixed", None)
                    return self._send_empty(204)
                return self._send_json({"message": "bad request"}, 400)
        if path.startswith("/group/") and path.endswith("/delay"):
            name = path[len("/group/"):-len("/delay")]
            item = self.state.proxies.get(name) or {}
            if item.get("type") in ("URLTest", "Fallback"):
                item.pop("fixed", None)
            return self._send_json({"HK": 50, "JP": 80})
        if path.startswith("/providers/proxies/"):
            rest = path[len("/providers/proxies/"):]
            if rest.endswith("/healthcheck"):
                return self._send_json({"delay": 66})
            if method == "PUT":
                return self._send_empty(204)
        if method == "GET" and path == "/logs":
            lines = (
                json.dumps({"type": "info", "payload": "fake log line 1"}) + "\n"
                + json.dumps({"type": "warning", "payload": "fake log line 2"}) + "\n"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(lines)))
            self.end_headers()
            self.wfile.write(lines)
            return
        if method == "GET" and path == "/traffic":
            lines = (
                json.dumps({"up": 100, "down": 200, "upTotal": 5000, "downTotal": 9000}) + "\n"
                + json.dumps({"up": 110, "down": 220, "upTotal": 5110, "downTotal": 9220}) + "\n"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(lines)))
            self.end_headers()
            self.wfile.write(lines)
            return
        if method == "GET" and path == "/memory":
            lines = (json.dumps({"inuse": 123456, "oslimit": 0}) + "\n").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(lines)))
            self.end_headers()
            self.wfile.write(lines)
            return
        return self._send_json({"message": "not found"}, 404)

    def do_GET(self):
        self._dispatch("GET")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")


@pytest.fixture()
def fake_mihomo():
    state = FakeMihomoState()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.state = state  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield state, f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def plugin_module(monkeypatch):
    app = types.ModuleType("app")
    app.__path__ = []
    sdk = types.ModuleType("app.sdk")
    sdk.__path__ = []
    logging_mod = types.ModuleType("app.sdk.logging")

    class _Logger:
        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    logging_mod.logger = _Logger()
    plugin_mod_stub = types.ModuleType("app.sdk.plugin")

    class _PluginBase:
        def __init__(self):
            self._saved_config = None

        def update_config(self, cfg):
            self._saved_config = cfg

        def post_message(self, **kwargs):
            pass

    plugin_mod_stub._PluginBase = _PluginBase
    for name, mod in (
        ("app", app),
        ("app.sdk", sdk),
        ("app.sdk.logging", logging_mod),
        ("app.sdk.plugin", plugin_mod_stub),
    ):
        monkeypatch.setitem(sys.modules, name, mod)

    pkg_name = "mihomopanelselfuse_testpkg"
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        PLUGIN_DIR / "__init__.py",
        submodule_search_locations=[str(PLUGIN_DIR)],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = module
    spec.loader.exec_module(module)
    try:
        yield module
    finally:
        sys.modules.pop(pkg_name, None)
        for sub in ("clash_client", "netcheck"):
            sys.modules.pop(f"{pkg_name}.{sub}", None)


def _make_plugin(plugin_module, base_url, **overrides):
    plugin = plugin_module.MihomoPanelSelfUse()
    cfg = {
        **plugin_module._DEFAULT_CONFIG,
        "api_url": base_url,
        "secret": "",
        **overrides,
    }
    plugin._config = cfg
    plugin._enabled = True
    return plugin


# ---------------------------------------------------------------------- tests


def test_normalize_api_url(plugin_module):
    assert plugin_module.normalize_api_url("192.168.1.100:9090/ui/zashboard/") == "http://192.168.1.100:9090"
    assert plugin_module.normalize_api_url(" http://nas.local:9090/#/proxies ") == "http://nas.local:9090"
    assert plugin_module.normalize_api_url("") == ""


def test_secret_optional_and_auth(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    client_mod = sys.modules["mihomopanelselfuse_testpkg.clash_client"]

    async def scenario():
        # 容器部署未设置 secret：不带 Authorization 头也能访问
        client = client_mod.ClashClient(base_url, "")
        version = await client.version()
        assert version["version"] == "v1.19.0"
        assert "Authorization" not in client._headers()

        # 服务端开启 secret 后：空 secret 401，正确 secret 200
        state.secret = "s3cr3t"
        with pytest.raises(client_mod.ClashApiError) as exc_info:
            await client.version()
        assert exc_info.value.status == 401
        assert "API 密钥错误" in exc_info.value.message
        ok = await client_mod.ClashClient(base_url, "s3cr3t").version()
        assert ok["meta"] is True

    asyncio.run(scenario())


def test_build_status_and_groups(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    client_mod = sys.modules["mihomopanelselfuse_testpkg.clash_client"]
    client = client_mod.ClashClient(base_url, "")

    async def scenario():
        status = await client_mod.build_status(client)
        assert status["version"] == "v1.19.0"
        assert status["meta"] is True
        assert status["compat"]["level"] == "partial"
        assert "清 DNS 缓存" in status["compat"]["missing"]
        assert status["mode"] == "rule"
        assert status["ipv6"] is False
        assert status["sniffing"] is True
        assert status["ports"]["mixed"] == 7892
        assert status["ports"]["tun"] is False
        assert status["active_connections"] == 2
        assert status["memory_bytes"] == 204800
        assert status["download_total"] == 1024

        groups = await client_mod.build_groups(client)
        names = [g["name"] for g in groups]
        assert names[0] == "🚀 默认代理"
        default = groups[0]
        assert default["type"] == "Selector"
        assert default["selectable"] is True
        assert default["auto"] is False
        assert default["now"] == "Auto"
        auto = next(g for g in groups if g["name"] == "Auto")
        assert auto["type"] == "URLTest"
        assert auto["auto"] is True
        assert auto["selectable"] is True
        assert auto["fixed"] == ""
        member_names = [m["name"] for m in default["members"]]
        assert member_names == ["Auto", "HK", "DIRECT"]
        assert default["members"][0]["selected"] is True

    asyncio.run(scenario())


def test_manage_operations(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)

    async def scenario():
        res = await plugin.api_manage(FakeRequest({"op": "close_connections"}))
        assert res["success"] is True
        assert state.has_call("DELETE", "/connections")

        res = await plugin.api_manage(FakeRequest({"op": "reload_config"}))
        assert res["success"] is True
        reload_calls = [c for c in state.calls if c["method"] == "PUT" and c["path"] == "/configs"]
        assert reload_calls and reload_calls[0]["query"].get("force") == "true"
        assert reload_calls[0]["body"] == {"path": ""}

        res = await plugin.api_manage(FakeRequest({"op": "restart_core"}))
        assert res["success"] is True
        assert state.has_call("POST", "/restart")

        res = await plugin.api_manage(FakeRequest({"op": "flush_dns"}))
        assert res["success"] is True
        assert state.has_call("POST", "/cache/dns/flush")

        res = await plugin.api_manage(FakeRequest({"op": "flush_fakeip"}))
        assert res["success"] is True
        assert state.has_call("POST", "/cache/fakeip/flush")

        res = await plugin.api_manage(FakeRequest({"op": "setting", "setting": "allow_lan", "value": "0"}))
        assert res["success"] is True
        assert state.configs["allow-lan"] is False
        res = await plugin.api_manage(FakeRequest({"op": "setting", "setting": "ipv6", "value": True}))
        assert res["success"] is True
        assert state.configs["ipv6"] is True
        res = await plugin.api_manage(FakeRequest({"op": "setting", "setting": "sniffing", "value": "0"}))
        assert res["success"] is True
        assert state.configs["sniffing"] is False

        res = await plugin.api_manage(FakeRequest({"op": "setting", "setting": "oversea", "value": "1"}))
        assert res["success"] is False and res["code"] == 400
        res = await plugin.api_manage(FakeRequest({"op": "unknown"}))
        assert res["success"] is False and res["code"] == 400

    asyncio.run(scenario())


def test_switch_and_unlock_auto_group(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)

    async def scenario():
        res = await plugin.api_switch(FakeRequest({"group": "Auto", "name": "JP"}))
        assert res["success"] is True
        assert state.proxies["Auto"]["fixed"] == "JP"
        assert plugin._auto_locks.get("Auto") == "JP"
        assert "已锁定节点" in res["message"]

        res = await plugin.api_unlock(FakeRequest({"group": "Auto"}))
        assert res["success"] is True
        assert state.proxies["Auto"].get("fixed") in (None, "")
        assert "Auto" not in plugin._auto_locks
        assert state.has_call("DELETE", "/proxies/Auto")

        res = await plugin.api_switch(FakeRequest({"group": "🚀 默认代理", "name": "HK"}))
        assert res["success"] is True
        assert state.proxies["🚀 默认代理"]["now"] == "HK"
        assert "已切换" in res["message"]
        assert "🚀 默认代理" not in plugin._auto_locks

    asyncio.run(scenario())


def test_auto_group_delay_does_not_clear_fixed(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    state.proxies["Auto"]["fixed"] = "JP"
    client_mod = sys.modules["mihomopanelselfuse_testpkg.clash_client"]
    client = client_mod.ClashClient(base_url, "")

    async def scenario():
        results = await client_mod.test_delays(client, ["Auto", "HK"], timeout=2000)
        assert results["Auto"]["delay"] == 20
        # HK 同时存在于订阅 provider 中：按 mihomo 约定走 /providers/proxies/{provider}/{name}/healthcheck
        assert results["HK"]["delay"] == 66
        assert state.proxies["Auto"].get("fixed") == "JP"
        assert not any(c["path"] == "/group/Auto/delay" for c in state.calls)
        assert any(c["path"] == "/proxies/Auto/delay" for c in state.calls)
        assert any(c["path"] == "/providers/proxies/sub/HK/healthcheck" for c in state.calls)

    asyncio.run(scenario())


def test_api_status_merges_traffic_and_memory(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)
    plugin._traffic = {"up": 321, "down": 654, "up_total": 7000, "down_total": 8000}
    plugin._memory_bytes = 999000

    res = asyncio.run(plugin.api_status())
    assert res["success"] is True
    data = res["data"]
    assert data["traffic"] == {"up": 321, "down": 654, "up_total": 7000, "down_total": 8000}
    assert data["memory_bytes"] == 999000
    assert data["upload_total"] == 7000
    assert data["download_total"] == 8000


def test_stats_stream_collects_traffic_and_memory(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)

    async def scenario():
        plugin._stats_stop = threading.Event()

        def _stop_when_ready():
            deadline = time.time() + 8
            while time.time() < deadline:
                if plugin._traffic.get("up") == 110 and plugin._memory_bytes == 123456:
                    break
                time.sleep(0.05)
            plugin._stats_stop.set()

        threading.Thread(target=_stop_when_ready, daemon=True).start()
        await asyncio.wait_for(plugin._stats_loop(), timeout=10)
        assert plugin._traffic.get("up") == 110
        assert plugin._traffic.get("down") == 220
        assert plugin._traffic.get("up_total") == 5110
        assert plugin._memory_bytes == 123456

    asyncio.run(scenario())


def test_clash_proxy_url_override_and_auto(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)

    async def scenario():
        derived = await plugin._clash_proxy_url()
        host = urlparse(base_url).hostname
        assert derived == f"http://{host}:7892"
        plugin._config["proxy_url"] = "192.168.1.100:7893"
        overridden = await plugin._clash_proxy_url()
        assert overridden == "http://192.168.1.100:7893"

    asyncio.run(scenario())


def test_kernel_export_resolves_group_chain(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)

    async def scenario():
        # 默认代理(Selector) -> Auto(URLTest) -> HK
        assert await plugin._kernel_export() == "HK"
        state.proxies["Auto"]["fixed"] = "JP"
        assert await plugin._kernel_export() == "JP"

    asyncio.run(scenario())


def test_kernel_probe_uses_provider_healthcheck(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)

    async def scenario():
        result = await plugin._kernel_probe("HK", "https://www.gstatic.com/generate_204", 3)
        assert result["delay"] == 66
        assert state.has_call("GET", "/providers/proxies/sub/HK/healthcheck")

    asyncio.run(scenario())


def test_default_config_is_empty_and_no_workers_before_configured(plugin_module):
    assert plugin_module._DEFAULT_CONFIG["api_url"] == ""
    assert plugin_module._DEFAULT_CONFIG["dashboard_url"] == ""
    plugin = plugin_module.MihomoPanelSelfUse()
    plugin.init_plugin({"enabled": True, "api_url": ""})
    try:
        assert plugin._log_thread is None
        assert plugin._net_thread is None
        assert plugin._stats_thread is None
    finally:
        plugin.stop_service()


def test_allow_commands_false_blocks_plugin_and_button_actions(plugin_module):
    plugin = plugin_module.MihomoPanelSelfUse()
    plugin._config = {**plugin_module._DEFAULT_CONFIG, "allow_commands": False}
    replies = []
    plugin._send_reply = lambda channel, title, text, buttons=None, **kw: replies.append((title, text))

    plugin._handle_plugin_action(
        types.SimpleNamespace(event_data={"action": "mh_auto", "arg_str": "Auto", "channel": None})
    )
    assert "allow_commands=false" in replies[-1][1]

    replies.clear()
    plugin._handle_message_action(
        types.SimpleNamespace(
            event_data={"plugin_id": "MihomoPanelSelfUse", "text": "mh:nn:0", "channel": None}
        )
    )
    assert "allow_commands=false" in replies[-1][1]

    replies.clear()
    plugin._handle_message_action(
        types.SimpleNamespace(
            event_data={"plugin_id": "MihomoPanelSelfUse", "text": "mh:m:global", "channel": None}
        )
    )
    assert "allow_commands=false" in replies[-1][1]


def test_mh_node_group_arg_uses_sync_text_builder(plugin_module):
    plugin = plugin_module.MihomoPanelSelfUse()
    plugin._config = {**plugin_module._DEFAULT_CONFIG, "allow_commands": True}
    plugin._cmd_groups = []
    replies = []
    plugin._send_reply = lambda channel, title, text, buttons=None, **kw: replies.append(text)

    plugin._handle_plugin_action(
        types.SimpleNamespace(event_data={"action": "mh_node", "arg_str": "Auto", "channel": None})
    )
    assert replies and "过期" in replies[-1]


def test_save_config_normalizes_and_restarts_workers(plugin_module, fake_mihomo, monkeypatch):
    state, base_url = fake_mihomo
    plugin = _make_plugin(plugin_module, base_url)
    restarted = []
    monkeypatch.setattr(plugin, "_restart_log_worker", lambda: restarted.append("log"))
    monkeypatch.setattr(plugin, "_restart_net_worker", lambda: restarted.append("net"))
    monkeypatch.setattr(plugin, "_restart_stats_worker", lambda: restarted.append("stats"))
    monkeypatch.setattr(plugin, "_restart_smart_lock_worker", lambda: restarted.append("lock"))

    res = asyncio.run(
        plugin.api_save_config(
            FakeRequest(
                {
                    "enabled": True,
                    "api_url": "192.168.1.100:9090/ui/zashboard/",
                    "secret": "",
                    "proxy_url": "http://192.168.1.100:7892",
                }
            )
        )
    )
    assert res["success"] is True
    assert plugin._config["api_url"] == "http://192.168.1.100:9090"
    assert plugin._saved_config["proxy_url"] == "http://192.168.1.100:7892"
    assert set(restarted) == {"log", "net", "stats", "lock"}


def test_commands_and_metadata(plugin_module):
    plugin = plugin_module.MihomoPanelSelfUse()
    assert plugin.plugin_name == "Mihomo 控制面板（自用版）"
    assert plugin.plugin_version == "1.1.0"
    assert plugin.plugin_config_prefix == "mihomopanelselfuse_"
    assert plugin.plugin_icon.endswith("/icons/MihomoPanel.png")
    assert "LXT-A-X" in plugin.plugin_author
    assert "plugins.v3/mihomopanelselfuse/README.md" in plugin.plugin_readme

    nav = plugin.get_sidebar_nav()
    assert nav[0]["title"] == "Mihomo"
    meta = plugin.get_dashboard_meta()
    assert meta[0]["name"] == "Mihomo 状态"

    # EventType 为 None 时 get_command 返回空；手工注入一个假的 EventType 校验命令名
    plugin_module.EventType = types.SimpleNamespace(PluginAction="plugin_action")
    try:
        commands = plugin.get_command()
    finally:
        plugin_module.EventType = None
    cmds = [item["cmd"] for item in commands]
    assert cmds == ["/mh_status", "/mh_check", "/mh_node", "/mh_mode", "/mh_auto", "/mh_refresh", "/mh_help"]
    assert all(item["data"]["action"].startswith("mh_") for item in commands)
    help_text = plugin._help_text()
    assert "/mh_auto" in help_text and "/mh_node" in help_text
    assert "/oc_" not in help_text


def test_api_routes_no_openwrt_endpoints(plugin_module):
    plugin = plugin_module.MihomoPanelSelfUse()
    paths = {item["path"] for item in plugin.get_api()}
    assert "/manage" in paths
    assert not any("ocweb" in p for p in paths)
    assert "/status" in paths and "/unlock" in paths and "/netcheck" in paths


def test_evaluate_compat_versions(plugin_module):
    client_mod = sys.modules["mihomopanelselfuse_testpkg.clash_client"]
    parse_version = client_mod.parse_version
    evaluate = client_mod.evaluate_compat

    assert parse_version("v1.19.34") == (1, 19, 34)
    assert parse_version("Mihomo v1.19.12") == (1, 19, 12)
    assert parse_version("alpha-dca26db") is None

    full = evaluate({"meta": True, "version": "v1.19.34"})
    assert full["level"] == "full" and full["supported"] is True
    assert full["label"] == "全功能支持" and not full["missing"]
    assert "v1.19.12" in full["summary"]

    no_dns_flush = evaluate({"meta": True, "version": "v1.19.11"})
    assert no_dns_flush["level"] == "partial" and no_dns_flush["supported"] is True
    assert no_dns_flush["missing"] == ["清 DNS 缓存"]
    assert "v1.19.12" in no_dns_flush["summary"]

    old_118 = evaluate({"meta": True, "version": "v1.18.10"})
    assert old_118["level"] == "partial"
    assert "自动组锁定/恢复自动" in old_118["missing"]

    too_old = evaluate({"meta": True, "version": "v1.17.0"})
    assert too_old["level"] == "unsupported" and too_old["supported"] is False
    assert too_old["label"] == "版本过旧"

    clash = evaluate({"meta": False, "version": "v1.18.0"})
    assert clash["level"] == "unsupported" and clash["missing"]

    alpha = evaluate({"meta": True, "version": "alpha-dca26db"})
    assert alpha["level"] == "unknown" and alpha["supported"] is None
    assert "版本未知" == alpha["label"]


def test_api_status_includes_compat(plugin_module, fake_mihomo):
    state, base_url = fake_mihomo
    state.version = {"meta": True, "version": "v1.19.34"}
    plugin = _make_plugin(plugin_module, base_url)
    res = asyncio.run(plugin.api_status())
    assert res["success"] is True
    assert res["data"]["compat"]["level"] == "full"
    assert res["data"]["compat"]["label"] == "全功能支持"


def test_frontend_sources_adapted():
    config_vue = (PLUGIN_DIR / "src" / "Config.vue").read_text(encoding="utf-8")
    app_vue = (PLUGIN_DIR / "src" / "AppPage.vue").read_text(encoding="utf-8")
    dashboard_vue = (PLUGIN_DIR / "src" / "Dashboard.vue").read_text(encoding="utf-8")
    for text in (config_vue, app_vue, dashboard_vue):
        assert "openwrt" not in text.lower()
        assert "ocweb" not in text
    assert "Mihomo API 地址" in config_vue
    assert "proxy_url" in config_vue
    assert "API 密钥（secret，可留空）" in config_vue
    assert "api_url: ''" in config_vue
    assert "/manage" in app_vue
    assert "MihomoPanelSelfUse" in app_vue
    assert "自动组（URLTest/Fallback）也逐节点测" in app_vue
    assert "compat.label" in app_vue and "compat.summary" in app_vue
    assert "compat.label" in dashboard_vue
    assert "v1.19.12" in config_vue
    dist_dir = PLUGIN_DIR / "dist" / "assets"
    assert dist_dir.is_dir()
    bundle = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in dist_dir.glob("*.js"))
    assert "MihomoPanelSelfUse" in bundle
    assert "/manage" in bundle
    assert "ocweb" not in bundle
    assert "OpenClash" not in bundle
