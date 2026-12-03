"""The desk's real-time feed (``plugins/kalshi_desk/feed.py``), driven with fakes only.

Every upstream is a stand-in: the HTTP getter answers from a function and records each URL and timeout, the
WebSocket connector hands back a scripted connection, the clock is a number the test moves, the sleeper advances
it (and fails the test if a loop never stops), and the thread factory records each loop instead of starting a
thread, so a test runs a loop to its end on the test's own thread. Nothing here opens a socket or reaches Kalshi
or Coinbase. One test starts a real thread through the default factory, to prove it carries the caller's context.
"""
from __future__ import annotations

import contextvars
import json
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest

from plugins.kalshi_desk import feed as feed_mod
from plugins.kalshi_desk.errors import KalshiError

T0 = 1796307700.0
T0_MS = 1796307700000
KALSHI = "https://external-api.kalshi.com/trade-api/v2"
SPOT_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
STREAM_URL = "wss://ws-feed.exchange.coinbase.com"
HOURLY = "KXBTCD-26DEC0310-T52699.99"
HOURLY_2 = "KXBTCD-26DEC0310-T52799.99"
WINDOW = "KXBTC15M-26DEC030930-30"
SLEEPS_ALLOWED = 500


class Runaway(BaseException):
    """Raised past ``SLEEPS_ALLOWED`` sleeps: a loop that never stops fails its test instead of hanging the run.
    A BaseException, so the feed's own ``except Exception`` cannot swallow it."""


class Clock:
    def __init__(self, start=T0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Sleeper:
    def __init__(self, clock):
        self.clock, self.between, self.slept = clock, None, []

    def __call__(self, seconds):
        self.slept.append(seconds)
        if len(self.slept) > SLEEPS_ALLOWED:
            raise Runaway(f"a feed loop slept {SLEEPS_ALLOWED} times without stopping")
        self.clock.advance(seconds)
        if self.between is not None:
            self.between()
        return False


class Loop:
    def __init__(self, target, name):
        self.target, self.name, self.started = target, name, False

    def start(self):
        self.started = True


class Threads:
    def __init__(self):
        self.made = []

    def __call__(self, target, name):
        loop = Loop(target, name)
        self.made.append(loop)
        return loop

    def named(self, name):
        return [loop for loop in self.made if loop.name == name]


class Http:
    def __init__(self, answer):
        self.answer, self.urls, self.timeouts = answer, [], []

    def __call__(self, url, timeout):
        self.urls.append(url)
        self.timeouts.append(timeout)
        result = self.answer(url)
        if isinstance(result, BaseException):
            raise result
        return json.dumps(result)


class Connector:
    """Hands out the scripted connections in order; an exception in the list is raised instead."""

    def __init__(self, clock, *outcomes):
        self.clock, self.outcomes, self.calls = clock, list(outcomes), []

    def __call__(self, url):
        self.calls.append((url, self.clock.now - T0))
        outcome = self.outcomes.pop(0) if self.outcomes else OSError("connection refused")
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class Stream:
    """A Coinbase connection: each recv first moves the clock, then returns (or raises) the next scripted item."""

    def __init__(self, clock, script, after):
        self.clock, self.script, self.after = clock, list(script), after
        self.sent, self.recv_timeouts, self.closed = [], [], False

    def send(self, text):
        self.sent.append(json.loads(text))

    def recv(self, timeout=None):
        self.recv_timeouts.append(timeout)
        if not self.script:
            return self.after()
        wait, item = self.script.pop(0)
        self.clock.advance(wait)
        if isinstance(item, BaseException):
            raise item
        return json.dumps(item)

    def close(self):
        self.closed = True


class Rig:
    def __init__(self, answer, *connections):
        self.clock = Clock()
        self.http = Http(answer)
        self.threads = Threads()
        self.sleeper = Sleeper(self.clock)
        self.connector = Connector(self.clock, *connections)
        self.feed = feed_mod.Feed(http_get=self.http, ws_connect=self.connector, clock=self.clock,
                                  sleeper=self.sleeper, thread_factory=self.threads)


def split(url):
    parts = urlsplit(url)
    return parts.path.removeprefix("/trade-api/v2"), dict(parse_qsl(parts.query))


def market_row(ticker, yes_bid, yes_ask, no_bid, no_ask, **extra):
    row = {
        "ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "title": "Bitcoin above the line?",
        "status": "active", "result": "", "floor_strike": 52699.99, "cap_strike": None, "strike_type": "greater",
        "yes_sub_title": "$52,700 or above", "open_time": "2026-12-03T14:00:00Z", "close_time": "2026-12-03T15:00:00Z",
        "yes_bid_dollars": yes_bid, "yes_ask_dollars": yes_ask, "no_bid_dollars": no_bid, "no_ask_dollars": no_ask,
        "last_price_dollars": yes_bid, "volume_fp": "1200.00", "yes_bid_size_fp": "140.00",
        "yes_ask_size_fp": "75.00", "no_bid_size_fp": "75.00", "no_ask_size_fp": "140.00",
    }
    row.update(extra)
    return row


def spot_answer(prices):
    def answer(url):
        if url == SPOT_URL:
            return {"data": {"amount": next(prices)}}
        return AssertionError(f"unexpected read {url}")
    return answer


def kalshi_answer(url):
    path, query = split(url)
    if url == SPOT_URL:
        return {"data": {"amount": "53056.10"}}
    if path == "/markets" and "tickers" in query:
        return {"markets": [market_row(name, "0.5200", "0.5400", "0.4600", "0.4800")
                            for name in query["tickers"].split(",")]}
    if path == BOOKS:
        return books_answer(url, lambda _name: {"yes_dollars": [["0.5200", "140.00"]], "no_dollars": [["0.4600", "75.00"]]})
    return AssertionError(f"unexpected read {url}")


BOOKS = "/markets/orderbooks"


def asked_books(url):
    """The tickers one multi-market order book read asked for, in order (Kalshi takes the key repeated)."""
    return parse_qs(urlsplit(url).query).get("tickers", [])


def books_answer(url, levels):
    """Kalshi's ``/markets/orderbooks`` answer: one entry per asked ticker, in request order."""
    return {"orderbooks": [{"ticker": name, "orderbook_fp": levels(name)} for name in asked_books(url)]}


def book_reads(urls):
    return [name for url in urls if split(url)[0] == BOOKS for name in asked_books(url)]


NO_LAG = {"yes_ask_gap_c": None, "no_ask_gap_c": None}


def lane(**values):
    """A whole poll lane view as ``/live`` gives it, with these values changed."""
    view = {"mode": "poll", "every_ms": 1000, "age_ms": None, "ok": True, "note": None, "cause": None,
            "stale_ms": None, "last_read_ms": None, "recovering": None}
    view.update(values)
    return view


def kalshi_lane(**values):
    return dict(lane(**values), list_lag=values.get("list_lag", NO_LAG))


def spot_lane(**values):
    view = lane(**{"mode": "stream", **values})
    view.pop("every_ms")
    return dict(view, source="Coinbase BTC-USD")


# ---- start and stop ---------------------------------------------------------------------------------------------

def test_nothing_runs_before_a_touch_then_three_loops_start_and_each_stops_after_30_idle_seconds():
    rig = Rig(kalshi_answer)
    assert rig.threads.made == []
    assert rig.feed.live()["feed"]["running"] is False

    rig.feed.touch(HOURLY, [WINDOW])
    assert [(loop.name, loop.started) for loop in rig.threads.made] == [
        ("kalshi-feed-spot", True), ("kalshi-feed-quotes", True), ("kalshi-feed-book", True)]
    assert rig.feed.live(HOURLY, [WINDOW])["feed"]["running"] is True
    rig.feed.touch(HOURLY, [WINDOW])
    assert len(rig.threads.made) == 3, "a second touch starts nothing new"

    for loop in rig.threads.made:
        rig.clock.now = T0
        loop.target()
    reads = [split(url) for url in rig.http.urls]
    # each loop reads once a second from the touch at 0 s through 30 s, then finds itself idle at 31 s and returns
    assert reads.count(("/markets", {"tickers": f"{HOURLY},{WINDOW}"})) == 31
    assert reads.count((BOOKS, {"tickers": HOURLY})) == 31
    assert rig.http.urls.count(SPOT_URL) == 31
    assert len(reads) == 93
    assert rig.feed.live()["feed"]["running"] is False

    rig.feed.touch(HOURLY, [])
    assert [loop.name for loop in rig.threads.made[3:]] == ["kalshi-feed-spot", "kalshi-feed-quotes",
                                                           "kalshi-feed-book"]
    before = len(rig.http.urls)
    rig.threads.made[1].target()
    assert len(rig.http.urls) == before, "a loop from the earlier run exits at once instead of doubling up"


def test_after_an_idle_stop_a_returning_pane_sees_no_old_prices_until_a_fresh_read():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [WINDOW])
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    rig.feed.read_spot_once()
    first = rig.feed.live(HOURLY, [WINDOW])
    assert sorted(first["markets"]) == [WINDOW, HOURLY] and first["book"] is not None and first["spot"] is not None

    rig.clock.advance(31)
    for loop in rig.threads.made:
        loop.target()
    assert rig.feed.live()["feed"]["running"] is False

    rig.feed.touch(HOURLY, [WINDOW])
    back = rig.feed.live(HOURLY, [WINDOW], since_seq=first["seq"])
    assert (back["markets"], back["book"], back["spot"], back["spot_tail"]) == ({}, None, None, [])
    assert back["feed"]["kalshi"] == kalshi_lane()
    assert back["feed"]["book"] == lane()
    assert back["feed"]["spot"] == spot_lane()

    rig.feed.read_quotes_once()
    fresh = rig.feed.live(HOURLY, [WINDOW])
    assert sorted(fresh["markets"]) == [WINDOW, HOURLY]
    assert fresh["markets"][HOURLY]["ts_ms"] == T0_MS + 31000
    assert fresh["feed"]["kalshi"]["age_ms"] == 0


