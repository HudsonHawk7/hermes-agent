"""Contestant rules: the frozen list validates, the 20 old rules decide as the old scorer did, every rule reads as
one plain sentence, and a bad rule names its problem."""
import copy
import hashlib
import json
from decimal import Decimal

import pytest

from plugins.kalshi_desk.cup import engine, rules, windows
from plugins.kalshi_desk.cup.types import Known, Tick

D = Decimal

# The old contest's rules.json, in its order, as data (the old file stays read-only where it lives).
OLD_RULES = [
    {"when": "t20", "side": "lead", "min_price": 80},
    {"when": "t20", "side": "lead", "min_price": 70},
    {"when": "t720", "side": "above", "min_gap": 10},
    {"when": "t720", "side": "above", "min_gap": 33},
    {"when": "t720", "side": "above", "min_gap": 10, "stake_plan": {"base": 10, "cap": 80}},
    {"when": "t720", "side": "above", "min_gap": 33, "stake_plan": {"base": 10, "cap": 80}},
    {"when": "t720", "side": "above", "min_gap": 10, "same_as_last": True},
    {"when": "t20", "side": "flip", "salt": "tourney-2026-12"},
    {"when": "t20", "side": "yes"},
    {"when": "t20", "side": "no"},
    {"when": "t720", "side": "lead"},
    {"when": "t20", "side": "trail", "max_price": 25},
    {"when": "t720", "side": "lead", "min_price": 80},
    {"when": "t720", "side": "lead", "min_price": 80},
    {"when": "t720", "side": "lead", "min_price": 85},
    {"when": "t720", "side": "lead", "min_price": 90},
    {"when": "t720", "side": "lead", "min_price": 95},
    {"when": "t720", "side": "trail", "max_price": 10},
    {"when": "t720", "side": "above", "min_gap": 33, "min_price": 85},
    {"when": "t20", "side": "lead", "min_gap": 75, "max_price": 95},
]


def translate(rule_id, owner, old):
    """CUP-BUILD's one-to-one translation, written out independently of rules_default.json."""
    when = []
    gap = {key: old[name] for key, name in (("min", "min_gap"), ("max", "max_gap")) if name in old}
    if gap:
        when.append({"f": "gap_usd", **gap})
    ask = {key: old[name] for key, name in (("min", "min_price"), ("max", "max_price")) if name in old}
    if ask:
        when.append({"f": "ask_c", **ask})
    if old.get("same_as_last"):
        when.append({"f": "last_result", "is": "chosen"})
    at = {"left_frac": 0.8} if old["when"] == "t720" else {"left_s": int(old["when"][1:])}
    entry = {"at": at, "side": old["side"]}
    if "salt" in old:
        entry["salt"] = old["salt"]
    entry["when"] = when
    sizing = {"contracts": 10}
    if "stake_plan" in old:
        sizing = {"contracts": old["stake_plan"]["base"], "after_loss": {"mult": 2, "cap": old["stake_plan"]["cap"]}}
    return {"schema": 1, "id": rule_id, "owner": owner, "control": rule_id.startswith("control-"),
            "family": "both", "market": {"hourly": "strike_nearest_spot"}, "entry": entry, "exits": [],
            "sizing": sizing}


DEFAULTS = rules.load_default()
BY_ID = {rule["id"]: rule for rule in DEFAULTS}


def test_every_default_rule_validates_and_ids_are_unique():
    assert len(DEFAULTS) == 33
    assert len(BY_ID) == 33
    for rule in DEFAULTS:
        assert rules.validate(rule) == [], rule["id"]


def test_the_first_20_are_the_old_rules_translated_one_to_one():
    for rule, old in zip(DEFAULTS[:20], OLD_RULES, strict=True):
        assert rule == translate(rule["id"], rule["owner"], old)


def test_owners_follow_the_id_prefix_and_controls_are_flagged():
    owners = {}
    for rule in DEFAULTS:
        prefix = rule["id"].split("-")[0]
        owners.setdefault(prefix, set()).add(rule["owner"])
    assert all(len(found) == 1 for found in owners.values()), owners
    assert owners["gm"] == {"GM"} and owners["control"] == {"control"} and owners["probe"] == {"probe"}
    controls = sorted(rule["id"] for rule in DEFAULTS if rule["control"])
    assert controls == ["control-always-no", "control-always-yes", "control-coinflip", "control-coinflip-ladder-a",
                        "control-fade-the-leader", "control-lead-early-no-gate", "gm-blackjack-flat-early",
                        "gm-blackjack-flat-wait", "gm-hold-three-brackets"]


def test_the_six_owner_ideas_are_written_as_the_build_rulings_say():
    early = BY_ID["gm-early-signal-v1"]
    assert BY_ID["gm-early-signal-save-half"] == dict(early, id="gm-early-signal-save-half",
                                                      bank={"save_share": 0.5})
    assert BY_ID["gm-early-signal-grow-slowly"] == dict(
        early, id="gm-early-signal-grow-slowly",
        sizing={"contracts": 10, "grow": {"after_wins": 3, "add": 2, "ceiling": 20}})
    with_stop = BY_ID["gm-take-profit-with-late-stop"]
    assert with_stop["exits"][1] == {"kind": "stop_ladder", "from_left_frac": 0.25, "bid_below_c": 40,
                                     "start_pct": 90, "step_pct": 10, "every_s": 60}
    assert BY_ID["gm-take-profit-buy-back"] == dict(with_stop, id="gm-take-profit-buy-back",
                                                    exits=with_stop["exits"][:1])
    hold = BY_ID["gm-hold-three-brackets"]
    assert hold["exits"] == [] and hold["market"] == {"hourly": "brackets_around_spot"} and "bank" not in hold
    jump = BY_ID["gm-late-jump-in"]
    assert jump["entry"] == {"at": {"scan": {"from_left_frac": 0.25, "to_left_s": 20}}, "side": "lead",
                             "when": [{"f": "ask_c", "min": 80}]}


