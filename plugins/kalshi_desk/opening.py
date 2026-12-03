"""Opening paper limits. The desk places them. An agent cannot set, arm, size, or time the rule.

One paper limit per new window, inside kalshi.opening_place_within_seconds.
A miss is logged late and not retried. A cap skips the whole limit. It is not resized.
NULL opening_limits_enabled is off and named. opening_live_armed stays a later card.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .errors import KalshiError
from .paper import book, editing, ledger_lock, load_ledger, propose, require_paper
from .settings import (
    LEDGER_PATH,
    OPENING_CONTRACTS,
    OPENING_DAILY_CAP,
    OPENING_ENABLED,
    OPENING_LIVE,
    OPENING_MAX_MARKETS,
    OPENING_MAX_PRICE_CENTS,
    OPENING_SERIES,
    OPENING_SIDE,
    OPENING_WITHIN,
    raw,
    setting_name,
)

SOURCE = "opening"


def _moment(now):
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now


def _parse_time(text):
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _saved(cfg):
    path = raw(cfg, LEDGER_PATH)
    if not isinstance(path, str) or not path.strip():
        return {}
    try:
        ledger = load_ledger(path)
    except Exception:
        return {}
    saved = ledger.get("opening_rule")
    return saved if isinstance(saved, dict) else {}


def effective(cfg):
    """Named settings win. A pane save fills only leaves the config left NULL."""
    saved = _saved(cfg)
    if not saved:
        return cfg if isinstance(cfg, dict) else {"kalshi": {}}
    section = dict((cfg or {}).get("kalshi") or {})
    for key, value in saved.items():
        if raw({"kalshi": section}, key) is None and value is not None:
            section[key] = value
    return {"kalshi": section}


def rule_view(cfg):
    """The rule as the pane draws it. NULL is named. A missing field is off. Never a send."""
    cfg = effective(cfg)
    enabled = raw(cfg, OPENING_ENABLED)
    live = _live_arm(cfg)
    within = _bound(cfg)
    if enabled is None:
        return _off(
            OPENING_ENABLED, "NULL",
            f"{setting_name(OPENING_ENABLED)} is NULL. Opening limits are off.",
            live, within=within,
        )
    if enabled is not True:
        return _off(
            OPENING_ENABLED, "off",
            f"{setting_name(OPENING_ENABLED)} is off. The next open is skipped.",
            live, within=within,
        )
    if within is None:
        return _off(
            OPENING_WITHIN, "NULL",
            f"{setting_name(OPENING_WITHIN)} is NULL. Do not place.",
            live,
        )
    missing = _missing(cfg)
    if missing:
        return _off(
            missing[0], "NULL",
            f"{missing[0]} is NULL. Opening limits are off.",
            live, missing, within,
        )
    side = str(raw(cfg, OPENING_SIDE)).lower()
    price = int(str(raw(cfg, OPENING_MAX_PRICE_CENTS)))
    contracts = int(str(raw(cfg, OPENING_CONTRACTS)))
    markets_per_day = int(str(raw(cfg, OPENING_MAX_MARKETS)))
    cap = raw(cfg, OPENING_DAILY_CAP)
    return {
        "on": True,
        "series": str(raw(cfg, OPENING_SERIES)),
        "side": side,
        "max_price_cents": price,
        "contracts": contracts,
        "max_markets_per_day": markets_per_day,
        "daily_dollar_cap": cap,
        "place_within_seconds": within,
        "message": (
            f"{setting_name(OPENING_ENABLED)} is on. "
            f"Side {side}. Max price {price} cents. Contracts {contracts}. "
            f"{setting_name(OPENING_WITHIN)} is {within}."
        ),
        "live_armed": live,
        "sends": False,
    }


def _live_arm(cfg):
    value = raw(cfg, OPENING_LIVE)
    return {
        "setting": setting_name(OPENING_LIVE),
        "state": "NULL" if value is None else "set",
        "armed": False,
        "sends": False,
        "message": (
            f"{setting_name(OPENING_LIVE)} is NULL. Paper only."
            if value is None
            else f"{setting_name(OPENING_LIVE)} is set. v1 does not send."
        ),
    }


def _bound(cfg):
    value = raw(cfg, OPENING_WITHIN)
    if value is None:
        return None
    return int(str(value))


def _off(key, state, message, live, missing=None, within=None):
    name = key if isinstance(key, str) and key.startswith("kalshi.") else setting_name(key)
    view = {
        "on": False,
        "setting": name,
        "state": state,
        "message": message,
        "place_within_seconds": within,
        "live_armed": live,
        "sends": False,
    }
    if missing:
        view["missing"] = missing
    return view


def _missing(cfg):
    names = []
    for key in (OPENING_SERIES, OPENING_SIDE, OPENING_MAX_PRICE_CENTS, OPENING_CONTRACTS, OPENING_MAX_MARKETS, OPENING_DAILY_CAP):
        if raw(cfg, key) is None:
            names.append(setting_name(key))
    return names


def _already(ledger, ticker):
    for row in ledger.get("placements") or []:
        if row.get("ticker") == ticker and row.get("source") == SOURCE:
            return row
    for row in ledger.get("opening_skips") or []:
        if row.get("ticker") == ticker:
            return row
    return None


def _placed_today(ledger, day):
    count = 0
    spent = 0
    for row in ledger.get("placements") or []:
        if row.get("source") != SOURCE:
            continue
        opened = _parse_time(row.get("opened_at"))
        if opened is None or _ct_day(opened) != day:
            continue
        count += 1
        spent += int(row["limit_cents"]) * int(row["contracts"])
    return count, spent


def _ct_day(moment):
    from zoneinfo import ZoneInfo
    return moment.astimezone(ZoneInfo("America/Chicago")).date().isoformat()


def tick(cfg, markets, now=None):
    """Place at most one opening paper limit per new window inside the bound."""
    view = rule_view(cfg)
    if not view.get("on"):
        skipped = _note_off(cfg, markets, now) if view.get("state") == "off" else []
        return {"placed": [], "skipped": skipped, "rule": view, "sends": False}
    try:
        path, _cash = require_paper(cfg)
    except KalshiError as exc:
        return {"placed": [], "skipped": [{"reason": str(exc)}], "rule": view, "sends": False}
    # the whole pass holds the ledger: two snapshots at once must not both place for the same window
    with ledger_lock(path):
        return _place(cfg, view, path, markets, now)


def _place(cfg, view, path, markets, now):
    ledger = load_ledger(path)
    moment = _moment(now)
    placed = []
    skipped = []
    bound = int(view["place_within_seconds"])
    for market in markets:
        if market.get("ticker") is None:
            continue
        if view["series"] and not str(market.get("ticker", "")).startswith(str(view["series"])):
            skipped.append({"ticker": market.get("ticker"), "reason": "other series"})
            continue
        existing = _already(ledger, market["ticker"])
        if existing:
            skipped.append({"ticker": market["ticker"], "reason": "already recorded"})
            continue
        opened = _parse_time(market.get("open_time"))
        if opened is None:
            raise KalshiError(400, f"{market['ticker']} has no open_time", field="open_time")
        age = (moment - opened).total_seconds()
        if age < 0:
            skipped.append({"ticker": market["ticker"], "reason": "not open yet"})
            continue
        if age > bound:
            _remember_skip(ledger, path, market["ticker"], "late", moment)
            skipped.append({"ticker": market["ticker"], "reason": "late"})
            continue
        decision = _cap(view, ledger, moment)
        if decision["skip"]:
            _remember_skip(ledger, path, market["ticker"], decision["reason"], moment)
            skipped.append({"ticker": market["ticker"], "reason": decision["reason"]})
            continue
        try:
            row = propose(
                cfg,
                market["ticker"],
                view["side"],
                "buy",
                int(view["max_price_cents"]),
                int(view["contracts"]),
                source=SOURCE,
                now=moment,
                market_open=market.get("open_time"),
                market_close=market.get("close_time"),
            )
        except KalshiError as exc:
            # one market the desk cannot place on (a malformed time from the feed, cash run out) is skipped and
            # named; it never aborts the pass for the markets after it
            _remember_skip(ledger, path, market["ticker"], str(exc), moment)
            skipped.append({"ticker": market["ticker"], "reason": str(exc)})
            ledger = load_ledger(path)
            continue
        placed.append(row)
        ledger = load_ledger(path)
    return {"placed": placed, "skipped": skipped, "rule": view, "book": "kalshi-paper", "sends": False}


def _cap(view, ledger, moment):
    """A limit that would break a ceiling is skipped whole. Nothing is resized."""
    day = _ct_day(moment)
    count, spent = _placed_today(ledger, day)
    markets_left = int(view["max_markets_per_day"]) - count
    from decimal import Decimal, ROUND_HALF_UP
    cap_cents = int((Decimal(str(view["daily_dollar_cap"])) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    price = int(view["max_price_cents"])
    contracts = int(view["contracts"])
    cost = price * contracts
    dollar_left = cap_cents - spent
    over_markets = markets_left < 1
    over_dollars = price <= 0 or cost > dollar_left
    if over_markets and over_dollars:
        tighter = "max markets per day" if markets_left <= 0 else "daily dollar cap"
        return {"skip": True, "reason": tighter}
    if over_markets:
        return {"skip": True, "reason": "max markets per day"}
    if over_dollars:
        return {"skip": True, "reason": "daily dollar cap"}
    return {"skip": False, "reason": "ok"}


def _note_off(cfg, markets, now):
    """An explicit off skips this open once. NULL is not a skip, so a later save can still place."""
    path = raw(cfg, LEDGER_PATH)
    if not isinstance(path, str) or not path.strip() or not markets:
        return []
    moment = _moment(now)
    skipped = []
    with ledger_lock(path):
        ledger = load_ledger(path)
        for market in markets:
            ticker = market.get("ticker")
            if not ticker:
                continue
            if _already(ledger, ticker):
                skipped.append({"ticker": ticker, "reason": "already recorded"})
                continue
            opened = _parse_time(market.get("open_time"))
            if opened is not None and (moment - opened).total_seconds() < 0:
                skipped.append({"ticker": ticker, "reason": "not open yet"})
                continue
            _remember_skip(ledger, path, ticker, "rule off", moment)
            ledger = load_ledger(path)
            skipped.append({"ticker": ticker, "reason": "rule off"})
    return skipped


def _remember_skip(ledger, path, ticker, reason, moment):
    """Note the skip on the caller's copy and write it onto the ledger as it is on disk, under the lock."""
    entry = {"ticker": ticker, "reason": reason, "at": moment.isoformat(), "source": SOURCE}
    ledger.setdefault("opening_skips", []).append(entry)
    with editing(path) as fresh:
        fresh.setdefault("opening_skips", []).append(entry)


