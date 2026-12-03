"""Contestant rules (schema 1): validation, the frozen default list, its hash, and one plain sentence per rule."""
from __future__ import annotations

import hashlib
import json
import math
import re
from decimal import Decimal
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("rules_default.json")
# Each player's short label (a few words, at most SHORT_MAX characters), written by hand next to its sentence; the
# widget's one-line row shows it, never a sentence cut short.
SHORT_PATH = Path(__file__).with_name("rules_short.json")
SHORT_MAX = 60

M15_S = 900
HOURLY_S = 3600
FAMILY_VALUES = ("m15", "hourly", "both")
HOURLY_KINDS = ("strike_nearest_spot", "brackets_around_spot")
SIDE_VALUES = ("lead", "trail", "above", "yes", "no", "flip")
AT_KINDS = ("open", "left_s", "left_frac", "scan")
FILTER_KINDS = ("gap_usd", "ask_c", "last_result")
EXIT_KINDS = ("take_profit", "stop_ladder")
FOLLOW_SIDE = "follow_m15"
FOLLOW_USES = ("first", "majority")
PRESS_KINDS = ("base", "bet")
SIZING_PLANS = ("after_loss", "grow", "double_press")
# The hour's decision comes at least this long after the last 15-minute call it reads, so that call has filled.
FOLLOW_MARGIN_S = 30
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")

_TOP_KEYS = ("schema", "id", "owner", "control", "family", "market", "entry", "hourly_entry", "exits", "sizing",
             "bank")
_TOP_REQUIRED = ("schema", "id", "owner", "control", "family", "entry", "sizing")


def dec(value) -> Decimal:
    """A rule's JSON number as an exact Decimal (0.8 stays 0.8, not its binary neighbour)."""
    return Decimal(str(value))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _shortest_s(family):
    return HOURLY_S if family == "hourly" else M15_S


def _unknown(problems, where, obj, allowed):
    for key in obj:
        if key not in allowed:
            problems.append(f"{where} has an unknown key {key!r}")


def _whole_seconds_of(frac, family):
    lengths = (HOURLY_S,) if family == "hourly" else (M15_S, HOURLY_S)
    return all((dec(frac) * length) == (dec(frac) * length).to_integral_value() for length in lengths)


def _check_frac(problems, where, value, family, low_open=True):
    if not _number(value) or not (0 < value < 1 if low_open else 0 <= value < 1):
        bound = "above 0" if low_open else "0 or more"
        problems.append(f"{where} must be a fraction {bound} and under 1")
        return False
    if not _whole_seconds_of(value, family):
        problems.append(f"{where} must land on a whole second of every window length the rule trades")
        return False
    return True


def _check_seconds(problems, where, value, family, low=1):
    limit = _shortest_s(family)
    if not _whole(value) or not low <= value < limit:
        problems.append(f"{where} must be a whole number of seconds from {low} up to, not including, {limit}")
        return False
    return True


def _check_at(problems, at, family, where="entry.at", allowed=AT_KINDS):
    """True when `at` is valid."""
    if not isinstance(at, dict):
        problems.append(f"{where} must be an object")
        return False
    kinds = [key for key in at if key in allowed]
    _unknown(problems, where, at, allowed)
    if len(kinds) != 1:
        problems.append(f"{where} must hold exactly one of {', '.join(allowed)}")
        return False
    kind = kinds[0]
    if kind == "open" and at["open"] is not True:
        problems.append(f"{where}.open must be true")
        return False
    if kind == "left_s":
        return _check_seconds(problems, f"{where}.left_s", at["left_s"], family)
    if kind == "left_frac":
        return _check_frac(problems, f"{where}.left_frac", at["left_frac"], family)
    if kind == "scan":
        before = len(problems)
        _check_scan(problems, at["scan"], family)
        return len(problems) == before
    return True


