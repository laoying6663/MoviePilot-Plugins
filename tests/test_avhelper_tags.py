"""AVHelper v1.6.0：下载标签投递与侧栏导航声明离线单测（不访问网络/宿主）。"""
from __future__ import annotations

import ast
import importlib
import logging
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins.v3" / "avhelperselfuse"
INIT_PATH = PLUGIN_ROOT / "__init__.py"


def _ensure_host_stubs() -> None:
    for name in ("app", "app.sdk", "app.sdk.logging", "app.sdk.config", "app.sdk.network"):
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)
    sys.modules["app"].sdk = sys.modules["app.sdk"]
    sdk = sys.modules["app.sdk"]
    sdk.logging = sys.modules["app.sdk.logging"]
    sdk.config = sys.modules["app.sdk.config"]
    sdk.network = sys.modules["app.sdk.network"]
    logging_mod = sys.modules["app.sdk.logging"]
    if not hasattr(logging_mod, "logger"):
        logging_mod.logger = logging.getLogger("avhelper-tests")
    config_mod = sys.modules["app.sdk.config"]
    if not hasattr(config_mod, "settings"):
        config_mod.settings = SimpleNamespace(
            MP_DOMAIN=lambda url: "",
            TZ="Asia/Shanghai",
            PROXY=None,
            SECURITY_IMAGE_DOMAINS=[],
        )
    network_mod = sys.modules["app.sdk.network"]
    if not hasattr(network_mod, "SitesHelper"):
        network_mod.SitesHelper = type("SitesHelper", (), {"get_indexers": lambda self: []})
    if not hasattr(network_mod, "RequestUtils"):
        network_mod.RequestUtils = type("RequestUtils", (), {})


@pytest.fixture(scope="module")
def tasks():
    _ensure_host_stubs()
    pkg_name = "avhelper_tags_under_test"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(PLUGIN_ROOT)]
        sys.modules[pkg_name] = pkg
    return importlib.import_module(f"{pkg_name}.tasks")


class RecordingChain:
    """支持 `label` 参数的宿主下载链替身（与 MoviePilot ChainBase.download 同形）。"""

    def __init__(self):
        self.calls = []

    def download(self, content, download_dir, cookie, category=None, downloader=None, label=None, **kwargs):
        self.calls.append({
            "content": content,
            "download_dir": download_dir,
            "cookie": cookie,
            "category": category,
            "downloader": downloader,
            "label": label,
            "extra": kwargs,
        })
        return ("qb-main", "a" * 40, "Original", "添加下载成功")


class OldRecordingChain:
    """旧宿主下载链替身：签名里没有 `label`，传了会 TypeError。"""

    def __init__(self):
        self.calls = []

    def download(self, content, download_dir, cookie, category=None, downloader=None):
        self.calls.append({"content": content, "download_dir": download_dir, "cookie": cookie,
                           "category": category, "downloader": downloader})
        return ("qb-main", "b" * 40, "Original", "添加下载成功")


class FakeSearcher:
    def resolve(self, content, site, **kwargs):
        return content, ""


def make_engine(tasks, chain, options):
    engine = tasks.TaskEngine.__new__(tasks.TaskEngine)
    engine.plugin = SimpleNamespace(chain=chain, _proxy="")
    engine.searcher = FakeSearcher()
    # 下拉框清单按后端 `downloader_options()` 排序（default 置顶 + 名称排序）；
    # 默认下载器判定清单保留传入的宿主配置顺序，两者故意分开以便测顺序差异。
    engine.downloader_options = lambda: sorted(
        options, key=lambda row: (0 if row.get("default") else 1, row.get("name") or ""))
    engine._delivery_downloader_options = lambda: list(options)
    return engine


def run_delivery(tasks, rule, *, chain=None, options=None):
    chain = chain or RecordingChain()
    if options is None:
        options = [{"name": "qb-main", "type": "qbittorrent", "default": True}]
    engine = make_engine(tasks, chain, options)
    cand = {"_enclosure": "magnet:?xt=urn:btih:" + "c" * 40, "site": "JavDB 磁力"}
    merged = tasks.merge_rule(rule)
    resolved = tasks.resolve_delivery(merged)
    result = engine._resolve_and_download(cand, merged, resolved=resolved)
    assert result["ok"] is True
    return chain.calls[0], resolved


def test_merge_rule_tags_default_and_three_state(tasks):
    assert tasks.DEFAULT_RULE["tags"] == "AV"
    # 旧配置缺字段 / null：回默认 AV
    assert tasks.merge_rule({})["tags"] == "AV"
    assert tasks.merge_rule({"tags": None})["tags"] == "AV"
    # 显式清空（含纯空白）：保留空串，投递时不写标签
    assert tasks.merge_rule({"tags": ""})["tags"] == ""
    assert tasks.merge_rule({"tags": "   "})["tags"] == ""
    # 多标签逗号（兼容中文逗号）分隔、去空白、去空项、去重保序
    assert tasks.merge_rule({"tags": " AV, 中字 ,AV，4K "})["tags"] == "AV,中字,4K"
    assert tasks.merge_rule({"tags": ["AV", "4K", "AV"]})["tags"] == "AV,4K"


def test_resolve_delivery_returns_tags(tasks):
    resolved = tasks.resolve_delivery({"savePath": "/downloads", "category": "avi", "tags": "AV, 4K"})
    assert len(resolved) == 6
    download_dir, category_arg, downloader_arg, save_path, category, tags = resolved
    assert download_dir is not None and download_dir.as_posix() == "/downloads"
    assert category_arg == "avi"
    assert downloader_arg is None
    assert save_path == "/downloads"
    assert category == "avi"
    assert tags == "AV,4K"
    assert tasks.resolve_delivery({"tags": ""})[5] == ""