def status(cfg, now=None):
    view = rule_view(cfg)
    paper = book(cfg)
    report = None
    rows = []
    if paper.get("on"):
        from .paper import day_report
        moment = _moment(now)
        # the day's numbers count the opening book alone, the same rows the log shows; a paper fill the GM placed
        # by hand is the Paper desk's business. before_fees comes from the rows, never forced.
        mine = [row for row in paper.get("placements") or [] if row.get("source") == SOURCE]
        report = day_report({"placements": mine}, _ct_day(moment))
        rows = [_log_row(row) for row in mine]
        rows.extend(_skip_row(row) for row in paper.get("opening_skips") or [])
    return {
        "rule": view,
        "paper": paper,
        "day": report,
        "log": rows,
        "receipt": False,
        "before_fees": bool(report and report.get("before_fees")),
        "sends": False,
    }


def _log_row(row):
    filled = int(row.get("filled") or 0)
    contracts = int(row.get("contracts") or 0)
    if row.get("status") == "expired" or row.get("outcome") == "not_filled":
        result = "Not filled" if filled == 0 else "Partly filled"
    elif row.get("outcome") == "filled":
        result = "Filled"
    elif row.get("outcome") == "partial":
        result = "Partly filled"
    elif row.get("status") == "open":
        result = "Resting"
    else:
        result = "Not filled"
    return {
        "ticker": row.get("ticker"),
        "placed": row.get("opened_at"),
        "result": result,
        "fill": f"{filled}/{contracts}",
        "pnl_cents": row.get("pnl_cents"),
        "sample": False,
    }