def test_the_blackjack_four_and_their_luck_controls_are_written_as_the_combo_spec_says():
    early = BY_ID["gm-blackjack-a-early"]
    assert early == {
        "schema": 1, "id": "gm-blackjack-a-early", "owner": "GM", "control": False, "family": "both",
        "market": {"hourly": "strike_nearest_spot"},
        "entry": {"at": {"left_frac": 0.8}, "side": "above", "when": [{"f": "gap_usd", "min": 10}]},
        "hourly_entry": {"at": {"left_s": 3300}, "side": "follow_m15", "follow_m15": {"use": "first"},
                         "when": [{"f": "ask_c", "min": 40, "max": 70}]},
        "exits": [], "sizing": {"contracts": 10, "double_press": {"mult": 2, "win_pct": 25, "press": "base",
                                                                   "cap": 80}},
        "bank": {"save_share": 0.5}}
    wait_entry = {"at": {"left_s": 1200}, "side": "follow_m15",
                  "follow_m15": {"use": "majority", "of_first": 3, "min_calls": 2},
                  "when": [{"f": "ask_c", "min": 40, "max": 80}]}
    assert BY_ID["gm-blackjack-a-wait"] == dict(early, id="gm-blackjack-a-wait", hourly_entry=wait_entry)
    press_bet = {"contracts": 10, "double_press": {"mult": 2, "win_pct": 25, "press": "bet", "cap": 80}}
    assert BY_ID["gm-blackjack-b-early"] == dict(early, id="gm-blackjack-b-early", sizing=press_bet)
    assert BY_ID["gm-blackjack-b-wait"] == dict(early, id="gm-blackjack-b-wait", hourly_entry=wait_entry,
                                                sizing=press_bet)
    # The luck controls change one thing each: flat size, or a coin in place of the signal.
    assert BY_ID["gm-blackjack-flat-early"] == dict(early, id="gm-blackjack-flat-early", control=True,
                                                    sizing={"contracts": 10})
    assert BY_ID["gm-blackjack-flat-wait"] == dict(early, id="gm-blackjack-flat-wait", control=True,
                                                   hourly_entry=wait_entry, sizing={"contracts": 10})
    coin = BY_ID["control-coinflip-ladder-a"]
    assert coin == dict(early, id="control-coinflip-ladder-a", owner="control", control=True,
                        entry={"at": {"left_frac": 0.8}, "side": "flip", "salt": coin["entry"]["salt"], "when": []})
    assert coin["entry"]["salt"] != BY_ID["control-coinflip"]["entry"]["salt"], "a second, independent coin"


# ---- parity with the old scorer ----

def old_decide(old, quote, ticker, last):
    """score.py `decide()` plus its `same_as_last` check, ported for this table. Prices in cents."""
    yes_ask, no_ask, spot, strike = quote["yes_ask"], quote["no_ask"], quote["spot"], quote["strike"]
    side = old["side"]
    if side == "lead":
        side = "yes" if yes_ask > no_ask else "no"
    elif side == "trail":
        side = "yes" if yes_ask < no_ask else "no"
    elif side == "above":
        side = "yes" if spot > strike else "no"
    elif side == "flip":
        digest = hashlib.sha256((old.get("salt", "") + ticker).encode()).hexdigest()
        side = "yes" if int(digest[:8], 16) % 2 == 0 else "no"
    price = yes_ask if side == "yes" else no_ask
    if not 1 <= price <= 99:
        return None, "empty book"
    if old.get("min_gap") is not None or old.get("max_gap") is not None:
        gap = (spot - strike) if side == "yes" else (strike - spot)
        if old.get("min_gap") is not None and gap < old["min_gap"]:
            return None, "gap too small"
        if old.get("max_gap") is not None and gap > old["max_gap"]:
            return None, "gap too big"
    if old.get("min_price") is not None and price < old["min_price"]:
        return None, "price under gate"
    if old.get("max_price") is not None and price > old["max_price"]:
        return None, "price over gate"
    if old.get("same_as_last") and last and side != last:
        return None, "not a repeat"
    return side, price


def old_outcome(old, fixture):
    side, detail = old_decide(old, fixture, TICKER, fixture["last"])
    if side is None:
        return None, detail
    cents = (100 - detail) * 10 if side == fixture["result"] else -detail * 10
    return side, cents * 100


TICKER = "KXBTC15M-26DEC031500-00"
FIXTURES = {
    "A": dict(yes_ask=90, no_ask=11, spot=D("60100"), strike=D("60000"), result="yes", last="yes"),
    "B": dict(yes_ask=8, no_ask=93, spot=D("59950"), strike=D("60000"), result="no", last="yes"),
    "C": dict(yes_ask=55, no_ask=46, spot=D("60020"), strike=D("60000"), result="no", last="yes"),
    "D": dict(yes_ask=97, no_ask=4, spot=D("60200"), strike=D("60000"), result="yes", last="no"),
    "E": dict(yes_ask=100, no_ask=1, spot=D("60300"), strike=D("60000"), result="yes", last="yes"),
    "F": dict(yes_ask=50, no_ask=50, spot=D("60000"), strike=D("60000"), result="yes", last="no"),
    "G": dict(yes_ask=1, no_ask=99, spot=D("59000"), strike=D("60000"), result="no", last="no"),
    "H": dict(yes_ask=24, no_ask=77, spot=D("59990"), strike=D("60000"), result="yes", last="no"),
}

