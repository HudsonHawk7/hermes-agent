"""The Cup's shared vocabulary. Prices are exact Decimal dollars; money is integer centicents."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Mapping, Protocol

FAMILIES = ("m15", "hourly")
ROLES = ("m15", "strike", "bracket_low", "bracket_mid", "bracket_high")
SIDES = ("yes", "no")
RESULTS = ("yes", "no")

_TICK_DECIMALS = ("yes_bid", "yes_ask", "no_bid", "no_ask", "yes_bid_size", "yes_ask_size",
                  "no_bid_size", "no_ask_size", "spot", "line")


def _decimal_or_none(owner, name, value):
    # A float price would make every later sum inexact without a sound, so it is refused at the door.
    if value is not None and not isinstance(value, Decimal):
        raise TypeError(f"{owner}.{name} must be a Decimal or None, got {type(value).__name__}")
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError(f"{owner}.{name} is not a finite number: {value}")


def _whole(owner, name, value, allow_none=False):
    if value is None and allow_none:
        return
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{owner}.{name} must be a whole number, got {value!r}")


@dataclass(frozen=True)
class Tick:
    """One market, one second."""
    ts_ms: int                    # wall clock, UTC ms
    left_s: float                 # seconds until the window closes
    ticker: str
    yes_bid: Decimal | None       # dollars, exact; None = no quote on that side
    yes_ask: Decimal | None
    no_bid: Decimal | None
    no_ask: Decimal | None
    yes_bid_size: Decimal | None  # contracts at the top level
    yes_ask_size: Decimal | None
    no_bid_size: Decimal | None
    no_ask_size: Decimal | None
    quote_age_ms: int | None      # now - time the quote was received
    spot: Decimal | None          # BTC-USD
    spot_age_ms: int | None
    line: Decimal | None          # floor_strike

    def __post_init__(self):
        _whole("Tick", "ts_ms", self.ts_ms)
        _whole("Tick", "quote_age_ms", self.quote_age_ms, allow_none=True)
        _whole("Tick", "spot_age_ms", self.spot_age_ms, allow_none=True)
        if not isinstance(self.ticker, str) or not self.ticker:
            raise ValueError("Tick.ticker must be a non-empty string")
        for name in _TICK_DECIMALS:
            _decimal_or_none("Tick", name, getattr(self, name))


@dataclass(frozen=True)
class Leg:
    ticker: str
    role: str                     # "m15" | "strike" | "bracket_low" | "bracket_mid" | "bracket_high"
    line: Decimal | None
    cap: Decimal | None

    def __post_init__(self):
        if self.role not in ROLES:
            raise ValueError(f"Leg.role {self.role!r} is not one of {', '.join(ROLES)}")
        _decimal_or_none("Leg", "line", self.line)
        _decimal_or_none("Leg", "cap", self.cap)


@dataclass(frozen=True)
class Window:
    id: str                       # "<family>:<close time as YYYYMMDDTHHMMZ>"
    family: str                   # "m15" | "hourly"
    opens_ms: int
    closes_ms: int
    legs: tuple[Leg, ...]
    n: int | None                 # 1..100 once admitted

    def __post_init__(self):
        if self.family not in FAMILIES:
            raise ValueError(f"Window.family {self.family!r} is not m15 or hourly")
        _whole("Window", "opens_ms", self.opens_ms)
        _whole("Window", "closes_ms", self.closes_ms)
        _whole("Window", "n", self.n, allow_none=True)
        if self.closes_ms <= self.opens_ms:
            raise ValueError(f"window {self.id} closes before it opens")
        if not isinstance(self.legs, tuple):
            raise TypeError("Window.legs must be a tuple")

    @property
    def length_ms(self) -> int:
        return self.closes_ms - self.opens_ms


class PathSource(Protocol):
    def tick(self, ticker: str) -> Tick | None: ...   # the newest tick for a ticker, or None


@dataclass(frozen=True)
class Position:
    """Contracts held on one leg, bought at `entry` dollars each."""
    side: str
    contracts: int
    entry: Decimal
    filled_ms: int


@dataclass(frozen=True)
class Order:
    """A decided order: a taker buy that fills on the next tick, or a resting sell."""
    why: str                      # entry | rebuy | take_profit | ladder
    action: str                   # buy | sell
    side: str
    contracts: int
    price: Decimal
    decision: str                 # the id of the decision event that placed it
    placed_ms: int
    rested: bool = False          # a sell offer that met a tick without filling; it now fills at its own price


@dataclass(frozen=True)
class LegState:
    ticker: str
    last_ms: int | None = None    # newest tick already seen; an older or equal one is ignored
    entry: str = "waiting"        # waiting | taken | skipped
    side: str | None = None
    contracts: int = 0
    first_price: Decimal | None = None   # the first entry's fill price, the bar every rebuy must meet
    pending: Order | None = None
    position: Position | None = None
    offer: Order | None = None
    ladder_ms: int | None = None  # when the stop ladder started for the position held
    sold_on_target: bool = False  # flat after a take-profit fill, so a rebuy may follow
    rebuys: int = 0
    done: bool = False


@dataclass(frozen=True)
class StrategyState:
    strategy: str
    window: str
    legs: tuple[LegState, ...]
    decisions: int = 0            # decision events emitted so far; numbers the next decision id
    finished: bool = False


@dataclass(frozen=True)
class M15Call:
    """A strategy's own 15-minute entry decision inside an hour. `slot` 0..3 is the quarter: 0 closes at :15."""
    slot: int
    window_id: str
    call: str                     # the side it bought: yes | no
    decided_ms: int               # ts_ms of the decision event

    def __post_init__(self):
        _whole("M15Call", "slot", self.slot)
        _whole("M15Call", "decided_ms", self.decided_ms)
        if not 0 <= self.slot <= 3:
            raise ValueError(f"M15Call.slot {self.slot} is not a quarter of the hour, 0 to 3")
        if not isinstance(self.window_id, str) or not self.window_id:
            raise ValueError("M15Call.window_id must be a non-empty string")
        if self.call not in RESULTS:
            raise ValueError(f"M15Call.call {self.call!r} is not yes or no")


