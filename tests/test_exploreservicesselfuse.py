"""探索服务聚合离线回归。宿主、存储和外部 HTTP 都在测试内替换。"""
from __future__ import annotations

import asyncio
import enum
import importlib.util
import sys
import threading
from itertools import permutations
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins.v3" / "exploreservicesselfuse"


class DTO(SimpleNamespace):
    @classmethod
    def __class_getitem__(cls, _):
        return cls


class MediaSource(str):
    TMDB = "themoviedb"
    Bangumi = "bangumi"


class MediaType(enum.StrEnum):
    MOVIE = "电影"
    TV = "电视剧"


class Owner:
    def __init__(self):
        self.data = {}
        self.writes = 0

    def get_data(self, key):
        return self.data.get(key)

    def save_data(self, key, value):
        self.data[key] = value
        self.writes += 1

    async def async_get_data(self, key):
        return self.get_data(key)


def response(data):
    return SimpleNamespace(ok=True, status_code=200, json=lambda: data, raise_for_status=lambda: None)


@pytest.fixture(scope="module")
def plugin():
    # 构造独立包名，避免污染同一 pytest 进程里的其他 MoviePilot 插件。
    with pytest.MonkeyPatch.context() as patch:
        def module(name, **attrs):
            obj = ModuleType(name)
            vars(obj).update(attrs)
            patch.setitem(sys.modules, name, obj)
            return obj

        module("app")
        module("app.sdk")
        module("app.schemas", DiscoverMediaSource=DTO, DiscoverSourceEventData=DTO, MediaInfo=DTO, Response=DTO)
        module("app.schemas.types", MediaSource=MediaSource, MediaType=MediaType,
               ChainEventType=DTO(DiscoverSource=1))
        module("app.sdk.logging", logger=Mock())
        module("app.sdk.plugin", _PluginBase=object)
        module("app.sdk.network", RequestUtils=Mock())
        module("app.sdk.config", settings=DTO(SECURITY_IMAGE_DOMAINS=[], PROXY=None))
        module("app.sdk.cache", cached=lambda **kw: lambda f: f)
        module("app.sdk.media", MediaInfo=DTO, MetaInfo=DTO)
        module("app.sdk.events", Event=DTO, eventmanager=DTO(register=lambda event: lambda f: f))
        module("app.chain")
        module("app.chain.media", MediaChain=Mock())
        spec = importlib.util.spec_from_file_location("_explore_test", PLUGIN / "__init__.py")
        pkg = importlib.util.module_from_spec(spec)
        patch.setitem(sys.modules, spec.name, pkg)
        try:
            spec.loader.exec_module(pkg)
            yield pkg
        finally:
            for name in list(sys.modules):
                if name.startswith(spec.name + "."):
                    sys.modules.pop(name)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("测试不允许请求真实网络")

    monkeypatch.setattr(requests.Session, "request", unexpected_request)


def row(source, media_id, title="雨后", kind="电影", year=2024, **fields):
    return dict(media_source=source, media_id=str(media_id), title=title, type=kind, year=year, **fields)


def test_type_scopes_include_transitive_groups(plugin):
    groups = plugin.group_search_results([
        row("themoviedb", 12), row("other", 1, kind=""), row("themoviedb", 12, kind="tv"),
        row("imdb", "tt12", "Rain", kind="电视剧", tmdb_id=12),
    ])
    assert len(groups) == len({g["key"] for g in groups}) == 2
    assert {g["type"] for g in groups} == {"电影", "电视剧"}
    assert [s["media_source"] for s in groups[1]["sources"]] == ["themoviedb", "imdb"]


def test_shared_imdb_id_never_merges_conflicting_tmdb_ids(plugin):
    records = [
        row("themoviedb", 101, "第一部影片", imdb_id="tt101"),
        row("themoviedb", 202, "另一部影片", imdb_id="tt101"),
        row("imdb", "tt101", "Shared Index"),
    ]
    for order in permutations(records):
        groups = plugin.group_search_results(order)
        tmdb_ids_by_group = [
            [source["media_id"] for source in group["sources"] if source["media_source"] == "themoviedb"]
            for group in groups
        ]
        assert sorted(tmdb_ids_by_group) == [["101"], ["202"]]