# Hand-checked against score.py for two fixtures, so the port above is pinned too. The coin toss (index 7) is
# left to the shared hash formula.
WIN, LOSE_11, LOSE_77, WIN_76 = ("yes", 10000), ("no", -11000), ("no", -77000), ("yes", 76000)
ANCHORS = {
    "A": [WIN, WIN, WIN, WIN, WIN, WIN, WIN, None, WIN, LOSE_11, WIN, LOSE_11, WIN, WIN, WIN, WIN,
          (None, "price under gate"), (None, "price over gate"), WIN, WIN],
    "H": [(None, "price under gate"), LOSE_77, LOSE_77, (None, "gap too small"), LOSE_77, (None, "gap too small"),
          LOSE_77, None, WIN_76, LOSE_77, LOSE_77, WIN_76, (None, "price under gate"), (None, "price under gate"),
          (None, "price under gate"), (None, "price under gate"), (None, "price under gate"),
          (None, "price over gate"), (None, "gap too small"), (None, "gap too small")],
}


@pytest.mark.parametrize("name", sorted(ANCHORS))
def test_the_ported_old_scorer_matches_the_hand_checked_anchors(name):
    for index, (old, want) in enumerate(zip(OLD_RULES, ANCHORS[name], strict=True)):
        if want is not None:
            assert old_outcome(old, FIXTURES[name]) == want, (name, index)


def _tick(window, left_s, fixture):
    def cents(value):
        return D(value) / 100

    def bid(value):
        return max(cents(value) - D("0.01"), D(0))

    return Tick(ts_ms=window.closes_ms - left_s * 1000, left_s=float(left_s), ticker=TICKER,
                yes_bid=bid(fixture["yes_ask"]), yes_ask=cents(fixture["yes_ask"]), no_bid=bid(fixture["no_ask"]),
                no_ask=cents(fixture["no_ask"]), yes_bid_size=D(1000), yes_ask_size=D(1000), no_bid_size=D(1000),
                no_ask_size=D(1000), quote_age_ms=150, spot=fixture["spot"], spot_age_ms=150,
                line=fixture["strike"])


def run_engine(contestants, fixture):
    """One 15-minute window whose quote holds still: each rule decides at its own mark and fills a second later."""
    window = windows.m15_window({"ticker": TICKER, "close_time": "2026-12-03T15:00:00Z",
                                 "line": str(fixture["strike"]), "strike_type": "greater_or_equal"})
    known = Known(rate=D("0.07"), last_result=fixture["last"], family="m15",
                  results={r["id"]: () for r in contestants})
    states, events = {}, []
    for rule in contestants:
        states[rule["id"]], more = engine.start(rule, window, window.opens_ms)
        events += more
    for left in (720, 719, 20, 19):
        states, more = engine.advance(window, contestants, states, {TICKER: _tick(window, left, fixture)}, known)
        events += more
    for rule in contestants:
        states[rule["id"]], more = engine.finish(rule, states[rule["id"]], window, window.closes_ms)
        events += more
    settle = {"kind": "settle", "window": window.id, "ticker": TICKER, "result": fixture["result"]}
    outcome = {}
    for rule in contestants:
        mine = [e for e in events if e.get("strategy") == rule["id"]]
        skips = [e["reason"] for e in mine if e["kind"] == "skip"]
        buys = [e for e in mine if e["kind"] == "decision"]
        if skips:
            assert not buys, rule["id"]
            outcome[rule["id"]] = (None, skips[0])
        else:
            assert len(buys) == 1, rule["id"]
            fills_seen = [e for e in mine if e["kind"] == "fill"]
            outcome[rule["id"]] = (buys[0]["side"], engine.score_window(fills_seen, [settle], view="gross"))
    return outcome


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_each_old_rule_decides_as_score_py_did(name):
    fixture = FIXTURES[name]
    got = run_engine(DEFAULTS[:20], fixture)
    for rule, old in zip(DEFAULTS[:20], OLD_RULES, strict=True):
        assert got[rule["id"]] == old_outcome(old, fixture), (name, rule["id"])


def test_repeat_last_skips_when_no_result_is_known_yet():
    # The one deliberate change from score.py, which traded the first window with no history: a rule that repeats
    # the last result has nothing to repeat until one is known.
    fixture = dict(FIXTURES["A"], last=None)
    assert run_engine([BY_ID["gm-repeat-last-boundary"]], fixture) == {
        "gm-repeat-last-boundary": (None, "no last result")}


# ---- one plain sentence ----

NEAREST = ("(on an hourly market, only the one strike nearest the Bitcoin price at the start of the hour, the lower "
           "one on a tie)")
