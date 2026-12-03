"""Cup standings against a hand-computed fixture.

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

Hours (UTC, by window open): W1 and W2 in hour 0, W3 and W4 in hour 1, so each 90% interval over two
equally likely blocks is [mean of the worse hour, mean of the better hour].
"""
from __future__ import annotations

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
    _fill(W2, "alpha", K2, "sell", "yes", 10, "0.4800", 1748, why="take_profit"),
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


def _row(rank, rule_id, family, control, **numbers):
    return {"rank": rank, "id": rule_id, "owner": {"alpha": "GM", "beta": "probe", "coin": "control"}[rule_id],
            "says": SAYS[rule_id], "family": family, "control": control, **numbers}


ALPHA_OVERALL = _row(1, "alpha", "both", False, windows=4, trades=3, wins=2, losses=1, skips=1,
                     skip_reasons={"price ran": 1}, net_cc=11422, net_per_contract_cc=285.55, fees_cc=6578,
                     maker_view_net_cc=13170, saved_cc=21446, ci90=[-1573.5, 2144.6], max_stake=10,
                     worst_run_cc=-31470)
BETA = _row(2, "beta", "m15", False, windows=2, trades=2, wins=1, losses=1, skips=0, skip_reasons={},
            net_cc=72218, net_per_contract_cc=-12.09, fees_cc=9782, maker_view_net_cc=72218, saved_cc=0,
            ci90=[-12.09, -12.09], max_stake=40, worst_run_cc=-73185)
COIN_OVERALL = _row(3, "coin", "both", True, windows=4, trades=3, wins=1, losses=2, skips=1,
                    skip_reasons={"no line": 1, "stale": 1}, net_cc=-24620, net_per_contract_cc=-615.5,
                    fees_cc=4620, maker_view_net_cc=-24620, saved_cc=0, ci90=[-1056.0, -175.0], max_stake=10,
                    worst_run_cc=-72870)
ALPHA_M15 = _row(1, "alpha", "both", False, windows=3, trades=3, wins=2, losses=1, skips=0, skip_reasons={},
                 net_cc=11422, net_per_contract_cc=380.73, fees_cc=6578, maker_view_net_cc=13170, saved_cc=21446,
                 ci90=[-3147.0, 2144.6], max_stake=10, worst_run_cc=-31470)
COIN_M15 = _row(3, "coin", "both", True, windows=3, trades=2, wins=1, losses=1, skips=1,
                skip_reasons={"no line": 1, "stale": 1}, net_cc=-3500, net_per_contract_cc=-116.67, fees_cc=3500,
                maker_view_net_cc=-3500, saved_cc=0, ci90=[-175.0, 0.0], max_stake=10, worst_run_cc=-51750)
ALPHA_HOURLY = _row(1, "alpha", "both", False, windows=1, trades=0, wins=0, losses=0, skips=1,
                    skip_reasons={"price ran": 1}, net_cc=0, net_per_contract_cc=0.0, fees_cc=0,
                    maker_view_net_cc=0, saved_cc=0, ci90=[0.0, 0.0], max_stake=0, worst_run_cc=0)
COIN_HOURLY = _row(2, "coin", "both", True, windows=1, trades=1, wins=0, losses=1, skips=0, skip_reasons={},
                   net_cc=-21120, net_per_contract_cc=-2112.0, fees_cc=1120, maker_view_net_cc=-21120, saved_cc=0,
                   ci90=[-2112.0, -2112.0], max_stake=10, worst_run_cc=-21120)


def _standings(events, rules=RULES, target=100):
    return standings(events, rules, says=SAYS, target=target)