def test_strong_id_keeps_untyped_record_but_never_bridges_movie_and_tv(plugin):
    grouped = plugin.group_search_results([
        row("imdb", "tt12", kind=""), row("imdb", "tt12", kind="电影"),
    ])
    assert len(grouped) == 1 and grouped[0]["type"] == "电影"

    grouped = plugin.group_search_results([
        row("imdb", "tt12", kind=""), row("themoviedb", 12, kind="电影", imdb_id="tt12"),
    ])
    assert len(grouped) == 1 and {s["media_source"] for s in grouped[0]["sources"]} == {"imdb", "themoviedb"}

    grouped = plugin.group_search_results([
        row("themoviedb", 12, kind=""), row("themoviedb", 12, kind="电影"),
        row("themoviedb", 12, kind="电视剧"),
    ])
    assert len(grouped) == 2
    assert sorted(group["type"] for group in grouped) == ["电影", "电视剧"]

    # 无类型条目同时携带冲突编号时，只能保留其中一侧，不能把电影和剧集连成同一张卡。
    grouped = plugin.group_search_results([
        row("themoviedb", 12, title="电影", kind="电影", imdb_id="tt12"),
        row("themoviedb", 12, title="剧集", kind="电视剧"),
        row("imdb", "tt12", title="电影", kind=""),
    ])
    assert len(grouped) == 2
    by_type = {group["type"]: group for group in grouped}
    assert set(by_type) == {"电影", "电视剧"}
    assert len(by_type["电影"]["sources"]) == 2 and len(by_type["电视剧"]["sources"]) == 1

    grouped = plugin.group_search_results([
        row("themoviedb", 12, title="电影", kind="电影", imdb_id="tt12"),
        row("themoviedb", 12, title="剧集", kind="电视剧"),
        row("imdb", "tt12", title="电影", kind=""),
        row("themoviedb", 12, title="电影", kind="电影", imdb_id="tt12"),
    ])
    assert len(grouped) == 2


@pytest.mark.parametrize("suffixes", [("1", "2"), ("上篇", "下篇"), ("（上）", "（下）"), ("", "2"), ("第一部", "第二部")])
def test_sequels_do_not_merge_even_at_high_similarity(plugin, suffixes):
    title = "星际探险队：银河深处的秘密与不可思议的旅途"
    groups = plugin.group_search_results([row("douban", 1, title + suffixes[0]), row("bilibili", 2, title + suffixes[1])])
    assert len(groups) == 2


@pytest.mark.parametrize("suffixes", [(" 1", " 2"), ("上篇", "下篇")])
def test_shared_alias_never_bridges_conflicting_installments(plugin, suffixes):
    title = "星际探险队"
    records = [
        row("cctv", 101, title + suffixes[0], original_title=title),
        row("bilibili", 202, title),
        row("iqiyi", 303, title + suffixes[1], original_title=title),
    ]
    for order in permutations(records):
        groups = plugin.group_search_results(order)
        assert len(groups) == 2
        for group in groups:
            source_ids = {source["media_id"] for source in group["sources"]}
            assert not {"101", "303"}.issubset(source_ids)


def test_shared_alias_considers_markers_from_strong_id_groups(plugin):
    groups = plugin.group_search_results([
        row("themoviedb", 101, "星际探险队 1"),
        row("bilibili", 202, "Space Adventurers", tmdb_id=101),
        row("iqiyi", 303, "星际探险队 2", original_title="Space Adventurers"),
    ])
    assert sorted(len(group["sources"]) for group in groups) == [1, 2]
    assert {source["media_id"] for source in groups[0]["sources"]} == {"101", "202"}


