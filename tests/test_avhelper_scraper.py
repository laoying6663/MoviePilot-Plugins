"""阶段 1：AVHelper 刮削核心离线单测（全部使用合成 fixture / 进程内假传输，不访问网络）。"""
from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins.v3" / "avhelper"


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
    assert calls[0]["headers"].get("Cookie") == "age_check_done=1"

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
        "r18", "error", latency_ms=5, http_status=502, error="HTTP 502 token=secret123"))
    agg = avh.aggregator.MetadataAggregator(repo, {"r18": bad, "javbus": good}, now=lambda: clock[0])
    settings = avh.config.normalize_settings({"sources": ["r18", "javbus"]})
    result = agg.scrape("SSIS-001", settings)
    assert result["success"] is True and result["partial"] is True
    assert result["meta"]["title"] == "中文标题"
    status = {item["source"]: item for item in result["sources"]}
    assert status["r18"]["status"] == "error" and "secret123" not in status["r18"]["error"]
    assert status["javbus"]["status"] == "ok"
    health = repo.health_get("r18")
    assert health["error_count"] == 1 and health["consecutive_failures"] == 1
    assert "secret123" not in health["last_error"]
    assert repo.source_cache_get("r18", "SSIS1", clock[0]) is None
    # 缓存里也只有成功结果（且错误摘要已脱敏）
    cached = store.kv_get if False else None
    assert "secret123" not in str(repo.meta_cache_get("SSIS1", clock[0]))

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
        raise RuntimeError("proxy http://user:supersecret@proxy:8080 failed token=abc123")

    failed = http.HttpClient(transport=boom).get("https://r18.dev/x", allowed_hosts=("r18.dev",))
    assert "supersecret" not in failed.error and "user" not in failed.error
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
