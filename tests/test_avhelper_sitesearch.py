"""Offline checks for AVHelper NicePT / PTTime site adapters.

All HTML fixtures are synthetic. No test performs network I/O: the searcher's
HTTP client is replaced by an in-process fake.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITESEARCH_PATH = ROOT / "plugins.v3" / "avhelperselfuse" / "sitesearch.py"


def _load_sitesearch():
    spec = importlib.util.spec_from_file_location("avhelper_sitesearch_test", SITESEARCH_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


sitesearch = _load_sitesearch()


NICEPT_HTML = """
<html><body>
<table class="torrents" width="100%">
  <tr>
    <td class="colhead">类型</td>
    <td class="colhead">标题</td>
    <td class="colhead"><img class="comments" alt="Comments"></td>
    <td class="colhead"><img class="time" alt="Time"></td>
    <td class="colhead"><img class="size" alt="Size"></td>
    <td class="colhead"><img class="seeders" alt="Seeders"></td>
    <td class="colhead"><img class="leechers" alt="Leechers"></td>
    <td class="colhead"><img class="snatched" alt="Snatched"></td>
  </tr>
  <tr>
    <td class="rowfollow"><a href="?cat=500"><img alt="日本有码" title="日本有码" src="cat.png"></a></td>
    <td class="embedded">
      <table class="torrentname">
        <tr>
          <td class="embedded">
            <a title="SSIS-001 女優名 1080p【日本】【有码】" href="details.php?id=1001&hit=1"><b>SSIS-001 女優名 1080p【日本】【有码】</b></a>
            <br>
            <font class="subtitle">女优名 中文标题 1080p 中文字幕</font>
            <img class="hitandrun" alt="H&amp;R" src="hr.png">
            <img class="pro_free" alt="Free" src="free.png">
          </td>
          <td class="embedded"><a href="download.php?id=1001"><img alt="download" src="dl.png"></a></td>
        </tr>
      </table>
    </td>
    <td class="rowfollow">3</td>
    <td class="rowfollow"><span title="2027-01-02 10:00:00">1 小时前</span></td>
    <td class="rowfollow">5.25<br>GB</td>
    <td class="rowfollow"><b><a href="details.php?id=1001&seeders=1#seeders">42</a></b></td>
    <td class="rowfollow"><b><a href="details.php?id=1001&leechers=1#leechers">7</a></b></td>
    <td class="rowfollow"><a href="viewsnatches.php?id=1001">12</a></td>
  </tr>
  <tr>
    <td class="rowfollow"><a href="?cat=401"><img alt="日本无码" title="日本无码" src="cat.png"></a></td>
    <td class="embedded">
      <table class="torrentname">
        <tr>
          <td class="embedded">
            <a href="details.php?id=1002"><b>MIDE-999 副标题二</b></a>
            <br>
            <span>中文副标题二</span>
            <img class="pro_50pctdown" alt="50%" src="half.png">
          </td>
          <td class="embedded"><a href="download.php?id=1002"><img alt="download" src="dl.png"></a></td>
        </tr>
      </table>
    </td>
    <td class="rowfollow">0</td>
    <td class="rowfollow">2027-01-02 08:30:00</td>
    <td class="rowfollow">1.50<br>GB</td>
    <td class="rowfollow"><b>8</b></td>
    <td class="rowfollow"><b>1</b></td>
    <td class="rowfollow">2</td>
  </tr>
