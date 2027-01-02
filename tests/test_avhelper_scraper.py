"""阶段 1：AVHelper 刮削核心离线单测（全部使用合成 fixture / 进程内假传输，不访问网络）。"""
from __future__ import annotations

import errno
import importlib
import json
import os
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins.v3" / "avhelperselfuse"


@pytest.fixture(scope="session")
def avh():
    pkg_name = "avhelper_scraper_under_test"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(PLUGIN_ROOT)]
        sys.modules[pkg_name] = pkg
    modules = {}
    for name in (
        "store", "scraper.numbers", "scraper.config", "scraper.models", "scraper.http",
        "scraper.sources", "scraper.repository", "scraper.aggregator", "scraper.service",
        "scraper.writer", "scraper.organize_config", "scraper.planner", "scraper.detect",
        "scraper.organizer",
    ):
        modules[name.split(".")[-1]] = importlib.import_module(f"{pkg_name}.{name}")
    modules["Store"] = modules["store"].Store
    return SimpleNamespace(**modules)


@pytest.fixture()
def store(avh, tmp_path):
    db = tmp_path / "avhelper.db"
    s = avh.Store(db_path=db)
    s.init()
    yield s
    s.close()


# ---------------------------------------------------------------- fixtures


R18_LOOKUP = {
    "content_id": "ssis00001",
    "dvd_id": "SSIS-001",
    "title_ja": "日本語タイトル",
    "title_en": "English Title",
    "release_date": "2021-02-19",
    "runtime_minutes": 147,
    "maker": {"name": "S1 NO.1 STYLE"},
    "label": {"name": "S1 NO.1 STYLE"},
    "categories": [{"name": "Drama"}],
}
R18_COMBINED = {
    "content_id": "ssis00001",
    "dvd_id": "SSIS-001",
    "title_ja": "日本語タイトル",
    "title_en": "English Title",
    "actresses": [
        {"name_kanji": "葵つかさ", "name_romaji": "Tsukasa Aoi"},
        {"name_romaji": "Sayaka Otoshiro"},
    ],
    "categories": [{"name_ja": "ドラマ", "name_en": "Drama"}, {"name_ja": "美少女", "name_en": "Beautiful Girl"}],
    "maker_name_ja": "エスワン ナンバーワンスタイル",
    "maker_name_en": "S1 NO.1 STYLE",
    "label_name_ja": "S1 NO.1 STYLE",
    "directors": [{"name_kanji": "苺原", "name_romaji": "Ichigohara"}],
    "series": {"series_name_ja": "テスト系列"},
    "release_date": "2021-02-19",
    "runtime_mins": 147,
    "jacket_full_url": "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001pl.jpg",
    "jacket_thumb_url": "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001ps.jpg",
    "gallery": [
        {"image_full": "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-1.jpg"},
        {"image_full": "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-2.jpg"},
    ],
    "sample_url": "https://cc3001.dmm.co.jp/litevideo/freepv/s/ssi/ssis00001/ssis00001_mhb_w.mp4",
}

JAVBUS_HTML = """
<html><head><title>SSIS-001 中文标题页</title></head><body>
<a class="bigImage" href="https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001pl.jpg">
  <img src="https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001ps.jpg">
</a>
<h3>中文标题：禁欲一个月</h3>
<div class="col-md-3 info">
  <p><span class="header">識別碼:</span>SSIS-001</p>
  <p><span class="header">發行日期:</span> 2021-02-19</p>
  <p><span class="header">長度:</span> 147分鐘</p>
  <p><span class="header">製作商:</span> S1</p>
  <p><span class="header">發行商:</span> S1 NO.1</p>
  <p><span class="header">系列:</span> 測試系列</p>
  <p><span class="header">導演:</span> 苺原</p>
</div>
<div class="star-name"><a href="/star/100">葵つかさ</a><a href="/star/101">乙白さやか</a></div>
<span class="genre"><a href="/genre/1">劇情</a><a href="/genre/2">美少女</a></span>
<a class="sample-box" href="https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-1.jpg"><img src="x"></a>
<a class="sample-box" href="https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-2.jpg"><img src="y"></a>
</body></html>
"""

DMM_HTML = """
<html><head><title>日本語タイトル - FANZA</title>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Movie","name":"日本語タイトル",
 "description":"作品简介","datePublished":"2021-02-19","duration":"PT2H27M",
 "actor":[{"@type":"Person","name":"葵つかさ"}],"director":{"@type":"Person","name":"苺原"},
 "productionCompany":{"@type":"Organization","name":"S1"},"brand":{"name":"S1 NO.1"},
 "genre":["ドラマ","美少女"],
 "image":"https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001pl.jpg",
 "video":{"contentUrl":"https://cc3001.dmm.co.jp/litevideo/freepv/s/ssi/ssis00001/ssis00001_mhb_w.mp4"}}
</script></head><body>
<h1>日本語タイトル</h1>
<img src="https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-1.jpg">
<img src="https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-2.jpg">
</body></html>
"""


def _bytes_transport(routes, calls=None):
    """按 URL 子串返回图片字节（或 HttpResult）的假传输。"""

    def fake(url, headers, timeout, proxy, max_bytes):
        from avhelper_scraper_under_test.scraper.http import HttpResult

        if calls is not None:
            calls.append({"url": url, "headers": dict(headers), "timeout": timeout, "proxy": proxy})
        value = None
        for needle, payload in routes.items():
            if needle in url:
                value = payload
                break
        if value is None:
            return HttpResult(status=404, url=url)
        if isinstance(value, HttpResult):
            return value
        if isinstance(value, tuple):
            status, content = value
            return HttpResult(status=status, content=content, url=url)
        return HttpResult(status=200, content=bytes(value), url=url, headers={"content-type": "image/jpeg"})

    return fake


def _jpeg_solid(width, height, color=(120, 140, 160)):
    from io import BytesIO
    from PIL import Image

    image = Image.new("RGB", (width, height), color)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def _transport(routes, calls=None):
    from urllib.parse import urlsplit

    def fake(url, headers, timeout, proxy, max_bytes):
        from avhelper_scraper_under_test.scraper.http import HttpResult

        if calls is not None:
            calls.append({"url": url, "headers": dict(headers), "timeout": timeout, "proxy": proxy})
        key = urlsplit(url).path
        value = None
        for needle, payload in routes.items():
            if needle in url:
                value = payload
                break
        if value is None:
            return HttpResult(status=404, url=url, error="")
        if isinstance(value, HttpResult):
            return value
        if isinstance(value, tuple):
            status, text = value
            return HttpResult(status=status, text=text, content=text.encode("utf-8"), url=url)
        text = value if isinstance(value, str) else __import__("json").dumps(value, ensure_ascii=False)
        return HttpResult(status=200, text=text, content=text.encode("utf-8"), url=url, headers={"content-type": "application/json; charset=utf-8"})

    return fake


class FakeLimiter:
    def __init__(self, cooling_seconds=0):
        self.cooling_seconds = cooling_seconds
        self.throttle_calls = 0
        self.wait_calls = []
        self.blocked = []

    def cooling(self, host):
        return self.cooling_seconds

    def throttle(self):
        self.throttle_calls += 1

    def wait_host(self, host, *, site="", interval=None):
        self.wait_calls.append((host, interval))
        return 0.0

    def note_blocked(self, host, *, hours=None, reason=""):
        self.blocked.append((host, reason))


class FakeAdapter:
    def __init__(self, source, result):
        self.source = source
        self.result = result
        self.calls = 0

    def fetch(self, parsed, client, *, max_stills=20):
        self.calls += 1
        result = self.result(parsed) if callable(self.result) else self.result
        return result


# ---------------------------------------------------------------- number tests


@pytest.mark.parametrize(
    "raw,display,key",
    [
        ("SSIS-001", "SSIS-001", "SSIS1"),
        ("ssis001", "SSIS-001", "SSIS1"),
        ("SSIS-001-C.mp4", "SSIS-001", "SSIS1"),
        ("[Thz.la]MIDV-946-UC_4K.mkv", "MIDV-946", "MIDV946"),
        ("hhd800.com@IPZZ-912.mp4", "IPZZ-912", "IPZZ912"),
        ("FC2-PPV-1234567", "FC2-PPV-1234567", "FC2PPV1234567"),
        ("T28-123", "T28-123", "T28123"),
        ("200GANA-1234", "200GANA-1234", "200GANA1234"),
        ("SSIS-001 女优名 1080p", "SSIS-001", "SSIS1"),
    ],
)
def test_parse_number_variants(avh, raw, display, key):
    parsed = avh.numbers.parse_number(raw)
    assert parsed.matched is True
    assert parsed.display_number == display
    assert parsed.key == key


def test_parse_number_tags_and_invalid(avh):
    zh = avh.numbers.parse_number("[site]SSIS-001-C.mp4")
    assert zh.version_tags.get("is_zh_sub") is True
    unc = avh.numbers.parse_number("MIDV-946-UC_4K.mkv")
    assert unc.version_tags.get("uncensored") is True
    assert unc.version_tags.get("resolution") == "4K"
    assert avh.numbers.parse_number("1080p").matched is False
    assert avh.numbers.parse_number("not a code").matched is False
    assert avh.numbers.parse_number("").matched is False
    assert avh.numbers.zh_sub_from_tags(["中文字幕"]) is True
    assert avh.numbers.zh_sub_from_tags(["Drama"]) is False


# ---------------------------------------------------------------- adapter parsing


def test_r18_source_parse_fixture(avh):
    routes = {
        "dvd_id=SSIS-001": R18_LOOKUP,
        "combined=ssis00001": R18_COMBINED,
    }
    calls = []
    client = avh.http.HttpClient(transport=_transport(routes, calls))
    outcome = avh.sources.R18Source().fetch(avh.numbers.parse_number("SSIS-001"), client, max_stills=1)
    assert outcome.status == "ok"
    rec = outcome.record
    assert rec["number"] == "SSIS-001"
    assert rec["title_ja"] == "日本語タイトル"
    assert rec["actors"] == ["葵つかさ", "Sayaka Otoshiro"]
    assert rec["studio"] == "エスワン ナンバーワンスタイル"
    assert rec["label"] == "S1 NO.1 STYLE"
    assert rec["series"] == "テスト系列"
    assert rec["director"] == "苺原"
    assert rec["release_date"] == "2021-02-19"
    assert rec["runtime_min"] == 147
    assert rec["tags"] == ["ドラマ", "美少女"]
    assert rec["cover"].endswith("ssis00001pl.jpg")
    assert rec["stills"] == [
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-1.jpg",
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-2.jpg",
    ]
    assert len(calls) == 2
    assert "combined=ssis00001" in calls[1]["url"]


def test_r18_not_found_and_error_distinct(avh):
    parsed = avh.numbers.parse_number("SSIS-001")
    nf = avh.http.HttpClient(transport=_transport({"dvd_id": (404, "not found")}))
    out = avh.sources.R18Source().fetch(parsed, nf)
    assert out.status == "not_found"
    bad = avh.http.HttpClient(transport=_transport({"dvd_id": (500, "server error")}))
    out2 = avh.sources.R18Source().fetch(parsed, bad)
    assert out2.status == "error"


def test_javbus_source_parse_fixture(avh):
    calls = []
    client = avh.http.HttpClient(transport=_transport({"javbus.com/SSIS-001": JAVBUS_HTML}, calls))
    outcome = avh.sources.JavBusSource().fetch(avh.numbers.parse_number("SSIS-001"), client)
    assert outcome.status == "ok"
    rec = outcome.record
    assert rec["number"] == "SSIS-001"
    assert rec["title"] == "中文标题：禁欲一个月"
    assert rec["title_zh"] == "中文标题：禁欲一个月"
    assert rec["release_date"] == "2021-02-19"
    assert rec["runtime_min"] == 147
    assert rec["studio"] == "S1"
    assert rec["label"] == "S1 NO.1"
    assert rec["series"] == "測試系列"
    assert rec["director"] == "苺原"
    assert rec["actors"] == ["葵つかさ", "乙白さやか"]
    assert rec["tags"] == ["劇情", "美少女"]
    assert rec["cover"].endswith("pl.jpg")
    assert len(rec["stills"]) == 2
    assert rec["source_url"] == "https://www.javbus.com/SSIS-001"


def test_javbus_challenge_is_blocked(avh):
    client = avh.http.HttpClient(transport=_transport({"javbus": (200, "<title>Just a moment...</title>")}))
    outcome = avh.sources.JavBusSource().fetch(avh.numbers.parse_number("SSIS-001"), client)
    assert outcome.status == "blocked"


