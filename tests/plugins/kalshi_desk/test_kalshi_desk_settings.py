"""Every user-facing Kalshi setting on the owner's desk: shown by its card name, edited through Hermes's own config
writer, with the live switch, the caps, the key and automatic live orders kept out of the general settings door.

Writes go through the real ``hermes_cli.config.set_config_value`` / ``unset_config_value`` into a temp profile's
config.yaml and are read back through Hermes's own loader.
"""
from __future__ import annotations

import json

import pytest

from plugins.kalshi_desk import desk_settings, opening, seal, settings
from plugins.kalshi_desk.errors import KalshiError
from tests.plugins.kalshi_desk.test_kalshi_connector import write_config

CARD_SETTINGS = [
    "kalshi.live_orders_enabled", "kalshi.api_key_id", "kalshi.private_key", "kalshi.paper_cash_usd",
    "kalshi.paper_max_contracts", "kalshi.fee_rate", "kalshi.ledger_path", "kalshi.poll_seconds",
    "kalshi.opening_limits_enabled", "kalshi.opening_place_within_seconds", "kalshi.opening_series",
    "kalshi.opening_side", "kalshi.opening_max_price_cents", "kalshi.opening_contracts",
    "kalshi.opening_max_markets_per_day", "kalshi.opening_daily_dollar_cap", "kalshi.live_order_cap_usd",
    "kalshi.live_daily_cap_usd", "kalshi.live_environment", "kalshi.opening_live_armed",
]


def _writers():
    from hermes_cli.config import set_config_value, unset_config_value
    return set_config_value, unset_config_value


def _cfg():
    from hermes_cli.config import load_config_readonly
    return load_config_readonly()


def _write(root, name, value):
    writer, unsetter = _writers()
    return desk_settings.write(_cfg(), root, name, value, writer, unsetter)


def _row(root, name, presence=None):
    rows = desk_settings.view(_cfg(), root, presence, True)["settings"]
    return next(row for row in rows if row["setting"] == name)


def test_the_view_lists_every_card_setting_and_never_a_key(homes, keychain):
    root, _bot = homes
    write_config(root, {"kalshi": {"api_key_id": "LEAKED-ID-123", "private_key": "LEAKED-PEM-456"}})
    shown = desk_settings.view(_cfg(), root, {"api_key_id": "not set", "private_key": "not set"}, True)
    assert [row["setting"] for row in shown["settings"]] == CARD_SETTINGS
    text = json.dumps(shown)
    assert "LEAKED-ID-123" not in text and "LEAKED-PEM-456" not in text
    key_row = _row(root, "kalshi.api_key_id", {"api_key_id": "not set", "private_key": "not set"})
    assert key_row["value"] == "not set" and key_row["editable"] is False and key_row["edited_in"] == "account"
    assert "made on this computer" in key_row["where"] and "never pasted" in key_row["where"]
    assert key_row["config_value_ignored"] is True
    armed = _row(root, "kalshi.opening_live_armed")
    assert armed["available"] is False and armed["editable"] is False and "not available" in armed["where"]
    switch = _row(root, "kalshi.live_orders_enabled")
    assert switch["edited_in"] == "mode" and switch["editable"] is False and "not a switch of its own" in switch["where"]
    for name in ("kalshi.live_order_cap_usd", "kalshi.live_daily_cap_usd"):
        assert _row(root, name)["edited_in"] == "account_caps" and _row(root, name)["editable"] is False


@pytest.mark.parametrize("name,value,stored,shown", [
    ("kalshi.paper_cash_usd", "25.50", 25.5, 25.5),
    ("kalshi.paper_max_contracts", 7, 7, 7),
    ("kalshi.fee_rate", "0.07", 0.07, 0.07),
    ("kalshi.poll_seconds", 5, 5, 5),
    ("kalshi.opening_limits_enabled", True, True, True),
    ("kalshi.opening_place_within_seconds", 30, 30, 30),
    ("kalshi.opening_series", "kxbtc15m", "KXBTC15M", "KXBTC15M"),
    ("kalshi.opening_side", "no", False, "no"),  # Hermes stores yes/no as YAML booleans
    ("kalshi.opening_max_price_cents", 56, 56, 56),
    ("kalshi.opening_contracts", 3, 3, 3),
    ("kalshi.opening_max_markets_per_day", 4, 4, 4),
    ("kalshi.opening_daily_dollar_cap", "12.00", 12.0, 12.0),
])
def test_each_editable_setting_is_written_through_hermes_and_reads_back(homes, name, value, stored, shown):
    root, _bot = homes
    assert _write(root, name, value) == {"setting": name, "null": False}
    assert _cfg()["kalshi"][name.split(".", 1)[1]] == stored
    row = _row(root, name)
    assert row["value"] == shown and row["null"] is False and row["problem"] is None and row["editable"] is True


def test_a_side_written_from_the_desk_is_the_side_the_opening_rule_reads(homes):
    """``hermes config set kalshi.opening_side no`` stores ``false``; the rule must still say "no"."""
    root, _bot = homes
    for name, value in (("kalshi.opening_limits_enabled", True), ("kalshi.opening_place_within_seconds", 30),
                        ("kalshi.opening_series", "KXBTC15M"), ("kalshi.opening_side", "no"),
                        ("kalshi.opening_max_price_cents", 40), ("kalshi.opening_contracts", 2),
                        ("kalshi.opening_max_markets_per_day", 3), ("kalshi.opening_daily_dollar_cap", "5.00")):
        _write(root, name, value)
    rule = opening.rule_view(_cfg())
    assert rule["on"] is True and rule["side"] == "no"
    _write(root, "kalshi.opening_side", "yes")
    assert opening.rule_view(_cfg())["side"] == "yes"