def test_cross_language_and_timestamp(plugin):
    year = plugin.search_adapters._normalize_year
    assert [year(v) for v in (1649952000, 1649952000000, 946684800000, "2014-12-26")] == ["2022", "2022", "2000", "2014"]
    groups = plugin.group_search_results([
        row("themoviedb", 34, "万圣节的新娘", year=2022, original_title="The Bride of Halloween"),
        row("bilibili", 35, "The Bride of Halloween", year=year(1649952000)),
    ])
    assert len(groups) == 1 and len(groups[0]["sources"]) == 2


def test_conflicting_ids_bypass_fuzzy_comparison(plugin, monkeypatch):
    matcher = Mock(side_effect=AssertionError("不同 TMDB ID 不应计算相似度"))
    monkeypatch.setattr(plugin.search, "SequenceMatcher", matcher)
    records = [row("themoviedb", i + 1, "同年同类型影片" + chr(0x4e00 + i)) for i in range(100)]
    assert len(plugin.group_search_results(records)) == 100
    matcher.assert_not_called()


def test_music_identity_and_metadata(plugin):
    def album(number, artist, entity="album"):
        return row("musicbrainz", number, kind="音乐", music_type=entity, artist=artist, total_tracks=10)

    groups = plugin.group_search_results([album(1, "甲"), album(2, "乙"), album(1, "甲", "recording"), album(1, "甲")])
    assert len(groups) == len({g["key"] for g in groups}) == 3
    assert groups[0]["is_music"] and groups[0]["music_type"] == "album" and groups[0]["total_tracks"] == 10
    media = groups[0]["sources"][0]["media"]
    assert (media["artist"], media["music_type"], media["total_tracks"]) == ("甲", "album", 10)


def test_music_cover_and_metadata_from_the_same_entity(plugin):
    record = row("musicbrainz", "album-a", kind="音乐", music_type="album")
    cover = "/covers/album-a.jpg"
    group, = plugin.group_search_results([
        dict(record, cover_url=cover), dict(record, artist="甲", total_tracks=8),
    ])
    source, = group["sources"]
    assert group["poster_path"] == source["poster_path"] == cover
    assert source["media"]["cover_url"] == cover
    assert (source["media"]["artist"], source["media"]["total_tracks"]) == ("甲", 8)


def test_search_adapters_do_not_turn_explicit_failure_into_empty(plugin, monkeypatch):
    adapters = plugin.search_adapters
    method = Mock()
    monkeypatch.setattr(adapters.requests, "get", method)
    monkeypatch.setattr(adapters.requests, "post", method)
    cases = [
        (adapters.search_iqiyi, {"code": -1, "data": {"templates": []}}),
        (adapters.search_cctv, {"code": -1, "list": []}),
        (adapters.search_cctv, {"code": 200, "list": [None]}),
        (adapters.search_tencentvideo, {"ret": 0, "code": 500, "data": {"areaBoxList": []}}),
        (adapters.search_tencentvideo, {"ret": 0, "data": {}}),
        (adapters.search_tencentvideo, {"ret": 0, "data": {"areaBoxList": [{}]}}),
        (adapters.search_tencentvideo, {"ret": 0, "data": {"normalList": {"itemList": [None]}}}),
        (adapters.search_mangguo, {"code": -1, "data": {"contents": []}}),
        (adapters.search_migu, {"code": -1, "body": {"contentInfoList": []}}),
        (adapters.search_iqiyi, {"success": False, "code": 0, "data": {"templates": []}}),
        (adapters.search_cctv, {"success": False, "code": 200, "list": []}),
        (adapters.search_mangguo, {"code": 200, "data": {}}),
        (adapters.search_migu, {"code": 0, "body": {}}),
    ]
    for adapter, payload in cases:
        method.return_value = response(payload)
        with pytest.raises((ValueError, KeyError, TypeError)):
            adapter("示例")

    valid = [
        (adapters.search_iqiyi, {"code": "A00000", "data": {"templates": []}}),
        (adapters.search_iqiyi, {"code": 0, "data": {"templates": []}}),
        (adapters.search_cctv, {"code": 200, "list": []}),
        (adapters.search_tencentvideo, {"ret": 0, "code": 200, "data": {"normalList": {"itemList": []}}}),
        (adapters.search_tencentvideo, {"ret": 0, "data": {"areaBoxList": [{"boxId": "MainNeed", "itemList": []}]}}),
        (adapters.search_mangguo, {"code": 200, "data": {"contents": []}}),
        (adapters.search_migu, {"code": "000000", "body": {"contentInfoList": []}}),
    ]
    for adapter, payload in valid:
        method.return_value = response(payload)
        assert adapter("示例") == []