def test_dmm_parse_fixture_and_unsupported(avh):
    parsed = avh.numbers.parse_number("SSIS-001")
    assert avh.sources.dmm_content_id(parsed) == "ssis00001"
    calls = []
    client = avh.http.HttpClient(transport=_transport({"cid=ssis00001": DMM_HTML}, calls))
    outcome = avh.sources.DmmSource().fetch(parsed, client)
    assert outcome.status == "ok"
    rec = outcome.record
    assert rec["title_ja"] == "日本語タイトル"
    assert rec["plot"] == "作品简介"
    assert rec["actors"] == ["葵つかさ"]
    assert rec["studio"] == "S1"
    assert rec["label"] == "S1 NO.1"
    assert rec["release_date"] == "2021-02-19"
    assert rec["runtime_min"] == 147
    assert rec["tags"] == ["ドラマ", "美少女"]
    assert rec["cover"].endswith("pl.jpg")
    assert len(rec["stills"]) == 2
    assert "Cookie" not in calls[0]["headers"]
    assert calls[0]["headers"].get("Accept-Language", "").startswith("ja-JP")

    fc2_client = avh.http.HttpClient(transport=_transport({}, []))
    skipped = avh.sources.DmmSource().fetch(avh.numbers.parse_number("FC2-PPV-1234567"), fc2_client)
    assert skipped.status == "skipped"
    assert skipped.error == "unsupported_number"


def test_javdb_adapter_reuses_existing_detail(avh):
    detail = {
        "number": "SSIS-001",
        "id": "abc123",
        "title": "中文标题",
        "origin_title": "日本語タイトル",
        "cover_url": "https://c0.jdbstatic.com/covers/ssis-001.jpg",
        "release_date": "2021-02-19",
        "duration": 147,
        "maker_name": "S1",
        "actors": [{"name": "葵つかさ"}],
        "tags": ["剧情", "美少女"],
        "preview_images": [{"large_url": "https://c0.jdbstatic.com/previews/1.jpg"}],
    }
    adapter = avh.sources.JavDbSource(lambda number: detail, lambda number: "")
    outcome = adapter.fetch(avh.numbers.parse_number("SSIS-001"))
    assert outcome.status == "ok"
    assert outcome.record["title"] == "中文标题"
    assert outcome.record["title_ja"] == "日本語タイトル"
    assert outcome.record["actors"] == ["葵つかさ"]
    assert outcome.record["studio"] == "S1"
    assert outcome.record["runtime_min"] == 147
    assert outcome.record["stills"] == ["https://c0.jdbstatic.com/previews/1.jpg"]


# ---------------------------------------------------------------- aggregator


def _ok(avh, source, number, **fields):
    parsed = avh.numbers.parse_number(number)
    return avh.models.FetchOutcome(
        source, "ok", latency_ms=12, http_status=200,
        record=avh.models.normalize_record(parsed, source, **fields),
    )


def test_aggregator_merge_cache_priority_and_settings_change(avh, store):
    repo = avh.repository.ScrapeRepository(store)
    r18 = FakeAdapter("r18", lambda p: _ok(
        avh, "r18", "SSIS-001", title_ja="日本語タイトル", actors=["葵つかさ"], tags=["ドラマ"],
        studio="S1", release_date="2021-02-19", runtime_min=147,
        cover="https://pics.dmm.co.jp/a/pl.jpg",
        stills=["https://pics.dmm.co.jp/a/1.jpg", "https://pics.dmm.co.jp/a/2.jpg"],
    ))
    bus = FakeAdapter("javbus", lambda p: _ok(
        avh, "javbus", "SSIS-001", title="中文标题", studio="S1-中文", label="S1 label",
        series="系列A", tags=["剧情", "ドラマ"], cover="https://pics.dmm.co.jp/b/pl.jpg",
        stills=["https://pics.dmm.co.jp/b/1.jpg"],
    ))
    clock = [1_800_000_000.0]
    agg = avh.aggregator.MetadataAggregator(repo, {"r18": r18, "javbus": bus}, now=lambda: clock[0])
    settings = avh.config.normalize_settings({"sources": ["r18", "javbus"], "max_stills": 1})
    result = agg.scrape("ssis-001", settings)
    assert result["success"] is True and result["cached"] is False and result["partial"] is False
    meta = result["meta"]
    assert meta["number"] == "SSIS-001" and meta["key"] == "SSIS1"
    assert meta["title"] == "日本語タイトル"
    assert meta["title_zh"] == "中文标题"
    assert meta["label"] == "S1 label" and meta["series"] == "系列A"
    assert meta["actors"] == ["葵つかさ"]
    assert meta["tags"] == ["ドラマ", "剧情"]
    assert len(meta["stills"]) == 1 and meta["stills"][0].endswith("/a/1.jpg")
    assert result["field_sources"]["title"] == "r18"
    assert result["field_sources"]["title_zh"] == "javbus"
    assert result["field_sources"]["studio"] == "r18"
    assert result["field_sources"]["tags"] == "r18+javbus"
    assert r18.calls == 1 and bus.calls == 1

    # 聚合缓存命中：不再调用适配器
    again = agg.scrape("SSIS-001", settings)
    assert again["cached"] is True and again["stale"] is False and again["meta"]["title"] == "日本語タイトル"
    assert r18.calls == 1 and bus.calls == 1

    # fresh 绕过聚合缓存与单源缓存
    fresh = agg.scrape("SSIS-001", settings, fresh=True)
    assert fresh["cached"] is False and r18.calls == 2 and bus.calls == 2

    # 改来源顺序：聚合缓存失效，但单源缓存仍命中（不产生新请求）
    reversed_settings = avh.config.normalize_settings({"sources": ["javbus", "r18"], "max_stills": 1})
    changed = agg.scrape("SSIS-001", reversed_settings)
    assert changed["meta"]["title"] == "中文标题"
    assert changed["field_sources"]["studio"] == "javbus"
    assert changed["sources"][0]["cached"] is True
    assert r18.calls == 2 and bus.calls == 2


def test_aggregator_partial_failure_not_found_mismatch_and_no_poison(avh, store):
    repo = avh.repository.ScrapeRepository(store)
    clock = [1_800_000_100.0]
    good = FakeAdapter("javbus", lambda p: _ok(avh, "javbus", "SSIS-001", title="中文标题"))
    bad = FakeAdapter("r18", lambda p: avh.models.FetchOutcome(
        "r18", "error", latency_ms=5, http_status=502, error="HTTP 502 token=unit-test-value"))
    agg = avh.aggregator.MetadataAggregator(repo, {"r18": bad, "javbus": good}, now=lambda: clock[0])
    settings = avh.config.normalize_settings({"sources": ["r18", "javbus"]})
    result = agg.scrape("SSIS-001", settings)
    assert result["success"] is True and result["partial"] is True
    assert result["meta"]["title"] == "中文标题"
    status = {item["source"]: item for item in result["sources"]}
    assert status["r18"]["status"] == "error" and "unit-test-value" not in status["r18"]["error"]
    assert status["javbus"]["status"] == "ok"
    health = repo.health_get("r18")
    assert health["error_count"] == 1 and health["consecutive_failures"] == 1
    assert "unit-test-value" not in health["last_error"]
    assert repo.source_cache_get("r18", "SSIS1", clock[0]) is None
    # 缓存里也只有成功结果（且错误摘要已脱敏）
    cached = store.kv_get if False else None
    assert "unit-test-value" not in str(repo.meta_cache_get("SSIS1", clock[0]))

    # not_found 与请求失败区分：不算 partial，不计 error_count
    clock[0] += 10
    nf = FakeAdapter("dmm", lambda p: avh.models.FetchOutcome("dmm", "not_found", http_status=404, error="not_found"))
    agg2 = avh.aggregator.MetadataAggregator(repo, {"dmm": nf, "javbus": good}, now=lambda: clock[0])
    result_nf = agg2.scrape("SSIS-001", avh.config.normalize_settings({"sources": ["dmm", "javbus"]}), fresh=True)
    assert result_nf["success"] is True and result_nf["partial"] is False
    assert repo.health_get("dmm")["empty_count"] == 1
    assert repo.health_get("dmm")["error_count"] == 0

    # 错号：拒绝合并、不写单源缓存
    clock[0] += 10
    wrong = FakeAdapter("r18", lambda p: _ok(avh, "r18", "SSIS-002", title="错片"))
    agg3 = avh.aggregator.MetadataAggregator(repo, {"r18": wrong}, now=lambda: clock[0])
    result_wrong = agg3.scrape("SSIS-003", avh.config.normalize_settings({"sources": ["r18"]}), fresh=True)
    assert result_wrong["success"] is False and result_wrong["error"] == "all_sources_failed"
    assert result_wrong["sources"][0]["error"] == "number_mismatch"
    assert repo.source_cache_get("r18", "SSIS3", clock[0]) is None


def test_aggregator_all_fail_stale_fallback_and_recovery(avh, store):
    repo = avh.repository.ScrapeRepository(store)
    clock = [1_800_000_200.0]
    fail = FakeAdapter("r18", lambda p: avh.models.FetchOutcome("r18", "error", error="network down"))
    agg_fail = avh.aggregator.MetadataAggregator(repo, {"r18": fail}, now=lambda: clock[0])
    settings = avh.config.normalize_settings({"sources": ["r18"]})
    first = agg_fail.scrape("SSIS-001", settings)
    assert first["success"] is False and first["error"] == "all_sources_failed"
    assert repo.meta_cache_get("SSIS1", clock[0]) is None
    assert repo.source_cache_get("r18", "SSIS1", clock[0]) is None

    ok = FakeAdapter("r18", lambda p: _ok(avh, "r18", "SSIS-001", title_ja="日本語タイトル"))
    agg_ok = avh.aggregator.MetadataAggregator(repo, {"r18": ok}, now=lambda: clock[0])
    second = agg_ok.scrape("SSIS-001", settings)
    assert second["success"] is True and second["meta"]["title_ja"] == "日本語タイトル"
    assert repo.meta_cache_get("SSIS1", clock[0]) is not None

    # fresh + 全失败：返回过期旧缓存（stale）且不覆盖缓存
    clock[0] += 60
    stale = agg_fail.scrape("SSIS-001", settings, fresh=True)
    assert stale["success"] is True and stale["stale"] is True and stale["cached"] is True
    assert stale["meta"]["title_ja"] == "日本語タイトル"
    assert stale["sources"][0]["status"] == "error"
    assert repo.meta_cache_get("SSIS1", clock[0]) is not None


def test_aggregator_blocked_cooldown_skips_requests(avh, store):
    repo = avh.repository.ScrapeRepository(store)
    clock = [1_800_000_300.0]
    limited = FakeAdapter("javbus", lambda p: avh.models.FetchOutcome(
        "javbus", "rate_limited", http_status=429, error="rate_limited:HTTP 429"))
    agg = avh.aggregator.MetadataAggregator(repo, {"javbus": limited}, now=lambda: clock[0])
    settings = avh.config.normalize_settings({"sources": ["javbus"], "block_cooldown_hours": 6})
    first = agg.scrape("SSIS-001", settings)
    assert first["success"] is False
    assert first["sources"][0]["status"] == "rate_limited"
    health = repo.health_get("javbus")
    assert health["blocked_count"] == 1 and health["cooldown_until"] == clock[0] + 6 * 3600

    clock[0] += 60
    second = agg.scrape("SSIS-001", settings, fresh=True)
    assert second["success"] is False
    assert second["sources"][0]["status"] == "skipped"
    assert second["sources"][0]["error"] == "cooldown"
    assert limited.calls == 1
    health = repo.health_get("javbus")
    assert health["blocked_count"] == 1

    # 冷却到期后恢复请求
    clock[0] += 6 * 3600
    third = agg.scrape("SSIS-001", settings, fresh=True)
    assert limited.calls == 2
    assert third["sources"][0]["status"] == "rate_limited"


# ---------------------------------------------------------------- HTTP / config / service


def test_http_url_safety_redirect_rate_limit_and_redaction(avh):
    http = avh.http
    allowed = ("r18.dev", "*.dmm.co.jp")
    assert http.safe_public_url("https://r18.dev/videos/x", allowed)
    assert http.safe_public_url("https://pics.dmm.co.jp/a.jpg", allowed)
    for bad in (
        "http://r18.dev/x",
        "https://127.0.0.1/x",
        "https://169.254.169.254/latest/meta-data",
        "https://localhost/x",
        "https://user:pass@r18.dev/x",
        "https://evil.example/x",
        "https://r18.dev:8443/x",
        "https://pics.dmm.co.jp.evil.example/a.jpg",
    ):
        assert http.safe_public_url(bad, allowed) == ""

    limiter = FakeLimiter()
    calls = []
    client = http.HttpClient(proxy="http://u:p@proxy.local:8080", limiter=limiter,
                             transport=_transport({"r18.dev": R18_LOOKUP}, calls))
    result = client.get("https://r18.dev/videos/x", allowed_hosts=("r18.dev",))
    assert result.status == 200 and result.error == ""
    assert limiter.throttle_calls == 1
    assert limiter.wait_calls and limiter.wait_calls[0][0] == "r18.dev"
    assert calls[0]["proxy"] == "http://u:p@proxy.local:8080"

    # 重定向到非白名单主机：拒绝
    redirect = http.HttpClient(transport=_transport(
        {"r18.dev": http.HttpResult(status=302, url="https://evil.example/x", text="")}))
    blocked = redirect.get("https://r18.dev/x", allowed_hosts=("r18.dev",))
    assert blocked.status == 302 and blocked.error == "redirect_blocked"

    # 传输异常里的代理凭据被抹掉
    def boom(url, headers, timeout, proxy, max_bytes):
        raise RuntimeError("proxy http://user:unit-test-pass@proxy:8080 failed token=abc123")

    failed = http.HttpClient(transport=boom).get("https://r18.dev/x", allowed_hosts=("r18.dev",))
    assert "unit-test-pass" not in failed.error and "user" not in failed.error
    assert "abc123" not in failed.error

    # 超限
    big = http.HttpClient(transport=_transport({"r18.dev": (200, "x" * 100)}))
    too_big = big.get("https://r18.dev/x", allowed_hosts=("r18.dev",), max_bytes=10)
    assert too_big.error.startswith("response_too_large")

    # limiter 冷却中直接跳过
    cooling = FakeLimiter(cooling_seconds=10)
    cold_calls = []
    cold = http.HttpClient(limiter=cooling, transport=_transport({"r18.dev": R18_LOOKUP}, cold_calls))
    cold_result = cold.get("https://r18.dev/x", allowed_hosts=("r18.dev",))
    assert cold_result.error == "cooldown" and cold_calls == []