def _skip_row(row):
    return {
        "ticker": row.get("ticker"),
        "placed": row.get("at"),
        "result": "Skipped",
        "reason": row.get("reason"),
        "fill": "0/0",
        "pnl_cents": None,
        "sample": False,
    }


def save_rule(cfg, body):
    """Write the GM's rule into this desk's ledger. Sends nothing. Cannot arm live."""
    if not isinstance(body, dict):
        raise KalshiError(400, "rule body is required", field="rule")
    if body.get("opening_live_armed") is not None or body.get("live_armed") is not None:
        raise KalshiError(400, f"{setting_name(OPENING_LIVE)} stays NULL. v1 does not send.", field=setting_name(OPENING_LIVE))
    enabled = body.get("enabled")
    if enabled not in (True, False):
        raise KalshiError(400, f"{setting_name(OPENING_ENABLED)} must be on or off", field=setting_name(OPENING_ENABLED))
    side = str(body.get("side") or "").strip().lower()
    if side not in ("yes", "no"):
        raise KalshiError(400, "side must be yes or no", field=OPENING_SIDE)
    price = body.get("max_price_cents")
    contracts = body.get("contracts")
    markets_cap = body.get("max_markets_per_day")
    if not isinstance(price, int) or isinstance(price, bool) or not 1 <= price <= 99:
        raise KalshiError(400, "max price must be 1 to 99 cents", field=OPENING_MAX_PRICE_CENTS)
    if not isinstance(contracts, int) or isinstance(contracts, bool) or contracts < 1:
        raise KalshiError(400, "contracts per market must be a positive integer", field=OPENING_CONTRACTS)
    if not isinstance(markets_cap, int) or isinstance(markets_cap, bool) or markets_cap < 1:
        raise KalshiError(400, "max markets per day must be a positive integer", field=OPENING_MAX_MARKETS)
    cap = body.get("daily_dollar_cap")
    if isinstance(cap, bool) or not isinstance(cap, (int, float)) or cap <= 0:
        raise KalshiError(400, "daily dollar cap must be a positive number", field=OPENING_DAILY_CAP)
    series = str(body.get("series") or "KXBTC15M")
    if series != "KXBTC15M":
        raise KalshiError(400, "series is KXBTC15M in v1", field=OPENING_SERIES)
    # the bound is part of the rule the GM sets on the pane; without it the rule could never place and the pane
    # could only name the NULL (a dead end found 12/2). A named config value still wins over the saved rule.
    within = body.get("place_within_seconds")
    if within is not None and (isinstance(within, bool) or not isinstance(within, int) or not 1 <= within <= 300):
        raise KalshiError(400, "place within must be a whole number of seconds from 1 to 300", field=OPENING_WITHIN)
    path = raw(cfg, LEDGER_PATH)
    if not isinstance(path, str) or not path.strip():
        raise KalshiError(409, f"{setting_name(LEDGER_PATH)} is NULL. The rule has nowhere to save.", field=setting_name(LEDGER_PATH))
    with editing(path) as ledger:
        ledger["opening_rule"] = {
            OPENING_ENABLED: enabled,
            OPENING_SERIES: series,
            OPENING_SIDE: side,
            OPENING_MAX_PRICE_CENTS: price,
            OPENING_CONTRACTS: contracts,
            OPENING_MAX_MARKETS: markets_cap,
            OPENING_DAILY_CAP: cap,
            OPENING_WITHIN: within,
        }
    return {"saved": True, "sent": False, "rule": rule_view(cfg)}