def test_tencent_search_keeps_valid_rows_in_both_result_paths(plugin, monkeypatch):
    item = {"doc": {"id": "test-123"}, "videoInfo": {"title": "示例", "typeName": "电影", "year": "2024"}}
    main = {"areaBoxList": [{"boxId": "MainNeed", "itemList": [None, item]}]}
    normal = {"areaBoxList": [{"boxId": "MainNeed", "itemList": []}], "normalList": {"itemList": [item]}}
    incomplete_main = {**normal, "areaBoxList": [{"boxId": "MainNeed"}]}
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    for data in (main, normal, incomplete_main):
        post.return_value = response({"ret": 0, "code": 200, "data": data})
        result, = plugin.search_adapters.search_tencentvideo("示例")
        assert result["media_id"] == "test-123"


def test_read_json_response_success_codes_and_malformed_payload(plugin):
    base = plugin.modules.base
    for payload in ({"code": 0, "data": []}, {"code": "0", "data": []}, {"code": 200, "data": []},
                    {"code": "000000", "data": []}, {"code": None, "data": []}, {"data": []}):
        assert base.read_json_response(response(payload)) == payload
    assert base.read_json_response(response([])) == []
    for payload in ({"code": -1, "data": []}, {"code": "ERR", "data": []},
                    {"code": 500, "data": []}, {"success": False, "code": 0, "data": []}):
        with pytest.raises(ValueError):
            base.read_json_response(response(payload))
    for failed in (None, SimpleNamespace(ok=False, status_code=502)):
        with pytest.raises(ConnectionError):
            base.read_json_response(failed)


def test_source_discover_distinguishes_empty_from_error_list(plugin, monkeypatch):
    cases = [
        ("bilibili", "BilibiliDiscover", lambda s: s.bilibili_discover(mtype="tv"),
         {"code": 0, "data": {"list": []}},
         [{"code": -1, "data": {"list": []}}, {"code": 0, "data": {}}]),
        ("mangguo", "MangGuoDiscover", lambda s: s.mangguo_discover(mtype="电视剧"),
         {"code": 200, "data": {"hitDocs": []}},
         [{"code": 500, "data": {"hitDocs": []}}, {"code": 200, "data": {"hitDocs": {}}}]),
        ("migu", "MiGuDiscover", lambda s: s.migu_discover(mtype="电视剧"),
         {"code": 0, "body": {"data": []}},
         [{"code": -1, "body": {"data": []}}, {"code": 0, "body": {}}]),
        ("cctv", "CCTVDiscover", lambda s: s.cctv_discover(fc="电影"),
         {"code": 200, "data": {"list": []}},
         [{"code": 500, "data": {"list": []}}, {"code": 0, "data": {}}]),
        ("bangumidaily", "BangumiDailyDiscover", lambda s: s.bangumidaily_discover(),
         [],
         [{"code": 500}, {"code": 0}]),
    ]
    for module_name, class_name, call, valid, failures in cases:
        module = getattr(plugin.modules, module_name)
        http = Mock()
        monkeypatch.setattr(module, "RequestUtils", lambda *a, **k: DTO(get_res=http))
        source = getattr(module, class_name)(Owner(), module_name)
        http.return_value = response(valid)
        ok = call(source)
        assert ok.success and ok.data == [], module_name
        for payload in failures:
            http.return_value = response(payload)
            failed = call(source)
            assert not failed.success, module_name

    tx = plugin.modules.tencentvideo
    post = Mock()
    monkeypatch.setattr(tx.requests, "post", post)
    post.return_value = response({"ret": 0, "code": 0, "data": {"module_list_datas": []}})
    assert tx._request_page("100113") == {"module_list_datas": []}
    for payload in ({"ret": 1, "data": []}, {"ret": 0, "code": 500, "data": {"module_list_datas": []}},
                    {"ret": 0, "data": {}}, []):
        post.return_value = response(payload)
        with pytest.raises(ValueError):
            tx._request_page("100113")