def test_every_row_number_matches_the_hand_computation():
    result = _standings(FIXTURE)

    assert result["tables"]["overall"] == [ALPHA_OVERALL, BETA, COIN_OVERALL]
    assert result["tables"]["m15"] == [ALPHA_M15, BETA, COIN_M15]
    assert result["tables"]["hourly"] == [ALPHA_HOURLY, COIN_HOURLY]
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
    beta = next(row for row in _standings(unvoided)["tables"]["overall"] if row["id"] == "beta")
    assert (beta["windows"], beta["net_cc"]) == (3, 72218 + 100000 - 50000 - 1750)


def test_an_unsettled_window_is_excluded_until_it_settles():
    alpha = _standings([*FIXTURE, _settle(W6, K6, "yes")])["tables"]["overall"][0]
    assert (alpha["windows"], alpha["net_cc"]) == (5, 11422 + 100000 - 55000 - 1733)


def test_a_window_counts_only_once_every_held_ticker_has_settled():
    legs = [_open("hourly:20261203T0400Z", "hourly", 180, 240, "KXD-A"),
            _fill("hourly:20261203T0400Z", "alpha", "KXD-A", "buy", "yes", 10, "0.5000", 1750),
            _fill("hourly:20261203T0400Z", "alpha", "KXD-B", "buy", "yes", 10, "0.5000", 1750),
            _settle("hourly:20261203T0400Z", "KXD-A", "yes")]
    hourly = {row["id"]: row for row in _standings(legs)["tables"]["hourly"]}
    assert (hourly["alpha"]["windows"], hourly["coin"]["windows"]) == (0, 1)
    assert hourly["alpha"]["net_per_contract_cc"] is None and hourly["alpha"]["ci90"] is None
    assert hourly["alpha"]["rank"] == 2

    settled = _standings([*legs, _settle("hourly:20261203T0400Z", "KXD-B", "no")])["tables"]["hourly"]
    alpha = next(row for row in settled if row["id"] == "alpha")
    assert (alpha["windows"], alpha["net_cc"], alpha["max_stake"]) == (1, 100000 - 100000 - 3500, 20)


def test_saved_share_floors_each_winning_window_and_maker_view_drops_exit_fees():
    window = "m15:20261203T0315Z"
    events = [_open(window, "m15", 180, 195, "KX-0315"),
              _fill(window, "alpha", "KX-0315", "buy", "yes", 10, "0.5500", 1733),
              _fill(window, "alpha", "KX-0315", "sell", "yes", 4, "0.6700", 620, why="take_profit"),
              _settle(window, "KX-0315", "yes")]
    alpha = _standings(events)["tables"]["overall"][0]
    net = -55000 - 1733 + 4 * 6700 - 620 + 6 * 10000
    assert net == 29447
    assert alpha["net_cc"] == net
    assert alpha["saved_cc"] == 14723
    assert alpha["maker_view_net_cc"] == net + 620
    assert alpha["fees_cc"] == 1733 + 620


def test_the_same_event_id_twice_counts_once_and_the_store_round_trip_scores_the_same(tmp_path):
    store = CupStore(cup_dir(tmp_path), 1, clock=lambda: T0,
                     disk_usage=lambda path: SimpleNamespace(free=10 * 1024 ** 3))
    for event in FIXTURE:
        store.append(event)
    restarted = CupStore(cup_dir(tmp_path), 2, clock=lambda: T0 + MINUTE,
                         disk_usage=lambda path: SimpleNamespace(free=10 * 1024 ** 3))
    for event in FIXTURE:
        restarted.append(event)

    stored = store.events()
    assert len(stored) == len(FIXTURE)
    assert _standings(stored) == _standings(FIXTURE)
    assert _standings([*stored, *stored]) == _standings(FIXTURE)


def test_the_bootstrap_is_deterministic():
    assert _standings(FIXTURE) == _standings(FIXTURE)

    blocks = [[float(value) for value in range(hour, hour + 4)] for hour in range(0, 60, 3)]
    first = block_bootstrap(blocks, level=0.90)
    assert first == block_bootstrap(blocks, level=0.90)
    assert first != block_bootstrap(blocks, level=0.90, seed=7)
    low, high = first
    assert low < sum(map(sum, blocks)) / 80 < high
    assert block_bootstrap([[2.5, 4.5]], level=0.99) == (3.5, 3.5)
    assert block_bootstrap([[], []], level=0.90) is None
    assert BOOTSTRAP_RESAMPLES == 2000


