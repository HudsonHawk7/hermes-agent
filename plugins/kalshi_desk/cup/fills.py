"""Honest paper fills (CUP-BUILD ruling 7).

A taker buy (entry, rebuy) is decided on tick t and fills on the next tick at that tick's ask, or skips with one of
`price ran`, `stale`, `empty book`, `book too thin`. A resting sell (take profit, ladder) fills at its own offer
price on the first fresh tick whose bid reaches it with enough size. Every fill on one tick of one ticker draws on
one shared remaining-size counter, debited in an order rotated per window and tick.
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
    """Strategy ids in the order they draw on a tick's shared size: sorted, then rotated by
    sha256(window_id + tick_ts_ms), so no strategy always gets first call."""
    ids = list(strategy_ids)
    base = sorted(ids)
    if len(set(base)) != len(base):
        raise ValueError("strategy ids must be unique to share a book")
    if not base:
        return []
    digest = hashlib.sha256(f"{window_id}{int(tick_ts_ms)}".encode()).hexdigest()
    turn = int(digest, 16) % len(base)
    return base[turn:] + base[:turn]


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


def taker_buy(decision_price: Decimal, contracts: int, tick: Tick, side: str,
              shared: SharedSize) -> tuple[Decimal | None, str | None]:
    """Fill a buy decided on the previous tick: (price, None), or (None, skip reason)."""
    if is_stale(tick):
        return None, "stale"
    if empty_book(tick, side):
        return None, "empty book"
    ask = ask_of(tick, side)
    if ask > decision_price + PRICE_RUN:
        return None, "price ran"
    if not shared.take(tick, "buy", side, contracts):
        return None, "book too thin"
    return ask, None


def resting_sell(offer: Decimal, contracts: int, tick: Tick, side: str, shared: SharedSize) -> bool:
    """A resting sell at `offer` fills at `offer` when a fresh bid reaches it with the whole position's size."""
    if is_stale(tick):
        return False
    bid = _sellable_bid(tick, side)
    if bid is None or bid < offer:
        return False
    return shared.take(tick, "sell", side, contracts)