def test_qbittorrent_delivery_sends_label_as_tags(tasks):
    call, resolved = run_delivery(
        tasks,
        {"savePath": "/downloads", "downloader": "qb-main", "tags": "AV, 中字"},
    )
    assert resolved[5] == "AV,中字"
    assert call["label"] == "AV,中字"
    assert call["downloader"] == "qb-main"
    assert call["category"] == "avi"
    assert call["extra"] == {}


def test_qbittorrent_default_downloader_detected_when_name_empty(tasks):
    call, _ = run_delivery(tasks, {"savePath": "/downloads", "downloader": "", "tags": "AV"})
    assert call["label"] == "AV"


def test_cleared_tags_do_not_send_label(tasks):
    call, resolved = run_delivery(tasks, {"savePath": "/downloads", "downloader": "qb-main", "tags": ""})
    assert resolved[5] == ""
    assert call["label"] is None


def test_non_qbittorrent_downloader_ignores_tags(tasks):
    options = [
        {"name": "qb-main", "type": "qbittorrent", "default": False},
        {"name": "tr-main", "type": "transmission", "default": True},
    ]
    call, _ = run_delivery(
        tasks,
        {"savePath": "/downloads", "downloader": "tr-main", "tags": "AV"},
        options=options,
    )
    assert call["label"] is None
    # 未指定下载器但全局默认是 Transmission（即使同时启用了 qB）—— 宿主按默认配置名分派，
    # qB 模块查不到 tr-main 会返回 None，最终由 Transmission 接手，标签必须忽略。
    call_default, _ = run_delivery(
        tasks,
        {"savePath": "/downloads", "downloader": "", "tags": "AV"},
        options=options,
    )
    assert call_default["label"] is None
    # 反向：全局默认是 qB 时（Transmission 也启用）应写入标签
    call_qb, _ = run_delivery(
        tasks,
        {"savePath": "/downloads", "downloader": "", "tags": "AV"},
        options=[
            {"name": "qb-main", "type": "qbittorrent", "default": True},
            {"name": "tr-main", "type": "transmission", "default": False},
        ],
    )
    assert call_qb["label"] == "AV"


def test_empty_downloader_without_default_flag_uses_host_config_order(tasks):
    # 宿主未标 default 时按配置顺序取首个启用项；按名称排序会先排到 a-qb，
    # 若误用排序后的下拉框清单会错判成 qBittorrent。
    host_order = [
        {"name": "z-tr", "type": "transmission", "default": False},
        {"name": "a-qb", "type": "qbittorrent", "default": False},
    ]
    call, _ = run_delivery(
        tasks, {"savePath": "/downloads", "downloader": "", "tags": "AV"}, options=host_order,
    )
    assert call["label"] is None
    call_qb_first, _ = run_delivery(
        tasks, {"savePath": "/downloads", "downloader": "", "tags": "AV"},
        options=list(reversed(host_order)),
    )
    assert call_qb_first["label"] == "AV"


def test_downloader_config_rows_preserve_host_order(tasks, monkeypatch):
    _ensure_host_stubs()
    confs = [
        SimpleNamespace(name="z-tr", type="transmission", enabled=True, default=False),
        SimpleNamespace(name="a-qb", type="qbittorrent", enabled=True, default=False),
    ]
    services_mod = types.ModuleType("app.sdk.services")
    services_mod.DownloaderHelper = lambda: SimpleNamespace(
        get_configs=lambda: {conf.name: conf for conf in confs})
    monkeypatch.setitem(sys.modules, "app.sdk.services", services_mod)
    monkeypatch.setattr(sys.modules["app.sdk"], "services", services_mod, raising=False)
    engine = tasks.TaskEngine.__new__(tasks.TaskEngine)
    assert [row["name"] for row in engine._downloader_config_rows()] == ["z-tr", "a-qb"]
    # 公开下拉框清单仍按 default 置顶 + 名称排序；默认下载器判定清单保留宿主配置顺序
    assert [row["name"] for row in engine.downloader_options()] == ["a-qb", "z-tr"]
    assert [row["name"] for row in engine._delivery_downloader_options()] == ["z-tr", "a-qb"]


def test_old_host_without_label_parameter_ignores_tags(tasks):
    chain = OldRecordingChain()
    call, _ = run_delivery(
        tasks,
        {"savePath": "/downloads", "downloader": "qb-main", "tags": "AV"},
        chain=chain,
    )
    assert "label" not in call
    assert call["downloader"] == "qb-main"


def _extract_sidebar_nav():
    tree = ast.parse(INIT_PATH.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == "AVHelperSelfUse")
    method = next(node for node in cls.body
                  if isinstance(node, ast.FunctionDef) and node.name == "get_sidebar_nav")
    returns = [node for node in ast.walk(method) if isinstance(node, ast.Return)]
    assert returns, "get_sidebar_nav 缺少 return"
    return ast.literal_eval(returns[0].value)


def test_sidebar_nav_declares_discovery_entry():
    nav = _extract_sidebar_nav()
    assert isinstance(nav, list) and len(nav) == 1
    item = nav[0]
    assert item["nav_key"] == "main"
    assert item["section"] == "discovery"          # 与「联合搜索」同一左侧分组
    assert item["permission"] == "discovery"
    assert item["icon"].startswith("mdi-")
    assert isinstance(item["order"], int)
    assert "AV" in item["title"]
    assert not any(ch in item["nav_key"] for ch in "/?# ")
