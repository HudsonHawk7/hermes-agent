"""The cup joined to the desk's REAL feed: one whole 15-minute window, Start to standings, on a fake clock.

The runner and the ``Feed`` class are the real ones; only the transport underneath is fake. One function answers
every URL the two of them ask for (the window search, the listed quotes, the multi-market order book read, the
spot price, the settlement read) from scripted rows, so the path proven is the one the app runs: the runner
watches its legs through ``FeedAdapter``, the feed reads them as priority books, each row is priced from the book,
and the engine decides and fills on that price. The listed quote is set 19 cents away from the book, so a fill at
a listed price would show. Nothing opens a socket and nothing sleeps: each second the test runs the feed's three
reads once, then the runner's tick.
"""
from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from email.utils import formatdate
from urllib.parse import parse_qs, urlsplit

from plugins.kalshi_desk import feed as feed_mod
from plugins.kalshi_desk.cup import board, rules, runner as runner_mod
from plugins.kalshi_desk.cup.lock import cup_dir
from plugins.kalshi_desk.cup.store import CupStore
from plugins.kalshi_desk.cup.windows import window_id
from plugins.kalshi_desk.public import PublicClient, SPOT_URL

T0 = 1_796_256_000_000  # 2026-12-03T00:00:00Z
SECOND, MINUTE, QUARTER = 1000, 60_000, 900_000
GB = 1024 ** 3
DEFAULTS = {rule["id"]: rule for rule in rules.load_default()}


def _rule(rule_id, at):
    return {"schema": 1, "id": rule_id, "owner": "test", "control": False, "family": "m15",
            "entry": {"at": at, "side": "yes", "when": []}, "exits": [], "sizing": {"contracts": 10}}


RULES = [_rule("open-yes", {"open": True}), _rule("late-yes", {"left_s": 60}),
         *(DEFAULTS[rule_id] for rule_id in runner_mod.PRIMARY_GROUP)]
BOOK = {"yes_dollars": [["0.4900", "100.00"]], "no_dollars": [["0.5000", "100.00"]]}
BOOK_ASKS = {"0.5000", "0.5100"}  # YES ask = 1 - the NO bid; NO ask = 1 - the YES bid
LISTED = {"yes_bid_dollars": "0.3000", "yes_ask_dollars": "0.3100", "no_bid_dollars": "0.6900",
          "no_ask_dollars": "0.7000"}


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def ticker_for(closes_ms):
    return f"KXBTC15M-{iso(closes_ms)[11:16].replace(':', '')}"


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Kalshi:
    """Every read the feed and the runner make, answered from rows; each URL is recorded."""

    def __init__(self, clock):
        self.clock = clock
        self.urls = []
        self.closes = [T0 + k * QUARTER for k in range(4)]

    def _market(self, closes_ms):
        settled = self.clock() >= closes_ms + MINUTE
        return {"ticker": ticker_for(closes_ms), "event_ticker": ticker_for(closes_ms),
                "status": "finalized" if settled else "active", "result": "yes" if settled else "",
                "expiration_value": "60100" if settled else None, "floor_strike": 60000, "cap_strike": None,
                "strike_type": "greater_or_equal", "open_time": iso(closes_ms - QUARTER),
                "close_time": iso(closes_ms), "yes_bid_size_fp": "500.00", "yes_ask_size_fp": "500.00",
                "no_bid_size_fp": "500.00", "no_ask_size_fp": "500.00", **LISTED}

    def __call__(self, url, timeout):
        self.urls.append((self.clock(), url))
        if url == SPOT_URL:
            return json.dumps({"data": {"amount": "60050.00"}})
        parts = urlsplit(url)
        path = parts.path.removeprefix("/trade-api/v2")
        query = parse_qs(parts.query)
        if path == "/markets/orderbooks":
            return json.dumps({"orderbooks": [{"ticker": name, "orderbook_fp": BOOK} for name in query["tickers"]]})
        if path == "/events":
            return json.dumps({"events": []})
        if path == "/markets" and "series_ticker" in query:
            low, high = int(query["min_close_ts"][0]) * 1000, int(query["max_close_ts"][0]) * 1000
            return json.dumps({"markets": [self._market(closes) for closes in self.closes if low <= closes <= high],
                               "cursor": ""})
        if path == "/markets" and "tickers" in query:
            by_ticker = {ticker_for(closes): closes for closes in self.closes}
            return json.dumps({"markets": [self._market(by_ticker[name]) for name in query["tickers"][0].split(",")
                                           if name in by_ticker]})
        raise AssertionError(f"unexpected read {url}")

    def dated(self, url, timeout):
        return self(url, timeout), formatdate(self.clock() / 1000, usegmt=True)


class Unstarted:
    """A feed loop thread that never runs: the test makes each of the feed's reads itself, once a second."""

    def start(self):
        pass


class Held:
    def __init__(self):
        self.queued = []

    def __call__(self, target, name):
        held = self

        class Thread:
            def start(self):
                held.queued.append(target)

        return Thread()

    def run_all(self):
        while self.queued:
            self.queued.pop(0)()