def test_config_validation(avh):
    cfg = avh.config
    defaults = cfg.normalize_settings({})
    assert defaults["sources"] == ["javdb", "r18", "javbus", "dmm"]
    custom = cfg.normalize_settings({"sources": ["r18", "javbus", "r18"], "max_stills": 3})
    assert custom["sources"] == ["r18", "javbus"] and custom["max_stills"] == 3
    for bad in (
        {"sources": []},
        {"sources": ["unknown"]},
        {"cache_ttl_hours": 0},
        {"request_timeout_seconds": 999},
        {"min_interval_seconds": 0},
        {"output_dir": "relative/path"},
        {"output_dir": "/etc"},
    ):
        with pytest.raises(cfg.ConfigError):
            cfg.normalize_settings(bad)


def test_service_settings_javdb_and_probe(avh, store, tmp_path):
    calls = {"javdb": 0, "http": []}

    def javdb_detail(number):
        calls["javdb"] += 1
        return {
            "number": number, "id": "abc123", "title": "中文标题", "origin_title": "日本語タイトル",
            "makers": None, "maker_name": "S1", "release_date": "2021-02-19", "duration": 147,
            "actors": [{"name": "葵つかさ"}], "tags": ["剧情"],
            "cover_url": "https://c0.jdbstatic.com/covers/a.jpg",
        }

    routes = {"dvd_id=SSIS-001": R18_LOOKUP, "combined=ssis00001": R18_COMBINED}
    service = avh.service.ScraperService(
        store, proxy="http://u:p@proxy.local:8080", limiter=FakeLimiter(),
        javdb_detail=javdb_detail, javdb_error=lambda number: "",
        http_transport=_transport(routes, calls["http"]), now=lambda: 1_800_000_400.0,
    )
    defaults = service.settings()
    assert defaults["enabled"] is True and defaults["sources"][0] == "javdb"

    saved = service.save_settings({"sources": ["javdb"], "max_stills": 5, "unknown": 1})
    assert saved["sources"] == ["javdb"] and saved["max_stills"] == 5 and "unknown" not in saved
    with pytest.raises(avh.config.ConfigError):
        service.save_settings({"sources": []})

    result = service.scrape("SSIS-001")
    assert result["success"] is True and result["meta"]["title"] == "中文标题"
    assert calls["javdb"] == 1 and calls["http"] == []
    assert service.repository.meta_cache_get("SSIS1", 1_800_000_400.0) is not None

    # 单源探测：只请求该来源，不写聚合缓存；来源状态/健康统计更新
    meta_before = service.repository.stats()["metaEntries"]
    source_before = service.repository.stats()["sourceEntries"]
    probe = service.probe_source("r18", "SSIS-001")
    assert probe["success"] is True and probe["probeSource"] == "r18"
    assert probe["meta"]["title_ja"] == "日本語タイトル"
    assert len(calls["http"]) == 2
    assert service.repository.stats()["metaEntries"] == meta_before
    assert service.repository.stats()["sourceEntries"] == source_before

    status = service.status()
    assert status["success"] is True
    names = [row["name"] for row in status["sources"]]
    assert names == ["javdb", "r18", "javbus", "dmm"]
    entries = {row["name"]: row for row in status["sources"]}
    assert entries["javdb"]["enabled"] is True and entries["r18"]["enabled"] is False
    assert entries["javdb"]["health"]["successCount"] == 1
    assert entries["r18"]["health"]["successCount"] == 1
    assert status["cache"]["metaEntries"] == meta_before

    # 关闭后不发起请求
    service.save_settings({"enabled": False})
    disabled = service.scrape("SSIS-001")
    assert disabled["success"] is False and disabled["error"] == "disabled"
    assert service.probe_source("unknown", "SSIS-001")["error"] == "unknown_source"
    assert service.probe_source("r18", "not a code")["error"] == "invalid_number"


def test_store_schema_and_cache_purge(avh, store):
    repo = avh.repository.ScrapeRepository(store)
    repo.source_cache_put("r18", "SSIS1", {"number": "SSIS-001"}, 10, now=100.0)
    repo.meta_cache_put("SSIS1", "SSIS-001", {"number": "SSIS-001"}, {}, [], 10, now=100.0)
    assert repo.stats() == {"sourceEntries": 1, "metaEntries": 1}
    assert repo.source_cache_get("r18", "SSIS1", 105.0) is not None
    assert repo.source_cache_get("r18", "SSIS1", 111.0) is None
    assert repo.meta_cache_get("SSIS1", 111.0) is None
    assert repo.meta_cache_get("SSIS1", None) is not None
    removed = repo.purge_expired(now=120.0)
    assert removed == {"sourceCache": 1, "metaCache": 1}
    assert repo.stats() == {"sourceEntries": 0, "metaEntries": 0}


# ---------------------------------------------------------------- stage 2: writer


FULL_META = {
    "number": "SSIS-001",
    "key": "SSIS1",
    "title": "中文标题 <含特殊字符> & 测试",
    "title_ja": "日本語タイトル",
    "title_en": "English Title",
    "plot": "第一行简介\n第二行 & <b>标签</b>",
    "actors": ["葵つかさ", "乙白さやか"],
    "studio": "S1",
    "label": "S1 NO.1",
    "series": "测试系列",
    "director": "苺原",
    "release_date": "2021/2/19",
    "runtime_min": 147,
    "tags": ["剧情", "中文字幕", "剧情"],
    "cover": "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001pl.jpg",
    "stills": [
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-1.jpg",
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-2.jpg",
    ],
    "badge": {"is_zh_sub": True},
}


def test_build_nfo_emby_compatible(avh):
    import xml.etree.ElementTree as ET

    nfo = avh.writer.build_nfo(
        {**FULL_META, "title": "标题\x01带控制字符"},
        poster_name="poster.jpg",
        extrafanart_names=["extrafanart/fanart1.jpg", "extrafanart/fanart2.jpg"],
    )
    assert nfo.startswith(b'<?xml version="1.0" encoding="utf-8" standalone="yes"?>')
    assert b"\x01" not in nfo
    root = ET.fromstring(nfo)

    def texts(path):
        return [node.text for node in root.findall(path)]

    assert root.tag == "movie"
    assert texts("title") == ["标题带控制字符"]
    assert texts("originaltitle") == ["日本語タイトル"]
    assert texts("plot") == ["第一行简介\n第二行 & <b>标签</b>"] or "第二行" in texts("plot")[0]
    assert texts("releasedate") == ["2021-02-19"] and texts("premiered") == ["2021-02-19"]
    assert texts("year") == ["2021"] and texts("runtime") == ["147"]
    assert texts("studio") == ["S1"] and texts("label") == ["S1 NO.1"]
    assert texts("series") == ["测试系列"] and texts("set/name") == ["测试系列"]
    assert texts("director") == ["苺原"]
    assert texts("genre") == ["剧情", "中文字幕"]
    assert texts("actor/name") == ["葵つかさ", "乙白さやか"]
    assert texts("actor/order") == ["1", "2"]
    assert root.find("thumb[@aspect='poster']").text == "poster.jpg"
    assert texts("fanart/thumb") == ["extrafanart/fanart1.jpg", "extrafanart/fanart2.jpg"]

    minimal = ET.fromstring(avh.writer.build_nfo({"number": "SSIS-001", "title": "无简介"}))
    assert minimal.find("plot") is None and minimal.find("actor") is None and minimal.find("thumb") is None
    with pytest.raises(avh.writer.WriterError):
        avh.writer.build_nfo({"title": "缺番号"})


def test_crop_poster_exact_ratio_smart_anchor_and_badge(avh):
    from io import BytesIO
    from PIL import Image

    w = avh.writer
    # 宽幅双拼封面（如 DMM 包装图）：右侧为正面
    wide = Image.new("RGB", (800, 538), (20, 40, 200))
    wide.paste((230, 200, 30), (441, 0, 800, 538))
    smart = w.crop_poster(wide, anchor="smart")
    assert smart.size == (358, 537)
    assert smart.size[0] * 3 == smart.size[1] * 2
    r, g, b = smart.getpixel((0, 0))
    assert r > 170 and g > 150 and b < 80  # 取到右侧黄色正面
    center = w.crop_poster(wide, anchor="center")
    r, g, b = center.getpixel((0, 0))
    assert b > 150 and r < 80  # 居中裁到左侧蓝色
    # 竖图：按 2:3 从中间裁高；大图缩到最大宽 1000
    tall = Image.new("RGB", (800, 1600), (40, 160, 90))
    cropped = w.crop_poster(tall, anchor="center")
    assert cropped.size == (800, 1200) and cropped.size[0] * 3 == cropped.size[1] * 2
    huge = Image.new("RGB", (2000, 2800), (40, 160, 90))
    resized = w.crop_poster(huge)
    assert resized.size == (1000, 1500)

    base = Image.new("RGB", (800, 1200), (90, 90, 90))
    badged, applied, reason = w._render_badge(base, font_path=w.default_font_path())
    assert applied is True and reason == ""
    assert badged.size == base.size
    assert badged.getpixel((30, 30)) != base.getpixel((30, 30))
    assert badged.getpixel((790, 1190)) == base.getpixel((790, 1190))
    # 生成的是可正常解码的 JPEG
    buffer = BytesIO()
    badged.save(buffer, format="JPEG", quality=92)
    assert Image.open(BytesIO(buffer.getvalue())).size == (800, 1200)
    missing, applied2, reason2 = w._render_badge(base, font_path=Path("Z:/definitely/missing/font.ttf"))
    assert applied2 is False and reason2 == "font_missing"
    assert missing.tobytes() == base.tobytes()