def _check_scan(problems, scan, family):
    if not isinstance(scan, dict):
        problems.append("entry.at.scan must be an object")
        return
    _unknown(problems, "entry.at.scan", scan, ("from_left_frac", "from_left_s", "to_left_s"))
    starts = [key for key in ("from_left_frac", "from_left_s") if key in scan]
    if len(starts) != 1:
        problems.append("entry.at.scan must hold exactly one of from_left_frac, from_left_s")
        return
    if starts[0] == "from_left_frac":
        if not _check_frac(problems, "entry.at.scan.from_left_frac", scan["from_left_frac"], family):
            return
        start_s = dec(scan["from_left_frac"]) * _shortest_s(family)
    else:
        if not _check_seconds(problems, "entry.at.scan.from_left_s", scan["from_left_s"], family):
            return
        start_s = scan["from_left_s"]
    if "to_left_s" not in scan:
        problems.append("entry.at.scan needs to_left_s")
        return
    to = scan["to_left_s"]
    if not _whole(to) or to < 0:
        problems.append("entry.at.scan.to_left_s must be a whole number of seconds, 0 or more")
    elif to >= start_s:
        problems.append("entry.at.scan must start earlier (more time left) than it ends")


def _check_bounds(problems, where, item, low=None, high=None):
    _unknown(problems, where, item, ("f", "min", "max"))
    lo, hi = item.get("min"), item.get("max")
    for name, value in (("min", lo), ("max", hi)):
        if value is not None and not _number(value):
            problems.append(f"{where}.{name} must be a number or null")
            return
        if value is not None and ((low is not None and value < low) or (high is not None and value > high)):
            problems.append(f"{where}.{name} must be from {low} to {high}")
            return
    if lo is None and hi is None:
        problems.append(f"{where} needs a min or a max")
    elif lo is not None and hi is not None and lo > hi:
        problems.append(f"{where}.min is above its max")


def _check_when(problems, when, name="entry.when", allowed=FILTER_KINDS):
    if not isinstance(when, list):
        problems.append(f"{name} must be a list")
        return []
    seen = []
    for index, item in enumerate(when):
        where = f"{name}[{index}]"
        if not isinstance(item, dict) or item.get("f") not in allowed:
            problems.append(f"{where} must be an object whose f is one of {', '.join(allowed)}")
            continue
        kind = item["f"]
        if kind in seen:
            problems.append(f"{where} repeats the {kind} filter")
        seen.append(kind)
        if kind == "gap_usd":
            _check_bounds(problems, where, item)
        elif kind == "ask_c":
            _check_bounds(problems, where, item, low=0, high=100)
        else:
            _unknown(problems, where, item, ("f", "is"))
            if item.get("is") != "chosen":
                problems.append(f"{where}.is must be \"chosen\"")
    return seen


def _check_entry(problems, rule, family, brackets):
    entry = rule["entry"]
    if not isinstance(entry, dict):
        problems.append("entry must be an object")
        return
    _unknown(problems, "entry", entry, ("at", "side", "m15_side", "salt", "when"))
    if "at" not in entry:
        problems.append("entry needs at")
    else:
        _check_at(problems, entry["at"], family)
    side = entry.get("side")
    if side == FOLLOW_SIDE:
        problems.append(f"entry.side {FOLLOW_SIDE} is only for hourly_entry")
    elif side not in SIDE_VALUES:
        problems.append(f"entry.side {side!r} is not one of {', '.join(SIDE_VALUES)}")
    filters = _check_when(problems, entry.get("when", []))
    sides = [side]
    if "m15_side" in entry:
        if not (brackets and family == "both"):
            problems.append("entry.m15_side only applies to a both-family rule trading hourly brackets")
        elif entry["m15_side"] not in SIDE_VALUES:
            problems.append(f"entry.m15_side {entry['m15_side']!r} is not one of {', '.join(SIDE_VALUES)}")
        else:
            sides.append(entry["m15_side"])
    elif brackets and family == "both":
        sides.append("lead")
    if brackets:
        if side != "yes":
            problems.append("hourly brackets are bought YES only, so entry.side must be yes")
        for kind in ("gap_usd", "last_result"):
            if kind in filters:
                problems.append(f"the {kind} filter has no meaning on a price range, so a bracket rule cannot use it")
    if "flip" in sides:
        salt = entry.get("salt")
        if not isinstance(salt, str) or not salt:
            problems.append("a coin-toss side needs a non-empty entry.salt")
    elif "salt" in entry:
        problems.append("entry.salt is only used by a coin-toss side")


