"""Cup standings against hand-computed fixtures.

Six windows, three strategies (``coin`` is the control). Fees are ``ceil(0.07 * C * P * (1 - P) * 10000)``
centicents per fill. Per window, net (cc) and net per contract:

    window       alpha (both, saves half)        beta (m15)                     coin (control, both)
    W1 m15 yes   buy 10 yes .60 fee 1680         buy 20 no .35 fee 3185         buy 10 yes .50 fee 1750
                 +38320  3832                    -73185  -3659.25               +48250  4825
    W2 m15 no    buy 10 yes .40 fee 1680,        buy 40 no .62 fee 6597         buy 10 yes .50 fee 1750
                 take profit 10 at .48 fee 1748  +145403  3635.075              -51750  -5175
                 +4572  457.2
    W3 m15 yes   buy 10 no .30 fee 1470          voided for beta alone          skip: no line, stale
                 -31470  -3147                                                  0
    W4 hourly no skip: price ran                 (does not play hourly)         buy 10 yes .20 fee 1120
                 0                                                              -21120  -2112
    W5 m15       voided for everyone: excluded
    W6 m15       never settled: excluded

Hours (UTC, by window open): W1 and W2 in hour 0, W3 and W4 in hour 1. Two hours are under the eight a
range needs, so no row has a ``ci90``.
"""
from __future__ import annotations

import random
from types import SimpleNamespace

import pytest

from plugins.kalshi_desk.cup.lock import cup_dir
from plugins.kalshi_desk.cup.standings import (
    BOOTSTRAP_RESAMPLES,
    StandingsError,
    block_bootstrap,
    standings,
    void_rate_by_hour,
)
from plugins.kalshi_desk.cup.store import CupStore

T0 = 1_796_256_000_000  # 2026-12-03T00:00:00Z
MINUTE = 60_000
RULES = [
    {"schema": 1, "id": "alpha", "owner": "GM", "family": "both", "control": False,
     "entry": {"at": {"left_frac": 0.8}, "side": "above", "when": []},
     "exits": [{"kind": "take_profit", "pct": 20}], "sizing": {"contracts": 10}, "bank": {"save_share": 0.5}},
    {"schema": 1, "id": "beta", "owner": "probe", "family": "m15", "control": False,
     "entry": {"at": {"left_s": 90}, "side": "lead", "when": []}, "exits": [],
     "sizing": {"contracts": 10, "after_loss": {"mult": 2, "cap": 80}}},
    {"schema": 1, "id": "coin", "owner": "control", "family": "both", "control": True,
     "entry": {"at": {"open": True}, "side": "flip", "salt": "s", "when": []}, "exits": [],
     "sizing": {"contracts": 10}},
]
SAYS = {"alpha": "Alpha sentence.", "beta": "Beta sentence.", "coin": "Coin sentence."}
GB = 1024 ** 3


def _open(window, family, opens_min, closes_min, ticker):
    return {"kind": "window_open", "window": window, "family": family, "opens_ms": T0 + opens_min * MINUTE,
            "closes_ms": T0 + closes_min * MINUTE, "n": None,
            "legs": [{"ticker": ticker, "role": "m15" if family == "m15" else "strike", "line": "97000", "cap": None}]}


def _fill(window, strategy, ticker, action, side, contracts, price, fee_cc, why="entry"):
    return {"kind": "fill", "window": window, "strategy": strategy, "ticker": ticker, "action": action,
            "side": side, "contracts": contracts, "price": price, "fee_cc": fee_cc, "why": why,
            "tick_ts_ms": T0, "decision": f"{window}|{strategy}|decision|0"}


def _settle(window, ticker, result):
    return {"kind": "settle", "window": window, "ticker": ticker, "result": result,
            "expiration_value": "97010.55", "settled_ms": T0}


def _skip(window, strategy, reason):
    return {"kind": "skip", "window": window, "strategy": strategy, "ticker": None, "reason": reason, "why": "entry"}


def _void(window, strategy, reason):
    return {"kind": "void", "window": window, "strategy": strategy, "reason": reason}


W1, W2, W3 = "m15:20261203T0015Z", "m15:20261203T0030Z", "m15:20261203T0115Z"
W4, W5, W6 = "hourly:20261203T0200Z", "m15:20261203T0215Z", "m15:20261203T0230Z"
K1, K2, K3, K4, K5, K6 = "KX-0015", "KX-0030", "KX-0115", "KXD-0200-T97000", "KX-0215", "KX-0230"

FIXTURE = [
    _open(W1, "m15", 0, 15, K1), _open(W2, "m15", 15, 30, K2), _open(W3, "m15", 60, 75, K3),
    _open(W4, "hourly", 60, 120, K4), _open(W5, "m15", 120, 135, K5), _open(W6, "m15", 135, 150, K6),
    {"kind": "decision", "window": W1, "strategy": "alpha", "ticker": K1, "action": "buy", "side": "yes",
     "contracts": 10, "price": "0.6000", "why": "entry", "tick_ts_ms": T0, "state": {}},
    _fill(W1, "alpha", K1, "buy", "yes", 10, "0.6000", 1680),
    _fill(W1, "beta", K1, "buy", "no", 20, "0.3500", 3185),
    _fill(W1, "coin", K1, "buy", "yes", 10, "0.5000", 1750),
    {"kind": "window_close", "window": W1},
    _settle(W1, K1, "yes"),
    _fill(W2, "alpha", K2, "buy", "yes", 10, "0.4000", 1680),
    {**_fill(W2, "alpha", K2, "sell", "yes", 10, "0.4800", 1748, why="take_profit"), "rested": True},
    _fill(W2, "beta", K2, "buy", "no", 40, "0.6200", 6597),
    _fill(W2, "coin", K2, "buy", "yes", 10, "0.5000", 1750),
    _settle(W2, K2, "no"),
    _fill(W3, "alpha", K3, "buy", "no", 10, "0.3000", 1470),
    _fill(W3, "beta", K3, "buy", "yes", 10, "0.5000", 1750),
    _void(W3, "beta", "runner joined late for this rule"),
    _skip(W3, "coin", "no line"),
    _skip(W3, "coin", "stale"),
    _settle(W3, K3, "yes"),
    _skip(W4, "alpha", "price ran"),
    _fill(W4, "coin", K4, "buy", "yes", 10, "0.2000", 1120),
    _settle(W4, K4, "no"),
    _fill(W5, "alpha", K5, "buy", "yes", 10, "0.5000", 1750),
    _fill(W5, "coin", K5, "buy", "yes", 10, "0.5000", 1750),
    _void(W5, None, "feed dead over 60 s before the last entry"),
    _settle(W5, K5, "yes"),
    _fill(W6, "alpha", K6, "buy", "yes", 10, "0.5500", 1733),
    {"kind": "runner_gap", "from_ms": T0 + 100 * MINUTE, "to_ms": T0 + 101 * MINUTE},
]