def test_writer_full_write_idempotent_and_conflicts(avh, tmp_path):
    import json
    import xml.etree.ElementTree as ET
    from PIL import Image

    cover = _jpeg_solid(800, 1200, (180, 60, 60))
    still1 = _jpeg_solid(640, 360, (60, 180, 60))
    still2 = _jpeg_solid(500, 700, (60, 60, 180))
    routes = {
        "ssis00001pl.jpg": cover,
        "ssis00001jp-1.jpg": still1,
        "ssis00001jp-2.jpg": still2,
    }
    calls = []
    limiter = FakeLimiter()
    client = avh.http.HttpClient(proxy="http://u:p@proxy.local:8080", limiter=limiter,
                                 transport=_bytes_transport(routes, calls))
    writer = avh.writer.MetadataWriter(client)
    movie_dir = tmp_path / "SSIS-001"
    result = writer.write(FULL_META, movie_dir, stem="SSIS-001")
    assert result["success"] is True
    assert result["conflicts"] == [] and result["errors"] == []
    assert result["files"] == {
        "nfo": "SSIS-001.nfo", "poster": "poster.jpg", "posterAlt": "SSIS-001-poster.jpg",
        "extrafanart": ["extrafanart/fanart1.jpg", "extrafanart/fanart2.jpg"],
    }
    assert result["badge"] == {"applied": True, "skipped": False, "reason": ""}
    assert result["stills"] == {"total": 2, "ok": 2, "failed": 0}
    assert (movie_dir / "SSIS-001.nfo").is_file()
    assert (movie_dir / "poster.jpg").is_file()
    assert (movie_dir / "SSIS-001-poster.jpg").is_file()
    assert (movie_dir / "extrafanart" / "fanart1.jpg").is_file()
    with Image.open(movie_dir / "poster.jpg") as img:
        assert img.size == (800, 1200) and img.size[0] * 3 == img.size[1] * 2
    root = ET.fromstring((movie_dir / "SSIS-001.nfo").read_bytes())
    assert root.find("thumb[@aspect='poster']").text == "poster.jpg"
    assert [n.text for n in root.findall("fanart/thumb")] == [
        "extrafanart/fanart1.jpg", "extrafanart/fanart2.jpg"
    ]
    manifest = json.loads((movie_dir / ".avhelper-writer.json").read_text(encoding="utf-8"))
    assert "SSIS-001.nfo" in manifest["files"] and "extrafanart/fanart1.jpg" in manifest["files"]
    assert len(calls) == 3 and limiter.throttle_calls == 3
    assert all(call["proxy"] == "http://u:p@proxy.local:8080" for call in calls)
    assert all(call["url"].startswith("https://pics.dmm.co.jp/") for call in calls)

    # 重复执行：归属清单允许覆盖自己的文件，不产生冲突
    again = writer.write(FULL_META, movie_dir, stem="SSIS-001")
    assert again["success"] is True and again["conflicts"] == []
    assert again["files"]["nfo"] == "SSIS-001.nfo"
    assert set(again["written"]) == {
        "SSIS-001.nfo", "poster.jpg", "SSIS-001-poster.jpg",
        "extrafanart/fanart1.jpg", "extrafanart/fanart2.jpg",
    }

    # 未知同名 NFO：默认 skip 保留原文件并报告冲突
    other_dir = tmp_path / "SSIS-002"
    other_dir.mkdir()
    (other_dir / "SSIS-002.nfo").write_text("USER NFO MUST STAY", encoding="utf-8")
    meta2 = dict(FULL_META, number="SSIS-002", key="SSIS2")
    skipped = writer.write(meta2, other_dir, stem="SSIS-002")
    assert skipped["success"] is True and skipped["partial"] is True
    assert {"path": "SSIS-002.nfo", "reason": "exists_not_owned"} in skipped["conflicts"]
    assert (other_dir / "SSIS-002.nfo").read_text(encoding="utf-8") == "USER NFO MUST STAY"
    assert skipped["files"]["nfo"] == ""
    assert (other_dir / "poster.jpg").is_file()

    # conflict_policy=fail：预检冲突，不写任何文件
    fail_dir = tmp_path / "SSIS-003"
    fail_dir.mkdir()
    (fail_dir / "SSIS-003.nfo").write_text("KEEP", encoding="utf-8")
    meta3 = dict(FULL_META, number="SSIS-003", key="SSIS3")
    failed = writer.write(meta3, fail_dir, stem="SSIS-003", options={"conflict_policy": "fail"})
    assert failed["success"] is False and failed["error"] == "conflict"
    assert failed["written"] == [] and not (fail_dir / "poster.jpg").exists()

    # extrafanart 位置被普通文件占用：冲突而不是覆盖/删除
    blocked_dir = tmp_path / "SSIS-004"
    blocked_dir.mkdir()
    (blocked_dir / "extrafanart").write_text("not a dir", encoding="utf-8")
    meta4 = dict(FULL_META, number="SSIS-004", key="SSIS4")
    blocked = writer.write(meta4, blocked_dir, stem="SSIS-004")
    assert blocked["success"] is True and blocked["partial"] is True
    assert {"path": "extrafanart", "reason": "not_a_directory"} in blocked["conflicts"]
    assert blocked["files"]["extrafanart"] == []
    assert (blocked_dir / "extrafanart").read_text(encoding="utf-8") == "not a dir"


def test_writer_partial_failures_and_image_url_safety(avh, tmp_path):
    routes = {
        "good.jpg": _jpeg_solid(640, 360),
        "broken.jpg": b"not an image",
        "servererr.jpg": (500, b"err"),
    }
    calls = []
    client = avh.http.HttpClient(transport=_bytes_transport(routes, calls))
    writer = avh.writer.MetadataWriter(client)
    meta = dict(
        FULL_META,
        number="SSIS-005",
        key="SSIS5",
        cover="https://127.0.0.1/private.jpg",
        stills=[
            "http://pics.dmm.co.jp/insecure.jpg",
            "https://pics.dmm.co.jp/good.jpg",
            "https://pics.dmm.co.jp/broken.jpg",
            "https://pics.dmm.co.jp/servererr.jpg",
        ],
        badge={"is_zh_sub": False},
        tags=["剧情"],
    )
    result = writer.write(meta, tmp_path / "SSIS-005", stem="SSIS-005")
    assert result["success"] is True and result["partial"] is True
    assert result["files"]["poster"] == "" and result["files"]["posterAlt"] == ""
    assert result["files"]["nfo"] == "SSIS-005.nfo"
    assert result["files"]["extrafanart"] == ["extrafanart/fanart2.jpg"]
    assert result["stills"] == {"total": 4, "ok": 1, "failed": 3}
    assert any("poster:image_url_not_allowed" in item for item in result["errors"])
    assert any("still:1:image_url_not_allowed" in item for item in result["errors"])
    assert any("still:3:image_decode_failed" in item for item in result["errors"])
    assert any("still:4:image_http:500" in item for item in result["errors"])
    # 被拒的地址不会产生网络请求；只有合法的 good/broken/servererr 三次
    assert len(calls) == 3
    assert all(call["url"].startswith("https://pics.dmm.co.jp/") for call in calls)
    import xml.etree.ElementTree as ET
    root = ET.fromstring((tmp_path / "SSIS-005" / "SSIS-005.nfo").read_bytes())
    assert root.find("thumb") is None
    assert [n.text for n in root.findall("fanart/thumb")] == ["extrafanart/fanart2.jpg"]


def test_writer_missing_font_skips_badge_but_keeps_poster(avh, tmp_path):
    routes = {"cover.jpg": _jpeg_solid(800, 1200)}
    client = avh.http.HttpClient(transport=_bytes_transport(routes))
    writer = avh.writer.MetadataWriter(client, font_path=tmp_path / "missing-font.ttf")
    meta = dict(FULL_META, number="SSIS-006", key="SSIS6",
                cover="https://pics.dmm.co.jp/cover.jpg", stills=[])
    result = writer.write(meta, tmp_path / "SSIS-006", stem="SSIS-006")
    assert result["success"] is True and result["partial"] is True
    assert result["badge"] == {"applied": False, "skipped": True, "reason": "font_missing"}
    assert "badge_skipped:font_missing" in result["warnings"]
    assert (tmp_path / "SSIS-006" / "poster.jpg").is_file()
    assert result["files"]["nfo"] == "SSIS-006.nfo"

    status = avh.writer.writer_status()
    assert status["fontAvailable"] is True and status["fontLicense"] == "OFL-1.1"
    assert status["badgeText"] == "中字" and status["posterRatio"] == "2:3"
    assert status["pillowAvailable"] is True


