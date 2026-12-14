"""Offline checks for card-market request and pricing safeguards."""
import importlib.util
import sys
import threading
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests


@pytest.fixture
def card_module(monkeypatch):
    app = types.ModuleType("app")
    app.__path__ = []
    sdk = types.ModuleType("app.sdk")
    sdk.__path__ = []
    plugin = types.ModuleType("app.sdk.plugin")
    plugin._PluginBase = type("_PluginBase", (), {})
    for name, module in (("app", app), ("app.sdk", sdk), ("app.sdk.plugin", plugin)):
        monkeypatch.setitem(sys.modules, name, module)
    path = Path(__file__).resolve().parents[1] / "plugins.v3/mtcardmanager/__init__.py"
    spec = importlib.util.spec_from_file_location("mtcardmanager_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.MtCardManager._bucket, "acquire", lambda: None)
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    return module


def test_write_timeout_is_not_retried_and_invalidates_cache(card_module):
    plugin = card_module.MtCardManager()
    plugin._enabled = True
    plugin._get_api_key = lambda: "key"
    post = Mock(side_effect=requests.Timeout("response lost"))
    plugin._get_session = lambda: types.SimpleNamespace(post=post)
    plugin._cache["old"] = (0, {})
    result = plugin._ptcard("/api/pt-card/market/buy", {"orderId": 1})
    assert not result["ok"] and "结果未知" in result["error"]
    assert post.call_count == 1
    assert post.call_args.kwargs["allow_redirects"] is False
    assert not plugin._cache


def test_rate_limit_is_not_retried(card_module):
    plugin = card_module.MtCardManager()
    plugin._enabled = True
    plugin._get_api_key = lambda: "key"
    post = Mock(return_value=types.SimpleNamespace(status_code=429, headers={}))
    plugin._get_session = lambda: types.SimpleNamespace(post=post)
    assert not plugin._ptcard("/api/pt-card/summary", {})["ok"]
    assert not plugin._ptcard("/api/pt-card/config", {})["ok"]
    assert post.call_count == 1


def test_site_forbidden_pauses_subsequent_requests(card_module):
    plugin = card_module.MtCardManager()
    plugin._enabled = True
    plugin._get_api_key = lambda: "key"
    post = Mock(return_value=types.SimpleNamespace(status_code=403, headers={}))
    plugin._get_session = lambda: types.SimpleNamespace(post=post)
    assert '403' in plugin._ptcard('/api/pt-card/summary', {})['error']
    assert not plugin._ptcard('/api/pt-card/config', {})['ok']
    assert post.call_count == 1


def test_cache_is_isolated_by_key_and_returns_copies(card_module):
    plugin = card_module.MtCardManager()
    plugin._enabled = True
    key = ["one"]
    plugin._get_api_key = lambda: key[0]
    response = Mock(status_code=200)
    response.json.return_value = {"code": "0", "data": {"cards": [1]}}
    post = Mock(return_value=response)
    plugin._get_session = lambda: types.SimpleNamespace(post=post)
    first = plugin._ptcard("/api/pt-card/summary", {})
    first["data"]["cards"].append(2)
    assert plugin._ptcard("/api/pt-card/summary", {})["data"] == {"cards": [1]}
    key[0] = "two"
    plugin._ptcard("/api/pt-card/summary", {})
    assert post.call_count == 2


def test_overview_cache_refresh_uses_original_fetch_time_and_cooldown(card_module, monkeypatch):
    plugin = card_module.MtCardManager()
    plugin._enabled = True
    plugin._get_api_key = lambda: "key"
    clock = [1000.0]
    monkeypatch.setattr(card_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(card_module.time, "time", lambda: clock[0] + 10000)
    response = Mock(status_code=200)
    response.json.return_value = {"code": "0", "data": {"spines": []}}
    post = Mock(return_value=response)
    plugin._get_session = lambda: types.SimpleNamespace(post=post)
    first = plugin.api_overview()
    assert first['data']['_fetched_at'] == 11000 and not first['data']['_cached']
    clock[0] += 10
    recent = plugin.api_overview(refresh=True)
    assert recent['data']['_fetched_at'] == 11000 and recent['data']['_cached']
    assert post.call_count == 1
    clock[0] += 6
    refreshed = plugin.api_overview(refresh=True)
    assert refreshed['data']['_fetched_at'] == 11016 and not refreshed['data']['_cached']
    assert post.call_count == 2
    clock[0] += 299
    assert plugin.api_overview()['data']['_cached']
    clock[0] += 2
    assert not plugin.api_overview()['data']['_cached']
    assert post.call_count == 3


def test_concurrent_identical_reads_share_cached_request(card_module):
    plugin = card_module.MtCardManager()
    plugin._enabled = True
    plugin._get_api_key = lambda: "key"
    entered, release = threading.Event(), threading.Event()
    response = Mock(status_code=200)
    response.json.return_value = {"code": "0", "data": {"cards": [1]}}
    def respond(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return response
    post = Mock(side_effect=respond)
    plugin._get_session = lambda: types.SimpleNamespace(post=post)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(plugin._ptcard, "/api/pt-card/summary", {})
        assert entered.wait(3)
        second = executor.submit(plugin._ptcard, "/api/pt-card/summary", {})
        release.set()
        assert first.result(timeout=3)["data"] == second.result(timeout=3)["data"]
    assert post.call_count == 1


def test_market_cache_expires_sooner_than_inventory(card_module, monkeypatch):
    plugin = card_module.MtCardManager()
    plugin._enabled = True
    plugin._get_api_key = lambda: "key"
    clock = [1000.0]
    monkeypatch.setattr(card_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(card_module.time, "time", lambda: clock[0])
    response = Mock(status_code=200)
    response.json.return_value = {"code": "0", "data": {}}
    post = Mock(return_value=response)
    plugin._get_session = lambda: types.SimpleNamespace(post=post)
    plugin._ptcard('/api/pt-card/inventory', {})
    plugin._ptcard('/api/pt-card/market/list', {})
    clock[0] += 61
    assert plugin._ptcard('/api/pt-card/inventory', {})['cached']
    assert not plugin._ptcard('/api/pt-card/market/list', {})['cached']
    assert post.call_count == 3


def test_market_uses_documented_search_fields_and_compares_matching_variant(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = Mock(return_value={"ok": True, "data": {"data": [
        {"filmId": "a", "rarity": "R", "provenance": "real", "price": 200},
        {"filmId": "b", "rarity": "R", "provenance": "real", "price": 50},
        {"filmId": "a", "rarity": "SR", "provenance": "real", "price": 20},
    ]}})
    plugin._recent_trades = Mock(return_value=[{"price": 100}])
    result = plugin.api_market("film", "R")['data']
    assert plugin._ptcard.call_args.args[1] == {"keyword": "film", "pageNumber": 1, "pageSize": 50}
    assert len(result['asks']) == 2
    assert result['asks'][0]['lastTradePrice'] == 100 and result['asks'][0]['aboveLastTrade']
    assert result['asks'][1]['lastTradePrice'] is None and not result['asks'][1]['aboveLastTrade']
    assert result['totalOrders'] == 2


def test_market_does_not_guess_missing_card_provenance(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = Mock(return_value={"ok": True, "data": {"data": [
        {"filmId": "a", "rarity": "R", "price": 100}
    ]}})
    plugin._recent_trades = Mock()
    result = plugin.api_market('film', 'R')['data']
    plugin._recent_trades.assert_not_called()
    assert result['asks'][0]['lastTradePrice'] is None


def test_cookie_policy_rejects_incoming_cookies(card_module):
    policy = card_module._NoCookies()
    assert policy.set_ok(None, None) is False
    assert policy.return_ok(None, None) is False
    session = card_module._ApiSession()
    session.cookies.set("server-cookie", "sensitive", domain="example.com", path="/")
    prepared = session.prepare_request(requests.Request(
        "POST", "https://example.com/api", headers={"Cookie": "x=y", "Authorization": "Basic secret"}))
    assert "Cookie" not in prepared.headers
    assert "Authorization" not in prepared.headers


def test_buy_parameters_and_disabled_trade_guard(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = Mock(return_value={"ok": True, "data": {}})
    assert not plugin.api_buy(order_id=1)["success"]
    plugin._ptcard.assert_not_called()
    plugin._enabled = True
    assert plugin.api_buy(film_id="tt123", rarity="R", price=50, provenance="real")["success"]
    assert plugin._ptcard.call_args.args[1] == {
        "filmId": "tt123", "rarity": "R", "price": 50, "provenance": "real"}


def test_trade_routes_bind_query_parameters_without_contacting_site(card_module):
    fastapi = pytest.importorskip('fastapi')
    pytest.importorskip('httpx')
    from fastapi.testclient import TestClient

    plugin = card_module.MtCardManager()
    plugin._enabled = True
    plugin._ptcard = Mock(return_value={"ok": True, "data": {}})
    app = fastapi.FastAPI()
    app.add_api_route('/sell', plugin.api_sell, methods=['POST'])
    app.add_api_route('/buy', plugin.api_buy, methods=['POST'])
    app.add_api_route('/cancel', plugin.api_cancel, methods=['POST'])
    client = TestClient(app)

    # Same request shape as the shipped Vue adapter; the site call is mocked.
    assert client.post('/sell', params={'card_id': 123, 'net_price': 456}).json()['success']
    assert plugin._ptcard.call_args.args == ('/api/pt-card/market/sell', {'cardId': 123, 'netPrice': 456})
    assert client.post('/buy', params={'order_id': 789}).json()['success']
    assert plugin._ptcard.call_args.args == ('/api/pt-card/market/buy', {'orderId': 789})
    assert client.post('/cancel', params={'order_id': 789}).json()['success']
    assert plugin._ptcard.call_args.args == ('/api/pt-card/market/cancel', {'orderId': 789})


def test_disabled_by_default_and_does_not_request_site(card_module):
    plugin = card_module.MtCardManager()
    plugin.init_plugin({})
    assert plugin.get_state() is False
    assert plugin.get_form()[1]["enabled"] is False
    plugin._get_api_key = Mock(return_value="key")
    assert not plugin._ptcard("/api/pt-card/summary", {})["ok"]
    plugin._get_api_key.assert_not_called()
    plugin.init_plugin({"enabled": True})
    assert plugin.get_state() is True


def test_incomplete_inventory_fails_closed(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = Mock(side_effect=[
        {"ok": True, "data": {"total": 101, "data": [{"id": i} for i in range(100)]}},
        {"ok": False, "error": "network error"},
    ])
    with pytest.raises(RuntimeError, match="第 2 页"):
        plugin._fetch_inventory()


def test_manual_inventory_refresh_fetches_all_pages_as_one_batch(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = Mock(side_effect=[
        {"ok": True, "cached": False, "data": {"total": 101, "data": [{"id": i} for i in range(100)]}},
        {"ok": True, "cached": False, "data": {"total": 101, "data": [{"id": 100}]}},
    ])
    assert len(plugin._fetch_inventory(True)) == 101
    assert plugin._ptcard.call_args_list[0].kwargs['min_cache_age'] == 15
    assert plugin._ptcard.call_args_list[1].kwargs['min_cache_age'] == 0


def test_price_uses_only_matching_variant_and_correct_fee(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = lambda *_: {"ok": True, "data": {"data": [
        {"filmId": "1", "rarity": "R", "provenance": "real", "title": "", "price": 100},
        {"filmId": "2", "rarity": "R", "provenance": "real", "title": "", "price": 1},
        {"filmId": "1", "rarity": "R", "provenance": "forged", "title": "", "price": 2},
    ]}}
    assert plugin._market_lowest("film", "R", "1", "real", "")[0] == 100
    assert plugin._suggested_price("film", "R", "1", "real", "")[0] == 95
    assert plugin._suggested_price("film", "R", "3", "real", "")[0] == 0


def test_incomplete_market_search_does_not_propose_a_minimum(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = Mock(return_value={"ok": True, "data": {"total": 100, "data": [
        {"filmId": "1", "rarity": "R", "provenance": "real", "title": "", "price": 100}
    ]}})
    assert plugin._market_lowest("film", "R", "1", "real", "") == (None, [])


def test_dump_plan_underprices_according_to_displayed_formula(card_module):
    plugin = card_module.MtCardManager()
    plugin._fetch_inventory = lambda: [
        {"id": 1, "filmId": "1", "rarity": "R", "provenance": "real"},
        {"id": 2, "filmId": "1", "rarity": "R", "provenance": "real"},
    ]
    plugin._market_lowest = lambda *_: (100, [100])
    plugin._recent_trades = lambda *_: []
    row = plugin.api_dump_plan()["data"]["plan"][0]
    assert row["suggestedNet"] == 94
    assert row["suggestedList"] < 100


def test_duplicate_plan_opens_without_scanning_market(card_module):
    plugin = card_module.MtCardManager()
    plugin._fetch_inventory = lambda: [
        {"id": 1, "filmId": "f1", "filmName": "film", "rarity": "R", "provenance": "real", "title": ""},
        {"id": 2, "filmId": "f1", "filmName": "film", "rarity": "R", "provenance": "real", "title": ""},
    ]
    plugin.api_myorders = lambda: {"success": True, "data": {"orders": []}}
    plugin._market_lowest = Mock(side_effect=AssertionError("unexpected market request"))
    plugin._recent_trades = Mock(side_effect=AssertionError("unexpected orderbook request"))
    result = plugin.api_dup_plan()
    assert result["success"]
    row = result["data"][0]
    assert row["marketAvailable"] and not row["marketLoaded"]
    assert row["suggestedPrice"] == 0
    plugin._market_lowest.assert_not_called()
    plugin._recent_trades.assert_not_called()


def test_duplicate_market_is_fetched_only_when_requested(card_module):
    plugin = card_module.MtCardManager()
    plugin._market_lowest = Mock(return_value=(100, [100, 120, 140]))
    plugin._recent_trades = Mock(return_value=[{"price": 110}])
    result = plugin.api_dup_price("f1", "film", "R", "real", "")
    assert result["data"]["suggestedPrice"] == 114
    assert result["data"]["lastTradePrice"] == 110
    plugin._market_lowest.assert_called_once_with("film", "R", "f1", "real", "", strict=True)
    plugin._recent_trades.assert_called_once_with("f1", "R", "real", strict=True)


def test_duplicate_market_reports_limit_without_further_requests(card_module):
    plugin = card_module.MtCardManager()
    plugin._market_lowest = Mock(side_effect=RuntimeError("站点限流中"))
    plugin._recent_trades = Mock()
    result = plugin.api_dup_price("f1", "film", "R", "real", "")
    assert not result["success"] and "限流" in result["message"]
    plugin._recent_trades.assert_not_called()


def test_orderbook_uses_selected_card_variant(card_module):
    plugin = card_module.MtCardManager()
    plugin._ptcard = Mock(return_value={"ok": True, "data": {
        "asks": [{"price": 45000, "count": 2}],
        "bids": [{"price": 38000, "count": 1}],
        "recentTrades": [{"price": 44100}],
    }})
    result = plugin.api_orderbook("film-1", "SR", "forged")
    plugin._ptcard.assert_called_once_with("/api/pt-card/market/orderbook", {
        "filmId": "film-1", "rarity": "SR", "provenance": "forged"})
    assert result["data"]["asks"][0]["price"] == 45000
    assert result["data"]["bids"][0]["price"] == 38000
    assert result["data"]["recentTrades"][0]["price"] == 44100
