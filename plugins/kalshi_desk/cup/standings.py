"""Cup standings: pure functions over the event log (plain dicts) and the frozen rules.

A strategy's net on a window is the sum over its fills (buy: ``-price_cc * contracts - fee_cc``,
sell: ``+price_cc * contracts - fee_cc``) plus 10000 cc for each contract still held on the side that
settled true. A window counts for a strategy when the window has a settle, is not voided for everyone
or for that strategy, and every ticker the strategy still holds has settled. A counted window the
strategy did not trade is a skip and scores 0.

Ranking is net per contract per eligible window: the mean, over every counted window the rule plays,
of the window's net divided by the contracts bought in it (0 for a skip). Dividing by contracts keeps
martingale sizing from looking good by luck; averaging over every eligible window keeps skipping from
looking good. ``ci90`` is a block bootstrap of that same mean over UTC clock hours.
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
HOURLY_VERDICT_MIN_WINDOWS = 50
TABLES = ("overall", "m15", "hourly")
FAMILIES = ("m15", "hourly")
RULE_FAMILIES = ("both", *FAMILIES)
NO_REASON = "no reason logged"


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
    sell_fees: int = 0
    fills: int = 0
    open: int = 0
    peak: int = 0
    held: dict[tuple[str, str], int] = field(default_factory=dict)
    skip_reasons: set[str] = field(default_factory=set)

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
        if kind not in ("settle", "void", "fill", "skip"):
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
            else:
                _apply_fill(play, event, window.id, strategy)
    if rules is not None:
        for (window_id, strategy), play in plays.items():
            window = windows[window_id]
            if play.fills and not _plays(rules[strategy], window):
                raise StandingsError(f"{strategy} traded {window_id}, a {window.family} window its rule does not play")
    return windows, plays


def _apply_fill(play: _Play, event: Mapping, window_id: str, strategy: str) -> None:
    ticker = _text(event, "ticker")
    action = _text(event, "action", ("buy", "sell"))
    side = _text(event, "side", ("yes", "no"))
    contracts = _int(event, "contracts", minimum=1)
    fee = _int(event, "fee_cc", minimum=0)
    price = _price_cc(event)
    key = (ticker, side)
    held = play.held.get(key, 0)
    if action == "buy":
        play.cash -= price * contracts + fee
        play.bought += contracts
        play.held[key] = held + contracts
        play.open += contracts
        play.peak = max(play.peak, play.open)
    else:
        if contracts > held:
            raise StandingsError(f"{strategy} sells {contracts} {side} of {ticker} in {window_id} holding {held}")
        play.held[key] = held - contracts
        play.cash += price * contracts - fee
        play.sell_fees += fee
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
    above = min(below + 1, len(ordered) - 1)
    low, high = ordered[below], ordered[above]
    if low == high or math.isinf(low):
        return low
    return low + (high - low) * (position - below)


def block_bootstrap(blocks: Sequence[Sequence[float]], *, level: float, seed: int = BOOTSTRAP_SEED,
                    resamples: int = BOOTSTRAP_RESAMPLES) -> tuple[float, float] | None:
    """Percentile interval at *level* of the mean, resampling whole blocks (one per UTC clock hour) with
    replacement from a fixed seed; None without data."""
    blocks = [block for block in blocks if block]
    if not blocks:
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


def _row(rule: Mapping, scores: Sequence[_Score], says, seed: int, resamples: int) -> tuple[dict, Fraction | None]:
    traded = [score for score in scores if score.traded]
    reasons: dict[str, int] = {}
    for score in scores:
        if score.traded:
            continue
        for reason in sorted(score.play.skip_reasons) or [NO_REASON]:
            reasons[reason] = reasons.get(reason, 0) + 1
    net = sum(score.net for score in scores)
    share = _save_share(rule)
    saved = 0
    if share is not None:
        saved = sum(int((Decimal(score.net) * share).to_integral_value(rounding=ROUND_FLOOR))
                    for score in traded if score.net > 0)
    mean = sum((score.value for score in scores), Fraction(0)) / len(scores) if scores else None
    interval = block_bootstrap(_hour_blocks(scores), level=ROW_LEVEL, seed=seed, resamples=resamples)
    cumulative = peak = worst = 0
    for score in scores:
        cumulative += score.net
        peak = max(peak, cumulative)
        worst = min(worst, cumulative - peak)
    row = {
        "rank": 0,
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
        "maker_view_net_cc": net + sum(score.play.sell_fees for score in traded),
        "saved_cc": saved,
        "ci90": None if interval is None else [_round_float(interval[0]), _round_float(interval[1])],
        "max_stake": max((score.play.peak for score in traded), default=0),
        "worst_run_cc": worst,
    }
    return row, mean


def _table(name: str, rules: Mapping[str, Mapping], windows: Mapping[str, _Window],
           plays: Mapping[tuple[str, str], _Play], says, seed: int, resamples: int
           ) -> tuple[list[tuple[dict, list[_Score]]], int]:
    family = None if name == "overall" else name
    table_windows = sorted((window for window in windows.values()
                            if window.counted and family in (None, window.family)), key=_Window.order)
    ranked = []
    for rule_id, rule in rules.items():
        if family is not None and rule["family"] not in ("both", family):
            continue
        scores = [score for window in table_windows
                  if _plays(rule, window) and (score := _score(rule_id, window, plays)) is not None]
        row, mean = _row(rule, scores, says, seed, resamples)
        ranked.append(((mean is None, -(mean or 0), row["losses"], rule_id), row, scores))
    ranked.sort(key=lambda entry: entry[0])
    for rank, (_, row, _) in enumerate(ranked, start=1):
        row["rank"] = rank
    return [(row, scores) for _, row, scores in ranked], len(table_windows)


def _best_mean(per_hour: Sequence[Mapping[int, tuple[float, int]]], chosen: Sequence[int]) -> float:
    best = -math.inf
    for sums in per_hour:
        total, count = 0.0, 0
        for hour in chosen:
            entry = sums.get(hour)
            if entry is not None:
                total += entry[0]
                count += entry[1]
        if count:
            best = max(best, total / count)
    return best


def _max_gap_low(contenders: Sequence[Sequence[_Score]], controls: Sequence[Sequence[_Score]], *,
                 seed: int, resamples: int) -> float:
    """Lower 99% bound of (best rule - best control), both picked again inside every resample, so the
    leader is not just the luckiest of many rules."""
    def per_hour(scores: Sequence[_Score]) -> dict[int, tuple[float, int]]:
        sums: dict[int, tuple[float, int]] = {}
        for score in scores:
            total, count = sums.get(score.window.hour, (0.0, 0))
            sums[score.window.hour] = (total + float(score.value), count + 1)
        return sums

    rule_hours = [per_hour(scores) for scores in contenders]
    control_hours = [per_hour(scores) for scores in controls]
    hours = sorted({hour for sums in (*rule_hours, *control_hours) for hour in sums})
    rng = random.Random(seed)
    stats = []
    for _ in range(resamples):
        chosen = rng.choices(hours, k=len(hours))
        best_rule, best_control = _best_mean(rule_hours, chosen), _best_mean(control_hours, chosen)
        stats.append(best_rule - best_control if math.isfinite(best_rule) and math.isfinite(best_control)
                     else -math.inf)
    stats.sort()
    return _quantile(stats, (1 - VERDICT_LEVEL) / 2)


def _cents(cc: float) -> str:
    return f"{cc / 100:.2f}"


def _windows_text(count: int) -> str:
    return f"{count} window" if count == 1 else f"{count} windows"


def _verdict(name: str, ranked: Sequence[tuple[dict, list[_Score]]], counted: int, table_windows: int,
             target: int, seed: int, resamples: int) -> dict:
    short = name == "hourly" and table_windows < HOURLY_VERDICT_MIN_WINDOWS
    if counted < target:
        text = f"No winner yet: {counted} of {target} windows"
        if short:
            text += (f"; the hourly table has {_windows_text(table_windows)} and needs "
                     f"{HOURLY_VERDICT_MIN_WINDOWS} for a verdict")
        return {"state": "running", "text": text, "leader": None}
    if short:
        return {"state": "no_winner", "leader": None,
                "text": f"No verdict: the hourly table has {_windows_text(table_windows)} and needs "
                        f"{HOURLY_VERDICT_MIN_WINDOWS}"}
    contenders = [(row, scores) for row, scores in ranked if not row["control"] and row["trades"]]
    controls = [(row, scores) for row, scores in ranked if row["control"] and row["windows"]]
    if not contenders or not controls:
        return {"state": "no_winner", "leader": None,
                "text": "No verdict: the table needs a rule that traded and a control with counted windows"}
    (top, top_scores), (best, best_scores) = contenders[0], controls[0]
    control_values = {score.window.id: score.value for score in best_scores}
    paired: dict[int, list[float]] = {}
    for score in top_scores:
        if score.window.id in control_values:
            paired.setdefault(score.window.hour, []).append(float(score.value - control_values[score.window.id]))
    interval = block_bootstrap(list(paired.values()), level=VERDICT_LEVEL, seed=seed, resamples=resamples)
    if interval is None:
        return {"state": "no_winner", "leader": None,
                "text": f"No verdict: {top['id']} and the best control, {best['id']}, share no counted window"}
    low, high = interval
    gap_low = _max_gap_low([scores for _, scores in contenders], [scores for _, scores in controls],
                           seed=seed, resamples=resamples)
    if low > 0 and gap_low > 0:
        gaps = [gap for block in paired.values() for gap in block]
        return {"state": "leader", "leader": top["id"],
                "text": f"{top['id']} leads: it beat the best control, {best['id']}, by "
                        f"{_cents(math.fsum(gaps) / len(gaps))} cents per contract per window "
                        f"(99% range {_cents(low)} to {_cents(high)})"}
    return {"state": "no_winner", "leader": None,
            "text": f"No winner: the top rule, {top['id']}, is not distinguishable from the controls "
                    f"(against {best['id']}: 99% range {_cents(low)} to {_cents(high)} cents per contract "
                    f"per window)"}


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
        ranked, sizes[name] = _table(name, by_id, windows, plays, says, seed, resamples)
        tables[name] = [row for row, _ in ranked]
        verdicts[name] = _verdict(name, ranked, counted, sizes[name], target, seed, resamples)
    return {
        "target": target,
        "valid_windows": counted,
        "table_windows": sizes,
        "tables": tables,
        "verdicts": verdicts,
        "verdict": verdicts["overall"],
        "void_rate_by_hour": _void_rates(windows),
    }