def test_writer_validation_and_atomic_no_temp_left(avh, tmp_path):
    routes = {"cover.jpg": _jpeg_solid(800, 1200)}
    writer = avh.writer.MetadataWriter(avh.http.HttpClient(transport=_bytes_transport(routes)))
    meta = dict(FULL_META, number="SSIS-007", key="SSIS7",
                cover="https://pics.dmm.co.jp/cover.jpg", stills=[])
    for bad_dir in ("", "relative/path", str(tmp_path.anchor)):
        result = writer.write(meta, bad_dir, stem="SSIS-007")
        assert result["success"] is False
    # options 在 write 开始时校验：非法锚点抛 WriterError（服务层会转成 invalid_options）
    with pytest.raises(avh.writer.WriterError):
        writer.write(meta, tmp_path / "SSIS-007", stem="SSIS-007", options={"poster_anchor": "top"})
    with pytest.raises(avh.writer.WriterError):
        avh.writer.normalize_write_options({"poster_anchor": "top"})
    ok = writer.write(meta, tmp_path / "SSIS-007", stem="SSIS-007", options={"write_nfo": False})
    assert ok["success"] is True and ok["files"]["nfo"] == ""
    leftovers = [p.name for p in (tmp_path / "SSIS-007").iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_writer_manifest_claimed_before_write_recovers_after_interruption(avh, tmp_path, monkeypatch):
    still = _jpeg_solid(640, 360)
    routes = {
        "cover.jpg": _jpeg_solid(800, 1200),
        "still.jpg": still,
    }
    client = avh.http.HttpClient(transport=_bytes_transport(routes))
    writer = avh.writer.MetadataWriter(client)
    meta = dict(
        FULL_META, number="SSIS-050", key="SSIS50",
        cover="https://pics.dmm.co.jp/cover.jpg",
        stills=["https://pics.dmm.co.jp/still.jpg"],
    )
    movie_dir = tmp_path / "SSIS-050"
    original = avh.writer._atomic_write
    state = {"tripped": False}

    def interrupting(path, data, **kwargs):
        original(path, data, **kwargs)
        if path.name == "poster.jpg" and not state["tripped"]:
            state["tripped"] = True
            raise KeyboardInterrupt()  # 模拟写完封面后、提交清单/其它文件前进程中断

    monkeypatch.setattr(avh.writer, "_atomic_write", interrupting)
    with pytest.raises(KeyboardInterrupt):
        writer.write(meta, movie_dir, stem="SSIS-050")
    assert (movie_dir / "poster.jpg").is_file()
    assert (movie_dir / "SSIS-050.nfo").exists() is False
    manifest = json.loads((movie_dir / ".avhelper-writer.json").read_text(encoding="utf-8"))
    assert "poster.jpg" in manifest["files"]
    assert "poster.jpg" in manifest["claimed"] or "poster.jpg" in manifest["hashes"]

    # 重试时已生成的封面仍是本插件拥有的文件（按内容哈希识别），不会被误判为未知同名文件
    monkeypatch.setattr(avh.writer, "_atomic_write", original)
    result = writer.write(meta, movie_dir, stem="SSIS-050")
    assert result["success"] is True, result
    assert result["conflicts"] == []
    assert (movie_dir / "SSIS-050.nfo").is_file()
    assert (movie_dir / "poster.jpg").is_file()
    manifest_after = json.loads((movie_dir / ".avhelper-writer.json").read_text(encoding="utf-8"))
    assert "poster.jpg" in manifest_after["hashes"]

    # 用户事后改写生成的封面：哈希不符 -> 不再视为本插件拥有，重试不覆盖
    (movie_dir / "poster.jpg").write_bytes(_jpeg_solid(300, 400, (1, 2, 3)))
    modified = writer.write(meta, movie_dir, stem="SSIS-050")
    assert {"path": "poster.jpg", "reason": "exists_not_owned"} in modified["conflicts"]
    assert (movie_dir / "poster.jpg").read_bytes() == _jpeg_solid(300, 400, (1, 2, 3))


def test_writer_does_not_overwrite_files_appearing_or_changing_after_preflight(avh, tmp_path):
    cover = _jpeg_solid(800, 1200, (80, 120, 200))

    def make_transport(on_cover):
        def transport(url, headers, timeout, proxy, max_bytes):
            from avhelper_scraper_under_test.scraper.http import HttpResult

            if "cover.jpg" in url:
                on_cover()
                return HttpResult(status=200, content=cover, url=url, headers={"content-type": "image/jpeg"})
            return HttpResult(status=404, url=url)

        return transport

    meta = dict(
        FULL_META, number="SSIS-051", key="SSIS51",
        cover="https://pics.dmm.co.jp/cover.jpg", stills=[],
    )
    movie_dir = tmp_path / "SSIS-051"
    # 场景 1：预检时 poster.jpg 不存在，下载封面期间用户在同一路径新建文件 -> 排他写冲突，不覆盖
    def create_during_download():
        movie_dir.mkdir(parents=True, exist_ok=True)
        (movie_dir / "poster.jpg").write_bytes(b"USER POSTER APPEARED DURING DOWNLOAD")

    writer = avh.writer.MetadataWriter(avh.http.HttpClient(transport=make_transport(create_during_download)))
    first = writer.write(meta, movie_dir, stem="SSIS-051")
    assert first["success"] is True and first["partial"] is True
    assert {"path": "poster.jpg", "reason": "changed_during_write"} in first["conflicts"]
    assert (movie_dir / "poster.jpg").read_bytes() == b"USER POSTER APPEARED DURING DOWNLOAD"
    assert (movie_dir / "SSIS-051.nfo").is_file()
    # 清理用户占位，让后续正常生成一次归属文件
    (movie_dir / "poster.jpg").unlink()

    writer_ok = avh.writer.MetadataWriter(avh.http.HttpClient(transport=make_transport(lambda: None)))
    ok = writer_ok.write(meta, movie_dir, stem="SSIS-051")
    assert ok["success"] is True and ok["conflicts"] == []
    assert (movie_dir / "poster.jpg").is_file()
    original_owned = (movie_dir / "poster.jpg").read_bytes()

    # 场景 2：预检时 poster.jpg 已归属本插件，下载期间被用户改写 -> 替换前复核哈希失败，不覆盖
    def modify_during_download():
        (movie_dir / "poster.jpg").write_bytes(b"USER MODIFIED OWNED POSTER")

    writer_race = avh.writer.MetadataWriter(avh.http.HttpClient(transport=make_transport(modify_during_download)))
    second = writer_race.write(meta, movie_dir, stem="SSIS-051")
    assert second["success"] is True and second["partial"] is True
    assert {"path": "poster.jpg", "reason": "changed_during_write"} in second["conflicts"]
    assert (movie_dir / "poster.jpg").read_bytes() == b"USER MODIFIED OWNED POSTER"
    assert original_owned != (movie_dir / "poster.jpg").read_bytes()


def test_service_write_metadata_and_status(avh, store, tmp_path):
    out_dir = tmp_path / "scrape-out"
    cover = _jpeg_solid(600, 900, (30, 120, 200))
    img_calls = []

    def javdb_detail(number):
        return {
            "number": number, "id": "abc123", "title": "中文标题", "origin_title": "日本語タイトル",
            "maker_name": "S1", "release_date": "2021-02-19", "duration": 147,
            "actors": [{"name": "葵つかさ"}], "tags": ["中文字幕", "剧情"],
            "cover_url": "https://c0.jdbstatic.com/covers/ssis-001.jpg",
            "preview_images": [{"large_url": "https://c0.jdbstatic.com/previews/1.jpg"}],
        }

    image_transport = _bytes_transport({
        "covers/ssis-001.jpg": cover,
        "previews/1.jpg": _jpeg_solid(640, 360),
    }, img_calls)
    service = avh.service.ScraperService(
        store, proxy="http://u:p@proxy.local:8080", limiter=FakeLimiter(),
        javdb_detail=javdb_detail, javdb_error=lambda number: "",
        http_transport=image_transport, now=lambda: 1_800_000_500.0,
    )
    no_dir = service.write_metadata("SSIS-001")
    assert no_dir["success"] is False and no_dir["error"] == "output_dir_required"

    service.save_settings({"sources": ["javdb"], "output_dir": str(out_dir)})
    result = service.write_metadata("SSIS-001")
    assert result["success"] is True, result
    assert result["number"] == "SSIS-001" and result["key"] == "SSIS1"
    assert result["meta"]["title"] == "中文标题"
    assert result["badge"]["applied"] is True
    assert result["files"]["nfo"] == "SSIS-001.nfo"
    assert result["files"]["extrafanart"] == ["extrafanart/fanart1.jpg"]
    target = out_dir / "SSIS-001"
    assert (target / "SSIS-001.nfo").is_file()
    assert (target / "poster.jpg").is_file()
    assert (target / "SSIS-001-poster.jpg").is_file()
    assert (target / "extrafanart" / "fanart1.jpg").is_file()

    # 第二次走聚合缓存，但仍刷新落盘（自己的文件可覆盖）
    result_again = service.write_metadata("SSIS-001")
    assert result_again["success"] is True and result_again["scrape"]["cached"] is True
    assert result_again["conflicts"] == []
    # 关闭剧照/封面写入选项
    only_nfo = service.write_metadata("SSIS-001", options={"write_poster": False, "write_extrafanart": False})
    assert only_nfo["success"] is True and only_nfo["files"]["poster"] == ""
    assert only_nfo["files"]["extrafanart"] == []
    bad_opts = service.write_metadata("SSIS-001", options={"poster_anchor": "top"})
    assert bad_opts["success"] is False and bad_opts["error"] == "invalid_options"

    status = service.status()
    assert status["writer"]["fontAvailable"] is True
    assert status["writer"]["pillowAvailable"] is True
    assert status["writer"]["fontLicense"] == "OFL-1.1"
    assert status["settings"]["poster_anchor"] == "smart"
    assert status["settings"]["badge_enabled"] is True


# ---------------------------------------------------------------- stage 3: detect / planner / config


def test_organize_config_validation_and_templates(avh, tmp_path):
    cfg = avh.organize_config
    inc = str(tmp_path / "incoming")
    inc_sub = str(tmp_path / "incoming" / "incomplete")
    lib = str(tmp_path / "library")
    defaults = cfg.normalize_organize_settings({})
    assert defaults["mode"] == "hardlink" and defaults["move_enabled"] is False
    assert defaults["cross_device_policy"] == "fail" and defaults["conflict_policy"] == "skip"
    assert defaults["auto_from_downloads"] is False
    assert defaults["folder_template"] == "{number} {title}"

    ok = cfg.normalize_organize_settings({
        "incoming_dirs": [inc], "incomplete_dirs": [inc_sub], "library_dir": lib,
        "folder_template": "{number}/{year}", "mode": "hardlink",
        "routing_rules": [
            {"when": {"zhsub": True}, "to": "中文字幕"},
            {"when": {"resolution": ["4K", "2160P"], "size_min_mb": 1, "size_max_mb": 200}, "to": "高清/4K"},
            {"when": {"tags_any": ["剧情"]}, "to": "剧情"},
            {"enabled": False, "when": {"uncensored": True}, "to": "无码"},
        ],
    })
    assert ok["incoming_dirs"] == [inc] and ok["library_dir"] == lib
    assert ok["routing_rules"][1]["when"]["resolution"] == ["4K", "2160P"]
    assert ok["routing_rules"][2]["when"]["tags_any"] == ["剧情"]

    bad_cases = [
        {"folder_template": "{title}"},                 # 缺 {number}
        {"file_template": "{number} {unknown}"},        # 未知占位符
        {"folder_template": "{number"},                 # 花括号不配对
        {"incoming_dirs": [inc], "library_dir": inc},   # 同目录
        {"incoming_dirs": [inc], "library_dir": str(tmp_path / "incoming" / "lib")},  # 嵌套
        {"incomplete_dirs": [inc], "library_dir": inc}, # 重叠
        {"incoming_dirs": [inc_sub], "incomplete_dirs": [inc]},  # incoming 在 incomplete 下
        {"incoming_dirs": ["relative/path"]},
        {"library_dir": "/etc"},
        {"mode": "move"},                                # 未开 move_enabled
        {"cross_device_policy": "move"},                 # 未开 move_enabled
        {"routing_rules": [{"when": {"unknown": True}, "to": "x"}]},
        {"routing_rules": [{"when": {"zhsub": True}, "to": "../escape"}]},
        {"routing_rules": [{"when": {"zhsub": True}, "to": "/abs"}]},
        {"routing_rules": [{"when": {"size_min_mb": 10, "size_max_mb": 1}, "to": "x"}]},
        {"settle_seconds": 0},
    ]
    for bad in bad_cases:
        with pytest.raises(cfg.ConfigError):
            cfg.normalize_organize_settings(bad)
    move_cfg = cfg.normalize_organize_settings({"mode": "move", "move_enabled": True,
                                                "cross_device_policy": "move"})
    assert move_cfg["mode"] == "move" and move_cfg["move_enabled"] is True


def test_planner_templates_routing_and_safety(avh):
    p = avh.planner
    meta = {
        "number": "SSIS-001", "key": "SSIS1", "title": "中文标题: 第一/二章?", "title_ja": "日本語",
        "actors": ["葵つかさ", "乙白さやか"], "studio": "S1", "series": "测试系列",
        "release_date": "2021-02-19", "tags": ["剧情", "美少女"], "badge": {"is_zh_sub": True},
    }
    settings = avh.organize_config.normalize_organize_settings({
        "folder_template": "{number} {title}",
        "file_template": "{number} [{date}] {actors} {version}",
        "routing_rules": [
            {"when": {"resolution": ["4K"]}, "to": "4K"},
            {"when": {"zhsub": True}, "to": "中文字幕"},
            {"when": {"tags_any": ["剧情"]}, "to": "剧情"},
        ],
    })
    plan = p.plan_target(meta, {"is_zh_sub": True, "resolution": "1080P"}, settings,
                         "SSIS-001-C.mp4", size_bytes=2 * 1024 * 1024)
    assert plan["number"] == "SSIS-001"
    assert plan["folder"].startswith("SSIS-001 ") and "SSIS-001" in plan["folder"]
    assert "/" not in plan["folder"] and "?" not in plan["folder"] and ":" not in plan["folder"]
    assert plan["subdir"] == "中文字幕" and plan["route_index"] == 1
    assert "SSIS-001" in plan["file_stem"] and "[2021-02-19]" in plan["file_stem"]
    assert "葵つかさ" in plan["file_stem"] and plan["file_stem"].endswith("中字")
    assert plan["file_name"] == plan["file_stem"] + ".mp4"
    assert plan["relative_video"] == f"{plan['folder']}/中文字幕/{plan['file_name']}"

    plan4k = p.plan_target(meta, {"uncensored": True, "resolution": "4K"}, settings, "MIDV-946-UC_4K.mkv")
    assert plan4k["subdir"] == "4K" and plan4k["route_index"] == 0
    assert plan4k["file_stem"].endswith("4K 无码")
    # 空标题时仍保留番号；非法字符被清理
    plan_empty = p.plan_target({"number": "SSIS-001", "title": ""}, {}, settings, "SSIS-001.mp4")
    assert plan_empty["folder"] == "SSIS-001"
    assert plan_empty["file_stem"].startswith("SSIS-001")
    # 大小条件未知（0）时不命中 size 规则
    size_rules = avh.organize_config.normalize_organize_settings({
        "routing_rules": [{"when": {"size_min_mb": 100}, "to": "大文件"}]
    })["routing_rules"]
    assert p.choose_route(size_rules, {"zhsub": False, "uncensored": False, "resolution": "", "tags": []}, 0)[0] == ""
    assert p.choose_route(size_rules, {"zhsub": False, "uncensored": False, "resolution": "", "tags": []},
                          101 * 1024 * 1024)[0] == "大文件"
    with pytest.raises(p.PlanError):
        p.plan_target({"number": "bad"}, {}, settings, "video.mp4")
    with pytest.raises(p.PlanError):
        p.plan_target(meta, {}, settings, "SSIS-001.srt")


def test_detect_completion_isolation_stability_and_grace(avh, tmp_path):
    d = avh.detect
    incoming = tmp_path / "incoming"
    incomplete = incoming / "incomplete"
    incoming.mkdir()
    incomplete.mkdir()
    inc, inc_sub = str(incoming), str(incomplete)
    video = incoming / "SSIS-001.mp4"
    video.write_bytes(b"video-content")
    # 即使 mtime 很旧，首次看到仍未稳定（不能只看 mtime）
    old = 1_600_000_000
    os.utime(video, (old, old))
    t0 = 1_800_000_000.0
    first = d.detect_completion(video, incoming_dirs=[inc], incomplete_dirs=[inc_sub],
                                now=t0, settle_seconds=60)
    assert first["state"] == "waiting" and first["reason"] == "settling"
    assert first["observation"]["since"] == t0 and first["retry_at"] == t0 + 60
    second = d.detect_completion(video, incoming_dirs=[inc], incomplete_dirs=[inc_sub],
                                 observation=first["observation"], now=t0 + 60, settle_seconds=60)
    assert second["state"] == "stable" and second["reason"] == "stable"
    # 中途变化：身份变化重置观察并等待新的稳定窗口
    video.write_bytes(b"video-content-growing")
    changed = d.detect_completion(video, incoming_dirs=[inc], incomplete_dirs=[inc_sub],
                                  observation=first["observation"], now=t0 + 61, settle_seconds=60)
    assert changed["state"] == "waiting" and changed["reason"] == "file_changed"
    assert changed["observation"]["since"] == t0 + 61
    # 完成时间宽限期：即使稳定也要等 grace 结束
    g0 = t0 + 10
    g_first = d.detect_completion(video, incoming_dirs=[inc], incomplete_dirs=[inc_sub],
                                  now=g0, settle_seconds=10, grace_seconds=60, finished_at=g0)
    assert g_first["state"] == "waiting" and g_first["reason"] == "grace_period"
    assert g_first["retry_at"] == g0 + 60
    g_obs = g_first["observation"]
    g_mid = d.detect_completion(video, incoming_dirs=[inc], incomplete_dirs=[inc_sub],
                                observation=g_obs, now=g0 + 30, settle_seconds=10, grace_seconds=60, finished_at=g0)
    assert g_mid["state"] == "waiting" and g_mid["reason"] == "grace_period"
    g_done = d.detect_completion(video, incoming_dirs=[inc], incomplete_dirs=[inc_sub],
                                 observation=g_obs, now=g0 + 60, settle_seconds=10, grace_seconds=60, finished_at=g0)
    assert g_done["state"] == "stable"
    active = d.detect_completion(video, incoming_dirs=[inc], incomplete_dirs=[inc_sub],
                                 observation=g_obs, now=g0 + 60, settle_seconds=10, grace_seconds=60,
                                 finished_at=g0, download_active=True)
    assert active["state"] == "waiting" and active["reason"] == "download_active"

    # 未完成目录隔离、临时后缀、符号链接、非视频与收件目录之外
    in_incomplete = incomplete / "SSIS-002.mp4"
    in_incomplete.write_bytes(b"x")
    q1 = d.detect_completion(in_incomplete, incoming_dirs=[inc], incomplete_dirs=[inc_sub], now=t0)
    assert q1["state"] == "quarantine" and q1["reason"] == "incomplete_dir"
    temp = incoming / "SSIS-003.mp4.part"
    temp.write_bytes(b"x")
    q2 = d.detect_completion(temp, incoming_dirs=[inc], incomplete_dirs=[inc_sub], now=t0)
    assert q2["state"] == "quarantine" and q2["reason"] == "temporary_name"
    assert d.is_temporary_name("a.mp4.!qB") and d.is_temporary_name("a.mp4.aria2")
    assert d.is_video_name("SSIS-001.mkv") and not d.is_video_name("SSIS-001.mp4.part")
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"x")
    q3 = d.detect_completion(outside, incoming_dirs=[inc], incomplete_dirs=[inc_sub], now=t0)
    assert q3["state"] == "outside" and q3["reason"] == "not_in_incoming"
    empty = incoming / "SSIS-004.mp4"
    empty.write_bytes(b"")
    q4 = d.detect_completion(empty, incoming_dirs=[inc], incomplete_dirs=[inc_sub], now=t0)
    assert q4["state"] == "waiting" and q4["reason"] == "empty_file"
    side = incoming / "SSIS-001.srt"
    side.write_text("sub", encoding="utf-8")
    q5 = d.detect_completion(side, incoming_dirs=[inc], incomplete_dirs=[inc_sub], now=t0)
    assert q5["state"] == "outside" and q5["reason"] == "sidecar_file"

    # 扫描：跳过未完成目录/临时文件/非视频
    (incoming / "SSIS-005.mkv").write_bytes(b"y")
    (incoming / "notes.txt").write_text("n", encoding="utf-8")
    found = d.scan_video_files([inc], [inc_sub])
    names = sorted(p.name for p in found["files"])
    assert names == ["SSIS-001.mp4", "SSIS-004.mp4", "SSIS-005.mkv"]
    assert found["errors"] == []