def test_the_first_live_after_a_long_idle_carries_no_old_value_even_while_a_loop_still_sleeps_in_its_backoff():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [WINDOW], books=[HOURLY_2])
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    rig.feed.read_spot_once()
    assert rig.feed.live(HOURLY, [WINDOW], books=[HOURLY_2])["markets"]

    # ten minutes with the page not looked at; no loop has woken to notice the idle (each is asleep in a retry)
    rig.clock.advance(600)
    rig.feed.touch(HOURLY, [WINDOW], books=[HOURLY_2])
    back = rig.feed.live(HOURLY, [WINDOW], books=[HOURLY_2])
    assert (back["markets"], back["book"], back["books"], back["spot"], back["spot_tail"]) == ({}, None, {}, None, [])
    assert [back["feed"][name]["age_ms"] for name in ("kalshi", "book", "spot")] == [None, None, None], \
        "no lane says it is 600 s old: it says nothing until a fresh read"
    assert [back["feed"][name]["stale_ms"] for name in ("kalshi", "book", "spot")] == [None, None, None]


def test_stale_is_a_fixed_3_s_and_gone_a_fixed_15_s_however_far_the_lane_has_backed_off():
    answers = {"fail": False}

    def answer(url):
        if answers["fail"]:
            return too_many(url)
        return {"markets": [market_row(HOURLY, "0.5200", "0.5400", "0.4600", "0.4800")]}

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    answers["fail"] = True
    rig.clock.advance(1)
    assert rig.feed.read_quotes_once() == 2
    rig.clock.advance(2)
    assert rig.feed.read_quotes_once() == 5, "backed off to every 5 s: three of its reads would be 15 s"
    rig.clock.advance(1)
    shot = rig.feed.live(HOURLY, [])
    row = shot["markets"][HOURLY]
    assert (row["stale"], row["age_ms"]) == (True, 4000), "a 4 s slow answer is 4 s old, not hidden by the backoff"
    assert shot["feed"]["kalshi"]["stale_ms"] == 4000
    assert shot["feed"]["kalshi"]["ok"] is False
    assert shot["feed"]["kalshi"]["note"].startswith("Kalshi answered 429; slowed to every 5 s; quotes are 4 s old")

    rig.clock.advance(5)
    assert rig.feed.read_quotes_once() == 10
    rig.clock.advance(6)
    shot = rig.feed.live(HOURLY, [])
    assert shot["markets"][HOURLY]["age_ms"] == 15000
    rig.clock.advance(1)
    shot = rig.feed.live(HOURLY, [])
    assert shot["markets"] == {}, "16 s old is left out even though the lane now reads every 10 s"
    assert shot["feed"]["kalshi"]["note"].endswith("1 market over 15 s old left out")


class FirstThreeFail(Threads):
    def __call__(self, target, name):
        if len(self.made) < 3:
            self.made.append(None)
            raise RuntimeError("no threads left")
        return super().__call__(target, name)


def test_a_loop_that_cannot_start_says_so_waits_5_s_before_trying_again_and_clears_on_a_good_read():
    clock = Clock()
    threads = FirstThreeFail()
    feed = feed_mod.Feed(http_get=Http(kalshi_answer), ws_connect=Connector(clock), clock=clock,
                         sleeper=Sleeper(clock), thread_factory=threads)
    feed.touch(HOURLY, [])
    shot = feed.live(HOURLY, [])
    assert shot["feed"]["running"] is False
    assert (shot["feed"]["kalshi"]["ok"], shot["feed"]["kalshi"]["note"]) == (
        False, "the quotes loop could not start: RuntimeError: no threads left")
    assert shot["feed"]["spot"]["note"] == "the spot loop could not start: RuntimeError: no threads left"

    clock.advance(4)
    feed.touch(HOURLY, [])
    assert len(threads.made) == 3, "inside the 5 s wait a touch starts nothing"

    clock.advance(1)
    feed.touch(HOURLY, [])
    assert [loop.name for loop in threads.made[3:]] == ["kalshi-feed-spot", "kalshi-feed-quotes", "kalshi-feed-book"]
    shot = feed.live(HOURLY, [])
    assert shot["feed"]["running"] is True
    assert (shot["feed"]["kalshi"]["ok"], shot["feed"]["kalshi"]["note"]) == (
        False, "the quotes loop could not start: RuntimeError: no threads left"), "the reason stays until a good read"

    feed.read_quotes_once()
    assert (feed.live(HOURLY, [])["feed"]["kalshi"]["ok"], feed.live(HOURLY, [])["feed"]["kalshi"]["note"]) == (
        True, None)


def test_a_loop_that_raises_says_why_is_restarted_only_after_its_wait_doubling_and_clears_on_a_good_read():
    rig = Rig(kalshi_answer)

    def broken():
        raise KeyError("ticker")

    rig.feed.read_quotes_once = broken
    rig.feed.touch(HOURLY, [])
    rig.threads.named("kalshi-feed-quotes")[0].target()
    stopped = "the quotes loop stopped: KeyError: 'ticker'"
    for _ in range(3):
        rig.feed.touch(HOURLY, [])
        lane = rig.feed.live(HOURLY, [])["feed"]["kalshi"]
        assert (lane["ok"], lane["note"]) == (False, stopped)
    assert len(rig.threads.named("kalshi-feed-quotes")) == 1, "no respawn on every request"

    rig.clock.advance(5)
    rig.feed.touch(HOURLY, [])
    assert len(rig.threads.named("kalshi-feed-quotes")) == 2
    rig.threads.named("kalshi-feed-quotes")[1].target()
    rig.clock.advance(5)
    rig.feed.touch(HOURLY, [])
    assert len(rig.threads.named("kalshi-feed-quotes")) == 2, "the second crash waits 10 s"
    rig.clock.advance(5)
    rig.feed.touch(HOURLY, [])
    assert len(rig.threads.named("kalshi-feed-quotes")) == 3
    assert rig.feed.live(HOURLY, [])["feed"]["kalshi"]["note"] == stopped

    del rig.feed.read_quotes_once
    rig.feed.read_quotes_once()
    lane = rig.feed.live(HOURLY, [])["feed"]["kalshi"]
    assert (lane["ok"], lane["note"]) == (True, None)


def test_stop_ends_every_loop_after_its_current_read_and_a_later_touch_starts_nothing():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [])
    rig.sleeper.between = rig.feed.stop
    rig.threads.named("kalshi-feed-quotes")[0].target()
    rig.threads.named("kalshi-feed-book")[0].target()
    rig.threads.named("kalshi-feed-spot")[0].target()
    assert [split(url)[0] for url in rig.http.urls] == ["/markets"], \
        "the quotes loop finished the read it was on and left; the book and spot loops saw the stop before reading"
    assert rig.feed.live()["feed"]["running"] is False
    rig.feed.touch(HOURLY, [])
    assert len(rig.threads.made) == 3


def test_shared_makes_one_feed_per_process_and_starts_nothing(monkeypatch):
    monkeypatch.setattr(feed_mod, "_SHARED", None)
    first = feed_mod.shared()
    assert feed_mod.shared() is first
    assert first.live()["feed"]["running"] is False


