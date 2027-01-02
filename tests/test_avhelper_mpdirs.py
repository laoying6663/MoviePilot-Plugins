"""AVHelper v1.5.0：MP 目录绑定与 JavDB 媒体源桥接离线单测（不访问网络/宿主）。"""
from __future__ import annotations

import ast
import importlib
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins.v3" / "avhelperselfuse"

USER_DIRS = [
    {"name": "目录1", "storage": "local", "download_path": "/vol3/1000/qb下载/download/",
     "library_path": "/vol3/1000/qb下载/link/", "transfer_type": "link", "priority": 1},
    {"name": "目录2", "storage": "local", "download_path": "/vol4/1000/qb下载2/download/",
     "library_path": "/vol4/1000/qb下载2/link/", "transfer_type": "link", "priority": 2},
    {"name": "目录3", "storage": "local", "download_path": "/vol00/Media3/pt下载3/download/",
     "library_path": "/vol00/Media3/pt下载3/link/", "transfer_type": "move", "priority": 3},
    {"name": "目录4", "storage": "local", "download_path": "/vol00/Media4/pt下载4/download/",
     "library_path": "/vol00/Media4/pt下载4/link/", "transfer_type": "copy", "priority": 4},
]


@pytest.fixture(scope="session")
def mp():
    pkg_name = "avhelper_mp_under_test"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(PLUGIN_ROOT)]
        sys.modules[pkg_name] = pkg
    modules = {}
    for name in ("mpdirs", "mpsource", "store", "scraper.numbers", "scraper.writer",
                 "scraper.config", "scraper.organize_config", "scraper.organizer"):
        modules[name.split(".")[-1]] = importlib.import_module(f"{pkg_name}.{name}")
    return SimpleNamespace(**modules)


def test_directory_options_and_auto_match_user_legacy_path(mp):
    dirs = mp.mpdirs.load_directories(lambda: USER_DIRS)
    assert [d["label"] for d in dirs] == ["目录1", "目录2", "目录3", "目录4"]
    options = mp.mpdirs.directory_options(dirs)
    assert options[1]["value"].startswith("dir:/vol4/1000/qb下载2/download|/vol4/1000/qb下载2/link")
    assert "目录2" in options[1]["title"] and "→" in options[1]["title"]

    res = mp.mpdirs.resolve_for_rule(
        {"mpDirectory": "auto", "avDownloadSubdir": "成人", "avLibrarySubdir": "AV"},
        directories=dirs, hint_paths=["/vol4/1000/qb下载2/成人"],
    )
    assert res["mode"] == "auto" and res["matchedBy"] == "auto"
    assert res["selected"]["label"] == "目录2"
    assert res["downloadDir"] == "/vol4/1000/qb下载2/download/成人"
    assert res["libraryDir"] == "/vol4/1000/qb下载2/link/AV"
    assert res["error"] == ""


def test_stable_directory_token_survives_reorder_and_idx_does_not(mp):
    dirs = mp.mpdirs.load_directories(lambda: USER_DIRS)
    token = mp.mpdirs.directory_options(dirs)[1]["value"]
    reordered = mp.mpdirs.load_directories(lambda: [USER_DIRS[0], USER_DIRS[2], USER_DIRS[1], USER_DIRS[3]])
    stable = mp.mpdirs.resolve_for_rule({"mpDirectory": token}, directories=reordered)
    assert stable["selected"]["label"] == "目录2"
    assert stable["downloadDir"] == "/vol4/1000/qb下载2/download/成人"
    legacy = mp.mpdirs.resolve_for_rule({"mpDirectory": "idx:1"}, directories=reordered)
    assert legacy["selected"]["label"] == "目录3"  # idx 顺序变化后会绑到别的盘，因此选项用稳定 dir: 标识


