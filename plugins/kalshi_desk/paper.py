"""Local paper ledger. Its own book, its own file. Paper never fills at Kalshi's listed quote: it trails the order
book by seconds in a fast market, so every fill and Close is priced from a book.

A buy placed from the desk reads that market's book (``book_reader``): at or under the limit it fills whole at the
book ask, rounded up, if the top level holds it; otherwise it is refused in words or rests. A resting limit fills
later only from a market row priced from a fresh book (``quote_source: "book"``), at that ask. A Close sells at the
book bid rounded down. Open rows are marked to the book bid when the row has one, else the listed bid, and say which.
Every fill pays Kalshi's taker fee at kalshi.fee_rate. P&L is after fees. Cash left counts what was spent, what was
paid in fees and what rests. Paper works out of the box: a NULL setting reads as its starting value
(``settings.starting_value``), and the ledger file is made on the first write. The three values are changed through
the desk's own settings door (``setup``), with Hermes's config writer, never a hand edit.
"""
from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from pm.filesystem import durable_write_bytes, lock_path, unlock_fd

from . import fees
from .errors import KalshiError, UpstreamAnswer
from .markets import book_top, clean_ticker
from .money import cents_to_dollars, dollars_to_cents_down, dollars_to_cents_up
from .settings import (
    API_KEY_ID,
    FEE_RATE,
    LEDGER_PATH,
    LIVE_ORDERS,
    OPENING_LIVE,
    PAPER_CASH,
    PAPER_MAX,
    PRIVATE_KEY,
    paper_cash_cents,
    paper_value,
    raw,
    setting_name,
    starting_value,
    unset_setting,
    write_setting,
)

CT = ZoneInfo("America/Chicago")
SIDES = ("yes", "no")
# A sell only ever sells contracts held on that side (a take-profit); it never opens the other side, so the paper
# desk has no short. A buy row: open (resting, maybe partly filled) -> filled (held) -> closed or settled, or
# cancelled with nothing filled. A sell row: open (resting) -> sold, cancelled or expired.
ACTIONS = ("buy", "sell")
CLOSED_STATES = ("settled", "closed", "cancelled", "sold")
# A resting limit fills and marks; a filled position keeps marking to the live bid until it closes or settles.
MARKED_STATES = ("open", "filled")
TITLE_MAX_CHARS = 120
# Only a market Kalshi still trades has a quote that can fill or mark a row; any other status keeps its last quote.
TRADING_STATES = ("open", "active")
LEDGER_LOCK_SECONDS = 2.0
# A ticker Kalshi answered 404 for is not asked again on every snapshot.
NOT_FOUND_RETRY = timedelta(minutes=10)
_NOT_FOUND = {}
SETUP_SETTINGS = (LEDGER_PATH, PAPER_CASH, PAPER_MAX, FEE_RATE)
DOOR_BODY_KEYS = ("cash_usd", "max_contracts", "fee_rate")
NEVER_FROM_THE_DOOR = (API_KEY_ID, PRIVATE_KEY, LIVE_ORDERS, OPENING_LIVE)
LEDGER_FILE = ("kalshi", "paper-ledger.json")
# Paper bankroll and size ceilings for the door: large enough for any paper plan, small enough that a typo
# ("1e21") or a runaway value is refused in words instead of becoming the book.
MAX_PAPER_CASH = Decimal("1000000")
MAX_PAPER_CONTRACTS = 10000


def _now(now):
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now


def _day(moment):
    return moment.astimezone(CT).date().isoformat()


def empty_ledger():
    return {"placements": [], "days": {}, "opening_skips": []}


def load_ledger(path):
    folder = Path(path)
    if not folder.is_file():
        return empty_ledger()
    data = json.loads(folder.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("placements"), list):
        raise KalshiError(500, f"{setting_name(LEDGER_PATH)} is not a paper ledger", field=setting_name(LEDGER_PATH))
    data.setdefault("days", {})
    data.setdefault("opening_skips", [])
    return data


def save_ledger(path, ledger):
    """Replace the ledger whole: a temp file beside it, fsynced, swapped in with ``os.replace`` (retried while
    Windows holds the file), so a crash or a reader never sees half a ledger. Same JSON as before: two-space
    indent, UTF-8, the folder made when missing. Callers hold ``ledger_lock``."""
    durable_write_bytes(Path(path), json.dumps(ledger, indent=2).encode("utf-8"))


class LedgerBusy(KalshiError):
    """The paper ledger's lock was not free in time. Nothing was read or written; the caller says so."""


_HELD = threading.local()


@contextmanager
def ledger_lock(path):
    """Hold the paper ledger for one read-modify-write. One ``<ledger>.lock`` file lock covers this process's
    threads and every other process on the file (each profile's plugin host is its own). Re-entrant on a thread,
    so a held pass can still call ``propose`` or ``settle``. Not had within ``LEDGER_LOCK_SECONDS``: ``LedgerBusy``."""
    key = os.path.abspath(str(path).strip())
    held = getattr(_HELD, "paths", None)
    if held is None:
        held = _HELD.paths = {}
    if key in held:
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    lock_file = Path(f"{key}.lock")
    try:
        fd = lock_path(lock_file, timeout=LEDGER_LOCK_SECONDS, create_dir=True)
    except OSError as exc:
        raise KalshiError(500, f"the paper ledger lock {lock_file.name} could not be opened: {exc}",
                          field=setting_name(LEDGER_PATH)) from None
    if fd is None:
        raise LedgerBusy(503, f"the paper ledger is busy: {lock_file.name} was not free within "
                              f"{LEDGER_LOCK_SECONDS:g} s; nothing was written", field=setting_name(LEDGER_PATH))
    held[key] = 1
    try:
        yield
    finally:
        del held[key]
        unlock_fd(fd)
        os.close(fd)


@contextmanager
def editing(path, cash_cents=None, moment=None):
    """The ledger, loaded under ``ledger_lock`` and written back only when something in it changed.

    With ``cash_cents``, the first write of a CT day records the equity the ledger held before it under that day
    (``start_equity_cents``, ``start_at``): what "change today" is measured from. Nothing is recorded on a pass that
    writes nothing."""
    with ledger_lock(path):
        ledger = load_ledger(path)
        before = json.dumps(ledger, sort_keys=True)
        start = None if cash_cents is None else summary(ledger, cash_cents)["equity_cents"]
        yield ledger
        if json.dumps(ledger, sort_keys=True) != before:
            if start is not None:
                when = _now(moment)
                bucket = _day_bucket(ledger, when)
                if "start_equity_cents" not in bucket:
                    bucket.update(start_equity_cents=start, start_at=when.isoformat())
            save_ledger(path, ledger)


def ledger_path(cfg):
    """The paper ledger: kalshi.ledger_path when set, else ``kalshi/paper-ledger.json`` under this profile's home."""
    path = raw(cfg, LEDGER_PATH)
    if isinstance(path, str) and path.strip():
        return path.strip()
    from hermes_constants import get_hermes_home
    return Path(get_hermes_home(), *LEDGER_FILE).as_posix()


def require_paper(cfg):
    """``(ledger path, cash in cents)``. Paper is always on; a set cash that is not a number is named."""
    try:
        cash = paper_cash_cents(cfg)
    except ValueError as exc:
        raise KalshiError(400, str(exc), field=setting_name(PAPER_CASH)) from None
    return ledger_path(cfg), cash