SAYS = {
    "gm-early-signal-v1":
        "3 minutes into a 15-minute market (12 minutes into an hourly one), buy 10 contracts of YES if Bitcoin is "
        f"above the price to beat or NO if it is below {NEAREST}, only when Bitcoin is at least $10 past the price "
        "to beat on the chosen side, and hold to the end.",
    "control-coinflip":
        "20 seconds before a 15-minute or hourly market closes, buy 10 contracts of YES or NO by a fixed coin toss "
        f"{NEAREST}, and hold to the end.",
    "probe-gap33-price85":
        "3 minutes into a 15-minute market (12 minutes into an hourly one), buy 10 contracts of YES if Bitcoin is "
        f"above the price to beat or NO if it is below {NEAREST}, only when Bitcoin is at least $33 past the price "
        "to beat on the chosen side and the chosen side costs at least 85 cents, and hold to the end.",
    "control-fade-the-leader":
        f"20 seconds before a 15-minute or hourly market closes, buy 10 contracts of the side that costs less {NEAREST}, "
        "only when the chosen side costs at most 25 cents, and hold to the end.",
    "gm-double-or-nothing-v1":
        "3 minutes into a 15-minute market (12 minutes into an hourly one), buy 10 contracts of YES if Bitcoin is "
        f"above the price to beat or NO if it is below {NEAREST}, only when Bitcoin is at least $10 past the price "
        "to beat on the chosen side, doubling the contracts after each losing market up to 80 and going back to 10 "
        "after a win, and hold to the end.",
    "gm-take-profit-buy-back":
        "At the open of each 15-minute and hourly market, buy 10 contracts of the side that costs more on a "
        "15-minute market and 10 contracts of YES on the hourly price range Bitcoin is in at the open and on each "
        "range next to it, sell when the price is 20% above the latest buy price and buy back at or below the first "
        "price up to 3 times but never after half-time, and set aside half of each winning market's profit.",
    "gm-take-profit-with-late-stop":
        "At the open of each 15-minute and hourly market, buy 10 contracts of the side that costs more on a "
        "15-minute market and 10 contracts of YES on the hourly price range Bitcoin is in at the open and on each "
        "range next to it, sell when the price is 20% above the latest buy price and buy back at or below the first "
        "price up to 3 times but never after half-time, in the last quarter of the market, once its selling price "
        "is under 40 cents, cancel the take-profit sell, offer it at 90% of the price paid and lower the offer by "
        "10% of that price every minute until it sells, and set aside half of each winning market's profit.",
    "gm-hold-three-brackets":
        "At the open of each 15-minute and hourly market, buy 10 contracts of the side that costs more on a "
        "15-minute market and 10 contracts of YES on the hourly price range Bitcoin is in at the open and on each "
        "range next to it, and hold to the end.",
    "gm-late-jump-in":
        "Watching every second from 3 minutes 45 seconds before a 15-minute market closes (15 minutes before an "
        f"hourly one) until 20 seconds before the close, buy 10 contracts of the side that costs more {NEAREST}, as "
        "soon as the chosen side costs at least 80 cents, and hold to the end.",
    "gm-early-signal-save-half":
        "3 minutes into a 15-minute market (12 minutes into an hourly one), buy 10 contracts of YES if Bitcoin is "
        f"above the price to beat or NO if it is below {NEAREST}, only when Bitcoin is at least $10 past the price "
        "to beat on the chosen side, hold to the end, and set aside half of each winning market's profit.",
    "gm-early-signal-grow-slowly":
        "3 minutes into a 15-minute market (12 minutes into an hourly one), buy 10 contracts of YES if Bitcoin is "
        f"above the price to beat or NO if it is below {NEAREST}, only when Bitcoin is at least $10 past the price "
        "to beat on the chosen side, adding 2 contracts after every 3 wins in a row up to 20 and going back to 10 "
        "after a loss, and hold to the end.",
}


@pytest.mark.parametrize("rule_id", sorted(SAYS))
def test_says_snapshot(rule_id):
    assert rules.says(BY_ID[rule_id]) == SAYS[rule_id]


def test_says_names_the_one_hourly_strike_a_strike_rule_trades():
    for rule in DEFAULTS:
        text = rules.says(rule)
        strike = rule["market"]["hourly"] == "strike_nearest_spot"
        assert ("strike nearest the Bitcoin price at the start of the hour" in text) == strike, rule["id"]


def test_says_tells_that_the_late_stop_cancels_the_take_profit_and_the_target_follows_the_latest_buy():
    with_stop = rules.says(BY_ID["gm-take-profit-with-late-stop"])
    assert "cancel the take-profit sell" in with_stop
    assert "20% above the latest buy price" in with_stop
    assert "cancel" not in rules.says(BY_ID["gm-take-profit-buy-back"])


def _base(**changes):
    rule = {"schema": 1, "id": "varied", "owner": "test", "control": False, "family": "m15",
            "entry": {"at": {"open": True}, "side": "yes"}, "sizing": {"contracts": 1}}
    rule.update(changes)
    return rule