def _check_follow(problems, follow):
    """The number of quarters the hour reads (1 for `first`), or None when `follow` is not valid."""
    where = f"hourly_entry.{FOLLOW_SIDE}"
    if not isinstance(follow, dict):
        problems.append(f"hourly_entry side {FOLLOW_SIDE} needs {where} as an object")
        return None
    use = follow.get("use")
    if use == "first":
        _unknown(problems, where, follow, ("use",))
        return 1
    if use != "majority":
        problems.append(f"{where}.use must be one of {', '.join(FOLLOW_USES)}")
        return None
    _unknown(problems, where, follow, ("use", "of_first", "min_calls"))
    of_first, min_calls = follow.get("of_first"), follow.get("min_calls")
    if not _whole(of_first) or not 2 <= of_first <= 4:
        problems.append(f"{where}.of_first must be 2, 3 or 4")
        return None
    if not _whole(min_calls) or not 2 <= min_calls <= of_first:
        problems.append(f"{where}.min_calls must be a whole number from 2 to of_first ({of_first})")
        return None
    return of_first


def _quarter_call_s(at):
    """Seconds into a 15-minute market at which an entry at `at` decides."""
    if "left_s" in at:
        return M15_S - at["left_s"]
    return (1 - dec(at["left_frac"])) * M15_S


def _hour_left_s(at):
    return at["left_s"] if "left_s" in at else dec(at["left_frac"]) * HOURLY_S


def _check_hourly_entry(problems, rule, family, brackets):
    item = rule["hourly_entry"]
    if not isinstance(item, dict):
        problems.append("hourly_entry must be an object")
        return
    _unknown(problems, "hourly_entry", item, ("at", "side", FOLLOW_SIDE, "when"))
    if family != "both":
        problems.append("hourly_entry follows the rule's own 15-minute calls, so family must be both")
    if brackets:
        problems.append("hourly_entry trades the one hourly strike, so market.hourly cannot be brackets_around_spot")
    timed = "at" in item and _check_at(problems, item["at"], "hourly", "hourly_entry.at", ("left_s", "left_frac"))
    if "at" not in item:
        problems.append("hourly_entry needs at")
    if item.get("side") != FOLLOW_SIDE:
        problems.append(f"hourly_entry.side must be {FOLLOW_SIDE}")
    of_first = _check_follow(problems, item.get(FOLLOW_SIDE))
    _check_when(problems, item.get("when", []), "hourly_entry.when", ("ask_c",))
    entry_at = rule["entry"].get("at") if isinstance(rule["entry"], dict) else None
    if not isinstance(entry_at, dict) or not ("left_s" in entry_at or "left_frac" in entry_at):
        problems.append("with hourly_entry, entry.at must be left_s or left_frac, so each 15-minute call has a time")
        return
    if not timed or of_first is None:
        return
    # The hour reads calls up to quarter `of_first`; that call is decided this far into the hour.
    last_call_s = (of_first - 1) * M15_S + _quarter_call_s(entry_at) + FOLLOW_MARGIN_S
    decides_s = HOURLY_S - _hour_left_s(item["at"])
    if decides_s < last_call_s:
        problems.append(f"hourly_entry.at decides {_plain(dec(decides_s))} s into the hour, before the last call it "
                        f"reads can be known ({_plain(dec(last_call_s))} s, with {FOLLOW_MARGIN_S} s to fill)")


def _check_take_profit(problems, where, item, family):
    _unknown(problems, where, item, ("kind", "pct", "rebuy"))
    if not _number(item.get("pct")) or item["pct"] <= 0:
        problems.append(f"{where}.pct must be a number above 0")
    if "rebuy" not in item:
        return
    rebuy = item["rebuy"]
    if not isinstance(rebuy, dict):
        problems.append(f"{where}.rebuy must be an object")
        return
    _unknown(problems, f"{where}.rebuy", rebuy, ("max", "ask_lte", "stop_after_left_frac"))
    if not _whole(rebuy.get("max")) or rebuy["max"] < 1:
        problems.append(f"{where}.rebuy.max must be a whole number, 1 or more")
    if rebuy.get("ask_lte") != "entry":
        problems.append(f"{where}.rebuy.ask_lte must be \"entry\" (the first entry price)")
    if "stop_after_left_frac" not in rebuy:
        problems.append(f"{where}.rebuy needs stop_after_left_frac")
    else:
        _check_frac(problems, f"{where}.rebuy.stop_after_left_frac", rebuy["stop_after_left_frac"], family,
                    low_open=False)


