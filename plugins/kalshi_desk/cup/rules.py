"""Contestant rules (schema 1): validation, the frozen default list, its hash, and one plain sentence per rule."""
from __future__ import annotations

import hashlib
import json
import math
import re
from decimal import Decimal
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("rules_default.json")

M15_S = 900
HOURLY_S = 3600
FAMILY_VALUES = ("m15", "hourly", "both")
HOURLY_KINDS = ("strike_nearest_spot", "brackets_around_spot")
SIDE_VALUES = ("lead", "trail", "above", "yes", "no", "flip")
AT_KINDS = ("open", "left_s", "left_frac", "scan")
FILTER_KINDS = ("gap_usd", "ask_c", "last_result")
EXIT_KINDS = ("take_profit", "stop_ladder")
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")

_TOP_KEYS = ("schema", "id", "owner", "control", "family", "market", "entry", "exits", "sizing", "bank")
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


def _check_at(problems, at, family):
    if not isinstance(at, dict):
        problems.append("entry.at must be an object")
        return
    kinds = [key for key in at if key in AT_KINDS]
    _unknown(problems, "entry.at", at, AT_KINDS)
    if len(kinds) != 1:
        problems.append("entry.at must hold exactly one of open, left_s, left_frac, scan")
        return
    kind = kinds[0]
    if kind == "open" and at["open"] is not True:
        problems.append("entry.at.open must be true")
    elif kind == "left_s":
        _check_seconds(problems, "entry.at.left_s", at["left_s"], family)
    elif kind == "left_frac":
        _check_frac(problems, "entry.at.left_frac", at["left_frac"], family)
    elif kind == "scan":
        _check_scan(problems, at["scan"], family)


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


def _check_when(problems, when):
    if not isinstance(when, list):
        problems.append("entry.when must be a list")
        return []
    seen = []
    for index, item in enumerate(when):
        where = f"entry.when[{index}]"
        if not isinstance(item, dict) or item.get("f") not in FILTER_KINDS:
            problems.append(f"{where} must be an object whose f is one of {', '.join(FILTER_KINDS)}")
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
    if side not in SIDE_VALUES:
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


def _check_sizing(problems, sizing):
    if not isinstance(sizing, dict):
        problems.append("sizing must be an object")
        return
    _unknown(problems, "sizing", sizing, ("contracts", "after_loss", "grow"))
    base = sizing.get("contracts")
    if not _whole(base) or base < 1:
        problems.append("sizing.contracts must be a whole number, 1 or more")
        base = None
    if "after_loss" in sizing and "grow" in sizing:
        problems.append("sizing can double after a loss or grow after wins, not both")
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


def _buy_text(rule):
    entry, family = rule["entry"], rule["family"]
    count = _contracts(rule["sizing"]["contracts"])
    brackets = (rule.get("market") or {}).get("hourly") == "brackets_around_spot"
    if not brackets:
        text = f"buy {count} of {_SIDE_TEXT[entry['side']]}"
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
    return None


def _part_of_market(frac):
    named = {Decimal("0.25"): "the last quarter of the market", Decimal("0.5"): "the second half of the market"}
    return named.get(dec(frac), f"the last {_percent(dec(frac) * 100)} of the market")


def _take_profit_text(item):
    text = f"sell when the price is up {_percent(item['pct'])}"
    rebuy = item.get("rebuy")
    if not rebuy:
        return text
    times = "once" if rebuy["max"] == 1 else f"up to {rebuy['max']} times"
    text += f" and buy back at or below the first price {times}"
    lock = dec(rebuy["stop_after_left_frac"])
    if lock == Decimal("0.5"):
        text += " but never after half-time"
    elif lock > 0:
        text += f" but never in the last {_percent(lock * 100)} of the market"
    return text


def _ladder_text(item):
    if "from_left_s" in item:
        period = f"the last {_duration(item['from_left_s'])}"
    else:
        period = _part_of_market(item["from_left_frac"])
    every = "minute" if item["every_s"] == 60 else _duration(item["every_s"])
    return (f"in {period}, once its selling price is under {_cents(item['bid_below_c'])}, offer it at "
            f"{_percent(item['start_pct'])} of the price paid and lower the offer by {_percent(item['step_pct'])} "
            f"of that price every {every} until it sells")


def says(rule) -> str:
    """The one sentence the widget shows for a rule. Refuses an invalid rule rather than describe a guess."""
    problems = validate(rule)
    if problems:
        raise ValueError(f"cannot describe an invalid rule: {problems[0]}")
    clauses = [_buy_text(rule)]
    sizing = _sizing_text(rule["sizing"])
    if sizing:
        clauses.append(sizing)
    exits = {item["kind"]: item for item in rule.get("exits", [])}
    if "take_profit" in exits:
        clauses.append(_take_profit_text(exits["take_profit"]))
    if "stop_ladder" in exits:
        clauses.append(_ladder_text(exits["stop_ladder"]))
    if not exits:
        clauses.append("hold to the end")
    if "bank" in rule:
        clauses.append(f"set aside {_share(rule['bank']['save_share'])} of each winning market's profit")
    body = clauses[0] if len(clauses) == 1 else ", ".join(clauses[:-1]) + ", and " + clauses[-1]
    return f"{_time_text(rule['entry']['at'], rule['family'])}, {body}."
