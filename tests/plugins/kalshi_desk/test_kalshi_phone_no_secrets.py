"""No route the desk's dashboard page uses gives a private key, a key id or the dashboard password back.

The phone reaches the desk through the web dashboard, so its answers leave the machine. Here the config holds a
planted PEM private key, a key id and the dashboard's sign-in values (and the env holds the same kinds), and every
route the page calls is called the way the page calls it, including its refusals and failures. Every answer body is
scanned. ``plugin_api.py`` is loaded by path and served through FastAPI's TestClient; every Kalshi and Coinbase read
goes to a fake transport, the feed is built from fakes, the settings writer only records. Nothing opens a socket.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from plugins.kalshi_desk.cup.lock import cup_dir

API_FILE = Path(__file__).resolve().parents[3] / "plugins" / "kalshi_desk" / "dashboard" / "plugin_api.py"
PREFIX = "/api/plugins/kalshi_desk"
SPOT_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
PEM_PRIVATE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")

# Built at run time so this file holds no key header a secret scanner would stop on.
DASHES = "-" * 5
PLANTED_PEM = (f"{DASHES}BEGIN RSA PRIVATE KEY{DASHES}\nTUlJRXBBSUJBQUtDQVFFQXBsYW50ZWQtbm90LWEta2V5\n"
               f"{DASHES}END RSA PRIVATE KEY{DASHES}\n")
PLANTED = {
    "kalshi.api_key_id": "planted-key-id-6f1c0e2a",
    "dashboard.basic_auth.password": "planted-dashboard-password-81d4",
    "dashboard.basic_auth.password_hash": "pbkdf2_sha256$600000$planted-salt$planted-hash-3b7e",
    "dashboard.basic_auth.secret": "planted-cookie-secret-c95a",
    "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD": "planted-env-password-27fa",
    "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH": "pbkdf2_sha256$600000$planted-env$planted-env-hash-0d61",
    "KALSHI_API_KEY_ID": "planted-env-key-id-a402",
}


def quarter(now):
    start = now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0)
    return start, start + timedelta(minutes=15)


def open_window():
    """``(open, close, ticker)`` of the 15-minute window open now. Taken when a test starts, not when the module is
    imported: a full run can take longer than a window lasts. A window closing within 20 s would close mid-test, so
    the next one is waited for."""
    now = datetime.now(UTC)
    start, close = quarter(now)
    if close - now < timedelta(seconds=20):
        time.sleep((close - now).total_seconds() + 0.5)
        start, close = quarter(datetime.now(UTC))
    return start, close, f"KXBTC15M-{close:%y%b%d%H%M}-{close:%M}".upper()


# set again by the desk fixture for each test (open_window)
OPEN, CLOSE, WINDOW = quarter(datetime.now(UTC)) + (None,)


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def market_row(ticker):
    return {
        "ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "title": "BTC price up in next 15 mins?",
        "status": "active", "result": "", "floor_strike": 93250.0, "cap_strike": None, "strike_type": "greater",
        "open_time": iso(OPEN), "close_time": iso(CLOSE),
        "yes_bid_dollars": "0.6100", "yes_ask_dollars": "0.6200", "no_bid_dollars": "0.3800", "no_ask_dollars": "0.3900",
        "last_price_dollars": "0.6100", "volume_fp": "1200.00", "yes_bid_size_fp": "140.00",
        "yes_ask_size_fp": "75.00", "no_bid_size_fp": "75.00", "no_ask_size_fp": "140.00",
    }


class Http:
    def __init__(self):
        self.urls = []

    def __call__(self, url, timeout):
        self.urls.append(url)
        parts = urlsplit(url)
        path, query = parts.path.removeprefix("/trade-api/v2"), dict(parse_qsl(parts.query))
        if url == SPOT_URL:
            body = {"data": {"amount": "93300.50"}}
        elif path == "/markets" and "tickers" in query:
            body = {"markets": [market_row(name) for name in query["tickers"].split(",")]}
        elif path == "/markets" and query.get("series_ticker") == "KXBTC15M":
            body = {"markets": [market_row(WINDOW)] if query.get("status") == "open" else []}
        elif path.endswith("/orderbook"):
            # YES bids 61c, NO bids 38c: a YES buy fills at the 62c ask, a YES close sells at the 61c bid
            body = {"orderbook_fp": {"yes_dollars": [["0.6100", "140.00"]], "no_dollars": [["0.3800", "75.00"]]}}
        elif path.endswith("/candlesticks"):
            body = {"candlesticks": []}
        elif path.startswith("/markets/"):
            body = {"market": market_row(path.split("/")[2])}
        elif path == "/events" and query.get("with_nested_markets") == "true":
            # the search index's read (search.py): one open event holding the BTC window
            body = {"events": [{"event_ticker": WINDOW.rsplit("-", 1)[0], "series_ticker": "KXBTC15M",
                                "title": "Bitcoin price in 15 minutes", "sub_title": "",
                                "markets": [market_row(WINDOW)]}], "cursor": ""}
        elif path == "/events":
            body = {"events": []}
        else:
            raise AssertionError(f"unexpected read {url}")
        return json.dumps(body)


class _Never:
    def start(self):
        pass


@pytest.fixture
def desk(monkeypatch, tmp_path):
    # loading plugin_api makes the Cup runner's thread; here it is made and never started
    import agent.memory_provider
    monkeypatch.setattr(agent.memory_provider, "spawn_context_thread", lambda target, name, daemon: _Never())
    for name in [n for n in sys.modules if n.startswith("hermes_plugins_kalshi_desk_api")]:
        sys.modules.pop(name)
    spec = importlib.util.spec_from_file_location("kalshi_desk_plugin_api_under_test", API_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("KALSHI_PRIVATE_KEY", PLANTED_PEM)
    for name in ("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD", "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH", "KALSHI_API_KEY_ID"):
        monkeypatch.setenv(name, PLANTED[name])
    key_file = tmp_path / "kalshi-key.pem"
    key_file.write_text(PLANTED_PEM, encoding="utf-8")
    cfg = {
        "kalshi": {
            "paper_cash_usd": 100, "fee_rate": 0.07, "ledger_path": str(tmp_path / "kalshi" / "paper-ledger.json"),
            "api_key_id": PLANTED["kalshi.api_key_id"], "private_key": PLANTED_PEM, "private_key_path": str(key_file),
        },
        "dashboard": {
            "public_url": "https://desk.example.invalid",
            "basic_auth": {
                "username": "owner", "password": PLANTED["dashboard.basic_auth.password"],
                "password_hash": PLANTED["dashboard.basic_auth.password_hash"],
                "secret": PLANTED["dashboard.basic_auth.secret"],
            },
        },
    }
    monkeypatch.setattr(module, "config_reader", lambda: cfg)
    writes = []
    monkeypatch.setattr(module, "settings_writers",
                        lambda: (lambda name, value: writes.append((name, value)), lambda name: writes.append((name, None))))

    module_self = sys.modules[__name__]
    for name, value in zip(("OPEN", "CLOSE", "WINDOW"), open_window(), strict=True):
        monkeypatch.setattr(module_self, name, value)
    http = Http()
    monkeypatch.setattr(module._part("public"), "urllib_get", http)
    feed_mod = module._part("feed")

    class Loop:
        def start(self):
            pass

    def no_socket(url):
        raise OSError("not in tests")

    feed = feed_mod.Feed(http_get=http, ws_connect=no_socket, sleeper=lambda seconds: False,
                         thread_factory=lambda target, name: Loop())
    monkeypatch.setattr(feed_mod, "_SHARED", feed)
    # a fresh search index, so it is built from this test's fake Kalshi and not one another test left behind
    monkeypatch.setattr(module._part("search"), "_SHARED", None)
    cup = cup_dir(tmp_path)
    monkeypatch.setattr(module, "cup_folder", lambda: cup)
    monkeypatch.setattr(module, "cup_default_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(module.router, prefix=PREFIX)
    return TestClient(app), feed, http, writes, cup


def scan(answers):
    leaks = []
    for label, text in answers:
        if PEM_PRIVATE.search(text):
            leaks.append(f"{label}: a PEM private key header")
        for name, value in PLANTED.items():
            if value in text:
                leaks.append(f"{label}: the value of {name}")
        if "planted" in text:
            leaks.append(f"{label}: a planted value")
    return leaks


def test_no_route_the_phone_page_uses_answers_with_a_key_or_the_dashboard_password(desk):
    client, feed, http, writes, cup = desk
    answers = []

    def call(method, path, expect, **kwargs):
        response = client.request(method, PREFIX + path, **kwargs)
        answers.append((f"{method} {path} -> {response.status_code}", response.text))
        assert response.status_code == expect, f"{method} {path}: {response.status_code} {response.text}"
        return response.json()

    snapshot = call("GET", "/snapshot", 200)
    assert snapshot["ticket"]["private_key"] == "set" and snapshot["ticket"]["api_key_id"] == "set", \
        "the planted keys are seen as set, so the routes really had them"
    assert call("GET", "/ticket", 200)["private_key"] == "set"
    feed.touch(WINDOW, [])
    feed.read_quotes_once()
    feed.read_book_once()
    feed.read_spot_once()
    assert WINDOW in call("GET", "/live", 200, params={"ticker": WINDOW, "books": WINDOW})["markets"]
    assert call("GET", "/markets/list", 200, params={"series": "KXBTC15M"})["open"]
    call("GET", "/market/history", 200, params={"ticker": WINDOW, "minutes": 60})

    bought = call("POST", "/paper", 200, json={
        "ticker": WINDOW, "side": "yes", "action": "buy", "limit_cents": 62, "contracts": 1,
        "market_open": iso(OPEN), "market_close": iso(CLOSE),
    })["placement"]
    assert bought["status"] == "filled", bought
    held = call("GET", "/portfolio", 200)
    assert [(item["ticker"], item["contracts"]) for item in held["positions"]] == [(WINDOW, 1)], held
    assert call("POST", "/paper/close", 200, json={"id": bought["id"]})["placement"]["id"] == bought["id"]

    # the Portfolio's writes: a buy under the ask rests, then is edited and cancelled; a pin; a search
    resting = call("POST", "/paper", 200, json={
        "ticker": WINDOW, "side": "yes", "action": "buy", "limit_cents": 50, "contracts": 1,
        "market_open": iso(OPEN), "market_close": iso(CLOSE),
    })["placement"]
    assert resting["status"] == "open", resting
    assert call("POST", "/paper/edit", 200, json={"id": resting["id"], "limit_cents": 51})["placement"]["limit_cents"] == 51
    assert call("GET", "/portfolio", 200)["orders"][0]["id"] == resting["id"]
    assert call("POST", "/paper/cancel", 200, json={"id": resting["id"]})["cancelled"] == [resting["id"]]
    assert call("POST", "/watchlist", 200, json={"ticker": WINDOW, "pinned": True})["tickers"] == [WINDOW]
    assert ("kalshi.watchlist", json.dumps([WINDOW])) in writes
    found = call("GET", "/markets/search", 200, params={"q": "bitcoin"})
    assert [row["ticker"] for row in found["results"]] == [WINDOW], found
    call("GET", "/snapshot", 200)
    call("POST", "/paper/setup", 200, json={"cash_usd": "150", "max_contracts": 20})
    assert writes and all("key" not in name for name, _value in writes)
    call("POST", "/mode", 200, json={"mode": "paper"})
    call("POST", "/mode", 409, json={"mode": "live"})
    call("POST", "/opening/rule", 200, json={
        "enabled": False, "side": "yes", "max_price_cents": 40, "contracts": 1, "max_markets_per_day": 4,
        "daily_dollar_cap": 10, "place_within_seconds": 5,
    })

    # the Contest widget's reads and its three posts, on an empty cup folder in tmp_path
    assert call("GET", "/cup", 200)["cup"]["status"] == "not started"
    assert call("GET", "/cup/rules", 200)["rules"]
    call("GET", "/cup/now", 404)
    call("GET", "/cup/window", 404, params={"id": "m15-none"})
    call("GET", "/cup/strategy", 404, params={"id": "rule-none"})
    assert call("POST", "/cup/start", 200, json={"confirm": True})["posted"]["command"] == "start"
    assert call("POST", "/cup/pause", 200)["posted"]["command"] == "pause"
    assert call("POST", "/cup/resume", 200)["posted"]["command"] == "resume"
    assert sorted(path.name for path in cup.iterdir()) == ["control.jsonl", "control.lock"]

    # the refusals: a key in a body is turned away without echoing it
    for path in ("/paper", "/paper/close", "/paper/setup", "/mode", "/opening/rule", "/paper/cancel", "/paper/edit",
                 "/watchlist", "/cup/start"):
        call("POST", path, 400, json={"private_key": PLANTED_PEM, "api_key_id": PLANTED["KALSHI_API_KEY_ID"]})
    call("GET", "/live", 400, params={"ticker": "../portfolio/balance"})
    call("POST", "/paper/close", 404, json={"id": "paper-none"})
    call("POST", "/paper/cancel", 404, json={"id": "paper-none"})
    call("POST", "/paper/edit", 404, json={"id": "paper-none", "limit_cents": 40})
    call("POST", "/watchlist", 400, json={"ticker": WINDOW, "pinned": "yes"})
    call("GET", "/markets/search", 400, params={"q": "b"})

    assert len(answers) == 42, "every call above was answered and scanned"
    routes = {label.split(" ")[1] for label, _text in answers}
    assert {"/portfolio", "/paper/cancel", "/paper/edit", "/watchlist", "/markets/search", "/cup", "/cup/now",
            "/cup/rules", "/cup/window", "/cup/strategy", "/cup/start", "/cup/pause", "/cup/resume"} <= routes
    assert all(not url.startswith("wss:") for url in http.urls)
    assert scan(answers) == []


def test_the_scan_finds_what_it_looks_for():
    assert scan([("pem", f"x{PLANTED_PEM}y"), ("pw", json.dumps({"p": PLANTED["dashboard.basic_auth.password"]}))]) == [
        "pem: a PEM private key header",
        "pw: the value of dashboard.basic_auth.password", "pw: a planted value",
    ]