def _check_ladder(problems, where, item, family):
    _unknown(problems, where, item, ("kind", "from_left_frac", "from_left_s", "bid_below_c", "start_pct",
                                     "step_pct", "every_s"))
    starts = [key for key in ("from_left_frac", "from_left_s") if key in item]
    if len(starts) != 1:
        problems.append(f"{where} must hold exactly one of from_left_frac, from_left_s")
    elif starts[0] == "from_left_frac":
        _check_frac(problems, f"{where}.from_left_frac", item["from_left_frac"], family)
    else:
        _check_seconds(problems, f"{where}.from_left_s", item["from_left_s"], family)
    for name in ("bid_below_c", "start_pct", "step_pct"):
        value = item.get(name)
        if not _number(value) or not 0 < value <= 100:
            problems.append(f"{where}.{name} must be a number above 0 and at most 100")
    if not _whole(item.get("every_s")) or item["every_s"] < 1:
        problems.append(f"{where}.every_s must be a whole number of seconds, 1 or more")


def _check_exits(problems, exits, family):
    if not isinstance(exits, list):
        problems.append("exits must be a list")
        return
    seen = []
    for index, item in enumerate(exits):
        where = f"exits[{index}]"
        if not isinstance(item, dict) or item.get("kind") not in EXIT_KINDS:
            problems.append(f"{where} must be an object whose kind is one of {', '.join(EXIT_KINDS)}")
            continue
        if item["kind"] in seen:
            problems.append(f"{where} repeats the {item['kind']} exit")
        seen.append(item["kind"])
        if item["kind"] == "take_profit":
            _check_take_profit(problems, where, item, family)
        else:
            _check_ladder(problems, where, item, family)


def _check_double_press(problems, plan, base):
    where = "sizing.double_press"
    if not isinstance(plan, dict):
        problems.append(f"{where} must be an object")
        return
    _unknown(problems, where, plan, ("mult", "win_pct", "press", "cap"))
    if not _whole(plan.get("mult")) or plan["mult"] < 2:
        problems.append(f"{where}.mult must be a whole number, 2 or more")
    if not _whole(plan.get("win_pct")) or not 1 <= plan["win_pct"] <= 100:
        problems.append(f"{where}.win_pct must be a whole number from 1 to 100")
    if plan.get("press") not in PRESS_KINDS:
        problems.append(f"{where}.press must be one of {', '.join(PRESS_KINDS)}")
    cap = plan.get("cap")
    if not _whole(cap) or cap < 1:
        problems.append(f"{where}.cap must be a whole number, 1 or more")
    elif base is not None and cap < base:
        problems.append(f"{where} tops out below sizing.contracts")


def _check_sizing(problems, sizing):
    if not isinstance(sizing, dict):
        problems.append("sizing must be an object")
        return
    _unknown(problems, "sizing", sizing, ("contracts",) + SIZING_PLANS)
    base = sizing.get("contracts")
    if not _whole(base) or base < 1:
        problems.append("sizing.contracts must be a whole number, 1 or more")
        base = None
    if sum(name in sizing for name in SIZING_PLANS) > 1:
        problems.append(f"sizing takes at most one of {', '.join(SIZING_PLANS)}")
    if "double_press" in sizing:
        _check_double_press(problems, sizing["double_press"], base)
    plans = (("after_loss", ("mult", "cap")), ("grow", ("after_wins", "add", "ceiling")))
    for name, keys in plans:
        if name not in sizing:
            continue
        plan = sizing[name]
        if not isinstance(plan, dict):
            problems.append(f"sizing.{name} must be an object")
            continue
        _unknown(problems, f"sizing.{name}", plan, keys)
        for key in keys:
            if not _whole(plan.get(key)) or plan[key] < 1:
                problems.append(f"sizing.{name}.{key} must be a whole number, 1 or more")
        top = plan.get("cap" if name == "after_loss" else "ceiling")
        if base is not None and _whole(top) and top < base:
            problems.append(f"sizing.{name} tops out below sizing.contracts")
        if name == "after_loss" and _whole(plan.get("mult")) and plan["mult"] < 2:
            problems.append("sizing.after_loss.mult must be 2 or more")