NO_RANGE = {"ci90": None, "ci90_note": "too few hours for a range"}
NO_POOL = {"pooled_hours": None, "pooled_hours_won": None, "pooled_net_cc": None, "peak_hourly_exposure": None,
           "peak_hourly_exposure_cc": None}
NO_LADDER = {"at_cap_bets": 0, "at_cap_losses": 0, "four_loss_run_chance": None, "skips_thin_book": 0,
             "skips_ask_out_of_range": 0, "skips_after_losses": 0, "skips_while_stake_high": 0, "stale_ladder_bets": 0}


def _row(rank, status, rule_id, family, control, **numbers):
    return {"rank": rank, "status": status, "id": rule_id,
            "owner": {"alpha": "GM", "beta": "probe", "coin": "control"}[rule_id],
            "says": SAYS[rule_id], "family": family, "control": control, **numbers}


ALPHA_OVERALL = _row(1, "traded", "alpha", "both", False, windows=4, trades=3, wins=2, losses=1, skips=1,
                     skip_reasons={"price ran": 1}, net_cc=11422, net_per_contract_cc=285.55, fees_cc=6578,
                     maker_view_net_cc=13170, saved_cc=21446, at_risk_cc=-10024, **NO_RANGE, max_stake=10,
                     worst_run_cc=-31470, net_without_worst_run_cc=42892, peak_stake=10, peak_stake_cc=61680,
                     longest_losing_run=1, **NO_LADDER, lowest_at_risk_cc=-10024, hours_played=0, hours_won=0,
                     pooled_hours=2, pooled_hours_won=1, pooled_net_cc=11422, peak_hourly_exposure=0,
                     peak_hourly_exposure_cc=0)
BETA = _row(2, "traded", "beta", "m15", False, windows=2, trades=2, wins=1, losses=1, skips=0, skip_reasons={},
            net_cc=72218, net_per_contract_cc=-12.09, fees_cc=9782, maker_view_net_cc=72218, saved_cc=0,
            at_risk_cc=72218, **NO_RANGE, max_stake=40, worst_run_cc=-73185, net_without_worst_run_cc=145403,
            peak_stake=40, peak_stake_cc=254597, longest_losing_run=1, **NO_LADDER, lowest_at_risk_cc=-73185,
            hours_played=0, hours_won=0, **NO_POOL)
COIN_OVERALL = _row(3, "traded", "coin", "both", True, windows=4, trades=3, wins=1, losses=2, skips=1,
                    skip_reasons={"no line": 1, "stale": 1}, net_cc=-24620, net_per_contract_cc=-615.5,
                    fees_cc=4620, maker_view_net_cc=-24620, saved_cc=0, at_risk_cc=-24620, **NO_RANGE,
                    max_stake=10, worst_run_cc=-72870, net_without_worst_run_cc=48250, peak_stake=10,
                    peak_stake_cc=51750, longest_losing_run=2, **NO_LADDER, lowest_at_risk_cc=-24620,
                    hours_played=1, hours_won=0, pooled_hours=2, pooled_hours_won=0, pooled_net_cc=-24620,
                    peak_hourly_exposure=30, peak_hourly_exposure_cc=124620)
ALPHA_M15 = _row(1, "traded", "alpha", "both", False, windows=3, trades=3, wins=2, losses=1, skips=0,
                 skip_reasons={}, net_cc=11422, net_per_contract_cc=380.73, fees_cc=6578, maker_view_net_cc=13170,
                 saved_cc=21446, at_risk_cc=-10024, **NO_RANGE, max_stake=10, worst_run_cc=-31470,
                 net_without_worst_run_cc=42892, peak_stake=10, peak_stake_cc=61680, longest_losing_run=1,
                 **NO_LADDER, lowest_at_risk_cc=-10024, hours_played=0, hours_won=0, **NO_POOL)
COIN_M15 = _row(3, "traded", "coin", "both", True, windows=3, trades=2, wins=1, losses=1, skips=1,
                skip_reasons={"no line": 1, "stale": 1}, net_cc=-3500, net_per_contract_cc=-116.67, fees_cc=3500,
                maker_view_net_cc=-3500, saved_cc=0, at_risk_cc=-3500, **NO_RANGE, max_stake=10,
                worst_run_cc=-51750, net_without_worst_run_cc=48250, peak_stake=10, peak_stake_cc=51750,
                longest_losing_run=1, **NO_LADDER, lowest_at_risk_cc=-3500, hours_played=0, hours_won=0,
                **NO_POOL)
COIN_HOURLY = _row(1, "traded", "coin", "both", True, windows=1, trades=1, wins=0, losses=1, skips=0,
                   skip_reasons={}, net_cc=-21120, net_per_contract_cc=-2112.0, fees_cc=1120,
                   maker_view_net_cc=-21120, saved_cc=0, at_risk_cc=-21120, **NO_RANGE, max_stake=10,
                   worst_run_cc=-21120, net_without_worst_run_cc=0, peak_stake=10, peak_stake_cc=21120,
                   longest_losing_run=1, **NO_LADDER, lowest_at_risk_cc=-21120, hours_played=1, hours_won=0,
                   **NO_POOL)
