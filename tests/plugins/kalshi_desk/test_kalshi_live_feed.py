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
from urllib.parse import parse_qsl, urlsplit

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
    if path.endswith("/orderbook"):
        return {"orderbook_fp": {"yes_dollars": [["0.5200", "140.00"]], "no_dollars": [["0.4600", "75.00"]]}}
    return AssertionError(f"unexpected read {url}")


def book_reads(urls):
    return [split(url)[0].removeprefix("/markets/").removesuffix("/orderbook") for url in urls
            if split(url)[0].endswith("/orderbook")]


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
    assert reads.count((f"/markets/{HOURLY}/orderbook", {"depth": "15"})) == 31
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
    assert back["feed"]["kalshi"] == {"mode": "poll", "every_ms": 1000, "age_ms": None, "ok": True, "note": None}
    assert back["feed"]["book"] == {"mode": "poll", "every_ms": 1000, "age_ms": None, "ok": True, "note": None}
    assert back["feed"]["spot"] == {"mode": "stream", "source": "Coinbase BTC-USD", "age_ms": None, "ok": True,
                                    "note": None}

    rig.feed.read_quotes_once()
    fresh = rig.feed.live(HOURLY, [WINDOW])
    assert sorted(fresh["markets"]) == [WINDOW, HOURLY]
    assert fresh["markets"][HOURLY]["ts_ms"] == T0_MS + 31000
    assert fresh["feed"]["kalshi"]["age_ms"] == 0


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


def test_every_upstream_read_carries_the_5_second_timeout():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    rig.feed.read_book_once()
    rig.feed.read_spot_once()
    assert len(rig.http.timeouts) == 3
    assert set(rig.http.timeouts) == {feed_mod.READ_TIMEOUT} == {5}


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
    assert shot["feed"]["kalshi"] == {"mode": "poll", "every_ms": 1000, "age_ms": 500, "ok": True, "note": None}
    assert shot["book"] is None
    assert shot["spot"] is None and shot["spot_tail"] == []


def test_a_watched_market_whose_quote_is_older_than_three_reads_is_left_out_and_the_lane_says_so():
    listed = {"rows": [market_row(HOURLY, "0.5200", "0.5400", "0.4600", "0.4800"),
                       market_row(HOURLY_2, "0.4200", "0.4400", "0.5600", "0.5800")]}
    rig = Rig(lambda url: {"markets": listed["rows"]})
    rig.feed.touch(HOURLY, [HOURLY_2, WINDOW])
    rig.feed.read_quotes_once()
    listed["rows"] = listed["rows"][:1]
    for _ in range(3):
        rig.clock.advance(1)
        rig.feed.read_quotes_once()
    assert sorted(rig.feed.live(HOURLY, [HOURLY_2])["markets"]) == [HOURLY, HOURLY_2], "3 s old is still shown"

    rig.clock.advance(1)
    rig.feed.read_quotes_once()
    shot = rig.feed.live(HOURLY, [HOURLY_2])
    assert sorted(shot["markets"]) == [HOURLY]
    assert shot["feed"]["kalshi"] == {"mode": "poll", "every_ms": 1000, "age_ms": 0, "ok": False,
                                      "note": f"quotes for {HOURLY_2} are 4 s old; left out"}

    rig.clock.advance(4)
    shot = rig.feed.live(HOURLY, [HOURLY_2])
    assert shot["markets"] == {}
    assert shot["feed"]["kalshi"]["note"] == "quotes for 2 markets are over 3 s old; left out"


