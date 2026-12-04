"""The desk's real-time feed: BTC spot, the watched markets' quotes and the asked-for markets' books, in memory.

Lazy. Nothing runs until ``touch`` (the ``/live`` route) asks for it, and every loop stops by itself after
``IDLE_SECONDS`` without a touch, dropping what it held. Three loops, each on its own thread:

- spot: Coinbase Exchange's public WebSocket ticker; while the stream is down it polls the REST spot once a
  second and reconnects with backoff;
- quotes: one ``GET /markets?tickers=...`` a second for every watched market;
- book: one ``GET /markets/orderbooks`` a second (Kalshi's multi-market order book read, one answer per ticker) for
  up to ``BOOKS_PER_READ`` books: the most recently selected market and every priority book each time, every other
  selected or asked-for book in turn.

Each loop reads through its own kept-open HTTPS connection (``public.KeepAliveGet``) with a ``READ_TIMEOUT``, never
starts a read while its last one is still out, and says how long its last read took (``last_read_ms``).

The order book is the price: Kalshi's listed quote trails it by seconds in a fast market, so a market whose book
the feed holds is priced from the book (``quote_source: "book"``), past its stale limit too (marked ``stale`` with the
book's age), and keeps the listed quote under ``listed``.

A 429 or a failed read slows that loop to 2, then 5, then 10 s and says so; each 30 s of clean reads steps it
back one step (10, 5, 2, 1 s). A quote or book older than ``STALE_MS`` (3 s, whatever the loop's backoff) is
still returned up to ``DROP_MS`` (15 s), marked ``stale`` with its age, and the lane says so and is not ok; after
that it is left out. A touch after ``IDLE_SECONDS`` without one drops everything held first, so the first ``/live``
after a long idle carries no old value and no old lane age. A loop that crashes says why and is restarted by a later touch only after 5 s, doubling to 60 s. No file,
config or ledger is read here, and ``live`` only copies from memory under the one lock.

The feed is per process. Hermes runs one plugin host per profile, so N profiles with the desk open make N times
these reads, and each process's backoff sees only its own 429s (Kalshi sends no rate-limit headers to share).
"""
from __future__ import annotations

import json
import math
import secrets
import threading
import time
from collections import deque
from decimal import Decimal, InvalidOperation

from .errors import KalshiError, UpstreamAnswer
from .markets import book_from, books_from, clean_ticker, list_lag, listed_quote, markets_from, quote_from_book
from .public import REAL_ENDPOINTS, KeepAliveGet, PublicClient

IDLE_SECONDS = 30.0
EVERY_STEPS = (1, 2, 5, 10)
CLEAN_SECONDS = 30.0
# Stale and dropped are fixed ages, never stretched by a lane's backoff: a 4 s old quote is 4 s old whatever the
# loop's current retry interval is.
STALE_MS = 3000
DROP_MS = 15000
# Books in one /markets/orderbooks read (Kalshi takes up to 100). Kalshi does not say whether a multi-market read
# is billed per market, as its batch writes are; 16 a second plus the quotes read stays under the 20 reads a second
# of its lowest documented tier even if it is.
BOOKS_PER_READ = 16
BOOKS_PATH = "/markets/orderbooks"
MAX_BOOKS = 8
HALT_RETRY_FIRST = 5.0
HALT_RETRY_MAX = 60.0
TAIL_POINTS = 900
MAX_WATCHED = 60
READ_TIMEOUT = 2.5
FILL_BOOK_MAX_AGE = 2.0
FILL_BOOK_DEPTH = 5
FILL_BOOK_TIMEOUT = 5
SPOT_SOURCE = "Coinbase BTC-USD"
SPOT_PRODUCT = "BTC-USD"
SPOT_SUBSCRIBE = {"type": "subscribe", "product_ids": [SPOT_PRODUCT], "channels": ["ticker", "heartbeat"]}
STREAM_RECV_SECONDS = 1.0
# Coinbase sends a heartbeat every second; this long with no message at all means the socket is dead.
STREAM_SILENCE_SECONDS = 10.0
STREAM_RETRY_STEPS = (1, 2, 5, 10, 30, 60)
LANES = ("spot", "quotes", "book")
SOURCES = {"spot": "Coinbase", "quotes": "Kalshi", "book": "Kalshi"}


