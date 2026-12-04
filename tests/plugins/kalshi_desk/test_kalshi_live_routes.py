"""The canvas routes: ``GET /live``, ``GET /markets/list`` and ``GET /market/history`` (and the snapshot's new
``owner`` and ``poll_default_seconds``).

``plugin_api.py`` is loaded by path the way Hermes mounts it and served through FastAPI's TestClient. The feed is
a ``Feed`` built from fakes and put in place of the process's shared one; the Kalshi and Coinbase reads go to a
fake transport that records each URL. Nothing here opens a socket or reaches a real service.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

API_FILE = Path(__file__).resolve().parents[3] / "plugins" / "kalshi_desk" / "dashboard" / "plugin_api.py"
PREFIX = "/api/plugins/kalshi_desk"
T0 = 1796307700.0
T0_MS = 1796307700000
SPOT_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
HOURLY = "KXBTCD-26DEC0310-T52699.99"
HOURLY_2 = "KXBTCD-26DEC0310-T52799.99"
WINDOW = "KXBTC15M-26DEC030930-30"


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


class Threads:
    def __init__(self):
        self.made = []

    def __call__(self, target, name):
        class Loop:
            def start(self):
                pass
        self.made.append(name)
        return Loop()


class Raw(str):
    """A body sent as it is, not as JSON: an HTML error page, a truncated document."""


class Http:
    def __init__(self, answer):
        self.answer, self.urls, self.timeouts = answer, [], []

    def __call__(self, url, timeout):
        self.urls.append(url)
        self.timeouts.append(timeout)
        result = self.answer(url)
        if isinstance(result, BaseException):
            raise result
        return str(result) if isinstance(result, Raw) else json.dumps(result)


def split(url):
    parts = urlsplit(url)
    return parts.path.removeprefix("/trade-api/v2"), dict(parse_qsl(parts.query))


def market_row(ticker, yes_bid="0.5200", yes_ask="0.5400", no_bid="0.4600", no_ask="0.4800", **extra):
    row = {
        "ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "title": "Bitcoin above the line?",
        "status": "active", "result": "", "floor_strike": 52699.99, "cap_strike": None, "strike_type": "greater",
        "open_time": "2026-12-03T14:00:00Z", "close_time": "2026-12-03T15:00:00Z",
        "yes_bid_dollars": yes_bid, "yes_ask_dollars": yes_ask, "no_bid_dollars": no_bid, "no_ask_dollars": no_ask,
        "last_price_dollars": yes_bid, "volume_fp": "1200.00", "yes_bid_size_fp": "140.00",
        "yes_ask_size_fp": "75.00", "no_bid_size_fp": "75.00", "no_ask_size_fp": "140.00",
    }
    row.update(extra)
    return row


@pytest.fixture
def api(monkeypatch):
    # loading plugin_api starts the Cup runner's thread; here it is made and never started
    import agent.memory_provider
    monkeypatch.setattr(agent.memory_provider, "spawn_context_thread",
                        lambda target, name, daemon: Threads()(target, name))
    for name in [n for n in sys.modules if n.startswith("hermes_plugins_kalshi_desk_api")]:
        sys.modules.pop(name)
    spec = importlib.util.spec_from_file_location("kalshi_desk_plugin_api_under_test", API_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router, prefix=PREFIX)
    return module, TestClient(app)


def no_config():
    raise AssertionError("the route read config")


def fake_feed(module, monkeypatch, answer, endpoints=None):
    feed_mod = module._part("feed")
    clock, http, threads, dials = Clock(), Http(answer), Threads(), []

    def connect(url):
        dials.append(url)
        raise OSError("not in tests")

    feed = feed_mod.Feed(http_get=http, ws_connect=connect, clock=clock, sleeper=lambda seconds: False,
                         thread_factory=threads, endpoints=endpoints)
    monkeypatch.setattr(feed_mod, "_SHARED", feed)
    return feed, clock, http, threads, dials


def kalshi_answer(url):
    path, query = split(url)
    if url == SPOT_URL:
        return {"data": {"amount": "53056.10"}}
    if path == "/markets" and "tickers" in query:
        return {"markets": [market_row(name) for name in query["tickers"].split(",")]}
    if path == "/markets/orderbooks":
        levels = {"yes_dollars": [["0.5200", "140.00"]], "no_dollars": [["0.4600", "75.00"]]}
        return {"orderbooks": [{"ticker": name, "orderbook_fp": levels}
                               for name in parse_qs(urlsplit(url).query)["tickers"]]}
    return AssertionError(f"unexpected read {url}")


# ---- /live --------------------------------------------------------------------------------------------------------

def test_live_answers_from_memory_with_no_network_call_and_no_config_read(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", no_config)
    feed, clock, http, threads, dials = fake_feed(module, monkeypatch, kalshi_answer)
    feed.touch(HOURLY, [WINDOW])
    feed.read_quotes_once()
    feed.read_book_once()
    feed.read_spot_once()
    reads = list(http.urls)
    clock.now = T0 + 0.5

    response = client.get(PREFIX + "/live", params={"ticker": HOURLY, "tickers": f"{WINDOW},{HOURLY_2}"})

    assert response.status_code == 200, response.text
    assert http.urls == reads, "the request itself read nothing"
    assert dials == []
    assert threads.made == ["kalshi-feed-spot", "kalshi-feed-quotes", "kalshi-feed-book"]
    body = response.json()
    assert (body["server_ms"], body["seq"], body["owner"], body["boot"]) == (T0_MS + 500, 3, "default", feed.boot)
    quiet = {"age_ms": 500, "ok": True, "note": None, "cause": None, "stale_ms": None, "last_read_ms": 0, "recovering": None}
    assert body["feed"] == {
        "running": True,
        "kalshi": {"mode": "poll", "every_ms": 1000, **quiet, "list_lag": {"yes_ask_gap_c": 0, "no_ask_gap_c": 0}},
        "book": {"mode": "poll", "every_ms": 1000, **quiet},
        "spot": {"mode": "poll", "source": "Coinbase BTC-USD", **quiet},
    }
    assert body["endpoints"] == {"public_base": "https://external-api.kalshi.com/trade-api/v2", "spot_rest": SPOT_URL,
                                 "spot_stream": "wss://ws-feed.exchange.coinbase.com", "test_data": False}
    assert body["spot"] == {"price": "53056.10", "ts_ms": T0_MS}
    assert body["spot_tail"] == [[T0_MS, "53056.10"]]
    assert sorted(body["markets"]) == [WINDOW, HOURLY], "the newly watched market has no data yet"
    assert {key: body["markets"][HOURLY][key] for key in ("yes_bid_cents", "yes_bid_dollars", "strike_type", "cap",
                                                          "ts_ms", "quote_source", "quote_ts_ms")} == {
        "yes_bid_cents": 52, "yes_bid_dollars": "0.5200", "strike_type": "greater", "cap": None, "ts_ms": T0_MS,
        "quote_source": "book", "quote_ts_ms": T0_MS}
    assert body["markets"][WINDOW]["quote_source"] == "list"
    assert body["book"] == {"ticker": HOURLY, "ts_ms": T0_MS, "yes_bids": [[52, "0.5200", 140.0]],
                            "no_bids": [[46, "0.4600", 75.0]]}
    assert body["books"] == {}

    feed.read_quotes_once()
    assert split(http.urls[-1]) == ("/markets", {"tickers": f"{HOURLY},{WINDOW},{HOURLY_2}"}), \
        "the route's touch put the new market on the watch list"


def test_live_with_since_seq_sends_only_newer_spot_points(api, monkeypatch):
    module, client = api
    prices = iter(["53056.10", "53057.20"])
    feed, clock, _http, _threads, _dials = fake_feed(module, monkeypatch,
                                                    lambda url: {"data": {"amount": next(prices)}})
    feed.touch()
    feed.read_spot_once()
    first = client.get(PREFIX + "/live").json()
    clock.now = T0 + 1
    feed.read_spot_once()
    newer = client.get(PREFIX + "/live", params={"since_seq": first["seq"]}).json()
    assert first["spot_tail"] == [[T0_MS, "53056.10"]]
    assert newer["spot_tail"] == [[T0_MS + 1000, "53057.20"]]
    assert newer["seq"] == 2
    assert client.get(PREFIX + "/live", params={"since_seq": "soon"}).status_code == 422


def test_live_refuses_a_ticker_that_is_not_a_kalshi_ticker_and_starts_nothing(api, monkeypatch):
    module, client = api
    _feed, _clock, http, threads, _dials = fake_feed(module, monkeypatch, kalshi_answer)
    response = client.get(PREFIX + "/live", params={"ticker": "../portfolio/balance"})
    assert response.status_code == 400
    assert response.json()["detail"] == "ticker is not a Kalshi ticker: '../portfolio/balance'"
    assert threads.made == [] and http.urls == []


def test_live_names_the_profile_the_host_serves(api, monkeypatch, tmp_path):
    module, client = api
    root = tmp_path / "hermes-root"
    home = root / "profiles" / "second"
    home.mkdir(parents=True)
    (root / "config.yaml").write_text("{}\n", encoding="utf-8")
    fake_feed(module, monkeypatch, kalshi_answer)
    monkeypatch.setenv("HERMES_HOME", str(home))
    assert client.get(PREFIX + "/live").json()["owner"] == "second"
    monkeypatch.setenv("HERMES_HOME", str(root))
    assert client.get(PREFIX + "/live").json()["owner"] == "default"


# ---- /snapshot additions ------------------------------------------------------------------------------------------

def test_the_snapshot_route_carries_owner_and_poll_default_seconds(api, monkeypatch):
    module, client = api
    window = market_row(WINDOW, open_time="2026-12-03T14:15:00Z", close_time="2026-12-03T14:30:00Z")

    def answer(url):
        path, query = split(url)
        if url == SPOT_URL:
            return {"data": {"amount": "53056.10"}}
        if path == "/markets" and query.get("series_ticker") == "KXBTC15M":
            return {"markets": [window] if query["status"] == "open" else []}
        if path.endswith("/candlesticks"):
            return {"candlesticks": []}
        return AssertionError(f"unexpected read {url}")

    http = Http(answer)
    monkeypatch.setattr(module._part("public"), "urllib_get", http)
    monkeypatch.setattr(module, "config_reader", dict)
    response = client.get(PREFIX + "/snapshot")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["owner"], body["poll_default_seconds"], body["poll_seconds"]) == ("default", 10, None)
    assert body["open"][0]["strike_type"] == "greater"


# ---- /markets/list ------------------------------------------------------------------------------------------------

def use_public(module, monkeypatch, answer):
    http = Http(answer)
    monkeypatch.setattr(module, "public_client", lambda: module._part("public").PublicClient(transport=http))
    return http


def strike(ticker, value, **extra):
    return market_row(ticker, floor_strike=value, **extra)


def hourly_answer(settled=None):
    def answer(url):
        path, query = split(url)
        if url == SPOT_URL:
            return {"data": {"amount": "53056.10"}}
        if path == "/events":
            return {"events": [
                {"event_ticker": "KXBTCD-26DEC0317", "series_ticker": "KXBTCD", "title": "Bitcoin price at 5pm?",
                 "sub_title": "On Dec 3, 2026 at 5pm EST", "strike_date": "2026-12-03T22:00:00Z"},
                {"event_ticker": "KXBTCD-26DEC0310", "series_ticker": "KXBTCD", "title": "Bitcoin price at 10am?",
                 "sub_title": "On Dec 3, 2026 at 10am EST", "strike_date": "2026-12-03T15:00:00Z"},
            ], "cursor": ""}
        if path == "/markets" and query.get("event_ticker"):
            event = query["event_ticker"]
            return {"markets": [strike(f"{event}-T52799.99", 52799.99), strike(f"{event}-T52599.99", 52599.99),
                                strike(f"{event}-T52699.99", 52699.99)], "cursor": ""}
        if path == "/markets" and query.get("status") == "settled":
            if settled is not None:
                return settled(url)
            return {"markets": [
                strike("KXBTCD-26DEC0308-T52699.99", 52699.99, close_time="2026-12-03T13:00:00Z", result="no"),
                strike("KXBTCD-26DEC0309-T52699.99", 52699.99, close_time="2026-12-03T14:00:00Z", result="yes"),
            ]}
        return AssertionError(f"unexpected read {url}")
    return answer


DEFAULT_SERIES = [{"ticker": "KXBTC15M", "label": "BTC 15 min"},
                  {"ticker": "KXBTCD", "label": "BTC hourly above/below"},
                  {"ticker": "KXBTC", "label": "BTC hourly range"}]


def test_markets_list_for_an_hourly_series_lists_its_events_and_the_selected_events_markets_by_strike(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    http = use_public(module, monkeypatch, hourly_answer())

    body = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD"}).json()

    assert body["series"] == DEFAULT_SERIES
    assert body["selected_series"] == "KXBTCD"
    assert body["events"] == [
        {"event_ticker": "KXBTCD-26DEC0310", "title": "Bitcoin price at 10am?", "sub_title": "On Dec 3, 2026 at 10am EST",
         "close_time": "2026-12-03T15:00:00Z"},
        {"event_ticker": "KXBTCD-26DEC0317", "title": "Bitcoin price at 5pm?", "sub_title": "On Dec 3, 2026 at 5pm EST",
         "close_time": "2026-12-03T22:00:00Z"},
    ]
    assert body["selected_event"] == "KXBTCD-26DEC0310"
    assert [row["ticker"] for row in body["open"]] == ["KXBTCD-26DEC0310-T52599.99", "KXBTCD-26DEC0310-T52699.99",
                                                      "KXBTCD-26DEC0310-T52799.99"]
    assert [row["ticker"] for row in body["settled"]] == ["KXBTCD-26DEC0309-T52699.99", "KXBTCD-26DEC0308-T52699.99"]
    assert body["spot"] == {"price": "53056.10"}
    assert body["error"] is None
    reads = [split(url) for url in http.urls]
    assert reads[:3] == [
        ("/v2/prices/BTC-USD/spot", {}),
        ("/events", {"series_ticker": "KXBTCD", "status": "open"}),
        ("/markets", {"event_ticker": "KXBTCD-26DEC0310", "limit": "200"}),
    ]
    path, query = reads[3]
    settled_since = int(query.pop("min_settled_ts"))
    assert (path, query, len(reads)) == ("/markets", {"series_ticker": "KXBTCD", "status": "settled", "limit": "10"}, 4)
    assert abs(settled_since - (time.time() - 7 * 86400)) < 120, "the settled list is bounded to the last week"

    later = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD", "event": "KXBTCD-26DEC0317"}).json()
    assert later["selected_event"] == "KXBTCD-26DEC0317"
    assert later["open"][0]["ticker"] == "KXBTCD-26DEC0317-T52599.99"


def test_markets_list_for_the_15_minute_series_lists_its_open_markets_by_close_time(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    early = market_row("KXBTC15M-26DEC030930-30", close_time="2026-12-03T14:30:00Z")
    late = market_row("KXBTC15M-26DEC030945-45", close_time="2026-12-03T14:45:00Z")

    def answer(url):
        path, query = split(url)
        if url == SPOT_URL:
            return {"data": {"amount": "53056.10"}}
        if path == "/events":
            return {"events": [{"event_ticker": "KXBTC15M-26DEC030945", "strike_date": "2026-12-03T14:45:00Z"},
                               {"event_ticker": "KXBTC15M-26DEC030930", "strike_date": "2026-12-03T14:30:00Z"}]}
        if path == "/markets" and query.get("event_ticker"):
            return {"markets": [early], "cursor": ""}
        if path == "/markets" and query.get("status") == "open":
            return {"markets": [late, early], "cursor": ""}
        if path == "/markets" and query.get("status") == "settled":
            return {"markets": []}
        return AssertionError(f"unexpected read {url}")

    http = use_public(module, monkeypatch, answer)
    body = client.get(PREFIX + "/markets/list").json()

    assert body["selected_series"] == "KXBTC15M"
    assert (body["events"], body["selected_event"]) == ([], None), "one market per event: no events list"
    assert [row["ticker"] for row in body["open"]] == ["KXBTC15M-26DEC030930-30", "KXBTC15M-26DEC030945-45"]
    assert body["error"] is None
    assert ("/markets", {"series_ticker": "KXBTC15M", "status": "open", "limit": "200"}) in [split(u) for u in http.urls]


def test_markets_list_names_a_failed_read_and_keeps_what_loaded(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    use_public(module, monkeypatch, hourly_answer(settled=lambda url: HTTPError(url, 429, "Too Many Requests", None,
                                                                                  None)))
    body = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD"}).json()
    assert len(body["open"]) == 3
    assert body["settled"] == []
    assert body["error"] == ("The settled markets of KXBTCD could not be read: public read failed: "
                             "HTTP Error 429: Too Many Requests.")
    assert body["partial"] is False, "5: every open market loaded; only the settled ones failed"


def test_markets_list_takes_its_series_from_the_setting_and_names_a_series_it_does_not_have(api, monkeypatch):
    module, client = api
    use_public(module, monkeypatch, hourly_answer())
    monkeypatch.setattr(module, "config_reader", lambda: {"kalshi": {"series": [{"ticker": "KXBTCD", "label": "Hourly"}]}})
    body = client.get(PREFIX + "/markets/list").json()
    assert (body["series"], body["selected_series"], body["error"]) == ([{"ticker": "KXBTCD", "label": "Hourly"}],
                                                                        "KXBTCD", None)

    unknown = client.get(PREFIX + "/markets/list", params={"series": "KXETH"}).json()
    assert (unknown["selected_series"], unknown["open"]) == (None, [])
    assert unknown["error"] == "KXETH is not one of the desk's series (kalshi.series: KXBTCD)."

    monkeypatch.setattr(module, "config_reader", lambda: {"kalshi": {"series": "KXBTCD"}})
    broken = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD"}).json()
    assert broken["series"] == DEFAULT_SERIES
    assert broken["error"] == ("kalshi.series is set but is not a list of {ticker, label}. "
                               "Showing the default series.")


def with_spot(answer, spot):
    def changed(url):
        return spot(url) if url == SPOT_URL else answer(url)
    return changed


@pytest.mark.parametrize(("spot", "said"), [
    (lambda url: Raw("<html>502 Bad Gateway</html>"), "public read was not valid JSON"),
    (lambda url: IncompleteRead(b'{"data"'), "public read failed: IncompleteRead(7 bytes read)"),
])
def test_a_garbled_spot_read_is_a_sentence_and_the_list_still_loads(api, monkeypatch, spot, said):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    use_public(module, monkeypatch, with_spot(hourly_answer(), spot))
    response = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["spot"], len(body["open"]), len(body["settled"])) == ({"price": None}, 3, 2)
    assert body["error"] == f"BTC spot could not be read: {said}."


@pytest.mark.parametrize(("events", "said"), [
    (lambda url: HTTPError(url, 429, "Too Many Requests", None, None),
     "public read failed: HTTP Error 429: Too Many Requests"),
    (lambda url: {"events": [{"event_ticker": "KXBTC15M-26DEC030945"}, {"title": "no ticker"}]},
     "events payload has an event with no event_ticker"),
    (lambda url: IncompleteRead(b""), "public read failed: IncompleteRead(0 bytes read)"),
])
def test_a_failed_events_read_falls_back_to_the_series_open_markets(api, monkeypatch, events, said):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    early = market_row("KXBTC15M-26DEC030930-30", close_time="2026-12-03T14:30:00Z")
    late = market_row("KXBTC15M-26DEC030945-45", close_time="2026-12-03T14:45:00Z")

    def answer(url):
        path, query = split(url)
        if url == SPOT_URL:
            return {"data": {"amount": "53056.10"}}
        if path == "/events":
            return events(url)
        if path == "/markets" and query.get("status") == "open":
            return {"markets": [late, early], "cursor": ""}
        if path == "/markets" and query.get("status") == "settled":
            return {"markets": []}
        return AssertionError(f"unexpected read {url}")

    use_public(module, monkeypatch, answer)
    body = client.get(PREFIX + "/markets/list").json()
    assert [row["ticker"] for row in body["open"]] == ["KXBTC15M-26DEC030930-30", "KXBTC15M-26DEC030945-45"]
    assert (body["events"], body["selected_event"]) == ([], None)
    assert body["error"] == f"The events of KXBTC15M could not be read: {said}."


def two_events(rows_by_event):
    """An hourly series with two open events; each event's markets come from ``rows_by_event``."""
    base = hourly_answer()

    def answer(url):
        path, query = split(url)
        if path == "/markets" and query.get("event_ticker"):
            return rows_by_event(query["event_ticker"], query)
        return base(url)
    return answer