def _rate(cfg):
    """The fee rate in use: the stored one, or the schedule's when NULL. A value that is not a rate is named."""
    value = paper_value(cfg, FEE_RATE)
    fees.rate_or_none(value)
    return value


def _quote_cents(market, side, kind):
    """The quote in whole cents, never better than the real one: Kalshi's exact dollars string, when the market
    carries it, with an ask rounded up and a bid rounded down ('0.0420' asks 5, '0.9290' bids 92), the same as the
    row's cents. An empty side ('0.0000', '1.0000' or none) is None: nothing to fill against or mark to."""
    exact = market.get(f"{side}_{kind}_dollars")
    if exact is not None and str(exact).strip():
        cents = dollars_to_cents_up(exact) if kind == "ask" else dollars_to_cents_down(exact)
    else:
        cents = market.get(f"{side}_{kind}_cents")
    return int(cents) if cents is not None and 1 <= int(cents) <= 99 else None


def quotable(market, moment):
    """True when the market's quote can fill or mark a paper row: Kalshi still trades it (open or active), it has
    no result and its close has not passed. A closed market's last quote is frozen, not a price."""
    if str(market.get("status") or "").strip().lower() not in TRADING_STATES:
        return False
    if (market.get("result") or "").strip():
        return False
    closes = _parse_close(market.get("close_time"))
    return closes is None or moment < closes


def _size(market, side, kind):
    return market.get(f"{side}_{kind}_size")


def price_reached(placement, market):
    """A buy limit is reached when the ask is at or under it. Anything else never fills."""
    if placement.get("action") != "buy":
        return False
    ask = _quote_cents(market, placement["side"], "ask")
    return ask is not None and ask <= placement["limit_cents"]


def mark_cents(placement, market):
    """Open paper is marked to the live bid of the held side, not the ask."""
    return _quote_cents(market, placement["side"], "bid")


def is_sell(row):
    return row.get("action") == "sell"


def held_count(row):
    """Contracts a buy row holds now: what filled, less what resting sells took from it."""
    if is_sell(row) or row.get("status") in CLOSED_STATES:
        return 0
    return max(0, int(row.get("filled") or 0) - int(row.get("sold") or 0))


def resting(row):
    """An order still on the book: open, with contracts not filled yet."""
    return row.get("status") == "open" and int(row.get("filled") or 0) < int(row.get("contracts") or 0)


def pending(row):
    """A row the desk still has to read a market for: a buy not closed, or a sell still resting."""
    return row.get("status") == "open" if is_sell(row) else row.get("status") not in CLOSED_STATES


def position(ledger, ticker, side):
    """``(held, covered)`` on one market side: the contracts held, and how many of them resting sells cover."""
    held = covered = 0
    for row in ledger["placements"]:
        if row.get("ticker") != ticker or row.get("side") != side:
            continue
        if is_sell(row):
            covered += int(row["contracts"]) - int(row.get("filled") or 0) if resting(row) else 0
        else:
            held += held_count(row)
    return held, covered


def held_tickers(cfg):
    """Every ticker with a row still waiting on a fill, a close or a result, whatever its series."""
    rows = load_ledger(ledger_path(cfg))["placements"]
    return sorted({row["ticker"] for row in rows if row.get("ticker") and pending(row)})


def _reserve(limit_cents, contracts, rate):
    """What a resting limit holds back: its cost plus the fee it would pay at that price, the way the exchange
    reserves fee + positionCost. A NULL rate reserves no fee, and the book says it is before fees."""
    return int(limit_cents) * int(contracts) + (fees.fee_cents(contracts, limit_cents, rate) or 0)


MARKET_TIME_MAX_CHARS = 40


def _market_time(value, name):
    """A market's open or close as the pane sends it: None, or an ISO time short enough to be one."""
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > MARKET_TIME_MAX_CHARS or _parse_close(value) is None:
        raise KalshiError(400, f"{name} must be an ISO time of at most {MARKET_TIME_MAX_CHARS} characters", field=name)
    return value


def _book_take(book, side, limit_cents, contracts):
    """What a buy at ``limit_cents`` takes from this book now: ``(dollars, cents, size)`` of the top ask when it is
    at or under the limit and holds the whole order, None when the ask is above the limit (the order rests). An
    empty side, an ask paper cannot buy, or a top level smaller than the order is refused in words: v1 has no
    partial fills and never walks the book."""
    SIDE = side.upper()
    top = book_top(book, side, "ask")
    if top is None:
        raise KalshiError(409, f"No {SIDE} sell offers in the book right now; nothing filled.", field="book")
    dollars, cents, size = top
    if not 1 <= cents <= 99:
        raise KalshiError(409, f"The {SIDE} ask in the book is ${dollars}; paper buys in whole cents from 1¢ to 99¢, "
                               "so nothing filled.", field="book")
    if cents > int(limit_cents):
        return None
    if int(contracts) > size:
        raise KalshiError(409, f"The best {SIDE} offer is {size:g} contracts at {cents}¢; this order is for {contracts}. "
                               "Paper fills only from the top of the book, so nothing filled.", field="book")
    return dollars, cents, size


def _trade(moment, contracts, price, fee, dollars, size):
    return {"at": moment.isoformat(), "contracts": contracts, "price_cents": price, "fee_centicents": fee,
            "quote_source": "book", "dollars": dollars, "level_size": size}


def _title(value):
    """The market's name as the pane sends it, kept on the row so a portfolio names it without a read."""
    if value is None:
        return None
    if not isinstance(value, str) or len(value.strip()) > TITLE_MAX_CHARS:
        raise KalshiError(400, f"title must be text of at most {TITLE_MAX_CHARS} characters", field="title")
    return value.strip() or None


def _new_row(ledger, ticker, side, action, limit_cents, contracts, source, moment, market_open, market_close, rate,
             title, test_data):
    row = {
        "id": f"paper-{len(ledger['placements']) + 1}",
        "ticker": ticker,
        "side": side,
        "action": action,
        "limit_cents": int(limit_cents),
        "contracts": int(contracts),
        "filled": 0,
        "reserved_cents": 0,
        "cost_cents": 0,
        "fee_centicents": 0,
        "fee_cents": 0,
        "fee_rate": None if rate is None else str(rate),
        "before_fees": rate is None,
        "status": "open",
        "outcome": "open",
        "source": source,
        "opened_at": moment.isoformat(),
        "market_open": market_open,
        "market_close": market_close,
        "fills": [],
    }
    if title:
        row["title"] = title
    if test_data:
        row["test_data"] = True
    return row


