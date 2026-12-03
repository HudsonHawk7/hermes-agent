"""Read and paper tools. No tool name contains order, cancel, or amend."""
from __future__ import annotations

import json

from .errors import KalshiError
from .public import SERIES, PublicClient
from .settings import setting_name, PAPER_CASH

TOOLSET = "kalshi"
TOOLS = (
    "kalshi_markets",
    "kalshi_quote",
    "kalshi_bars",
    "kalshi_read",
    "kalshi_paper_book",
    "kalshi_paper_propose",
    "kalshi_opening_status",
    "kalshi_ticket",
)


def _schema(name, description, properties, required=()):
    return {
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": properties, "required": list(required)},
    }


SCHEMAS = {
    "kalshi_markets": _schema(
        "kalshi_markets",
        "Public KXBTC15M open market and last settled windows. No key. Not a pick.",
        {},
    ),
    "kalshi_quote": _schema(
        "kalshi_quote",
        "Public yes and no bid and ask for one ticker. No key.",
        {"ticker": {"type": "string"}},
        required=("ticker",),
    ),
    "kalshi_bars": _schema(
        "kalshi_bars",
        "The contract's own 1-minute bars. Does not invent older history.",
        {"ticker": {"type": "string"}},
        required=("ticker",),
    ),
    "kalshi_read": _schema(
        "kalshi_read",
        "A written read of price, line, spot, and path. Information, not a pick.",
        {},
    ),
    "kalshi_paper_book": _schema(
        "kalshi_paper_book",
        "The local paper book, marked to the public quote, with cash left, fees and P&L.",
        {},
    ),
    "kalshi_paper_propose": _schema(
        "kalshi_paper_propose",
        "Place a paper BUY limit in this desk's ledger. Refuses when kalshi.paper_cash_usd is NULL. There is no paper sell: a held row is closed with the desk's Close.",
        {
            "ticker": {"type": "string"},
            "side": {"type": "string", "enum": ["yes", "no"]},
            "action": {"type": "string", "enum": ["buy"]},
            "limit_cents": {"type": "integer"},
            "contracts": {"type": "integer"},
        },
        required=("ticker", "side", "action", "limit_cents", "contracts"),
    ),
    "kalshi_opening_status": _schema(
        "kalshi_opening_status",
        "Opening-limit rule, today's fill rate, and paper P&L before fees. An agent cannot set, arm, size, or time the rule.",
        {},
    ),
    "kalshi_ticket": _schema(
        "kalshi_ticket",
        "The real ticket, drawn and locked. Never shows a key.",
        {},
    ),
}


def already_on():
    return True


def hermes_config():
    from hermes_cli.config import load_config_readonly
    return load_config_readonly()


def handle(name, args, config_reader=None, client=None, now=None, secret_reader=None):
    try:
        cfg = (config_reader or hermes_config)()
        data = {"ok": True, **_run(name, args or {}, cfg, client, now, secret_reader)}
    except KalshiError as exc:
        data = {"ok": False, "error": str(exc), "status": exc.status}
        if exc.field:
            data["field"] = exc.field
    return json.dumps(data, ensure_ascii=False)


def _run(name, args, cfg, client, now, secret_reader):
    from . import desk, opening, paper
    reader = client or PublicClient()
    if name == "kalshi_markets":
        opened, settled = desk.load_markets(reader)
        return {"series": SERIES, "open": opened, "settled": settled, "lag": desk.LAG}
    if name == "kalshi_quote":
        ticker = str(args.get("ticker") or "").strip()
        if not ticker:
            raise KalshiError(400, "ticker is required", field="ticker")
        body = reader.get_json(f"/markets/{ticker}")
        market = body.get("market") or body
        from .markets import market_view
        return {"market": market_view(market)}
    if name == "kalshi_bars":
        ticker = str(args.get("ticker") or "").strip()
        if not ticker:
            raise KalshiError(400, "ticker is required", field="ticker")
        from datetime import datetime, timezone
        moment = now or datetime.now(timezone.utc)
        opened, _settled = desk.load_markets(reader)
        market = next((row for row in opened if row["ticker"] == ticker), {"ticker": ticker, "open_time": None})
        if not market.get("open_time"):
            found = reader.get_json(f"/markets/{ticker}")
            from .markets import market_view
            market = market_view(found.get("market") or found)
        return {"bars": desk.load_bars(reader, market, moment), "invented": False}
    if name == "kalshi_read":
        shot = desk.snapshot(cfg, client=reader, now=now, secret_reader=secret_reader, run_opening=False)
        return {"read": shot["read"], "spot": shot["spot"], "bars": len(shot["bars"])}
    if name == "kalshi_paper_book":
        return paper.book(cfg)
    if name == "kalshi_paper_propose":
        row = paper.propose(
            cfg,
            str(args.get("ticker") or ""),
            args.get("side"),
            args.get("action"),
            args.get("limit_cents"),
            args.get("contracts"),
            now=now,
        )
        return {"placement": row, "setting": setting_name(PAPER_CASH)}
    if name == "kalshi_opening_status":
        if args.get("tick") is True or args.get("arm") is True:
            raise KalshiError(400, "an agent cannot time or arm opening limits", field="tool")
        return opening.status(cfg, now=now)
    if name == "kalshi_ticket":
        return desk.ticket(cfg, secret_reader)
    raise KalshiError(400, "unknown tool", field="tool")