def test_the_default_thread_factory_makes_an_unstarted_named_daemon_thread_under_the_callers_context():
    scope = contextvars.ContextVar("kalshi_feed_test_scope", default="none")
    seen = []

    def spawn():
        scope.set("the spawner's")
        return feed_mod._context_thread(lambda: seen.append(scope.get()), "kalshi-feed-test")

    thread = contextvars.copy_context().run(spawn)
    assert (thread.name, thread.daemon, thread.ident) == ("kalshi-feed-test", True, None), "not started yet"
    thread.start()
    thread.join(5)
    assert seen == ["the spawner's"]


def test_every_upstream_read_carries_the_2_5_second_timeout():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    rig.feed.read_spot_once()
    assert len(rig.http.timeouts) == 3
    assert set(rig.http.timeouts) == {feed_mod.READ_TIMEOUT} == {2.5}


def test_each_lane_says_how_long_its_last_read_took():
    def slow(url):
        rig.clock.advance(0.75 if split(url)[0] == "/markets" else 0.25)
        return kalshi_answer(url)

    rig = Rig(slow)
    rig.feed.touch(HOURLY, [])
    assert {name: view["last_read_ms"] for name, view in rig.feed.live(HOURLY)["feed"].items()
            if isinstance(view, dict)} == {"kalshi": None, "book": None, "spot": None}
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    rig.feed.read_spot_once()
    lanes = rig.feed.live(HOURLY)["feed"]
    assert (lanes["kalshi"]["last_read_ms"], lanes["book"]["last_read_ms"], lanes["spot"]["last_read_ms"]) == (
        750, 250, 250)


def test_a_failed_read_still_says_how_long_it_took():
    def timed_out(url):
        rig.clock.advance(2.5)
        return TimeoutError("timed out")

    rig = Rig(timed_out)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    lane_view = rig.feed.live(HOURLY)["feed"]["kalshi"]
    assert (lane_view["last_read_ms"], lane_view["ok"]) == (2500, False)
    assert lane_view["cause"] == "Kalshi read failed: public read failed: timed out; slowed to every 2 s"


def test_a_lane_never_starts_a_second_read_while_its_last_one_is_still_out():
    inner = []

    def answer(url):
        if not inner:
            # another caller asks the same lane to read while this read is still out
            inner.append(rig.feed.read_quotes_once())
            inner.append(rig.feed.read_book_once())
        return kalshi_answer(url)

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [])
    assert rig.feed.read_quotes_once() == 1
    assert inner[0] == 1, "the second quotes read returned the lane's period without reading"
    assert [split(url)[0] for url in rig.http.urls] == ["/markets", BOOKS], \
        "only the book read (a different lane) went out while the quotes read was out"
    assert rig.feed.read_quotes_once() == 1
    assert [split(url)[0] for url in rig.http.urls].count("/markets") == 2, "the lock is free again after the read"


def test_each_feed_has_its_own_boot_id_so_a_client_can_tell_a_restart():
    rig = Rig(kalshi_answer)
    boot = rig.feed.live()["boot"]
    assert len(boot) == 16 and int(boot, 16) >= 0
    assert rig.feed.live()["boot"] == boot
    assert Rig(kalshi_answer).feed.live()["boot"] != boot


# ---- quotes and book --------------------------------------------------------------------------------------------

def test_one_quotes_read_asks_for_every_watched_market_in_one_request_and_keeps_only_watched_ones():
    def answer(url):
        return {"markets": [
            market_row(HOURLY, "0.9290", "0.9310", "0.0690", "0.0710"),
            market_row(HOURLY_2, "0.0420", "0.0450", "0.9550", "0.9580", floor_strike=52799.99),
            market_row("KXBTCD-26DEC0310-T99999.99", "0.0100", "0.0200", "0.9800", "0.9900"),
        ]}

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [HOURLY_2, WINDOW])
    assert rig.feed.read_quotes_once() == 1
    assert [split(url) for url in rig.http.urls] == [("/markets", {"tickers": f"{HOURLY},{HOURLY_2},{WINDOW}"})]

    rig.clock.advance(0.5)
    shot = rig.feed.live(HOURLY, [HOURLY_2, WINDOW], owner="default")
    assert sorted(shot["markets"]) == [HOURLY, HOURLY_2], "a watched market with no data yet is simply absent"
    first = shot["markets"][HOURLY]
    assert {key: first[key] for key in ("ticker", "event_ticker", "line", "strike_type", "cap", "yes_bid_cents",
                                         "yes_ask_cents", "no_bid_cents", "no_ask_cents", "yes_bid_dollars",
                                         "yes_ask_dollars", "yes_bid_size", "yes_ask_size", "close_time", "ts_ms")} == {
        "ticker": HOURLY, "event_ticker": "KXBTCD-26DEC0310", "line": 52699.99, "strike_type": "greater", "cap": None,
        "yes_bid_cents": 92, "yes_ask_cents": 94, "no_bid_cents": 6, "no_ask_cents": 8,
        "yes_bid_dollars": "0.9290", "yes_ask_dollars": "0.9310", "yes_bid_size": 140, "yes_ask_size": 75,
        "close_time": "2026-12-03T15:00:00Z", "ts_ms": T0_MS,
    }
    assert shot["markets"][HOURLY_2]["yes_bid_dollars"] == "0.0420"
    assert shot["seq"] == 1
    assert shot["server_ms"] == T0_MS + 500
    assert shot["owner"] == "default"
    assert shot["feed"]["kalshi"] == kalshi_lane(age_ms=500, last_read_ms=0)
    assert (first["quote_source"], first["quote_ts_ms"]) == ("list", T0_MS), "no book read yet: the listed quote"
    assert first["listed"] == {"yes_bid_dollars": "0.9290", "yes_ask_dollars": "0.9310", "no_bid_dollars": "0.0690",
                               "no_ask_dollars": "0.0710", "ts_ms": T0_MS}
    assert "stale" not in first
    assert shot["book"] is None and shot["books"] == {}
    assert shot["spot"] is None and shot["spot_tail"] == []


def test_a_quote_older_than_three_reads_is_still_shown_marked_stale_with_its_age_until_15_s_then_left_out():
    listed = {"rows": [market_row(HOURLY, "0.5200", "0.5400", "0.4600", "0.4800"),
                       market_row(HOURLY_2, "0.4200", "0.4400", "0.5600", "0.5800")]}
    rig = Rig(lambda url: {"markets": listed["rows"]})
    rig.feed.touch(HOURLY, [HOURLY_2, WINDOW])
    rig.feed.read_quotes_once()
    listed["rows"] = listed["rows"][:1]
    for _ in range(3):
        rig.clock.advance(1)
        rig.feed.read_quotes_once()
    shot = rig.feed.live(HOURLY, [HOURLY_2])
    assert "stale" not in shot["markets"][HOURLY_2], "3 s old is not stale yet"
    assert shot["feed"]["kalshi"]["ok"] is True

    rig.clock.advance(1)
    rig.feed.read_quotes_once()
    shot = rig.feed.live(HOURLY, [HOURLY_2])
    assert sorted(shot["markets"]) == [HOURLY, HOURLY_2], "a stale quote is shown, not blanked"
    old = shot["markets"][HOURLY_2]
    assert (old["stale"], old["age_ms"], old["yes_ask_dollars"], old["quote_source"]) == (True, 4000, "0.4400", "list")
    assert "stale" not in shot["markets"][HOURLY]
    stale_note = "quotes are 4 s old; showing the ones last read"
    assert shot["feed"]["kalshi"] == kalshi_lane(age_ms=0, ok=False, note=stale_note, stale_ms=4000, last_read_ms=0)

    rig.clock.advance(11)
    shot = rig.feed.live(HOURLY, [HOURLY_2])
    assert {name: row["age_ms"] for name, row in shot["markets"].items()} == {HOURLY: 11000, HOURLY_2: 15000}, \
        "15 s old is still shown"
    assert shot["feed"]["kalshi"]["note"] == "quotes are 15 s old; showing the ones last read"

    rig.clock.advance(1)
    shot = rig.feed.live(HOURLY, [HOURLY_2])
    assert sorted(shot["markets"]) == [HOURLY]
    assert shot["feed"]["kalshi"]["note"] == "quotes are 12 s old; showing the ones last read; 1 market over 15 s old left out"
    assert shot["feed"]["kalshi"]["stale_ms"] == 12000

    rig.clock.advance(4)
    shot = rig.feed.live(HOURLY, [HOURLY_2])
    assert shot["markets"] == {}
    assert shot["feed"]["kalshi"]["note"] == "2 markets over 15 s old left out"