def propose(cfg, ticker, side, action, limit_cents, contracts, source="propose", now=None, market_open=None,
            market_close=None, book_reader=None, test_data=False, title=None):
    """Place a paper buy, or a resting sell of contracts held. With ``book_reader`` (the desk's ticket) the market's
    book is read after the checks: a buy at or under the limit fills whole at the book ask now, above it the limit
    rests; a sell at or under the book bid fills whole at that bid now when the top bid holds it, else it rests.
    Without one (an agent's proposal, an opening limit) it rests, and fills only from a book later."""
    path, cash = require_paper(cfg)
    _check(ticker, side, action, limit_cents, contracts)
    ticker = clean_ticker(ticker)
    market_open = _market_time(market_open, "market_open")
    market_close = _market_time(market_close, "market_close")
    title = _title(title)
    _check_max(cfg, contracts)
    rate = _rate(cfg)
    moment = _now(now)
    if action == "sell":
        return _propose_sell(path, cash, ticker, side, limit_cents, contracts, source, moment, market_open,
                             market_close, rate, title, book_reader, test_data)
    # the book is read before the ledger is held: the lock is never kept across a network call
    take = _book_take(book_reader(ticker), side, limit_cents, contracts) if book_reader is not None else None
    with editing(path, cash, moment) as ledger:
        free = summary(ledger, cash)["cash_left_cents"]
        if take is not None:
            fee = fees.fee_centicents(contracts, take[1], rate)
            hold = take[1] * int(contracts) + (fees.cents_from_centicents(fee) or 0)
            if hold > free:
                raise KalshiError(409, f"paper cash free is {cents_to_dollars(free)}; this buy costs {cents_to_dollars(hold)} "
                                       "with its fee, so nothing filled", field=setting_name(PAPER_CASH))
        else:
            hold = _reserve(limit_cents, contracts, rate)
            if hold > free:
                raise KalshiError(409, f"paper cash free is {cents_to_dollars(free)}; this limit needs {cents_to_dollars(hold)}", field=setting_name(PAPER_CASH))
        row = _new_row(ledger, ticker, side, action, limit_cents, contracts, source, moment, market_open, market_close,
                       rate, title, test_data)
        row["reserved_cents"] = hold
        if take is not None:
            dollars, price, size = take
            fee = fees.fee_centicents(contracts, price, rate)
            row["fills"].append(_trade(moment, int(contracts), price, fee, dollars, size))
            row.update(filled=int(contracts), cost_cents=price * int(contracts), fee_centicents=fee or 0,
                       fee_cents=fees.cents_from_centicents(fee or 0), reserved_cents=0, status="filled",
                       outcome="filled", quote_source="book", fill_dollars=dollars, fill_level_size=size)
            row["before_fees"] = booked_before_fees(row)
        ledger["placements"].append(row)
        _day_bucket(ledger, moment)["placed"] = _day_bucket(ledger, moment).get("placed", 0) + 1
    return row


def _check_max(cfg, contracts):
    cap = paper_value(cfg, PAPER_MAX)
    try:
        limit = int(str(cap))
    except (TypeError, ValueError) as exc:
        raise KalshiError(400, "The max contracts a paper fill is saved as something that is not a number; set it "
                               "again under Change.", field=setting_name(PAPER_MAX)) from exc
    if int(contracts) > limit:
        raise KalshiError(409, f"At most {limit} contract{'' if limit == 1 else 's'} a paper fill, the max set under "
                               f"Change; this order is for {contracts}, so nothing was booked.",
                          field=setting_name(PAPER_MAX))


def _check(ticker, side, action, limit_cents, contracts):
    if not isinstance(ticker, str) or not ticker.strip():
        raise KalshiError(400, "ticker is required", field="ticker")
    if side not in SIDES:
        raise KalshiError(400, "side must be yes or no", field="side")
    if action not in ACTIONS:
        raise KalshiError(400, "action must be buy or sell", field="action")
    _check_limit(limit_cents)
    _check_count(contracts)


def _check_limit(limit_cents):
    if not isinstance(limit_cents, int) or isinstance(limit_cents, bool) or not 1 <= limit_cents <= 99:
        raise KalshiError(400, "limit_cents must be 1 to 99", field="limit_cents")


def _check_count(contracts):
    if not isinstance(contracts, int) or isinstance(contracts, bool) or contracts < 1:
        raise KalshiError(400, "contracts must be a positive integer", field="contracts")


# ---- resting sells (take-profit) -----------------------------------------------------------------------------------

def _sell_reach(book_or_market, side, limit_cents, from_book):
    """``(dollars, cents, size)`` of the bid a sell at ``limit_cents`` would take now, or None when the bid is below
    the limit or there is none. ``from_book``: a book from the feed; else a market row priced from one."""
    if from_book:
        top = book_top(book_or_market, side, "bid")
        if top is None:
            return None
        dollars, cents, size = top
    else:
        cents = _quote_cents(book_or_market, side, "bid")
        if cents is None:
            return None
        dollars, size = book_or_market.get(f"{side}_bid_dollars"), book_or_market.get(f"{side}_bid_size")
    if not 1 <= cents <= 99 or cents < int(limit_cents):
        return None
    return dollars, cents, size


def _too_small_note(side, cents, size, count):
    """A sell whose limit the bid reached, waiting because the top bid is smaller than the order (no partial fills)."""
    return (f"The {side.upper()} bid reached {cents}¢ but the top level holds {size:g}; this sell fills whole when "
            f"one bid level holds all {count}.")


def _sell_or_wait(row, ledger, moment, reach, rate, test_data=False):
    """Fill a resting sell whole at the bid it reached when that level holds it; else say on the row why it waits."""
    left = int(row["contracts"]) - int(row.get("filled") or 0)
    if reach is None:
        row.pop("note", None)
        return False
    dollars, cents, size = reach
    if position(ledger, row["ticker"], row["side"])[0] < left:
        _cancel_row(row, moment, f"fewer {row['side'].upper()} contracts are held than this sell")
        return False
    if size is not None and float(size) < left:
        row["note"] = _too_small_note(row["side"], cents, float(size), left)
        return False
    _sell_fill(row, ledger, moment, cents, dollars, size, rate, test_data)
    return True


def _propose_sell(path, cash, ticker, side, limit_cents, contracts, source, moment, market_open, market_close, rate,
                  title, book_reader, test_data):
    book = book_reader(ticker) if book_reader is not None else None
    SIDE = side.upper()
    with editing(path, cash, moment) as ledger:
        held, covered = position(ledger, ticker, side)
        if held <= 0:
            raise KalshiError(409, f"No {SIDE} contracts are held on {ticker}, and the paper desk never sells short, "
                                   "so nothing was placed.", field="action")
        free = held - covered
        if int(contracts) > free:
            raise KalshiError(409, f"You hold {held} {SIDE} on {ticker} and resting sells already cover {covered}, so "
                                   f"a new sell can be at most {free}; nothing was placed.", field="contracts")
        row = _new_row(ledger, ticker, side, "sell", limit_cents, contracts, source, moment, market_open,
                       market_close, rate, title, test_data)
        ledger["placements"].append(row)
        _day_bucket(ledger, moment)["placed"] = _day_bucket(ledger, moment).get("placed", 0) + 1
        if book is not None:
            _sell_or_wait(row, ledger, moment, _sell_reach(book, side, limit_cents, True), rate, test_data)
    return row


def _split(total, done_part, done, count, whole):
    """The share of ``total`` that ``count`` more of ``whole`` take, after ``done`` of them took ``done_part``.
    Floors on the running total, so the last ones out take exactly what is left: nothing is lost to rounding."""
    return int(total) * (done + count) // whole - int(done_part) if whole else 0