VARIED = [
    _base(),
    _base(family="hourly", entry={"at": {"left_s": 3599}, "side": "no"}),
    _base(family="hourly", entry={"at": {"left_frac": 0.5}, "side": "trail",
                                  "when": [{"f": "gap_usd", "max": 12.5}, {"f": "last_result", "is": "chosen"}]}),
    _base(entry={"at": {"scan": {"from_left_s": 300, "to_left_s": 0}}, "side": "above",
                 "when": [{"f": "ask_c", "min": 75, "max": 95.5}, {"f": "gap_usd", "min": 5, "max": 100}]}),
    _base(entry={"at": {"scan": {"from_left_s": 60, "to_left_s": 1}}, "side": "lead"}),
    _base(family="both", market={"hourly": "brackets_around_spot"},
          entry={"at": {"open": True}, "side": "yes", "m15_side": "flip", "salt": "s"},
          exits=[{"kind": "take_profit", "pct": 12.5, "rebuy": {"max": 1, "ask_lte": "entry",
                                                                "stop_after_left_frac": 0}}],
          sizing={"contracts": 3, "after_loss": {"mult": 3, "cap": 27}}, bank={"save_share": 1}),
    _base(family="hourly", market={"hourly": "brackets_around_spot"},
          exits=[{"kind": "stop_ladder", "from_left_s": 600, "bid_below_c": 35.5, "start_pct": 95,
                  "step_pct": 5, "every_s": 30}],
          sizing={"contracts": 2, "grow": {"after_wins": 1, "add": 1, "ceiling": 4}}, bank={"save_share": 0.3}),
    _base(exits=[{"kind": "take_profit", "pct": 50},
                 {"kind": "stop_ladder", "from_left_frac": 0.5, "bid_below_c": 20, "start_pct": 80, "step_pct": 20,
                  "every_s": 120}],
          sizing={"contracts": 5, "after_loss": {"mult": 4, "cap": 80}}, bank={"save_share": 0.25}),
    _base(entry={"at": {"left_frac": 0.1}, "side": "yes"},
          exits=[{"kind": "take_profit", "pct": 20, "rebuy": {"max": 2, "ask_lte": "entry",
                                                              "stop_after_left_frac": 0.4}},
                 {"kind": "stop_ladder", "from_left_frac": 0.2, "bid_below_c": 40, "start_pct": 90, "step_pct": 10,
                  "every_s": 90}]),
]


FOLLOWING = [
    _base(family="both", entry={"at": {"left_s": 870}, "side": "lead", "when": [{"f": "ask_c", "min": 60}]},
          hourly_entry={"at": {"left_frac": 0.25}, "side": "follow_m15",
                        "follow_m15": {"use": "majority", "of_first": 2, "min_calls": 2},
                        "when": [{"f": "ask_c", "max": 90}]},
          exits=[{"kind": "take_profit", "pct": 20}],
          sizing={"contracts": 4, "double_press": {"mult": 3, "win_pct": 10, "press": "bet", "cap": 50}}),
    _base(family="both", entry={"at": {"left_frac": 0.5}, "side": "yes"},
          hourly_entry={"at": {"left_s": 60}, "side": "follow_m15",
                        "follow_m15": {"use": "majority", "of_first": 3, "min_calls": 3}},
          sizing={"contracts": 2, "after_loss": {"mult": 2, "cap": 8}}, bank={"save_share": 0.25}),
]
ONE_SENTENCE_PRESS = _base(sizing={"contracts": 10, "double_press": {"mult": 2, "win_pct": 25, "press": "base",
                                                                     "cap": 80}})


def _check_plain(text):
    assert text[0].isupper() or text[0].isdigit()
    assert text.endswith(".")
    for jargon in ("_", "None", "t720", "t20", "frac", "{", "salt", "slot", "m15"):
        assert jargon not in text, (jargon, text)


@pytest.mark.parametrize("rule", [r for r in DEFAULTS if "hourly_entry" not in r] + VARIED + [ONE_SENTENCE_PRESS],
                         ids=lambda rule: rule["id"])
def test_says_renders_any_valid_rule_as_one_plain_sentence(rule):
    assert rules.validate(rule) == []
    text = rules.says(rule)
    _check_plain(text)
    assert text.count(". ") == 0
    assert "left" not in text


@pytest.mark.parametrize("rule", [r for r in DEFAULTS if "hourly_entry" in r] + FOLLOWING,
                         ids=lambda rule: rule["id"])
def test_says_tells_a_following_rule_in_a_few_short_plain_sentences(rule):
    assert rules.validate(rule) == []
    text = rules.says(rule)
    _check_plain(text)
    assert 4 <= text.count(". ") + 1 <= 9
    assert "strike nearest the Bitcoin price at the start of the hour" in text


def test_says_outputs_four_sentences():
    quarter = "Each quarter hour, bet the side Bitcoin is $10 past the line at minute 3."
    strike = "It trades the one strike nearest the Bitcoin price at the start of the hour (the lower one on a tie)."
    early = "For the hour, copy the first quarter's call at minute 5 if the price is 40 to 70 cents."
    wait = ("For the hour, at 20 minutes left follow the majority of the first three calls if the price is 40 to 80 "
            "cents. Skip a split or fewer than two calls.")
    double = "Start at 10 contracts. Double after a loss."
    press_base = "After a win, bank half the profit and make my base bet 25% bigger."
    press_bet = ("After a win, bank half the profit and make the bet I just made 25% bigger and keep it, never "
                 "snapping back.")
    cap = "Never bet more than 80 contracts."
    assert rules.says(BY_ID["gm-blackjack-a-early"]) == " ".join([quarter, early, strike, double, press_base, cap])
    assert rules.says(BY_ID["gm-blackjack-a-wait"]) == " ".join([quarter, wait, strike, double, press_base, cap])
    assert rules.says(BY_ID["gm-blackjack-b-early"]) == " ".join([quarter, early, strike, double, press_bet, cap])
    assert rules.says(BY_ID["gm-blackjack-b-wait"]) == " ".join([quarter, wait, strike, double, press_bet, cap])
    flat = "Bet 10 contracts every time. After a win, bank half the profit."
    assert rules.says(BY_ID["gm-blackjack-flat-early"]) == " ".join([quarter, early, strike, flat])
    assert rules.says(BY_ID["control-coinflip-ladder-a"]).startswith(
        "Each quarter hour at minute 3, buy YES or NO by a fixed coin toss. For the hour, copy")