ALPHA_HOURLY = _row(None, "did not trade", "alpha", "both", False, windows=1, trades=0, wins=0, losses=0,
                    skips=1, skip_reasons={"price ran": 1}, net_cc=0, net_per_contract_cc=0.0, fees_cc=0,
                    maker_view_net_cc=0, saved_cc=0, at_risk_cc=0, **NO_RANGE, max_stake=0, worst_run_cc=0,
                    net_without_worst_run_cc=0, peak_stake=0, peak_stake_cc=0, longest_losing_run=0,
                    **NO_LADDER, lowest_at_risk_cc=0, hours_played=0, hours_won=0, **NO_POOL)


def _standings(events, rules=RULES, target=100):
    return standings(events, rules, says=SAYS, target=target)


def _by_id(rows):
    return {row["id"]: row for row in rows}


def test_every_row_number_matches_the_hand_computation():
    result = _standings(FIXTURE)

    assert result["tables"]["overall"] == [ALPHA_OVERALL, BETA, COIN_OVERALL]
    assert result["tables"]["m15"] == [ALPHA_M15, BETA, COIN_M15]
    assert result["tables"]["hourly"] == [COIN_HOURLY, ALPHA_HOURLY]
    assert result["valid_windows"] == 4
    assert result["table_windows"] == {"overall": 4, "m15": 3, "hourly": 1}
    assert result["void_rate_by_hour"] == [
        {"hour": "2026-12-03T00Z", "windows": 2, "voided": 0, "rate": 0.0},
        {"hour": "2026-12-03T01Z", "windows": 2, "voided": 0, "rate": 0.0},
        {"hour": "2026-12-03T02Z", "windows": 2, "voided": 1, "rate": 0.5},
    ]
    assert void_rate_by_hour(FIXTURE) == result["void_rate_by_hour"]


def test_says_can_be_a_function_of_the_rule():
    rows = standings(FIXTURE, RULES, says=lambda rule: f"{rule['id']} says", target=100)["tables"]["overall"]
    assert [row["says"] for row in rows] == ["alpha says", "beta says", "coin says"]
    with pytest.raises(StandingsError, match="no sentence for rule beta"):
        standings(FIXTURE, RULES, says={"alpha": "a", "coin": "c"}, target=100)


def test_a_window_voided_for_everyone_is_excluded():
    unvoided = [event for event in FIXTURE if not (event["kind"] == "void" and event["window"] == W5)]
    alpha = _standings(unvoided)["tables"]["overall"][0]
    assert (alpha["id"], alpha["windows"], alpha["trades"], alpha["wins"]) == ("alpha", 5, 4, 3)
    assert _standings(unvoided)["valid_windows"] == 5


def test_a_window_voided_for_one_strategy_is_excluded_for_that_one_only():
    unvoided = [event for event in FIXTURE if not (event["kind"] == "void" and event.get("strategy") == "beta")]
    beta = _by_id(_standings(unvoided)["tables"]["overall"])["beta"]
    assert (beta["windows"], beta["net_cc"]) == (3, 72218 + 100000 - 50000 - 1750)


def test_an_unsettled_window_is_excluded_until_it_settles():
    alpha = _standings([*FIXTURE, _settle(W6, K6, "yes")])["tables"]["overall"][0]
    assert (alpha["windows"], alpha["net_cc"]) == (5, 11422 + 100000 - 55000 - 1733)


def test_a_window_counts_only_once_every_held_ticker_has_settled():
    legs = [_open("hourly:20261203T0400Z", "hourly", 180, 240, "KXD-A"),
            _fill("hourly:20261203T0400Z", "alpha", "KXD-A", "buy", "yes", 10, "0.5000", 1750),
            _fill("hourly:20261203T0400Z", "alpha", "KXD-B", "buy", "yes", 10, "0.5000", 1750),
            _settle("hourly:20261203T0400Z", "KXD-A", "yes")]
    hourly = _by_id(_standings(legs)["tables"]["hourly"])
    assert (hourly["alpha"]["windows"], hourly["coin"]["windows"]) == (0, 1)
    assert hourly["alpha"]["net_per_contract_cc"] is None and hourly["alpha"]["ci90"] is None
    assert (hourly["alpha"]["rank"], hourly["alpha"]["status"]) == (None, "did not trade")

    settled = _by_id(_standings([*legs, _settle("hourly:20261203T0400Z", "KXD-B", "no")])["tables"]["hourly"])
    alpha = settled["alpha"]
    assert (alpha["windows"], alpha["net_cc"], alpha["max_stake"]) == (1, 100000 - 100000 - 3500, 20)
    assert (alpha["peak_stake"], alpha["peak_stake_cc"]) == (20, 100000 + 3500)


def test_saved_share_floors_each_winning_window_and_maker_view_drops_exit_fees():
    window = "m15:20261203T0315Z"
    events = [_open(window, "m15", 180, 195, "KX-0315"),
              _fill(window, "alpha", "KX-0315", "buy", "yes", 10, "0.5500", 1733),
              {**_fill(window, "alpha", "KX-0315", "sell", "yes", 4, "0.6700", 620, why="take_profit"), "rested": True},
              _settle(window, "KX-0315", "yes")]
    alpha = _standings(events)["tables"]["overall"][0]
    net = -55000 - 1733 + 4 * 6700 - 620 + 6 * 10000
    assert net == 29447
    assert alpha["net_cc"] == net
    assert (alpha["saved_cc"], alpha["at_risk_cc"]) == (14723, net - 14723)
    assert alpha["maker_view_net_cc"] == net + 620
    assert alpha["fees_cc"] == 1733 + 620


def _numbered(events):
    """Each event with the occurrence n a runner names for it: its count so far for that window,
    strategy and kind."""
    seen: dict[tuple, int] = {}
    for event in events:
        key = (event.get("window"), event.get("strategy"), event["kind"])
        seen[key] = seen.get(key, -1) + 1
        yield event, seen[key]