def _sell_fill(row, ledger, moment, price, dollars, size, rate, test_data=False):
    """A resting sell fills whole at ``price`` (the bid, rounded down): it takes its contracts from the held buy
    rows on that side, oldest first, with their share of cost and buy fee, pays the taker fee and realizes P&L."""
    count = int(row["contracts"]) - int(row.get("filled") or 0)
    fee = fees.fee_centicents(count, price, rate)
    fee_cents = fees.cents_from_centicents(fee or 0)
    basis = basis_fee = 0
    left = count
    for buy in ledger["placements"]:
        if left <= 0:
            break
        if buy is row or is_sell(buy) or buy.get("ticker") != row["ticker"] or buy.get("side") != row["side"]:
            continue
        have = held_count(buy)
        if have <= 0:
            continue
        take = min(have, left)
        filled, sold = int(buy["filled"]), int(buy.get("sold") or 0)
        cost = _split(buy.get("cost_cents") or 0, buy.get("sold_cost_cents") or 0, sold, take, filled)
        paid = _split(buy.get("fee_cents") or 0, buy.get("sold_fee_cents") or 0, sold, take, filled)
        buy["sold"] = sold + take
        buy["sold_cost_cents"] = int(buy.get("sold_cost_cents") or 0) + cost
        buy["sold_fee_cents"] = int(buy.get("sold_fee_cents") or 0) + paid
        buy.setdefault("sales", []).append({"at": moment.isoformat(), "contracts": take, "price_cents": price,
                                            "sell_id": row["id"]})
        if held_count(buy) == 0 and buy.get("status") != "open":
            buy.update(status="closed", outcome="sold", reserved_cents=0, payout_cents=0, pnl_cents=0,
                       closed_at=moment.isoformat(), unrealized_cents=None)
        else:
            buy["unrealized_cents"] = _unrealized(buy)
        basis += cost
        basis_fee += paid
        left -= take
    row["fills"].append(_trade(moment, count, price, fee, dollars, size))
    proceeds = price * count
    row.update(filled=int(row.get("filled") or 0) + count, status="sold", outcome="sold", reserved_cents=0,
               fee_centicents=fee or 0, fee_cents=fee_cents, proceeds_cents=proceeds, basis_cents=basis,
               basis_fee_cents=basis_fee, pnl_cents=proceeds - fee_cents - basis - basis_fee,
               sold_at=moment.isoformat(), quote_source="book", fill_dollars=dollars, fill_level_size=size)
    row.pop("note", None)
    row["before_fees"] = booked_before_fees(row)
    if test_data:
        row["test_data"] = True
    bucket = _day_bucket(ledger, moment)
    bucket["pnl_cents"] = bucket.get("pnl_cents", 0) + row["pnl_cents"]
    bucket["fees_cents"] = bucket.get("fees_cents", 0) + fee_cents
    bucket["sold"] = bucket.get("sold", 0) + 1


def _trim_sells(ledger, ticker, side, moment, reason):
    """Resting sells that now cover more than is held on that side are cancelled, newest first, with the reason."""
    held, covered = position(ledger, ticker, side)
    for row in reversed(ledger["placements"]):
        if covered <= held:
            break
        if is_sell(row) and resting(row) and row.get("ticker") == ticker and row.get("side") == side:
            covered -= int(row["contracts"]) - int(row.get("filled") or 0)
            _cancel_row(row, moment, reason)


# ---- cancel and edit -----------------------------------------------------------------------------------------------

def _cancel_row(row, moment, reason):
    """The unfilled part of a resting order stops resting. A buy that partly filled keeps what it holds."""
    left = int(row["contracts"]) - int(row.get("filled") or 0)
    row.update(cancelled_contracts=left, cancelled_at=moment.isoformat(), cancel_reason=reason, reserved_cents=0)
    row.pop("note", None)
    if int(row.get("filled") or 0) > 0 and not is_sell(row):
        row.update(status="filled", outcome="partial")
    else:
        row.update(status="cancelled", outcome="cancelled")


def _row_of(ledger, row_id):
    row = next((item for item in ledger["placements"] if item.get("id") == row_id), None)
    if row is None:
        raise KalshiError(404, f"There is no paper order {str(row_id)[:40]!r}; nothing changed.", field="id")
    if not resting(row):
        raise KalshiError(409, f"{row_id} is not resting any more ({row.get('status')}); nothing changed.", field="id")
    return row


def cancel(cfg, row_id=None, ticker=None, now=None):
    """Cancel one resting paper order (``row_id``), or every resting one on a market (``ticker``). Each is a
    history line with its reason; the cash it held is free again."""
    path, cash = require_paper(cfg)
    moment = _now(now)
    if (row_id is None) == (ticker is None):
        raise KalshiError(400, "Send an order id, or a ticker to cancel every resting order on that market.", field="id")
    with editing(path, cash, moment) as ledger:
        if row_id is not None:
            rows = [_row_of(ledger, row_id)]
        else:
            ticker = clean_ticker(ticker)
            rows = [row for row in ledger["placements"] if row.get("ticker") == ticker and resting(row)]
            if not rows:
                raise KalshiError(409, f"No paper order is resting on {ticker}; nothing was cancelled.", field="ticker")
        for row in rows:
            _cancel_row(row, moment, "cancelled by you")
    return {"cancelled": [row["id"] for row in rows], "placements": rows}


def _marketable_ask(book, side, limit_cents):
    """``(dollars, cents, size)`` of the book ask when a buy at ``limit_cents`` would take it now, else None."""
    top = book_top(book, side, "ask")
    if top is None or not 1 <= top[1] <= 99 or top[1] > int(limit_cents):
        return None
    return top


def edit(cfg, row_id, contracts=None, limit_cents=None, now=None, book_reader=None):
    """Change a resting order's contracts, limit or both. A buy edit re-holds its cash at the new size and limit and
    is refused in words when the free cash does not cover it; one that reaches the book ask fills by the ticket's
    rule (whole, from the top level). A sell edit stays within what is held; one that reaches the bid fills when the
    top bid holds it. Every edit is a line in the row's history."""
    path, cash = require_paper(cfg)
    rate = _rate(cfg)
    moment = _now(now)
    if contracts is None and limit_cents is None:
        raise KalshiError(400, "Send contracts, limit_cents or both.", field="contracts")
    if contracts is not None:
        _check_count(contracts)
        _check_max(cfg, contracts)
    if limit_cents is not None:
        _check_limit(limit_cents)
    first = _row_of(load_ledger(path), row_id)
    # the book is read before the ledger is held: the lock is never kept across a network call
    book = book_reader(first["ticker"]) if book_reader is not None else None
    with editing(path, cash, moment) as ledger:
        row = _row_of(ledger, row_id)
        SIDE = row["side"].upper()
        old_count, old_limit, filled = int(row["contracts"]), int(row["limit_cents"]), int(row.get("filled") or 0)
        count = old_count if contracts is None else int(contracts)
        limit = old_limit if limit_cents is None else int(limit_cents)
        if (count, limit) == (old_count, old_limit):
            raise KalshiError(400, f"{row_id} is already {count} at {limit}¢; nothing changed.", field="contracts")
        if count <= filled:
            raise KalshiError(409, f"{row_id} has {filled} filled already, so it needs more than {filled} contracts; "
                                   "nothing changed.", field="contracts")
        left = count - filled
        change = {"at": moment.isoformat(), "contracts": [old_count, count], "limit_cents": [old_limit, limit]}
        if is_sell(row):
            held, covered = position(ledger, row["ticker"], row["side"])
            others = covered - (old_count - filled)
            if left > held - others:
                raise KalshiError(409, f"You hold {held} {SIDE} on {row['ticker']} and other resting sells cover "
                                       f"{others}, so this sell can be at most {held - others}; nothing changed.",
                                  field="contracts")
            row.setdefault("edits", []).append(change)
            row.update(contracts=count, limit_cents=limit)
            if book is not None:
                _sell_or_wait(row, ledger, moment, _sell_reach(book, row["side"], limit, True), rate)
            return row
        take = _marketable_ask(book, row["side"], limit) if book is not None else None
        free = summary(ledger, cash)["cash_left_cents"] + int(row.get("reserved_cents") or 0)
        if take is not None:
            dollars, price, size = take
            if left > size:
                raise KalshiError(409, f"The best {SIDE} offer is {size:g} contracts at {price}¢; this edit would buy "
                                       f"{left} now. Paper fills only from the top of the book, so nothing changed.",
                                  field="book")
            fee = fees.fee_centicents(left, price, rate)
            hold = price * left + (fees.cents_from_centicents(fee) or 0)
            if hold > free:
                raise KalshiError(409, f"Paper cash free is ${cents_to_dollars(free)}; this edit buys now for "
                                       f"${cents_to_dollars(hold)} with its fee, so nothing changed.",
                                  field=setting_name(PAPER_CASH))
        else:
            hold = _reserve(limit, left, rate)
            if hold > free:
                raise KalshiError(409, f"Paper cash free is ${cents_to_dollars(free)}; this order would hold "
                                       f"${cents_to_dollars(hold)}, so nothing changed.", field=setting_name(PAPER_CASH))
        row.setdefault("edits", []).append(change)
        row.update(contracts=count, limit_cents=limit, reserved_cents=hold)
        if take is not None:
            row["fills"].append(_trade(moment, left, price, fee, dollars, size))
            row.update(filled=count, cost_cents=int(row.get("cost_cents") or 0) + price * left,
                       fee_centicents=int(row.get("fee_centicents") or 0) + (fee or 0), reserved_cents=0,
                       status="filled", outcome="filled", quote_source="book", fill_dollars=dollars,
                       fill_level_size=size)
            row["fee_cents"] = fees.cents_from_centicents(row["fee_centicents"])
            row["before_fees"] = booked_before_fees(row)
    return row