def test_says_reads_other_following_rules_and_a_pressed_bet_plainly():
    assert rules.says(FOLLOWING[0]) == (
        "Each quarter hour 30 seconds in, buy the side that costs more, only when the chosen side costs at least 60 "
        "cents. For the hour, at 15 minutes left follow the majority of the first two calls if the price is at most "
        "90 cents. Skip a split or fewer than two calls. It trades the one strike nearest the Bitcoin price at the "
        "start of the hour (the lower one on a tie). Start at 4 contracts. Triple after a loss. After a win, make "
        "the bet I just made 10% bigger and keep it, never snapping back. Never bet more than 50 contracts. Sell "
        "when the price is up 20%.")
    assert rules.says(FOLLOWING[1]) == (
        "Each quarter hour 7 minutes 30 seconds in, buy YES. For the hour, at 1 minute left follow the majority of "
        "the first three calls. Skip fewer than three calls. It trades the one strike nearest the Bitcoin price at "
        "the start of the hour (the lower one on a tie). Start at 2 contracts, doubling the contracts after each "
        "losing market up to 8 and going back to 2 after a win. After a win, bank a quarter of the profit."), \
        "three calls out of three cannot split, so no split is mentioned"
    assert rules.says(ONE_SENTENCE_PRESS) == (
        "At the open of each 15-minute market, buy 10 contracts of YES, doubling the bet after each losing market "
        "and making the base bet 25% bigger after each win, never above 80 contracts, and hold to the end.")


def test_says_reads_the_varied_rules_plainly():
    assert rules.says(VARIED[1]) == ("59 minutes 59 seconds before an hourly market closes, buy 1 contract of NO "
                                     "on the one strike nearest the Bitcoin price at the start of the hour (the "
                                     "lower one on a tie), and hold to the end.")
    assert "strike" not in rules.says(VARIED[0]), "a 15-minute rule has no hourly strike to name"
    assert rules.says(VARIED[4]) == ("Watching every second from 1 minute before the close until 1 second before "
                                     "the close, buy 1 contract of the side that costs more at the first chance, "
                                     "and hold to the end.")
    assert rules.says(VARIED[6]).endswith(
        "in the last 10 minutes, once its selling price is under 35.5 cents, offer it at 95% of the price paid and "
        "lower the offer by 5% of that price every 30 seconds until it sells, and set aside 30% of each winning "
        "market's profit.")


# ---- invalid rules name the problem ----

def _mutated(change):
    rule = copy.deepcopy(BY_ID["gm-early-signal-v1"])
    change(rule)
    return rule


def _set(path, value):
    def change(rule):
        target = rule
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return change


INVALID = [
    (_set(["says"], "a sentence written by hand"), "unknown key 'says'"),
    (_set(["entry", "side"], "up"), "entry.side 'up' is not one of"),
    (lambda rule: rule.pop("sizing"), "the rule needs sizing"),
    (_set(["schema"], 2), "schema must be 1"),
    (_set(["id"], "GM Early"), "id must be lowercase"),
    (_set(["control"], "yes"), "control must be true or false"),
    (_set(["family"], "daily"), "family 'daily' is not one of"),
    (_set(["entry", "at"], {"left_s": 20, "left_frac": 0.8}), "exactly one of open, left_s, left_frac, scan"),
    (_set(["entry", "at"], {"left_frac": 0.3333}), "whole second"),
    (_set(["entry", "at"], {"left_s": 900}), "from 1 up to, not including, 900"),
    (_set(["entry", "at"], {"t720": True}), "unknown key 't720'"),
    (_set(["entry", "at"], {"scan": {"from_left_frac": 0.25, "to_left_s": 300}}), "start earlier"),
    (_set(["entry", "at"], {"scan": {"from_left_frac": 0.25, "to_left_s": 20, "every_s": 1}}), "unknown key"),
    (_set(["entry", "side"], "flip"), "non-empty entry.salt"),
    (_set(["entry", "salt"], "x"), "only used by a coin-toss side"),
    (_set(["entry", "m15_side"], "lead"), "m15_side only applies"),
    (_set(["entry", "when"], [{"f": "ask_c", "min": 90, "max": 80}]), "min is above its max"),
    (_set(["entry", "when"], [{"f": "ask_c", "min": 120}]), "from 0 to 100"),
    (_set(["entry", "when"], [{"f": "ask_c"}]), "needs a min or a max"),
    (_set(["entry", "when"], [{"f": "last_result", "is": "same"}]), "must be \"chosen\""),
    (_set(["entry", "when"], [{"f": "gap_usd", "min": 1}, {"f": "gap_usd", "min": 2}]), "repeats the gap_usd"),
    (_set(["entry", "when"], [{"f": "fair_value", "min": 1}]), "whose f is one of"),
    (_set(["sizing"], {"contracts": 10, "after_loss": {"mult": 2, "cap": 80},
                       "grow": {"after_wins": 3, "add": 2, "ceiling": 20}}),
     "at most one of after_loss, grow, double_press"),
    (_set(["entry", "side"], "follow_m15"), "follow_m15 is only for hourly_entry"),
    (_set(["sizing"], {"contracts": 10, "after_loss": {"mult": 2, "cap": 5}}), "tops out below"),
    (_set(["sizing"], {"contracts": 10, "after_loss": {"mult": 1, "cap": 80}}), "2 or more"),
    (_set(["sizing"], {"contracts": 0}), "sizing.contracts must be"),
    (_set(["exits"], [{"kind": "take_profit", "pct": 0}]), "pct must be a number above 0"),
    (_set(["exits"], [{"kind": "take_profit", "pct": 20, "rebuy": {"max": 3, "ask_lte": 0.5,
                                                                   "stop_after_left_frac": 0.5}}]),
     "ask_lte must be"),
    (_set(["exits"], [{"kind": "take_profit", "pct": 20}, {"kind": "take_profit", "pct": 30}]),
     "repeats the take_profit exit"),
    (_set(["exits"], [{"kind": "stop_ladder", "bid_below_c": 40, "start_pct": 90, "step_pct": 10,
                       "every_s": 60}]), "exactly one of from_left_frac, from_left_s"),
    (_set(["exits"], [{"kind": "fair_value"}]), "whose kind is one of"),
    (_set(["market"], {"hourly": "brackets_around_spot"}), "bought YES only"),
    (_set(["bank"], {"save_share": 0}), "bank.save_share must be a fraction"),
]