def _cup_store(tmp_path, epoch, clock_ms):
    return CupStore(cup_dir(tmp_path), epoch, clock=lambda: clock_ms,
                    disk_usage=lambda path: SimpleNamespace(free=10 * GB))


def test_a_replayed_log_counts_each_event_once_and_scores_the_same(tmp_path):
    store = _cup_store(tmp_path, 1, T0)
    store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")
    for event, n in _numbered(FIXTURE):
        store.append(event, n=n)
    restarted = _cup_store(tmp_path, 2, T0 + MINUTE)
    for event, n in _numbered(FIXTURE):
        restarted.append(event, n=n)

    stored = store.events()
    assert len(stored) == len(FIXTURE)
    assert _standings(stored) == _standings(FIXTURE)
    assert _standings([*stored, *stored]) == _standings(FIXTURE)


def test_hand_written_events_round_trip_through_the_store_into_the_table(tmp_path):
    a, b = "m15:20261203T0315Z", "m15:20261203T0330Z"
    store = _cup_store(tmp_path, 1, T0)
    store.start(RULES, "0.07", 100, T0, "cup-1", "abc1234")

    def decision(window, strategy, ticker, side, price, minute):
        return {"kind": "decision", "window": window, "strategy": strategy, "ticker": ticker, "action": "buy",
                "side": side, "contracts": 10, "price": price, "why": "entry",
                "tick_ts_ms": T0 + minute * MINUTE, "state": {"at_cap": False}}

    def fill(decided, side, price, fee_cc):
        return {"kind": "fill", "window": decided["window"], "strategy": decided["strategy"],
                "ticker": decided["ticker"], "action": "buy", "side": side, "contracts": 10, "price": price,
                "fee_cc": fee_cc, "why": "entry", "tick_ts_ms": decided["tick_ts_ms"] + 1000,
                "decision": decided["id"]}

    script = []

    def put(event, n):
        script.append((event, n))
        return store.append(event, n=n)

    put(_open(a, "m15", 180, 195, "KX-A"), 0)
    alpha_a = put(decision(a, "alpha", "KX-A", "yes", "0.4600", 183), 0)
    alpha_fill = put(fill(alpha_a, "yes", "0.4600", 1739), 0)
    coin_a = put(decision(a, "coin", "KX-A", "no", "0.5400", 180), 0)
    put(fill(coin_a, "no", "0.5400", 1739), 0)
    put({"kind": "window_close", "window": a}, 0)
    put(_settle(a, "KX-A", "yes"), 0)
    put(_open(b, "m15", 195, 210, "KX-B"), 0)
    put(decision(b, "alpha", "KX-B", "yes", "0.5000", 198), 0)
    first_skip = put(_skip(b, "alpha", "price ran"), 0)
    put(decision(b, "alpha", "KX-B", "yes", "0.5000", 199), 1)
    second_skip = put(_skip(b, "alpha", "price ran"), 1)
    put(_skip(b, "coin", "stale"), 0)
    put(_settle(b, "KX-B", "no"), 0)

    assert alpha_a["id"] == "m15:20261203T0315Z|alpha|decision|0"
    assert alpha_fill["decision"] == alpha_a["id"] and alpha_fill["id"] == "m15:20261203T0315Z|alpha|fill|0"
    assert (first_skip["id"], second_skip["id"]) == ("m15:20261203T0330Z|alpha|skip|0",
                                                     "m15:20261203T0330Z|alpha|skip|1")
    lines = len(store.events())
    assert lines == 14

    restarted = _cup_store(tmp_path, 2, T0 + MINUTE)
    assert [restarted.append(event, n=n) for event, n in script] == store.events()
    assert len(store.events()) == lines

    result = _standings(store.events())
    overall = result["tables"]["overall"]
    assert [(row["id"], row["rank"], row["status"]) for row in overall] == [
        ("alpha", 1, "traded"), ("coin", 2, "traded"), ("beta", None, "did not trade")]
    alpha, coin, beta = overall
    assert {key: alpha[key] for key in ("windows", "trades", "wins", "skips", "skip_reasons", "net_cc",
                                        "net_per_contract_cc", "fees_cc", "saved_cc", "peak_stake",
                                        "peak_stake_cc", "worst_run_cc")} == {
        "windows": 2, "trades": 1, "wins": 1, "skips": 1, "skip_reasons": {"price ran": 1}, "net_cc": 52261,
        "net_per_contract_cc": 2613.05, "fees_cc": 1739, "saved_cc": 26130, "peak_stake": 10,
        "peak_stake_cc": 47739, "worst_run_cc": 0}
    assert {key: coin[key] for key in ("windows", "trades", "losses", "skip_reasons", "net_cc",
                                       "net_per_contract_cc", "fees_cc", "worst_run_cc")} == {
        "windows": 2, "trades": 1, "losses": 1, "skip_reasons": {"stale": 1}, "net_cc": -55739,
        "net_per_contract_cc": -2786.95, "fees_cc": 1739, "worst_run_cc": -55739}
    assert beta["skip_reasons"] == {"no reason logged": 2}


def test_the_bootstrap_is_deterministic_and_needs_eight_hours():
    assert _standings(FIXTURE) == _standings(FIXTURE)

    blocks = [[float(value) for value in range(hour, hour + 4)] for hour in range(0, 60, 3)]
    first = block_bootstrap(blocks, level=0.90)
    assert first == block_bootstrap(blocks, level=0.90)
    assert first != block_bootstrap(blocks, level=0.90, seed=7)
    assert first is not None
    low, high = first
    assert low < sum(map(sum, blocks)) / 80 < high
    assert BOOTSTRAP_RESAMPLES == 2000

    assert block_bootstrap([[2.5, 4.5]], level=0.99) is None
    assert block_bootstrap([[], []], level=0.90) is None
    eight = [[1000.0], [-1000.0]] * 4
    assert block_bootstrap(eight, level=0.90) == (-500.0, 500.0)
    assert block_bootstrap(eight[:7], level=0.90) is None
    assert block_bootstrap([*eight[:7], []], level=0.90) is None