def validate(rule) -> list[str]:
    """Every problem with a rule, one plain sentence each. An empty list means the rule is valid."""
    if not isinstance(rule, dict):
        return ["a rule must be a JSON object"]
    problems = []
    _unknown(problems, "the rule", rule, _TOP_KEYS)
    for key in _TOP_REQUIRED:
        if key not in rule:
            problems.append(f"the rule needs {key}")
    if problems:
        return problems
    if rule["schema"] != 1 or not _whole(rule["schema"]):
        problems.append("schema must be 1")
    if not isinstance(rule["id"], str) or not ID_PATTERN.match(rule["id"]):
        problems.append("id must be lowercase letters, digits and dashes")
    if not isinstance(rule["owner"], str) or not rule["owner"].strip():
        problems.append("owner must be a non-empty text")
    if not isinstance(rule["control"], bool):
        problems.append("control must be true or false")
    family = rule["family"]
    if family not in FAMILY_VALUES:
        problems.append(f"family {family!r} is not one of {', '.join(FAMILY_VALUES)}")
        return problems
    market = rule.get("market", {})
    brackets = False
    if not isinstance(market, dict):
        problems.append("market must be an object")
    else:
        _unknown(problems, "market", market, ("hourly",))
        kind = market.get("hourly", HOURLY_KINDS[0])
        if kind not in HOURLY_KINDS:
            problems.append(f"market.hourly {kind!r} is not one of {', '.join(HOURLY_KINDS)}")
        brackets = kind == "brackets_around_spot"
        if brackets and family == "m15":
            problems.append("market.hourly brackets_around_spot needs hourly windows, but family is m15")
    _check_entry(problems, rule, family, brackets)
    if "hourly_entry" in rule:
        _check_hourly_entry(problems, rule, family, brackets)
    _check_exits(problems, rule.get("exits", []), family)
    _check_sizing(problems, rule["sizing"])
    if "bank" in rule:
        bank = rule["bank"]
        if not isinstance(bank, dict):
            problems.append("bank must be an object")
        else:
            _unknown(problems, "bank", bank, ("save_share",))
            share = bank.get("save_share")
            if not _number(share) or not 0 < share <= 1:
                problems.append("bank.save_share must be a fraction above 0 and at most 1")
    return problems


def load_default() -> list[dict]:
    """The frozen contestants. Any invalid or repeated rule stops the load with every problem named."""
    rules = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
    if not isinstance(rules, list):
        raise ValueError(f"{DEFAULT_PATH.name} must hold a list of rules")
    problems, seen = [], set()
    for index, rule in enumerate(rules):
        name = str(rule.get("id", f"rule {index}")) if isinstance(rule, dict) else f"rule {index}"
        problems += [f"{name}: {problem}" for problem in validate(rule)]
        if name in seen:
            problems.append(f"{name}: the id is used twice")
        seen.add(name)
    if problems:
        raise ValueError(f"{DEFAULT_PATH.name} is not valid: " + "; ".join(problems))
    return rules


def short_labels() -> dict[str, str]:
    """``{rule id: short label}`` from ``rules_short.json``. A label that is not text or is longer than ``SHORT_MAX``
    stops the load with every problem named."""
    labels = json.loads(SHORT_PATH.read_text(encoding="utf-8"))
    if not isinstance(labels, dict):
        raise ValueError(f"{SHORT_PATH.name} must hold an object of rule id to label")
    problems = [f"{name}: the label must be text of 1 to {SHORT_MAX} characters" for name, label in labels.items()
                if not isinstance(label, str) or not 0 < len(label.strip()) <= SHORT_MAX]
    if problems:
        raise ValueError(f"{SHORT_PATH.name} is not valid: " + "; ".join(problems))
    return {name: label.strip() for name, label in labels.items()}