def apply_quote(cfg, market, now=None, test_data=False):
    """Fill what a book-priced market row has reached, at its ask. Mark the rest to the bid."""
    path, cash = require_paper(cfg)
    rate = _rate(cfg)
    moment = _now(now)
    live = quotable(market, moment)
    changed = []
    with editing(path, cash, moment) as ledger:
        for row in ledger["placements"]:
            if not live or row.get("ticker") != market.get("ticker") or row.get("status") not in MARKED_STATES:
                continue
            _quote_row(row, market, moment, ledger, rate, test_data)
            changed.append(row["id"])
    return {"updated": changed, "placements": [row for row in ledger["placements"] if row.get("ticker") == market.get("ticker")]}


def apply_quotes(cfg, markets, now=None, test_data=False):
    """Every trading market with a resting or held row, not only the one the pane selected, in one locked pass
    and at most one write. A market Kalshi no longer trades (see ``quotable``) neither fills nor marks: its rows
    keep their last mark. Only a row priced from a book fills."""
    path, cash = require_paper(cfg)
    rate = _rate(cfg)
    moment = _now(now)
    touched = []
    with editing(path, cash, moment) as ledger:
        held = {}
        for row in ledger["placements"]:
            if row.get("status") in MARKED_STATES:
                held.setdefault(row.get("ticker"), []).append(row)
        for market in markets or []:
            rows = held.get(market.get("ticker"))
            if rows and quotable(market, moment):
                for row in rows:
                    _quote_row(row, market, moment, ledger, rate, test_data)
                touched.append(market["ticker"])
    return touched


def _quote_row(row, market, moment, ledger, rate, test_data=False):
    """Fill what a book-priced quote reached, then remember the price: a buy marks to the bid of its side (the
    first mark of a CT day is kept as that position's start of day), and a resting order keeps the price it would
    trade at now (``quote_cents``: the ask for a buy, the bid for a sell)."""
    source = market.get("quote_source") or "list"
    if is_sell(row):
        if row.get("status") != "open":
            return
        if source == "book":
            _sell_or_wait(row, ledger, moment, _sell_reach(market, row["side"], row["limit_cents"], False), rate,
                          test_data)
        if row.get("status") == "open":
            row["quote_cents"], row["quote_source"] = _quote_cents(market, row["side"], "bid"), source
        return
    if row.get("status") == "open" and source == "book" and price_reached(row, market):
        _fill(row, market, moment, ledger, rate, test_data)
    before = row.get("mark_cents")
    row["mark_cents"] = mark_cents(row, market)
    row["mark_source"] = source
    row["unrealized_cents"] = _unrealized(row)
    if resting(row):
        row["quote_cents"], row["quote_source"] = _quote_cents(market, row["side"], "ask"), source
    if held_count(row) > 0 and row["mark_cents"] is not None:
        marks = _day_bucket(ledger, moment).setdefault("start_marks", {})
        marks.setdefault(f"{row['ticker']}:{row['side']}", before if before is not None else row["mark_cents"])


def _fill(row, market, moment, ledger, rate, test_data=False):
    remaining = int(row["contracts"]) - int(row["filled"])
    if remaining <= 0:
        return
    kind = "ask"
    shown = _size(market, row["side"], kind)
    price = int(_quote_cents(market, row["side"], kind))
    seen = row.get("fill_quote")
    # The same ask at the same size is liquidity this row already took on an earlier read: only size added at that
    # price since then is new. The quote is remembered as last seen, so size others took is not counted as new.
    offered = shown
    if shown is not None and isinstance(seen, dict) and seen.get("price_cents") == price:
        offered = max(0, shown - int(seen.get("size") or 0))
        seen["size"] = shown
    take = remaining if offered is None else min(remaining, offered)
    if take <= 0:
        return
    if shown is not None:
        row["fill_quote"] = {"price_cents": price, "size": shown}
    fee = fees.fee_centicents(take, price, rate)
    dollars = market.get(f"{row['side']}_{kind}_dollars")
    row["fills"].append(_trade(moment, take, price, fee, dollars, shown))
    row.update(quote_source="book", fill_dollars=dollars, fill_level_size=shown)
    if test_data:
        row["test_data"] = True
    row["filled"] = int(row["filled"]) + take
    row["cost_cents"] = int(row.get("cost_cents") or 0) + price * take
    row["fee_centicents"] = int(row.get("fee_centicents") or 0) + (fee or 0)
    row["fee_cents"] = fees.cents_from_centicents(row["fee_centicents"])
    row["before_fees"] = booked_before_fees(row)
    left = int(row["contracts"]) - int(row["filled"])
    if left <= 0:
        row["status"] = "filled"
        row["outcome"] = "filled"
        row["reserved_cents"] = 0
    else:
        row["status"] = "open"
        row["outcome"] = "partial"
        row["reserved_cents"] = _reserve(row["limit_cents"], left, rate)


def booked_before_fees(row):
    """True when one of the row's fills booked no fee: the rate was NULL then, or the desk wrote the fill before it
    charged fees at all (that fill has no fee_centicents). Read from the row; the ledger is never rewritten for it."""
    if row.get("before_fees"):
        return True
    trades = list(row.get("fills") or [])
    if row.get("close"):
        trades.append(row["close"])
    return any(not isinstance(trade, dict) or trade.get("fee_centicents") is None for trade in trades)


def held_cost(row):
    """What the contracts a buy row still holds cost: its cost, less the share sells took out."""
    return int(row.get("cost_cents") or 0) - int(row.get("sold_cost_cents") or 0)