def test_binding_validation_and_errors(mp):
    with pytest.raises(mp.mpdirs.BindingError):
        mp.mpdirs.validate_binding({"av_download_subdir": "/abs", "av_library_subdir": "AV"})
    with pytest.raises(mp.mpdirs.BindingError):
        mp.mpdirs.validate_binding({"av_download_subdir": "../escape", "av_library_subdir": "AV"})
    off = mp.mpdirs.validate_binding({"mpDirectory": "off", "av_download_subdir": "", "av_library_subdir": "AV"})
    assert off["mp_directory"] == "" and off["av_download_subdir"] == ""

    dirs = mp.mpdirs.load_directories(lambda: USER_DIRS)
    missing = mp.mpdirs.resolve_for_rule({"mpDirectory": "dir:/nope/download|/nope/link"}, directories=dirs)
    assert missing["mode"] == "explicit" and missing["error"] == "directory_not_found"
    auto_miss = mp.mpdirs.resolve_for_rule({"mpDirectory": "auto"}, directories=dirs, hint_paths=["/other/place"])
    assert auto_miss["mode"] == "auto" and auto_miss["matchedBy"] == "auto_miss" and auto_miss["error"] == ""

    remote = mp.mpdirs.load_directories(lambda: [
        {"name": "远端", "storage": "alist", "download_path": "alist:/x/download", "library_path": "alist:/x/link"}
    ])
    res = mp.mpdirs.resolve_for_rule({"mpDirectory": "idx:0"}, directories=remote)
    assert res["error"] == "non_local_storage" and res["active"] is False

    overlap = mp.mpdirs.load_directories(lambda: [
        {"name": "同目录", "storage": "local", "download_path": "/data/same", "library_path": "/data/same"}
    ])
    res = mp.mpdirs.resolve_for_rule(
        {"mpDirectory": "idx:0", "avDownloadSubdir": "AV", "avLibrarySubdir": "AV"}, directories=overlap)
    assert res["error"] == "download_library_overlap"


def test_resolve_save_path_priority_and_explicit_failure(mp):
    rsp = mp.mpdirs.resolve_save_path
    explicit = {"mode": "explicit", "error": "", "downloadDir": "/vol4/1000/qb下载2/download/成人"}
    legacy = {"savePath": "/vol4/1000/qb下载2/成人"}
    # 单次覆盖最高
    assert rsp(legacy, " /tmp/one-off ", explicit) == "/tmp/one-off"
    assert rsp(legacy, "", explicit) == ""
    # 显式选目录后旧 savePath 保留但不再生效
    assert rsp(legacy, None, explicit) == "/vol4/1000/qb下载2/download/成人"
    # 高级覆盖重新使用旧路径；旧路径为空时仍用推导
    assert rsp({**legacy, "advancedPaths": True}, None, explicit) == "/vol4/1000/qb下载2/成人"
    assert rsp({"savePath": "", "advancedPaths": True}, None, explicit) == "/vol4/1000/qb下载2/download/成人"
    # 显式绑定失效必须报错，不能静默落到旧路径
    broken = {"mode": "explicit", "error": "directory_not_found", "downloadDir": ""}
    with pytest.raises(mp.mpdirs.BindingError) as exc:
        rsp(legacy, None, broken)
    assert "不存在" in str(exc.value)
    # 高级覆盖开启且旧路径可用时，绑定失效不阻塞
    assert rsp({**legacy, "advancedPaths": True}, None, broken) == "/vol4/1000/qb下载2/成人"
    # auto 仅推荐：有旧路径保持旧行为；无旧路径才使用自动匹配结果
    auto = {"mode": "auto", "error": "", "downloadDir": "/vol4/1000/qb下载2/download/成人"}
    assert rsp(legacy, None, auto) == "/vol4/1000/qb下载2/成人"
    assert rsp({"savePath": ""}, None, auto) == "/vol4/1000/qb下载2/download/成人"
    assert rsp(legacy, None, {"mode": "off", "error": "", "downloadDir": "/x"}) == "/vol4/1000/qb下载2/成人"


