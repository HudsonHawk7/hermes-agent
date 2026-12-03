"""The Cup runner: the one loop per machine that admits windows, drives the engine each second, settles and voids.

Every process that loads the plugin calls :func:`ensure_running`; the runner whose process holds
:class:`~.lock.RunnerLock` does the work and every other one stands by, retrying the lock every 5 s once its
process is 30 s old. The owner's whole truth is ``events.jsonl``: on taking the lock it folds the log back into
each open window's strategy states (:func:`engine.restore`) and logs a ``runner_gap`` when the last owner went
quiet for more than 5 s. Event ids are deterministic (window, strategy, kind, occurrence), so a replayed event
is a no-op and a different one under the same id halts the cup.

Prices come only from the desk's feed (``feed.shared()``) through :class:`FeedAdapter`, and only from a market
row whose quote came from the order book; a listed quote never makes a tick. Routes in any process read the
files this runner writes (``now.json`` every 2 s, ``owner.json`` every 5 s) and talk back only through
``control.jsonl``.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from collections import deque
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path

from hermes_constants import mkdir_under_hermes_home
from pm.filesystem import durable_write_bytes

from . import engine, rules as rules_mod, windows
from .board import Board
from .fills import STALE_MS
from .lock import RunnerLock, cup_dir, now_ms, root_of
from .store import CupExists, CupHalted, CupStore, EventConflict
from .types import Known, Leg, M15Call, Tick, Window
from ..fees import SCHEDULE_TAKER_RATE
from ..markets import markets_from

logger = logging.getLogger(__name__)

TARGET = 100
PRIMARY = "gm-blackjack-a-early"
PRIMARY_GROUP = ("gm-blackjack-a-early", "gm-blackjack-a-wait", "gm-blackjack-b-early", "gm-blackjack-b-wait")
LUCK_CONTROLS = ("gm-blackjack-flat-early", "gm-blackjack-flat-wait", "control-coinflip-ladder-a")
NOW_FILE = "now.json"
THREAD_NAME = "kalshi-cup-runner"

SECOND_MS = 1000
HEARTBEAT_MS = 5000
STANDBY_RETRY_MS = 5000
MIN_PROCESS_AGE_MS = 30_000
CONTROL_EVERY_MS = 2000
NOW_EVERY_MS = 2000
SEARCH_EVERY_MS = 15_000
TOUCH_EVERY_MS = 5000
SETTLE_EVERY_MS = 30_000
CAP_EVERY_MS = 30_000
GAP_MS = 5000
OUTAGE_MS = 60_000
SKEW_MS = 2000
SETTLE_LATE_MS = 15 * 60_000
NO_RESULT_MS = 24 * 3_600_000
BOOK_LEAD_MS = 30_000
# A needed order book not fresh (under fills.STALE_MS) for this long is a red problem on the screen.
BOOKS_STALE_MS = 5000
HISTORY_MS = 10 * 60_000
M15_HORIZON_S = 1800
READ_TIMEOUT_S = 5
EVENTS_PAGE = 200
EVENT_PAGES = 5
SETTLE_CHUNK = 50
UNLOAD_JOIN_S = 5.0
_MAIN_ROLES = ("m15", "strike")


class FeedAdapter:
    """The runner's one call site into the desk's feed, so it is easy to check against the feed's contract.

    ``watch`` asks the feed to quote every ticker and to read the order book of every ``books`` ticker as a
    priority book (read every time, after the desk's selected market and before its other asked-for books; each
    book ticker is also quoted, so its row comes back from ``live``); ``read`` is one ``live`` copy with those
    books; ``test_data`` says whether the feed reads a stand-in instead of Kalshi."""

    def __init__(self, feed):
        self.feed = feed

    def watch(self, books, tickers):
        books = list(dict.fromkeys(books))
        quoted = list(dict.fromkeys([*books, *tickers]))
        self.feed.touch(tickers=tuple(quoted), priority_books=tuple(books))

    def read(self, tickers, books=()):
        return self.feed.live(tickers=tuple(dict.fromkeys(tickers)), books=tuple(dict.fromkeys(books)))

    def test_data(self):
        return self.feed.endpoints["test_data"] is True


def _decimal(value):
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{value!r} is not a number") from None
    if not number.is_finite():
        raise ValueError(f"{value!r} is not a finite number")
    return number


def tick_from(row, leg, window, now, server_ms, spot, spot_age_ms):
    """The engine's tick for one leg from one ``live`` market row, or None when the row is missing, is marked stale,
    or its quote did not come from the order book (a listed quote trails the book by seconds and is never traded
    on). With no tick the engine records its own ``stale`` / ``book too thin`` skips."""
    if not isinstance(row, dict) or row.get("quote_source") != "book" or row.get("stale"):
        return None
    quote_ts = row.get("quote_ts_ms")
    if not isinstance(quote_ts, int) or isinstance(quote_ts, bool):
        return None
    return Tick(ts_ms=now, left_s=(window.closes_ms - now) / 1000, ticker=leg.ticker,
                yes_bid=_decimal(row.get("yes_bid_dollars")), yes_ask=_decimal(row.get("yes_ask_dollars")),
                no_bid=_decimal(row.get("no_bid_dollars")), no_ask=_decimal(row.get("no_ask_dollars")),
                yes_bid_size=_decimal(row.get("yes_bid_size")), yes_ask_size=_decimal(row.get("yes_ask_size")),
                no_bid_size=_decimal(row.get("no_bid_size")), no_ask_size=_decimal(row.get("no_ask_size")),
                quote_age_ms=server_ms - quote_ts, spot=spot, spot_age_ms=spot_age_ms, line=leg.line)


def read_git_sha(start: Path) -> str | None:
    """The commit of the checkout holding *start*, read from ``.git`` files (never a subprocess); None when the
    code is not in a checkout or the files do not say."""
    for folder in (start, *start.parents):
        dot = folder / ".git"
        if dot.exists():
            break
    else:
        return None
    try:
        git_dir = dot
        if dot.is_file():
            text = dot.read_text(encoding="utf-8").strip()
            if not text.startswith("gitdir:"):
                return None
            git_dir = (folder / text.removeprefix("gitdir:").strip()).resolve()
        common = git_dir
        if (git_dir / "commondir").is_file():
            common = (git_dir / (git_dir / "commondir").read_text(encoding="utf-8").strip()).resolve()
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head or None
        ref = head.removeprefix("ref:").strip()
        for base in (git_dir, common):
            if (base / ref).is_file():
                return (base / ref).read_text(encoding="utf-8").strip() or None
        packed = common / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0]
    except OSError:
        return None
    return None


def _id_n(event):
    return int(event["id"].rsplit("|", 1)[1])


@dataclass
class _Logged:
    """One window as the log tells it."""
    id: str
    family: str
    opens_ms: int
    closes_ms: int
    n: int | None
    legs: list[dict]
    closed: bool = False
    settles: dict[str, tuple[str, int]] = field(default_factory=dict)
    void_all_ms: int | None = None
    void_for: dict[str, int] = field(default_factory=dict)
    fills: dict[str, list[dict]] = field(default_factory=dict)
    calls: dict[str, tuple[str, int]] = field(default_factory=dict)
    last_skip: dict[str, str] = field(default_factory=dict)
    problems: set[str] = field(default_factory=set)
    events: list[dict] = field(default_factory=list)

    @property
    def main_ticker(self):
        return next((leg["ticker"] for leg in self.legs if leg["role"] in _MAIN_ROLES), None)

    @property
    def counted(self):
        return bool(self.settles) and self.void_all_ms is None


class _Log:
    """The event log in memory, kept in step with every append, and what is known from it at a moment."""

    def __init__(self, events=()):
        self.windows: dict[str, _Logged] = {}
        self.ids: set[str] = set()
        self.next_n: dict[tuple[str, str, str], int] = {}
        self.last_ms = None
        self.kinds: dict[str, int] = {}
        self._nets: dict[tuple[str, str], tuple[int, int] | None] = {}
        for event in events:
            self.add(event)

    def n_for(self, event):
        return self.next_n.get((event.get("window") or "-", event.get("strategy") or "-", event["kind"]), 0)

    def add(self, event):
        if event["id"] in self.ids:
            return
        self.ids.add(event["id"])
        key = (event.get("window") or "-", event.get("strategy") or "-", event["kind"])
        self.next_n[key] = max(self.next_n.get(key, 0), _id_n(event) + 1)
        self.last_ms = max(self.last_ms or 0, event["ts_ms"])
        self.kinds[event["kind"]] = self.kinds.get(event["kind"], 0) + 1
        kind = event["kind"]
        if kind == "window_open":
            self.windows[event["window"]] = _Logged(event["window"], event["family"], event["opens_ms"],
                                                    event["closes_ms"], event.get("n"), list(event["legs"]))
        window = self.windows.get(event.get("window"))
        if window is None:
            return
        window.events.append(event)
        strategy = event.get("strategy")
        if kind == "window_close":
            window.closed = True
        elif kind == "settle":
            window.settles.setdefault(event["ticker"], (event["result"], event["settled_ms"]))
            self._nets = {key: value for key, value in self._nets.items() if key[0] != window.id}
        elif kind == "void" and strategy is None:
            window.void_all_ms = event["ts_ms"]
        elif kind == "void":
            window.void_for[strategy] = event["ts_ms"]
        elif kind == "fill":
            window.fills.setdefault(strategy, []).append(event)
        elif kind == "decision" and event["why"] == "entry" and window.family == "m15":
            window.calls.setdefault(strategy, (event["side"], event["ts_ms"]))
        elif kind == "skip":
            window.last_skip[strategy] = event["reason"]
        elif kind == "problem":
            window.problems.add(event["code"])

    # ---- counts -----------------------------------------------------------------------------------------------

    def scored(self):
        return sum(1 for window in self.windows.values() if window.counted)

    def in_flight(self):
        return sum(1 for window in self.windows.values()
                   if window.n is not None and not window.counted and window.void_all_ms is None)

    def closed(self):
        return sum(1 for window in self.windows.values() if window.n is not None and window.closed)

    def next_window_n(self):
        return 1 + max((window.n for window in self.windows.values() if window.n is not None), default=0)

    # ---- what a strategy knows at a moment ----------------------------------------------------------------------

    def _net(self, window, strategy):
        """(net, scored_ms) once every ticker the strategy still holds has settled, else None."""
        key = (window.id, strategy)
        if key in self._nets:
            return self._nets[key]
        result = None
        fills_seen = window.fills.get(strategy, [])
        if window.closed and fills_seen and window.settles:
            held = {}
            for fill in fills_seen:
                sign = 1 if fill["action"] == "buy" else -1
                held[fill["ticker"]] = held.get(fill["ticker"], 0) + sign * fill["contracts"]
            open_tickers = [ticker for ticker, count in held.items() if count]
            if all(ticker in window.settles for ticker in open_tickers):
                settles = [{"ticker": ticker, "result": result_ms[0]} for ticker, result_ms in window.settles.items()]
                at = (max(window.settles[ticker][1] for ticker in open_tickers) if open_tickers
                      else min(settled for _result, settled in window.settles.values()))
                result = (engine.score_window(fills_seen, settles), at)
        self._nets[key] = result
        return result

    def _voided(self, window, strategy, at_ms):
        if window.void_all_ms is not None and window.void_all_ms <= at_ms:
            return True
        return strategy in window.void_for and window.void_for[strategy] <= at_ms

    def _ordered(self, family):
        return sorted((window for window in self.windows.values() if window.family == family),
                      key=lambda window: (window.closes_ms, window.id))

    def results(self, strategy, family, at_ms):
        nets = []
        for window in self._ordered(family):
            if self._voided(window, strategy, at_ms):
                continue
            net = self._net(window, strategy)
            if net is not None and net[1] <= at_ms:
                nets.append(net[0])
        return tuple(nets)

    def unscored(self, strategy, family, at_ms):
        count = 0
        for window in self._ordered(family):
            if window.closes_ms > at_ms or self._voided(window, strategy, at_ms):
                continue
            if not any(fill["action"] == "buy" and fill["ts_ms"] <= at_ms for fill in window.fills.get(strategy, ())):
                continue
            net = self._net(window, strategy)
            if net is None or net[1] > at_ms:
                count += 1
        return count

    def last_result(self, family, at_ms):
        best = None
        for window in self._ordered(family):
            settle = window.settles.get(window.main_ticker)
            if settle is not None and settle[1] <= at_ms:
                best = settle[0]
        return best

    def m15_calls(self, strategy, hour, at_ms):
        calls = []
        for window in self.windows.values():
            if window.family != "m15" or not hour.opens_ms < window.closes_ms <= hour.closes_ms:
                continue
            call = window.calls.get(strategy)
            if call is not None and call[1] <= at_ms:
                slot = (window.closes_ms - hour.opens_ms) // windows.M15_MS - 1
                calls.append(M15Call(slot, window.id, call[0], call[1]))
        return tuple(sorted(calls, key=lambda call: call.slot))


@dataclass
class _Open:
    """An admitted window being driven."""
    window: object
    rules: list[dict]
    states: dict
    last_entry_ms: int
    gap: bool = False


def _entry_left_ms(rule, window):
    entry = rule["hourly_entry"] if window.family == "hourly" and "hourly_entry" in rule else rule["entry"]
    at = entry["at"]
    if "open" in at:
        return window.length_ms
    if "left_s" in at:
        return at["left_s"] * 1000
    if "left_frac" in at:
        return int(Decimal(str(at["left_frac"])) * window.length_ms)
    return at["scan"]["to_left_s"] * 1000


def _price_text(value):
    return None if value is None else str(value)


class Runner:
    """Every outside thing is handed in. :meth:`tick` does exactly one second's work; :meth:`run` loops it."""

    def __init__(self, cup_dir, *, feed, client, clock=now_ms, sleeper=None, rules_loader=rules_mod.load_default,
                 thread_factory=None, pid=None, started_ms=None, disk_usage=shutil.disk_usage, fd_write=os.write,
                 git_sha=None, standings_threads=None, standings_compute=None):
        self.dir = Path(cup_dir)
        self.feed = FeedAdapter(feed) if not isinstance(feed, FeedAdapter) else feed
        self.client = client
        self._clock = clock
        self._sleeper = sleeper
        self._rules_loader = rules_loader
        self._thread_factory = thread_factory
        self.pid = os.getpid() if pid is None else pid
        self.started_ms = clock() if started_ms is None else started_ms
        self._disk_usage = disk_usage
        self._fd_write = fd_write
        self._git_sha = git_sha
        self._standings_threads = standings_threads
        self._standings_compute = standings_compute
        self.lock = RunnerLock(self.dir, clock=clock)
        self.epoch = None
        self.store = None
        self._last_try = None
        self._standby()

    # ---- state ---------------------------------------------------------------------------------------------------

    def _standby(self):
        self.epoch = None
        self.store = None
        self.owner_since = None
        self.cup = None
        self.rules = []
        self.log = _Log()
        self.open: dict[str, _Open] = {}
        self.handled: set[str] = set()
        self.problems: dict[str, dict] = {}
        self.paused = False
        self.control_seq = 0
        self.halt_reason = None
        self.over_cap = False
        self.skewed = False
        self.live = None
        self.m15_rows: dict[int, dict] = {}
        self.hourly_rows: dict[int, dict[str, list]] = {}
        self.history: deque = deque()
        self.quotes_good_ms = None
        self._watched_books: list[str] = []
        self._book_fresh_ms: dict[str, int] = {}
        self.books_view = {"books_needed": 0, "books_fresh": 0, "books_missing": 0, "oldest_book_age_ms": None}
        self.data_mismatch = None
        self._due: dict[str, int] = {}
        self.board = None

    @property
    def is_owner(self):
        return self.lock.held and self.epoch is not None

    @property
    def finished(self):
        return self.cup is not None and self.log.scored() >= self.cup["target"]

    def status(self):
        if self.cup is None:
            return "not started"
        if self.halt_reason:
            return self.halt_reason
        if self.finished:
            return "finished"
        if self.data_mismatch:
            return self.data_mismatch
        return "paused" if self.paused else "running"

    def _every(self, name, now, period):
        last = self._due.get(name)
        if last is not None and now - last < period:
            return False
        self._due[name] = now
        return True

    def _problem(self, code, text, level, now, *, log=True):
        known = self.problems.get(code)
        if known is None or known["text"] != text:
            self.problems[code] = {"code": code, "text": text, "level": level, "since_ms": now}
            if log:
                (logger.error if level == "red" else logger.warning)("Kalshi Cup: %s", text)

    def _clear(self, code):
        self.problems.pop(code, None)

    # ---- the loop ------------------------------------------------------------------------------------------------

    def start_thread(self):
        """``(thread, stop event)``: a started thread running :meth:`run` from this runner's thread factory."""
        stop = threading.Event()
        thread = self._thread_factory(lambda: self.run(stop), THREAD_NAME)
        thread.start()
        return thread, stop

    def run(self, stop):
        sleeper = self._sleeper or stop.wait
        try:
            while not stop.is_set():
                began = self._clock()
                try:
                    self.tick()
                except Exception:
                    logger.exception("Kalshi Cup runner: one second's work failed")
                spent = self._clock() - began
                sleeper(max(0, SECOND_MS - spent % SECOND_MS) / 1000)
        finally:
            self.release()

    def release(self):
        self.lock.release()
        self._standby()

    def tick(self):
        now = self._clock()
        if not self.is_owner:
            if not self._try_take(now):
                return
        try:
            self._owner_tick(now)
        except CupHalted as exc:
            if exc.reason == "fenced":
                logger.warning("Kalshi Cup runner fenced: another runner took over; standing by")
                self.release()
                self._last_try = now
                return
            self._halt(exc.reason, now)
        except EventConflict as exc:
            self._halt(f"halted: the log disagrees with this runner ({exc})", now)
        self._write_now(now)

    def _halt(self, reason, now):
        self.halt_reason = reason
        self._problem("halted", reason, "red", now)

    # ---- the lock --------------------------------------------------------------------------------------------------

    def _try_take(self, now):
        if now - self.started_ms < MIN_PROCESS_AGE_MS:
            return False
        if self._last_try is not None and now - self._last_try < STANDBY_RETRY_MS:
            return False
        self._last_try = now
        if not self.lock.try_acquire():
            return False
        try:
            self._take_over(now)
        except Exception:
            logger.exception("Kalshi Cup runner: taking over failed; releasing the lock")
            self.release()
            return False
        return True

    def _take_over(self, now):
        try:
            previous = self.lock.read_owner()
        except (OSError, ValueError) as exc:
            logger.warning("Kalshi Cup runner: the last owner record could not be read (%s)", exc)
            previous = None
        self._standby()
        self.epoch = (previous["epoch"] + 1) if previous else 1
        self.lock.write_owner(self.epoch, self.pid, root_of(self.dir))
        self._due["heartbeat"] = now
        self.owner_since = now
        self.quotes_good_ms = now
        epoch = self.epoch
        self.store = CupStore(self.dir, epoch, clock=self._clock, fence=lambda: self.lock.fenced(epoch),
                              disk_usage=self._disk_usage, fd_write=self._fd_write)
        self._load(now, previous)
        logger.info("Kalshi Cup runner: pid %s holds the lock (epoch %s)", self.pid, epoch)

    def _load(self, now, previous):
        self.cup = self.store.load_cup()
        controls = self.store.read_controls()
        if self.cup is None:
            # A command posted before the last owner's final control poll was seen (and applied or refused) there.
            seen_until = previous["heartbeat_ms"] - CONTROL_EVERY_MS if previous else None
            self.control_seq = max((record["seq"] for record in controls
                                    if seen_until is not None and record["ts_ms"] <= seen_until), default=0)
            return
        self.rules = self.cup["rules"]
        self.store.verify(self.rules)
        start_seq = self.cup.get("control_seq", 0)
        for record in controls:
            if record["seq"] > start_seq and record["command"] in ("pause", "resume"):
                self.paused = record["command"] == "pause"
        self.control_seq = max((record["seq"] for record in controls), default=0)
        self.log = _Log(self.store.events())
        alive = max((value for value in (previous["heartbeat_ms"] if previous else None, self.log.last_ms)
                     if value is not None), default=None)
        gap = alive is not None and now - alive > GAP_MS
        if gap:
            self._append({"kind": "runner_gap", "from_ms": alive, "to_ms": now, "ts_ms": now})
        last_ms = alive if alive is not None else now
        by_id = {rule["id"]: rule for rule in self.rules}
        for logged in sorted(self.log.windows.values(), key=lambda item: (item.opens_ms, item.id)):
            self.handled.add(logged.id)
            if logged.n is None or logged.closed:
                continue
            window = Window(id=logged.id, family=logged.family, opens_ms=logged.opens_ms,
                                   closes_ms=logged.closes_ms, legs=tuple(
                                       Leg(leg["ticker"], leg["role"], _decimal(leg["line"]),
                                                  _decimal(leg["cap"])) for leg in logged.legs), n=logged.n)
            playing = [rule for rule in self.rules if windows.takes_part(rule, window)]
            states = {}
            for rule in playing:
                states[rule["id"]], owed = engine.restore(by_id[rule["id"]], window, logged.events, last_ms)
                self._append_engine(owed, window, by_id)
            self.open[window.id] = _Open(window, playing, states,
                                         max(window.closes_ms - _entry_left_ms(rule, window) for rule in playing),
                                         gap=gap)
        self._want_standings()

    def _want_standings(self):
        if self.board is None:
            epoch = self.epoch
            self.board = Board(self.dir, thread_factory=self._standings_threads or self._thread_factory,
                               fence=lambda: self.lock.fenced(epoch), clock=self._clock,
                               compute=self._standings_compute)
        self.board.request()

    # ---- one second as the owner -----------------------------------------------------------------------------------

    def _owner_tick(self, now):
        if self._every("heartbeat", now, HEARTBEAT_MS):
            try:
                self.lock.write_owner(self.epoch, self.pid, root_of(self.dir))
            except OSError:
                logger.exception("Kalshi Cup runner: the heartbeat write failed")
        if self.lock.fenced(self.epoch):
            raise CupHalted("fenced")
        if self._every("control", now, CONTROL_EVERY_MS):
            self._apply_controls(now)
        if self.cup is None or self.finished:
            return
        self._check_data(now)
        if self._every("search", now, SEARCH_EVERY_MS):
            self._search(now)
        self._read_feed(now)
        if not self._disk_checked(now):
            return
        self._admit(now)
        for opened in list(self.open.values()):
            self._drive(opened, now)
        if self._every("settle", now, SETTLE_EVERY_MS):
            self._settle(now)

    def _disk_checked(self, now):
        ok, reason = self.store.disk_ok()
        if not ok:
            self._halt(reason, now)
            return False
        if self.store.halted_reason:
            self._halt(self.store.halted_reason, now)
            return False
        if self._every("cap", now, CAP_EVERY_MS):
            self.over_cap = self.store.over_cap()
        if self.over_cap:
            self._halt("halted: the cup folder is over its 100 MB cap; no new windows", now)
        elif self.halt_reason:
            self.halt_reason = None
            self._clear("halted")
        return True

    # ---- control ---------------------------------------------------------------------------------------------------

    def _apply_controls(self, now):
        for record in self.store.read_controls(after=self.control_seq):
            self.control_seq = record["seq"]
            command = record["command"]
            if command == "start":
                self._start_cup(record, now)
            elif self.cup is not None:
                self.paused = command == "pause"

    def _start_cup(self, record, now):
        rules = self._rules_loader()
        ids = {rule["id"] for rule in rules}
        missing = [rule_id for rule_id in PRIMARY_GROUP if rule_id not in ids]
        if missing:
            self._problem("start_refused", f"Start refused: the rules have no {', '.join(missing)}, and the cup's "
                                           "primary player is that group.", "amber", now)
            return
        try:
            self.cup = self.store.start(rules, str(SCHEDULE_TAKER_RATE), TARGET, now, engine.ENGINE_VERSION,
                                        self._git_sha, extra={"primary": PRIMARY, "primary_group": list(PRIMARY_GROUP),
                                                              "control_seq": record["seq"],
                                                              "test_data": self.feed.test_data()})
        except CupExists as exc:
            self._problem("start_refused", f"Start refused: {exc}", "amber", now)
            return
        self.rules = self.cup["rules"]
        self.paused = False
        self._clear("start_refused")
        logger.info("Kalshi Cup started: %s", self.cup["id"])
        self._want_standings()

    # ---- finding windows -------------------------------------------------------------------------------------------

    def _search(self, now):
        try:
            body, server_ms = self.client.get_json_dated(
                "/markets", {"series_ticker": windows.CUP_SERIES["m15"], "min_close_ts": now // 1000,
                             "max_close_ts": now // 1000 + M15_HORIZON_S}, timeout=READ_TIMEOUT_S)
            for row in markets_from(body):
                closes = windows.close_ms(row)
                if closes > now:
                    self.m15_rows[closes] = row
        except Exception as exc:
            self._problem("search", f"The 15-minute markets could not be read: {exc}", "amber", now)
            return
        self._clear("search")
        self._check_clock(server_ms, now)
        hour = windows.HOURLY_MS
        for opens in (now // hour * hour, -(-now // hour) * hour):
            closes = opens + hour
            if opens + hour <= now or self._window_id("hourly", closes) in self.handled:
                continue
            found = self.hourly_rows.setdefault(closes, {})
            for part in ("strike", "bracket"):
                if part not in found:
                    try:
                        rows = self._event_markets(windows.CUP_SERIES[part], closes)
                    except Exception as exc:
                        self._problem("search_hourly", f"The hourly {part} markets could not be read: {exc}",
                                      "amber", now)
                        continue
                    if rows is not None:
                        found[part] = rows
                        self._clear("search_hourly")

    def _event_markets(self, series, closes):
        body = self.client.get_json("/events", {"series_ticker": series, "status": "open"}, timeout=READ_TIMEOUT_S)
        events = body.get("events")
        if not isinstance(events, list):
            raise ValueError("the events payload has no events list")
        chosen = None
        for event in events:
            when = event.get("strike_date") if isinstance(event, dict) else None
            if when and windows.close_ms({"ticker": event.get("event_ticker"), "close_time": when}) == closes:
                chosen = event["event_ticker"]
        if chosen is None:
            return None
        rows, cursor = [], None
        for _page in range(EVENT_PAGES):
            query = {"event_ticker": chosen, "limit": EVENTS_PAGE}
            if cursor:
                query["cursor"] = cursor
            page = self.client.get_json("/markets", query, timeout=READ_TIMEOUT_S)
            got = markets_from(page)
            rows.extend(got)
            cursor = page.get("cursor") if isinstance(page.get("cursor"), str) else None
            if not cursor or len(got) < EVENTS_PAGE:
                return rows
        raise ValueError(f"{chosen} lists more than {len(rows)} markets")

    def _check_clock(self, server_ms, now):
        if server_ms is None:
            return
        # Date has whole seconds: the server's clock was somewhere in [server_ms, server_ms + 999].
        apart = max(0, server_ms - now, now - (server_ms + 999))
        if apart > SKEW_MS:
            if not self.skewed:
                self.skewed = True
                text = (f"This computer's clock is {apart / 1000:.1f} s away from Kalshi's; no new decisions until "
                        "it is back under 2 s. Positions already open ride.")
                self._problem("clock_skew", text, "red", now)
                self._append({"kind": "problem", "code": "clock_skew", "text": text, "level": "red", "ts_ms": now})
        elif self.skewed:
            self.skewed = False
            self._clear("clock_skew")

    def _check_data(self, now):
        """A cup plays on the data it started on: real prices or test data, never a mix. While the feed reads the
        other kind the cup admits no window and makes no decision; it carries on when the feed is back."""
        if "test_data" not in self.cup:
            return
        if self.feed.test_data() == self.cup["test_data"]:
            if self.data_mismatch:
                self.data_mismatch = None
                self._clear("test_data")
            return
        text = ("paused: this contest started on test data and the feed now reads Kalshi's real market; no new "
                "windows or bets until it reads test data again" if self.cup["test_data"] else
                "paused: this contest started on Kalshi's real market and the feed now reads test data; no new "
                "windows or bets until it reads the real market again")
        if self.data_mismatch is None:
            self._append({"kind": "problem", "code": "test_data", "text": text, "level": "red", "ts_ms": now})
        self.data_mismatch = text
        self._problem("test_data", text, "red", now)

    @staticmethod
    def _window_id(family, closes):
        return windows.window_id(family, closes)

    # ---- the feed --------------------------------------------------------------------------------------------------

    def _next_legs(self, now):
        """(book tickers, quote-only tickers): open windows' legs and those opening within 30 s get books; the
        next window of each family is quoted so it is warm at its open."""
        books = [leg.ticker for opened in self.open.values() for leg in opened.window.legs]
        quoted = []
        # A window opening this very second is still upcoming: it is admitted after the read, on this read's row.
        upcoming_m15 = sorted(closes for closes in self.m15_rows if closes - windows.M15_MS >= now)[:1]
        for closes in upcoming_m15:
            ticker = self.m15_rows[closes]["ticker"]
            (books if closes - windows.M15_MS - now <= BOOK_LEAD_MS else quoted).append(ticker)
        spot = self._spot_now()
        for closes, found in sorted(self.hourly_rows.items()):
            opens = closes - windows.HOURLY_MS
            if opens < now or spot is None or not found:
                continue
            try:
                legs = windows.hourly_window(found.get("strike", []), found.get("bracket", []), spot[0]).legs
            except ValueError:
                continue
            (books if opens - now <= BOOK_LEAD_MS else quoted).extend(leg.ticker for leg in legs)
            break
        return books, quoted

    def _spot_now(self):
        if not self.live or not isinstance(self.live.get("spot"), dict):
            return None
        try:
            return _decimal(self.live["spot"]["price"]), self.live["server_ms"] - self.live["spot"]["ts_ms"]
        except (KeyError, TypeError, ValueError):
            return None

    def _read_feed(self, now):
        books, quoted = self._next_legs(now)
        try:
            if self._every("touch", now, TOUCH_EVERY_MS) or set(books) - set(self._watched_books):
                self.feed.watch(books, quoted)
                self._watched_books = list(books)
            self.live = self.feed.read([*books, *quoted], books)
        except Exception as exc:
            self.live = None
            self._problem("feed", f"The desk's feed could not be read: {type(exc).__name__}: {exc}", "red", now)
        else:
            self._clear("feed")
        self._check_books(books, now)
        lane = ((self.live or {}).get("feed") or {}).get("kalshi") or {}
        fresh = bool(lane.get("ok")) and lane.get("age_ms") is not None
        if fresh:
            self.quotes_good_ms = now
        spot = self._spot_now()
        self.history.append((now, fresh, spot[0] if spot else None, spot[1] if spot else None))
        while self.history and self.history[0][0] < now - HISTORY_MS:
            self.history.popleft()

    def _check_books(self, needed, now):
        """How many of the books the cup needs now are fresh enough to trade on (a book-priced row under
        ``fills.STALE_MS``), the oldest one's age, and a red problem once any has not been fresh for
        ``BOOKS_STALE_MS``. A book first needed this second gets that long to arrive."""
        live = self.live or {}
        server_ms = live.get("server_ms")
        rows = live.get("markets") or {}
        held = live.get("books") or {}
        fresh, missing, ages = 0, 0, []
        for ticker in needed:
            book = held.get(ticker)
            if isinstance(book, dict) and isinstance(server_ms, int) and isinstance(book.get("ts_ms"), int):
                ages.append(server_ms - book["ts_ms"])
            else:
                missing += 1
            row = rows.get(ticker)
            if (isinstance(row, dict) and row.get("quote_source") == "book" and not row.get("stale")
                    and isinstance(server_ms, int) and isinstance(row.get("quote_ts_ms"), int)
                    and server_ms - row["quote_ts_ms"] <= STALE_MS):
                fresh += 1
                self._book_fresh_ms[ticker] = now
            else:
                self._book_fresh_ms.setdefault(ticker, now)
        self._book_fresh_ms = {ticker: self._book_fresh_ms[ticker] for ticker in needed}
        self.books_view = {"books_needed": len(needed), "books_fresh": fresh, "books_missing": missing,
                           "oldest_book_age_ms": max(ages, default=None)}
        stale = sum(1 for seen in self._book_fresh_ms.values() if now - seen > BOOKS_STALE_MS)
        if stale:
            self._problem("books_stale", f"Not trading: {stale} of {len(needed)} order books are stale", "red", now)
        else:
            self._clear("books_stale")

    def _at_open(self, opens_ms):
        """The runner's own record of the first second at or after *opens_ms*, within the quote limit."""
        for record in self.history:
            if opens_ms <= record[0] <= opens_ms + STALE_MS:
                return record
        return None

    # ---- admission -------------------------------------------------------------------------------------------------

    def _candidates(self, now):
        found = []
        for closes, row in self.m15_rows.items():
            if closes - windows.M15_MS <= now < closes:
                found.append((closes - windows.M15_MS, 0, self._window_id("m15", closes), ("m15", row)))
        for closes, rows in self.hourly_rows.items():
            if closes - windows.HOURLY_MS <= now < closes:
                found.append((closes - windows.HOURLY_MS, 1, self._window_id("hourly", closes), ("hourly", rows)))
        return sorted(item for item in found if item[2] not in self.handled)

    def _refusal(self, opens_ms):
        if opens_ms < self.cup["starts_ms"]:
            return "it opened before the cup started"
        if self.owner_since is None or self.owner_since > opens_ms:
            return "this runner did not hold the lock at its open"
        if self.paused:
            return "the cup is paused"
        if self.data_mismatch:
            return self.data_mismatch
        if self.halt_reason:
            return self.halt_reason
        if self.log.scored() + self.log.in_flight() >= self.cup["target"]:
            return f"the cup has its {self.cup['target']} windows scored or in flight"
        record = self._at_open(opens_ms)
        if record is None or not record[1]:
            return "the feed was not fresh at its open"
        return None

    def _admit(self, now):
        for opens_ms, _order, window_id, (family, rows) in self._candidates(now):
            self.handled.add(window_id)
            refused = self._refusal(opens_ms)
            if refused:
                logger.info("Kalshi Cup: %s not admitted: %s", window_id, refused)
                continue
            try:
                if family == "m15":
                    window = windows.m15_window(self._with_live_line(rows))
                else:
                    if not rows.get("strike") and not rows.get("bracket"):
                        logger.info("Kalshi Cup: %s not admitted: no hourly markets were found by its open",
                                    window_id)
                        continue
                    record = self._at_open(opens_ms)
                    spot, age = record[2], record[3]
                    if spot is None or age is None or age > STALE_MS:
                        self._void_unadmitted(window_id, opens_ms, opens_ms + windows.HOURLY_MS, now)
                        continue
                    window = windows.hourly_window(rows.get("strike", []), rows.get("bracket", []), spot)
            except ValueError as exc:
                self._problem("window_rows", f"{window_id} was not admitted: its markets do not make a window "
                                             f"({exc})", "amber", now)
                continue
            self._open_window(replace(window, n=self.log.next_window_n()), now)

    def _with_live_line(self, row):
        if row.get("line") is not None:
            return row
        live_row = ((self.live or {}).get("markets") or {}).get(row["ticker"]) or {}
        return dict(row, line=live_row.get("line")) if live_row.get("line") is not None else row

    def _void_unadmitted(self, window_id, opens_ms, closes_ms, now):
        self._append({"kind": "window_open", "window": window_id, "family": "hourly", "opens_ms": opens_ms,
                      "closes_ms": closes_ms, "n": None, "legs": [], "ts_ms": now})
        self._append({"kind": "void", "window": window_id, "strategy": None, "reason": "no spot at open",
                      "ts_ms": now})
        self._append({"kind": "window_close", "window": window_id, "ts_ms": now})

    def _open_window(self, window, now):
        self._append({"kind": "window_open", "window": window.id, "family": window.family,
                      "opens_ms": window.opens_ms, "closes_ms": window.closes_ms, "n": window.n,
                      "legs": [{"ticker": leg.ticker, "role": leg.role, "line": _price_text(leg.line),
                                "cap": _price_text(leg.cap)} for leg in window.legs], "ts_ms": now})
        by_id = {rule["id"]: rule for rule in self.rules}
        playing = [rule for rule in self.rules if windows.takes_part(rule, window)]
        states = {}
        for rule in playing:
            states[rule["id"]], skips = engine.start(rule, window, now)
            self._append_engine(skips, window, by_id)
        last_entry = max(window.closes_ms - _entry_left_ms(rule, window) for rule in playing) if playing else now
        self.open[window.id] = _Open(window, playing, states, last_entry)

    # ---- each second -----------------------------------------------------------------------------------------------

    def _known(self, window, at_ms, strategies):
        family = window.family
        calls = ({sid: self.log.m15_calls(sid, window, at_ms) for sid in strategies} if family == "hourly" else {})
        return Known(rate=Decimal(self.cup["fee_rate"]), last_result=self.log.last_result(family, at_ms),
                            family=family, results={sid: self.log.results(sid, family, at_ms) for sid in strategies},
                            m15_calls=calls)

    def _drive(self, opened, now):
        window = opened.window
        logged = self.log.windows[window.id]
        if now >= window.closes_ms:
            self._close(opened)
            return
        if logged.void_all_ms is None and now <= opened.last_entry_ms and now - self.quotes_good_ms > OUTAGE_MS:
            self._append({"kind": "void", "window": window.id, "strategy": None, "reason": "feed outage",
                          "ts_ms": now})
        ticks = self._ticks(window, now)
        if ticks and not self.skewed and not self.data_mismatch and logged.void_all_ms is None:
            known = self._known(window, now, opened.states)
            opened.states, events = engine.advance(window, opened.rules, opened.states, ticks, known)
            self._append_engine(events, window, {rule["id"]: rule for rule in opened.rules})
        self._path_line(window, now)

    def _ticks(self, window, now):
        if not self.live:
            return {}
        server_ms = self.live.get("server_ms")
        markets = self.live.get("markets") or {}
        spot = self._spot_now()
        ticks = {}
        for leg in window.legs:
            try:
                tick = tick_from(markets.get(leg.ticker), leg, window, now, server_ms,
                                 spot[0] if spot else None, spot[1] if spot else None)
            except (TypeError, ValueError) as exc:
                self._problem("bad_row", f"The feed's row for {leg.ticker} could not be read: {exc}", "amber", now)
                continue
            if tick is not None:
                ticks[leg.ticker] = tick
        return ticks

    def _path_line(self, window, now):
        markets = (self.live or {}).get("markets") or {}
        spot = self._spot_now()
        legs = {}
        for leg in window.legs:
            row = markets.get(leg.ticker)
            if isinstance(row, dict):
                legs[leg.ticker] = {key: row.get(key) for key in (
                    "yes_bid_dollars", "yes_ask_dollars", "no_bid_dollars", "no_ask_dollars", "yes_bid_size",
                    "yes_ask_size", "no_bid_size", "no_ask_size", "quote_source", "quote_ts_ms")}
        self.store.append_path(window.id, {"ts_ms": now, "spot": _price_text(spot[0]) if spot else None,
                                           "legs": legs})

    def _close(self, opened):
        window = opened.window
        by_id = {rule["id"]: rule for rule in opened.rules}
        for rule in opened.rules:
            state = opened.states[rule["id"]]
            opened.states[rule["id"]], events = engine.finish(rule, state, window, window.closes_ms)
            self._append_engine(events, window, by_id)
        self._append({"kind": "window_close", "window": window.id, "ts_ms": window.closes_ms})
        logged = self.log.windows[window.id]
        self.store.write_window(window.id, {
            "id": window.id, "family": window.family, "n": window.n, "opens_ms": window.opens_ms,
            "closes_ms": window.closes_ms, "legs": logged.legs, "gap": opened.gap,
            "void": logged.void_all_ms is not None})
        self.store.close_path(window.id)
        del self.open[window.id]
        self._want_standings()

    # ---- writing ---------------------------------------------------------------------------------------------------

    def _stamped(self, event):
        """Every event of a cup that records ``test_data`` carries it, so a line of the log says what it was played
        on. A cup from before the flag existed has none, and its events stay as they were logged."""
        if self.cup is None or "test_data" not in self.cup:
            return event
        return dict(event, test_data=self.cup["test_data"])

    def _append(self, event):
        stored = self.store.append(self._stamped(event), n=self.log.n_for(event))
        self.log.add(stored)
        return stored

    def _append_engine(self, events, window, by_id):
        """Engine events with the two fields only the runner knows: the ladder size a skip would have ordered,
        and how many of the strategy's own closed windows were still unscored at a decision."""
        for event in events:
            strategy, at = event["strategy"], event["ts_ms"]
            if event["kind"] == "skip":
                results = self.log.results(strategy, window.family, at)
                event = dict(event, ladder_contracts=engine.ladder(by_id[strategy], results)[0])
            elif event["kind"] == "decision":
                event = dict(event, unscored_own_windows=self.log.unscored(strategy, window.family, at))
            self._append(event)

    # ---- settlement ------------------------------------------------------------------------------------------------

    def _settle(self, now):
        waiting = [window for window in self.log.windows.values()
                   if window.closed and window.legs and window.void_all_ms is None
                   and any(leg["ticker"] not in window.settles for leg in window.legs)]
        if not waiting:
            return
        before = self._scoring()
        try:
            self._settle_waiting(waiting, now)
        finally:
            if self._scoring() != before:
                self._want_standings()

    def _scoring(self):
        return self.log.scored(), sum(1 for window in self.log.windows.values() if window.void_all_ms is not None)

    def _settle_waiting(self, waiting, now):
        tickers = [leg["ticker"] for window in waiting for leg in window.legs if leg["ticker"] not in window.settles]
        rows = {}
        try:
            for start in range(0, len(tickers), SETTLE_CHUNK):
                body = self.client.get_json("/markets", {"tickers": ",".join(tickers[start:start + SETTLE_CHUNK])},
                                            timeout=READ_TIMEOUT_S)
                for row in body.get("markets") or []:
                    if isinstance(row, dict) and row.get("ticker"):
                        rows[row["ticker"]] = row
        except Exception as exc:
            self._problem("settle_read", f"Results could not be read from Kalshi: {exc}", "amber", now)
        else:
            self._clear("settle_read")
        for window in waiting:
            for index, leg in enumerate(window.legs):
                row = rows.get(leg["ticker"])
                if leg["ticker"] in window.settles or row is None or row.get("result") not in ("yes", "no"):
                    continue
                value = row.get("expiration_value")
                self._store_settle(window, index, leg["ticker"], row["result"],
                                  None if value in (None, "") else str(value), now)
            if all(leg["ticker"] in window.settles for leg in window.legs):
                continue
            if now - window.closes_ms > NO_RESULT_MS:
                self._append({"kind": "void", "window": window.id, "strategy": None, "reason": "no result",
                              "ts_ms": now})
            elif now - window.closes_ms > SETTLE_LATE_MS and "settle_late" not in window.problems:
                self._append({"kind": "problem", "window": window.id, "code": "settle_late", "level": "amber",
                              "text": f"{window.id} closed over 15 minutes ago and Kalshi has not settled it yet",
                              "ts_ms": now})

    def _store_settle(self, window, index, ticker, result, value, now):
        event = {"kind": "settle", "window": window.id, "ticker": ticker, "result": result,
                 "expiration_value": value, "settled_ms": now, "ts_ms": now}
        self.log.add(self.store.append(self._stamped(event), n=index))

    # ---- now.json --------------------------------------------------------------------------------------------------

    def _write_now(self, now):
        if not self.is_owner or not self._every("now", now, NOW_EVERY_MS):
            return
        lanes = (self.live or {}).get("feed") or {}
        body = {"ts_ms": now, "epoch": self.epoch, "pid": self.pid, "status": self.status(), "paused": self.paused,
                "scored": self.log.scored(), "in_flight": self.log.in_flight(), "closed": self.log.closed(),
                "target": self.cup["target"] if self.cup else TARGET,
                "standings": self.board.view() if self.board is not None else None,
                "feed": {"quotes": lanes.get("kalshi"), "book": lanes.get("book"), "spot": lanes.get("spot"),
                         **self.books_view},
                "test_data": self.cup.get("test_data") if self.cup else None,
                "problems": sorted(self.problems.values(), key=lambda item: (item["since_ms"], item["code"])),
                "windows": [self._window_now(opened, now) for opened in
                            sorted(self.open.values(), key=lambda item: (item.window.opens_ms, item.window.id))]}
        try:
            mkdir_under_hermes_home(self.dir)
            durable_write_bytes(self.dir / NOW_FILE, json.dumps(body, separators=(",", ":")).encode("utf-8"))
        except OSError:
            logger.exception("Kalshi Cup runner: now.json could not be written")
            self._problem("now_write", "The runner could not write now.json; the screen shows old numbers.",
                          "red", now, log=False)

    def _window_now(self, opened, now):
        window = opened.window
        markets = (self.live or {}).get("markets") or {}
        logged = self.log.windows[window.id]
        legs = []
        for leg in window.legs:
            row = markets.get(leg.ticker) or {}
            legs.append({"ticker": leg.ticker, "role": leg.role, "line": _price_text(leg.line),
                         **{key: row.get(f"{key}_dollars") for key in ("yes_bid", "yes_ask", "no_bid", "no_ask")}})
        return {"id": window.id, "family": window.family, "n": window.n, "opens_ms": window.opens_ms,
                "closes_ms": window.closes_ms, "left_s": max(0, (window.closes_ms - now) // 1000), "legs": legs,
                "void": logged.void_all_ms is not None,
                "strategies": [self._strategy_now(rule, opened.states[rule["id"]], logged, opened, markets, now)
                               for rule in opened.rules]}

    def _strategy_now(self, rule, state, logged, opened, markets, now):
        """One player in one open window: what it holds or waits for, its money in this window marked at the book
        bid, and its last decision or skip."""
        window = opened.window
        held = [ls for ls in state.legs if ls.position is not None]
        row = {"id": state.strategy, "state": "done", "side": None, "contracts": 0, "entry_price": None,
               "why": None, "gap": opened.gap, **_money_now(logged.fills.get(state.strategy, ()), markets),
               "last": _last_move(logged.events, state.strategy), "waiting_for": None, "entry_ms": None,
               "next_bet": None}
        if held:
            offer = next((ls.offer for ls in held if ls.offer is not None), None)
            return dict(row, state="holding", side=held[0].position.side,
                        contracts=sum(ls.position.contracts for ls in held),
                        entry_price=str(held[0].position.entry),
                        why=f"offered at {offer.price} ({offer.why})" if offer else "holding to the close")
        if any(ls.pending is not None or (ls.entry == "waiting" and not ls.done) or
               (ls.sold_on_target and not ls.done) for ls in state.legs):
            entry = rule["hourly_entry"] if window.family == "hourly" and "hourly_entry" in rule else rule["entry"]
            if any(ls.pending is not None for ls in state.legs):
                waiting_for = "fill"
            elif any(ls.sold_on_target and not ls.done for ls in state.legs):
                waiting_for = "rebuy"
            elif entry.get("side") == rules_mod.FOLLOW_SIDE:
                waiting_for = "m15_call"
            else:
                waiting_for = "scan" if "scan" in entry["at"] else "time"
            return dict(row, state="waiting", why="waiting for its moment", waiting_for=waiting_for,
                        entry_ms=window.closes_ms - _entry_left_ms(rule, window),
                        next_bet=engine.ladder(rule, self.log.results(rule["id"], window.family, now))[0])
        if all(ls.entry == "skipped" for ls in state.legs):
            return dict(row, state="skipped", why=logged.last_skip.get(state.strategy))
        return dict(row, why="traded and flat" if any(ls.entry == "taken" for ls in state.legs) else None)


def _cc(price):
    return int(Decimal(str(price)) * engine.PAYOUT_CC)


def _money_now(fills, markets):
    """``at_risk_cc`` (own money still in an open position), ``pnl_at_bid_cc`` (this window's money with what is
    held marked at the live book bid; None while a held side has no bid) and that ``bid``."""
    cash, held = 0, {}
    for fill in fills:
        cost = _cc(fill["price"]) * fill["contracts"]
        key = (fill["ticker"], fill["side"])
        if fill["action"] == "buy":
            cash -= cost + fill["fee_cc"]
            held[key] = held.get(key, 0) + fill["contracts"]
        else:
            cash += cost - fill["fee_cc"]
            held[key] = held.get(key, 0) - fill["contracts"]
    holding = {key: count for key, count in held.items() if count}
    if not holding:
        return {"at_risk_cc": 0, "pnl_at_bid_cc": cash if fills else None, "bid": None}
    marked, bid = cash, None
    for (ticker, side), count in holding.items():
        text = (markets.get(ticker) or {}).get(f"{side}_bid_dollars")
        if text in (None, ""):
            return {"at_risk_cc": max(0, -cash), "pnl_at_bid_cc": None, "bid": None}
        bid = bid or str(text)
        marked += _cc(text) * count
    return {"at_risk_cc": max(0, -cash), "pnl_at_bid_cc": marked, "bid": bid}


def _last_move(events, strategy):
    for event in reversed(events):
        if event.get("strategy") == strategy and event["kind"] in ("decision", "skip"):
            return {key: event[key] for key in ("kind", "ts_ms", "why", "reason", "action", "side", "contracts",
                                                "price") if event.get(key) is not None}
    return None


# ---- one runner per process ----------------------------------------------------------------------------------------

_PROCESS = {"runner": None, "thread": None, "stop": None}
_PROCESS_LOCK = threading.Lock()


def _context_thread(target, name):
    # a bare threading.Thread would drop the profile and secret scope (plugins/AGENTS.md)
    from agent.memory_provider import spawn_context_thread
    return spawn_context_thread(target, name=name, daemon=True)


def _default_runner(thread_factory, config_reader=None):
    """The runner on the process's one feed, made from the saved read addresses exactly as the desk's routes make it
    (whichever asks first makes it), and a client reading the same Kalshi address the feed reads."""
    from .. import feed, settings
    from ..public import PublicClient
    from ..tools import hermes_config
    shared = feed.shared(lambda: settings.saved_endpoints((config_reader or hermes_config)()))
    client = PublicClient(base=shared.endpoints["public_base"], timeout=READ_TIMEOUT_S)
    return Runner(cup_dir(), feed=shared, client=client, thread_factory=thread_factory,
                  git_sha=read_git_sha(Path(__file__).resolve().parent))


def ensure_running(ctx=None, *, thread_factory=None, runner_factory=None):
    """Start this process's runner thread once; later calls return the same runner. A failure (no context
    thread helper, no Hermes root) is logged with its traceback and returns None: it never breaks the caller.

    With *ctx* (a plugin context with ``on_unload``) the unload stops the thread, waits up to 5 s for it and
    releases the lock."""
    with _PROCESS_LOCK:
        runner = _PROCESS["runner"]
        if runner is None:
            try:
                factory = thread_factory or _context_thread
                runner = (runner_factory or _default_runner)(factory)
                thread, stop = runner.start_thread()
            except Exception:
                logger.exception("Kalshi Cup runner did not start; the cup will not run in this process")
                return None
            _PROCESS.update(runner=runner, thread=thread, stop=stop)
    if ctx is not None and callable(getattr(ctx, "on_unload", None)):
        ctx.on_unload(stop_running)
    return runner


def stop_running():
    """Stop this process's runner: set its stop event, join up to 5 s, release the lock."""
    with _PROCESS_LOCK:
        runner, thread, stop = _PROCESS["runner"], _PROCESS["thread"], _PROCESS["stop"]
        _PROCESS.update(runner=None, thread=None, stop=None)
    if thread is None:
        return
    stop.set()
    if thread is not threading.current_thread() and getattr(thread, "is_alive", lambda: False)():
        thread.join(UNLOAD_JOIN_S)
    runner.release()