def _unrealized(row):
    held = held_count(row)
    mark = row.get("mark_cents")
    if held <= 0 or mark is None:
        return None
    return int(mark) * held - held_cost(row)


def settle(cfg, market, now=None):
    """Close from the market result. A missing result is a failure, not a guess. P&L is after the fees paid."""
    result = (market.get("result") or "").strip().lower()
    if result not in SIDES:
        raise KalshiError(400, "market result is not yes or no", field="result")
    path, cash = require_paper(cfg)
    moment = _now(now)
    closed = []
    with editing(path, cash, moment) as ledger:
        for row in ledger["placements"]:
            if row.get("ticker") != market.get("ticker") or not pending(row):
                continue
            if is_sell(row):
                _cancel_row(row, moment, f"the market settled {result.upper()}")
                continue
            payout = _payout(row, result)
            fee_cents = int(row.get("fee_cents") or 0)
            row["status"] = "settled"
            row["result"] = result
            row["payout_cents"] = payout
            # what sells already took out of this row was realized on those sells
            row["pnl_cents"] = payout - held_cost(row) - (fee_cents - int(row.get("sold_fee_cents") or 0))
            row["before_fees"] = booked_before_fees(row)
            if int(row.get("filled") or 0) <= 0:
                row["outcome"] = "not_filled"
            elif int(row["filled"]) < int(row["contracts"]):
                row["outcome"] = "partial"
            else:
                row["outcome"] = "filled"
            row["reserved_cents"] = 0
            row["settled_at"] = moment.isoformat()
            row.pop("note", None)
            bucket = _day_bucket(ledger, moment)
            bucket["pnl_cents"] = bucket.get("pnl_cents", 0) + row["pnl_cents"]
            bucket["fees_cents"] = bucket.get("fees_cents", 0) + fee_cents
            bucket[row["outcome"]] = bucket.get(row["outcome"], 0) + 1
            closed.append(row["id"])
    return {"settled": closed, "cash_cents": cash, "note": "cash setting is the opening bankroll; pnl is in the day bucket"}



def close(cfg, row_id, client, now=None, book_reader=None, test_data=False):
    """Sell a held paper position at the book bid, now: a taker sell that pays the fee, realizes the P&L and frees
    the cash. The one Sell the desk offers, so pressing it never opens the other side. Nothing is sent to Kalshi.
    The market is read for its status; the price comes from its book (``book_reader``, else one read through
    ``client``). A bid smaller than the position is refused: Close sells all of it, from the top level only."""
    path, cash = require_paper(cfg)
    rate = _rate(cfg)
    moment = _now(now)
    row = _closable(load_ledger(path), row_id)
    # the market and its book are read before the ledger is held: the lock is never kept across a network call
    body = client.get_json(f"/markets/{row['ticker']}")
    if not isinstance(body, dict):
        raise KalshiError(502, f"the public read of {row['ticker']} was not an object", field="market")
    from .markets import market_view
    market = market_view(body.get("market") or body)
    result = (market.get("result") or "").strip().lower()
    if result in SIDES:
        raise KalshiError(409, f"{row['ticker']} has settled {result}; the desk books that on its next read", field="result")
    closes = _parse_close(market.get("close_time"))
    if closes is not None and moment >= closes:
        raise KalshiError(409, f"{row['ticker']} closed at {closes.isoformat()}; the desk books it from the result", field="close_time")
    if book_reader is None:
        from .feed import read_book
        book = read_book(client, row["ticker"])
    else:
        book = book_reader(row["ticker"])
    top = book_top(book, row["side"], "bid")
    SIDE = row["side"].upper()
    if top is None or not 1 <= top[1] <= 99:
        raise KalshiError(409, f"No {SIDE} buy offers in the book right now; nothing was sold.", field="bid")
    dollars, price, shown = top
    with editing(path, cash, moment) as ledger:
        # the row as it is now: a close, settle or fill that landed during the read wins over the first look
        row = _closable(ledger, row_id)
        held = held_count(row)
        if shown < held:
            raise KalshiError(409, f"The best {SIDE} bid is {shown:g} contracts at {price}¢; this position holds {held}, and "
                                   "Close sells all of it from the top of the book, so nothing was sold.", field="bid")
        fee = fees.fee_centicents(held, price, rate)
        proceeds = price * held
        row["close"] = _trade(moment, held, price, fee, dollars, shown)
        if test_data:
            row["test_data"] = True
        row["fee_centicents"] = int(row.get("fee_centicents") or 0) + (fee or 0)
        row["fee_cents"] = fees.cents_from_centicents(row["fee_centicents"])
        row["before_fees"] = booked_before_fees(row)
        row["status"] = "closed"
        row["outcome"] = "closed"
        row["reserved_cents"] = 0
        row["payout_cents"] = proceeds
        row["pnl_cents"] = proceeds - held_cost(row) - (int(row["fee_cents"]) - int(row.get("sold_fee_cents") or 0))
        row["mark_cents"], row["mark_source"] = price, "book"
        row["unrealized_cents"] = None
        row["closed_at"] = moment.isoformat()
        bucket = _day_bucket(ledger, moment)
        bucket["pnl_cents"] = bucket.get("pnl_cents", 0) + row["pnl_cents"]
        bucket["fees_cents"] = bucket.get("fees_cents", 0) + int(row["fee_cents"])
        bucket["closed"] = bucket.get("closed", 0) + 1
        _trim_sells(ledger, row["ticker"], row["side"], moment, f"the {SIDE} position it would sell was closed")
    return row


def _closable(ledger, row_id):
    row = next((item for item in ledger["placements"] if item.get("id") == row_id), None)
    if row is None:
        raise KalshiError(404, f"no paper row {row_id!r}", field="id")
    if row.get("status") in CLOSED_STATES:
        raise KalshiError(409, f"{row_id} is already {row['status']}", field="id")
    if row.get("action") != "buy":
        raise KalshiError(409, f"{row_id} is a sell; only a bought position closes here", field="id")
    if int(row.get("filled") or 0) <= 0:
        raise KalshiError(409, f"{row_id} holds nothing to close; its limit is still resting", field="id")
    if held_count(row) <= 0:
        raise KalshiError(409, f"{row_id} holds nothing to close; sells took all of it", field="id")
    return row


def settle_due(cfg, client, known=(), now=None):
    """Settle every row whose market has a result, so a filled paper trade realizes its P&L on the desk.

    A market still in the desk's own lists (``known``) is read from there; any other is asked for by ticker on
    the public API, once its close has passed (a row that never learned its close is asked at once and told).
    A market past its close with no result yet waits for the next read. Nothing here sends."""
    path, _cash = require_paper(cfg)
    moment = _now(now)
    ledger = load_ledger(path)
    listed = {market.get("ticker"): market for market in known or [] if market.get("ticker")}
    due = []
    for row in ledger["placements"]:
        if not pending(row) or row.get("ticker") in due:
            continue
        closed = _parse_close(row.get("market_close"))
        if closed is not None and moment < closed and row["ticker"] not in listed:
            continue
        due.append(row["ticker"])
    settled, waiting, errors = [], [], []
    for ticker in due:
        market = listed.get(ticker)
        missing = _NOT_FOUND.get(ticker)
        if market is None and missing is not None and moment < missing[0] + NOT_FOUND_RETRY:
            errors.append({"ticker": ticker, "error": f"{missing[1]}; asked again after "
                                                      f"{(missing[0] + NOT_FOUND_RETRY).isoformat()}"})
            continue
        if market is None:
            try:
                body = client.get_json(f"/markets/{ticker}")
                if not isinstance(body, dict):
                    raise KalshiError(502, f"the public read of {ticker} was not an object", field="market")
                from .markets import market_view
                market = market_view(body.get("market") or body)
            except (KalshiError, ValueError) as exc:
                if isinstance(exc, UpstreamAnswer) and exc.answered == 404:
                    _NOT_FOUND[ticker] = (moment, f"Kalshi has no market {ticker} (404)")
                errors.append({"ticker": ticker, "error": str(exc)})
                continue
            _NOT_FOUND.pop(ticker, None)
        result = (market.get("result") or "").strip().lower()
        if result in SIDES:
            settle(cfg, market, now=moment)
            settled.append(ticker)
            continue
        if market.get("close_time"):
            _remember_close(path, ticker, market["close_time"])
        # a market still trading is not "waiting on a result"; only one past its close with no result yet is
        closed = _parse_close(market.get("close_time"))
        if closed is None or moment >= closed:
            waiting.append(ticker)
    return {"settled": settled, "waiting": waiting, "errors": errors}


