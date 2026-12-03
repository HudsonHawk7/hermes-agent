"""The watchlist: markets the owner pinned, kept in the setting kalshi.watchlist as a list of tickers, newest pin
first, at most ``MAX_PINNED``. Written only through Hermes's own config writer. The feed is told the list whenever
the desk reads or writes it, so pinned markets are quoted (and booked while there is room) without /live ever reading
config.
"""
from __future__ import annotations

import json

from .errors import KalshiError
from .markets import clean_ticker
from .settings import WATCHLIST, raw, setting_name, write_setting

MAX_PINNED = 30


def read(cfg):
    """``(tickers, sentence or None)``. NULL is an empty list. A set value that is not a list of tickers is named and
    the desk shows no pins meanwhile; repeats are dropped and anything past ``MAX_PINNED`` is said, not kept."""
    value = raw(cfg, WATCHLIST)
    if value is None:
        return [], None
    name = setting_name(WATCHLIST)
    if not isinstance(value, list):
        return [], f"{name} is set but is not a list of tickers; no market is pinned until it is."
    tickers = []
    for item in value:
        try:
            ticker = clean_ticker(item, field=name)
        except KalshiError as exc:
            return [], f"{exc}; no market is pinned until it is fixed."
        if ticker not in tickers:
            tickers.append(ticker)
    if len(tickers) > MAX_PINNED:
        return tickers[:MAX_PINNED], f"{name} lists {len(tickers)} markets; the desk keeps the newest {MAX_PINNED}."
    return tickers, None


def view(cfg):
    tickers, error = read(cfg)
    return {"tickers": tickers, "max": MAX_PINNED, "setting": setting_name(WATCHLIST), "error": error}


def change(cfg, body, writer):
    """``POST /watchlist {ticker, pinned}``: pin a market (it goes first) or unpin it. A pin past ``MAX_PINNED`` is
    refused in words; a change that changes nothing writes nothing."""
    if not isinstance(body, dict):
        raise KalshiError(400, "Send {ticker, pinned}.", field="ticker")
    ticker = clean_ticker(body.get("ticker"))
    pinned = body.get("pinned")
    if not isinstance(pinned, bool):
        raise KalshiError(400, "pinned must be true or false.", field="pinned")
    current, _error = read(cfg)
    rest = [item for item in current if item != ticker]
    if pinned and ticker not in current and len(rest) >= MAX_PINNED:
        raise KalshiError(409, f"The watchlist holds at most {MAX_PINNED} markets; remove one before pinning "
                               f"{ticker}.", field="ticker")
    wanted = [ticker, *rest] if pinned else rest
    if wanted == current and raw(cfg, WATCHLIST) == current:
        return {"tickers": current, "written": []}
    if writer is None:
        raise KalshiError(409, f"This Hermes cannot write settings from the desk; {setting_name(WATCHLIST)} stays as "
                               "it is.", field=setting_name(WATCHLIST))
    write_setting(writer, setting_name(WATCHLIST), json.dumps(wanted))
    return {"tickers": wanted, "written": [setting_name(WATCHLIST)]}