def test_the_book_is_the_selected_markets_levels_best_first_with_kalshis_exact_dollar_strings():
    def answer(url):
        return books_answer(url, lambda _name: {
            "yes_dollars": [["0.0420", "1379.83"], ["0.0500", "10.00"], ["0.9290", "2.50"]],
            "no_dollars": [["0.0700", "845.82"], ["0.0710", "1.00"]],
        })

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [WINDOW])
    assert rig.feed.read_book_once() == 1
    assert [split(url) for url in rig.http.urls] == [(BOOKS, {"tickers": HOURLY})]
    assert rig.feed.live(HOURLY, [WINDOW])["book"] == {
        "ticker": HOURLY, "ts_ms": T0_MS,
        "yes_bids": [[92, "0.9290", 2.5], [5, "0.0500", 10.0], [4, "0.0420", 1379.83]],
        "no_bids": [[7, "0.0710", 1.0], [7, "0.0700", 845.82]],
    }
    assert rig.feed.live(WINDOW, [HOURLY])["book"] is None, "the book is for the asked-for ticker only"


def test_the_book_keeps_at_most_15_levels_a_side_and_every_selected_market_is_read_the_newest_first():
    def answer(url):
        prices = [f"0.{cents:02d}00" for cents in range(1, 21)]
        return books_answer(url, lambda _name: {"yes_dollars": [[price, "1.00"] for price in prices],
                                                "no_dollars": None})

    rig = Rig(answer)
    rig.feed.touch(WINDOW, [])
    rig.clock.advance(1)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_book_once()
    assert book_reads(rig.http.urls) == [HOURLY, WINDOW]
    book = rig.feed.live(HOURLY, [])["book"]
    assert [level[1] for level in book["yes_bids"]] == [f"0.{cents:02d}00" for cents in range(20, 5, -1)]
    assert book["yes_bids"][0] == [20, "0.2000", 1.0]
    assert book["no_bids"] == []
    assert rig.feed.live(WINDOW, [])["book"]["ticker"] == WINDOW, "the other pane's book is fresh too"


def test_every_asked_book_is_one_multi_market_read_with_the_ticker_key_repeated():
    names = [f"KXBTCD-26DEC0310-T5{n:02d}99.99" for n in range(10)]
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [], books=names)
    assert rig.feed.read_book_once() == 1
    url, = rig.http.urls
    assert urlsplit(url).path == "/trade-api/v2/markets/orderbooks"
    assert urlsplit(url).query == "&".join(f"tickers={name}" for name in [HOURLY, *names])
    assert rig.http.timeouts == [feed_mod.READ_TIMEOUT]
    shot = rig.feed.live(HOURLY, [], books=names)
    assert sorted(shot["books"]) == sorted(names) and shot["book"]["ticker"] == HOURLY
    assert {book["ts_ms"] for book in shot["books"].values()} == {T0_MS}
    assert shot["feed"]["book"]["note"] is None, "11 books fit in one read"


def test_a_ticker_kalshi_leaves_out_of_the_answer_keeps_its_last_book_and_an_unasked_one_is_ignored():
    answers = iter([
        {"orderbooks": [{"ticker": HOURLY, "orderbook_fp": {"yes_dollars": [["0.5000", "3.00"]], "no_dollars": []}},
                        {"ticker": WINDOW, "orderbook_fp": {"yes_dollars": [["0.4000", "2.00"]], "no_dollars": []}}]},
        {"orderbooks": [{"ticker": HOURLY, "orderbook_fp": {"yes_dollars": [["0.5100", "3.00"]], "no_dollars": []}},
                        {"ticker": "KXBTCD-NOT-ASKED", "orderbook_fp": {"yes_dollars": [], "no_dollars": []}}]},
    ])
    rig = Rig(lambda url: next(answers))
    rig.feed.touch(HOURLY, [], books=[WINDOW])
    rig.feed.read_book_once()
    rig.clock.advance(1)
    rig.feed.read_book_once()
    shot = rig.feed.live(HOURLY, [], books=[WINDOW])
    assert (shot["book"]["yes_bids"], shot["book"]["ts_ms"]) == ([[51, "0.5100", 3.0]], T0_MS + 1000)
    assert (shot["books"][WINDOW]["yes_bids"], shot["books"][WINDOW]["ts_ms"]) == ([[40, "0.4000", 2.0]], T0_MS)
    assert "KXBTCD-NOT-ASKED" not in shot["books"]


def test_a_garbled_multi_market_answer_is_a_failed_read_that_slows_the_lane():
    rig = Rig(lambda url: {"orderbook_fp": {"yes_dollars": [], "no_dollars": []}})
    rig.feed.touch(HOURLY, [])
    assert rig.feed.read_book_once() == 2
    assert rig.feed.live(HOURLY, [])["feed"]["book"]["note"] == (
        "Kalshi read failed: orderbooks payload has no orderbooks list; slowed to every 2 s")


def test_more_selected_markets_than_one_read_takes_share_the_reads_and_the_newest_is_read_every_time():
    cap = feed_mod.BOOKS_PER_READ
    tickers = [f"KXBTCD-26DEC0310-T5{n:02d}99.99" for n in range(cap + 2)]
    rig = Rig(kalshi_answer)
    for name in tickers:
        rig.clock.advance(0.01)
        rig.feed.touch(name, [])
    rounds = []
    for _ in range(3):
        before = len(rig.http.urls)
        rig.feed.read_book_once()
        rounds.append(book_reads(rig.http.urls[before:]))
    newest, rest = tickers[-1], tickers[-2::-1]
    slots = cap - 1
    assert rounds == [
        [newest, *rest[:slots]],
        [newest, *rest[slots:], *rest[:2 * slots - len(rest)]],
        [newest, *(rest[2 * slots - len(rest):] + rest)[:slots]],
    ]
    assert {name for read in rounds[:2] for name in read} == set(tickers), "every book within two reads"
    assert rig.feed.live(newest, [])["feed"]["book"]["note"] == f"{cap + 2} books, each read every 2 s"


def test_priority_books_are_read_every_time_after_the_selected_market_and_before_the_other_asked_books():
    cap = feed_mod.BOOKS_PER_READ
    others = [f"KXBTCD-26DEC0310-T5{n:02d}99.99" for n in range(cap)]
    legs = [f"KXBTC15M-26DEC0310{n}-30" for n in range(4)]
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [], books=others)
    rig.clock.advance(0.5)
    rig.feed.touch(None, [], priority_books=legs)
    rig.clock.advance(0.5)
    rig.feed.touch(HOURLY, [], books=others)
    reads = []
    for _ in range(3):
        before = len(rig.http.urls)
        rig.feed.read_book_once()
        reads.append(book_reads(rig.http.urls[before:]))
    for read in reads:
        assert len(read) == cap
        assert read[:5] == [HOURLY, *legs], "the selected market first, then every priority book"
    assert {name for read in reads for name in read} >= set(others), "the other asked books share the rest"
    assert rig.feed.live(HOURLY, [])["feed"]["book"]["note"] == f"{cap + 5} books, each read every 2 s"
    shot = rig.feed.live(None, legs)
    assert {name: row["quote_source"] for name, row in shot["markets"].items()} == {}, "no quotes read yet"
    rig.feed.read_quotes_once()
    shot = rig.feed.live(None, legs)
    assert {row["quote_source"] for row in shot["markets"].values()} == {"book"}, "priority books are quoted too"


def test_the_contests_legs_the_portfolios_held_books_and_the_pinned_rail_share_one_read_selected_first():
    """The desk's /live asks its plan (held and selected books, then pins, at most MAX_BOOKS) and the contest
    runner asks its legs as priority books: with an open 15-minute and hourly window that is one read a second,
    the selected market, then the legs, then every held and pinned book."""
    held = [f"KXBTCD-26DEC0310-T5{n:02d}99.99" for n in range(3)]
    pins = [f"KXETH15M-26DEC030930-{n}" for n in range(4)]
    legs = [WINDOW, *(f"KXBTCD-26DEC0310-B5{n}250" for n in range(4))]
    rig = Rig(kalshi_answer)
    rig.feed.set_pinned(pins)
    quoted, booked = rig.feed.plan(HOURLY, [*held, HOURLY], books=[*held, HOURLY])
    assert booked == [*held, HOURLY, *pins], "the pane's books, then the pins, all inside MAX_BOOKS"
    rig.feed.touch(HOURLY, quoted, books=booked)
    rig.feed.touch(tickers=tuple(legs), priority_books=tuple(legs))
    assert 1 + len(legs) + feed_mod.MAX_BOOKS - 1 <= feed_mod.BOOKS_PER_READ
    rig.feed.read_book_once()
    read = book_reads(rig.http.urls)
    assert read == [HOURLY, *legs, *held, *pins], "one read: the selected market, the contest's legs, then the rest"
    assert rig.feed.live(HOURLY, [])["feed"]["book"]["note"] is None, "every book fits one read, so no note"
    shot = rig.feed.live(HOURLY, [*held, *pins], books=[*held, *pins])
    assert set(shot["books"]) >= {*held, *pins}, "the held and pinned books come back to the Portfolio and the rail"