@dataclass(frozen=True)
class Known:
    """What a trader knows at the decision moment. The runner rebuilds it from events stamped at or before the tick.

    `family`: the family of the window this is for. Each family keeps its own sizing ladder, so a Known for one
    family handed to the other's window is refused.
    `last_result`: the newest settled result ("yes"/"no") of this window's family, None when none is known.
    `results`: per strategy id, its scored window nets in this window's family in centicents, oldest first, from
    windows settled at or before the tick. Skipped and voided windows are not in it.
    `m15_calls`: per strategy id, its own 15-minute calls inside this hour decided at or before the tick (hourly
    windows only). A quarter with no decision has no call."""
    rate: Decimal
    last_result: str | None
    family: str
    results: Mapping[str, tuple[int, ...]] = field(default_factory=dict)
    m15_calls: Mapping[str, tuple[M15Call, ...]] = field(default_factory=dict)

    def __post_init__(self):
        _decimal_or_none("Known", "rate", self.rate)
        if self.rate is None:
            raise ValueError("Known.rate is the frozen fee rate and cannot be None")
        if self.last_result is not None and self.last_result not in RESULTS:
            raise ValueError(f"Known.last_result {self.last_result!r} is not yes, no or None")
        if self.family not in FAMILIES:
            raise ValueError(f"Known.family {self.family!r} is not m15 or hourly")
        if self.family == "m15" and any(self.m15_calls.values()):
            raise ValueError("15-minute calls are only known on an hourly window")
        for strategy, calls in self.m15_calls.items():
            if not isinstance(calls, tuple) or not all(isinstance(call, M15Call) for call in calls):
                raise TypeError(f"Known.m15_calls[{strategy!r}] must be a tuple of M15Call")
            slots = [call.slot for call in calls]
            if len(set(slots)) != len(slots):
                raise ValueError(f"Known.m15_calls[{strategy!r}] names one quarter twice: {sorted(slots)}")