def test_organizer_overlay_does_not_overwrite_legacy_settings(mp, tmp_path):
    store = mp.store.Store(db_path=tmp_path / "avhelper.db")
    store.init()
    try:
        old_in = str(tmp_path / "legacy" / "成人")
        old_lib = str(tmp_path / "legacy-link" / "AV")
        derived_in = str(tmp_path / "download" / "成人")
        derived_lib = str(tmp_path / "link" / "AV")
        binding = {
            "mode": "explicit", "error": "", "errorMessage": "", "advanced": False,
            "downloadDir": derived_in, "libraryDir": derived_lib,
            "public": {"mode": "explicit"},
        }
        org = mp.organizer.Organizer(
            store, SimpleNamespace(), binding_provider=lambda: binding,
            file_resolver=lambda entry: [],
        )
        org.save_settings({
            "enabled": True, "auto_from_downloads": False,
            "incoming_dirs": [old_in], "incomplete_dirs": [old_in + "/incomplete"],
            "library_dir": old_lib, "mode": "hardlink", "move_enabled": False,
            "cross_device_policy": "fail", "settle_seconds": 1, "grace_seconds": 60,
        })
        effective = org.settings()
        assert effective["library_dir"] == derived_lib
        assert effective["incoming_dirs"] == [derived_in]
        assert effective["mode"] == "hardlink" and effective["move_enabled"] is False
        # 保存其它开关时不能把派生值写回旧配置
        org.save_settings({"auto_from_downloads": True})
        raw = org.raw_settings()
        assert raw["incoming_dirs"] == [old_in]
        assert raw["library_dir"] == old_lib
        assert raw["auto_from_downloads"] is True
        # 高级覆盖：旧路径重新生效
        binding["advanced"] = True
        assert org.settings()["incoming_dirs"] == [old_in]
        assert org.settings()["library_dir"] == old_lib
        # 显式绑定失效：阻止扫描/处理并给出明确错误
        binding.update({"advanced": False, "error": "directory_not_found",
                        "errorMessage": "所选 MoviePilot 目录不存在或已被修改，请刷新后重新选择",
                        "downloadDir": "", "libraryDir": ""})
        assert org.settings()["incoming_dirs"] == [old_in]
        blocked = org.run_pending(limit=1)
        assert blocked["success"] is False and blocked["error"] == "mp_directory_invalid"
        assert "不存在" in blocked["message"]
        assert org.scan()["error"] == "mp_directory_invalid"

        # 高级覆盖且旧整理路径为空：补推导目录，收件目录用实际生效的下载路径
        binding.update({"advanced": True, "error": "", "errorMessage": "",
                        "effectiveSavePath": old_in, "downloadDir": derived_in, "libraryDir": derived_lib})
        org.save_settings({"incoming_dirs": [], "library_dir": ""})
        filled = org.settings()
        assert filled["incoming_dirs"] == [old_in]
        assert filled["library_dir"] == derived_lib
        # 高级覆盖下推导整理库与实际下载目录重叠时不补空
        binding["effectiveSavePath"] = derived_lib
        org.save_settings({"incoming_dirs": [], "library_dir": ""})
        overlap = org.settings()
        assert overlap["incoming_dirs"] == [] and overlap["library_dir"] == ""
    finally:
        store.close()


def test_organizer_auto_mode_fills_missing_with_effective_save_path(mp, tmp_path):
    store = mp.store.Store(db_path=tmp_path / "avhelper.db")
    store.init()
    try:
        legacy_in = str(tmp_path / "legacy" / "成人")
        derived_in = str(tmp_path / "download" / "成人")
        derived_lib = str(tmp_path / "link" / "AV")
        binding = {
            "mode": "auto", "error": "", "errorMessage": "", "advanced": False,
            "downloadDir": derived_in, "libraryDir": derived_lib,
            "effectiveSavePath": legacy_in,
            "public": {"mode": "auto"},
        }
        org = mp.organizer.Organizer(
            store, SimpleNamespace(), binding_provider=lambda: binding,
            file_resolver=lambda entry: [],
        )
        # 新装/未配置：自动匹配补空，收件目录采用实际生效的下载保存路径
        org.save_settings({
            "enabled": True, "auto_from_downloads": False,
            "incoming_dirs": [], "incomplete_dirs": [], "library_dir": "",
            "mode": "hardlink", "move_enabled": False,
            "cross_device_policy": "fail", "settle_seconds": 1, "grace_seconds": 60,
        })
        effective = org.settings()
        assert effective["incoming_dirs"] == [legacy_in]
        assert effective["library_dir"] == derived_lib
        raw = org.raw_settings()
        assert raw["incoming_dirs"] == [] and raw["library_dir"] == ""

        # 已有旧整理路径：自动匹配只推荐，不覆盖旧配置
        old_lib = str(tmp_path / "old-link" / "AV")
        org.save_settings({"incoming_dirs": [legacy_in], "library_dir": old_lib})
        kept = org.settings()
        assert kept["incoming_dirs"] == [legacy_in]
        assert kept["library_dir"] == old_lib

        # 推导目录与收件目录重叠时不补空，避免下载与整理目录重叠
        org.save_settings({"incoming_dirs": [], "library_dir": ""})
        binding["effectiveSavePath"] = derived_lib
        overlap = org.settings()
        assert overlap["incoming_dirs"] == [] and overlap["library_dir"] == ""
    finally:
        store.close()