@pytest.mark.parametrize("change, problem", INVALID, ids=[want for _c, want in INVALID])
def test_an_invalid_rule_names_its_problem(change, problem):
    rule = _mutated(change)
    found = rules.validate(rule)
    assert any(problem in sentence for sentence in found), found
    with pytest.raises(ValueError, match="cannot describe an invalid rule"):
        rules.says(rule)


PRESS = {"mult": 2, "win_pct": 25, "press": "base", "cap": 80}


@pytest.mark.parametrize("sizing, problem", [
    ({"contracts": 10, "double_press": PRESS, "after_loss": {"mult": 2, "cap": 80}}, "at most one of"),
    ({"contracts": 10, "double_press": PRESS, "grow": {"after_wins": 3, "add": 2, "ceiling": 20}}, "at most one of"),
    ({"contracts": 10, "double_press": dict(PRESS, mult=1)}, "double_press.mult must be a whole number, 2 or more"),
    ({"contracts": 10, "double_press": dict(PRESS, mult=2.0)}, "double_press.mult must be a whole number"),
    ({"contracts": 10, "double_press": dict(PRESS, win_pct=0)}, "win_pct must be a whole number from 1 to 100"),
    ({"contracts": 10, "double_press": dict(PRESS, win_pct=101)}, "win_pct must be a whole number from 1 to 100"),
    ({"contracts": 10, "double_press": dict(PRESS, win_pct=12.5)}, "win_pct must be a whole number from 1 to 100"),
    ({"contracts": 10, "double_press": dict(PRESS, press="pot")}, "press must be one of base, bet"),
    ({"contracts": 10, "double_press": dict(PRESS, cap=9)}, "double_press tops out below sizing.contracts"),
    ({"contracts": 10, "double_press": dict(PRESS, cap=None)}, "double_press.cap must be a whole number"),
    ({"contracts": 10, "double_press": dict(PRESS, reset="never")}, "double_press has an unknown key 'reset'"),
    ({"contracts": 10, "double_press": [2, 25]}, "double_press must be an object"),
])
def test_double_press_validation_exclusive_and_ranges(sizing, problem):
    rule = dict(BY_ID["gm-blackjack-a-early"], sizing=sizing)
    found = rules.validate(rule)
    assert any(problem in sentence for sentence in found), found
    assert rules.validate(dict(rule, sizing={"contracts": 10, "double_press": dict(PRESS, cap=10, mult=3,
                                                                                   win_pct=100)})) == []


def _follower(name, **changes):
    rule = copy.deepcopy(BY_ID[name])
    for path, value in changes.items():
        target = rule
        keys = path.split(".")
        for key in keys[:-1]:
            target = target[key]
        if value is None:
            del target[keys[-1]]
        else:
            target[keys[-1]] = value
    return rule


FOLLOW_INVALID = [
    ({"family": "m15"}, "hourly_entry follows the rule's own 15-minute calls, so family must be both"),
    ({"family": "hourly"}, "hourly_entry follows the rule's own 15-minute calls, so family must be both"),
    ({"market": {"hourly": "brackets_around_spot"}}, "market.hourly cannot be brackets_around_spot"),
    ({"hourly_entry.at": {"open": True}}, "hourly_entry.at must hold exactly one of left_s, left_frac"),
    ({"hourly_entry.at": {"scan": {"from_left_s": 600, "to_left_s": 0}}}, "exactly one of left_s, left_frac"),
    ({"hourly_entry.at": {"left_s": 3600}}, "hourly_entry.at.left_s must be a whole number of seconds from 1"),
    ({"hourly_entry.at": {"left_frac": 0.33333}}, "hourly_entry.at.left_frac must land on a whole second"),
    ({"hourly_entry.side": "lead"}, "hourly_entry.side must be follow_m15"),
    ({"hourly_entry.follow_m15": None}, "needs hourly_entry.follow_m15 as an object"),
    ({"hourly_entry.follow_m15": {"use": "last"}}, "follow_m15.use must be one of first, majority"),
    ({"hourly_entry.follow_m15": {"use": "first", "of_first": 2}}, "follow_m15 has an unknown key 'of_first'"),
    ({"hourly_entry.follow_m15": {"use": "majority", "of_first": 5, "min_calls": 2}}, "of_first must be 2, 3 or 4"),
    ({"hourly_entry.follow_m15": {"use": "majority", "of_first": 1, "min_calls": 1}}, "of_first must be 2, 3 or 4"),
    ({"hourly_entry.follow_m15": {"use": "majority", "of_first": 3, "min_calls": 4}},
     "min_calls must be a whole number from 2 to of_first (3)"),
    ({"hourly_entry.follow_m15": {"use": "majority", "of_first": 3, "min_calls": 1}},
     "min_calls must be a whole number from 2 to of_first (3)"),
    ({"hourly_entry.when": [{"f": "gap_usd", "min": 10}]}, "hourly_entry.when[0] must be an object whose f is one "
                                                           "of ask_c"),
    ({"hourly_entry.when": [{"f": "ask_c", "min": 90, "max": 80}]}, "hourly_entry.when[0].min is above its max"),
    ({"hourly_entry.salt": "x"}, "hourly_entry has an unknown key 'salt'"),
    ({"hourly_entry": None, "entry.side": "follow_m15"}, "follow_m15 is only for hourly_entry"),
    ({"entry.at": {"scan": {"from_left_frac": 0.25, "to_left_s": 20}}},
     "with hourly_entry, entry.at must be left_s or left_frac"),
    ({"entry.at": {"open": True}}, "with hourly_entry, entry.at must be left_s or left_frac"),
    # The first quarter's call is decided 180 s in; the hour may read it from 210 s in.
    ({"hourly_entry.at": {"left_s": 3391}}, "decides 209 s into the hour, before the last call it reads can be "
                                            "known (210 s, with 30 s to fill)"),
]