def test_the_verdict_waits_for_the_target():
    result = _standings(FIXTURE)
    assert result["verdict"] == {"state": "running", "text": "No winner yet: 4 of 100 windows", "leader": None}
    assert result["verdicts"]["m15"] == result["verdict"]
    assert result["verdicts"]["hourly"] == {
        "state": "running", "leader": None,
        "text": "No winner yet: 4 of 100 windows; the hourly table has 1 window and needs 50 for a verdict"}


# --- the verdict after the target ------------------------------------------------------------


def _rule(rule_id, *, control=False):
    return {"schema": 1, "id": rule_id, "owner": "control" if control else "probe", "family": "m15",
            "control": control, "entry": {"at": {"open": True}, "side": "yes", "when": []}, "exits": [],
            "sizing": {"contracts": 10}}


def _result(i):
    return "yes" if i % 2 == 0 else "no"


def _other(side):
    return "no" if side == "yes" else "yes"


def _quarters(sides, *, hours=25, prices=None):
    """Four m15 windows per clock hour for *hours* hours; the market settles yes in slots 0 and 2 of
    each hour and no in slots 1 and 3. ``sides[rule](i)`` is the side the rule buys 10 of in window i
    (None: it skips), at ``prices[rule]`` (price, fee_cc), 0.50 and 1750 by default."""
    prices = prices or {}
    events = []
    for i in range(hours * 4):
        window, ticker = f"m15:q{i:03d}", f"KQ-{i:03d}"
        events.append(_open(window, "m15", 15 * i, 15 * i + 15, ticker))
        for rule_id, side_of in sides.items():
            side = side_of(i)
            if side is None:
                events.append(_skip(window, rule_id, "no signal"))
            else:
                price, fee = prices.get(rule_id, ("0.5000", 1750))
                events.append(_fill(window, rule_id, ticker, "buy", side, 10, price, fee))
        events.append(_settle(window, ticker, _result(i)))
    return events


def _lucky(i):
    """Wins three of four windows in each of hours 0-11 and two of four in hours 12-24: 1025 cc per
    contract per window, against the coin control's -175 in every hour."""
    hour, slot = divmod(i, 4)
    return _result(i) if slot < (3 if hour < 12 else 2) else _other(_result(i))


def _verdicts(sides, rules, *, hours=25, prices=None, extra=()):
    events = [*_quarters(sides, hours=hours, prices=prices), *extra]
    return standings(events, rules, says=lambda rule: rule["id"], target=hours * 4)


def _always_yes(i):
    return "yes"


def test_a_lucky_rule_against_the_control_alone_leads_with_a_real_range():
    result = _verdicts({"lucky": _lucky, "coin": _always_yes}, [_rule("lucky"), _rule("coin", control=True)])

    lucky = result["tables"]["overall"][0]
    assert (lucky["id"], lucky["net_per_contract_cc"], lucky["trades"]) == ("lucky", 1025.0, 100)
    assert lucky["ci90"][0] < 1025.0 < lucky["ci90"][1]
    assert result["verdict"] == {
        "state": "leader", "leader": "lucky",
        "text": "lucky leads: it beat the best control, coin, by 12.00 cents per contract per window "
                "(99% range 6.00 to 19.00)"}


def test_the_same_lucky_rule_among_thirty_no_edge_rules_does_not_lead():
    rng = random.Random(11)
    noise = {f"noise-{k:02d}": [rng.choice(("yes", "no")) for _ in range(100)] for k in range(30)}
    sides = {"lucky": _lucky, "coin": _always_yes, **{rule_id: picks.__getitem__ for rule_id, picks in noise.items()}}
    rules = [_rule("lucky"), _rule("coin", control=True), *(_rule(rule_id) for rule_id in noise)]

    result = _verdicts(sides, rules)

    overall = result["tables"]["overall"]
    assert overall[0]["id"] == "lucky"
    assert result["verdict"] == {
        "state": "no_winner", "leader": None,
        "text": "No winner: the top rule, lucky, is not distinguishable from the controls "
                "(against coin: 99% range 6.00 to 19.00 cents per contract per window)"}


def test_a_rule_that_traded_once_is_not_a_leader():
    result = _verdicts({"once": lambda i: "yes" if i == 0 else None, "coin": _always_yes},
                       [_rule("once"), _rule("coin", control=True)])

    once = result["tables"]["overall"][0]
    assert (once["id"], once["rank"], once["trades"], once["net_per_contract_cc"]) == ("once", 1, 1, 48.25)
    assert result["verdict"] == {
        "state": "no_winner", "leader": None,
        "text": "No winner: no rule has shown a profit after fees yet (a leader needs 30 traded windows and "
                "its own 99% range above 0)"}


def test_a_rule_that_only_loses_less_than_the_controls_is_not_a_leader():
    result = _verdicts({"cheap": _always_yes, "dear": _always_yes}, [_rule("cheap"), _rule("dear", control=True)],
                       prices={"dear": ("0.6000", 1680)})

    assert [(row["id"], row["net_per_contract_cc"]) for row in result["tables"]["overall"]] == [
        ("cheap", -175.0), ("dear", -1168.0)]
    assert result["verdict"]["state"] == "no_winner"
    assert result["verdict"]["text"].startswith("No winner: no rule has shown a profit after fees yet")