def _websocket_connect(url):
    from websockets.sync.client import connect
    return connect(url, open_timeout=5, close_timeout=1, max_size=1 << 20)


def _context_thread(target, name):
    # a bare threading.Thread would drop the profile and secret scope (plugins/AGENTS.md)
    from agent.memory_provider import spawn_context_thread
    return spawn_context_thread(target, name=name, daemon=True)


def _newest_first(table):
    return sorted(table, key=lambda name: table[name], reverse=True)


def _clean_list(text, field, keep=()):
    names = list(keep)
    for part in (text or "").split(","):
        if part.strip():
            name = clean_ticker(part, field=field)
            if name not in names:
                names.append(name)
    return names[len(keep):]


def parse_watch(ticker, tickers):
    """The ``/live`` query as ``(selected or None, [other tickers])``; a bad ticker or too many is a 400."""
    selected = clean_ticker(ticker, field="ticker") if ticker not in (None, "") else None
    others = _clean_list(tickers, "tickers", keep=[selected] if selected else [])
    if len(others) > MAX_WATCHED:
        raise KalshiError(400, f"tickers takes at most {MAX_WATCHED} markets; got {len(others)}", field="tickers")
    return selected, others


def parse_books(books):
    """The ``/live`` ``books`` query: the markets whose order books the pane wants, cleaned like ``tickers``."""
    names = _clean_list(books, "books")
    if len(names) > MAX_BOOKS:
        raise KalshiError(400, f"books takes at most {MAX_BOOKS} markets; got {len(names)}", field="books")
    return names


def read_book(client, ticker, depth=FILL_BOOK_DEPTH, timeout=FILL_BOOK_TIMEOUT):
    """One ``GET /markets/{ticker}/orderbook`` for a paper fill. A failed read is a sentence: nothing fills on it."""
    try:
        levels = book_from(client.get_json(f"/markets/{ticker}/orderbook", {"depth": depth}, timeout=timeout), depth)
    except (KalshiError, ValueError) as exc:
        raise KalshiError(502, f"The order book for {ticker} could not be read ({exc}); nothing filled.",
                          field="book") from None
    return {"ticker": ticker, "ts_ms": round(time.time() * 1000), **levels}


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
        self.last_read_ms = None
        self.clean_since = None
        self.reading = threading.Lock()

    @property
    def every(self):
        return EVERY_STEPS[self.step]

    def forget(self):
        self.ok, self.step, self.note, self.cause, self.last_good, self.clean_since = True, 0, None, None, None, None
        self.last_read_ms = None

    def recovered(self):
        self.halt, self.halts, self.retry_at = None, 0, None