def _remember_close(path, ticker, close_iso):
    with editing(path) as ledger:
        for row in ledger["placements"]:
            if row.get("ticker") == ticker and pending(row) and not row.get("market_close"):
                row["market_close"] = close_iso


def _payout(row, result):
    return held_count(row) * 100 if row["side"] == result else 0


def _day_bucket(ledger, moment):
    key = _day(moment)
    ledger.setdefault("days", {})
    ledger["days"].setdefault(key, {"placed": 0, "filled": 0, "partial": 0, "not_filled": 0, "pnl_cents": 0, "fees_cents": 0})
    return ledger["days"][key]


def summary(ledger, cash_cents):
    """Cash left, equity, realized and open P&L, and the fees paid, counted from the rows.

    Cash left = the bankroll minus every fill's cost and fee, plus every settlement's payout, minus what still
    rests. Equity adds back what rests and the held contracts at their mark (the live bid)."""
    spent = fees_paid = payouts = reserved = open_value = realized = open_pnl = before_rows = 0
    for row in ledger.get("placements") or []:
        fees_paid += int(row.get("fee_cents") or 0)
        before_rows += 1 if booked_before_fees(row) else 0
        if is_sell(row):
            # a sell's proceeds come in as cash; its P&L against the cost it took out is realized
            payouts += int(row.get("proceeds_cents") or 0)
            realized += int(row.get("pnl_cents") or 0)
            continue
        spent += int(row.get("cost_cents") or 0)
        if row.get("status") in CLOSED_STATES:
            payouts += int(row.get("payout_cents") or 0)
            realized += int(row.get("pnl_cents") or 0)
            continue
        reserved += int(row.get("reserved_cents") or 0)
        held = held_count(row)
        mark = row.get("mark_cents")
        if held > 0 and mark is not None:
            open_value += held * int(mark)
            open_pnl += int(row.get("unrealized_cents") or 0)
    cash_left = int(cash_cents) - spent - fees_paid + payouts - reserved
    return {
        "cash_cents": int(cash_cents),
        "cash_left_cents": cash_left,
        "reserved_cents": reserved,
        "open_value_cents": open_value,
        "equity_cents": cash_left + reserved + open_value,
        "realized_cents": realized,
        "open_cents": open_pnl,
        "fees_cents": fees_paid,
        "before_fees": before_rows > 0,
        "before_fees_rows": before_rows,
    }


def book(cfg):
    """The local book and the values it runs on (``in_use``: each setting, or its starting value when NULL). Never
    another desk's file. A ledger not written yet is an empty book."""
    ledger = load_ledger(ledger_path(cfg))
    cash = paper_cash_cents(cfg)
    rate = paper_value(cfg, FEE_RATE)
    fee_error = None
    try:
        fees.rate_or_none(rate)
    except KalshiError as exc:
        fee_error = str(exc)
    totals = summary(ledger, cash)
    return {
        "on": True,
        "setting": setting_name(PAPER_CASH),
        "cash_cents": cash,
        "in_use": {
            "cash_usd": cents_to_dollars(cash),
            "max_contracts": paper_value(cfg, PAPER_MAX),
            "fee_rate": str(rate),
            "starting": [setting_name(key) for key in (PAPER_CASH, PAPER_MAX, FEE_RATE) if raw(cfg, key) is None],
        },
        "ledger_path_set": raw(cfg, LEDGER_PATH) is not None,
        "fee_setting": setting_name(FEE_RATE),
        "fee_rate": str(rate),
        "fee_error": fee_error,
        "before_fees": False,
        "before_fees_rows": totals["before_fees_rows"],
        "summary": totals,
        "placements": [dict(row, before_fees=booked_before_fees(row)) for row in ledger["placements"]],
        "opening_skips": ledger.get("opening_skips") or [],
        "days": ledger.get("days") or {},
        "book": "kalshi-paper",
    }


def day_report(ledger, day):
    """Fill rate, fees and paper P&L for one CT day, counted from the ledger rows."""
    rows = []
    for row in ledger.get("placements") or []:
        opened = row.get("opened_at")
        if not opened:
            continue
        moment = datetime.fromisoformat(opened)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        if moment.astimezone(CT).date().isoformat() != day:
            continue
        rows.append(row)
    placed_contracts = sum(int(row.get("contracts") or 0) for row in rows)
    filled_contracts = sum(int(row.get("filled") or 0) for row in rows)
    filled = sum(1 for row in rows if row.get("outcome") == "filled")
    partial = sum(1 for row in rows if row.get("outcome") == "partial")
    not_filled = sum(1 for row in rows if row.get("outcome") == "not_filled")
    closed = sum(1 for row in rows if row.get("outcome") == "closed")
    pnl = sum(int(row.get("pnl_cents") or 0) for row in rows if row.get("pnl_cents") is not None)
    have_pnl = any(row.get("pnl_cents") is not None for row in rows)
    fees_cents = sum(int(row.get("fee_cents") or 0) for row in rows)
    cost_cents = sum(int(row.get("cost_cents") or 0) for row in rows)
    rate = None if placed_contracts == 0 else round(filled_contracts / placed_contracts, 4)
    return {
        "day": day,
        "placed": len(rows),
        "placed_contracts": placed_contracts,
        "filled_contracts": filled_contracts,
        "filled": filled,
        "partial": partial,
        "not_filled": not_filled,
        "closed": closed,
        "fill_rate": rate,
        "pnl_cents": pnl if have_pnl else None,
        "pnl": cents_to_dollars(pnl) if have_pnl else None,
        "fees_cents": fees_cents,
        "fees": cents_to_dollars(fees_cents),
        "cost_cents": cost_cents,
        "before_fees": any(booked_before_fees(row) for row in rows),
    }


def expire_at_close(cfg, markets, now=None):
    """Unfilled size dies at that market's close. Nothing rolls to the next window."""
    path, cash = require_paper(cfg)
    moment = _now(now)
    closes = {}
    for market in markets or []:
        ticker = market.get("ticker")
        closed = _parse_close(market.get("close_time"))
        if ticker and closed is not None:
            closes[ticker] = closed
    died = []
    with editing(path, cash, moment) as ledger:
        for row in ledger["placements"]:
            if row.get("status") != "open":
                continue
            closed = closes.get(row.get("ticker")) or _parse_close(row.get("market_close"))
            if closed is None or moment < closed:
                continue
            filled = int(row.get("filled") or 0)
            row["outcome"] = "not_filled" if filled == 0 else "partial"
            row["status"] = "expired"
            row["reserved_cents"] = 0
            row["expired_at"] = moment.isoformat()
            row["note"] = ("the market closed before the bid reached this sell" if is_sell(row)
                           else "unfilled size died at close")
            died.append(row["ticker"])
    return died


