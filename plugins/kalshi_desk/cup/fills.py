"""Honest paper fills (CUP-BUILD ruling 7).

A taker buy (entry, rebuy) is decided on tick t and fills on the next tick at that tick's ask, or skips with one of
`price ran`, `stale`, `empty book`, `book too thin`; a next tick more than STALE_MS after the decision is `stale`.
A sell offer (take profit, ladder) that is marketable on the first tick after it is placed fills at that tick's bid,
as a taker would; once it has rested through a tick without filling, it fills at its own offer price when a fresh
bid reaches it with enough size. No sell fills on the first tick after a hole longer than STALE_MS. Every fill on
one tick of one ticker draws on one shared remaining-size counter, debited in a per-tick hashed order.
"""
from __future__ import annotations

import hashlib
from decimal import Decimal

from .types import SIDES, Tick

STALE_MS = 2000
PRICE_RUN = Decimal("0.01")
ZERO = Decimal(0)
ONE = Decimal(1)

# Kalshi's book holds only bids: a YES ask is the best NO bid seen from the other side. Buying YES lifts that NO
# bid and selling NO hits it, so the two draw on one pool of contracts; buying NO and selling YES share the other.
_POOL = {("buy", "yes"): "no_bids", ("sell", "no"): "no_bids",
         ("buy", "no"): "yes_bids", ("sell", "yes"): "yes_bids"}
_POOL_SIZES = {"no_bids": ("yes_ask_size", "no_bid_size"), "yes_bids": ("no_ask_size", "yes_bid_size")}


def _side(side):
    if side not in SIDES:
        raise ValueError(f"side {side!r} is not yes or no")
    return side


def ask_of(tick: Tick, side: str) -> Decimal | None:
    return tick.yes_ask if _side(side) == "yes" else tick.no_ask


def bid_of(tick: Tick, side: str) -> Decimal | None:
    return tick.yes_bid if _side(side) == "yes" else tick.no_bid


def is_stale(tick: Tick) -> bool:
    """An unknown quote age is not a fresh quote."""
    return tick.quote_age_ms is None or tick.quote_age_ms > STALE_MS


def empty_book(tick: Tick, side: str) -> bool:
    """Nothing to buy on this side: no ask, an ask at or above 1.00 or at or below 0, or a crossed book."""
    ask, bid = ask_of(tick, side), bid_of(tick, side)
    if ask is None or ask >= ONE or ask <= ZERO:
        return True
    return bid is not None and bid >= ask


def _sellable_bid(tick, side):
    bid, ask = bid_of(tick, side), ask_of(tick, side)
    if bid is None or bid <= ZERO or bid >= ONE:
        return None
    if ask is not None and bid >= ask:
        return None
    return bid


def debit_order(window_id: str, tick_ts_ms: int, strategy_ids) -> list[str]:
    """Strategy ids in the order they draw on a tick's shared size: sorted by
    sha256(window_id | tick_ts_ms | strategy_id). Each pair of strategies swaps places about half the time, so
    no rule is favoured by its name (a rotation would keep alphabetical neighbours in one order)."""
    ids = list(strategy_ids)
    if len(set(ids)) != len(ids):
        raise ValueError("strategy ids must be unique to share a book")
    stamp = f"{window_id}|{int(tick_ts_ms)}|"
    return sorted(ids, key=lambda sid: hashlib.sha256((stamp + sid).encode()).digest())


class SharedSize:
    """Contracts left at the top of the book, per (ticker, pool, tick), across every strategy."""

    def __init__(self):
        self._left = {}

    def _key(self, tick, action, side):
        pool = _POOL.get((action, _side(side)))
        if pool is None:
            raise ValueError(f"action {action!r} is not buy or sell")
        return (tick.ticker, pool, tick.ts_ms), pool

    def remaining(self, tick: Tick, action: str, side: str) -> Decimal:
        key, pool = self._key(tick, action, side)
        if key not in self._left:
            sizes = [getattr(tick, name) for name in _POOL_SIZES[pool] if getattr(tick, name) is not None]
            # The two fields describe one level; when a snapshot disagrees, the smaller is what surely existed.
            self._left[key] = min(sizes) if sizes else ZERO
        return self._left[key]

    def take(self, tick: Tick, action: str, side: str, contracts: int) -> bool:
        left = self.remaining(tick, action, side)
        if left < contracts:
            return False
        key, _pool = self._key(tick, action, side)
        self._left[key] = left - contracts
        return True


def taker_buy(decision_price: Decimal, contracts: int, tick: Tick, side: str, shared: SharedSize, *,
              placed_ms: int) -> tuple[Decimal | None, str | None]:
    """Fill a buy decided on the previous tick: (price, None), or (None, skip reason).

    The fill tick must come within STALE_MS of the decision: after a longer hole the price the buyer would have
    paid is unknown, and accepting only the falls would be a free option."""
    if tick.ts_ms - placed_ms > STALE_MS or is_stale(tick):
        return None, "stale"
    if empty_book(tick, side):
        return None, "empty book"
    ask = ask_of(tick, side)
    if ask > decision_price + PRICE_RUN:
        return None, "price ran"
    if not shared.take(tick, "buy", side, contracts):
        return None, "book too thin"
    return ask, None


def offer_fill(offer: Decimal, contracts: int, tick: Tick, side: str, shared: SharedSize, *, marketable: bool,
               since_last_ms: int | None) -> Decimal | None:
    """The price a sell offer fills at on this tick, or None.

    `marketable`: this is the first tick after the offer was placed, so a bid already at or above it is taken at
    the bid. Otherwise the offer rested and fills at its own price. `since_last_ms`: time since the leg's previous
    accepted tick; after a longer hole than STALE_MS nothing fills on this tick."""
    if is_stale(tick) or (since_last_ms is not None and since_last_ms > STALE_MS):
        return None
    bid = _sellable_bid(tick, side)
    if bid is None or bid < offer or not shared.take(tick, "sell", side, contracts):
        return None
    return bid if marketable else offer