# ---------------------------------------------------------------- stage 3: organizer end-to-end


def _organizer_env(avh, store, tmp_path, *, org=None, link_func=None, clock=None, title="中文标题",
                   tags=None, emby_refresh=None, file_resolver=None):
    incoming = tmp_path / "incoming"
    incomplete = incoming / "incomplete"
    library = tmp_path / "library"
    incoming.mkdir(parents=True, exist_ok=True)
    incomplete.mkdir(parents=True, exist_ok=True)
    library.mkdir(parents=True, exist_ok=True)
    clock = clock if clock is not None else [1_800_000_000.0]
    cover = _jpeg_solid(600, 900, (30, 120, 200))
    still = _jpeg_solid(640, 360, (120, 60, 180))
    image_calls = []

    def javdb_detail(number):
        return {
            "number": number, "id": "id" + re.sub(r"[^A-Za-z0-9]", "", number),
            "title": title, "origin_title": "日本語タイトル", "maker_name": "S1",
            "release_date": "2021-02-19", "duration": 147,
            "actors": [{"name": "葵つかさ"}],
            "tags": tags if tags is not None else ["中文字幕", "剧情"],
            "cover_url": "https://c0.jdbstatic.com/covers/ssis-001.jpg",
            "preview_images": [{"large_url": "https://c0.jdbstatic.com/previews/1.jpg"}],
        }

    scraper = avh.service.ScraperService(
        store, javdb_detail=javdb_detail, javdb_error=lambda number: "",
        http_transport=_bytes_transport({
            "covers/ssis-001.jpg": cover,
            "previews/1.jpg": still,
        }, image_calls), now=lambda: clock[0],
    )
    scraper.save_settings({"sources": ["javdb"], "max_stills": 2})
    refresh_calls = []

    def refresh():
        refresh_calls.append(True)
        return True

    org_obj = avh.organizer.Organizer(
        store, scraper, emby_refresh=emby_refresh or refresh, link_func=link_func,
        file_resolver=file_resolver, now=lambda: clock[0],
    )
    settings = {
        "enabled": True, "auto_from_downloads": False,
        "incoming_dirs": [str(incoming)], "incomplete_dirs": [str(incomplete)],
        "library_dir": str(library),
        "folder_template": "{number} {title}", "file_template": "{number} {title}",
        "mode": "hardlink", "move_enabled": False, "cross_device_policy": "fail",
        "conflict_policy": "skip", "settle_seconds": 1, "grace_seconds": 60,
        "routing_rules": [], "write_nfo": True, "write_poster": True, "write_extrafanart": True,
        "max_attempts": 3, "scan_interval_minutes": 10,
    }
    if org:
        settings.update(org)
    org_obj.save_settings(settings)
    return SimpleNamespace(
        org=org_obj, scraper=scraper, incoming=incoming, incomplete=incomplete, library=library,
        clock=clock, image_calls=image_calls, refresh_calls=refresh_calls,
    )


def _make_video(path, data=b"fake-video-bytes-1234567890"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_organizer_scan_hardlink_full_flow_and_boundaries(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path)
    org = env.org
    # 收件目录里的候选：正常视频、临时文件、未完成目录文件、字幕旁车
    video = _make_video(env.incoming / "SSIS-001-C.mp4")
    srt = env.incoming / "SSIS-001-C.srt"
    srt.write_text("subtitle-must-stay", encoding="utf-8")
    temp = _make_video(env.incoming / "SSIS-009.mp4.part")
    incomplete_video = _make_video(env.incomplete / "SSIS-008.mp4")

    # 第一次扫描：尚未稳定，不入队
    first = org.scan(now=env.clock[0])
    assert first["success"] is True and first["scanned"] == 1
    assert first["waitingCount"] == 1 and first["enqueuedCount"] == 0
    assert "SSIS-001-C.mp4" in first["waiting"][0]["path"]
    assert org.repository.job_counts()["queued"] == 0

    # 手工入队未完成/临时/越界/非视频都被拒绝
    assert org.enqueue_path(incomplete_video, now=env.clock[0])["error"] == "incomplete_dir"
    assert org.enqueue_path(temp, now=env.clock[0])["error"] == "unsupported_file"
    assert org.enqueue_path(tmp_path / "outside.mp4", now=env.clock[0])["error"] in ("outside_incoming", "missing_or_not_file")
    assert org.enqueue_path("relative/SSIS-001.mp4", now=env.clock[0])["error"] == "path_must_be_absolute"

    # settle 之后第二次扫描：稳定并入队
    env.clock[0] += 1
    second = org.scan(now=env.clock[0])
    assert second["stableCount"] == 1 and second["enqueuedCount"] == 1
    job_id = second["enqueued"][0]["jobId"]
    assert job_id and org.repository.job_counts()["queued"] == 1

    # 重复扫描：稳定但已入队（dedupe）
    third = org.scan(now=env.clock[0] + 2)
    assert third["enqueuedCount"] == 0 and third["enqueued"][0]["dedupe"] is True

    # 处理队列：默认硬链接，源文件保留
    env.clock[0] += 1
    summary = org.run_pending(limit=5, now=env.clock[0])
    assert summary["processed"] == 1 and summary["counts"] == {"done": 1}
    job = org.repository.job_get(job_id)
    assert job["state"] == "done" and job["reason"] == ""
    target_video = Path(job["target_path"])
    target_dir = Path(job["target_dir"])
    assert target_video.is_file()
    assert target_video.parent == env.library / "SSIS-001 中文标题"
    assert target_video.name == "SSIS-001 中文标题.mp4"
    assert os.path.samefile(video, target_video)  # 硬链接同一 inode
    assert video.exists() and srt.read_text(encoding="utf-8") == "subtitle-must-stay"
    # 整理器不搬运/删除字幕旁车；目标目录没有 .srt
    assert not list(target_dir.rglob("*.srt"))
    assert (target_dir / "SSIS-001 中文标题.nfo").is_file()
    assert (target_dir / "poster.jpg").is_file()
    assert (target_dir / "extrafanart" / "fanart1.jpg").is_file()
    # 封面 2:3 + 中字角标
    from PIL import Image
    with Image.open(target_dir / "poster.jpg") as img:
        assert img.size[0] * 3 == img.size[1] * 2
    result = job["result"]
    assert result["badge"]["applied"] is True
    assert result["files"]["extrafanart"] == ["extrafanart/fanart1.jpg"]
    assert result["embyRefresh"] is True
    assert env.refresh_calls == [True]
    ledger = org.repository.ledger_get_by_job(job_id)
    assert ledger["state"] == "done" and ledger["video_path"] == str(target_video)
    assert ledger["nfo_path"] == str(target_dir / "SSIS-001 中文标题.nfo")
    # 已完成后再次扫描/入队不重复处理
    env.clock[0] += 2
    rescan = org.scan(now=env.clock[0])
    assert rescan["enqueuedCount"] == 0 and rescan["enqueued"][0]["dedupe"] is True
    dup = org.enqueue_path(video, now=env.clock[0])
    assert dup["queued"] is False and dup["reason"] == "already_done"
    assert org.repository.job_counts()["done"] == 1 and org.repository.ledger_count() == 1

    # 状态接口
    status = org.status()
    assert status["success"] is True and status["counts"]["done"] == 1
    assert status["ledgerCount"] == 1 and status["pending"] == 0
    assert status["settings"]["mode"] == "hardlink"
    assert len(status["jobs"]) == 1


def test_organizer_routing_copy_move_and_recovery(avh, store, tmp_path):
    # 分流规则 + copy 模式：源保留，目标不同 inode 且内容一致
    env = _organizer_env(avh, store, tmp_path, org={
        "mode": "copy", "routing_rules": [
            {"when": {"zhsub": True}, "to": "中文字幕"},
            {"when": {"resolution": ["4K"]}, "to": "4K"},
        ],
    })
    org = env.org
    video = _make_video(env.incoming / "SSIS-001-C_4K.mp4")
    org.scan(now=env.clock[0])
    env.clock[0] += 1
    org.scan(now=env.clock[0])
    summary = org.run_pending(limit=5, now=env.clock[0])
    assert summary["counts"] == {"done": 1}
    done_job = org.repository.job_list(limit=1)[0]
    target = Path(done_job["target_path"])
    assert target.parent == env.library / "SSIS-001 中文标题" / "中文字幕"
    assert target.is_file() and video.is_file()
    assert not os.path.samefile(video, target)
    assert target.read_bytes() == video.read_bytes()
    assert done_job["mode"] == "copy"

    # 默认组合下 move 被配置校验拒绝
    with pytest.raises(avh.config.ConfigError):
        org.save_settings({"mode": "move"})


def test_organizer_move_crash_recovery_and_retry(avh, store, tmp_path, monkeypatch):
    env = _organizer_env(avh, store, tmp_path, org={
        "mode": "move", "move_enabled": True, "cross_device_policy": "fail", "max_attempts": 3,
    })
    org = env.org
    video = _make_video(env.incoming / "SSIS-001.mp4")
    res = org.enqueue_path(video, now=env.clock[0])
    assert res["queued"] is True
    job_id = res["job"]["id"]
    # 第一次运行：首次观察未稳定 -> waiting，不消耗重试次数
    first = org.run_pending(limit=5, now=env.clock[0])
    assert first["counts"] == {"waiting": 1}
    job = org.repository.job_get(job_id)
    assert job["state"] == "waiting" and job["reason"] == "settling" and job["attempts"] == 0

    # 稳定后执行：移动视频成功，但模拟 NFO 写入失败 -> 进入重试队列，源已移到目标
    env.clock[0] += 1
    real_writer = avh.writer.MetadataWriter

    class FailingWriter:
        def __init__(self, *args, **kwargs):
            pass

        def write(self, *args, **kwargs):
            return {"success": False, "error": "nfo_write_failed", "message": "磁盘只读模拟",
                    "files": {}, "written": [], "conflicts": [], "errors": ["nfo:write_failed:OSError"],
                    "warnings": [], "badge": {}, "stills": {}}

    monkeypatch.setattr(avh.writer, "MetadataWriter", FailingWriter)
    second = org.run_pending(limit=5, now=env.clock[0])
    assert second["counts"] == {"queued": 1}
    job = org.repository.job_get(job_id)
    assert job["state"] == "queued" and "writer:nfo_write_failed" in job["reason"]
    assert job["attempts"] == 1 and job["next_retry_at"] > env.clock[0]
    ledger = org.repository.ledger_get_by_job(job_id)
    target = Path(ledger["video_path"])
    assert ledger["state"] == "video_placed"
    assert target.is_file() and not video.exists()  # 移动已发生，恢复时不得重复搬运
    target_identity_before = target.stat()

    # 模拟进程在重试前被中断：租约过期的 running 被恢复为 queued
    org.repository.update_job(job_id, {"state": "running", "lease_until": env.clock[0] - 1})
    assert org.recover_stale(now=env.clock[0]) == 1
    assert org.repository.job_get(job_id)["state"] == "queued"

    # 恢复 writer 后推进时钟重试：通过台账识别已移动的目标，跳过搬运直接补元数据
    monkeypatch.setattr(avh.writer, "MetadataWriter", real_writer)
    env.clock[0] += 3600
    third = org.run_pending(limit=5, now=env.clock[0])
    assert third["counts"] == {"done": 1}
    job = org.repository.job_get(job_id)
    assert job["state"] == "done" and job["finished_at"] == env.clock[0]
    target_after = Path(job["target_path"])
    assert target_after == target and target_after.is_file() and not video.exists()
    stat_after = target_after.stat()
    assert (stat_after.st_dev, stat_after.st_ino, stat_after.st_size) == (
        target_identity_before.st_dev, target_identity_before.st_ino, target_identity_before.st_size)
    assert (target.parent / "SSIS-001 中文标题.nfo").is_file()
    assert org.repository.ledger_get_by_job(job_id)["state"] == "done"
    # 重试次数与取消/重试接口
    cancel = org.cancel_job(job_id)
    assert cancel["success"] is False  # 已完成不能取消
    retry = org.retry_job(job_id)
    assert retry["success"] is False


def test_organizer_wash_boundary_auto_grace_and_cancel_retry(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path, org={"auto_from_downloads": True})
    org = env.org
    video = _make_video(env.incoming / "SSIS-001.mp4")
    # 自动整理关闭时无操作
    org.save_settings({"auto_from_downloads": False})
    off = org.enqueue_from_download_entry({"number": "SSIS-001", "savePath": str(video),
                                           "finished_at": "2027-01-02 10:00:00"})
    assert off["queued"] is False and off["reason"] == "auto_disabled"
    # 洗版条目（merge/replace）一律跳过，不重复处理
    org.save_settings({"auto_from_downloads": True})
    for mode in ("merge", "replace"):
        wash = org.enqueue_from_download_entry({"number": "SSIS-001", "savePath": str(video),
                                                "wash_mode": mode, "finished_at": "2027-01-02 10:00:00"})
        assert wash["queued"] is False and wash["reason"] == "wash_delegated"
    assert org.repository.job_counts()["queued"] == 0
    # 正常完成条目：入队并受 grace 宽限期约束
    env.clock[0] = 1_800_000_000.0
    queued = org.enqueue_from_download_entry({
        "number": "SSIS-001", "savePath": str(video), "finished_at": time_text(env.clock[0]),
    })
    assert queued["queued"] is True
    job_id = queued["results"][0]["job"]["id"]
    run1 = org.run_pending(limit=5, now=env.clock[0])
    assert run1["counts"] == {"waiting": 1}
    job = org.repository.job_get(job_id)
    assert job["state"] == "waiting" and job["reason"] == "grace_period"
    assert job["attempts"] == 0 and job["next_retry_at"] == env.clock[0] + 60
    # 宽限期中间不领取
    assert org.run_pending(limit=5, now=env.clock[0] + 30)["processed"] == 0
    # 宽限期满且保持稳定 -> 完成
    env.clock[0] += 60
    run2 = org.run_pending(limit=5, now=env.clock[0])
    assert run2["counts"] == {"done": 1}
    assert org.repository.job_get(job_id)["state"] == "done"

    # 取消与重试：新建一个等待任务，取消后不能处理，retry 重新入队
    video2 = _make_video(env.incoming / "MIDV-946.mp4")
    queued2 = org.enqueue_path(video2, now=env.clock[0])
    job2 = queued2["job"]["id"]
    canceled = org.cancel_job(job2, now=env.clock[0])
    assert canceled["success"] is True and canceled["job"]["state"] == "canceled"
    assert org.run_pending(limit=5, now=env.clock[0])["processed"] == 0
    retried = org.retry_job(job2, now=env.clock[0])
    assert retried["success"] is True and retried["job"]["state"] == "queued"
    assert retried["job"]["attempts"] == 0
    assert org.repository.job_counts()["canceled"] == 0


def time_text(stamp):
    return __import__("time").strftime("%Y-%m-%d %H:%M:%S", __import__("time").localtime(stamp))


def test_organizer_recovery_finishes_cross_device_move_copying_state(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path, org={
        "mode": "move", "move_enabled": True, "cross_device_policy": "move",
    })
    org = env.org
    video = _make_video(env.incoming / "SSIS-010.mp4", b"recover-move-content")
    enqueued = org.enqueue_path(video, now=env.clock[0])
    job_id = enqueued["job"]["id"]
    src_id = avh.detect.file_identity(video)
    target_dir = env.library / "SSIS-010 中文标题"
    target_dir.mkdir(parents=True)
    target = target_dir / "SSIS-010 中文标题.mp4"
    target.write_bytes(video.read_bytes())
    tgt_id = avh.detect.file_identity(target)
    org.repository.ledger_create(
        job_id, number_key="SSIS10", number="SSIS-010", source_path=str(video),
        source_identity=src_id, target_dir=str(target_dir), video_path=str(target),
        mode="move", state="copying", now=env.clock[0],
    )
    org.repository.ledger_update(job_id, state="copying", video_identity=tgt_id, now=env.clock[0])
    org.repository.update_job(job_id, {"source_identity_json": avh.organizer._json(src_id)})
    # 模拟「目标已复制、台账已记 copying、源尚未删除」时进程中断后恢复
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"done": 1}
    job = org.repository.job_get(job_id)
    assert job["state"] == "done"
    assert not video.exists() and target.read_bytes() == b"recover-move-content"
    ledger = org.repository.ledger_get_by_job(job_id)
    assert ledger["state"] == "done" and ledger["video_path"] == str(target)
    assert (target_dir / "SSIS-010 中文标题.nfo").is_file()