def test_when_the_selected_market_and_priority_books_fill_a_read_the_lane_says_only_they_are_read():
    cap = feed_mod.BOOKS_PER_READ
    legs = [f"KXBTC15M-26DEC0310{n:02d}-30" for n in range(cap)]
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [], books=[WINDOW], priority_books=legs)
    rig.feed.read_book_once()
    assert book_reads(rig.http.urls) == [HOURLY, *legs[:cap - 1]]
    assert rig.feed.live(HOURLY, [])["feed"]["book"]["note"] == f"{cap + 2} books; only the first {cap} are read"


def test_a_book_older_than_three_reads_is_shown_stale_with_its_age_and_still_prices_its_row_then_goes_after_15_s():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    rig.clock.advance(3)
    shot = rig.feed.live(HOURLY, [])
    assert (shot["book"]["ticker"], "stale" in shot["book"]) == (HOURLY, False)
    assert shot["markets"][HOURLY]["quote_source"] == "book"

    rig.clock.advance(1)
    rig.feed.read_quotes_once()
    shot = rig.feed.live(HOURLY, [])
    assert (shot["book"]["stale"], shot["book"]["age_ms"], shot["book"]["yes_bids"]) == (
        True, 4000, [[52, "0.5200", 140.0]]), "a stale book is shown with its age, not blanked"
    row = shot["markets"][HOURLY]
    # item 6 (e2e runs 14, 15): the card showed the listed quote while the book widget showed the last book ask
    assert (row["quote_source"], row["stale"], row["age_ms"], row["quote_ts_ms"]) == ("book", True, 4000, T0_MS), (
        "a stale book still prices its row, marked stale with the book's age")
    assert (row["yes_bid_dollars"], row["yes_bid_cents"]) == ("0.5200", 52), "the last book, the same row the ladder draws"
    assert row["listed"]["ts_ms"] == T0_MS + 4000, "the listed quote stays only under listed"
    assert shot["feed"]["kalshi"]["list_lag"] == NO_LAG, "no gap is measured against a stale book"
    assert shot["feed"]["book"] == lane(age_ms=4000, ok=False, note="the book is 4 s old; showing the one last read",
                                        stale_ms=4000, last_read_ms=0)

    rig.clock.advance(12)
    shot = rig.feed.live(HOURLY, [])
    assert shot["book"] is None
    assert shot["feed"]["book"]["note"] == "1 market over 15 s old left out"
    rig.feed.read_book_once()
    assert rig.feed.live(HOURLY, [])["book"]["ts_ms"] == T0_MS + 16000


def test_item_6_while_the_book_is_stale_the_row_keeps_the_last_book_price_never_a_fresher_listed_one():
    """e2e runs 14 and 15: once the book aged past 3 s the row switched to the listed 52 cents while the Order book
    still drew its last ask of 53. Card, ladder, ticket and marks read one row, so it keeps the book's price."""
    def answer(url):
        path, _query = split(url)
        if path == BOOKS:
            return books_answer(url, lambda _name: {"yes_dollars": [["0.4600", "10.00"]], "no_dollars": [["0.4700", "12.00"]]})
        if path == "/markets":
            return {"markets": [market_row(HOURLY, "0.4500", "0.5200", "0.4800", "0.5500")]}
        return kalshi_answer(url)

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    rig.clock.advance(4)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    shot = rig.feed.live(HOURLY, [])
    row, book = shot["markets"][HOURLY], shot["book"]
    assert (book["stale"], row["stale"], row["age_ms"]) == (True, True, 4000)
    assert (row["yes_ask_dollars"], row["yes_ask_cents"], row["yes_bid_cents"]) == ("0.5300", 53, 46), (
        "the stale book's ask (1 - 0.47), the one the ladder shows, not the listed 52")
    assert (row["no_ask_cents"], row["no_bid_cents"]) == (54, 47)
    assert row["listed"]["yes_ask_dollars"] == "0.5200", "the listed quote is kept apart, under listed"
    assert row["quote_source"] == "book"

    rig.clock.advance(12)
    gone = rig.feed.live(HOURLY, [])
    assert gone["book"] is None and gone["markets"][HOURLY]["quote_source"] == "list", (
        "past 15 s the book is dropped and the row says it is the listed quote")


# ---- backoff ----------------------------------------------------------------------------------------------------

def too_many(url):
    return HTTPError(url, 429, "Too Many Requests", None, None)


def test_429s_slow_the_quotes_to_2_5_10_s_and_each_30_s_of_clean_reads_steps_back_one_step():
    script = iter([429, 429, 429, 429])

    def answer(url):
        if next(script, "ok") == 429:
            return too_many(url)
        return {"markets": [market_row(HOURLY, "0.5200", "0.5400", "0.4600", "0.4800")]}

    rig = Rig(answer)
    changes = []
    for _ in range(40):
        rig.feed.touch(HOURLY, [])
        delay = rig.feed.read_quotes_once()
        lane = rig.feed.live(HOURLY, [])["feed"]["kalshi"]
        if not changes or changes[-1][1] != delay:
            changes.append((rig.clock.now - T0, delay, lane["every_ms"], lane["ok"], lane["note"]))
        if delay == 1:
            break
        rig.clock.advance(delay)
    slowed = "Kalshi answered 429; slowed to every {} s"
    back = "Kalshi is answering again; reads are back to every 1 s in {} s"
    # item 3: the first clean read ends the blame; while the interval steps down the lane says when it is back
    assert changes == [
        (0, 2, 2000, False, slowed.format(2)),
        (2, 5, 5000, False, slowed.format(5)),
        (7, 10, 10000, False, slowed.format(10)),
        (57, 5, 5000, True, back.format(60)),
        (87, 2, 2000, True, back.format(30)),
        (117, 1, 1000, True, None),
    ]


def test_item_3_the_first_clean_read_clears_the_cause_and_the_lane_counts_down_to_every_second():
    """e2e (10 runs on the slow phase, 2 on the 429 phase): the banner blamed Kalshi for 57 s of clean reads
    because the cause stayed until the lane was back to every second."""
    script = iter([429, 429])

    def answer(url):
        if next(script, "ok") == 429:
            return too_many(url)
        return {"markets": [market_row(HOURLY, "0.5200", "0.5400", "0.4600", "0.4800")]}

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [])
    assert rig.feed.read_quotes_once() == 2
    rig.clock.advance(2)
    assert rig.feed.read_quotes_once() == 5
    failing = rig.feed.live(HOURLY, [])["feed"]["kalshi"]
    assert (failing["ok"], failing["cause"], failing["recovering"]) == (
        False, "Kalshi answered 429; slowed to every 5 s", None)
    rig.clock.advance(5)
    rig.feed.touch(HOURLY, [])
    assert rig.feed.read_quotes_once() == 5, "one clean read does not jump the interval"
    clean = rig.feed.live(HOURLY, [])["feed"]["kalshi"]
    assert (clean["ok"], clean["cause"]) == (True, None), "no cause survives a clean read"
    assert clean["recovering"] == {"every_ms": 5000, "back_to_ms": 1000, "in_ms": 60000, "source": "Kalshi"}
    assert clean["note"] == "Kalshi is answering again; reads are back to every 1 s in 60 s"
    rig.clock.advance(4)
    later = rig.feed.live(HOURLY, [])["feed"]["kalshi"]
    assert later["recovering"]["in_ms"] == 56000 and "answered 429" not in str(later)


def test_a_failed_or_garbled_read_is_a_sentence_and_the_loop_slows_instead_of_raising():
    answers = iter([URLError("connection refused"), {"markets": "nope"}])
    rig = Rig(lambda url: next(answers))
    rig.feed.touch(HOURLY, [])
    assert rig.feed.read_quotes_once() == 2
    assert rig.feed.live(HOURLY, [])["feed"]["kalshi"]["note"] == (
        "Kalshi read failed: public read failed: <urlopen error connection refused>; slowed to every 2 s")
    assert rig.feed.read_quotes_once() == 5
    assert rig.feed.live(HOURLY, [])["feed"]["kalshi"]["note"] == (
        "Kalshi read failed: markets payload has no markets list; slowed to every 5 s")