def rules_sha256(rules) -> str:
    """The hash cup.json freezes: canonical JSON (sorted keys, no spaces, UTF-8)."""
    text = json.dumps(rules, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---- one plain sentence per rule ----

def _plain(number: Decimal) -> str:
    return format(number.normalize(), "f")


def _plural(count, word):
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _duration(seconds) -> str:
    total = dec(seconds)
    if total != total.to_integral_value():
        raise ValueError(f"{total} is not a whole number of seconds")
    hours, rest = divmod(int(total), 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    if hours:
        parts.append(_plural(hours, "hour"))
    if minutes:
        parts.append(_plural(minutes, "minute"))
    if secs or not parts:
        parts.append(_plural(secs, "second"))
    return " ".join(parts)


def _dollars(value) -> str:
    amount = dec(value)
    if amount == amount.to_integral_value():
        return f"${int(amount):,}"
    return f"${amount:,.2f}"


def _cents(value) -> str:
    return f"{_plain(dec(value))} cents"


def _percent(value) -> str:
    return f"{_plain(dec(value))}%"


def _share(value) -> str:
    named = {Decimal("0.5"): "half", Decimal("0.25"): "a quarter", Decimal(1): "all"}
    return named.get(dec(value), _percent(dec(value) * 100))


def _contracts(count):
    return _plural(count, "contract")


_SIDE_TEXT = {
    "lead": "the side that costs more",
    "trail": "the side that costs less",
    "above": "YES if Bitcoin is above the price to beat or NO if it is below",
    "yes": "YES",
    "no": "NO",
    "flip": "YES or NO by a fixed coin toss",
}
_BRACKETS_TEXT = "YES on the hourly price range Bitcoin is in at the open and on each range next to it"


def _time_text(at, family):
    if "open" in at:
        return {"m15": "At the open of each 15-minute market", "hourly": "At the open of each hourly market",
                "both": "At the open of each 15-minute and hourly market"}[family]
    if "left_frac" in at:
        frac = dec(at["left_frac"])
        short, long = _duration((1 - frac) * M15_S), _duration((1 - frac) * HOURLY_S)
        return {"m15": f"{short} into a 15-minute market", "hourly": f"{long} into an hourly market",
                "both": f"{short} into a 15-minute market ({long} into an hourly one)"}[family]
    if "left_s" in at:
        left = _duration(at["left_s"])
        return {"m15": f"{left} before a 15-minute market closes",
                "hourly": f"{left} before an hourly market closes",
                "both": f"{left} before a 15-minute or hourly market closes"}[family]
    scan = at["scan"]
    if "from_left_s" in scan:
        start = f"{_duration(scan['from_left_s'])} before the close"
    else:
        frac = dec(scan["from_left_frac"])
        short, long = _duration(frac * M15_S), _duration(frac * HOURLY_S)
        start = {"m15": f"{short} before a 15-minute market closes",
                 "hourly": f"{long} before an hourly market closes",
                 "both": f"{short} before a 15-minute market closes ({long} before an hourly one)"}[family]
    end = "the close" if scan["to_left_s"] == 0 else f"{_duration(scan['to_left_s'])} before the close"
    return f"Watching every second from {start} until {end}"


def _bounds_text(item, render):
    lo, hi = item.get("min"), item.get("max")
    if lo is not None and hi is not None:
        return f"{render(lo)} to {render(hi)}"
    if lo is not None:
        return f"at least {render(lo)}"
    return f"at most {render(hi)}"


def _when_text(when, scanning):
    conditions = []
    for item in when:
        if item["f"] == "gap_usd":
            conditions.append(f"Bitcoin is {_bounds_text(item, _dollars)} past the price to beat on the chosen side")
        elif item["f"] == "ask_c":
            conditions.append(f"the chosen side costs {_bounds_text(item, _cents)}")
        else:
            conditions.append("the chosen side won the last settled market of the same length")
    if not conditions:
        return " at the first chance" if scanning else ""
    return (", as soon as " if scanning else ", only when ") + " and ".join(conditions)


def _strike_text(rule):
    if (rule.get("market") or {}).get("hourly", HOURLY_KINDS[0]) != "strike_nearest_spot" or rule["family"] == "m15":
        return ""
    if rule["family"] == "hourly":
        return " on the one strike nearest the Bitcoin price at the start of the hour (the lower one on a tie)"
    return (" (on an hourly market, only the one strike nearest the Bitcoin price at the start of the hour, "
            "the lower one on a tie)")


def _buy_text(rule):
    entry, family = rule["entry"], rule["family"]
    count = _contracts(rule["sizing"]["contracts"])
    brackets = (rule.get("market") or {}).get("hourly") == "brackets_around_spot"
    if not brackets:
        text = f"buy {count} of {_SIDE_TEXT[entry['side']]}{_strike_text(rule)}"
    elif family == "hourly":
        text = f"buy {count} of {_BRACKETS_TEXT}"
    else:
        m15_side = _SIDE_TEXT[entry.get("m15_side", "lead")]
        text = f"buy {count} of {m15_side} on a 15-minute market and {count} of {_BRACKETS_TEXT}"
    return text + _when_text(entry.get("when", []), "scan" in entry["at"])


def _sizing_text(sizing):
    base = sizing["contracts"]
    if "after_loss" in sizing:
        plan = sizing["after_loss"]
        verb = {2: "doubling the contracts", 3: "tripling the contracts"}.get(
            plan["mult"], f"multiplying the contracts by {plan['mult']}")
        return f"{verb} after each losing market up to {plan['cap']} and going back to {base} after a win"
    if "grow" in sizing:
        plan = sizing["grow"]
        streak = "after every win" if plan["after_wins"] == 1 else f"after every {plan['after_wins']} wins in a row"
        return (f"adding {_contracts(plan['add'])} {streak} up to {plan['ceiling']} "
                f"and going back to {base} after a loss")
    if "double_press" in sizing:
        plan = sizing["double_press"]
        verb = {2: "doubling the bet", 3: "tripling the bet"}.get(plan["mult"],
                                                                  f"multiplying the bet by {plan['mult']}")
        press = ("making the base bet" if plan["press"] == "base" else "keeping the bet just made and making it")
        return (f"{verb} after each losing market and {press} {plan['win_pct']}% bigger after each win, never above "
                f"{plan['cap']} contracts")
    return None


_COUNT_WORDS = {2: "two", 3: "three", 4: "four"}


def _moment_in(seconds) -> str:
    seconds = dec(seconds)
    if seconds % 60 == 0:
        return f"at minute {int(seconds // 60)}"
    return f"{_duration(seconds)} in"


def _quarter_sentence(entry):
    moment = _moment_in(_quarter_call_s(entry["at"]))
    when = entry.get("when", [])
    gap = when[0] if len(when) == 1 and when[0]["f"] == "gap_usd" else None
    if entry["side"] == "above" and gap is not None and gap.get("min") is not None and gap.get("max") is None:
        return f"Each quarter hour, bet the side Bitcoin is {_dollars(gap['min'])} past the line {moment}."
    return f"Each quarter hour {moment}, buy {_SIDE_TEXT[entry['side']]}{_when_text(when, False)}."


def _hour_sentences(item):
    left_s = _hour_left_s(item["at"])
    elapsed_s = HOURLY_S - left_s
    moment = _moment_in(elapsed_s) if elapsed_s <= HOURLY_S // 2 else f"at {_duration(left_s)} left"
    gate = ""
    for check in item.get("when", []):
        lo, hi = check.get("min"), check.get("max")
        if lo is not None and hi is not None:
            gate = f" if the price is {_plain(dec(lo))} to {_cents(hi)}"
        else:
            gate = f" if the price is {_bounds_text(check, _cents)}"
    follow = item[FOLLOW_SIDE]
    if follow["use"] == "first":
        sentences = [f"For the hour, copy the first quarter's call {moment}{gate}."]
    else:
        of_first, min_calls = follow["of_first"], follow["min_calls"]
        sentences = [f"For the hour, {moment} follow the majority of the first {_COUNT_WORDS[of_first]} "
                     f"calls{gate}."]
        skips = ["a split"] if any(count % 2 == 0 for count in range(min_calls, of_first + 1)) else []
        skips.append(f"fewer than {_COUNT_WORDS[min_calls]} calls")
        sentences.append(f"Skip {' or '.join(skips)}.")
    sentences.append("It trades the one strike nearest the Bitcoin price at the start of the hour (the lower one "
                     "on a tie).")
    return sentences


def _bet_sentences(rule):
    sizing, bank = rule["sizing"], rule.get("bank")
    start = _contracts(sizing["contracts"])
    banked = None
    if bank:
        share = dec(bank["save_share"])
        banked = "half the profit" if share == Decimal("0.5") else f"{_share(share)} of the profit"
    if "double_press" not in sizing:
        plan = _sizing_text(sizing)
        sentences = [f"Start at {start}, {plan}." if plan else f"Bet {start} every time."]
        if banked:
            sentences.append(f"After a win, bank {banked}.")
        return sentences
    plan = sizing["double_press"]
    verb = {2: "Double", 3: "Triple"}.get(plan["mult"], f"Multiply the bet by {plan['mult']}")
    if plan["press"] == "base":
        press = f"make my base bet {plan['win_pct']}% bigger"
    else:
        press = f"make the bet I just made {plan['win_pct']}% bigger and keep it, never snapping back"
    win = f"After a win, bank {banked} and {press}." if banked else f"After a win, {press}."
    return [f"Start at {start}.", f"{verb} after a loss.", win, f"Never bet more than {plan['cap']} contracts."]


def _exit_sentence(exits):
    clauses = []
    if "take_profit" in exits:
        clauses.append(_take_profit_text(exits["take_profit"]))
    if "stop_ladder" in exits:
        clauses.append(_ladder_text(exits["stop_ladder"], "take_profit" in exits))
    if not clauses:
        return []
    text = " and ".join(clauses)
    return [text[0].upper() + text[1:] + "."]


def _follow_says(rule):
    """A rule whose hour follows its own quarter-hour calls, told the way its owner says it."""
    exits = {item["kind"]: item for item in rule.get("exits", [])}
    return " ".join([_quarter_sentence(rule["entry"])] + _hour_sentences(rule["hourly_entry"])
                    + _bet_sentences(rule) + _exit_sentence(exits))


def _part_of_market(frac):
    named = {Decimal("0.25"): "the last quarter of the market", Decimal("0.5"): "the second half of the market"}
    return named.get(dec(frac), f"the last {_percent(dec(frac) * 100)} of the market")


def _take_profit_text(item):
    rebuy = item.get("rebuy")
    if not rebuy:
        return f"sell when the price is up {_percent(item['pct'])}"
    # After a buy-back the target is measured from that buy, not from the first one.
    text = f"sell when the price is {_percent(item['pct'])} above the latest buy price"
    times = "once" if rebuy["max"] == 1 else f"up to {rebuy['max']} times"
    text += f" and buy back at or below the first price {times}"
    lock = dec(rebuy["stop_after_left_frac"])
    if lock == Decimal("0.5"):
        text += " but never after half-time"
    elif lock > 0:
        text += f" but never in the last {_percent(lock * 100)} of the market"
    return text


def _ladder_text(item, cancels_take_profit):
    if "from_left_s" in item:
        period = f"the last {_duration(item['from_left_s'])}"
    else:
        period = _part_of_market(item["from_left_frac"])
    every = "minute" if item["every_s"] == 60 else _duration(item["every_s"])
    cancel = "cancel the take-profit sell, " if cancels_take_profit else ""
    return (f"in {period}, once its selling price is under {_cents(item['bid_below_c'])}, {cancel}offer it at "
            f"{_percent(item['start_pct'])} of the price paid and lower the offer by {_percent(item['step_pct'])} "
            f"of that price every {every} until it sells")


def says(rule) -> str:
    """The plain words the widget shows for a rule: one sentence, or a few short ones for a rule whose hour follows
    its quarter-hour calls. Refuses an invalid rule rather than describe a guess."""
    problems = validate(rule)
    if problems:
        raise ValueError(f"cannot describe an invalid rule: {problems[0]}")
    if "hourly_entry" in rule:
        return _follow_says(rule)
    clauses = [_buy_text(rule)]
    sizing = _sizing_text(rule["sizing"])
    if sizing:
        clauses.append(sizing)
    exits = {item["kind"]: item for item in rule.get("exits", [])}
    if "take_profit" in exits:
        clauses.append(_take_profit_text(exits["take_profit"]))
    if "stop_ladder" in exits:
        clauses.append(_ladder_text(exits["stop_ladder"], "take_profit" in exits))
    if not exits:
        clauses.append("hold to the end")
    if "bank" in rule:
        clauses.append(f"set aside {_share(rule['bank']['save_share'])} of each winning market's profit")
    body = clauses[0] if len(clauses) == 1 else ", ".join(clauses[:-1]) + ", and " + clauses[-1]
    return f"{_time_text(rule['entry']['at'], rule['family'])}, {body}."