class _FakeInfo:
    def __init__(self):
        self.media_source = None
        self.media_id = None
        self.type = None
        self.title = ""
        self.original_title = ""
        self.year = ""
        self.release_date = ""
        self.overview = ""
        self.runtime = 0
        self.poster_path = ""
        self.backdrop_path = ""
        self.actors = []
        self.directors = []
        self.production_companies = []
        self.genres = []
        self.keywords = []
        self.adult = False


DETAIL = {
    "number": "SSIS-001",
    "title": "中文标题",
    "origin_title": "日本語タイトル",
    "release_date": "2021-02-19",
    "summary": "剧情简介",
    "duration": 147,
    "cover_url": "https://c0.jdbstatic.com/cover.jpg",
    "preview_images": [{"large_url": "https://c0.jdbstatic.com/still.jpg"}],
    "actors": [{"name": "葵つかさ", "avatar_url": "https://c0.jdbstatic.com/a.jpg"}],
    "director_name": "导演A",
    "maker_name": "S1",
    "tags": [{"name": "剧情"}, {"name": "中字"}],
}


def test_build_mediainfo_preserves_identity_and_maps_fields(mp):
    info = mp.mpsource.build_mediainfo(
        DETAIL, media_id="ssis-001", info_factory=_FakeInfo,
        proxy_url=lambda u: "proxy:" + u, source="javdb",
    )
    assert info is not None
    assert info.media_source == "javdb"
    assert info.media_id == "ssis-001"  # 显式请求身份原样保留，不被展示番号改写
    assert info.title == "中文标题" and info.original_title == "日本語タイトル"
    assert info.year == "2021" and info.release_date == "2021-02-19"
    assert info.runtime == 147 and info.overview == "剧情简介" and info.adult is True
    assert info.poster_path == "proxy:https://c0.jdbstatic.com/cover.jpg"
    assert info.backdrop_path == "proxy:https://c0.jdbstatic.com/still.jpg"
    assert info.actors == [{"name": "葵つかさ", "avatar": "proxy:https://c0.jdbstatic.com/a.jpg"}]
    assert info.directors == [{"name": "导演A"}] and info.production_companies == [{"name": "S1"}]
    assert info.genres == [{"name": "剧情"}, {"name": "中字"}]
    assert info.keywords == ["剧情", "中字"]
    assert mp.mpsource.build_mediainfo({}, media_id="X", info_factory=_FakeInfo) is None


def test_search_results_dedupe_limit_and_source_selection(mp):
    payload = {"movies": [
        {"number": "SSIS-001", "title": "A", "cover_url": "https://x/a.jpg"},
        {"number": "SSIS-001", "title": "重复"},
        {"number": "SSIS-002", "title": "B"},
        {"title": "无番号"},
    ]}
    rows = mp.mpsource.search_results(payload, info_factory=_FakeInfo, limit=10)
    assert [r.media_id for r in rows] == ["SSIS-001", "SSIS-002"]
    assert [r.media_source for r in rows] == ["javdb", "javdb"]
    assert mp.mpsource.source_selected("javdb") is True
    assert mp.mpsource.source_selected("themoviedb") is False
    assert mp.mpsource.source_selected(None, "themoviedb,javdb") is True
    assert mp.mpsource.source_selected(None, "themoviedb") is False
    assert mp.mpsource.source_selected(("themoviedb", "javdb")) is True