@pytest.mark.parametrize("changes, problem", FOLLOW_INVALID, ids=[want[:50] for _c, want in FOLLOW_INVALID])
def test_follow_validation_timing_and_placement(changes, problem):
    found = rules.validate(_follower("gm-blackjack-a-early", **changes))
    assert any(problem in sentence for sentence in found), found


def test_follow_timing_boundaries_for_the_first_and_the_third_call():
    assert rules.validate(_follower("gm-blackjack-a-early", **{"hourly_entry.at": {"left_s": 3390}})) == []
    # The third quarter's call is decided 2 x 900 + 180 = 1980 s in, so the hour may read it from 2010 s in.
    assert rules.validate(_follower("gm-blackjack-a-wait", **{"hourly_entry.at": {"left_s": 1590}})) == []
    late = rules.validate(_follower("gm-blackjack-a-wait", **{"hourly_entry.at": {"left_s": 1591}}))
    assert any("decides 2009 s into the hour" in sentence and "(2010 s" in sentence for sentence in late), late
    # An entry 720 s before its quarter closes decides 180 s in, the same moment as left_frac 0.8.
    same = _follower("gm-blackjack-a-early", **{"entry.at": {"left_s": 720}, "hourly_entry.at": {"left_s": 3390}})
    assert rules.validate(same) == []
    early = _follower("gm-blackjack-a-early", **{"entry.at": {"left_s": 719}, "hourly_entry.at": {"left_s": 3390}})
    assert any("(211 s" in sentence for sentence in rules.validate(early))


def test_bracket_rules_are_checked_for_their_family_and_filters():
    bad_family = _base(family="m15", market={"hourly": "brackets_around_spot"})
    assert any("needs hourly windows" in p for p in rules.validate(bad_family))
    bad_filter = _base(family="hourly", market={"hourly": "brackets_around_spot"},
                       entry={"at": {"open": True}, "side": "yes", "when": [{"f": "gap_usd", "min": 5}]})
    assert any("no meaning on a price range" in p for p in rules.validate(bad_filter))
    assert rules.validate("not a rule") == ["a rule must be a JSON object"]


def test_rules_hash_is_canonical():
    digest = rules.rules_sha256(DEFAULTS)
    assert len(digest) == 64 and digest == rules.rules_sha256(rules.load_default())
    shuffled = [dict(reversed(list(rule.items()))) for rule in DEFAULTS]
    assert rules.rules_sha256(shuffled) == digest
    edited = copy.deepcopy(DEFAULTS)
    edited[0]["sizing"]["contracts"] = 11
    assert rules.rules_sha256(edited) != digest


def test_load_default_refuses_a_bad_or_repeated_rule(tmp_path, monkeypatch):
    path = tmp_path / "rules_default.json"
    path.write_text(json.dumps([BY_ID["control-always-yes"], BY_ID["control-always-yes"]]), encoding="utf-8")
    monkeypatch.setattr(rules, "DEFAULT_PATH", path)
    with pytest.raises(ValueError, match="control-always-yes: the id is used twice"):
        rules.load_default()
    path.write_text(json.dumps([dict(BY_ID["control-always-yes"], family="weekly")]), encoding="utf-8")
    with pytest.raises(ValueError, match="family 'weekly'"):
        rules.load_default()


def test_14_every_default_player_has_a_short_label_of_a_few_words_written_as_data():
    """The Contest widget draws each player on one line by its short label; the label is written by hand in
    rules_short.json, never cut from the sentence."""
    labels = rules.short_labels()
    ids = [rule["id"] for rule in rules.load_default()]
    assert sorted(labels) == sorted(ids), "one label for every default player and none for a player that is gone"
    for name in ids:
        label = labels[name]
        assert 0 < len(label) <= rules.SHORT_MAX, (name, label)
        assert len(label.split()) <= 9, (name, label)
        assert not rules.says(next(rule for rule in DEFAULTS if rule["id"] == name)).startswith(label), (
            f"{name}: the label is its own words, not the start of the sentence")