def test_the_verdict_waits_for_the_target():
    result = _standings(FIXTURE)
    assert result["verdict"] == {"state": "running", "text": "No winner yet: 4 of 100 windows", "leader": None}
    assert result["verdicts"]["m15"] == result["verdict"]
    assert result["verdicts"]["hourly"] == {
        "state": "running", "leader": None,
        "text": "No winner yet: 4 of 100 windows; the hourly table has 1 window and needs 50 for a verdict"}


def _hundred_windows(alpha_side, settle_of):
    events = []
    for i in range(100):
        window, ticker = f"m15:w{i:03d}", f"KX-{i:03d}"
        events += [_open(window, "m15", 15 * i, 15 * i + 15, ticker),
                   _fill(window, "alpha", ticker, "buy", alpha_side, 10, "0.5000", 1750),
                   _fill(window, "coin", ticker, "buy", "yes", 10, "0.5000", 1750),
                   _settle(window, ticker, settle_of(i))]
    return events


def test_after_the_target_a_leader_must_clear_the_best_control():
    result = _standings(_hundred_windows("no", lambda i: "no"))

    assert result["valid_windows"] == 100
    assert [(row["id"], row["net_per_contract_cc"]) for row in result["tables"]["overall"]] == [
        ("alpha", 4825.0), ("beta", 0.0), ("coin", -5175.0)]
    assert result["verdict"] == {
        "state": "leader", "leader": "alpha",
        "text": "alpha leads: it beat the best control, coin, by 100.00 cents per contract per window "
                "(99% range 100.00 to 100.00)"}
    assert result["verdicts"]["hourly"] == {
        "state": "no_winner", "leader": None, "text": "No verdict: the hourly table has 0 windows and needs 50"}


def test_after_the_target_a_rule_no_better_than_the_control_is_not_a_winner():
    result = _standings(_hundred_windows("yes", lambda i: "yes" if i % 2 else "no"))

    overall = result["tables"]["overall"]
    assert [(row["id"], row["net_per_contract_cc"]) for row in overall] == [
        ("beta", 0.0), ("alpha", -175.0), ("coin", -175.0)]
    assert overall[0]["skip_reasons"] == {"no reason logged": 100}
    assert result["verdict"] == {
        "state": "no_winner", "leader": None,
        "text": "No winner: the top rule, alpha, is not distinguishable from the controls "
                "(against coin: 99% range 0.00 to 0.00 cents per contract per window)"}


def test_events_that_would_lose_or_double_count_are_refused():
    with pytest.raises(StandingsError, match="settled both yes and no"):
        _standings([*FIXTURE, _settle(W1, K1, "no")])
    with pytest.raises(StandingsError, match="sells 20 yes of KX-0030"):
        _standings([*FIXTURE, _fill(W2, "coin", K2, "sell", "yes", 20, "0.5100", 10)])
    with pytest.raises(StandingsError, match="not one of the cup's rules"):
        _standings([*FIXTURE, _fill(W1, "ghost", K1, "buy", "yes", 1, "0.5000", 18)])
    with pytest.raises(StandingsError, match="never opened"):
        _standings([*FIXTURE, _settle("m15:20261203T0900Z", "KX-0900", "yes")])
    with pytest.raises(StandingsError, match="beta traded hourly:20261203T0200Z"):
        _standings([*FIXTURE, _fill(W4, "beta", K4, "buy", "yes", 10, "0.2000", 1120)])
    with pytest.raises(StandingsError, match="price"):
        _standings([*FIXTURE, _fill(W1, "coin", K1, "buy", "yes", 10, "0.50005", 1750)])