def test_the_book_backs_off_on_its_own_and_leaves_the_quotes_lane_alone():
    def answer(url):
        if split(url)[0] == BOOKS:
            return too_many(url)
        return kalshi_answer(url)

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    assert rig.feed.read_book_once() == 2
    lanes = rig.feed.live(HOURLY, [])["feed"]
    slowed = "Kalshi answered 429; slowed to every 2 s"
    assert lanes["book"] == lane(every_ms=2000, ok=False, note=slowed, cause=slowed, last_read_ms=0)
    assert lanes["kalshi"] == kalshi_lane(age_ms=0, last_read_ms=0)


# ---- spot -------------------------------------------------------------------------------------------------------

def ticker(price, product="BTC-USD"):
    return {"type": "ticker", "product_id": product, "price": price, "best_bid": price, "best_ask": price,
            "time": "2026-12-03T14:21:40.123456Z"}


HEARTBEAT = {"type": "heartbeat", "product_id": "BTC-USD", "sequence": 1}
SUBSCRIBED = {"type": "subscriptions", "channels": [{"name": "ticker", "product_ids": ["BTC-USD"]}]}


def test_the_spot_stream_reconnects_after_a_refusal_and_its_ticks_fill_a_one_point_per_second_tail():
    rig = Rig(spot_answer(iter(["52999.00"])))
    shots = []

    def look_then_stop():
        shots.append(rig.feed.live())
        rig.feed.stop()
        return json.dumps(HEARTBEAT)

    stream = Stream(rig.clock, [
        (0.25, SUBSCRIBED),
        (0, ticker("53056.10")),
        (0.25, ticker("53056.50")),
        (0.25, HEARTBEAT),
        (0.5, ticker("53057.00")),
        (1.0, ticker("3000.00", product="ETH-USD")),
        (1.0, TimeoutError()),
        (0, ticker("53058.25")),
    ], after=look_then_stop)
    rig.connector.outcomes = [OSError("connection refused"), stream]
    rig.sleeper.between = lambda: rig.feed.touch()

    rig.feed.touch()
    rig.threads.named("kalshi-feed-spot")[0].target()

    assert rig.connector.calls == [(STREAM_URL, 0), (STREAM_URL, 1)]
    assert rig.http.urls == [SPOT_URL], "one REST read covered the second the stream was down"
    assert stream.sent == [{"type": "subscribe", "product_ids": ["BTC-USD"], "channels": ["ticker", "heartbeat"]}]
    assert set(stream.recv_timeouts) == {1.0}
    assert stream.closed is True
    shot = shots[0]
    assert shot["spot"] == {"price": "53058.25", "ts_ms": T0_MS + 4250}
    assert shot["spot_tail"] == [[T0_MS, "52999.00"], [T0_MS + 1000, "53056.50"], [T0_MS + 2000, "53057.00"],
                                 [T0_MS + 4000, "53058.25"]]
    assert shot["feed"]["spot"] == spot_lane(age_ms=0, last_read_ms=0), "the one REST read before the stream came up"


def test_when_the_stream_keeps_failing_spot_polls_rest_every_second_and_retries_the_stream_with_backoff():
    prices = iter(f"{53000 + n}.00" for n in range(1000))
    rig = Rig(spot_answer(prices))
    shots = []

    def between():
        shots.append(rig.feed.live())
        if rig.clock.now - T0 < 20:
            rig.feed.touch()

    rig.sleeper.between = between
    rig.feed.touch()
    rig.threads.named("kalshi-feed-spot")[0].target()

    assert [at for _url, at in rig.connector.calls] == [0, 1, 3, 8, 18, 48]
    assert rig.http.urls == [SPOT_URL] * 50
    assert set(rig.sleeper.slept) == {1}
    last = shots[-1]
    assert last["spot_tail"] == [[T0_MS + 1000 * n, f"{53000 + n}.00"] for n in range(50)]
    reconnecting = ("spot stream reconnecting (could not connect: OSError: connection refused); polling Coinbase "
                    "every 1 s")
    assert last["feed"]["spot"] == spot_lane(mode="poll", age_ms=1000, note=reconnecting, cause=reconnecting,
                                             last_read_ms=0)
    after = rig.feed.live()
    assert (after["spot"], after["spot_tail"], after["feed"]["spot"]["note"]) == (None, [], None), \
        "the idle stop dropped what the lane held"


def test_without_the_websockets_package_spot_says_so_once_and_polls_and_says_so_again_after_a_restart():
    rig = Rig(spot_answer(f"{53000 + n}.00" for n in range(100)))
    rig.connector.outcomes = [ImportError("No module named 'websockets'")]
    shots = []
    rig.sleeper.between = lambda: shots.append(rig.feed.live())
    rig.feed.touch()
    rig.threads.named("kalshi-feed-spot")[0].target()
    assert len(rig.connector.calls) == 1, "a missing package is not retried"
    assert rig.http.urls == [SPOT_URL] * 31
    unavailable = ("spot stream unavailable: the websockets package is not available (No module named 'websockets'); "
                   "polling Coinbase every 1 s")
    assert (shots[-1]["feed"]["spot"]["note"], shots[-1]["feed"]["spot"]["mode"]) == (unavailable, "poll")

    rig.feed.touch()
    rig.feed.read_spot_once()
    assert (rig.feed.live()["feed"]["spot"]["note"], rig.feed.live()["feed"]["spot"]["mode"]) == (unavailable, "poll")
    assert len(rig.connector.calls) == 1


def test_a_spot_rest_failure_while_the_stream_is_down_is_named_and_slows_the_poll():
    rig = Rig(lambda url: HTTPError(url, 429, "Too Many Requests", None, None))
    rig.feed.touch()
    assert rig.feed.read_spot_once() == 2
    assert rig.feed.live()["feed"]["spot"]["note"] == "Coinbase answered 429; slowed to every 2 s"
    assert rig.feed.live()["feed"]["spot"]["ok"] is False


def script_ran_out():
    raise AssertionError("the scripted stream ran out")


def stream_until_first_sleep(script):
    """Runs the spot loop on one scripted connection; returns ``(rig, live at the first sleep)``. The REST spot
    fails, so whatever spot the feed holds came from the stream. A script that runs out ends the session with
    that reason, so a broken check fails the test instead of spinning."""
    rig = Rig(lambda url: URLError("no REST in this test"))
    shots = []

    def first_sleep():
        if not shots:
            shots.append(rig.feed.live())
            rig.feed.stop()

    rig.sleeper.between = first_sleep
    rig.connector.outcomes = [Stream(rig.clock, script, after=script_ran_out)]
    rig.feed.touch()
    rig.threads.named("kalshi-feed-spot")[0].target()
    return rig, shots[0]


def test_a_stream_silent_for_10_seconds_is_dropped_and_spot_falls_back_to_rest():
    stream = [(0, SUBSCRIBED)] + [(1.0, TimeoutError()) for _ in range(11)]
    rig, shot = stream_until_first_sleep(stream)
    assert shot["feed"]["spot"]["note"].startswith("spot stream reconnecting (no message for 10 s); polling Coinbase")
    assert shot["feed"]["spot"]["mode"] == "poll"
    assert rig.http.urls == [SPOT_URL], "a REST read followed the dead socket at once"


def test_a_coinbase_error_frame_is_named_in_the_spot_note():
    _rig, shot = stream_until_first_sleep([(0, {"type": "error", "message": "Failed", "reason": "x"})])
    assert shot["feed"]["spot"]["note"].startswith("spot stream reconnecting (Coinbase said Failed: x); polling")


@pytest.mark.parametrize(("price", "named"), [
    ("NaN", "spot price is not a positive number: 'NaN'"),
    ("0", "spot price is not a positive number: '0'"),
    ("-5", "spot price is not a positive number: '-5'"),
    (None, "spot price is not a number: ''"),
])
def test_a_stream_tick_with_a_bad_price_never_becomes_the_spot(price, named):
    bad = ticker("x")
    bad.pop("price")
    if price is not None:
        bad["price"] = price
    _rig, shot = stream_until_first_sleep([(0, SUBSCRIBED), (0, ticker("53056.10")), (0.5, bad)])
    assert shot["spot"] == {"price": "53056.10", "ts_ms": T0_MS}
    assert [point[1] for point in shot["spot_tail"]] == ["53056.10"]
    assert f"spot stream reconnecting (ValueError: {named})" in shot["feed"]["spot"]["note"]


