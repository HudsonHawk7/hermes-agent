"""The Cup's decision engine: a deterministic state machine. No clock, no randomness, no I/O.

Everything comes in through arguments (the rule, the strategy's state, the window, the tick, what is known), so a
replay of the same ticks gives the same events. Events are plain dicts in the CUP-BUILD shapes, without `id` and
`epoch` (the store adds those). A fill names its decision by the deterministic id `decision_id` builds.

Call order per window: `start` once per taking-part rule, `advance` once per second with that second's ticks,
`finish` once at the close. `step` is one rule on one leg on one tick; `advance` runs every rule in the per-tick
hashed debit order so they share each tick's book.
"""
from __future__ import annotations

import hashlib
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal, Inexact, localcontext

from . import fills
from ..fees import CENTICENTS_PER_DOLLAR
from .money import LOWEST_PRICE, fee_cc, price_cc, price_text, round_up_to_tick
from .rules import FOLLOW_SIDE, dec, validate
from .types import RESULTS, Known, Leg, LegState, Order, Position, StrategyState, Tick, Window
from .windows import M15_MS, eligible, hourly_kind, missing_roles, takes_part, window_id

ENGINE_VERSION = "cup-engine-1"
ONE = Decimal(1)
HUNDRED = Decimal(100)
PAYOUT_CC = CENTICENTS_PER_DOLLAR  # a winning contract pays one dollar
VIEWS = ("taker", "maker", "gross")
# A pressed bet is carried exactly. Each win adds at most two decimal places, so this holds hundreds of windows;
# past it the arithmetic raises rather than round.
EXACT_DIGITS = 1000
SIZED_BY_RESULTS = ("after_loss", "grow", "double_press")


def decision_id(window_id: str, strategy_id: str, n: int) -> str:
    """The store's id for a strategy's n-th decision event on a window (n counts from 0)."""
    return f"{window_id}|{strategy_id}|decision|{n}"


def _bet(rule, results) -> tuple[Decimal, bool]:
    """The exact bet for the next entry and whether it sits at the rule's cap."""
    sizing = rule["sizing"]
    base = size = sizing["contracts"]
    for result in results:
        if not isinstance(result, int) or isinstance(result, bool):
            raise TypeError(f"a scored result is whole centicents, got {result!r}")
    if "after_loss" in sizing:
        plan = sizing["after_loss"]
        for result in results:
            if result < 0:
                size = min(size * plan["mult"], plan["cap"])
            elif result > 0:
                size = base
        return Decimal(size), size == plan["cap"]
    if "grow" in sizing:
        plan = sizing["grow"]
        streak = 0
        for result in results:
            if result > 0:
                streak += 1
                if streak == plan["after_wins"]:
                    size = min(size + plan["add"], plan["ceiling"])
                    streak = 0
            elif result < 0:
                size, streak = base, 0
            else:
                streak = 0
        return Decimal(size), False
    if "double_press" in sizing:
        return _double_press(sizing["contracts"], sizing["double_press"], results)
    return Decimal(size), False


def _double_press(contracts, plan, results):
    cap = Decimal(plan["cap"])
    with localcontext() as context:
        context.prec = EXACT_DIGITS
        context.traps[Inexact] = True
        press = ONE + Decimal(plan["win_pct"]) / HUNDRED
        base = bet = Decimal(contracts)
        try:
            for result in results:
                if result < 0:
                    bet = min(bet * plan["mult"], cap)
                elif result > 0 and plan["press"] == "bet":
                    bet = min(bet * press, cap)
                elif result > 0:
                    base = min(base * press, cap)
                    bet = base
        except Inexact:
            raise ValueError(f"a pressed bet no longer fits in {EXACT_DIGITS} digits after {len(results)} "
                             "results, so it cannot be carried exactly") from None
    return bet, bet == cap


def _whole_contracts(bet):
    return max(1, int(bet.to_integral_value(rounding=ROUND_HALF_UP)))