def test_bilibili_distinguishes_explicit_failure_from_a_successful_category(plugin, monkeypatch):
    session = MagicMock()
    monkeypatch.setattr(requests, "Session", lambda: session)
    get = session.__enter__.return_value.get
    failure = response({"code": 0, "success": False, "data": {"result": []}})
    success = response({"code": 0, "data": {"result": [{"media_id": 7, "title": "示例"}]}})
    get.side_effect = [response({}), failure, failure, response({}), failure, success]
    with pytest.raises(ValueError, match="哔哩哔哩搜索失败"):
        plugin.search_adapters.search_bilibili("示例")
    result, = plugin.search_adapters.search_bilibili("示例")
    assert result["media_id"] == "7"


def test_bilibili_uses_media_id_through_detail(plugin, monkeypatch):
    session = MagicMock()
    monkeypatch.setattr(requests, "Session", lambda: session)
    get = session.__enter__.return_value.get
    rows = [dict(season_id=230, media_id=70001, title="示例"), dict(season_id=231, title="只有季编号")]
    get.side_effect = [response({}), response(dict(code=0, data=dict(result=rows))), requests.Timeout()]
    results = plugin.search_adapters.search_bilibili("示例")
    assert [r["media_id"] for r in results] == ["70001"]
    assert sum(call.kwargs["timeout"] for call in get.call_args_list) < 10
    bi = plugin.modules.bilibili
    http = Mock(return_value=response({"result": {"media": {"title": "示例"}}}))
    monkeypatch.setattr(bi, "RequestUtils", lambda **kw: DTO(get_res=http))
    bi.BilibiliDiscover._fetch_bilibili_media(results[0]["media_id"])
    assert http.call_args.kwargs["params"] == {"media_id": "70001"}


@pytest.fixture
def search_api(plugin, monkeypatch):
    chain = DTO(async_search=AsyncMock(return_value=(None, [])), async_convert_media_identity=AsyncMock())
    monkeypatch.setattr(sys.modules["app.chain.media"], "MediaChain", lambda: chain)
    api = plugin.ExploreServicesSelfUse()
    api._iter_enabled = lambda: [DTO(module_key="bilibili")]
    return api, chain


def test_partial_search_does_not_wait_for_blocked_source(plugin, search_api, monkeypatch):
    api, chain = search_api
    chain.async_search.return_value = None, [row("themoviedb", 1)]
    gate = threading.Event()
    started = threading.Event()

    def slow(keyword):
        started.set()
        gate.wait(2)
        return [row("bilibili", 2)]

    monkeypatch.setitem(plugin.EXPLORE_SEARCH_ADAPTERS, "bilibili", slow)
    monkeypatch.setattr(plugin, "SOURCE_TIMEOUT", 0.1)

    async def run():
        try:
            result = await asyncio.wait_for(api.unified_search("雨后"), timeout=1)
            assert started.is_set() and not gate.is_set()
            assert result.success and result.data.total == 1
            assert result.data.unavailable_sources == ["哔哩哔哩"]
        finally:
            gate.set()  # 允许同步请求的工作线程退出，避免影响事件循环关闭。

    asyncio.run(run())