def test_no_verdict_until_the_windows_cover_eight_clock_hours():
    def always_right(i):
        return _result(i)

    rules = [_rule("right"), _rule("coin", control=True)]
    seven = _verdicts({"right": always_right, "coin": _always_yes}, rules, hours=7)

    assert seven["valid_windows"] == 28
    assert seven["verdicts"] == {
        "overall": {"state": "no_winner", "leader": None,
                    "text": "No winner yet: the overall table's counted windows fall in 7 clock hours; "
                            "a verdict needs 8"},
        "m15": {"state": "no_winner", "leader": None,
                "text": "No winner yet: the m15 table's counted windows fall in 7 clock hours; a verdict needs 8"},
        "hourly": {"state": "no_winner", "leader": None,
                   "text": "No winner yet: the hourly table's counted windows fall in 0 clock hours; "
                           "a verdict needs 8"},
    }
    assert [(row["ci90"], row["ci90_note"]) for row in seven["tables"]["overall"]] == [
        (None, "too few hours for a range")] * 2

    eight = _verdicts({"right": always_right, "coin": _always_yes}, rules, hours=8)
    assert [(row["id"], row["ci90"], row["ci90_note"]) for row in eight["tables"]["overall"]] == [
        ("right", [4825.0, 4825.0], None), ("coin", [-175.0, -175.0], None)]
    assert eight["verdict"] == {
        "state": "leader", "leader": "right",
        "text": "right leads: it beat the best control, coin, by 50.00 cents per contract per window "
                "(99% range 50.00 to 50.00)"}


def test_no_verdict_without_a_rule_that_traded_or_enough_shared_hours():
    nobody = _verdicts({"idle": lambda i: None, "coin": _always_yes}, [_rule("idle"), _rule("coin", control=True)])
    assert nobody["verdict"] == {
        "state": "no_winner", "leader": None,
        "text": "No verdict: the table needs a rule that traded and a control with counted windows"}

    late = [_void(f"m15:q{i:03d}", "coin", "runner joined late for this rule") for i in range(20, 100)]
    apart = _verdicts({"lucky": _lucky, "coin": _always_yes}, [_rule("lucky"), _rule("coin", control=True)],
                      extra=late)
    assert _by_id(apart["tables"]["overall"])["coin"]["windows"] == 20
    assert apart["verdict"] == {
        "state": "no_winner", "leader": None,
        "text": "No winner yet: lucky and the best control, coin, share windows in only 5 clock hours; "
                "a verdict needs 8"}


def test_a_rule_that_never_traded_is_listed_last_with_no_rank():
    idle = {**RULES[0], "id": "idle"}
    result = standings(FIXTURE, [*RULES, idle], says=lambda rule: rule["id"], target=100)

    assert [(row["id"], row["rank"], row["status"]) for row in result["tables"]["overall"]] == [
        ("alpha", 1, "traded"), ("beta", 2, "traded"), ("coin", 3, "traded"), ("idle", None, "did not trade")]
    assert result["tables"]["overall"][3]["skip_reasons"] == {"no reason logged": 4}

    quiet = [_open(W1, "m15", 0, 15, K1), _skip(W1, "coin", "stale"), _settle(W1, K1, "yes")]
    rows = _standings(quiet)["tables"]["overall"]
    assert [(row["id"], row["rank"], row["status"]) for row in rows] == [
        ("alpha", None, "did not trade"), ("beta", None, "did not trade"), ("coin", None, "did not trade")]


def test_events_that_would_lose_or_double_count_are_refused():
    with pytest.raises(StandingsError, match="settled both yes and no"):
        _standings([*FIXTURE, _settle(W1, K1, "no")])
    with pytest.raises(StandingsError, match="sells 20 yes of KX-0030"):
        _standings([*FIXTURE, {**_fill(W2, "coin", K2, "sell", "yes", 20, "0.5100", 10), "rested": False}])
    with pytest.raises(StandingsError, match="not one of the cup's rules"):
        _standings([*FIXTURE, _fill(W1, "ghost", K1, "buy", "yes", 1, "0.5000", 18)])
    with pytest.raises(StandingsError, match="never opened"):
        _standings([*FIXTURE, _settle("m15:20261203T0900Z", "KX-0900", "yes")])
    with pytest.raises(StandingsError, match="beta traded hourly:20261203T0200Z"):
        _standings([*FIXTURE, _fill(W4, "beta", K4, "buy", "yes", 10, "0.2000", 1120)])
    with pytest.raises(StandingsError, match="price"):
        _standings([*FIXTURE, _fill(W1, "coin", K1, "buy", "yes", 10, "0.50005", 1750)])
    with pytest.raises(StandingsError, match="has decision None"):
        _standings([*FIXTURE, {**_fill(W1, "coin", K1, "buy", "yes", 1, "0.5000", 18), "decision": None}])
    with pytest.raises(StandingsError, match=r"has state.at_cap 'yes'"):
        _standings([*FIXTURE, {"id": f"{W1}|coin|decision|0", "kind": "decision", "window": W1, "strategy": "coin",
                               "action": "buy", "state": {"at_cap": "yes"}}])


# --- what a doubling ladder risks ------------------------------------------------------------

LADDER = {"schema": 1, "id": "ladder", "owner": "GM", "family": "both", "control": False,
          "entry": {"at": {"left_frac": 0.8}, "side": "above", "when": [{"f": "gap_usd", "min": 10}]},
          "exits": [], "sizing": {"contracts": 10, "double_press": {"mult": 2, "win_pct": 25, "press": "bet", "cap": 80}},
          "bank": {"save_share": 0.5}}


def _ladder_window(window, family, opens_min, closes_min, ticker, result, *, bet=None, at_cap=False,
                   skip=None):
    """One window of the ladder rule: *bet* contracts of yes at 0.50 (fee 175 a contract) decided with
    *at_cap*, or a skip for *skip*; a thin-book skip still has its decision."""
    events = [_open(window, family, opens_min, closes_min, ticker)]
    if bet is not None:
        decision_id = f"{window}|ladder|decision|0"
        events.append({"id": decision_id, "kind": "decision", "window": window, "strategy": "ladder",
                       "ticker": ticker, "action": "buy", "side": "yes", "contracts": bet, "price": "0.5000",
                       "why": "entry", "tick_ts_ms": T0, "state": {"at_cap": at_cap, "bet_exact": str(bet)}})
        if skip is None:
            events.append({**_fill(window, "ladder", ticker, "buy", "yes", bet, "0.5000", 175 * bet),
                           "decision": decision_id})
    if skip is not None:
        events.append(_skip(window, "ladder", skip))
    events.append(_settle(window, ticker, result))
    return events