# ---- the tail ---------------------------------------------------------------------------------------------------

def test_spot_tail_is_the_whole_tail_without_since_seq_and_only_newer_points_with_a_recent_one():
    rig = Rig(spot_answer(f"{53000 + n}.00" for n in range(2000)))
    rig.feed.touch()
    for n in range(5):
        rig.clock.now = T0 + n
        rig.feed.read_spot_once()
    first = rig.feed.live()
    assert first["seq"] == 5
    assert first["spot_tail"] == [[T0_MS + 1000 * n, f"{53000 + n}.00"] for n in range(5)]
    for n in range(5, 7):
        rig.clock.now = T0 + n
        rig.feed.read_spot_once()
    assert rig.feed.live(since_seq=5)["spot_tail"] == [[T0_MS + 5000, "53005.00"], [T0_MS + 6000, "53006.00"]]
    assert rig.feed.live(since_seq=7)["spot_tail"] == []
    assert len(rig.feed.live()["spot_tail"]) == 7
    assert len(rig.feed.live(since_seq=999)["spot_tail"]) == 7, "a seq the server never gave means it restarted"


def test_spot_tail_holds_the_last_900_seconds_and_an_older_since_seq_gets_the_whole_tail():
    rig = Rig(spot_answer(f"{53000 + n}.00" for n in range(2000)))
    rig.feed.touch()
    for n in range(907):
        rig.clock.now = T0 + n
        rig.feed.read_spot_once()
    tail = rig.feed.live()["spot_tail"]
    assert len(tail) == 900
    assert tail[0] == [T0_MS + 7000, "53007.00"] and tail[-1] == [T0_MS + 906000, "53906.00"]
    assert len(rig.feed.live(since_seq=5)["spot_tail"]) == 900, "points it missed were dropped: send the whole tail"
    assert rig.feed.live(since_seq=906)["spot_tail"] == [[T0_MS + 906000, "53906.00"]]


# ---- the /live query ----------------------------------------------------------------------------------------------

def test_the_live_query_takes_kalshi_tickers_only_and_at_most_60_others():
    assert feed_mod.parse_watch(HOURLY, f"{WINDOW}, {HOURLY},{WINDOW}") == (HOURLY, [WINDOW])
    assert feed_mod.parse_watch(None, None) == (None, [])
    with pytest.raises(KalshiError) as bad:
        feed_mod.parse_watch("../portfolio/balance", None)
    assert (bad.value.status, str(bad.value)) == (400, "ticker is not a Kalshi ticker: '../portfolio/balance'")
    with pytest.raises(KalshiError) as many:
        feed_mod.parse_watch(None, ",".join(f"KXBTCD-26DEC0310-T{n}" for n in range(61)))
    assert (many.value.status, str(many.value)) == (400, "tickers takes at most 60 markets; got 61")


# ---- the order book is the price ----------------------------------------------------------------------------------

def priced_answer(book):
    """Kalshi lists YES at 52/54 and NO at 46/48; the book says something else."""
    def answer(url):
        path, _query = split(url)
        if path == BOOKS:
            return books_answer(url, lambda _name: book)
        return kalshi_answer(url)
    return answer


def test_a_market_with_a_fresh_book_is_priced_from_the_book_and_keeps_the_listed_quote_beside_it():
    book = {"yes_dollars": [["0.5550", "12.70"], ["0.5000", "3.00"]], "no_dollars": [["0.3420", "8.40"]]}
    rig = Rig(priced_answer(book))
    rig.feed.touch(HOURLY, [WINDOW])
    rig.feed.read_quotes_once()
    rig.clock.advance(0.25)
    rig.feed.read_book_once()
    rig.clock.advance(0.05)
    shot = rig.feed.live(HOURLY, [WINDOW])
    row = shot["markets"][HOURLY]
    # YES bid 0.5550 rounds down to 55; YES ask is 1 - the NO bid 0.3420 = 0.6580, rounded up to 66, with that size
    assert {key: row[key] for key in ("yes_bid_dollars", "yes_bid_cents", "yes_bid_size", "yes_ask_dollars",
                                       "yes_ask_cents", "yes_ask_size", "no_bid_dollars", "no_bid_cents",
                                       "no_bid_size", "no_ask_dollars", "no_ask_cents", "no_ask_size")} == {
        "yes_bid_dollars": "0.5550", "yes_bid_cents": 55, "yes_bid_size": 12,
        "yes_ask_dollars": "0.6580", "yes_ask_cents": 66, "yes_ask_size": 8,
        "no_bid_dollars": "0.3420", "no_bid_cents": 34, "no_bid_size": 8,
        "no_ask_dollars": "0.4450", "no_ask_cents": 45, "no_ask_size": 12,
    }
    assert (row["quote_source"], row["quote_ts_ms"]) == ("book", T0_MS + 250)
    assert row["listed"] == {"yes_bid_dollars": "0.5200", "yes_ask_dollars": "0.5400", "no_bid_dollars": "0.4600",
                             "no_ask_dollars": "0.4800", "ts_ms": T0_MS}
    # listed ask minus book ask: YES 54 - 65.8 = -11.8 -> -12; NO 48 - 44.5 = 3.5 -> 4
    assert shot["feed"]["kalshi"]["list_lag"] == {"yes_ask_gap_c": -12, "no_ask_gap_c": 4}
    assert shot["markets"][WINDOW]["quote_source"] == "list", "no book was read for the other market"


def test_a_one_sided_book_leaves_the_empty_side_none_never_0_or_100():
    rig = Rig(priced_answer({"yes_dollars": [["0.9900", "4.00"]], "no_dollars": []}))
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    shot = rig.feed.live(HOURLY, [])
    row = shot["markets"][HOURLY]
    assert (row["yes_bid_cents"], row["no_ask_cents"], row["no_ask_dollars"]) == (99, 1, "0.0100")
    assert (row["yes_ask_cents"], row["yes_ask_dollars"], row["yes_ask_size"]) == (None, None, None)
    assert (row["no_bid_cents"], row["no_bid_dollars"], row["no_bid_size"]) == (None, None, None)
    assert shot["feed"]["kalshi"]["list_lag"] == {"yes_ask_gap_c": None, "no_ask_gap_c": 47}


def test_the_books_query_reads_each_asked_for_book_and_returns_them_by_ticker_beside_the_selected_book():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [WINDOW], books=[WINDOW, HOURLY_2])
    rig.feed.read_book_once()
    assert book_reads(rig.http.urls) == [HOURLY, WINDOW, HOURLY_2], "the selected market first, then the asked-for"
    shot = rig.feed.live(HOURLY, [WINDOW], books=[WINDOW, HOURLY_2])
    assert shot["book"]["ticker"] == HOURLY
    assert sorted(shot["books"]) == sorted([HOURLY_2, WINDOW])
    assert shot["books"][WINDOW]["yes_bids"] == [[52, "0.5200", 140.0]]
    assert sorted(rig.feed.live(HOURLY, [], books=[HOURLY])["books"]) == [HOURLY], \
        "the selected market's book is in books too when it is asked for there"


def test_more_asked_for_books_than_one_read_takes_share_the_reads_and_the_lane_says_how_often_each_is_read():
    cap = feed_mod.BOOKS_PER_READ
    names = [f"KXBTCD-26DEC0310-T5{n:02d}99.99" for n in range(cap + 3)]
    rig = Rig(kalshi_answer)
    rig.feed.touch(names[0], [], books=names[1:])
    seen = []
    for _ in range(2):
        before = len(rig.http.urls)
        rig.feed.read_book_once()
        seen.append(book_reads(rig.http.urls[before:]))
    assert [read[0] for read in seen] == [names[0], names[0]], "the selected book is read every time"
    assert all(len(read) == cap for read in seen)
    assert {name for read in seen for name in read} == set(names), "every asked-for book is read within two reads"
    assert rig.feed.live(names[0], [], books=names[1:])["feed"]["book"]["note"] == f"{cap + 3} books, each read every 2 s"


