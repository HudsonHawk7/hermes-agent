"""The desk's real-time feed: BTC spot, the watched markets' quotes and the selected markets' books, in memory.

Lazy. Nothing runs until ``touch`` (the ``/live`` route) asks for it, and every loop stops by itself after
``IDLE_SECONDS`` without a touch, dropping what it held. Three loops, each on its own thread:

- spot: Coinbase Exchange's public WebSocket ticker; while the stream is down it polls the REST spot once a
  second and reconnects with backoff;
- quotes: one ``GET /markets?tickers=...`` a second for every watched market;
- book: up to ``BOOKS_PER_READ`` ``GET /markets/{ticker}/orderbook`` a second, the most recently selected market
  every time and any other selected markets in turn.

A 429 or a failed read slows that loop to 2, then 5, then 10 s and says so; each 30 s of clean reads steps it
back one step (10, 5, 2, 1 s). A quote or book older than ``STALE_EVERIES`` loop periods is left out of ``live``
with a note instead of being shown as current. A loop that crashes says why and is restarted by a later touch
only after 5 s, doubling to 60 s. No file, config or ledger is read here, and ``live`` only copies from memory
under the one lock.

The feed is per process. Hermes runs one plugin host per profile, so N profiles with the desk open make N times
these reads, and each process's backoff sees only its own 429s (Kalshi sends no rate-limit headers to share).
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from collections import deque
from decimal import Decimal, InvalidOperation

from .errors import KalshiError, UpstreamAnswer
from .markets import BOOK_DEPTH, book_from, clean_ticker, markets_from
from .public import PUBLIC_BASE, PublicClient, urllib_get

IDLE_SECONDS = 30.0
EVERY_STEPS = (1, 2, 5, 10)
CLEAN_SECONDS = 30.0
STALE_EVERIES = 3
BOOKS_PER_READ = 4
HALT_RETRY_FIRST = 5.0
HALT_RETRY_MAX = 60.0
TAIL_POINTS = 900
MAX_WATCHED = 60
READ_TIMEOUT = 5
SPOT_SOURCE = "Coinbase BTC-USD"
SPOT_PRODUCT = "BTC-USD"
SPOT_STREAM_URL = "wss://ws-feed.exchange.coinbase.com"
SPOT_SUBSCRIBE = {"type": "subscribe", "product_ids": [SPOT_PRODUCT], "channels": ["ticker", "heartbeat"]}
STREAM_RECV_SECONDS = 1.0
# Coinbase sends a heartbeat every second; this long with no message at all means the socket is dead.
STREAM_SILENCE_SECONDS = 10.0
STREAM_RETRY_STEPS = (1, 2, 5, 10, 30, 60)
LANES = ("spot", "quotes", "book")


def _websocket_connect(url):
    from websockets.sync.client import connect
    return connect(url, open_timeout=5, close_timeout=1, max_size=1 << 20)


def _context_thread(target, name):
    # a bare threading.Thread would drop the profile and secret scope (plugins/AGENTS.md)
    from agent.memory_provider import spawn_context_thread
    return spawn_context_thread(target, name=name, daemon=True)


def parse_watch(ticker, tickers):
    """The ``/live`` query as ``(selected or None, [other tickers])``; a bad ticker or too many is a 400."""
    selected = clean_ticker(ticker, field="ticker") if ticker not in (None, "") else None
    others = []
    for part in (tickers or "").split(","):
        if part.strip():
            name = clean_ticker(part, field="tickers")
            if name != selected and name not in others:
                others.append(name)
    if len(others) > MAX_WATCHED:
        raise KalshiError(400, f"tickers takes at most {MAX_WATCHED} markets; got {len(others)}", field="tickers")
    return selected, others


def _price_text(value):
    text = str(value).strip() if value is not None else ""
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"spot price is not a number: {text[:40]!r}") from None
    if not amount.is_finite() or amount <= 0:
        raise ValueError(f"spot price is not a positive number: {text[:40]!r}")
    return text


class _Lane:
    def __init__(self, mode):
        self.mode = mode
        self.alive = False
        self.token = 0
        self.step = 0
        self.ok = True
        self.note = None
        self.halt = None
        self.halts = 0
        self.retry_at = None
        self.cause = None
        self.last_good = None
        self.clean_since = None

    @property
    def every(self):
        return EVERY_STEPS[self.step]

    def forget(self):
        self.ok, self.step, self.note, self.cause, self.last_good, self.clean_since = True, 0, None, None, None, None

    def recovered(self):
        self.halt, self.halts, self.retry_at = None, 0, None


class Feed:
    """One per process (``shared()``). Every upstream is injectable so tests drive it with fakes."""

    def __init__(self, *, http_get=None, ws_connect=None, clock=None, sleeper=None, thread_factory=None,
                 base=PUBLIC_BASE):
        self._client = PublicClient(transport=http_get or urllib_get, base=base, timeout=READ_TIMEOUT)
        self._ws_connect = ws_connect or _websocket_connect
        self._clock = clock or time.time
        self._stop = threading.Event()
        self._sleeper = sleeper or self._stop.wait
        self._thread_factory = thread_factory or _context_thread
        self.boot = secrets.token_hex(8)
        self._lock = threading.Lock()
        self._lanes = {"spot": _Lane("stream"), "quotes": _Lane("poll"), "book": _Lane("poll")}
        self._last_touch = None
        self._watch = {}
        self._selected = {}
        self._markets = {}
        self._books = {}
        self._book_turn = 0
        self._seq = 0
        self._spot = None
        self._tail = deque()
        self._tail_floor = 0
        self._stream_down = None
        self._stream_failures = 0
        self._stream_next = 0.0
        self._stream_unusable = None
        self._watch_note = None

    # ---- watching -------------------------------------------------------------------------------------------

    def touch(self, ticker=None, tickers=()):
        """Watch these markets for ``IDLE_SECONDS`` and start any loop that is not running. Never blocks on I/O.

        A loop that crashed or could not start is restarted only once its retry time has passed, so a loop that
        fails at once is not respawned on every request and its reason stays on the lane until a good read."""
        with self._lock:
            now = self._clock()
            self._last_touch = now
            for name in ([ticker] if ticker else []) + list(tickers or ()):
                self._watch[name] = now
            if ticker:
                self._selected[ticker] = now
            starting = []
            for name in () if self._stop.is_set() else LANES:
                lane = self._lanes[name]
                if lane.alive or (lane.retry_at is not None and now < lane.retry_at):
                    continue
                lane.alive = True
                lane.token += 1
                starting.append((name, lane.token))
        for name, token in starting:
            try:
                self._thread_factory(lambda name=name, token=token: self._run(name, token),
                                     f"kalshi-feed-{name}").start()
            except Exception as exc:
                with self._lock:
                    lane = self._lanes[name]
                    if lane.token == token:
                        lane.alive = False
                        self._halted(lane, f"the {name} loop could not start: {type(exc).__name__}: {exc}")

    def _halted(self, lane, reason):
        lane.halt = reason
        lane.retry_at = self._clock() + min(HALT_RETRY_FIRST * 2 ** lane.halts, HALT_RETRY_MAX)
        lane.halts = min(lane.halts + 1, 16)

    def _keep_going(self, name, token):
        with self._lock:
            lane = self._lanes[name]
            if lane.token != token:
                return False
            idle = self._last_touch is None or self._clock() - self._last_touch > IDLE_SECONDS
            if self._stop.is_set() or idle:
                lane.alive = False
                self._forget(name, lane)
                return False
            return True

    def _forget(self, name, lane):
        """A stopped lane drops what it held, so a pane that comes back never sees old prices as current."""
        lane.forget()
        if name == "quotes":
            self._markets.clear()
            self._watch_note = None
        elif name == "book":
            self._books.clear()
        else:
            self._spot = None
            self._tail.clear()
            self._tail_floor = self._seq
            self._stream_down, self._stream_failures, self._stream_next = None, 0, 0.0
            lane.mode = "stream" if self._stream_unusable is None else "poll"

    def _watched(self):
        """``(tickers to quote, selected tickers newest first)``. Forgets markets nobody has asked for lately."""
        with self._lock:
            now = self._clock()
            for table in (self._watch, self._selected):
                for name in [name for name, seen in table.items() if now - seen > IDLE_SECONDS]:
                    del table[name]
            for name in [name for name in self._markets if name not in self._watch]:
                del self._markets[name]
            for name in [name for name in self._books if name not in self._selected]:
                del self._books[name]
            chosen = sorted(self._selected, key=lambda name: self._selected[name], reverse=True)
            rest = sorted((name for name in self._watch if name not in self._selected),
                          key=lambda name: self._watch[name], reverse=True)
            ordered = chosen + rest
            self._watch_note = (f"watching {len(ordered)} markets; reading the {MAX_WATCHED} asked for most recently"
                                if len(ordered) > MAX_WATCHED else None)
            return ordered[:MAX_WATCHED], chosen

    def _book_round(self, chosen):
        """The newest selection every read; the others take the remaining slots in turn."""
        if len(chosen) <= BOOKS_PER_READ:
            return chosen
        rest = chosen[1:]
        with self._lock:
            start = self._book_turn % len(rest)
            self._book_turn = start + BOOKS_PER_READ - 1
        return [chosen[0], *(rest[start:] + rest[:start])[:BOOKS_PER_READ - 1]]

    # ---- the loops ------------------------------------------------------------------------------------------

    def _run(self, name, token):
        try:
            if name == "spot":
                self._spot_loop(token)
            else:
                self._poll_loop(name, token)
        except Exception as exc:  # a loop never takes the process down; it says why it stopped
            with self._lock:
                lane = self._lanes[name]
                if lane.token == token:
                    lane.alive = False
                    self._halted(lane, f"the {name} loop stopped: {type(exc).__name__}: {exc}")

    def _poll_loop(self, name, token):
        read = self.read_quotes_once if name == "quotes" else self.read_book_once
        while self._keep_going(name, token):
            self._sleeper(read())

    def read_quotes_once(self):
        """One ``GET /markets?tickers=...`` for every watched market. Returns the seconds until the next read."""
        tickers, _chosen = self._watched()
        if not tickers:
            return self._lanes["quotes"].every
        try:
            views = markets_from(self._client.get_json("/markets", {"tickers": ",".join(tickers)}))
        except Exception as exc:
            return self._failed("quotes", "Kalshi", exc)
        with self._lock:
            now_ms = self._ms()
            watched = set(self._watch)
            for view in views:
                if view["ticker"] in watched:
                    self._markets[view["ticker"]] = dict(view, ts_ms=now_ms)
            self._seq += 1
        return self._good("quotes")

    def read_book_once(self):
        """``GET /markets/{ticker}/orderbook?depth=15`` for up to ``BOOKS_PER_READ`` selected markets, newest first.
        Returns the seconds until the next read; the first failure ends the round and slows the lane."""
        _tickers, chosen = self._watched()
        if not chosen:
            return self._lanes["book"].every
        for selected in self._book_round(chosen):
            try:
                levels = book_from(self._client.get_json(f"/markets/{selected}/orderbook", {"depth": BOOK_DEPTH}))
            except Exception as exc:
                return self._failed("book", "Kalshi", exc)
            with self._lock:
                if selected in self._selected:
                    self._books[selected] = {"ticker": selected, "ts_ms": self._ms(), **levels}
                self._seq += 1
        return self._good("book")

    def read_spot_once(self):
        """One REST spot read, used while the stream is down. Returns the seconds until the next read."""
        try:
            price = _price_text(self._client.spot()["amount"])
        except Exception as exc:
            return self._failed("spot", "Coinbase", exc)
        self._spot_value(price, "poll")
        return self._good("spot")

    def _spot_loop(self, token):
        while self._keep_going("spot", token):
            with self._lock:
                stream_due = self._stream_unusable is None and self._clock() >= self._stream_next
            if stream_due:
                reason = self._stream_session(token)
                if reason is not None:
                    self._stream_failed(reason)
                continue
            self._sleeper(self.read_spot_once())

    def _stream_session(self, token):
        """Stream ticks until the feed goes idle (None) or the stream fails (the reason, as words)."""
        try:
            conn = self._ws_connect(SPOT_STREAM_URL)
        except ImportError as exc:
            with self._lock:
                self._stream_unusable = f"the websockets package is not available ({exc})"
            return self._stream_unusable
        except Exception as exc:
            return f"could not connect: {type(exc).__name__}: {exc}"
        try:
            conn.send(json.dumps(SPOT_SUBSCRIBE))
            heard = self._clock()
            while self._keep_going("spot", token):
                try:
                    raw = conn.recv(timeout=STREAM_RECV_SECONDS)
                except TimeoutError:
                    if self._clock() - heard > STREAM_SILENCE_SECONDS:
                        return f"no message for {int(STREAM_SILENCE_SECONDS)} s"
                    continue
                heard = self._clock()
                message = json.loads(raw)
                kind = message.get("type") if isinstance(message, dict) else None
                if kind == "error":
                    return f"Coinbase said {message.get('message') or 'error'}: {message.get('reason') or ''}".strip()
                if kind == "ticker" and message.get("product_id") == SPOT_PRODUCT:
                    self._spot_value(_price_text(message.get("price")), "stream")
            return None
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _stream_failed(self, reason):
        with self._lock:
            lane = self._lanes["spot"]
            lane.mode = "poll"
            if self._stream_unusable is None:
                wait = STREAM_RETRY_STEPS[min(self._stream_failures, len(STREAM_RETRY_STEPS) - 1)]
                self._stream_failures += 1
                self._stream_next = self._clock() + wait
                self._stream_down = f"spot stream reconnecting ({reason}); polling Coinbase every 1 s"
            lane.note = self._lane_note("spot", lane)

    # ---- recording ------------------------------------------------------------------------------------------

    def _ms(self):
        return round(self._clock() * 1000)

    def _spot_value(self, price, mode):
        with self._lock:
            now_ms = self._ms()
            self._seq += 1
            self._spot = {"price": price, "ts_ms": now_ms}
            second = now_ms // 1000 * 1000
            if self._tail and self._tail[-1][1] == second:
                self._tail[-1] = (self._seq, second, price)
            else:
                self._tail.append((self._seq, second, price))
            self._trim_tail(now_ms)
            lane = self._lanes["spot"]
            lane.mode = mode
            if mode == "stream":
                self._stream_failures = 0
                self._stream_down = None
                lane.last_good = self._clock()
                lane.ok, lane.note, lane.step, lane.cause, lane.clean_since = True, None, 0, None, None
                lane.recovered()

    def _trim_tail(self, now_ms):
        while self._tail and (len(self._tail) > TAIL_POINTS or self._tail[0][1] <= now_ms - TAIL_POINTS * 1000):
            self._tail_floor = max(self._tail_floor, self._tail.popleft()[0])

    def _failed(self, name, source, exc):
        cause = (f"{source} answered {exc.answered}" if isinstance(exc, UpstreamAnswer)
                 else f"{source} read failed: {exc}")
        with self._lock:
            lane = self._lanes[name]
            lane.step = min(lane.step + 1, len(EVERY_STEPS) - 1)
            lane.ok, lane.cause, lane.clean_since = False, cause, None
            lane.note = self._lane_note(name, lane)
            return lane.every

    def _good(self, name):
        with self._lock:
            lane = self._lanes[name]
            now = self._clock()
            lane.ok, lane.last_good = True, now
            lane.recovered()
            if lane.step:
                if lane.clean_since is None:
                    lane.clean_since = now
                if now - lane.clean_since >= CLEAN_SECONDS:
                    lane.step -= 1
                    lane.clean_since = now if lane.step else None
                    if not lane.step:
                        lane.cause = None
            lane.note = self._lane_note(name, lane)
            return lane.every

    def _lane_note(self, name, lane):
        parts = []
        if name == "spot" and self._stream_unusable is not None:
            parts.append(f"spot stream unavailable: {self._stream_unusable}; polling Coinbase every 1 s")
        elif name == "spot" and self._stream_down:
            parts.append(self._stream_down)
        if lane.cause:
            parts.append(f"{lane.cause}; slowed to every {lane.every} s")
        return "; ".join(parts) or None

    # ---- the route ------------------------------------------------------------------------------------------

    def live(self, ticker=None, tickers=(), since_seq=None, owner=None):
        """What ``/live`` returns. Copies from memory under the lock; never reads the network, a file or config.

        ``boot`` changes whenever the process (and so ``seq``) starts again. A quote or book older than
        ``STALE_EVERIES`` periods of its loop is left out, and the lane says so and is not ok."""
        with self._lock:
            now = self._clock()
            now_ms = round(now * 1000)
            self._trim_tail(now_ms)
            if since_seq is None or since_seq > self._seq or since_seq < self._tail_floor:
                points = list(self._tail)
            else:
                points = [point for point in self._tail if point[0] > since_seq]
            quotes_limit = STALE_EVERIES * self._lanes["quotes"].every * 1000
            markets, stale = {}, []
            for name in ([ticker] if ticker else []) + list(tickers or ()):
                market = self._markets.get(name)
                if market is not None and now_ms - market["ts_ms"] > quotes_limit:
                    stale.append((name, now_ms - market["ts_ms"]))
                elif market is not None:
                    markets[name] = dict(market)
            book, book_stale = self._books.get(ticker) if ticker else None, None
            if book is not None and now_ms - book["ts_ms"] > STALE_EVERIES * self._lanes["book"].every * 1000:
                book_stale = f"the book for {ticker} is {(now_ms - book['ts_ms']) // 1000} s old; not shown"
                book = None
            if book is not None:
                book = dict(book, yes_bids=[list(level) for level in book["yes_bids"]],
                            no_bids=[list(level) for level in book["no_bids"]])
            return {
                "boot": self.boot,
                "server_ms": now_ms,
                "seq": self._seq,
                "owner": owner,
                "feed": {
                    "running": any(lane.alive for lane in self._lanes.values()),
                    "kalshi": self._lane_view("quotes", now, extra=self._watch_note,
                                              stale=_stale_quotes(stale, quotes_limit)),
                    "book": self._lane_view("book", now, stale=book_stale),
                    "spot": dict(self._lane_view("spot", now), source=SPOT_SOURCE),
                },
                "spot": dict(self._spot) if self._spot else None,
                "spot_tail": [[ts_ms, price] for _seq, ts_ms, price in points],
                "markets": markets,
                "book": book,
            }

    def _lane_view(self, name, now, extra=None, stale=None):
        lane = self._lanes[name]
        view = {"mode": lane.mode}
        if name != "spot":
            view["every_ms"] = lane.every * 1000
        notes = [text for text in (lane.halt, lane.note, stale, extra) if text]
        view.update({
            "age_ms": None if lane.last_good is None else round((now - lane.last_good) * 1000),
            "ok": lane.ok and lane.halt is None and stale is None,
            "note": "; ".join(notes) or None,
        })
        return view

    def stop(self):
        """Ends every loop at its next check and for good: a later touch starts nothing on this feed."""
        self._stop.set()


def _stale_quotes(stale, limit_ms):
    if not stale:
        return None
    if len(stale) == 1:
        name, age_ms = stale[0]
        return f"quotes for {name} are {age_ms // 1000} s old; left out"
    return f"quotes for {len(stale)} markets are over {limit_ms // 1000} s old; left out"


_SHARED = None
_SHARED_LOCK = threading.Lock()


def shared():
    """The process's one feed. Created on first use; its loops still start only on ``touch``."""
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = Feed()
        return _SHARED