def test_failure_is_not_an_empty_search(plugin, search_api, monkeypatch):
    api, chain = search_api
    chain.async_search.side_effect = RuntimeError("sensitive-body")
    session = MagicMock()
    monkeypatch.setattr(requests, "Session", lambda: session)
    get = session.__enter__.return_value.get
    get.return_value = response(dict(code=-1))
    result = asyncio.run(api.unified_search("标题"))
    assert not result.success and "sensitive-body" not in result.message
    assert "sensitive-body" not in str(plugin.logger.mock_calls)
    get.return_value = response(dict(code=0, data=dict(result=[])))
    chain.async_search.side_effect = None
    result = asyncio.run(api.unified_search("不存在的电影"))
    assert result.success and result.data.total == 0 and not result.data.unavailable_sources


def test_search_reports_malformed_adapter_responses_as_unavailable(search_api, monkeypatch):
    api, chain = search_api
    api._iter_enabled = lambda: [DTO(module_key="tencentvideo"), DTO(module_key="cctv")]
    get = Mock(return_value=response({"code": 200, "list": [None]}))
    post = Mock(return_value=response({"ret": 0, "code": 500, "data": {}}))
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)

    chain.async_search.return_value = None, [row("themoviedb", 1, "示例")]
    result = asyncio.run(api.unified_search("示例"))
    assert result.success and result.data.total == 1
    assert set(result.data.unavailable_sources) == {"腾讯视频", "CCTV"}

    chain.async_search.side_effect = RuntimeError
    assert not asyncio.run(api.unified_search("示例")).success

    chain.async_search.side_effect = None
    chain.async_search.return_value = None, []
    get.return_value = response({"code": 200, "list": []})
    post.return_value = response({"ret": 0, "data": {"normalList": {"itemList": []}}})
    result = asyncio.run(api.unified_search("示例"))
    assert result.success and result.data.total == 0 and not result.data.unavailable_sources

    get.return_value = response({"code": 200, "list": [None, {"id": "123", "title": "示例"}]})
    result = asyncio.run(api.unified_search("示例"))
    assert result.success and result.data.total == 1 and not result.data.unavailable_sources


def test_identity_conversion_deduplicates_per_kind(plugin, search_api):
    api, chain = search_api
    records = [row("tvdb", 9), row("tvdb", 9, kind="movie"), row("tvdb", 9, kind="tv")]
    chain.async_convert_media_identity.side_effect = lambda *args, mtype: {"id": 7 if mtype == MediaType.TV else 8}
    asyncio.run(api._enrich_cross_source_records(records))
    assert chain.async_convert_media_identity.await_count == 2
    assert [r["tmdb_id"] for r in records] == [8, 8, 7]


def test_slow_conversion_shares_search_deadline(plugin, search_api, monkeypatch):
    api, chain = search_api
    api._iter_enabled = lambda: []
    chain.async_search.return_value = None, [row("imdb", "tt123")]

    async def slow(*args, **kw):
        await asyncio.sleep(4)

    chain.async_convert_media_identity.side_effect = slow
    monkeypatch.setattr(plugin, "SEARCH_TIMEOUT", 0.05)
    result = asyncio.run(asyncio.wait_for(api.unified_search("雨后"), timeout=1))
    assert result.success and result.data.total == 1
    chain.async_convert_media_identity.assert_awaited_once()


RISK_PAGE = {"code": 0, "data": [], "extData": {"dataExtRisk": {"risk_level": 2}}}


@pytest.fixture
def iqiyi(plugin, monkeypatch):
    module = plugin.modules.iqiyi
    source = module.IqiyiDiscover(Owner(), "iqiyi")
    http = Mock()
    monkeypatch.setattr(module, "RequestUtils", lambda **kw: DTO(get_res=http))
    monkeypatch.setattr(source, "_schedule_cookie_refresh", Mock())
    return source, http