# Hour 0: the m15 ladder loses 10 and 20, wins at 40 (doubled twice), loses 50; the hourly ladder loses 10.
# Hour 1: the m15 ladder loses 80 at the cap, skips a thin book at the cap after two losses, wins 80 at the
# cap, then skips a price over its gate; the hourly ladder wins 20. Hour 2: the hourly skips its ask gate.
LADDER_EVENTS = [
    *_ladder_window("m15:20261203T0015Z", "m15", 0, 15, "KL-1", "no", bet=10),
    *_ladder_window("m15:20261203T0030Z", "m15", 15, 30, "KL-2", "no", bet=20),
    *_ladder_window("m15:20261203T0045Z", "m15", 30, 45, "KL-3", "yes", bet=40),
    *_ladder_window("m15:20261203T0100Z", "m15", 45, 60, "KL-4", "no", bet=50),
    *_ladder_window("hourly:20261203T0100Z", "hourly", 0, 60, "KLH-1", "no", bet=10),
    *_ladder_window("m15:20261203T0115Z", "m15", 60, 75, "KL-5", "no", bet=80, at_cap=True),
    *_ladder_window("m15:20261203T0130Z", "m15", 75, 90, "KL-6", "yes", bet=80, at_cap=True, skip="book too thin"),
    *_ladder_window("m15:20261203T0145Z", "m15", 90, 105, "KL-7", "yes", bet=80, at_cap=True),
    *_ladder_window("m15:20261203T0200Z", "m15", 105, 120, "KL-8", "no", skip="price over gate"),
    *_ladder_window("hourly:20261203T0200Z", "hourly", 60, 120, "KLH-2", "yes", bet=20),
    *_ladder_window("hourly:20261203T0300Z", "hourly", 120, 180, "KLH-3", "yes", skip="ask out of range"),
]


def test_standings_ladder_columns():
    result = standings(LADDER_EVENTS, [LADDER], says={"ladder": "Ladder."}, target=100)
    base = {"rank": 1, "status": "traded", "id": "ladder", "owner": "GM", "says": "Ladder.", "family": "both",
            "control": False, **NO_RANGE}

    assert result["tables"]["overall"] == [{
        **base, "windows": 11, "trades": 8, "wins": 3, "losses": 5, "skips": 3,
        "skip_reasons": {"ask out of range": 1, "book too thin": 1, "price over gate": 1},
        "net_cc": -204250, "net_per_contract_cc": -1036.36, "fees_cc": 54250, "maker_view_net_cc": -204250,
        "saved_cc": 337750, "at_risk_cc": -542000, "max_stake": 80, "worst_run_cc": -724500,
        "net_without_worst_run_cc": 520250, "peak_stake": 80, "peak_stake_cc": 414000, "longest_losing_run": 3,
        "at_cap_bets": 2, "at_cap_losses": 1, "four_loss_run_chance": None, "skips_thin_book": 1,
        "skips_ask_out_of_range": 2, "skips_after_losses": 1, "lowest_at_risk_cc": -783250, "hours_played": 2,
        "hours_won": 1, "pooled_hours": 2, "pooled_hours_won": 1, "pooled_net_cc": -204250,
        "skips_while_stake_high": 0, "stale_ladder_bets": 0, "peak_hourly_exposure": 310,
        "peak_hourly_exposure_cc": 310 * 5175}]
    assert result["tables"]["m15"] == [{
        **base, "windows": 8, "trades": 6, "wins": 2, "losses": 4, "skips": 2,
        "skip_reasons": {"book too thin": 1, "price over gate": 1},
        "net_cc": -249000, "net_per_contract_cc": -1381.25, "fees_cc": 49000, "maker_view_net_cc": -249000,
        "saved_cc": 289500, "at_risk_cc": -538500, "max_stake": 80, "worst_run_cc": -672750,
        "net_without_worst_run_cc": 423750, "peak_stake": 80, "peak_stake_cc": 414000, "longest_losing_run": 2,
        "at_cap_bets": 2, "at_cap_losses": 1, "four_loss_run_chance": None, "skips_thin_book": 1,
        "skips_ask_out_of_range": 1, "skips_after_losses": 1, "lowest_at_risk_cc": -731500, "hours_played": 0,
        "hours_won": 0, "skips_while_stake_high": 0, "stale_ladder_bets": 0, **NO_POOL}]
    assert result["tables"]["hourly"] == [{
        **base, "windows": 3, "trades": 2, "wins": 1, "losses": 1, "skips": 1,
        "skip_reasons": {"ask out of range": 1},
        "net_cc": 44750, "net_per_contract_cc": -116.67, "fees_cc": 5250, "maker_view_net_cc": 44750,
        "saved_cc": 48250, "at_risk_cc": -3500, "max_stake": 20, "worst_run_cc": -51750,
        "net_without_worst_run_cc": 96500, "peak_stake": 20, "peak_stake_cc": 103500, "longest_losing_run": 1,
        "at_cap_bets": 0, "at_cap_losses": 0, "four_loss_run_chance": None, "skips_thin_book": 0,
        "skips_ask_out_of_range": 1, "skips_after_losses": 0, "lowest_at_risk_cc": -51750, "hours_played": 2,
        "hours_won": 1, "skips_while_stake_high": 0, "stale_ladder_bets": 0, **NO_POOL}]