def test_nfo_text_only_for_javdb_and_contains_uniqueid(mp):
    import xml.etree.ElementTree as ET

    info = mp.mpsource.build_mediainfo(DETAIL, media_id="SSIS-001", info_factory=_FakeInfo, source="javdb")
    nfo = mp.mpsource.nfo_text(info)
    assert nfo is not None
    root = ET.fromstring(nfo)
    assert root.tag == "movie"
    assert root.findtext("title") == "中文标题"
    uid = root.find("uniqueid")
    assert uid is not None and uid.attrib == {"type": "javdb", "default": "true"} and uid.text == "SSIS-001"
    assert root.findtext("releasedate") == "2021-02-19" and root.findtext("year") == "2021"
    assert [n.text for n in root.findall("actor/name")] == ["葵つかさ"]
    other = mp.mpsource.build_mediainfo(DETAIL, media_id="1", info_factory=_FakeInfo, source="themoviedb")
    assert mp.mpsource.nfo_text(other) is None
    assert mp.mpsource.nfo_text(None) is None


def test_image_map_and_plugin_image_url(mp):
    builder = lambda raw: "proxy:" + raw
    images = mp.mpsource.image_map(DETAIL, url_builder=builder)
    assert images == {
        "poster.jpg": "proxy:https://c0.jdbstatic.com/cover.jpg",
        "fanart.jpg": "proxy:https://c0.jdbstatic.com/still.jpg",
    }
    info = mp.mpsource.build_mediainfo(DETAIL, media_id="SSIS-001", info_factory=_FakeInfo, source="javdb")
    info.poster_path = "/api/v1/plugin/AVHelperSelfUse/img?url=x"
    info.backdrop_path = ""
    from_info = mp.mpsource.image_map_from_info(info, url_builder=lambda p: "abs:" + p)
    assert from_info == {"poster.jpg": "abs:/api/v1/plugin/AVHelperSelfUse/img?url=x"}
    other = mp.mpsource.build_mediainfo(DETAIL, media_id="1", info_factory=_FakeInfo, source="themoviedb")
    assert mp.mpsource.image_map_from_info(other) is None
    url = mp.mpsource.plugin_image_url("https://mp.example.test", "AVHelperSelfUse", "https://img.example/a.jpg",
                                       preferred=lambda raw: "https://img.example/b.jpg")
    assert url == ("https://mp.example.test/api/v1/plugin/AVHelperSelfUse/img?url="
                   + quote("https://img.example/b.jpg", safe=""))


def test_get_module_and_media_source_declaration(mp):
    """get_module 注册的钩子必须指向类里真实存在的方法；get_media_source 注册 javdb。"""
    source = (PLUGIN_ROOT / "__init__.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == "AVHelperSelfUse")
    methods = {node.name for node in cls.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def returned(node: ast.FunctionDef) -> ast.AST:
        return next(item.value for item in ast.walk(node)
                    if isinstance(item, ast.Return) and item.value is not None)

    get_module = next(node for node in cls.body
                      if isinstance(node, ast.FunctionDef) and node.name == "get_module")
    mapping = returned(get_module)
    assert isinstance(mapping, ast.Dict)
    registered = {}
    for key, value in zip(mapping.keys, mapping.values):
        assert isinstance(key, ast.Constant) and isinstance(key.value, str)
        assert isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name)
        assert value.value.id == "self"
        assert value.attr in methods, f"get_module 引用了未定义的方法 {value.attr}"
        registered[key.value] = value.attr
    assert registered == {
        "recognize_media": "_recognize_sync",
        "async_recognize_media": "_recognize_media",
        "search_medias": "_search_medias_sync",
        "async_search_medias": "_search_medias",
        "metadata_nfo": "_metadata_nfo",
        "metadata_img": "_metadata_img",
    }

    get_media_source = next(node for node in cls.body
                            if isinstance(node, ast.FunctionDef) and node.name == "get_media_source")
    declared = returned(get_media_source)
    assert isinstance(declared, ast.List) and len(declared.elts) == 1
    entry = declared.elts[0]
    assert isinstance(entry, ast.Dict)
    fields = {key.value: value for key, value in zip(entry.keys, entry.values)
              if isinstance(key, ast.Constant)}
    assert mp.mpsource.SOURCE_ID == "javdb"
    assert ast.unparse(fields["media_source"]) == "mpsource.SOURCE_ID"
    assert [item.value for item in fields["media_types"].elts] == ["电影"]