def test_iqiyi_empty_page_is_terminal(iqiyi):
    source, http = iqiyi
    http.return_value = response({"code": 0, "data": []})
    result = source.iqiyi_discover(page=10)
    assert result.success and result.data == [] and http.call_count == 1
    source._schedule_cookie_refresh.assert_not_called()


def test_iqiyi_risk_fallback_preserves_page_and_sort(iqiyi):
    source, http = iqiyi
    item = {"channelId": 2, "name": "示例", "albumId": 332, "period": "2018-01-01"}
    http.side_effect = [response(RISK_PAGE), response({"code": "A00000", "data": {"list": [item]}})]
    result = source.iqiyi_discover(page=3, mode="mode=24")
    assert result.success and result.data[0].media_id == "332"
    assert http.call_args.kwargs["params"]["mode"] == "24"
    assert http.call_args.kwargs["params"]["page_id"] == "3"
    source._schedule_cookie_refresh.assert_called_once()


@pytest.mark.parametrize("filters", [{"area": "area_key=cn"}, {"year": "2024"}, {"pay": "is_purchase=0"}])
def test_iqiyi_never_silently_drops_filters(iqiyi, filters):
    source, http = iqiyi
    http.return_value = response(RISK_PAGE)
    result = source.iqiyi_discover(page=2, **filters)
    assert not result.success and "筛选" in result.message and http.call_count == 1


@pytest.mark.parametrize("legacy,success", [
    ({"code": "A00000", "data": {"list": []}}, True),
    ({"code": "A00000", "data": {}}, False),
    ({"code": "A00000", "data": {"list": [{}]}}, False),
    ({"code": "error", "data": {"list": []}}, False),
    (None, False),
])
def test_iqiyi_fallback_empty_vs_failure(iqiyi, legacy, success):
    source, http = iqiyi
    http.side_effect = [requests.Timeout("private"), response(legacy) if legacy else None]
    result = source.iqiyi_discover()
    assert result.success is success
    source._schedule_cookie_refresh.assert_not_called()


def test_cookie_backoff_and_preservation(plugin, monkeypatch):
    module = plugin.modules.iqiyi
    source = module.IqiyiDiscover(Owner(), "iqiyi")
    clock = Mock(return_value=1000.0)
    monkeypatch.setattr(module, "time", DTO(monotonic=clock))
    fetch = Mock(return_value=[])
    monkeypatch.setattr(source, "_fetch_browser_cookies", fetch)
    source._cookie = "previous"
    for delay in (60, 120, 240, 480, 960, 1920, 3600, 3600):
        assert not source._auto_refresh_cookie()
        assert source._cookie == "previous" and source._cookie_next_refresh == clock() + delay
        source._schedule_cookie_refresh()
        assert source._cookie_task is None
        clock.return_value += delay
    fetch.return_value = [{"name": "QC005", "value": "sample"}]
    assert source._auto_refresh_cookie() and source._cookie_next_refresh == clock() + 300
    assert not source._auto_refresh_cookie() and fetch.call_count == 9


def test_cookie_refresh_cannot_overlap_or_write_after_stop(plugin, monkeypatch):
    owner = Owner()
    source = plugin.modules.iqiyi.IqiyiDiscover(owner, "iqiyi")
    gate = threading.Event()
    started = threading.Event()

    def fetch():
        started.set()
        gate.wait(2)
        return [{"name": "__dfp", "value": "sample"}]

    monkeypatch.setattr(source, "_fetch_browser_cookies", fetch)
    source._schedule_cookie_refresh()
    worker = source._cookie_task
    try:
        assert started.wait(1)
        source._schedule_cookie_refresh()
        assert source._cookie_task is worker and not source._auto_refresh_cookie()
        source.stop_service()
    finally:
        gate.set()
        worker.join(1)
    assert not worker.is_alive() and owner.writes == 0