def test_a_ledger_path_stays_a_json_file_in_this_profiles_kalshi_folder(homes):
    root, _bot = homes
    good = (root / "kalshi" / "second-book.json").as_posix()
    _write(root, "kalshi.ledger_path", good)
    assert _cfg()["kalshi"]["ledger_path"] == (root / "kalshi" / "second-book.json").resolve().as_posix()
    for bad in ((root / "config.yaml").as_posix(), (root / "kalshi_desk" / "live" / "orders.jsonl").as_posix(),
                (root / "kalshi_desk" / "live" / "credentials.json").as_posix(),
                (root / "kalshi" / ".." / "config.json").as_posix(), "kalshi/paper.json",
                (root / "kalshi" / "deeper" / "book.json").as_posix()):
        with pytest.raises(KalshiError) as exc:
            _write(root, "kalshi.ledger_path", bad)
        assert exc.value.status == 400, bad
    assert _cfg()["kalshi"]["ledger_path"] == (root / "kalshi" / "second-book.json").resolve().as_posix()


@pytest.mark.parametrize("name,value", [
    ("kalshi.paper_cash_usd", "0"), ("kalshi.paper_cash_usd", "1.234"), ("kalshi.paper_cash_usd", "1e400"),
    ("kalshi.paper_cash_usd", True), ("kalshi.paper_max_contracts", 0), ("kalshi.paper_max_contracts", 2.5),
    ("kalshi.fee_rate", "1"), ("kalshi.fee_rate", "-0.1"), ("kalshi.poll_seconds", 0),
    ("kalshi.opening_limits_enabled", "true"), ("kalshi.opening_side", "maybe"),
    ("kalshi.opening_series", "KXETH"), ("kalshi.opening_max_price_cents", 100),
    ("kalshi.opening_max_markets_per_day", 97), ("kalshi.live_environment", "staging"),
])
def test_a_value_the_setting_does_not_take_is_refused_by_name_and_nothing_is_written(homes, name, value):
    root, _bot = homes
    with pytest.raises(KalshiError) as exc:
        _write(root, name, value)
    assert exc.value.status == 400 and name in str(exc.value)
    assert name.split(".", 1)[1] not in (_cfg().get("kalshi") or {})


def test_a_long_bad_value_is_not_echoed(homes):
    root, _bot = homes
    with pytest.raises(KalshiError) as exc:
        _write(root, "kalshi.paper_cash_usd", "x" * 200 + "SECRETISH")
    assert "SECRETISH" not in str(exc.value)


@pytest.mark.parametrize("name,status", [
    ("kalshi.live_orders_enabled", 409), ("kalshi.live_order_cap_usd", 409), ("kalshi.live_daily_cap_usd", 409),
    ("kalshi.api_key_id", 409), ("kalshi.private_key", 409), ("kalshi.opening_live_armed", 403),
    ("kalshi.not_a_setting", 400), ("model.default", 400), (None, 400),
])
def test_the_switch_caps_key_and_automatic_live_orders_are_not_set_from_the_settings_door(homes, name, status):
    root, _bot = homes
    with pytest.raises(KalshiError) as exc:
        _write(root, name, "true")
    assert exc.value.status == status
    assert (_cfg().get("kalshi") or {}) == {}


def test_null_puts_a_setting_back(homes):
    root, _bot = homes
    _write(root, "kalshi.poll_seconds", 5)
    assert _write(root, "kalshi.poll_seconds", None) == {"setting": "kalshi.poll_seconds", "null": True}
    assert "poll_seconds" not in (_cfg().get("kalshi") or {})
    assert _row(root, "kalshi.poll_seconds")["null"] is True


def test_a_stored_value_the_desk_would_not_write_is_named(homes):
    root, _bot = homes
    write_config(root, {"kalshi": {"fee_rate": 3, "opening_side": "sideways"}})
    assert "kalshi.fee_rate" in _row(root, "kalshi.fee_rate")["problem"]
    assert _row(root, "kalshi.opening_side")["problem"] is not None


def test_the_environment_switches_only_while_nothing_is_armed(homes, keychain, connect):
    root, _bot = homes
    assert _write(root, "kalshi.live_environment", "demo") == {"setting": "kalshi.live_environment",
                                                                "environment": "demo"}
    assert settings.live_environment(_cfg()) == "demo"
    connect(root, "demo")
    writer, _unsetter = _writers()
    seal.arm_from_desk(root, writer, 500, 800, environment="demo")
    with pytest.raises(KalshiError) as exc:
        _write(root, "kalshi.live_environment", "production")
    assert exc.value.status == 409 and "turn them off" in str(exc.value)
    assert settings.live_environment(_cfg()) == "demo"
    seal.disarm_from_desk(root, writer)
    _write(root, "kalshi.live_environment", None)  # NULL is production
    assert settings.live_environment(_cfg()) == "production"