</table>
<a href="?page=0&sort=4&type=desc">1-50</a>
<a href="?page=1&sort=4&type=desc">51-100</a>
</body></html>
"""

PTTIME_SPLIT_HTML = """
<html><body>
<table class="torrents">
  <tr>
    <td class="colhead">类型</td>
    <td class="colhead">标题</td>
    <td class="colhead">时间</td>
  </tr>
  <tr data="2001">
    <td class="rowfollow"><a href="?cat=441"><span class="category">9kg-Sex(骑兵/有码)</span></a></td>
    <td class="embedded">
      <table class="torrentname">
        <tr>
          <td class="embedded">
            <a title="SONE-833 测试标题" href="details.php?id=2001"><b>SONE-833 测试标题</b></a>
            <br><font>副标题 中文字幕</font>
            <font class="promotion halfdown">50%</font>
            <span class="tags zz">中字</span>
          </td>
          <td class="embedded"><a href="download.php?id=2001&amp;passkey=abc"><img alt="download"></a></td>
        </tr>
      </table>
    </td>
  </tr>
  <tr>
    <td class="rowfollow dn">0</td>
    <td class="rowfollow"><span title="2027-01-02 09:30:00">30 分钟前</span></td>
    <td class="rowfollow">9.50<br>GB</td>
    <td class="rowfollow"><b><a href="details.php?id=2001&seeders=1#seeders">7</a></b></td>
    <td class="rowfollow">2</td>
    <td class="rowfollow">1</td>
  </tr>
  <tr>
    <td class="colhead" colspan="9"><a href="?page=1&sort=4&type=desc">下一页</a></td>
  </tr>
</table>
</body></html>
"""

PTTIME_CLASSIC_HTML = """
<html><body>
<table class="torrents">
  <tr>
    <td class="colhead">类型</td>
    <td class="colhead">标题</td>
    <td class="colhead">评论</td>
    <td class="colhead">下载</td>
    <td class="colhead"><img class="time" alt="Time"></td>
    <td class="colhead"><img class="size" alt="Size"></td>
    <td class="colhead"><img class="seeders" alt="Seeders"></td>
    <td class="colhead"><img class="leechers" alt="Leechers"></td>
    <td class="colhead"><img class="snatched" alt="Snatched"></td>
  </tr>
  <tr>
    <td class="rowfollow"><a href="?cat=440"><img alt="9kg-AV" title="9kg-AV" src="cat.png"></a></td>
    <td class="embedded">
      <table class="torrentname">
        <tr>
          <td class="embedded">
            <a title="ABP-123 无码版" href="details.php?id=3001"><b>ABP-123 无码版</b></a>
            <br><font>女优名 4K 中字</font>
            <font class="promotion twoupfree">2X免费</font>
          </td>
          <td class="embedded"><a href="download.php?id=3001"><img alt="download"></a></td>
        </tr>
      </table>
    </td>
    <td class="rowfollow">1</td>
    <td class="rowfollow"><a href="download.php?id=3001">下载</a></td>
    <td class="rowfollow"><span title="2027-01-02 07:00:00">3 小时前</span></td>
    <td class="rowfollow">12.00<br>GB</td>
    <td class="rowfollow">15</td>
    <td class="rowfollow">4</td>
    <td class="rowfollow">6</td>
  </tr>