@pytest.mark.parametrize("name,cache_key", [("tencentvideo", "_FILTER_UI"), ("mangguo", "_FILTER_UI"), ("iqiyi", "_UI_CACHE")])
def test_dynamic_filters_retry_after_failure(plugin, monkeypatch, name, cache_key):
    base = plugin.modules.base
    module = getattr(plugin.modules, name)
    clock = Mock(return_value=1000.0)
    monkeypatch.setattr(base, "time", DTO(monotonic=clock))
    monkeypatch.setattr(module, cache_key, base.FilterUICache(name))
    builder = Mock(side_effect=[[], [{"component": "VChip"}]])
    monkeypatch.setattr(module, "init_base_ui", builder)
    assert module.ensure_base_ui(timeout=1) == []
    assert module.ensure_base_ui(timeout=1) == [] and builder.call_count == 1
    clock.return_value += 61
    assert module.ensure_base_ui(timeout=1) == [{"component": "VChip"}]
    assert module.ensure_base_ui() and builder.call_count == 2


def test_tencent_page_key_scoped_and_refreshed(plugin, monkeypatch):
    tx = plugin.modules.tencentvideo
    source = tx.TencentVideoDiscover(Owner(), "tencentvideo")
    request = source._TencentVideoDiscover__request
    key = "_ds_cli_first_page"
    calls = []

    def fetch(channel, filters, context=None):
        calls.append(context)
        if context and key not in context:
            raise ValueError("expired")
        return {"next_page_context": {key: "1"}, "module_list_datas": []}

    monkeypatch.setattr(tx, "_request_page", fetch)
    for page in range(1, 11):
        request(page, "tv", area="a")
    assert calls == [None] + [{key: str(n)} for n in range(1, 10)]
    request(2, "tv", area="b")
    assert calls[-2:] == [None, {key: "1"}]
    old_key, key = key, "_ds_cli_new_page"
    request(11, "tv", area="a")
    assert calls[-3:] == [{old_key: "10"}, None, {key: "10"}]


def test_identity_cache_limits_and_concurrent_updates(plugin):
    owner = Owner()
    source = plugin.modules.base.SourceModule(owner, "demo")
    key = "media_identity"
    initial = {str(i): {"title": str(i)} for i in range(2000)}
    source.merge_identities(key, initial)
    source.merge_identities(key, initial)
    assert owner.writes == 1

    async def update():
        await asyncio.gather(*(asyncio.to_thread(source.merge_identities, key, {str(i): {"title": str(i)}})
                               for i in range(2000, 2040)))

    asyncio.run(update())
    assert set(owner.data["demo:media_identity"]) == {str(i) for i in range(40, 2040)}


def test_iqiyi_async_recognition_reuses_identity(plugin, monkeypatch):
    owner = Owner()
    source = plugin.modules.iqiyi.IqiyiDiscover(owner, "iqiyi")
    items = [dict(display_name="样例", album_id="123", date={"year": 2023})]
    source._save_media_identities(items)
    source._save_media_identities(items)
    assert owner.writes == 1
    owner.chain = DTO(async_run_module=AsyncMock(return_value=DTO(title="样例")))
    monkeypatch.setattr(source, "get_data", Mock(side_effect=AssertionError("不应同步读取")))
    result = asyncio.run(source.async_recognize_media(media_source="iqiyi", media_id="123"))
    assert result.media_id == "123" and owner.writes == 1


def test_warning_is_bounded_and_redacted(plugin, monkeypatch):
    module = plugin.modules.base
    logger = Mock()
    monkeypatch.setattr(module, "logger", logger)
    monkeypatch.setattr(module, "_WARN_UNTIL", {})
    for _ in range(10):
        module.warn_limited("demo", "上游失败", RuntimeError("sensitive" * 8192))
    logger.warning.assert_called_once()
    assert "sensitive" not in str(logger.mock_calls) and len(str(logger.mock_calls)) < 150
    for n in range(200):
        module.warn_limited(str(n), "上游失败")
    assert len(module._WARN_UNTIL) <= 128
