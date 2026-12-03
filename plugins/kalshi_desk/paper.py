"""Local paper ledger. Marked to the public quote. Its own book, its own file.

A buy fills only when the public ask is at or through the limit, and books at that ask.
A sell fills only when the public bid is at or through the limit, and books at that bid.
Every fill pays Kalshi's taker fee at the named rate kalshi.fee_rate; a NULL rate is "before fees", named,
never a silent zero. P&L is after fees. Cash left counts what was spent, what was paid in fees and what rests.
NULL paper cash refuses the desk and names the setting. Paper trading is switched on through the desk's own
settings door (``setup``), with Hermes's config writer, never a hand edit.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from . import fees
from .errors import KalshiError
from .money import cents_to_dollars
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
    raw,
    setting_name,
    unset_setting,
    write_setting,
)

CT = ZoneInfo("America/Chicago")
SIDES = ("yes", "no")
# The paper book only buys. Selling a held row is close(), the desk's Close: a sell that opened the other side
# would book cost as cash spent and pay the wrong side, so the desk never takes one.
ACTIONS = ("buy",)
CLOSED_STATES = ("settled", "closed")
# What the settings door proposes. The GM sees and changes these before anything is written; the fee rate is
# Kalshi's published taker rate (fees.SOURCE), not a guess.
SETUP_DEFAULTS = {"cash_usd": 100, "max_contracts": 50, "fee_rate": float(fees.SCHEDULE_TAKER_RATE)}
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
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(ledger, indent=2), encoding="utf-8")


def require_paper(cfg):
    """Paper is off when cash is NULL. A missing ledger path is named, not invented."""
    if paper_cash_cents(cfg) is None:
        raise KalshiError(
            409,
            f"{setting_name(PAPER_CASH)} is NULL. Paper desk is off.",
            field=setting_name(PAPER_CASH),
        )
    path = raw(cfg, LEDGER_PATH)
    if not isinstance(path, str) or not path.strip():
        raise KalshiError(
            409,
            f"{setting_name(LEDGER_PATH)} is NULL. Paper desk has nowhere to write.",
            field=setting_name(LEDGER_PATH),
        )
    return path.strip(), paper_cash_cents(cfg)


def _on(cfg):
    path = raw(cfg, LEDGER_PATH)
    return paper_cash_cents(cfg) is not None and isinstance(path, str) and bool(path.strip())


def _rate(cfg):
    """The named fee rate as stored (None when NULL); a value that is not a rate is named."""
    value = raw(cfg, FEE_RATE)
    fees.rate_or_none(value)
    return value


def _quote_cents(market, side, kind):
    return market.get(f"{side}_{kind}_cents")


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


def propose(cfg, ticker, side, action, limit_cents, contracts, source="propose", now=None, market_open=None, market_close=None):
    path, cash = require_paper(cfg)
    _check(ticker, side, action, limit_cents, contracts)
    market_open = _market_time(market_open, "market_open")
    market_close = _market_time(market_close, "market_close")
    _check_max(cfg, contracts)
    rate = _rate(cfg)
    moment = _now(now)
    ledger = load_ledger(path)
    hold = _reserve(limit_cents, contracts, rate)
    free = summary(ledger, cash)["cash_left_cents"]
    if hold > free:
        raise KalshiError(409, f"paper cash free is {cents_to_dollars(free)}; this limit needs {cents_to_dollars(hold)}", field=setting_name(PAPER_CASH))
    row = {
        "id": f"paper-{len(ledger['placements']) + 1}",
        "ticker": ticker,
        "side": side,
        "action": action,
        "limit_cents": int(limit_cents),
        "contracts": int(contracts),
        "filled": 0,
        "reserved_cents": hold,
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
    ledger["placements"].append(row)
    _day_bucket(ledger, moment)["placed"] = _day_bucket(ledger, moment).get("placed", 0) + 1
    save_ledger(path, ledger)
    return row


def _check_max(cfg, contracts):
    cap = raw(cfg, PAPER_MAX)
    if cap is None:
        return
    try:
        limit = int(str(cap))
    except (TypeError, ValueError) as exc:
        raise KalshiError(400, f"{setting_name(PAPER_MAX)} is set but not a number", field=setting_name(PAPER_MAX)) from exc
    if int(contracts) > limit:
        raise KalshiError(409, f"{setting_name(PAPER_MAX)} is {limit}. This limit is not resized.", field=setting_name(PAPER_MAX))


def _check(ticker, side, action, limit_cents, contracts):
    if not isinstance(ticker, str) or not ticker.strip():
        raise KalshiError(400, "ticker is required", field="ticker")
    if side not in SIDES:
        raise KalshiError(400, "side must be yes or no", field="side")
    if action == "sell":
        raise KalshiError(400, "the paper desk does not open a sell; close a held row with Close (POST /paper/close)",
                          field="action")
    if action not in ACTIONS:
        raise KalshiError(400, "action must be buy", field="action")
    if not isinstance(limit_cents, int) or isinstance(limit_cents, bool) or not 1 <= limit_cents <= 99:
        raise KalshiError(400, "limit_cents must be 1 to 99", field="limit_cents")
    if not isinstance(contracts, int) or isinstance(contracts, bool) or contracts < 1:
        raise KalshiError(400, "contracts must be a positive integer", field="contracts")


def apply_quote(cfg, market, now=None):
    """Fill what the public quote has reached, at the quote. Mark the rest to the bid."""
    path, _cash = require_paper(cfg)
    rate = _rate(cfg)
    ledger = load_ledger(path)
    moment = _now(now)
    changed = []
    for row in ledger["placements"]:
        if row.get("ticker") != market.get("ticker") or row.get("status") not in ("open",):
            continue
        if price_reached(row, market):
            _fill(row, market, moment, ledger, rate)
        row["mark_cents"] = mark_cents(row, market)
        row["unrealized_cents"] = _unrealized(row)
        changed.append(row["id"])
    save_ledger(path, ledger)
    return {"updated": changed, "placements": [row for row in ledger["placements"] if row.get("ticker") == market.get("ticker")]}


def apply_quotes(cfg, markets, now=None):
    """Every open market with a resting row, not only the one the pane selected."""
    if not _on(cfg):
        return []
    resting = {row.get("ticker") for row in load_ledger(raw(cfg, LEDGER_PATH).strip())["placements"] if row.get("status") == "open"}
    touched = []
    for market in markets or []:
        if market.get("ticker") in resting:
            apply_quote(cfg, market, now=now)
            touched.append(market["ticker"])
    return touched


def _fill(row, market, moment, ledger, rate):
    remaining = int(row["contracts"]) - int(row["filled"])
    if remaining <= 0:
        return
    kind = "ask"
    shown = _size(market, row["side"], kind)
    take = remaining if shown is None else min(remaining, shown)
    if take <= 0:
        return
    price = int(_quote_cents(market, row["side"], kind))
    fee = fees.fee_centicents(take, price, rate)
    row["fills"].append({"at": moment.isoformat(), "contracts": take, "price_cents": price, "fee_centicents": fee})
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


def _unrealized(row):
    filled = int(row.get("filled") or 0)
    mark = row.get("mark_cents")
    if filled <= 0 or mark is None:
        return None
    avg = int(row["cost_cents"]) // filled
    return (int(mark) - avg) * filled


def settle(cfg, market, now=None):
    """Close from the market result. A missing result is a failure, not a guess. P&L is after the fees paid."""
    result = (market.get("result") or "").strip().lower()
    if result not in SIDES:
        raise KalshiError(400, "market result is not yes or no", field="result")
    path, cash = require_paper(cfg)
    ledger = load_ledger(path)
    moment = _now(now)
    closed = []
    for row in ledger["placements"]:
        if row.get("ticker") != market.get("ticker") or row.get("status") in CLOSED_STATES:
            continue
        payout = _payout(row, result)
        fee_cents = int(row.get("fee_cents") or 0)
        row["status"] = "settled"
        row["result"] = result
        row["payout_cents"] = payout
        row["pnl_cents"] = payout - int(row.get("cost_cents") or 0) - fee_cents
        row["before_fees"] = booked_before_fees(row)
        if int(row.get("filled") or 0) <= 0:
            row["outcome"] = "not_filled"
        elif int(row["filled"]) < int(row["contracts"]):
            row["outcome"] = "partial"
        else:
            row["outcome"] = "filled"
        row["reserved_cents"] = 0
        row["settled_at"] = moment.isoformat()
        bucket = _day_bucket(ledger, moment)
        bucket["pnl_cents"] = bucket.get("pnl_cents", 0) + row["pnl_cents"]
        bucket["fees_cents"] = bucket.get("fees_cents", 0) + fee_cents
        bucket[row["outcome"]] = bucket.get(row["outcome"], 0) + 1
        closed.append(row["id"])
    save_ledger(path, ledger)
    return {"settled": closed, "cash_cents": cash, "note": "cash setting is the opening bankroll; pnl is in the day bucket"}



def close(cfg, row_id, client, now=None):
    """Sell a held paper position at the live bid, now: a taker sell that pays the fee, realizes the P&L and frees
    the cash. The one Sell the desk offers, so pressing it never opens the other side. Nothing is sent to Kalshi."""
    path, _cash = require_paper(cfg)
    rate = _rate(cfg)
    ledger = load_ledger(path)
    moment = _now(now)
    row = next((item for item in ledger["placements"] if item.get("id") == row_id), None)
    if row is None:
        raise KalshiError(404, f"no paper row {row_id!r}", field="id")
    if row.get("status") in CLOSED_STATES:
        raise KalshiError(409, f"{row_id} is already {row['status']}", field="id")
    if row.get("action") != "buy":
        raise KalshiError(409, f"{row_id} is a sell; only a bought position closes here", field="id")
    held = int(row.get("filled") or 0)
    if held <= 0:
        raise KalshiError(409, f"{row_id} holds nothing to close; its limit is still resting", field="id")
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
    bid = _quote_cents(market, row["side"], "bid")
    if bid is None or int(bid) <= 0:
        raise KalshiError(409, f"{row['ticker']} has no {row['side']} bid to close into right now", field="bid")
    shown = _size(market, row["side"], "bid")
    if shown is not None and int(shown) < held:
        raise KalshiError(409, f"the {row['side']} bid shows {int(shown)}; this position holds {held}, and Close sells all of it",
                          field="bid")
    price = int(bid)
    fee = fees.fee_centicents(held, price, rate)
    proceeds = price * held
    row["close"] = {"at": moment.isoformat(), "contracts": held, "price_cents": price, "fee_centicents": fee}
    row["fee_centicents"] = int(row.get("fee_centicents") or 0) + (fee or 0)
    row["fee_cents"] = fees.cents_from_centicents(row["fee_centicents"])
    row["before_fees"] = booked_before_fees(row)
    row["status"] = "closed"
    row["outcome"] = "closed"
    row["reserved_cents"] = 0
    row["payout_cents"] = proceeds
    row["pnl_cents"] = proceeds - int(row.get("cost_cents") or 0) - int(row["fee_cents"])
    row["mark_cents"] = price
    row["unrealized_cents"] = None
    row["closed_at"] = moment.isoformat()
    bucket = _day_bucket(ledger, moment)
    bucket["pnl_cents"] = bucket.get("pnl_cents", 0) + row["pnl_cents"]
    bucket["fees_cents"] = bucket.get("fees_cents", 0) + int(row["fee_cents"])
    bucket["closed"] = bucket.get("closed", 0) + 1
    save_ledger(path, ledger)
    return row


def settle_due(cfg, client, known=(), now=None):
    """Settle every row whose market has a result, so a filled paper trade realizes its P&L on the desk.

    A market still in the desk's own lists (``known``) is read from there; any other is asked for by ticker on
    the public API, once its close has passed (a row that never learned its close is asked at once and told).
    A market past its close with no result yet waits for the next read. Nothing here sends."""
    if not _on(cfg):
        return {"settled": [], "waiting": [], "errors": []}
    path, _cash = require_paper(cfg)
    moment = _now(now)
    ledger = load_ledger(path)
    listed = {market.get("ticker"): market for market in known or [] if market.get("ticker")}
    due = []
    for row in ledger["placements"]:
        if row.get("status") in CLOSED_STATES or row.get("ticker") in due:
            continue
        closed = _parse_close(row.get("market_close"))
        if closed is not None and moment < closed and row["ticker"] not in listed:
            continue
        due.append(row["ticker"])
    settled, waiting, errors = [], [], []
    for ticker in due:
        market = listed.get(ticker)
        if market is None:
            try:
                body = client.get_json(f"/markets/{ticker}")
                if not isinstance(body, dict):
                    raise KalshiError(502, f"the public read of {ticker} was not an object", field="market")
                from .markets import market_view
                market = market_view(body.get("market") or body)
            except (KalshiError, ValueError) as exc:
                errors.append({"ticker": ticker, "error": str(exc)})
                continue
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
    ledger = load_ledger(path)
    changed = False
    for row in ledger["placements"]:
        if row.get("ticker") == ticker and row.get("status") not in CLOSED_STATES and not row.get("market_close"):
            row["market_close"] = close_iso
            changed = True
    if changed:
        save_ledger(path, ledger)


def _payout(row, result):
    filled = int(row.get("filled") or 0)
    return filled * 100 if row["side"] == result else 0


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
        spent += int(row.get("cost_cents") or 0)
        fees_paid += int(row.get("fee_cents") or 0)
        before_rows += 1 if booked_before_fees(row) else 0
        if row.get("status") in CLOSED_STATES:
            payouts += int(row.get("payout_cents") or 0)
            realized += int(row.get("pnl_cents") or 0)
            continue
        reserved += int(row.get("reserved_cents") or 0)
        filled = int(row.get("filled") or 0)
        mark = row.get("mark_cents")
        if filled > 0 and mark is not None and row.get("action") == "buy":
            open_value += filled * int(mark)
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
    """The local book, or the named off state. Never another desk's file."""
    if paper_cash_cents(cfg) is None:
        return {
            "on": False,
            "setting": setting_name(PAPER_CASH),
            "state": "NULL",
            "message": f"{setting_name(PAPER_CASH)} is NULL. Paper desk is off.",
            "placements": [],
            "opening_skips": [],
            "days": {},
        }
    path = raw(cfg, LEDGER_PATH)
    if not isinstance(path, str) or not path.strip():
        return {
            "on": False,
            "setting": setting_name(LEDGER_PATH),
            "state": "NULL",
            "message": f"{setting_name(LEDGER_PATH)} is NULL. Paper desk is off.",
            "placements": [],
            "opening_skips": [],
            "days": {},
        }
    ledger = load_ledger(path.strip())
    cash = paper_cash_cents(cfg)
    rate = raw(cfg, FEE_RATE)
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
        "ledger_path_set": True,
        "fee_setting": setting_name(FEE_RATE),
        "fee_rate": None if rate is None else str(rate),
        "fee_error": fee_error,
        "before_fees": rate is None,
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
    if paper_cash_cents(cfg) is None:
        return []
    path = raw(cfg, LEDGER_PATH)
    if not isinstance(path, str) or not path.strip():
        return []
    moment = _now(now)
    closes = {}
    for market in markets or []:
        ticker = market.get("ticker")
        closed = _parse_close(market.get("close_time"))
        if ticker and closed is not None:
            closes[ticker] = closed
    ledger = load_ledger(path.strip())
    died = []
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
        row["note"] = "unfilled size died at close"
        died.append(row["ticker"])
    if died:
        save_ledger(path.strip(), ledger)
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
    """What the pane needs to offer "Turn on paper trading": whether this host can write, the proposed values
    (a valid value that is already set is shown as it is, never replaced by a proposal), the settings it would
    write, which of them are NULL now and which are set."""
    defaults = {
        "cash_usd": _stored_or(raw(cfg, PAPER_CASH), lambda value: _json_number(_money_text(value, PAPER_CASH)), SETUP_DEFAULTS["cash_usd"]),
        "max_contracts": _stored_or(raw(cfg, PAPER_MAX), lambda value: int(_count_text(_json_number(str(value)), PAPER_MAX)), SETUP_DEFAULTS["max_contracts"]),
        "fee_rate": _stored_or(raw(cfg, FEE_RATE), _rate_number, SETUP_DEFAULTS["fee_rate"]),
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
    """Turn paper trading on: write the ledger path under this profile's home, the starting cash, the max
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