def _parse_close(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


# ---- the settings door -----------------------------------------------------------------

def _json_number(text):
    parsed = Decimal(text)
    return int(parsed) if parsed == parsed.to_integral_value() else float(parsed)


def _stored_or(value, check, fallback):
    """The door proposes a stored value only when it would pass the door's own check for that setting; anything
    else (NULL, Infinity, NaN, 1e400, a word) falls back to the proposal and is named elsewhere. Nothing here can
    stop the snapshot."""
    if value is None:
        return fallback
    try:
        return check(value)
    except (KalshiError, InvalidOperation, OverflowError, ValueError):
        return fallback


def _rate_number(value):
    rate = fees.rate_or_none(value)
    if rate is None:
        raise KalshiError(400, f"{setting_name(FEE_RATE)} is NULL", field=setting_name(FEE_RATE))
    return _json_number(str(rate))


def setup_view(cfg, writable):
    """What the ticket's "Change" control needs: whether this host can write, the values to start the three fields
    from (a valid value that is set is shown as it is, a NULL one as its starting value), the settings a save would
    write, which of them are NULL now and which are set."""
    defaults = {
        "cash_usd": _stored_or(raw(cfg, PAPER_CASH), lambda value: _json_number(_money_text(value, PAPER_CASH)), starting_value(PAPER_CASH)),
        "max_contracts": _stored_or(raw(cfg, PAPER_MAX), lambda value: int(_count_text(_json_number(str(value)), PAPER_MAX)), starting_value(PAPER_MAX)),
        "fee_rate": _stored_or(raw(cfg, FEE_RATE), _rate_number, float(starting_value(FEE_RATE))),
    }
    return {
        "writable": bool(writable),
        "defaults": defaults,
        "settings": [setting_name(key) for key in SETUP_SETTINGS],
        "null": [setting_name(key) for key in SETUP_SETTINGS if raw(cfg, key) is None],
        "set": [setting_name(key) for key in SETUP_SETTINGS if raw(cfg, key) is not None],
        "fee_source": fees.SOURCE,
    }


def _same_value(current, text):
    """A requested value that equals what is set already is not written again."""
    if current is None:
        return False
    try:
        return Decimal(str(current).strip()) == Decimal(text)
    except InvalidOperation:
        return str(current).strip() == text


def _money_text(value, key):
    name = setting_name(key)
    if isinstance(value, bool) or value is None:
        raise KalshiError(400, f"{name} needs a positive dollar amount", field=name)
    text = value.strip() if isinstance(value, str) else str(value)
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise KalshiError(400, f"{name} is not a dollar amount: {text!r}", field=name) from None
    if not amount.is_finite():
        raise KalshiError(400, f"{name} is not a dollar amount: {text!r}", field=name)
    if amount <= 0 or amount != amount.quantize(Decimal("0.01")):
        raise KalshiError(400, f"{name} needs a positive dollar amount with at most two decimals", field=name)
    if amount > MAX_PAPER_CASH:
        raise KalshiError(400, f"{name} is capped at {MAX_PAPER_CASH:f} dollars on paper; got {text}", field=name)
    return text


def _count_text(value, key):
    name = setting_name(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise KalshiError(400, f"{name} needs a whole number of contracts, at least 1", field=name)
    if value > MAX_PAPER_CONTRACTS:
        raise KalshiError(400, f"{name} is capped at {MAX_PAPER_CONTRACTS} contracts on paper; got {value}", field=name)
    return str(value)


def setup(cfg, body, writer, home, unsetter=None):
    """Save the paper values the ticket's "Change" opened: the ledger path under this profile's home, the cash, the max
    contracts per fill and the fee rate, through Hermes's own writer. Checks every value first; a write that
    fails half-way is put back through the same writers. Keys and live switches are never set from here."""
    if not isinstance(body, dict):
        raise KalshiError(400, "setup body is required", field="setup")
    for key in NEVER_FROM_THE_DOOR:
        if key in body or setting_name(key) in body:
            raise KalshiError(400, f"{setting_name(key)} is not set from this door", field=setting_name(key))
    for key in body:
        if key not in DOOR_BODY_KEYS:
            # the ledger path included: the desk chooses it, under this profile's home, never a client
            raise KalshiError(400, f"{key} is not something this door writes; it takes {', '.join(DOOR_BODY_KEYS)}", field=str(key))
    cash = _money_text(body.get("cash_usd"), PAPER_CASH)
    count = _count_text(body.get("max_contracts"), PAPER_MAX)
    rate = body.get("fee_rate")
    rate_text = None
    if rate is not None:
        fees.rate_or_none(rate)
        rate_text = rate.strip() if isinstance(rate, str) else str(rate)
    names = [setting_name(key) for key in (LEDGER_PATH, PAPER_CASH, PAPER_MAX)]
    if writer is None:
        raise KalshiError(409, f"this Hermes cannot write settings from the desk; {', '.join(names)} stay NULL", field=setting_name(PAPER_CASH))
    ledger_path = raw(cfg, LEDGER_PATH)
    writes = []
    if ledger_path is None:
        ledger_path = Path(home, *LEDGER_FILE).as_posix()
        writes.append((LEDGER_PATH, ledger_path))
    if not _same_value(raw(cfg, PAPER_CASH), cash):
        writes.append((PAPER_CASH, cash))
    if not _same_value(raw(cfg, PAPER_MAX), count):
        writes.append((PAPER_MAX, count))
    if rate_text is not None and not _same_value(raw(cfg, FEE_RATE), rate_text):
        writes.append((FEE_RATE, rate_text))
    before = {key: raw(cfg, key) for key, _text in writes}
    done = []
    try:
        for key, text in writes:
            write_setting(writer, setting_name(key), text)
            done.append(key)
    except KalshiError as exc:
        raise KalshiError(exc.status, f"{exc}{_put_back(writer, unsetter, done, before)}", field=exc.field) from None
    except Exception as exc:  # anything write_setting did not name still puts the desk back the way it was
        note = _put_back(writer, unsetter, done, before)
        raise KalshiError(502, f"the setup stopped on {type(exc).__name__}: {exc}{note}", field=setting_name(PAPER_CASH)) from None
    return {
        "written": [setting_name(key) for key, _text in writes],
        "ledger_path": str(ledger_path),
        "sent": False,
    }


def _put_back(writer, unsetter, done, before):
    restored, stuck = [], []
    for key in reversed(done):
        name = setting_name(key)
        try:
            if before[key] is None:
                if unsetter is None:
                    raise KalshiError(409, "this Hermes has no config unsetter", field=name)
                unset_setting(unsetter, name)
            else:
                write_setting(writer, name, str(before[key]))
            restored.append(name)
        except KalshiError as exc:
            stuck.append(f"{name} ({exc})")
    note = f"; {', '.join(restored)} {'was' if len(restored) == 1 else 'were'} put back" if restored else ""
    if stuck:
        note += f"; could not put back {', '.join(stuck)}"
    return note