</table>
</body></html>
"""

LOGIN_HTML = """
<html><body><div class="cookies-note">错误:该页面必须在登录后才能访问</div>
<form method="post" action="takelogin.php"><input name="username"><input type="password" name="password"></form></body></html>
"""


class FakeResponse:
    def __init__(self, status_code=200, text="", content=b"", json_data=None):
        self.status_code = status_code
        self.text = text
        self.content = content
        self._json = json_data

    def json(self):
        return self._json


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get_res(self, url=None, raise_exception=False, **kwargs):
        self.calls.append(("get", url, kwargs))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response

    def post_res(self, url=None, raise_exception=False, **kwargs):
        self.calls.append(("post", url, kwargs))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _wire(monkeypatch, client):
    searcher = sitesearch.SiteSearcher(chain=None, proxy="")
    seen = {}

    def fake_http(self, headers=None, site=None, cookies=None):
        seen["headers"] = headers
        seen["site"] = site
        seen["cookies"] = cookies
        return client

    monkeypatch.setattr(sitesearch.SiteSearcher, "_http", fake_http)
    return searcher, seen


def test_detect_adapter_and_labels():
    assert sitesearch.detect_adapter({"domain": "nicept.net"}) == sitesearch.ADAPTER_NICEPT
    assert sitesearch.detect_adapter({"url": "https://www.nicept.net/"}) == sitesearch.ADAPTER_NICEPT
    assert sitesearch.detect_adapter({"domain": "www.pttime.org"}) == sitesearch.ADAPTER_PTTIME
    assert sitesearch.detect_adapter({"url": "https://www.pttime.org/"}) == sitesearch.ADAPTER_PTTIME
    assert sitesearch.detect_adapter({"domain": "example.org"}) == sitesearch.ADAPTER_MP
    # 子串伪装域名不能命中适配器
    assert sitesearch.detect_adapter({"url": "https://nicept.net.example.org/"}) == sitesearch.ADAPTER_MP
    assert sitesearch.detect_adapter({"url": "https://pttime.org.evil.com/"}) == sitesearch.ADAPTER_MP
    assert "老师全站" in sitesearch.ADAPTER_LABELS[sitesearch.ADAPTER_NICEPT]
    assert "PT时间成人区" in sitesearch.ADAPTER_LABELS[sitesearch.ADAPTER_PTTIME]


def test_request_params_for_both_sites():
    nice = sitesearch.nicept_search_params("SSIS-001", page=2)
    assert nice["search"] == "SSIS-001"
    assert nice["search_area"] == "0"
    assert nice["page"] == "1"  # NexusPHP 0 基页码：插件第 2 页 = page=1
    assert nice["sort"] == "4" and nice["type"] == "desc"
    assert "page" not in sitesearch.nicept_search_params("SSIS-001", page=1)

    ptt = sitesearch.pttime_search_params("SSIS-001", page=3)
    assert ptt["search"] == "SSIS-001"
    assert ptt["search_area"] == "1"
    assert ptt["page"] == "2"
    assert "page" not in sitesearch.pttime_search_params("SSIS-001", page=1)

    assert "search" not in sitesearch.nicept_browse_params(1)
    assert "search" not in sitesearch.pttime_browse_params(1)
    assert "page" not in sitesearch.nicept_browse_params(1)
    assert "page" not in sitesearch.pttime_browse_params(1)
    assert sitesearch.pttime_browse_params(2)["page"] == "1"


def test_nicept_rows_parse_full_fields():
    site = {"id": 1, "name": "老师", "domain": "nicept.net",
            "url": "https://www.nicept.net/", "cookie": "dummy-cookie-value-1", "ua": "TestUA"}
    rows = sitesearch.nicept_rows(site, NICEPT_HTML)
    assert len(rows) == 2

    first = rows[0]
    assert first["title"].startswith("SSIS-001")
    assert first["description"] == "女优名 中文标题 1080p 中文字幕"
    assert first["size"] == int(5.25 * 1024 ** 3)
    assert first["seeders"] == 42
    assert first["peers"] == 7
    assert first["grabs"] == 12
    assert first["pubdate"] == "2027-01-02 10:00:00"
    assert first["downloadvolumefactor"] == 0.0
    assert first["uploadvolumefactor"] == 1.0
    assert first["discount_label"] == "FREE"
    assert first["hr"] is True
    assert "H&R" in first["labels"]
    assert first["page_url"] == "https://www.nicept.net/details.php?id=1001"
    assert first["enclosure"] == "https://www.nicept.net/download.php?id=1001"
    assert first["torrent_id"] == "1001"
    assert first["adapter"] == sitesearch.ADAPTER_NICEPT
    assert first["site_cookie"] == ""
    assert "dummy-cookie-value-1" not in str(first)

    second = rows[1]
    assert second["title"] == "MIDE-999 副标题二"
    assert second["description"] == "中文副标题二"
    assert second["downloadvolumefactor"] == 0.5
    assert second["uploadvolumefactor"] == 1.0
    assert second["discount_label"] == "50%"
    assert second["hr"] is False
    assert second["seeders"] == 8 and second["peers"] == 1 and second["grabs"] == 2
    assert second["enclosure"] == "https://www.nicept.net/download.php?id=1002"


def test_pttime_split_rows_parse_and_pagination():
    site = {"id": 2, "name": "PT时间", "domain": "pttime.org",
            "url": "https://www.pttime.org/", "cookie": "dummy-cookie-value-1", "ua": "TestUA"}
    rows = sitesearch.pttime_rows(site, PTTIME_SPLIT_HTML)
    assert len(rows) == 1
    row = rows[0]
    assert row["title"] == "SONE-833 测试标题"
    assert row["description"] == "副标题 中文字幕"
    assert row["size"] == int(9.5 * 1024 ** 3)
    assert row["seeders"] == 7 and row["peers"] == 2 and row["grabs"] == 1
    assert row["pubdate"] == "2027-01-02 09:30:00"
    assert row["downloadvolumefactor"] == 0.5
    assert row["discount_label"] == "50%"
    assert row["hr"] is False
    assert "中字" in row["labels"]
    assert row["page_url"] == "https://www.pttime.org/details.php?id=2001"
    assert row["enclosure"] == "https://www.pttime.org/download.php?id=2001&passkey=abc"
    assert row["torrent_id"] == "2001"
    assert row["adapter"] == sitesearch.ADAPTER_PTTIME
    assert row["category"] == "9kg-Sex(骑兵/有码)"
    assert row["site_cookie"] == ""

    assert sitesearch.nexusphp_has_more(PTTIME_SPLIT_HTML, 1) is True
    assert sitesearch.nexusphp_has_more(PTTIME_SPLIT_HTML, 2) is False
    assert sitesearch.nexusphp_has_more(NICEPT_HTML, 1) is True
    assert sitesearch.nexusphp_has_more(NICEPT_HTML, 2) is False


def test_pttime_classic_rows_and_free_2x():
    site = {"id": 2, "name": "PT时间", "domain": "pttime.org",
            "url": "https://www.pttime.org/", "cookie": "dummy-cookie-value-1"}
    rows = sitesearch.pttime_rows(site, PTTIME_CLASSIC_HTML)
    assert len(rows) == 1
    row = rows[0]
    assert row["title"] == "ABP-123 无码版"
    assert row["description"] == "女优名 4K 中字"
    assert row["size"] == 12 * 1024 ** 3
    assert row["seeders"] == 15 and row["peers"] == 4 and row["grabs"] == 6
    assert row["pubdate"] == "2027-01-02 07:00:00"
    assert row["downloadvolumefactor"] == 0.0
    assert row["uploadvolumefactor"] == 2.0
    assert row["discount_label"] == "FREE"
    assert "2x上传" in row["labels"]
    assert row["enclosure"] == "https://www.pttime.org/download.php?id=3001"
    assert sitesearch.nexusphp_has_more(PTTIME_CLASSIC_HTML, 1) is False


def test_login_page_is_detected():
    assert sitesearch.looks_like_login_page(LOGIN_HTML) is True
    assert sitesearch.looks_like_login_page(NICEPT_HTML) is False


def test_search_nicept_uses_cookie_and_single_request(monkeypatch):
    client = FakeClient(FakeResponse(200, text=NICEPT_HTML))
    searcher, seen = _wire(monkeypatch, client)
    site = {"id": 1, "name": "老师", "domain": "nicept.net",
            "url": "https://www.nicept.net/", "cookie": "dummy-cookie-value-2",
            "ua": "TestUA", "proxy": False}
    rows, note = searcher.search(site, "SSIS-001")
    assert len(rows) == 2
    assert "命中 2 条" in note
    assert len(client.calls) == 1
    method, url, kwargs = client.calls[0]
    assert method == "get"
    assert url == "https://www.nicept.net/torrents.php"
    assert kwargs["params"]["search"] == "SSIS-001"
    assert kwargs["params"]["search_area"] == "0"
    assert seen["cookies"] == "dummy-cookie-value-2"
    assert "dummy-cookie" not in str(rows) and "dummy-cookie" not in note


def test_search_pttime_uses_adults_page(monkeypatch):
    client = FakeClient(FakeResponse(200, text=PTTIME_SPLIT_HTML))
    searcher, seen = _wire(monkeypatch, client)
    site = {"id": 2, "name": "PT时间", "domain": "pttime.org",
            "url": "https://www.pttime.org/", "cookie": "dummy-cookie-value-3",
            "ua": "TestUA", "proxy": False}
    rows, note = searcher.search(site, "SONE-833")
    assert len(rows) == 1
    assert "命中 1 条" in note
    assert len(client.calls) == 1
    method, url, kwargs = client.calls[0]
    assert method == "get"
    assert url == "https://www.pttime.org/adults.php"
    assert kwargs["params"]["search"] == "SONE-833"
    assert kwargs["params"]["search_area"] == "1"
    assert seen["cookies"] == "dummy-cookie-value-3"
    assert "dummy-cookie" not in str(rows) and "dummy-cookie" not in note


def test_missing_cookie_makes_no_request(monkeypatch):
    client = FakeClient(FakeResponse(200, text=NICEPT_HTML))
    searcher, _ = _wire(monkeypatch, client)
    rows, note = searcher.search({"name": "老师", "domain": "nicept.net"}, "SSIS-001")
    assert rows == []
    assert "未配置 Cookie" in note
    assert client.calls == []


def test_browse_pttime_returns_has_more(monkeypatch):
    client = FakeClient(FakeResponse(200, text=PTTIME_SPLIT_HTML))
    searcher, _ = _wire(monkeypatch, client)
    site = {"id": 2, "name": "PT时间", "domain": "pttime.org",
            "url": "https://www.pttime.org/", "cookie": "dummy-cookie-value-3"}
    result = searcher.browse(site, page=1)
    assert result["adapter"] == sitesearch.ADAPTER_PTTIME
    assert result["page"] == 1
    assert result["hasMore"] is True
    assert len(result["rows"]) == 1
    assert result["note"] == ""
    method, url, kwargs = client.calls[0]
    assert method == "get"
    assert url == "https://www.pttime.org/adults.php"
    assert "search" not in kwargs["params"]
    assert "page" not in kwargs["params"]


def test_browse_nicept_login_wall_note(monkeypatch):
    client = FakeClient(FakeResponse(200, text=LOGIN_HTML))
    searcher, _ = _wire(monkeypatch, client)
    site = {"id": 1, "name": "老师", "domain": "nicept.net",
            "url": "https://www.nicept.net/", "cookie": "dummy-cookie-value-2"}
    result = searcher.browse(site, page=1)
    assert result["rows"] == []
    assert "Cookie 无效或已过期" in result["note"]
    assert "dummy-cookie" not in result["note"]


def test_direct_download_url_resolves_via_cookie(monkeypatch):
    blob = b"d8:announce35:https://tracker.example/announce\x00" + b"x" * 180
    client = FakeClient(FakeResponse(200, text="", content=blob))
    searcher, seen = _wire(monkeypatch, client)
    site = {"id": 1, "name": "老师", "domain": "nicept.net",
            "url": "https://www.nicept.net/", "cookie": "dummy-cookie-value-2",
            "ua": "TestUA"}
    content, why = searcher.resolve("https://www.nicept.net/download.php?id=1001", site)
    assert why == ""
    assert content == blob
    assert len(client.calls) == 1
    assert client.calls[0][1] == "https://www.nicept.net/download.php?id=1001"
    assert seen["cookies"] == "dummy-cookie-value-2"


def test_pttime_enclosure_resolves_via_cookie(monkeypatch):
    site = {"id": 2, "name": "PT时间", "domain": "pttime.org",
            "url": "https://www.pttime.org/", "cookie": "dummy-cookie-value-3"}
    rows = sitesearch.pttime_rows(site, PTTIME_SPLIT_HTML)
    enclosure = rows[0]["enclosure"]
    assert enclosure == "https://www.pttime.org/download.php?id=2001&passkey=abc"
    blob = b"d8:announce35:https://tracker.example/announce\x00" + b"y" * 180
    client = FakeClient(FakeResponse(200, text="", content=blob))
    searcher, seen = _wire(monkeypatch, client)
    content, why = searcher.resolve(enclosure, site)
    assert why == ""
    assert content == blob
    assert client.calls[0][1] == enclosure
    assert seen["cookies"] == "dummy-cookie-value-3"


def test_unsafe_links_are_rejected_and_page_url_is_canonical():
    html = """
    <html><body><table class="torrents">
      <tr>
        <td class="colhead">类型</td><td class="colhead">标题</td>
        <td class="colhead"><img class="size" alt="Size"></td>
        <td class="colhead"><img class="seeders" alt="Seeders"></td>
        <td class="colhead"><img class="leechers" alt="Leechers"></td>
        <td class="colhead"><img class="snatched" alt="Snatched"></td>
      </tr>
      <tr>
        <td class="rowfollow"><a href="?cat=500"><img alt="日本有码" title="日本有码"></a></td>
        <td class="embedded">
          <table class="torrentname"><tr><td class="embedded">
            <a title="SAFE-001 10GB 合集" href="/details.php?id=4001&amp;hit=1&amp;passkey=leak">SAFE-001</a>
            <br><font>副标题</font>
          </td><td class="embedded">
            <a href="https://evil.example/download.php?id=4001">bad</a>
            <a href="//evil.example/download.php?id=4001">bad2</a>
            <a href="http://www.nicept.net/download.php?id=4001">downgrade</a>
            <a href="download.php?id=9999">wrong-id</a>
            <a href="download.php?id=4001%26passkey%3Dleak">encoded-inject</a>
          </td></tr></table>
        </td>
        <td class="rowfollow">1.25<br>GB</td>
        <td class="rowfollow">3</td>
        <td class="rowfollow">1</td>
        <td class="rowfollow">2</td>
      </tr>
    </table></body></html>
    """
    site = {"id": 1, "name": "老师", "domain": "nicept.net",
            "url": "https://www.nicept.net/", "cookie": "dummy-cookie-value-4"}
    rows = sitesearch.nicept_rows(site, html)
    assert len(rows) == 1
    row = rows[0]
    assert row["page_url"] == "https://www.nicept.net/details.php?id=4001"
    assert "passkey" not in row["page_url"]
    # 跨域 / 协议降级 / ID 不匹配 / 编码注入的下载链接都不能被采用，回退到本站规范地址
    assert row["enclosure"] == "https://www.nicept.net/download.php?id=4001"
    assert row["size"] == int(1.25 * 1024 ** 3)

    enc_html = """
    <table class="torrents"><tr>
      <td class="embedded">
        <a title="BAD-001" href="details.php?id=4001%26passkey%3Dleak">BAD-001</a>
        <a href="download.php?id=4001">dl</a>
      </td>
    </tr></table>
    """
    assert sitesearch.nicept_rows(site, enc_html) == []


def test_header_size_wins_and_percent_text_is_not_full_free():
    html = """
    <html><body><table class="torrents">
      <tr>
        <td class="colhead">类型</td><td class="colhead">标题</td>
        <td class="colhead"><img class="size" alt="Size"></td>
        <td class="colhead"><img class="time" alt="Time"></td>
        <td class="colhead"><img class="seeders" alt="Seeders"></td>
        <td class="colhead"><img class="leechers" alt="Leechers"></td>
        <td class="colhead"><img class="snatched" alt="Snatched"></td>
      </tr>
      <tr>
        <td class="rowfollow"><a href="?cat=441"><img alt="9kg-Sex" title="9kg-Sex"></a></td>
        <td class="embedded">
          <table class="torrentname"><tr><td class="embedded">
            <a title="BIG-001 10GB 合集" href="details.php?id=5001">BIG-001 10GB 合集</a>
            <br><font>副标题</font>
            <font class="promotion">50%免费</font>
            <span title="2027-01-05 10:00:00">促销截止</span>
          </td><td class="embedded"><a href="download.php?id=5001"><img alt="download"></a></td></tr></table>
        </td>
        <td class="rowfollow">1.50<br>GB</td>
        <td class="rowfollow"><span title="2027-01-02 06:00:00">4 小时前</span></td>
        <td class="rowfollow">5</td>
        <td class="rowfollow">2</td>
        <td class="rowfollow">1</td>
      </tr>
    </table></body></html>
    """
    site = {"id": 2, "name": "PT时间", "domain": "pttime.org",
            "url": "https://www.pttime.org/", "cookie": "dummy-cookie-value-4"}
    rows = sitesearch.pttime_rows(site, html)
    assert len(rows) == 1
    row = rows[0]
    assert row["size"] == int(1.5 * 1024 ** 3)
    assert row["downloadvolumefactor"] == 0.5
    assert row["discount_label"] == "50%"
    assert row["pubdate"] == "2027-01-02 06:00:00"