def _disk(path):
    return type("Usage", (), {"free": 10 * GB, "total": 100 * GB, "used": 90 * GB})()


def test_a_whole_window_from_start_to_standings_runs_on_the_real_feed_and_fills_at_book_prices(tmp_path):
    clock = Clock(T0 - 2 * MINUTE)
    kalshi = Kalshi(clock)
    feed = feed_mod.Feed(http_get=kalshi, ws_connect=lambda url: None, clock=lambda: clock() / 1000,
                         sleeper=lambda seconds: False, thread_factory=lambda target, name: Unstarted())
    client = PublicClient(transport=kalshi, dated_transport=kalshi.dated, timeout=runner_mod.READ_TIMEOUT_S)
    folder = cup_dir(tmp_path)
    workers = Held()
    runner = runner_mod.Runner(folder, feed=feed, client=client, clock=clock, rules_loader=lambda: copy.deepcopy(RULES),
                               pid=4242, started_ms=clock() - 60 * MINUTE, disk_usage=_disk, git_sha="abc1234",
                               standings_threads=workers)
    store = CupStore(folder, None)
    seen_now = []

    def second():
        feed.read_quotes_once()
        feed.read_book_once()
        feed.read_spot_once()
        runner.tick()
        if (folder / "now.json").exists():
            seen_now.append(json.loads((folder / "now.json").read_bytes()))

    def to(until, step=SECOND):
        while clock.now < until:
            clock.now = min(clock.now + step, until)
            second()

    runner.tick()
    assert runner.is_owner
    store.write_control("start")
    to(T0 - 2 * MINUTE + 2 * SECOND)
    cup = store.load_cup()
    assert (cup["test_data"], cup["primary"]) == (False, runner_mod.PRIMARY)
    to(T0 - 30 * SECOND, step=15 * SECOND)
    to(T0 + 5 * SECOND)
    to(T0 + QUARTER - 75 * SECOND, step=15 * SECOND)
    to(T0 + QUARTER + 2 * SECOND)
    to(T0 + QUARTER + 3 * MINUTE, step=15 * SECOND)

    window, ticker = window_id("m15", T0 + QUARTER), ticker_for(T0 + QUARTER)
    events = store.events()
    opened = [event for event in events if event["kind"] == "window_open"]
    assert [(event["window"], event["n"], event["legs"]) for event in opened] == [
        (window, 1, [{"ticker": ticker, "role": "m15", "line": "60000", "cap": None}]),
        (window_id("m15", T0 + 2 * QUARTER), 2,
         [{"ticker": ticker_for(T0 + 2 * QUARTER), "role": "m15", "line": "60000", "cap": None}])]
    assert [url for _at, url in kalshi.urls if "/orderbook?" in url] == [], "every book came through the multi read"
    asked = [parse_qs(urlsplit(url).query)["tickers"] for at, url in kalshi.urls
             if "/markets/orderbooks" in url and T0 < at < T0 + QUARTER]
    assert asked and all(ticker in names for names in asked), "the open leg is in every book read while it trades"

    def one(kind, strategy):
        found = [event for event in events
                 if event["kind"] == kind and event.get("strategy") == strategy and event.get("window") == window]
        assert len(found) == 1, (kind, strategy, found)
        return found[0]

    decided, filled = one("decision", "open-yes"), one("fill", "open-yes")
    assert (decided["ts_ms"], decided["price"], filled["ts_ms"], filled["price"], filled["decision"]) == (
        T0, "0.5000", T0 + SECOND, "0.5000", decided["id"])
    late = one("fill", "late-yes")
    assert (one("decision", "late-yes")["ts_ms"], late["ts_ms"], late["price"]) == (
        T0 + QUARTER - MINUTE, T0 + QUARTER - MINUTE + SECOND, "0.5000")
    fills = [event for event in events if event["kind"] == "fill"]
    assert {event["price"] for event in fills} <= BOOK_ASKS, "every fill at a book ask, none at the listed 0.31"
    assert any(now["feed"]["books_needed"] == 1 and now["feed"]["books_fresh"] == 1 for now in seen_now)
    assert not [problem for now in seen_now for problem in now["problems"]], "no problem was raised on the way"

    close, = [event for event in events if event["kind"] == "window_close"]
    settle, = [event for event in events if event["kind"] == "settle"]
    assert (close["ts_ms"], settle["ticker"], settle["result"], settle["expiration_value"]) == (
        T0 + QUARTER, ticker, "yes", "60100")
    assert {event["test_data"] for event in events} == {False}

    workers.run_all()
    standing = board.read(folder)
    assert (standing["scored"], standing["closed"], standing["in_flight"]) == (1, 1, 1)
    rows = {row["id"]: row for row in standing["tables"]["m15"]}
    fee = filled["fee_cc"]
    assert (rows["open-yes"]["trades"], rows["open-yes"]["net_cc"]) == (1, 100_000 - 50_000 - fee)
    assert rows["late-yes"]["net_cc"] == 100_000 - 50_000 - late["fee_cc"]