def test_the_books_query_is_cleaned_like_tickers_and_takes_at_most_8():
    assert feed_mod.parse_books(f"{WINDOW}, {HOURLY},{WINDOW}") == [WINDOW, HOURLY]
    assert feed_mod.parse_books(None) == []
    with pytest.raises(KalshiError) as bad:
        feed_mod.parse_books("../portfolio/balance")
    assert (bad.value.status, str(bad.value)) == (400, "books is not a Kalshi ticker: '../portfolio/balance'")
    with pytest.raises(KalshiError) as many:
        feed_mod.parse_books(",".join(f"KXBTCD-26DEC0310-T{n}" for n in range(9)))
    assert (many.value.status, str(many.value)) == (400, "books takes at most 8 markets; got 9")


def test_a_fill_uses_the_feeds_book_when_it_is_at_most_2_s_old_and_reads_one_itself_otherwise():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_book_once()
    rig.clock.advance(2)
    assert rig.feed.fresh_book(HOURLY)["ts_ms"] == T0_MS

    class Client:
        def __init__(self):
            self.calls = []

        def get_json(self, path, query=None, timeout=None):
            self.calls.append((path, query, timeout))
            return {"orderbook_fp": {"yes_dollars": [["0.6100", "9.00"]], "no_dollars": [["0.3800", "4.00"]]}}

    own = Client()
    assert rig.feed.book_for_fill(HOURLY, own)["yes_bids"] == [[52, "0.5200", 140.0]]
    assert own.calls == []
    rig.clock.advance(0.5)
    assert rig.feed.fresh_book(HOURLY) is None
    read = rig.feed.book_for_fill(HOURLY, own)
    assert own.calls == [(f"/markets/{HOURLY}/orderbook", {"depth": 5}, 5)]
    assert (read["ticker"], read["yes_bids"], read["no_bids"]) == (HOURLY, [[61, "0.6100", 9.0]], [[38, "0.3800", 4.0]])


def test_a_fill_book_that_cannot_be_read_is_one_sentence_and_nothing_fills():
    class Down:
        def get_json(self, path, query=None, timeout=None):
            raise KalshiError(502, "public read failed: timed out")

    with pytest.raises(KalshiError) as failed:
        feed_mod.read_book(Down(), HOURLY)
    assert (failed.value.status, str(failed.value)) == (
        502, f"The order book for {HOURLY} could not be read (public read failed: timed out); nothing filled.")


# ---- read addresses ---------------------------------------------------------------------------------------------

def test_a_feed_reads_from_its_endpoints_and_says_which_in_live():
    local = {"public_base": "http://127.0.0.1:8765/trade-api/v2", "spot_rest": "http://127.0.0.1:8765/spot",
             "spot_stream": "ws://127.0.0.1:8765/stream", "test_data": True}
    clock = Clock()
    http = Http(lambda url: {"markets": []} if "/markets" in url else {"data": {"amount": "1.00"}})
    connector = Connector(clock)
    feed = feed_mod.Feed(http_get=http, ws_connect=connector, clock=clock, sleeper=Sleeper(clock),
                         thread_factory=Threads(), endpoints=local)
    feed.touch(HOURLY, [])
    feed.read_quotes_once()
    feed.read_spot_once()
    assert http.urls == [f"http://127.0.0.1:8765/trade-api/v2/markets?tickers={HOURLY}", "http://127.0.0.1:8765/spot"]
    feed._stream_session(0)
    assert connector.calls[0][0] == "ws://127.0.0.1:8765/stream"
    assert feed.live()["endpoints"] == local
    assert Rig(kalshi_answer).feed.live()["endpoints"] == {
        "public_base": KALSHI, "spot_rest": SPOT_URL, "spot_stream": STREAM_URL, "test_data": False}


def test_shared_reads_the_saved_addresses_once_when_the_feed_is_made(monkeypatch):
    monkeypatch.setattr(feed_mod, "_SHARED", None)
    asked = []

    def saved():
        asked.append(1)
        return {"public_base": "http://localhost:9000/trade-api/v2/", "spot_rest": None,
                "spot_stream": "ws://example.com/stream"}

    first = feed_mod.shared(saved)
    assert feed_mod.shared(saved) is first and asked == [1]
    assert first.endpoints == {"public_base": "http://localhost:9000/trade-api/v2", "spot_rest": SPOT_URL,
                               "spot_stream": STREAM_URL, "test_data": True}
    monkeypatch.setattr(feed_mod, "_SHARED", None)


# ---- item 13: a contest window turn ------------------------------------------------------------------------------

def test_item_13_at_a_window_turn_the_portfolio_shows_the_held_books_age_and_a_fill_or_close_refuses_an_old_book(tmp_path):
    """At a window turn the contest's legs for this window and the next (10 books) lead every read and the held and
    pinned books share what is left, each read about every 2 s. The Portfolio marks to the row /live sends, with its
    age once the stale rule says so; a paper fill or close never prices from a book older than the fill rule."""
    from datetime import UTC, datetime

    from plugins.kalshi_desk import paper, portfolio

    legs = [f"KXBTC15M-26DEC03{9 + n // 5:02d}{n % 5:02d}-30" for n in range(10)]
    held = [f"KXBTCD-26DEC0310-T5{n:02d}99.99" for n in range(7)]
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [*held], books=held)
    rig.feed.touch(tickers=tuple(legs), priority_books=tuple(legs))
    rig.feed.read_quotes_once()
    rounds = []
    for _ in range(2):
        before = len(rig.http.urls)
        rig.feed.read_book_once()
        rounds.append(book_reads(rig.http.urls[before:]))
        rig.clock.advance(1)
    assert all(read[:11] == [HOURLY, *legs] for read in rounds), "the selected market and the legs lead every read"
    assert rig.feed.live(HOURLY, [])["feed"]["book"]["note"] == "18 books, each read every 2 s"
    mine = next(name for name in held if name in rounds[0] and name not in rounds[1])

    cfg = {"kalshi": {"paper_cash_usd": 100, "ledger_path": str(tmp_path / "kalshi" / "paper-ledger.json"),
                      "fee_rate": 0.07}}
    at = datetime(2026, 12, 3, 14, 30, tzinfo=UTC)
    bought = paper.propose(cfg, mine, "yes", "buy", 60, 2, now=at,
                           book_reader=lambda ticker: {"ticker": ticker, "ts_ms": 0, "yes_bids": [],
                                                       "no_bids": [[46, "0.4600", 75.0]]})
    assert bought["status"] == "filled"

    class KalshiSlow:
        """The status read answers; the order book read does not (Kalshi slow at the turn)."""
        def __init__(self):
            self.books = 0

        def get_json(self, path, query=None, timeout=None):
            if path.endswith("/orderbook"):
                self.books += 1
                raise KalshiError(504, "public read failed: timed out")
            return {"market": market_row(mine, "0.5200", "0.5400", "0.4600", "0.4800")}

    def shown():
        shot = rig.feed.live(HOURLY, [mine], books=[mine])
        marks = portfolio.build(cfg, now=at, books=rig.feed.shown_book)
        [position] = marks["positions"]
        return shot["markets"][mine], position

    # 2.5 s after its read (its next read is late at the turn): under the 3 s stale rule, so shown plain
    rig.clock.advance(0.5)
    row, position = shown()
    assert ("stale" in row, row["quote_source"], row["yes_bid_cents"]) == (False, "book", 52)
    assert (position["mark_cents"], position["mark_source"], position["stale"], position["age_ms"]) == (52, "book", False, None)
    slow = KalshiSlow()
    with pytest.raises(KalshiError) as refused:
        paper.propose(cfg, mine, "yes", "buy", 60, 1, now=at, book_reader=lambda ticker: rig.feed.book_for_fill(ticker, slow))
    assert slow.books == 1, "a 2.5 s old book is past the 2 s fill rule, so the fill reads the book again"
    assert str(refused.value) == f"The order book for {mine} could not be read (public read failed: timed out); nothing filled."

    # the turn takes the next reads; 4 s after its read the row and the Portfolio both say it is old
    rig.clock.advance(1.5)
    row, position = shown()
    assert (row["stale"], row["age_ms"], row["yes_bid_cents"]) == (True, 4000, 52)
    assert (position["mark_cents"], position["mark_source"], position["stale"], position["age_ms"]) == (52, "book", True, 4000), (
        "the Portfolio marks to the same row /live sends and says how old it is")
    with pytest.raises(KalshiError) as refused:
        paper.close(cfg, bought["id"], slow, now=at, book_reader=lambda ticker: rig.feed.book_for_fill(ticker, slow))
    assert slow.books == 2
    assert "could not be read" in str(refused.value) and "nothing filled" in str(refused.value)
    assert [item["id"] for item in paper.book(cfg)["placements"] if item["status"] == "filled"] == [bought["id"]], (
        "nothing filled or closed on the old book")
