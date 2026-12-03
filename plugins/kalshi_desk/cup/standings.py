"""Cup standings: pure functions over the event log (plain dicts) and the frozen rules.

A strategy's net on a window is the sum over its fills (buy: ``-price_cc * contracts - fee_cc``,
sell: ``+price_cc * contracts - fee_cc``) plus 10000 cc for each contract still held on the side that
settled true. A window counts for a strategy when the window has a settle, is not voided for everyone
or for that strategy, and every ticker the strategy still holds has settled. A counted window the
strategy did not trade is a skip and scores 0.

Ranking is net per contract per eligible window: the mean, over every counted window the rule plays,
of the window's net divided by the contracts bought in it (0 for a skip). Dividing by contracts keeps
martingale sizing from looking good by luck; averaging over every eligible window keeps skipping from
looking good. A rule that never traded is listed after every rule that did, as "did not trade", with
no rank. ``ci90`` is a block bootstrap of the mean over UTC clock hours; under 8 hours there is no
range.

After ``target`` windows a table names a leader only when the best rule that qualifies (30 traded
windows, its own 99% range above 0) beats the best control in a paired 99% range above 0 over at least
8 shared clock hours, and its lead over the best control survives White's reality check: in every
resample of whole hours each rule's mean is recentred on its own observed mean (no rule better than the
null) and the best control's on the observed best, and the observed lead must exceed the 99% quantile
of the best recentred rule minus the best control. That is what keeps the luckiest of many rules from
being crowned.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Decimal, InvalidOperation
from fractions import Fraction
import math
import random

PAYOUT_CC = 10_000
HOUR_MS = 3_600_000
BOOTSTRAP_SEED = 20_261_203
BOOTSTRAP_RESAMPLES = 2000
ROW_LEVEL = 0.90
VERDICT_LEVEL = 0.99
MIN_HOURS = 8
LEADER_MIN_TRADES = 30
HOURLY_VERDICT_MIN_WINDOWS = 50
FOUR_LOSS_MIN_TRADES = 20
LOSSES_BEFORE_SKIP = 2
STAKE_HIGH = 40
TABLES = ("overall", "m15", "hourly")
FAMILIES = ("m15", "hourly")
RULE_FAMILIES = ("both", *FAMILIES)
NO_REASON = "no reason logged"
NO_RANGE = "too few hours for a range"
TRADED, DID_NOT_TRADE = "traded", "did not trade"
THIN_BOOK = "book too thin"
# The engine's entry gate on ``ask_c`` says under/over; the hourly entry's gate says out of range.
ASK_GATE_REASONS = frozenset({"ask out of range", "price under gate", "price over gate"})


class StandingsError(ValueError):
    """The events or rules cannot be scored without losing or double counting something."""


@dataclass
class _Window:
    id: str
    family: str
    opens_ms: int
    closes_ms: int
    settles: dict[str, str] = field(default_factory=dict)
    void_all: bool = False
    void_for: set[str] = field(default_factory=set)

    @property
    def hour(self) -> int:
        return self.opens_ms // HOUR_MS

    @property
    def counted(self) -> bool:
        return bool(self.settles) and not self.void_all

    def order(self) -> tuple[int, int, str]:
        return self.closes_ms, FAMILIES.index(self.family), self.id


@dataclass
class _Play:
    """One strategy on one window."""
    cash: int = 0
    bought: int = 0
    fees: int = 0
    maker_fees: int = 0
    fills: int = 0
    open: int = 0
    peak: int = 0
    held: dict[tuple[str, str], int] = field(default_factory=dict)
    skip_reasons: set[str] = field(default_factory=set)
    bets: dict[str, tuple[int, int]] = field(default_factory=dict)
    at_cap: set[str] = field(default_factory=set)
    skip_stake: int | None = None
    stale_ladder_bets: int = 0
    held_cost: dict[tuple[str, str], int] = field(default_factory=dict)
    moves: list[tuple[int, int, int]] = field(default_factory=list)

    def payoff(self, settles: Mapping[str, str]) -> int | None:
        """Settlement cc for what is still held; None while a held ticker has not settled."""
        total = 0
        for (ticker, side), contracts in self.held.items():
            if not contracts:
                continue
            result = settles.get(ticker)
            if result is None:
                return None
            if result == side:
                total += PAYOUT_CC * contracts
        return total


@dataclass(frozen=True)
class _Score:
    window: _Window
    net: int
    value: Fraction
    play: _Play
    traded: bool


def _fail(event: Mapping, key: str, value) -> StandingsError:
    return StandingsError(f"a {event.get('kind')} event ({event.get('id', 'no id')}) has {key} {value!r}")


def _text(event: Mapping, key: str, allowed: Sequence[str] | None = None) -> str:
    value = event.get(key)
    if not isinstance(value, str) or not value or (allowed is not None and value not in allowed):
        raise _fail(event, key, value)
    return value


def _int(event: Mapping, key: str, minimum: int | None = None) -> int:
    value = event.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or (minimum is not None and value < minimum):
        raise _fail(event, key, value)
    return value


def _price_cc(event: Mapping) -> int:
    value = event.get("price")
    if not isinstance(value, str):
        raise _fail(event, "price", value)
    try:
        cc = Decimal(value) * PAYOUT_CC
    except InvalidOperation:
        raise _fail(event, "price", value) from None
    if not cc.is_finite() or cc != cc.to_integral_value() or not 0 <= cc <= PAYOUT_CC:
        raise _fail(event, "price", value)
    return int(cc)


def _checked_rules(rules: Sequence[Mapping]) -> dict[str, Mapping]:
    by_id: dict[str, Mapping] = {}
    for rule in rules:
        rule_id = rule.get("id") if isinstance(rule, Mapping) else None
        if not isinstance(rule_id, str) or not rule_id or rule_id in by_id:
            raise StandingsError(f"every rule needs a unique string id; got {rule_id!r}")
        if rule.get("family") not in RULE_FAMILIES:
            raise StandingsError(f"rule {rule_id} has family {rule.get('family')!r}, not one of {RULE_FAMILIES}")
        by_id[rule_id] = rule
    return by_id


def _plays(rule: Mapping, window: _Window) -> bool:
    return rule["family"] in ("both", window.family)


def _collect(events: Iterable[Mapping], rules: Mapping[str, Mapping] | None
             ) -> tuple[dict[str, _Window], dict[tuple[str, str], _Play]]:
    """Windows and plays from *events*; an id seen before is the same event and counts once."""
    seen: set[str] = set()
    unique: list[Mapping] = []
    for event in events:
        if not isinstance(event, Mapping):
            raise StandingsError(f"an event is a dict, not {type(event).__name__}")
        event_id = event.get("id")
        if event_id is not None:
            if event_id in seen:
                continue
            seen.add(event_id)
        unique.append(event)

    windows: dict[str, _Window] = {}
    for event in unique:
        if event.get("kind") != "window_open":
            continue
        window = _Window(_text(event, "window"), _text(event, "family", FAMILIES),
                         _int(event, "opens_ms"), _int(event, "closes_ms"))
        prior = windows.setdefault(window.id, window)
        if (prior.family, prior.opens_ms, prior.closes_ms) != (window.family, window.opens_ms, window.closes_ms):
            raise StandingsError(f"window {window.id} was opened twice with different times")

    def strategy_of(event: Mapping) -> str:
        strategy = _text(event, "strategy")
        if rules is not None and strategy not in rules:
            raise StandingsError(f"strategy {strategy} in {event.get('window')} is not one of the cup's rules")
        return strategy

    plays: dict[tuple[str, str], _Play] = {}
    for event in unique:
        kind = event.get("kind")
        if kind not in ("settle", "void", "fill", "skip", "decision"):
            continue
        window = windows.get(event.get("window"))
        if window is None:
            raise StandingsError(f"a {kind} event names window {event.get('window')!r}, which never opened")
        if kind == "settle":
            ticker, result = _text(event, "ticker"), _text(event, "result", ("yes", "no"))
            prior = window.settles.setdefault(ticker, result)
            if prior != result:
                raise StandingsError(f"{ticker} in {window.id} settled both {prior} and {result}")
        elif kind == "void":
            if event.get("strategy") is None:
                window.void_all = True
            else:
                window.void_for.add(strategy_of(event))
        else:
            strategy = strategy_of(event)
            play = plays.setdefault((window.id, strategy), _Play())
            if kind == "skip":
                play.skip_reasons.add(_text(event, "reason"))
                if event.get("ladder_contracts") is not None:
                    stake = _int(event, "ladder_contracts", minimum=1)
                    play.skip_stake = max(play.skip_stake or 0, stake)
            elif kind == "decision":
                _note_decision(play, event)
            else:
                _apply_fill(play, event, window.id, strategy)
    if rules is not None:
        for (window_id, strategy), play in plays.items():
            window = windows[window_id]
            if play.fills and not _plays(rules[strategy], window):
                raise StandingsError(f"{strategy} traded {window_id}, a {window.family} window its rule does not play")
    return windows, plays


def _note_decision(play: _Play, event: Mapping) -> None:
    state = event.get("state", {})
    if not isinstance(state, Mapping):
        raise _fail(event, "state", state)
    at_cap = state.get("at_cap", False)
    if not isinstance(at_cap, bool):
        raise _fail(event, "state.at_cap", at_cap)
    if at_cap and _text(event, "action", ("buy", "sell")) == "buy":
        play.at_cap.add(_text(event, "id"))
    if event.get("unscored_own_windows") is not None and event.get("why") == "entry":
        play.stale_ladder_bets += _int(event, "unscored_own_windows", minimum=0) > 0


def _apply_fill(play: _Play, event: Mapping, window_id: str, strategy: str) -> None:
    ticker = _text(event, "ticker")
    action = _text(event, "action", ("buy", "sell"))
    side = _text(event, "side", ("yes", "no"))
    contracts = _int(event, "contracts", minimum=1)
    fee = _int(event, "fee_cc", minimum=0)
    price = _price_cc(event)
    at_ms = _int(event, "tick_ts_ms")
    key = (ticker, side)
    held = play.held.get(key, 0)
    if action == "buy":
        decision = _text(event, "decision")
        bet_contracts, bet_cc = play.bets.get(decision, (0, 0))
        play.bets[decision] = (bet_contracts + contracts, bet_cc + price * contracts + fee)
        play.cash -= price * contracts + fee
        play.bought += contracts
        play.held[key] = held + contracts
        play.held_cost[key] = play.held_cost.get(key, 0) + price * contracts + fee
        play.moves.append((at_ms, contracts, price * contracts + fee))
        play.open += contracts
        play.peak = max(play.peak, play.open)
    else:
        rested = event.get("rested")
        if not isinstance(rested, bool):
            raise _fail(event, "rested", rested)
        if contracts > held:
            raise StandingsError(f"{strategy} sells {contracts} {side} of {ticker} in {window_id} holding {held}")
        released = play.held_cost[key] * contracts // held
        play.held[key] = held - contracts
        play.held_cost[key] -= released
        play.moves.append((at_ms, -contracts, -released))
        play.cash += price * contracts - fee
        if rested:
            play.maker_fees += fee
        play.open -= contracts
    play.fees += fee
    play.fills += 1


def _score(rule_id: str, window: _Window, plays: Mapping[tuple[str, str], _Play]) -> _Score | None:
    if rule_id in window.void_for:
        return None
    play = plays.get((window.id, rule_id)) or _Play()
    if not play.fills:
        return _Score(window, 0, Fraction(0), play, traded=False)
    payoff = play.payoff(window.settles)
    if payoff is None:
        return None
    net = play.cash + payoff
    return _Score(window, net, Fraction(net, play.bought), play, traded=True)


def _quantile(ordered: Sequence[float], q: float) -> float:
    position = q * (len(ordered) - 1)
    below = math.floor(position)
    fraction = position - below
    low = ordered[below]
    if fraction == 0:
        return low
    high = ordered[below + 1]
    if low == high or math.isinf(high):
        return high
    return low + (high - low) * fraction


def block_bootstrap(blocks: Sequence[Sequence[float]], *, level: float, seed: int = BOOTSTRAP_SEED,
                    resamples: int = BOOTSTRAP_RESAMPLES, min_blocks: int = MIN_HOURS
                    ) -> tuple[float, float] | None:
    """Percentile interval at *level* of the mean, resampling whole blocks (one per UTC clock hour) with
    replacement from a fixed seed; None under *min_blocks* non-empty blocks, where a range would claim a
    certainty the data cannot give."""
    blocks = [block for block in blocks if block]
    if not blocks or len(blocks) < min_blocks:
        return None
    sums = [math.fsum(block) for block in blocks]
    counts = [len(block) for block in blocks]
    picks = range(len(blocks))
    rng = random.Random(seed)
    stats = []
    for _ in range(resamples):
        chosen = rng.choices(picks, k=len(blocks))
        stats.append(math.fsum(sums[i] for i in chosen) / sum(counts[i] for i in chosen))
    stats.sort()
    tail = (1 - level) / 2
    return _quantile(stats, tail), _quantile(stats, 1 - tail)


def _hour_blocks(scores: Iterable[_Score]) -> list[list[float]]:
    blocks: dict[int, list[float]] = {}
    for score in scores:
        blocks.setdefault(score.window.hour, []).append(float(score.value))
    return [blocks[hour] for hour in sorted(blocks)]


def _mean(scores: Sequence[_Score]) -> Fraction | None:
    return sum((score.value for score in scores), Fraction(0)) / len(scores) if scores else None


def _round_float(value: float) -> float:
    return float(Decimal(repr(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN))


def _save_share(rule: Mapping) -> Decimal | None:
    bank = rule.get("bank") or {}
    share = bank.get("save_share")
    if share is None:
        return None
    share = Decimal(str(share))
    if not 0 <= share <= 1:
        raise StandingsError(f"rule {rule['id']} saves {share} of a win, outside 0..1")
    return share


def _sentence(says: Callable[[Mapping], str] | Mapping[str, str], rule: Mapping) -> str:
    if not isinstance(says, Mapping):
        return says(rule)
    try:
        return says[rule["id"]]
    except KeyError:
        raise StandingsError(f"no sentence for rule {rule['id']}") from None


def _peak_hourly_exposure(traded: Sequence[_Score]) -> tuple[int, int]:
    """(contracts, cc) at stake at the worst moment an hourly position was open: the hourly stake plus every
    quarter-hour stake open at the same moment. A position is at stake from its buy until it is sold or its
    window closes; cc is what the contracts cost with fees."""
    marks = []
    for score in traded:
        hourly = score.window.family == "hourly"
        open_contracts = open_cc = 0
        for at_ms, contracts, cost in score.play.moves:
            marks.append((at_ms, contracts > 0, hourly, contracts, cost))
            open_contracts += contracts
            open_cc += cost
        marks.append((score.window.closes_ms, False, hourly, -open_contracts, -open_cc))
    marks.sort(key=lambda mark: (mark[0], mark[1]))   # at one moment, releases before new stakes
    hourly_open = total = total_cc = 0
    peak = (0, 0)
    for _at, _adds, hourly, contracts, cost in marks:
        total += contracts
        total_cc += cost
        if hourly:
            hourly_open += contracts
        if hourly_open > 0:
            peak = max(peak, (total, total_cc))
    return peak


def _ladder_columns(scores: Sequence[_Score], kept: Sequence[int], *, pooled: bool, target: int) -> dict:
    """What a doubling ladder risks, in the table's window order.

    A losing run counts traded windows with net < 0 and only a win ends it: a skip or a flat window
    does not move a ladder, so it neither adds to a run nor ends one. A skip "after losses" is one taken
    while its own family's ladder had lost ``LOSSES_BEFORE_SKIP`` or more in a row. A skip "while the stake
    was high" is a skipped window whose skip events name a ladder size (``ladder_contracts``) of
    ``STAKE_HIGH`` or more. A stale-ladder bet is an entry decided while the rule had windows of its own
    family closed but not yet scored (``unscored_own_windows`` above 0), so the size used old results.
    The peak hourly exposure is kept only in the overall table of a rule that plays both families.
    """
    traded = [score for score in scores if score.traded]
    peak_contracts, peak_cc = max((bet for score in traded for bet in score.play.bets.values()), default=(0, 0))
    run = longest = after_losses = at_cap_bets = at_cap_losses = 0
    family_runs = dict.fromkeys(FAMILIES, 0)
    running_net = running_kept = lowest_at_risk = 0
    hours_played = hours_won = 0
    hour_nets: dict[int, int] = {}
    for score, saved in zip(scores, kept, strict=True):
        family = score.window.family
        if score.traded:
            capped = len(score.play.at_cap & score.play.bets.keys())
            at_cap_bets += capped
            at_cap_losses += bool(capped and score.net < 0)
            if score.net < 0:
                run += 1
                family_runs[family] += 1
                longest = max(longest, run)
            elif score.net > 0:
                run = family_runs[family] = 0
            if family == "hourly":
                hours_played += 1
                hours_won += score.net > 0
            hour_nets[score.window.hour] = hour_nets.get(score.window.hour, 0) + score.net
        elif family_runs[family] >= LOSSES_BEFORE_SKIP:
            after_losses += 1
        running_net += score.net
        running_kept += saved
        lowest_at_risk = min(lowest_at_risk, running_net - running_kept)
    losses = sum(1 for score in traded if score.net < 0)
    chance = None
    if len(traded) >= FOUR_LOSS_MIN_TRADES:
        q = losses / len(traded)
        chance = round(1 - math.exp(-target * (1 - q) * q ** 4), 4)
    skipped = [score.play.skip_reasons for score in scores if not score.traded]
    exposure = _peak_hourly_exposure(traded) if pooled else (None, None)
    return {
        "peak_stake": peak_contracts,
        "peak_stake_cc": peak_cc,
        "longest_losing_run": longest,
        "at_cap_bets": at_cap_bets,
        "at_cap_losses": at_cap_losses,
        "four_loss_run_chance": chance,
        "skips_thin_book": sum(1 for reasons in skipped if THIN_BOOK in reasons),
        "skips_ask_out_of_range": sum(1 for reasons in skipped if reasons & ASK_GATE_REASONS),
        "skips_after_losses": after_losses,
        "skips_while_stake_high": sum(1 for score in scores if not score.traded
                                      and (score.play.skip_stake or 0) >= STAKE_HIGH),
        "stale_ladder_bets": sum(score.play.stale_ladder_bets for score in scores),
        "peak_hourly_exposure": exposure[0],
        "peak_hourly_exposure_cc": exposure[1],
        "lowest_at_risk_cc": lowest_at_risk,
        "hours_played": hours_played,
        "hours_won": hours_won,
        "pooled_hours": len(hour_nets) if pooled else None,
        "pooled_hours_won": sum(1 for net in hour_nets.values() if net > 0) if pooled else None,
        "pooled_net_cc": sum(hour_nets.values()) if pooled else None,
    }


def _row(rule: Mapping, scores: Sequence[_Score], *, pooled: bool, says, target: int, seed: int,
         resamples: int) -> dict:
    traded = [score for score in scores if score.traded]
    reasons: dict[str, int] = {}
    for score in scores:
        if score.traded:
            continue
        for reason in sorted(score.play.skip_reasons) or [NO_REASON]:
            reasons[reason] = reasons.get(reason, 0) + 1
    net = sum(score.net for score in scores)
    share = _save_share(rule)
    kept = [int((Decimal(score.net) * share).to_integral_value(rounding=ROUND_FLOOR))
            if share is not None and score.traded and score.net > 0 else 0 for score in scores]
    saved = sum(kept)
    mean = _mean(scores)
    interval = block_bootstrap(_hour_blocks(scores), level=ROW_LEVEL, seed=seed, resamples=resamples)
    cumulative = peak = worst = 0
    for score in scores:
        cumulative += score.net
        peak = max(peak, cumulative)
        worst = min(worst, cumulative - peak)
    ladder = _ladder_columns(scores, kept, pooled=pooled, target=target)
    return {
        "rank": None,
        "status": TRADED if traded else DID_NOT_TRADE,
        "id": rule["id"],
        "owner": rule.get("owner"),
        "says": _sentence(says, rule),
        "family": rule["family"],
        "control": bool(rule.get("control", False)),
        "windows": len(scores),
        "trades": len(traded),
        "wins": sum(1 for score in traded if score.net > 0),
        "losses": sum(1 for score in traded if score.net < 0),
        "skips": len(scores) - len(traded),
        "skip_reasons": dict(sorted(reasons.items())),
        "net_cc": net,
        "net_per_contract_cc": None if mean is None else float(round(mean, 2)),
        "fees_cc": sum(score.play.fees for score in traded),
        "maker_view_net_cc": net + sum(score.play.maker_fees for score in traded),
        "saved_cc": saved,
        "at_risk_cc": net - saved,
        "ci90": None if interval is None else [_round_float(interval[0]), _round_float(interval[1])],
        "ci90_note": NO_RANGE if interval is None else None,
        "max_stake": max((score.play.peak for score in traded), default=0),
        "worst_run_cc": worst,
        "net_without_worst_run_cc": net - worst,
        **ladder,
    }


@dataclass(frozen=True)
class _Ranked:
    row: dict
    scores: list[_Score]
    mean: Fraction | None


def _table(name: str, rules: Mapping[str, Mapping], windows: Mapping[str, _Window],
           plays: Mapping[tuple[str, str], _Play], says, target: int, seed: int, resamples: int
           ) -> tuple[list[_Ranked], list[_Window]]:
    family = None if name == "overall" else name
    table_windows = sorted((window for window in windows.values()
                            if window.counted and family in (None, window.family)), key=_Window.order)
    traders, idle = [], []
    for rule_id, rule in rules.items():
        if family is not None and rule["family"] not in ("both", family):
            continue
        scores = [score for window in table_windows
                  if _plays(rule, window) and (score := _score(rule_id, window, plays)) is not None]
        row = _row(rule, scores, pooled=name == "overall" and rule["family"] == "both", says=says,
                   target=target, seed=seed, resamples=resamples)
        entry = _Ranked(row, scores, _mean(scores))
        if row["trades"]:
            traders.append(((-(entry.mean or 0), row["losses"], rule_id), entry))
        else:
            idle.append(((rule_id,), entry))
    traders.sort(key=lambda pair: pair[0])
    idle.sort(key=lambda pair: pair[0])
    for rank, (_, entry) in enumerate(traders, start=1):
        entry.row["rank"] = rank
    return [entry for _, entry in (*traders, *idle)], table_windows


def _hour_sums(scores: Iterable[_Score]) -> dict[int, tuple[float, int]]:
    sums: dict[int, tuple[float, int]] = {}
    for score in scores:
        total, count = sums.get(score.window.hour, (0.0, 0))
        sums[score.window.hour] = (total + float(score.value), count + 1)
    return sums


def _mean_over(sums: Mapping[int, tuple[float, int]], hours: Iterable[int]) -> float | None:
    total, count = 0.0, 0
    for hour in hours:
        entry = sums.get(hour)
        if entry is not None:
            total += entry[0]
            count += entry[1]
    return total / count if count else None


def _observed(sums: Mapping[int, tuple[float, int]]) -> float:
    return math.fsum(total for total, _ in sums.values()) / sum(count for _, count in sums.values())


def _reality_check(rules: Sequence[Sequence[_Score]], controls: Sequence[Sequence[_Score]], *,
                   seed: int, resamples: int) -> float:
    """The 99% quantile, over resamples of whole hours shared by every rule, of the best rule's mean
    recentred on its own observed mean minus the best control's mean recentred on the observed best
    control (White's reality check). Under the null that no rule beats the best control, the observed
    lead of the best rule exceeds it 1% of the time. A resample in which no rule or no control has a
    window counts against a leader."""
    rule_sums = [_hour_sums(scores) for scores in rules]
    control_sums = [_hour_sums(scores) for scores in controls]
    observed = [_observed(sums) for sums in rule_sums]
    best_control = max(_observed(sums) for sums in control_sums)
    hours = sorted({hour for sums in (*rule_sums, *control_sums) for hour in sums})
    rng = random.Random(seed)
    stats = []
    for _ in range(resamples):
        chosen = rng.choices(hours, k=len(hours))
        rule_gaps = [mean - centre for sums, centre in zip(rule_sums, observed, strict=True)
                     if (mean := _mean_over(sums, chosen)) is not None]
        control_means = [mean for sums in control_sums if (mean := _mean_over(sums, chosen)) is not None]
        if not rule_gaps or not control_means:
            stats.append(math.inf)
            continue
        stats.append(max(rule_gaps) - (max(control_means) - best_control))
    stats.sort()
    return _quantile(stats, VERDICT_LEVEL)


def _cents(cc: float) -> str:
    return f"{cc / 100:.2f}"


def _count(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _no_winner(text: str) -> dict:
    return {"state": "no_winner", "leader": None, "text": text}


def _verdict(name: str, ranked: Sequence[_Ranked], table_windows: Sequence[_Window], counted: int,
             target: int, seed: int, resamples: int) -> dict:
    short = name == "hourly" and len(table_windows) < HOURLY_VERDICT_MIN_WINDOWS
    if counted < target:
        text = f"No winner yet: {counted} of {target} windows"
        if short:
            text += (f"; the hourly table has {_count(len(table_windows), 'window')} and needs "
                     f"{HOURLY_VERDICT_MIN_WINDOWS} for a verdict")
        return {"state": "running", "text": text, "leader": None}
    hours = len({window.hour for window in table_windows})
    if hours < MIN_HOURS:
        return _no_winner(f"No winner yet: the {name} table's counted windows fall in {_count(hours, 'clock hour')}; "
                          f"a verdict needs {MIN_HOURS}")
    if short:
        return _no_winner(f"No verdict: the hourly table has {_count(len(table_windows), 'window')} and needs "
                          f"{HOURLY_VERDICT_MIN_WINDOWS}")
    contenders = [entry for entry in ranked if not entry.row["control"] and entry.row["trades"]]
    controls = [entry for entry in ranked if entry.row["control"] and entry.row["windows"]]
    if not contenders or not controls:
        return _no_winner("No verdict: the table needs a rule that traded and a control with counted windows")
    top = next((entry for entry in contenders if entry.row["trades"] >= LEADER_MIN_TRADES
                and (own := block_bootstrap(_hour_blocks(entry.scores), level=VERDICT_LEVEL, seed=seed,
                                            resamples=resamples)) is not None and own[0] > 0), None)
    if top is None:
        return _no_winner(f"No winner: no rule has shown a profit after fees yet (a leader needs "
                          f"{LEADER_MIN_TRADES} traded windows and its own 99% range above 0)")
    best = max(controls, key=lambda entry: (entry.mean, entry.row["id"]))
    control_values = {score.window.id: score.value for score in best.scores}
    paired: dict[int, list[float]] = {}
    for score in top.scores:
        if score.window.id in control_values:
            paired.setdefault(score.window.hour, []).append(float(score.value - control_values[score.window.id]))
    interval = block_bootstrap(list(paired.values()), level=VERDICT_LEVEL, seed=seed, resamples=resamples)
    if interval is None:
        return _no_winner(f"No winner yet: {top.row['id']} and the best control, {best.row['id']}, share windows "
                          f"in only {_count(len(paired), 'clock hour')}; a verdict needs {MIN_HOURS}")
    low, high = interval
    threshold = _reality_check([entry.scores for entry in contenders], [entry.scores for entry in controls],
                               seed=seed, resamples=resamples)
    lead = float((top.mean or 0) - (best.mean or 0))
    if low > 0 and lead > threshold:
        gaps = [gap for block in paired.values() for gap in block]
        return {"state": "leader", "leader": top.row["id"],
                "text": f"{top.row['id']} leads: it beat the best control, {best.row['id']}, by "
                        f"{_cents(math.fsum(gaps) / len(gaps))} cents per contract per window "
                        f"(99% range {_cents(low)} to {_cents(high)})"}
    return _no_winner(f"No winner: the top rule, {top.row['id']}, is not distinguishable from the controls "
                      f"(against {best.row['id']}: 99% range {_cents(low)} to {_cents(high)} cents per contract "
                      f"per window)")


def _void_rates(windows: Mapping[str, _Window]) -> list[dict]:
    hours: dict[int, list[int]] = {}
    for window in windows.values():
        entry = hours.setdefault(window.hour, [0, 0])
        entry[0] += 1
        entry[1] += window.void_all
    return [{"hour": datetime.fromtimestamp(hour * 3600, tz=UTC).strftime("%Y-%m-%dT%HZ"),
             "windows": opened, "voided": voided, "rate": round(voided / opened, 4)}
            for hour, (opened, voided) in sorted(hours.items())]


def void_rate_by_hour(events: Iterable[Mapping]) -> list[dict]:
    """Per UTC clock hour (by window open): windows opened, windows voided for everyone, and the rate."""
    return _void_rates(_collect(events, None)[0])


def standings(events: Iterable[Mapping], rules: Sequence[Mapping], *,
              says: Callable[[Mapping], str] | Mapping[str, str], target: int,
              seed: int = BOOTSTRAP_SEED, resamples: int = BOOTSTRAP_RESAMPLES) -> dict:
    """The three tables (``overall``, ``m15``, ``hourly``), a verdict per table (``verdict`` is the
    overall one), the count of counted windows and the void rate by hour. *says* renders a rule as its
    sentence: a function of the rule, or a mapping from rule id."""
    by_id = _checked_rules(rules)
    windows, plays = _collect(events, by_id)
    counted = sum(1 for window in windows.values() if window.counted)
    tables, verdicts, sizes = {}, {}, {}
    for name in TABLES:
        ranked, table_windows = _table(name, by_id, windows, plays, says, target, seed, resamples)
        sizes[name] = len(table_windows)
        tables[name] = [entry.row for entry in ranked]
        verdicts[name] = _verdict(name, ranked, table_windows, counted, target, seed, resamples)
    return {
        "target": target,
        "valid_windows": counted,
        "table_windows": sizes,
        "tables": tables,
        "verdicts": verdicts,
        "verdict": verdicts["overall"],
        "void_rate_by_hour": _void_rates(windows),
    }