def test_an_event_the_pane_names_stays_selected_with_one_market_or_none(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    counts = {"KXBTCD-26DEC0310": 0, "KXBTCD-26DEC0317": 1}
    http = use_public(module, monkeypatch, two_events(lambda event, _query: {
        "markets": [strike(f"{event}-T52699.99", 52699.99)][:counts[event]], "cursor": ""}))

    one = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD", "event": "KXBTCD-26DEC0317"}).json()
    assert (one["selected_event"], len(one["events"]), one["error"]) == ("KXBTCD-26DEC0317", 2, None)
    assert [row["ticker"] for row in one["open"]] == ["KXBTCD-26DEC0317-T52699.99"]

    empty = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD", "event": "KXBTCD-26DEC0310"}).json()
    assert (empty["selected_event"], len(empty["events"]), empty["open"]) == ("KXBTCD-26DEC0310", 2, [])
    assert empty["error"] == "KXBTCD-26DEC0310 has no open markets."
    assert not [url for url in http.urls if split(url)[1].get("status") == "open" and split(url)[0] == "/markets"], \
        "a named event never swaps in the whole series"


def test_an_unnamed_first_event_with_one_market_lists_the_series_open_markets_by_close(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    series_rows = [strike("KXBTCD-26DEC0317-T52699.99", 52699.99, close_time="2026-12-03T22:00:00Z"),
                   strike("KXBTCD-26DEC0310-T52699.99", 52699.99)]
    base = two_events(lambda event, _query: {"markets": [strike(f"{event}-T52699.99", 52699.99)], "cursor": ""})

    def answer(url):
        path, query = split(url)
        if path == "/markets" and query.get("series_ticker") and query.get("status") == "open":
            return {"markets": series_rows, "cursor": ""}
        return base(url)

    use_public(module, monkeypatch, answer)
    body = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD"}).json()
    assert (body["events"], body["selected_event"]) == ([], None)
    assert [row["ticker"] for row in body["open"]] == ["KXBTCD-26DEC0310-T52699.99", "KXBTCD-26DEC0317-T52699.99"]


def test_markets_list_follows_the_cursor_for_a_208_market_event(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)

    def pages(event, query):
        if "cursor" not in query:
            return {"markets": [strike(f"{event}-T{50000 + n}.99", 50000 + n + 0.99) for n in range(200)],
                    "cursor": "c1"}
        assert query["cursor"] == "c1"
        return {"markets": [strike(f"{event}-T{49992 + n}.99", 49992 + n + 0.99) for n in range(8)], "cursor": ""}

    http = use_public(module, monkeypatch, two_events(pages))
    body = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD"}).json()
    event_reads = [query for path, query in (split(url) for url in http.urls) if query.get("event_ticker")]
    assert event_reads == [{"event_ticker": "KXBTCD-26DEC0310", "limit": "200"},
                           {"event_ticker": "KXBTCD-26DEC0310", "limit": "200", "cursor": "c1"}]
    lines = [row["line"] for row in body["open"]]
    assert len(lines) == 208 and lines == sorted(lines) and lines[0] == 49992.99
    assert body["error"] is None


def test_markets_list_reads_at_most_five_pages_and_says_so(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)

    def pages(event, query):
        page = int(query.get("cursor", "p0")[1:])
        rows = [strike(f"{event}-T{50000 + page * 200 + n}.99", 50000 + page * 200 + n) for n in range(200)]
        return {"markets": rows, "cursor": f"p{page + 1}"}

    http = use_public(module, monkeypatch, two_events(pages))
    body = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD"}).json()
    assert len([url for url in http.urls if split(url)[1].get("event_ticker")]) == 5
    assert len(body["open"]) == 1000
    assert body["error"] == "KXBTCD-26DEC0310 lists more than 1000 markets; showing the first 1000."
    assert body["partial"] is True


def test_markets_list_names_an_event_that_is_not_open_and_shows_the_first_one(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    use_public(module, monkeypatch, hourly_answer())
    body = client.get(PREFIX + "/markets/list", params={"series": "KXBTCD", "event": "KXBTCD-NOPE"}).json()
    assert body["selected_event"] == "KXBTCD-26DEC0310"
    assert body["error"] == "KXBTCD-NOPE is not an open event of KXBTCD; showing KXBTCD-26DEC0310."


def test_the_settled_list_asks_kalshi_for_the_last_week_and_shows_the_newest_first(api):
    module, _client = api
    desk, public = module._part("desk"), module._part("public")
    now = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)
    hours = [5, 9, 6, 14, 8, 7, 13, 10, 12, 11]
    settled = [strike(f"KXBTCD-26DEC03{hour:02d}-T52699.99", 52699.99, close_time=f"2026-12-03T{hour:02d}:00:00Z",
                      result="no") for hour in hours]
    http = Http(hourly_answer(settled=lambda url: {"markets": settled}))

    body = desk.markets_list({}, public.PublicClient(transport=http), series="KXBTCD", now=now)

    settled_reads = [query for path, query in (split(url) for url in http.urls) if query.get("status") == "settled"]
    assert settled_reads == [{"series_ticker": "KXBTCD", "status": "settled", "limit": "10",
                              "min_settled_ts": str(int((now - timedelta(days=7)).timestamp()))}]
    assert [row["close_time"][11:13] for row in body["settled"]] == [f"{hour:02d}" for hour in sorted(hours,
                                                                                                    reverse=True)]


class SteppedClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_markets_list_stops_reading_at_its_8_second_budget_and_returns_what_loaded(api):
    module, _client = api
    desk, public = module._part("desk"), module._part("public")
    clock = SteppedClock()
    events = hourly_answer()

    def slow(url):
        path, _query = split(url)
        if url == SPOT_URL:
            clock.now += 1
            return {"data": {"amount": "53056.10"}}
        if path == "/events":
            clock.now += 2
            return events(url)
        clock.now += 6
        return {"markets": [strike(f"KXBTCD-26DEC0310-T{50000 + n}.99", 50000 + n) for n in range(200)],
                "cursor": "more"}

    http = Http(slow)
    body = desk.markets_list({}, public.PublicClient(transport=http), series="KXBTCD", clock=clock)

    assert [split(url)[0] for url in http.urls] == ["/v2/prices/BTC-USD/spot", "/events", "/markets"]
    assert http.timeouts == [8, 7, 5], "each read waits at most what is left of the budget"
    assert body["spot"] == {"price": "53056.10"}
    assert (body["events"], body["open"], body["settled"]) == ([], [], [])
    assert body["error"] == "Kalshi is slow: the list stopped reading at its 8 s budget; showing what loaded."
    assert body["partial"] is True, "5: a list cut short says so, so the pane keeps a pick it does not carry"


# ---- /market/history ----------------------------------------------------------------------------------------------

CANDLES = {"candlesticks": [
    {"end_period_ts": 1796307660, "price": {"close_dollars": "0.5200"}, "yes_bid": {"close_dollars": "0.5100"},
     "yes_ask": {"close_dollars": "0.5300"}, "volume_fp": "12.00"},
    {"end_period_ts": 1796307720, "price": {"close_dollars": None}, "yes_bid": {"close_dollars": "0.5000"},
     "yes_ask": {"close_dollars": "0.5400"}, "volume_fp": "0.00"},
]}


def history_answer(market):
    def answer(url):
        path, _query = split(url)
        if path == f"/markets/{HOURLY}":
            return {"market": market}
        if path == f"/series/KXBTCD/markets/{HOURLY}/candlesticks":
            return CANDLES
        return AssertionError(f"unexpected read {url}")
    return answer


def test_market_history_returns_the_market_its_minute_bars_and_this_profiles_paper_rows_on_it(api, monkeypatch,
                                                                                               tmp_path):
    module, client = api
    cfg = {"kalshi": {"paper_cash_usd": 100, "ledger_path": str(tmp_path / "ledger.json"), "fee_rate": 0.07}}
    paper = module._part("paper")
    paper.propose(cfg, HOURLY, "yes", "buy", 40, 1)
    paper.propose(cfg, WINDOW, "no", "buy", 30, 1)
    monkeypatch.setattr(module, "config_reader", lambda: cfg)
    http = use_public(module, monkeypatch, history_answer(
        market_row(HOURLY, open_time="2026-01-01T00:00:00Z", close_time="2099-01-01T00:00:00Z")))

    response = client.get(PREFIX + "/market/history", params={"ticker": HOURLY, "minutes": 30})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["ticker"], body["market"]["ticker"], body["market"]["strike_type"]) == (HOURLY, HOURLY, "greater")
    assert body["bars"] == [
        {"end_period_ts": 1796307660, "yes_close_cents": 52, "yes_bid_close_cents": 51, "yes_ask_close_cents": 53,
         "volume_fp": "12.00"},
        {"end_period_ts": 1796307720, "yes_close_cents": None, "yes_bid_close_cents": 50, "yes_ask_close_cents": 54,
         "volume_fp": "0.00"},
    ]
    assert (body["bars_error"], body["market_error"], body["rows_error"]) == (None, None, None)
    assert [row["id"] for row in body["rows"]] == ["paper-1"]
    assert body["rows"] == [row for row in paper.book(cfg)["placements"] if row["ticker"] == HOURLY]
    path, query = split(http.urls[1])
    assert path == f"/series/KXBTCD/markets/{HOURLY}/candlesticks"
    assert int(query["end_ts"]) - int(query["start_ts"]) == 30 * 60 and query["period_interval"] == "1"


def test_market_history_of_a_closed_market_ends_at_its_close_and_starts_no_earlier_than_its_open(api):
    module, _client = api
    desk = module._part("desk")
    public = module._part("public")
    market = market_row(HOURLY, open_time="2026-12-03T14:45:00Z", close_time="2026-12-03T15:00:00Z", result="yes")
    http = Http(history_answer(market))
    now = datetime(2026, 12, 3, 16, 0, tzinfo=UTC)
    shot = desk.market_history({}, HOURLY, minutes=30, client=public.PublicClient(transport=http), now=now)
    assert split(http.urls[1])[1] == {
        "start_ts": str(int(datetime(2026, 12, 3, 14, 45, tzinfo=UTC).timestamp())),
        "end_ts": str(int(datetime(2026, 12, 3, 15, 0, tzinfo=UTC).timestamp())),
        "period_interval": "1",
    }
    assert (shot["rows"], shot["rows_error"]) == ([], None), "no ledger yet: no rows, nothing wrong"


def test_market_history_refuses_a_bad_ticker_or_too_many_minutes(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    http = use_public(module, monkeypatch, history_answer(market_row(HOURLY)))
    too_long = client.get(PREFIX + "/market/history", params={"ticker": HOURLY, "minutes": 301})
    assert (too_long.status_code, too_long.json()["detail"]) == (400, "minutes must be a whole number from 1 to 300")
    bad = client.get(PREFIX + "/market/history", params={"ticker": "KX/../portfolio"})
    assert (bad.status_code, bad.json()["detail"]) == (400, "ticker is not a Kalshi ticker: 'KX/../portfolio'")
    assert client.get(PREFIX + "/market/history").status_code == 422
    assert http.urls == []


# ---- /live books, /paper from the book, /mode, read addresses ----------------------------------------------------

def test_live_takes_a_books_query_and_returns_each_book_it_holds(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", no_config)
    feed, _clock, http, _threads, _dials = fake_feed(module, monkeypatch, kalshi_answer)
    first = client.get(PREFIX + "/live", params={"ticker": HOURLY, "books": f"{WINDOW}, {HOURLY_2},{WINDOW}"})
    assert first.status_code == 200, first.text
    assert first.json()["books"] == {}, "asked for, not read yet"
    feed.read_book_once()
    url, = http.urls
    assert (split(url)[0], parse_qs(urlsplit(url).query)["tickers"]) == (
        "/markets/orderbooks", [HOURLY, WINDOW, HOURLY_2]), "one read for every asked book"
    body = client.get(PREFIX + "/live", params={"ticker": HOURLY, "books": f"{WINDOW},{HOURLY_2}"}).json()
    assert sorted(body["books"]) == sorted([WINDOW, HOURLY_2])
    assert body["book"]["ticker"] == HOURLY

    many = client.get(PREFIX + "/live", params={"books": ",".join(f"KXBTCD-26DEC0310-T{n}" for n in range(9))})
    assert (many.status_code, many.json()["detail"]) == (400, "books takes at most 8 markets; got 9")
    bad = client.get(PREFIX + "/live", params={"books": "../portfolio/balance"})
    assert (bad.status_code, bad.json()["detail"]) == (400, "books is not a Kalshi ticker: '../portfolio/balance'")


def buy(client, **extra):
    body = {"ticker": HOURLY, "side": "yes", "action": "buy", "limit_cents": 60, "contracts": 5}
    body.update(extra)
    return client.post(PREFIX + "/paper", json=body)


def use_urllib(module, monkeypatch, answer):
    http = Http(answer)
    monkeypatch.setattr(module._part("public"), "urllib_get", http)
    return http


def test_a_paper_buy_with_every_setting_null_fills_at_the_feeds_fresh_book_ask_on_the_starting_values(
        api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    feed, clock, _http, _threads, _dials = fake_feed(module, monkeypatch, kalshi_answer)
    request_reads = use_urllib(module, monkeypatch, lambda url: AssertionError(f"unexpected read {url}"))
    feed.touch(HOURLY, [])
    feed.read_book_once()
    clock.now = T0 + 2
    ledger = Path(module._part("paper").ledger_path({}))
    assert not ledger.exists()

    response = buy(client)

    assert response.status_code == 200, response.text
    row = response.json()["placement"]
    assert (row["status"], row["filled"], row["cost_cents"], row["fills"][0]["price_cents"]) == ("filled", 5, 270, 54)
    assert (row["quote_source"], row["fill_dollars"], row["fill_level_size"]) == ("book", "0.5400", 75.0)
    assert row["fee_rate"] == str(module._part("fees").SCHEDULE_TAKER_RATE)
    assert request_reads.urls == [], "the feed's book was 2 s old: no read of its own"
    assert ledger.is_file(), "the ledger is made on the first fill"
    too_many = buy(client, contracts=51)
    assert (too_many.status_code, too_many.json()["detail"]) == (
        409, "At most 50 contracts a paper fill, the max set under Change; this order is for 51, so nothing was booked.")


def test_a_paper_buy_reads_the_book_itself_once_when_the_feeds_is_older_than_2_s(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    feed, clock, _http, _threads, _dials = fake_feed(module, monkeypatch, kalshi_answer)
    request_reads = use_urllib(module, monkeypatch, lambda url: {
        "orderbook_fp": {"yes_dollars": [["0.5500", "20.00"]], "no_dollars": [["0.4000", "10.00"]]}})
    feed.touch(HOURLY, [])
    feed.read_book_once()
    clock.now = T0 + 2.5

    row = buy(client).json()["placement"]

    assert [split(url) for url in request_reads.urls] == [(f"/markets/{HOURLY}/orderbook", {"depth": "5"})]
    assert request_reads.timeouts == [5]
    assert (row["fills"][0]["price_cents"], row["fill_dollars"], row["fill_level_size"]) == (60, "0.6000", 10.0)


def test_a_paper_buy_with_no_book_that_cannot_be_read_is_refused_in_a_sentence(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    fake_feed(module, monkeypatch, kalshi_answer)
    use_urllib(module, monkeypatch, lambda url: HTTPError(url, 429, "Too Many Requests", None, None))
    response = buy(client)
    assert (response.status_code, response.json()["detail"]) == (
        502, f"The order book for {HOURLY} could not be read (public read failed: HTTP Error 429: Too Many Requests); "
             "nothing filled.")
    assert not Path(module._part("paper").ledger_path({})).exists()


def test_a_paper_close_sells_at_the_feeds_book_bid(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    feed, _clock, _http, _threads, _dials = fake_feed(module, monkeypatch, kalshi_answer)
    request_reads = use_urllib(module, monkeypatch, lambda url: {
        "market": market_row(HOURLY, yes_bid="0.9000", close_time="2099-01-01T00:00:00Z")})
    feed.touch(HOURLY, [])
    feed.read_book_once()
    buy(client, contracts=2)

    response = client.post(PREFIX + "/paper/close", json={"id": "paper-1"})

    assert response.status_code == 200, response.text
    closed = response.json()["placement"]
    assert (closed["close"]["price_cents"], closed["close"]["dollars"], closed["close"]["level_size"]) == (
        52, "0.5200", 140.0), "the book bid, not the 90c listed bid"
    assert (closed["mark_source"], closed["status"]) == ("book", "closed")
    assert [split(url)[0] for url in request_reads.urls] == [f"/markets/{HOURLY}"]


def test_a_fill_while_the_desk_reads_test_data_is_flagged_on_the_ledger_row(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    local = {"public_base": "http://127.0.0.1:8765/trade-api/v2", "spot_rest": "http://127.0.0.1:8765/spot",
             "spot_stream": "ws://127.0.0.1:8765/stream", "test_data": True}
    feed, _clock, _http, _threads, _dials = fake_feed(module, monkeypatch, kalshi_answer, endpoints=local)
    request_reads = use_urllib(module, monkeypatch, lambda url: AssertionError(f"unexpected read {url}"))
    feed.touch(HOURLY, [])
    feed.read_book_once()
    assert module.public_client().base == local["public_base"], "a request reads from the same addresses as the feed"
    row = buy(client).json()["placement"]
    assert (row["test_data"], row["status"]) == (True, "filled")
    assert request_reads.urls == []
    assert client.get(PREFIX + "/live").json()["endpoints"] == local


def snapshot_answer(url):
    path, query = split(url)
    if url == SPOT_URL:
        return {"data": {"amount": "53056.10"}}
    if path == "/markets" and query.get("series_ticker") == "KXBTC15M":
        return {"markets": []}
    return AssertionError(f"unexpected read {url}")


def test_the_snapshot_says_the_mode_the_modes_and_where_it_reads_from_and_writes_nothing(api, monkeypatch):
    module, client = api
    monkeypatch.setattr(module, "config_reader", dict)
    fake_feed(module, monkeypatch, kalshi_answer)
    use_urllib(module, monkeypatch, snapshot_answer)
    body = client.get(PREFIX + "/snapshot").json()
    assert (body["mode"], body["notes"]) == ("paper", [])
    assert body["modes"] == {"paper": {"available": True, "reason": None},
                             "live": {"available": False, "reason": "Connect your Kalshi account first.",
                                      "environment": "production", "order_cap_usd": None, "daily_cap_usd": None,
                                      "send_reason": "This build cannot send a real order: it has no Send screen.",
                                      "caps_note": None}}
    assert body["endpoints"]["test_data"] is False
    paper = body["paper"]
    assert (paper["on"], paper["cash_cents"], paper["in_use"]["max_contracts"], paper["in_use"]["starting"]) == (
        True, 10000, 50, ["kalshi.paper_cash_usd", "kalshi.paper_max_contracts", "kalshi.fee_rate"])
    assert paper["placements"] == []
    assert not Path(module._part("paper").ledger_path({})).exists(), "opening the desk writes nothing"


def test_the_snapshot_names_a_refused_address_and_a_saved_one_that_waits_for_a_restart(api, monkeypatch):
    module, client = api
    saved = {"kalshi": {"public_base_url": "http://192.168.1.5:8765/trade-api/v2",
                        "spot_rest_url": "http://127.0.0.1:9/spot", "mode": "live"}}
    monkeypatch.setattr(module, "config_reader", lambda: saved)
    fake_feed(module, monkeypatch, kalshi_answer)
    use_urllib(module, monkeypatch, snapshot_answer)
    body = client.get(PREFIX + "/snapshot").json()
    assert body["mode"] == "paper"
    assert body["notes"] == [
        "kalshi.mode is live, but Connect your Kalshi account first. The desk is on paper.",
        "kalshi.public_base_url is 'http://192.168.1.5:8765/trade-api/v2': only https:// addresses, or http:// on "
        "127.0.0.1 or localhost, are read from; the desk reads from https://external-api.kalshi.com/trade-api/v2.",
        "kalshi.spot_rest_url is saved as http://127.0.0.1:9/spot, but the desk reads from " + SPOT_URL
        + " until the gateway restarts.",
    ]


def test_post_mode_on_a_bot_desk_keeps_paper_refuses_live_in_words_and_writes_only_a_change(api, monkeypatch,
                                                                                            homes):
    """A desk that is not the owner's is paper only. The owner's desk (Live arms, Paper disarms) is in
    test_kalshi_one_mode.py. Every call carries the dashboard session: without it /mode is 401."""
    from hermes_cli import web_server
    session = {web_server._SESSION_HEADER_NAME: web_server._SESSION_TOKEN}
    _root, bot = homes
    monkeypatch.setenv("HERMES_HOME", str(bot))
    module, client = api
    written = []
    monkeypatch.setattr(module, "settings_writers", lambda: (lambda name, text: written.append((name, text)), None))
    monkeypatch.setattr(module, "config_reader", dict)
    assert client.post(PREFIX + "/mode", json={"mode": "paper"}).status_code == 401
    assert client.post(PREFIX + "/mode", json={"mode": "paper"}, headers=session).json() == {"mode": "paper",
                                                                                             "written": []}
    live = client.post(PREFIX + "/mode", json={"mode": "live", "environment": "production", "order_cap_usd": None,
                                               "daily_cap_usd": None}, headers=session)
    assert (live.status_code, live.json()["detail"]) == (
        403, f"Live trading is on the default profile's desk. You are on {bot.name}'s. The desk stays on paper.")
    bad = client.post(PREFIX + "/mode", json={"mode": "off"}, headers=session)
    assert (bad.status_code, bad.json()["detail"]) == (400, "mode must be paper or live")
    assert written == []
    monkeypatch.setattr(module, "config_reader", lambda: {"kalshi": {"mode": "live"}})
    assert client.post(PREFIX + "/mode", json={"mode": "paper"}, headers=session).json() == {
        "mode": "paper", "written": ["kalshi.mode"]}
    assert written == [("kalshi.mode", "paper")]
    refused = client.post(PREFIX + "/mode", json={"mode": "paper", "private_key": "x"}, headers=session)
    assert refused.status_code == 400