def test_organizer_target_conflict_and_metadata_conflict(avh, store, tmp_path):
    # 目标同名视频已存在且不是本任务拥有的文件：默认 skip -> skipped，绝不覆盖
    env = _organizer_env(avh, store, tmp_path, org={"conflict_policy": "skip"})
    org = env.org
    video = _make_video(env.incoming / "SSIS-001.mp4")
    target_dir = env.library / "SSIS-001 中文标题"
    target_dir.mkdir(parents=True)
    existing = target_dir / "SSIS-001 中文标题.mp4"
    existing.write_bytes(b"USER EXISTING VIDEO")
    org.scan(now=env.clock[0])
    env.clock[0] += 1
    org.scan(now=env.clock[0])
    env.clock[0] += 1
    summary = org.run_pending(limit=5, now=env.clock[0])
    assert summary["counts"] == {"skipped": 1}
    job = org.repository.job_by_source(str(video))
    assert job["reason"] == "target_conflict"
    assert existing.read_bytes() == b"USER EXISTING VIDEO"
    assert video.exists()
    # 同一冲突在 conflict_policy=fail 下为 failed
    env.org.save_settings({"conflict_policy": "fail"})
    retried = org.retry_job(job["id"], now=env.clock[0])
    assert retried["success"] is True
    env.clock[0] += 1
    summary2 = org.run_pending(limit=5, now=env.clock[0])
    assert summary2["counts"] == {"failed": 1}
    assert org.repository.job_get(job["id"])["reason"] == "target_conflict"
    assert existing.read_bytes() == b"USER EXISTING VIDEO"

    # 元数据冲突：目标目录存在未知同名 NFO，视频已链接/放置但任务停在 metadata_conflict
    env2 = _organizer_env(avh, store, tmp_path / "second", org={"conflict_policy": "fail"})
    org2 = env2.org
    video2 = _make_video(env2.incoming / "SSIS-002.mp4")
    meta_dir = env2.library / "SSIS-002 中文标题"
    meta_dir.mkdir(parents=True)
    user_nfo = meta_dir / "SSIS-002 中文标题.nfo"
    user_nfo.write_text("USER NFO", encoding="utf-8")
    org2.scan(now=env2.clock[0])
    env2.clock[0] += 1
    org2.scan(now=env2.clock[0])
    env2.clock[0] += 1
    result = org2.run_pending(limit=5, now=env2.clock[0])
    assert result["counts"] == {"failed": 1}
    job2 = org2.repository.job_by_source(str(video2))
    assert job2["reason"] == "metadata_conflict"
    assert user_nfo.read_text(encoding="utf-8") == "USER NFO"
    assert video2.exists()  # 硬链接模式源未被删除
    ledger2 = org2.repository.ledger_get_by_job(job2["id"])
    assert ledger2["state"] == "video_placed" and Path(ledger2["video_path"]).is_file()
    assert not (meta_dir / "poster.jpg").exists()  # conflict_policy=fail 预检后不写任何元数据


def test_organizer_cross_device_policy(avh, store, tmp_path):
    # 跨盘硬链接失败（EXDEV）：默认 fail，不静默移动
    def exdev_link(src, dst):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    env = _organizer_env(avh, store, tmp_path / "fail", link_func=exdev_link, org={
        "mode": "hardlink", "cross_device_policy": "fail",
    })
    org = env.org
    video = _make_video(env.incoming / "SSIS-001.mp4")
    org.scan(now=env.clock[0]); env.clock[0] += 1; org.scan(now=env.clock[0]); env.clock[0] += 1
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"failed": 1}
    job = org.repository.job_by_source(str(video))
    assert job["reason"] == "cross_device"
    target = env.library / "SSIS-001 中文标题" / "SSIS-001 中文标题.mp4"
    assert not target.exists() and video.exists()

    # cross_device_policy=copy：保留源文件、复制到目标并完成
    env2 = _organizer_env(avh, store, tmp_path / "copy", link_func=exdev_link, org={
        "mode": "hardlink", "cross_device_policy": "copy",
    })
    org2 = env2.org
    video2 = _make_video(env2.incoming / "SSIS-002.mp4")
    org2.scan(now=env2.clock[0]); env2.clock[0] += 1; org2.scan(now=env2.clock[0]); env2.clock[0] += 1
    res2 = org2.run_pending(limit=5, now=env2.clock[0])
    assert res2["counts"] == {"done": 1}
    job2 = org2.repository.job_by_source(str(video2))
    assert job2["mode"] == "copy"
    assert video2.exists() and Path(job2["target_path"]).read_bytes() == video2.read_bytes()

    # move + move_enabled + cross_device_policy=move：显式跨盘移动（复制后删除源）
    env3 = _organizer_env(avh, store, tmp_path / "move", link_func=exdev_link, org={
        "mode": "move", "move_enabled": True, "cross_device_policy": "move",
    })
    org3 = env3.org
    video3 = _make_video(env3.incoming / "SSIS-003.mp4")
    org3.scan(now=env3.clock[0]); env3.clock[0] += 1; org3.scan(now=env3.clock[0]); env3.clock[0] += 1
    res3 = org3.run_pending(limit=5, now=env3.clock[0])
    assert res3["counts"] == {"done": 1}
    job3 = org3.repository.job_by_source(str(video3))
    assert not video3.exists()
    assert Path(job3["target_path"]).is_file()
    assert org3.repository.ledger_get_by_job(job3["id"])["state"] == "done"


def test_organizer_filename_zh_marker_draws_badge_without_metadata_tag(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path, tags=["剧情"])  # 元数据不含中文字幕标签
    org = env.org
    video = _make_video(env.incoming / "SSIS-020-C.mp4")
    org.scan(now=env.clock[0]); env.clock[0] += 1; org.scan(now=env.clock[0]); env.clock[0] += 1
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"done": 1}
    job = org.repository.job_by_source(str(video))
    assert job["state"] == "done"
    assert job["result"]["badge"]["applied"] is True
    target_dir = Path(job["target_dir"])
    assert target_dir.name == "SSIS-020 中文标题" or "SSIS-020" in str(target_dir)
    assert (target_dir / "poster.jpg").is_file()


def test_auto_hook_shared_directory_mismatch_and_single_dir(avh, store, tmp_path):
    resolved = []
    env = _organizer_env(avh, store, tmp_path, org={"auto_from_downloads": True},
                         file_resolver=lambda entry: [str(p) for p in resolved])
    org = env.org
    shared = env.incoming / "shared"
    shared.mkdir(parents=True)
    matching = _make_video(shared / "SSIS-021.mp4")
    other = _make_video(shared / "MIDV-946.mp4")
    unparseable = _make_video(shared / "abcdefghijklmnop.mp4")
    nested = _make_video(shared / "nested" / "SSIS-021.mkv")
    stamp = time_text(env.clock[0])

    # savePath 是共享目录：只接受按种子 hash 解析器返回的所属文件
    resolved[:] = [matching]
    res = org.enqueue_from_download_entry({
        "number": "SSIS-021", "hash": "a" * 40, "savePath": str(shared), "finished_at": stamp,
    })
    assert res["queued"] is True and len(res["results"]) == 1
    assert org.repository.job_by_source(str(matching)) is not None
    assert org.repository.job_by_source(str(other)) is None
    assert org.repository.job_by_source(str(unparseable)) is None
    assert org.repository.job_by_source(str(nested)) is None

    # 解析器返回的是目录里其它番号文件：与条目番号不匹配，安全跳过
    resolved[:] = [other]
    wrong_resolved = org.enqueue_from_download_entry({
        "number": "SSIS-024", "hash": "b" * 40, "savePath": str(shared), "finished_at": stamp,
    })
    assert wrong_resolved["queued"] is False and wrong_resolved["reason"] == "download_files_unverified"
    assert org.repository.job_by_source(str(other)) is None

    # 没有解析器时目录 savePath 无法按 hash 核实归属：跳过而不是猜测
    no_resolver = avh.organizer.Organizer(store, env.scraper, now=lambda: env.clock[0])
    unverified = no_resolver.enqueue_from_download_entry({
        "number": "SSIS-021", "hash": "c" * 40, "savePath": str(shared), "finished_at": stamp,
    })
    assert unverified["queued"] is False and unverified["reason"] == "download_files_unverified"

    # 文件名番号与条目番号不一致：跳过而不是按 hint 误整理
    mismatch = org.enqueue_from_download_entry({
        "number": "SSIS-022", "savePath": str(matching), "finished_at": stamp,
    })
    assert mismatch["queued"] is False and mismatch["reason"] == "number_mismatch"
    # 单个文件路径且文件名无番号但条目有番号提示：按该条目入队
    odd = _make_video(env.incoming / "abcdefghijklmnop.mp4")
    single = org.enqueue_from_download_entry({
        "number": "SSIS-023", "savePath": str(odd), "finished_at": stamp,
    })
    assert single["queued"] is True
    job = org.repository.job_by_source(str(odd))
    assert job is not None and job["number_key"] == "SSIS23"