def test_the_four_loss_run_chance_uses_the_observed_loss_rate_from_twenty_trades():
    def twelve_then_eight(i):
        return _result(i) if i < 12 else _other(_result(i))

    rules = [_rule("steady"), _rule("coin", control=True)]
    twenty = _quarters({"steady": twelve_then_eight, "coin": _always_yes}, hours=5)
    steady = standings(twenty, rules, says=lambda rule: rule["id"], target=100)["tables"]["overall"][0]
    # q = 8/20: 1 - exp(-100 * 0.6 * 0.4 ** 4) = 1 - exp(-1.536)
    assert (steady["id"], steady["trades"], steady["losses"], steady["four_loss_run_chance"]) == ("steady", 20, 8, 0.7848)

    nineteen = [event for event in twenty if not (event.get("strategy") == "steady" and event["window"] == "m15:q019")]
    steady = _by_id(standings(nineteen, rules, says=lambda rule: rule["id"], target=100)["tables"]["overall"])["steady"]
    assert (steady["trades"], steady["four_loss_run_chance"]) == (19, None)


# --- the runner's fields: rested sells, the ladder size of a skip, stale ladders, hourly exposure ----------


def _at(event, minute):
    return {**event, "tick_ts_ms": T0 + minute * MINUTE}


def test_the_maker_view_waives_the_fee_only_on_a_sell_that_rested():
    window = "m15:20261203T0315Z"

    def alpha(rested):
        events = [_open(window, "m15", 180, 195, "KX-0315"),
                  _fill(window, "alpha", "KX-0315", "buy", "yes", 10, "0.5500", 1733),
                  {**_fill(window, "alpha", "KX-0315", "sell", "yes", 4, "0.6700", 620, why="take_profit"),
                   "rested": rested},
                  _settle(window, "KX-0315", "yes")]
        return _standings(events)["tables"]["overall"][0]

    rested, taken = alpha(True), alpha(False)
    assert rested["net_cc"] == taken["net_cc"] == 29447
    assert rested["maker_view_net_cc"] == 29447 + 620
    assert taken["maker_view_net_cc"] == 29447, "a sell that took the bid paid the taker fee in every view"
    with pytest.raises(StandingsError, match="has rested None"):
        _standings([*FIXTURE, _fill(W2, "coin", K2, "sell", "yes", 1, "0.5100", 10)])


def test_skips_while_the_stake_is_high_count_skipped_windows_whose_ladder_said_40_or_more():
    events = [*_ladder_window("m15:20261203T0015Z", "m15", 0, 15, "KL-1", "no", bet=10)]
    for index, (stake, reason) in enumerate(((40, "book too thin"), (39, "price over gate"), (80, "no signal"))):
        window, ticker = f"m15:20261203T0{index + 1}30Z", f"KL-S{index}"
        events += [_open(window, "m15", 60 * (index + 1) + 15, 60 * (index + 1) + 30, ticker),
                   {**_skip(window, "ladder", reason), "ladder_contracts": stake}, _settle(window, ticker, "yes")]
    row = standings(events, [LADDER], says={"ladder": "Ladder."}, target=100)["tables"]["overall"][0]
    assert (row["skips"], row["skips_while_stake_high"]) == (3, 2)
    with pytest.raises(StandingsError, match="has ladder_contracts 0"):
        standings([*events, {**_skip("m15:20261203T0015Z", "ladder", "stale"), "ladder_contracts": 0}], [LADDER],
                  says={"ladder": "Ladder."}, target=100)


def test_stale_ladder_bets_count_entries_decided_with_own_windows_closed_but_unscored():
    events = []
    for index, unscored in enumerate((0, 1, 2)):
        window, ticker = f"m15:20261203T0{index}15Z", f"KL-U{index}"
        decision = f"{window}|ladder|decision|0"
        events += [_open(window, "m15", 60 * index, 60 * index + 15, ticker),
                   {"id": decision, "kind": "decision", "window": window, "strategy": "ladder", "ticker": ticker,
                    "action": "buy", "side": "yes", "contracts": 10, "price": "0.5000", "why": "entry",
                    "tick_ts_ms": T0, "state": {"at_cap": False}, "unscored_own_windows": unscored},
                   {**_fill(window, "ladder", ticker, "buy", "yes", 10, "0.5000", 1750), "decision": decision},
                   _settle(window, ticker, "yes")]
    row = standings(events, [LADDER], says={"ladder": "Ladder."}, target=100)["tables"]["overall"][0]
    assert (row["trades"], row["stale_ladder_bets"]) == (3, 2)


def test_peak_hourly_exposure_adds_the_quarter_stakes_open_beside_the_hourly_one():
    hour, q1, q2, q3 = "hourly:20261203T0100Z", "m15:20261203T0015Z", "m15:20261203T0030Z", "m15:20261203T0045Z"
    events = [_open(hour, "hourly", 0, 60, "KH"), _open(q1, "m15", 0, 15, "K1"), _open(q2, "m15", 15, 30, "K2"),
              _open(q3, "m15", 30, 45, "K3"),
              _at(_fill(q1, "alpha", "K1", "buy", "yes", 10, "0.5000", 1750), 3),
              _at(_fill(hour, "alpha", "KH", "buy", "yes", 10, "0.5000", 1750), 5),
              # fee ceil(0.07 x 20 x 0.40 x 0.60 x 10000) = 3360
              _at(_fill(q2, "alpha", "K2", "buy", "yes", 20, "0.4000", 3360), 18),
              {**_at(_fill(hour, "alpha", "KH", "sell", "yes", 10, "0.6000", 1680, why="take_profit"), 25),
               "rested": True},
              _at(_fill(q3, "alpha", "K3", "buy", "yes", 40, "0.5000", 7000), 33),
              *(_settle(window, ticker, "yes") for window, ticker in ((hour, "KH"), (q1, "K1"), (q2, "K2"),
                                                                     (q3, "K3")))]
    rows = _by_id(_standings(events)["tables"]["overall"])
    # minute 18: the hourly 10 (51750) beside the second quarter's 20 (83360); the 40 at minute 33 comes after
    # the hourly position was sold, and the first quarter closed at minute 15
    assert (rows["alpha"]["peak_hourly_exposure"], rows["alpha"]["peak_hourly_exposure_cc"]) == (30, 135110)
    m15 = _by_id(_standings(events)["tables"]["m15"])["alpha"]
    assert (m15["peak_hourly_exposure"], m15["peak_hourly_exposure_cc"]) == (None, None)