class Feed:
    """One per process (``shared()``). Every upstream is injectable so tests drive it with fakes."""

    def __init__(self, *, http_get=None, ws_connect=None, clock=None, sleeper=None, thread_factory=None,
                 endpoints=None):
        self.endpoints = dict(endpoints) if endpoints else dict(REAL_ENDPOINTS, test_data=False)
        # each loop gets its own transport: a kept-open connection is never shared between threads
        self._clients = {name: PublicClient(transport=http_get or KeepAliveGet(), base=self.endpoints["public_base"],
                                            timeout=READ_TIMEOUT, spot_url=self.endpoints["spot_rest"])
                         for name in LANES}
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
        self._booked = {}
        self._priority = {}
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
        self._book_note = None
        self._pinned = []

    # ---- watching -------------------------------------------------------------------------------------------

    def set_pinned(self, tickers):
        """The watchlist, newest pin first, as the desk last read or wrote it. Kept across idle: it is a setting, not
        market data."""
        with self._lock:
            self._pinned = [name for name in dict.fromkeys(tickers or ()) if name]

    def plan(self, ticker=None, tickers=(), books=()):
        """``(tickers to quote, books to read)`` for one /live ask. The pane's own come first (its books are its held
        positions, then the selected market); the pinned markets follow, newest pin first, quoted up to
        ``MAX_WATCHED`` and booked while ``MAX_BOOKS`` has room. A pinned market left without a book shows the listed
        quote, and its row says so (``quote_source: "list"``). ``MAX_BOOKS`` is what keeps these in the same
        ``BOOKS_PER_READ`` read as the contest's priority legs of an open 15-minute and hourly window; at a window's
        turn, when the next windows' legs are booked too, they take turns and the lane says how often each is read."""
        with self._lock:
            pinned = list(self._pinned)
        quoted = list(dict.fromkeys([*tickers, *(name for name in pinned if name != ticker)]))
        booked = list(dict.fromkeys([*books, *pinned]))
        return quoted[:MAX_WATCHED], booked[:MAX_BOOKS]

    def touch(self, ticker=None, tickers=(), books=(), priority_books=()):
        """Watch these markets for ``IDLE_SECONDS``, read the books of ``ticker``, ``books`` and ``priority_books``,
        and start any loop that is not running. Never blocks on I/O. When more books are asked for than one read
        takes, ``priority_books`` are read every time after the newest selected market, before the others.

        A loop that crashed or could not start is restarted only once its retry time has passed, so a loop that
        fails at once is not respawned on every request and its reason stays on the lane until a good read."""
        with self._lock:
            now = self._clock()
            # a loop asleep in its backoff has not seen the idle yet; what it holds is from before the pane left
            if self._last_touch is not None and now - self._last_touch > IDLE_SECONDS:
                for name, lane in self._lanes.items():
                    self._forget(name, lane)
            self._last_touch = now
            for name in ([ticker] if ticker else []) + list(tickers or ()) + list(books or ()) + list(priority_books or ()):
                self._watch[name] = now
            if ticker:
                self._selected[ticker] = now
            for name in list(books or ()) + list(priority_books or ()):
                self._booked[name] = now
            for name in priority_books or ():
                self._priority[name] = now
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
            self._book_note = None
        else:
            self._spot = None
            self._tail.clear()
            self._tail_floor = self._seq
            self._stream_down, self._stream_failures, self._stream_next = None, 0, 0.0
            lane.mode = "stream" if self._stream_unusable is None else "poll"

    def _watched(self):
        """``(tickers to quote, books to read, how many of those lead every read)``: the newest selected market,
        then the priority books, then the other selected and asked-for books, each newest first. Forgets markets
        nobody has asked for lately."""
        with self._lock:
            now = self._clock()
            for table in (self._watch, self._selected, self._booked, self._priority):
                for name in [name for name, seen in table.items() if now - seen > IDLE_SECONDS]:
                    del table[name]
            for name in [name for name in self._markets if name not in self._watch]:
                del self._markets[name]
            for name in [name for name in self._books if name not in self._selected and name not in self._booked]:
                del self._books[name]
            selected = _newest_first(self._selected)
            lead = selected[:1] + [name for name in _newest_first(self._priority) if name not in selected[:1]]
            chosen = lead + [name for name in selected[1:] + _newest_first(self._booked) if name not in lead]
            chosen = list(dict.fromkeys(chosen))
            rest = sorted((name for name in self._watch if name not in chosen),
                          key=lambda name: self._watch[name], reverse=True)
            ordered = chosen + rest
            self._watch_note = (f"watching {len(ordered)} markets; reading the {MAX_WATCHED} asked for most recently"
                                if len(ordered) > MAX_WATCHED else None)
            self._book_note = self._books_note(len(chosen), len(lead))
            return ordered[:MAX_WATCHED], chosen, len(lead)

    def _books_note(self, count, lead):
        """More books than one read serves: the leading ones are read every time, the others share the rest."""
        if count <= BOOKS_PER_READ:
            return None
        slots = BOOKS_PER_READ - min(lead, BOOKS_PER_READ)
        if not slots:
            return f"{count} books; only the first {BOOKS_PER_READ} are read"
        rounds = math.ceil((count - lead) / slots)
        return f"{count} books, each read every {rounds * self._lanes['book'].every} s"

    def _book_round(self, chosen, lead):
        """The leading books every read; the others take the remaining slots in turn."""
        if len(chosen) <= BOOKS_PER_READ:
            return chosen
        head = chosen[:min(lead, BOOKS_PER_READ)]
        rest = chosen[len(head):]
        slots = BOOKS_PER_READ - len(head)
        if not slots:
            return head
        with self._lock:
            start = self._book_turn % len(rest)
            self._book_turn = start + slots
        return [*head, *(rest[start:] + rest[:start])[:slots]]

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

    def _one_at_a_time(self, name, read):
        """Run ``read`` unless this lane's last read is still out: a slow Kalshi is never asked twice at once."""
        lane = self._lanes[name]
        if not lane.reading.acquire(blocking=False):
            return lane.every
        try:
            return read()
        finally:
            lane.reading.release()

    def _timed(self, name, call):
        started = self._clock()
        try:
            return call()
        finally:
            took = round((self._clock() - started) * 1000)
            with self._lock:
                self._lanes[name].last_read_ms = took

    def read_quotes_once(self):
        """One ``GET /markets?tickers=...`` for every watched market. Returns the seconds until the next read."""
        return self._one_at_a_time("quotes", self._read_quotes)

    def _read_quotes(self):
        tickers, _chosen, _lead = self._watched()
        if not tickers:
            return self._lanes["quotes"].every
        try:
            views = markets_from(self._timed("quotes", lambda: self._clients["quotes"].get_json(
                "/markets", {"tickers": ",".join(tickers)})))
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
        """One ``GET /markets/orderbooks?tickers=...`` for up to ``BOOKS_PER_READ`` books, each kept to ``BOOK_DEPTH``
        levels a side. Returns the seconds until the next read; a failed read slows the lane."""
        return self._one_at_a_time("book", self._read_books)

    def _read_books(self):
        _tickers, chosen, lead = self._watched()
        if not chosen:
            return self._lanes["book"].every
        names = self._book_round(chosen, lead)
        try:
            read = books_from(self._timed("book", lambda: self._clients["book"].get_json(
                BOOKS_PATH, {"tickers": names})), names)
        except Exception as exc:
            return self._failed("book", "Kalshi", exc)
        with self._lock:
            now_ms = self._ms()
            for name, levels in read.items():
                if name in self._selected or name in self._booked:
                    self._books[name] = {"ticker": name, "ts_ms": now_ms, **levels}
            self._seq += 1
        return self._good("book")

    def read_spot_once(self):
        """One REST spot read, used while the stream is down. Returns the seconds until the next read."""
        try:
            price = _price_text(self._timed("spot", self._clients["spot"].spot)["amount"])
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
            conn = self._ws_connect(self.endpoints["spot_stream"])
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
        """A clean read. What went wrong is over, so its cause goes at once; the slower interval it left steps back
        one step per CLEAN_SECONDS of clean reads, and the lane says when it is back to every second."""
        with self._lock:
            lane = self._lanes[name]
            now = self._clock()
            lane.ok, lane.last_good, lane.cause = True, now, None
            lane.recovered()
            if lane.step:
                if lane.clean_since is None:
                    lane.clean_since = now
                if now - lane.clean_since >= CLEAN_SECONDS:
                    lane.step -= 1
                    lane.clean_since = now if lane.step else None
            lane.note = self._lane_note(name, lane)
            return lane.every

    def _recovering(self, name, lane, now):
        """A lane reading cleanly again at a slower interval: {every_ms, back_to_ms, in_ms}, how often it reads
        now and how long until it is back to every EVERY_STEPS[0] s; None while it fails or reads every second."""
        if not lane.step or lane.cause is not None or not lane.ok or lane.clean_since is None:
            return None
        left = max(0.0, CLEAN_SECONDS - (now - lane.clean_since)) + CLEAN_SECONDS * (lane.step - 1)
        return {"every_ms": lane.every * 1000, "back_to_ms": EVERY_STEPS[0] * 1000, "in_ms": round(left * 1000),
                "source": SOURCES[name]}

    def _lane_note(self, name, lane):
        parts = []
        if name == "spot" and self._stream_unusable is not None:
            parts.append(f"spot stream unavailable: {self._stream_unusable}; polling Coinbase every 1 s")
        elif name == "spot" and self._stream_down:
            parts.append(self._stream_down)
        if lane.cause:
            parts.append(f"{lane.cause}; slowed to every {lane.every} s")
        return "; ".join(parts) or None

    # ---- what a paper fill is priced from --------------------------------------------------------------------

    def fresh_book(self, ticker, max_age=FILL_BOOK_MAX_AGE):
        """The feed's book for ``ticker`` when it is at most ``max_age`` seconds old, else None. Memory only."""
        with self._lock:
            book = self._books.get(ticker)
            if book is None or self._ms() - book["ts_ms"] > max_age * 1000:
                return None
            return dict(book, yes_bids=[list(level) for level in book["yes_bids"]],
                        no_bids=[list(level) for level in book["no_bids"]])

    def shown_book(self, ticker):
        """The book for ``ticker`` as /live shows it: up to ``DROP_MS`` old, marked ``stale`` with its age past
        ``STALE_MS``, else None. What the Portfolio marks to, so it and the market's row agree. Memory only."""
        with self._lock:
            book = self._books.get(ticker)
            return None if book is None else self._book_copy(book, self._ms())[0]

    def book_for_fill(self, ticker, client):
        """The book a paper fill is priced from: the feed's own when it is at most ``FILL_BOOK_MAX_AGE`` s old, else
        one read of ``FILL_BOOK_DEPTH`` levels through ``client`` (a request's own, never a loop's connection)."""
        return self.fresh_book(ticker) or read_book(client, ticker)

    # ---- the route ------------------------------------------------------------------------------------------

    @staticmethod
    def _aged(value, now_ms):
        """``(copy or None, age_ms, stale)``: past ``STALE_MS`` it is marked stale; past ``DROP_MS``, gone."""
        if value is None:
            return None, None, False
        age = now_ms - value["ts_ms"]
        if age > DROP_MS:
            return None, age, True
        copy = dict(value)
        if age > STALE_MS:
            copy.update(stale=True, age_ms=age)
        return copy, age, age > STALE_MS

    def _book_copy(self, book, now_ms):
        shown, age, stale = self._aged(book, now_ms)
        if shown is not None:
            shown["yes_bids"] = [list(level) for level in book["yes_bids"]]
            shown["no_bids"] = [list(level) for level in book["no_bids"]]
        return shown, age, stale

    def live(self, ticker=None, tickers=(), since_seq=None, owner=None, books=()):
        """What ``/live`` returns. Copies from memory under the lock; never reads the network, a file or config.

        ``boot`` changes whenever the process (and so ``seq``) starts again. Every market row is priced from its
        book while the feed holds one (stale or not, up to ``DROP_MS``), else from Kalshi's listed quote, and says
        which. ``book`` is the selected market's, ``books`` every asked-for one the feed holds."""
        with self._lock:
            now = self._clock()
            now_ms = round(now * 1000)
            self._trim_tail(now_ms)
            if since_seq is None or since_seq > self._seq or since_seq < self._tail_floor:
                points = list(self._tail)
            else:
                points = [point for point in self._tail if point[0] > since_seq]
            markets, old_quotes, gone_quotes = {}, [], []
            for name in ([ticker] if ticker else []) + list(tickers or ()):
                shown, age, stale = self._aged(self._markets.get(name), now_ms)
                if shown is None:
                    if age is not None:
                        gone_quotes.append(name)
                    continue
                book, book_age, book_stale = self._aged(self._books.get(name), now_ms)
                if book is not None:
                    # a book past its stale limit is still the price, dimmed with its age: the card, the ladder,
                    # the ticket and the marks all read this one row, never the listed quote in its place
                    shown.pop("stale", None)
                    shown.pop("age_ms", None)
                    markets[name] = quote_from_book(shown, book)
                    if book_stale:
                        markets[name].update(stale=True, age_ms=book_age)
                else:
                    markets[name] = listed_quote(shown)
                    if stale:
                        old_quotes.append(age)
            shown_books, old_books, gone_books = {}, [], 0
            for name in ([ticker] if ticker else []) + [name for name in books or () if name != ticker]:
                shown, age, stale = self._book_copy(self._books.get(name), now_ms)
                if shown is None:
                    gone_books += age is not None
                    continue
                shown_books[name] = shown
                if stale:
                    old_books.append(age)
            kalshi = self._lane_view("quotes", now, extra=self._watch_note,
                                     stale=_stale_note("quotes are", "the ones", old_quotes, len(gone_quotes),
                                                       DROP_MS),
                                     stale_ms=max(old_quotes, default=None))
            # the gap is "the list trails this book"; against a book that is itself stale it would say the opposite
            selected_row = markets.get(ticker) if ticker else None
            kalshi["list_lag"] = list_lag(None if selected_row is None or selected_row.get("stale") else selected_row)
            return {
                "boot": self.boot,
                "server_ms": now_ms,
                "seq": self._seq,
                "owner": owner,
                "endpoints": dict(self.endpoints),
                "feed": {
                    "running": any(lane.alive for lane in self._lanes.values()),
                    "kalshi": kalshi,
                    "book": self._lane_view("book", now, extra=self._book_note,
                                            stale=_stale_note("the book is", "the one", old_books, gone_books,
                                                              DROP_MS),
                                            stale_ms=max(old_books, default=None)),
                    "spot": dict(self._lane_view("spot", now), source=SPOT_SOURCE),
                },
                "spot": dict(self._spot) if self._spot else None,
                "spot_tail": [[ts_ms, price] for _seq, ts_ms, price in points],
                "markets": markets,
                "book": shown_books.get(ticker) if ticker else None,
                "books": {name: book for name, book in shown_books.items() if name in (books or ())},
            }

    def _lane_view(self, name, now, extra=None, stale=None, stale_ms=None):
        lane = self._lanes[name]
        view = {"mode": lane.mode}
        if name != "spot":
            view["every_ms"] = lane.every * 1000
        cause = "; ".join(text for text in (lane.halt, lane.note) if text) or None
        recovering = None if lane.halt else self._recovering(name, lane, now)
        back = (f"{recovering['source']} is answering again; reads are back to every "
                f"{recovering['back_to_ms'] // 1000} s in {math.ceil(recovering['in_ms'] / 1000)} s" if recovering else None)
        notes = [text for text in (lane.halt, lane.note, back, stale, extra) if text]
        view.update({
            "age_ms": None if lane.last_good is None else round((now - lane.last_good) * 1000),
            "ok": lane.ok and lane.halt is None and stale is None,
            "note": "; ".join(notes) or None,
            "cause": cause,
            "stale_ms": stale_ms,
            "last_read_ms": lane.last_read_ms,
            "recovering": recovering,
        })
        return view

    def stop(self):
        """Ends every loop at its next check and for good: a later touch starts nothing on this feed."""
        self._stop.set()


def _stale_note(subject, last, ages, gone, drop_ms):
    """One plain clause, no tickers: how old the oldest shown value is, and how many were left out."""
    parts = []
    if ages:
        parts.append(f"{subject} {max(ages) // 1000} s old; showing {last} last read")
    if gone:
        parts.append(f"{gone} {'market' if gone == 1 else 'markets'} over {drop_ms // 1000} s old left out")
    return "; ".join(parts) or None


_SHARED = None
_SHARED_LOCK = threading.Lock()


def shared(saved_endpoints=None):
    """The process's one feed. Created on first use; its loops still start only on ``touch``.

    Where it reads from (``kalshi.public_base_url``, ``spot_rest_url``, ``spot_stream_url``) is read ONCE, here,
    when the feed is made: ``saved_endpoints`` is a function returning the saved values. A later change to them takes
    effect after the gateway restarts, and the snapshot says so."""
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            from .public import endpoints_from
            chosen, _notes = endpoints_from(saved_endpoints() if saved_endpoints else {})
            _SHARED = Feed(endpoints=chosen)
        return _SHARED