def test_scan_and_enqueue_exclude_active_download_and_wash_occupancy(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path)
    org = env.org
    active = _make_video(env.incoming / "SSIS-030.mp4")
    wash = _make_video(env.incoming / "SSIS-031.mp4")
    store.kv_set("queue", [
        {"number": "SSIS-030", "state": "down", "savePath": str(env.incoming)},
        {"number": "SSIS-031", "state": "down", "wash_mode": "replace",
         "replace_old_paths": [str(wash)], "savePath": str(env.incoming)},
        {"number": "SSIS-032", "state": "canceled", "savePath": str(env.incoming)},
    ])
    r1 = org.scan(now=env.clock[0])
    env.clock[0] += 1
    r2 = org.scan(now=env.clock[0])
    blocked = {item["path"]: item["reason"] for item in r2.get("blocked", [])}
    assert blocked.get(str(active)) == "active_download"
    assert blocked.get(str(wash)) == "wash_occupied"
    assert r2["enqueuedCount"] == 0
    assert org.enqueue_path(active, now=env.clock[0])["error"] == "active_download"
    assert org.enqueue_path(wash, now=env.clock[0])["error"] == "wash_occupied"
    # 已取消条目不再占用
    canceled = _make_video(env.incoming / "SSIS-032.mp4")
    env.clock[0] += 1
    r3 = org.scan(now=env.clock[0], enqueue=False)
    assert all(item["path"] != str(canceled) for item in r3.get("blocked", []))
    # 队列清空后可正常入队
    store.kv_set("queue", [])
    env.clock[0] += 1
    r4 = org.scan(now=env.clock[0])
    env.clock[0] += 1
    r5 = org.scan(now=env.clock[0])
    # canceled 在 r3 已开始观察，可能在 r4 先入队；汇总两次入队结果即可
    assert r4["enqueuedCount"] + r5["enqueuedCount"] == 3
    enqueued_paths = {item["path"] for item in (*r4["enqueued"], *r5["enqueued"]) if item["queued"]}
    assert enqueued_paths == {str(active), str(wash), str(canceled)}


def test_recovery_move_requires_current_move_authorization(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path, org={
        "mode": "move", "move_enabled": True, "cross_device_policy": "move",
    })
    org = env.org
    video = _make_video(env.incoming / "SSIS-033.mp4", b"move-auth-content")
    job_id = org.enqueue_path(video, now=env.clock[0])["job"]["id"]
    src_id = avh.detect.file_identity(video)
    target_dir = env.library / "SSIS-033 中文标题"
    target_dir.mkdir(parents=True)
    target = target_dir / "SSIS-033 中文标题.mp4"
    target.write_bytes(video.read_bytes())
    tgt_id = avh.detect.file_identity(target)
    org.repository.ledger_create(
        job_id, number_key="SSIS33", number="SSIS-033", source_path=str(video),
        source_identity=src_id, target_dir=str(target_dir), video_path=str(target),
        mode="move", state="copying", now=env.clock[0],
    )
    org.repository.ledger_update(job_id, state="copying", video_identity=tgt_id, now=env.clock[0])
    # 用户已把模式改回安全默认（不再授权移动）：恢复不得删除源文件
    org.save_settings({"mode": "copy", "move_enabled": False, "cross_device_policy": "fail"})
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"failed": 1}
    job = org.repository.job_get(job_id)
    assert job["reason"] == "move_not_authorized"
    assert video.exists() and video.read_bytes() == b"move-auth-content"
    assert target.exists() and target.read_bytes() == b"move-auth-content"
    assert org.repository.ledger_get_by_job(job_id)["state"] == "copying"


def test_normal_move_aborts_if_source_or_target_replaced_after_link(avh, store, tmp_path):
    # 源在 link 之后被替换：samefile 失败，不删源
    def sneaky_source(src, dst):
        os.link(src, dst)
        os.unlink(src)
        Path(src).write_bytes(b"replacement-source-content-longer")

    env = _organizer_env(avh, store, tmp_path / "source-replaced", link_func=sneaky_source, org={
        "mode": "move", "move_enabled": True, "cross_device_policy": "fail",
    })
    org = env.org
    video = _make_video(env.incoming / "SSIS-034.mp4", b"original-content")
    org.scan(now=env.clock[0]); env.clock[0] += 1; org.scan(now=env.clock[0]); env.clock[0] += 1
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"failed": 1}
    job = org.repository.job_by_source(str(video))
    assert job["reason"] == "move_target_changed"
    # 被替换后的新源文件绝不能被删除；目标仍是旧内容
    assert video.exists() and video.read_bytes() == b"replacement-source-content-longer"
    target = env.library / "SSIS-034 中文标题" / "SSIS-034 中文标题.mp4"
    assert target.exists() and target.read_bytes() == b"original-content"
    ledger = org.repository.ledger_get_by_job(job["id"])
    assert ledger["state"] == "placing" and ledger["video_identity"] == {}

    # 目标在 link 之后被替换：同样必须在删源前中止
    def sneaky_target(src, dst):
        os.link(src, dst)
        os.unlink(dst)
        Path(dst).write_bytes(b"replaced-target-content")

    env2 = _organizer_env(avh, store, tmp_path / "target-replaced", link_func=sneaky_target, org={
        "mode": "move", "move_enabled": True, "cross_device_policy": "fail",
    })
    org2 = env2.org
    video2 = _make_video(env2.incoming / "SSIS-035.mp4", b"original-content-2")
    org2.scan(now=env2.clock[0]); env2.clock[0] += 1; org2.scan(now=env2.clock[0]); env2.clock[0] += 1
    res2 = org2.run_pending(limit=5, now=env2.clock[0])
    assert res2["counts"] == {"failed": 1}
    job2 = org2.repository.job_by_source(str(video2))
    assert job2["reason"] == "move_target_changed"
    assert video2.exists() and video2.read_bytes() == b"original-content-2"
    target2 = env2.library / "SSIS-035 中文标题" / "SSIS-035 中文标题.mp4"
    assert target2.exists() and target2.read_bytes() == b"replaced-target-content"
    assert org2.repository.ledger_get_by_job(job2["id"])["state"] == "placing"


def test_symlinked_parent_cannot_escape_incoming(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    real = _make_video(outside / "SSIS-040.mp4")
    link_dir = env.incoming / "linkdir"
    try:
        link_dir.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境不允许创建目录符号链接")
    fake_path = link_dir / "SSIS-040.mp4"
    det = avh.detect.detect_completion(
        fake_path, incoming_dirs=[str(env.incoming)], incomplete_dirs=[str(env.incomplete)],
        now=env.clock[0], settle_seconds=1,
    )
    assert det["state"] == "quarantine" and det["reason"] == "resolved_outside_incoming"
    res = env.org.enqueue_path(fake_path, now=env.clock[0])
    assert res["queued"] is False and res["error"] == "outside_incoming"
    scan = env.org.scan(now=env.clock[0])
    assert scan["scanned"] == 0


def test_organizer_source_changed_after_enqueue_is_stopped_and_manual_retry_refreshes(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path)
    org = env.org
    calls = []
    original_detail = env.scraper._javdb_detail

    def counting_detail(number):
        calls.append(number)
        return original_detail(number)

    env.scraper._javdb_detail = counting_detail
    video = _make_video(env.incoming / "SSIS-060.mp4", b"original-enqueue-content")
    queued = org.enqueue_path(video, now=env.clock[0])
    job_id = queued["job"]["id"]
    # 入队后、首次执行前文件被替换：停止任务，不刮削、不放置/删除替换后的文件
    env.clock[0] += 5
    video.write_bytes(b"replacement-after-enqueue-longer")
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"failed": 1}
    job = org.repository.job_get(job_id)
    assert job["reason"] == "source_changed_since_enqueue"
    assert calls == []
    assert video.exists() and video.read_bytes() == b"replacement-after-enqueue-longer"
    assert not (env.library / "SSIS-060 中文标题").exists()
    # 人工确认后重试：刷新入队身份，重新经过稳定性观察后正常整理新文件
    retried = org.retry_job(job_id, now=env.clock[0])
    assert retried["success"] is True
    assert org.repository.job_get(job_id)["source_identity_json"] != "{}"
    env.clock[0] += 1
    assert org.run_pending(limit=5, now=env.clock[0])["counts"] == {"waiting": 1}
    env.clock[0] += 1
    done = org.run_pending(limit=5, now=env.clock[0])
    assert done["counts"] == {"done": 1}
    target = Path(org.repository.job_get(job_id)["target_path"])
    assert target.read_bytes() == b"replacement-after-enqueue-longer"
    assert calls == ["SSIS-060"]


def test_organizer_waits_when_occupancy_appears_after_enqueue(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path)
    org = env.org
    calls = []
    original_detail = env.scraper._javdb_detail

    def counting_detail(number):
        calls.append(number)
        return original_detail(number)

    env.scraper._javdb_detail = counting_detail
    video = _make_video(env.incoming / "SSIS-061.mp4")
    job_id = org.enqueue_path(video, now=env.clock[0])["job"]["id"]
    # 等待期间该番号出现活动下载 / 洗版占用：稳定后也不得进入刮削/放置，状态回到 waiting
    store.kv_set("queue", [{"number": "SSIS-061", "state": "down", "wash_mode": "replace",
                            "savePath": str(env.incoming)}])
    org.run_pending(limit=5, now=env.clock[0])  # 首次观察 -> settling
    env.clock[0] += 1
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"waiting": 1}
    job = org.repository.job_get(job_id)
    assert job["state"] == "waiting" and job["reason"] == "wash_occupied"
    assert job["attempts"] == 0 and calls == []
    target = env.library / "SSIS-061 中文标题" / "SSIS-061 中文标题.mp4"
    assert not target.exists() and video.exists()
    # 占用解除且等待到期后正常完成
    store.kv_set("queue", [])
    env.clock[0] += 61
    done = org.run_pending(limit=5, now=env.clock[0])
    assert done["counts"] == {"done": 1}
    assert target.exists() and os.path.samefile(video, target) and calls == ["SSIS-061"]
    # 占用状态读取失败（fail closed）同样只等待，不放置
    video2 = _make_video(env.incoming / "SSIS-062.mp4")
    job2 = org.enqueue_path(video2, now=env.clock[0])["job"]["id"]
    org._blocked_provider = lambda: (_ for _ in ()).throw(RuntimeError("queue unreadable"))
    env.clock[0] += 2
    res2 = org.run_pending(limit=5, now=env.clock[0])
    # 首次观察可能先回到 settling；推进再跑一次必然命中 fail-closed 等待
    env.clock[0] += 2
    res3 = org.run_pending(limit=5, now=env.clock[0])
    state2 = org.repository.job_get(job2)
    assert state2["state"] == "waiting" and state2["reason"] == "blocked_state_unavailable"
    assert not (env.library / "SSIS-062 中文标题" / "SSIS-062 中文标题.mp4").exists()


def test_organizer_no_scrape_while_waiting_and_state_api(avh, store, tmp_path):
    env = _organizer_env(avh, store, tmp_path)
    org = env.org
    calls = []
    original_detail = env.scraper._javdb_detail

    def counting_detail(number):
        calls.append(number)
        return original_detail(number)

    env.scraper._javdb_detail = counting_detail
    video = _make_video(env.incoming / "SSIS-001.mp4")
    job_id = org.enqueue_path(video, now=env.clock[0])["job"]["id"]
    # 等待 settle 期间不发起刮削请求
    res = org.run_pending(limit=5, now=env.clock[0])
    assert res["counts"] == {"waiting": 1} and calls == []
    env.clock[0] += 1
    res2 = org.run_pending(limit=5, now=env.clock[0])
    assert res2["counts"] == {"done": 1} and calls == ["SSIS-001"]
    status = org.status()
    assert status["success"] is True and status["counts"]["done"] == 1
    assert status["settings"]["auto_from_downloads"] is False
    with pytest.raises(avh.config.ConfigError):
        org.save_settings({"folder_template": "{title}"})
    # 未知 job 的取消/重试返回明确错误
    assert org.cancel_job("missing")["error"] == "not_found"
    assert org.retry_job("missing")["error"] == "not_found"