def _exact_text(bet):
    text = format(bet, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def ladder(rule: dict, results) -> tuple[int, bool]:
    """(contracts for the next entry, whether the bet sits at the rule's cap), from the strategy's scored window
    nets in this window's family (centicents, oldest first).

    A net above 0 is a win and below 0 a loss. A net of exactly 0 is neither: the after-loss size and a pressed bet
    stay where they are, and a grow streak starts over. A pressed bet is carried exactly and rounded half up to
    whole contracts only here, at the order, and never below 1. Only after_loss and double_press have a cap."""
    bet, at_cap = _bet(rule, results)
    return _whole_contracts(bet), at_cap


def contracts_for(rule: dict, results) -> int:
    """Contracts for the next entry; see `ladder`."""
    return ladder(rule, results)[0]


def _exit(rule, kind):
    for item in rule.get("exits", []):
        if item["kind"] == kind:
            return item
    return None


def _entry_for(rule, window):
    """The entry this window uses: `hourly_entry` on an hourly window when the rule has one, else `entry`."""
    if window.family == "hourly" and "hourly_entry" in rule:
        return rule["hourly_entry"]
    return rule["entry"]


def _entry_side_rule(rule, window):
    entry = _entry_for(rule, window)
    if window.family == "m15" and hourly_kind(rule) == "brackets_around_spot":
        return entry.get("m15_side", "lead")
    return entry["side"]


def _skip_event(ts_ms, window_id, strategy, ticker, reason, why):
    return {"kind": "skip", "ts_ms": ts_ms, "window": window_id, "strategy": strategy, "ticker": ticker,
            "reason": reason, "why": why}


class _Turn:
    """One rule, one leg, one tick: collects the events and numbers the decisions."""

    def __init__(self, rule, state, window, leg, tick, shared, known, since_last_ms):
        self.rule, self.window, self.leg, self.tick = rule, window, leg, tick
        self.shared, self.known = shared, known
        self.since_last_ms = since_last_ms   # ms since this leg's previous accepted tick, None on the first
        self.strategy = rule["id"]
        self.decisions = state.decisions
        self.left_ms = window.closes_ms - tick.ts_ms
        self.events = []

    def line(self):
        lines = {value for value in (self.tick.line, self.leg.line) if value is not None}
        if len(lines) > 1:
            raise ValueError(f"{self.leg.ticker} carries two lines, {sorted(lines)}; a market's line never moves")
        return lines.pop() if lines else None

    def decide(self, action, side, contracts, price, why, state):
        did = decision_id(self.window.id, self.strategy, self.decisions)
        self.decisions += 1
        self.events.append({
            "kind": "decision", "ts_ms": self.tick.ts_ms, "window": self.window.id, "strategy": self.strategy,
            "ticker": self.leg.ticker, "action": action, "side": side, "contracts": contracts,
            "price": price_text(price), "why": why, "tick_ts_ms": self.tick.ts_ms,
            "state": dict(state, left_ms=self.left_ms)})
        return did

    def fill(self, order, price):
        event = {
            "kind": "fill", "ts_ms": self.tick.ts_ms, "window": self.window.id, "strategy": self.strategy,
            "ticker": self.leg.ticker, "action": order.action, "side": order.side, "contracts": order.contracts,
            "price": price_text(price), "fee_cc": fee_cc(order.contracts, price, self.known.rate),
            "why": order.why, "tick_ts_ms": self.tick.ts_ms, "decision": order.decision}
        if order.action == "sell":
            # A rested sell filled as a maker; one taken on its first tick paid the taker fee.
            event["rested"] = order.rested
        self.events.append(event)

    def skip(self, reason, why):
        self.events.append(_skip_event(self.tick.ts_ms, self.window.id, self.strategy, self.leg.ticker, reason, why))


# ---- entry ----

def _spot_problem(turn):
    tick = turn.tick
    if tick.spot is None:
        return "no spot"
    if tick.spot_age_ms is None or tick.spot_age_ms > fills.STALE_MS:
        return "stale spot"
    if turn.line() is None:
        return "no line"
    return None


def _filter_problem(turn, item, side, price):
    if item["f"] == "gap_usd":
        problem = _spot_problem(turn)
        if problem:
            return problem
        gap = turn.tick.spot - turn.line() if side == "yes" else turn.line() - turn.tick.spot
        if item.get("min") is not None and gap < dec(item["min"]):
            return "gap too small"
        if item.get("max") is not None and gap > dec(item["max"]):
            return "gap too big"
        return None
    if item["f"] == "ask_c":
        cents = price * HUNDRED
        if item.get("min") is not None and cents < dec(item["min"]):
            return "price under gate"
        if item.get("max") is not None and cents > dec(item["max"]):
            return "price over gate"
        return None
    last = turn.known.last_result
    if last is None:
        return "no last result"
    return None if last == side else "not a repeat"


def _follow(turn, follow):
    """(side, window ids of the calls it used), or (None, skip reason), from the strategy's own quarter calls."""
    calls = turn.known.m15_calls.get(turn.strategy)
    if calls is None:
        raise ValueError(f"strategy {turn.strategy} follows its 15-minute calls, and none were given")
    by_slot = {call.slot: call for call in calls}
    if follow["use"] == "first":
        call = by_slot.get(0)   # never a later quarter's call in its place
        return (call.call, [call.window_id]) if call else (None, "no call")
    votes = [by_slot[slot] for slot in range(follow["of_first"]) if slot in by_slot]
    if len(votes) < follow["min_calls"]:
        return None, "too few calls"
    yes = sum(vote.call == "yes" for vote in votes)
    if 2 * yes == len(votes):
        return None, "calls split"
    return ("yes" if 2 * yes > len(votes) else "no"), [vote.window_id for vote in votes]


def _choose(turn, entry, side_rule):
    """(side, ask, calls used) for a buy now, or (None, skip reason, None). Checks run in score.py's order."""
    tick = turn.tick
    used = None
    if side_rule == FOLLOW_SIDE:
        side, found = _follow(turn, entry[FOLLOW_SIDE])
        if side is None:
            return None, found, None
        used = found
    elif side_rule in ("lead", "trail"):
        if tick.yes_ask is None or tick.no_ask is None:
            return None, "empty book", None
        if side_rule == "lead":
            side = "yes" if tick.yes_ask > tick.no_ask else "no"
        else:
            side = "yes" if tick.yes_ask < tick.no_ask else "no"
    elif side_rule == "above":
        problem = _spot_problem(turn)
        if problem:
            return None, problem, None
        side = "yes" if tick.spot > turn.line() else "no"
    elif side_rule == "flip":
        digest = hashlib.sha256((turn.rule["entry"]["salt"] + turn.leg.ticker).encode("utf-8")).hexdigest()
        side = "yes" if int(digest[:8], 16) % 2 == 0 else "no"
    elif side_rule in ("yes", "no"):
        side = side_rule
    else:
        raise ValueError(f"side rule {side_rule!r} is not known")
    if fills.empty_book(tick, side):
        return None, "empty book", None
    price = fills.ask_of(tick, side)
    for item in entry.get("when", []):
        problem = _filter_problem(turn, item, side, price)
        if problem:
            # The followed hour's price gate is its check that the market agrees with the call it copies.
            return None, "ask out of range" if side_rule == FOLLOW_SIDE else problem, None
    return side, price, used


def _frac_ms(frac, window):
    value = dec(frac) * window.length_ms
    if value != value.to_integral_value():
        raise ValueError(f"fraction {frac} of window {window.id} is not a whole millisecond")
    return int(value)


def _entry_target_ms(at, window):
    if "open" in at:
        return window.length_ms
    if "left_s" in at:
        return at["left_s"] * 1000
    return _frac_ms(at["left_frac"], window)


def _entry_skip(turn, ls, reason):
    turn.skip(reason, "entry")
    return replace(ls, entry="skipped", done=True)


def _decide_entry(turn, ls, entry, side, price, used):
    rule, tick = turn.rule, turn.tick
    state = {"yes_ask": _text(tick.yes_ask), "no_ask": _text(tick.no_ask), "spot": _number(tick.spot),
             "line": _number(turn.line())}
    if any(item["f"] == "last_result" for item in entry.get("when", [])):
        state["last_result"] = turn.known.last_result
    if used is not None:
        state["m15_calls_used"] = used
    results = ()
    sizing = rule["sizing"]
    if any(name in sizing for name in SIZED_BY_RESULTS):
        if turn.strategy not in turn.known.results:
            raise ValueError(f"strategy {turn.strategy} sizes from its results, and none were given")
        results = turn.known.results[turn.strategy]
        state["results_used"] = len(results)
    bet, at_cap = _bet(rule, results)
    if "double_press" in sizing:
        state["at_cap"] = at_cap
        state["bet_exact"] = _exact_text(bet)
    contracts = _whole_contracts(bet)
    did = turn.decide("buy", side, contracts, price, "entry", state)
    return replace(ls, entry="taken", side=side, contracts=contracts,
                   pending=Order("entry", "buy", side, contracts, price, did, tick.ts_ms))


def _enter(turn, ls):
    entry = _entry_for(turn.rule, turn.window)
    at = entry["at"]
    side_rule = _entry_side_rule(turn.rule, turn.window)
    if "scan" in at:
        scan = at["scan"]
        from_ms = scan["from_left_s"] * 1000 if "from_left_s" in scan else _frac_ms(scan["from_left_frac"],
                                                                                   turn.window)
        if turn.left_ms > from_ms:
            return ls
        if turn.left_ms < scan["to_left_s"] * 1000:
            return _entry_skip(turn, ls, "no signal")
        if fills.is_stale(turn.tick):
            return ls
        side, found, used = _choose(turn, entry, side_rule)
        return _decide_entry(turn, ls, entry, side, found, used) if side else ls
    target_ms = _entry_target_ms(at, turn.window)
    if turn.left_ms > target_ms:
        return ls
    # The first tick at or past the mark is the mark; one that lands more than the quote limit late missed it.
    if target_ms - turn.left_ms > fills.STALE_MS or fills.is_stale(turn.tick):
        return _entry_skip(turn, ls, "stale")
    side, found, used = _choose(turn, entry, side_rule)
    if side is None:
        return _entry_skip(turn, ls, found)
    return _decide_entry(turn, ls, entry, side, found, used)


# ---- after a decision ----

def _place_take_profit(turn, ls):
    item = _exit(turn.rule, "take_profit")
    if item is None:
        return ls
    position = ls.position
    limit = round_up_to_tick(position.entry * (ONE + dec(item["pct"]) / HUNDRED))
    if limit >= ONE:
        turn.skip("limit at or above 1.00", "take_profit")
        return ls
    did = turn.decide("sell", position.side, position.contracts, limit, "take_profit",
                      {"entry": price_text(position.entry)})
    return replace(ls, offer=Order("take_profit", "sell", position.side, position.contracts, limit, did,
                                   turn.tick.ts_ms))


def _resolve_pending(turn, ls):
    order = ls.pending
    price, reason = fills.taker_buy(order.price, order.contracts, turn.tick, order.side, turn.shared,
                                    placed_ms=order.placed_ms)
    if reason:
        turn.skip(reason, order.why)
        if order.why == "entry":
            return replace(ls, pending=None, done=True)
        # A rebuy that did not fill leaves the leg flat after its take profit; the attempt still counts to the max.
        return replace(ls, pending=None, sold_on_target=True)
    turn.fill(order, price)
    first = price if order.why == "entry" else ls.first_price
    ls = replace(ls, pending=None, first_price=first, sold_on_target=False,
                 position=Position(order.side, order.contracts, price, turn.tick.ts_ms))
    return _place_take_profit(turn, ls)


def _ladder_due(turn, item):
    if "from_left_s" in item:
        return turn.left_ms <= item["from_left_s"] * 1000
    return turn.left_ms <= _frac_ms(item["from_left_frac"], turn.window)


def _ladder_price(item, entry, step):
    raw = entry * (dec(item["start_pct"]) - step * dec(item["step_pct"])) / HUNDRED
    if raw <= LOWEST_PRICE:
        return LOWEST_PRICE
    return round_up_to_tick(raw)


def _hold(turn, ls):
    """A held position: the standing offer meets this tick first. Only an offer that did not fill is then lowered
    on the ladder's schedule, or replaced by a ladder that starts now. A new or lowered offer meets the book from
    the next tick on, at that tick's bid if the bid already reaches it."""
    position, tick, offer = ls.position, turn.tick, ls.offer
    if offer is not None:
        price = fills.offer_fill(offer.price, offer.contracts, tick, offer.side, turn.shared,
                                 marketable=not offer.rested, since_last_ms=turn.since_last_ms)
        if price is not None:
            turn.fill(offer, price)
            flat = replace(ls, position=None, offer=None, ladder_ms=None)
            if offer.why == "take_profit":
                return replace(flat, sold_on_target=True)
            return replace(flat, done=True)
        if not offer.rested:
            ls = replace(ls, offer=replace(offer, rested=True))
    ladder = _exit(turn.rule, "stop_ladder")
    if ladder is None:
        return ls
    if ls.ladder_ms is not None:
        step = (tick.ts_ms - ls.ladder_ms) // (ladder["every_s"] * 1000)
        price = _ladder_price(ladder, position.entry, step)
        if price != ls.offer.price:
            did = turn.decide("sell", position.side, position.contracts, price, "ladder",
                              {"entry": price_text(position.entry), "step": step})
            ls = replace(ls, offer=Order("ladder", "sell", position.side, position.contracts, price, did,
                                         tick.ts_ms))
        return ls
    if not _ladder_due(turn, ladder) or fills.is_stale(tick):
        return ls
    bid = fills.bid_of(tick, position.side)
    if bid is None or bid * HUNDRED >= dec(ladder["bid_below_c"]):
        return ls
    price = _ladder_price(ladder, position.entry, 0)
    did = turn.decide("sell", position.side, position.contracts, price, "ladder",
                      {"entry": price_text(position.entry), "step": 0, "bid": price_text(bid)})
    # The ladder replaces any take-profit offer: one set of contracts is offered once.
    return replace(ls, ladder_ms=tick.ts_ms,
                   offer=Order("ladder", "sell", position.side, position.contracts, price, did, tick.ts_ms))


def _rebuy(turn, ls):
    item = _exit(turn.rule, "take_profit")
    plan = item.get("rebuy") if item else None
    if plan is None:
        return replace(ls, done=True)
    if ls.rebuys >= plan["max"]:
        return ls
    if turn.left_ms < _frac_ms(plan["stop_after_left_frac"], turn.window):
        return ls
    tick = turn.tick
    if fills.is_stale(tick) or fills.empty_book(tick, ls.side):
        return ls
    ask = fills.ask_of(tick, ls.side)
    if ask > ls.first_price:
        return ls
    did = turn.decide("buy", ls.side, ls.contracts, ask, "rebuy",
                      {"first_price": price_text(ls.first_price), "rebuy": ls.rebuys + 1})
    return replace(ls, rebuys=ls.rebuys + 1, sold_on_target=False,
                   pending=Order("rebuy", "buy", ls.side, ls.contracts, ask, did, tick.ts_ms))


def _text(price):
    return None if price is None else price_text(price)


def _number(value):
    return None if value is None else str(value)


# ---- public ----

def start(rule: dict, window: Window, ts_ms: int) -> tuple[StrategyState, list[dict]]:
    """A rule's state for a window it takes part in, with a `no bracket` / `no market` skip per missing leg."""
    problems = validate(rule)
    if problems:
        raise ValueError(f"rule {rule.get('id')!r} is not valid: {problems[0]}")
    if not takes_part(rule, window):
        raise ValueError(f"rule {rule['id']} does not trade {window.family} windows")
    legs = eligible(rule, window)
    tickers = [leg.ticker for leg in legs]
    if len(set(tickers)) != len(tickers):
        raise ValueError(f"window {window.id} lists one market twice")
    events = [_skip_event(ts_ms, window.id, rule["id"], None, "no bracket" if role.startswith("bracket")
                          else "no market", "entry") for role in missing_roles(rule, window)]
    return StrategyState(rule["id"], window.id, tuple(LegState(ticker) for ticker in tickers)), events


def _check_known(known, strategy, window, tick):
    """What is known must belong to this window's family and to no moment after this tick."""
    if known.family != window.family:
        raise ValueError(f"what is known is for {known.family} windows, and {window.id} is a {window.family} "
                         "window; each family keeps its own results")
    for call in known.m15_calls.get(strategy, ()):
        if call.decided_ms > tick.ts_ms:
            raise ValueError(f"{strategy}'s call on {call.window_id} was decided at {call.decided_ms}, after the "
                             f"tick at {tick.ts_ms}")
        quarter = window_id("m15", window.opens_ms + (call.slot + 1) * M15_MS)
        if call.window_id != quarter:
            raise ValueError(f"quarter {call.slot} of {window.id} is {quarter}, but {strategy}'s call names "
                             f"{call.window_id}")


def step(rule: dict, state: StrategyState, window: Window, leg: Leg, tick: Tick, shared: fills.SharedSize,
         known: Known) -> tuple[StrategyState, list[dict]]:
    """One rule on one leg on one tick. A tick no newer than the leg's last one, or outside the window, is ignored."""
    if state.finished:
        raise ValueError(f"strategy {state.strategy} has already finished window {state.window}")
    if state.strategy != rule["id"] or state.window != window.id:
        raise ValueError(f"state for {state.strategy} on {state.window} handed {rule['id']} on {window.id}")
    if tick.ticker != leg.ticker:
        raise ValueError(f"tick for {tick.ticker} handed to leg {leg.ticker}")
    _check_known(known, state.strategy, window, tick)
    indexes = [index for index, held in enumerate(state.legs) if held.ticker == leg.ticker]
    if len(indexes) != 1:
        raise ValueError(f"strategy {state.strategy} does not trade {leg.ticker} on {window.id}")
    index = indexes[0]
    ls = state.legs[index]
    left_ms = window.closes_ms - tick.ts_ms
    if (ls.last_ms is not None and tick.ts_ms <= ls.last_ms) or not 0 < left_ms <= window.length_ms:
        return state, []
    since_last_ms = None if ls.last_ms is None else tick.ts_ms - ls.last_ms
    turn = _Turn(rule, state, window, leg, tick, shared, known, since_last_ms)
    ls = replace(ls, last_ms=tick.ts_ms)
    if not ls.done:
        if ls.pending is not None:
            ls = _resolve_pending(turn, ls)
        elif ls.position is not None:
            ls = _hold(turn, ls)
        elif ls.sold_on_target:
            ls = _rebuy(turn, ls)
        elif ls.entry == "waiting":
            ls = _enter(turn, ls)
    legs = state.legs[:index] + (ls,) + state.legs[index + 1:]
    return replace(state, legs=legs, decisions=turn.decisions), turn.events


def advance(window: Window, rules, states, ticks, known: Known) -> tuple[dict[str, StrategyState], list[dict]]:
    """Every rule on every leg for one second. `ticks` maps ticker -> that second's Tick (a missing ticker had no
    tick). Each leg's tick is offered to the rules in `fills.debit_order`, all drawing on one shared book."""
    by_id = {}
    for rule in rules:
        if rule["id"] in by_id:
            raise ValueError(f"rule {rule['id']} is listed twice")
        by_id[rule["id"]] = rule
    if set(by_id) != set(states):
        raise ValueError("advance needs exactly one state per rule taking part in the window")
    traded = {sid: {leg.ticker for leg in eligible(rule, window)} for sid, rule in by_id.items()}
    states = dict(states)
    events = []
    for leg in window.legs:
        tick = ticks.get(leg.ticker)
        if tick is None:
            continue
        shared = fills.SharedSize()
        for sid in fills.debit_order(window.id, tick.ts_ms, by_id):
            if leg.ticker in traded[sid]:
                states[sid], more = step(by_id[sid], states[sid], window, leg, tick, shared, known)
                events.extend(more)
    return states, events


def finish(rule: dict, state: StrategyState, window: Window, ts_ms: int) -> tuple[StrategyState, list[dict]]:
    """Close the window for a rule: an entry that never came is a skip, a buy with no next tick is `stale`.
    Positions are held to settlement and resting offers simply expire."""
    if state.finished:
        raise ValueError(f"strategy {state.strategy} has already finished window {state.window}")
    scanning = "scan" in _entry_for(rule, window)["at"]
    events, legs = [], []
    for ls in state.legs:
        if ls.pending is not None:
            events.append(_skip_event(ts_ms, window.id, state.strategy, ls.ticker, "stale", ls.pending.why))
            ls = replace(ls, pending=None, done=ls.done or ls.pending.why == "entry")
        elif ls.entry == "waiting":
            events.append(_skip_event(ts_ms, window.id, state.strategy, ls.ticker,
                                      "no signal" if scanning else "no quote", "entry"))
            ls = replace(ls, entry="skipped", done=True)
        legs.append(ls)
    return replace(state, legs=tuple(legs), finished=True), events


def _replayed(ls, event):
    """One logged event of one leg applied to its state the way `step` changed it when the event was made."""
    kind, why = event["kind"], event["why"]
    seen = max(ls.last_ms or 0, event["ts_ms"])
    if kind == "decision":
        order = Order(why, event["action"], event["side"], event["contracts"], Decimal(event["price"]), event["id"],
                      event["tick_ts_ms"])
        if why == "entry":
            ls = replace(ls, entry="taken", side=order.side, contracts=order.contracts, pending=order)
        elif why == "rebuy":
            ls = replace(ls, rebuys=ls.rebuys + 1, sold_on_target=False, pending=order)
        elif why == "take_profit":
            ls = replace(ls, offer=order)
        elif why == "ladder":
            ls = replace(ls, offer=order, ladder_ms=event["tick_ts_ms"] if ls.ladder_ms is None else ls.ladder_ms)
        else:
            raise ValueError(f"decision {event['id']} has why {why!r}")
    elif kind == "fill" and event["action"] == "buy":
        price = Decimal(event["price"])
        ls = replace(ls, pending=None, first_price=price if why == "entry" else ls.first_price, sold_on_target=False,
                     position=Position(event["side"], event["contracts"], price, event["tick_ts_ms"]))
    elif kind == "fill":
        flat = replace(ls, position=None, offer=None, ladder_ms=None)
        ls = replace(flat, sold_on_target=True) if why == "take_profit" else replace(flat, done=True)
    elif why == "entry":
        if ls.pending is not None:
            ls = replace(ls, pending=None, done=True)
        else:
            ls = replace(ls, entry="skipped", done=True)
    elif why == "rebuy":
        ls = replace(ls, pending=None, sold_on_target=True)
    return replace(ls, last_ms=seen)


def restore(rule: dict, window: Window, logged, last_ms: int) -> tuple[StrategyState, list[dict]]:
    """A rule's state on a window that is still open, rebuilt from its own logged events (store dicts carrying
    `id`, in log order), plus any event a tick cut short still owed.

    `last_ms` is the newest tick the logging runner saw. Every leg resumes from there, so the first tick after a
    restart meets a hole: a pending buy skips `stale` and a resting offer does not fill on it, so nothing fills
    across a gap. The one event a tick can owe is the take profit a buy fill places on that same tick; when a
    runner died between the two lines it is placed here at the fill's tick time, the same event the dead runner
    would have written."""
    state, _skips = start(rule, window, window.opens_ms)
    legs = {ls.ticker: ls for ls in state.legs}
    decisions, last_seen = 0, {}
    for event in logged:
        if event.get("window") != window.id or event.get("strategy") != rule["id"]:
            continue
        kind = event["kind"]
        decisions += kind == "decision"
        ticker = event.get("ticker")
        if kind not in ("decision", "fill", "skip") or ticker is None:
            continue
        if ticker not in legs:
            raise ValueError(f"{rule['id']} logged {kind} {event['id']} on {ticker}, which it does not trade")
        legs[ticker] = _replayed(legs[ticker], event)
        last_seen[ticker] = event
    rebuilt = []
    for ls in state.legs:
        ls = legs[ls.ticker]
        ls = replace(ls, last_ms=max(last_ms, ls.last_ms or last_ms))
        if ls.offer is not None and ls.offer.placed_ms < ls.last_ms:
            ls = replace(ls, offer=replace(ls.offer, rested=True))
        rebuilt.append(ls)
    state = replace(state, legs=tuple(rebuilt), decisions=decisions)
    owed = []
    for index, ls in enumerate(state.legs):
        event = last_seen.get(ls.ticker)
        if event is None or event["kind"] != "fill" or event["action"] != "buy" or ls.offer is not None:
            continue
        leg = next(leg for leg in window.legs if leg.ticker == ls.ticker)
        at = event["tick_ts_ms"]
        bare = Tick(ts_ms=at, left_s=(window.closes_ms - at) / 1000, ticker=ls.ticker, yes_bid=None, yes_ask=None,
                    no_bid=None, no_ask=None, yes_bid_size=None, yes_ask_size=None, no_bid_size=None,
                    no_ask_size=None, quote_age_ms=None, spot=None, spot_age_ms=None, line=None)
        turn = _Turn(rule, state, window, leg, bare, fills.SharedSize(), None, None)
        placed = _place_take_profit(turn, ls)
        if turn.events:
            state = replace(state, legs=state.legs[:index] + (placed,) + state.legs[index + 1:],
                            decisions=turn.decisions)
            owed.extend(turn.events)
    return state, owed


def score_window(fills_seen, settles, *, view: str = "taker") -> int:
    """A strategy's result on a window in centicents: each buy costs price * contracts plus its fee, each sell
    brings price * contracts less its fee, and every contract still held on the side that settled true pays
    10000. `view`: taker (every fee), maker (a sell that rested pays no fee), gross (no fees).
    A held market with no settle cannot be scored and raises."""
    if view not in VIEWS:
        raise ValueError(f"view {view!r} is not one of {', '.join(VIEWS)}")
    results = {}
    for settle in settles:
        ticker, result = settle["ticker"], settle["result"]
        if result not in RESULTS:
            raise ValueError(f"{ticker} settled {result!r}, which is not yes or no")
        if results.setdefault(ticker, result) != result:
            raise ValueError(f"{ticker} has two different settles")
    held, total = {}, 0
    for fill in fills_seen:
        if fill.get("kind", "fill") != "fill":
            raise ValueError(f"score_window was handed a {fill.get('kind')} event as a fill")
        if isinstance(fill["price"], float):
            raise TypeError("a fill price is a Decimal string, never a float")
        cash = price_cc(Decimal(fill["price"])) * fill["contracts"]
        fee = fill["fee_cc"]
        if fill["action"] == "sell" and not isinstance(fill.get("rested"), bool):
            raise ValueError(f"a sell fill says whether it rested (true or false), got {fill.get('rested')!r}")
        if view == "gross" or (view == "maker" and fill["action"] == "sell" and fill["rested"]):
            fee = 0
        key = (fill["ticker"], fill["side"])
        if fill["action"] == "buy":
            total -= cash + fee
            held[key] = held.get(key, 0) + fill["contracts"]
        elif fill["action"] == "sell":
            total += cash - fee
            held[key] = held.get(key, 0) - fill["contracts"]
        else:
            raise ValueError(f"fill action {fill['action']!r} is not buy or sell")
    for (ticker, side), count in sorted(held.items()):
        if count < 0:
            raise ValueError(f"{ticker} sold {-count} more {side} contracts than it bought")
        if count and ticker not in results:
            raise ValueError(f"the window cannot be scored: {ticker} holds {count} {side} with no settle")
        if count and results[ticker] == side:
            total += PAYOUT_CC * count
    return total