def test_the_book_is_the_selected_markets_levels_best_first_with_kalshis_exact_dollar_strings():
    def answer(url):
        return {"orderbook_fp": {
            "yes_dollars": [["0.0420", "1379.83"], ["0.0500", "10.00"], ["0.9290", "2.50"]],
            "no_dollars": [["0.0700", "845.82"], ["0.0710", "1.00"]],
        }}

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [WINDOW])
    assert rig.feed.read_book_once() == 1
    assert [split(url) for url in rig.http.urls] == [(f"/markets/{HOURLY}/orderbook", {"depth": "15"})]
    assert rig.feed.live(HOURLY, [WINDOW])["book"] == {
        "ticker": HOURLY, "ts_ms": T0_MS,
        "yes_bids": [[92, "0.9290", 2.5], [5, "0.0500", 10.0], [4, "0.0420", 1379.83]],
        "no_bids": [[7, "0.0710", 1.0], [7, "0.0700", 845.82]],
    }
    assert rig.feed.live(WINDOW, [HOURLY])["book"] is None, "the book is for the asked-for ticker only"


def test_the_book_keeps_at_most_15_levels_a_side_and_every_selected_market_is_read_the_newest_first():
    def answer(url):
        prices = [f"0.{cents:02d}00" for cents in range(1, 21)]
        return {"orderbook_fp": {"yes_dollars": [[price, "1.00"] for price in prices], "no_dollars": None}}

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


def test_more_than_four_selected_markets_share_the_book_reads_and_the_newest_is_read_every_time():
    tickers = [f"KXBTCD-26DEC0310-T5{n}699.99" for n in range(6)]
    rig = Rig(kalshi_answer)
    for name in tickers:
        rig.clock.advance(0.1)
        rig.feed.touch(name, [])
    rounds = []
    for _ in range(3):
        before = len(rig.http.urls)
        rig.feed.read_book_once()
        rounds.append(book_reads(rig.http.urls[before:]))
    newest, rest = tickers[5], tickers[4::-1]
    assert rounds == [
        [newest, rest[0], rest[1], rest[2]],
        [newest, rest[3], rest[4], rest[0]],
        [newest, rest[1], rest[2], rest[3]],
    ]
    assert {name for read in rounds for name in read} == set(tickers)


def test_a_book_older_than_three_reads_is_not_shown_and_the_book_lane_says_so():
    rig = Rig(kalshi_answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_book_once()
    rig.clock.advance(3)
    assert rig.feed.live(HOURLY, [])["book"]["ticker"] == HOURLY
    rig.clock.advance(1)
    shot = rig.feed.live(HOURLY, [])
    assert shot["book"] is None
    assert shot["feed"]["book"] == {"mode": "poll", "every_ms": 1000, "age_ms": 4000, "ok": False,
                                    "note": f"the book for {HOURLY} is 4 s old; not shown"}
    rig.feed.read_book_once()
    assert rig.feed.live(HOURLY, [])["book"]["ts_ms"] == T0_MS + 4000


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
    assert changes == [
        (0, 2, 2000, False, slowed.format(2)),
        (2, 5, 5000, False, slowed.format(5)),
        (7, 10, 10000, False, slowed.format(10)),
        (57, 5, 5000, True, slowed.format(5)),
        (87, 2, 2000, True, slowed.format(2)),
        (117, 1, 1000, True, None),
    ]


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
        if split(url)[0].endswith("/orderbook"):
            return too_many(url)
        return kalshi_answer(url)

    rig = Rig(answer)
    rig.feed.touch(HOURLY, [])
    rig.feed.read_quotes_once()
    assert rig.feed.read_book_once() == 2
    lanes = rig.feed.live(HOURLY, [])["feed"]
    assert lanes["book"] == {"mode": "poll", "every_ms": 2000, "age_ms": None, "ok": False,
                             "note": "Kalshi answered 429; slowed to every 2 s"}
    assert lanes["kalshi"] == {"mode": "poll", "every_ms": 1000, "age_ms": 0, "ok": True, "note": None}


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
    assert shot["feed"]["spot"] == {"mode": "stream", "source": "Coinbase BTC-USD", "age_ms": 0, "ok": True,
                                    "note": None}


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
    assert last["feed"]["spot"] == {
        "mode": "poll", "source": "Coinbase BTC-USD", "age_ms": 1000, "ok": True,
        "note": "spot stream reconnecting (could not connect: OSError: connection refused); polling Coinbase every 1 s",
    }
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
