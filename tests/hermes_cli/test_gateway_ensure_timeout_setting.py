"""The startup deadline a cold client waits for is a named setting, not a hardcoded minute.

A core sandbox boots its own gateway beside the GM's live one on the same box and measured
past the 60 s product default: Desktop asked ``gateway ensure`` with no ``--timeout``, the
command answered ``starting: deadline`` at 60 s, and the boot died with
``Gateway starting (deadline)``. The harness owns that sandbox, so it names its own deadline
through ``HERMES_GATEWAY_ENSURE_TIMEOUT``; the product default stays a minute.

The runtime is imported inside each test so this file still collects on a tree that predates
the setting, and fails on its assertions instead of on an import.
"""

from __future__ import annotations

import argparse
import math

import pytest

from hermes_cli.subcommands.gateway import build_gateway_parser

# The name the setting is exported under; hermes_cli.gateway_runtime exports it too.
SETTING = "HERMES_GATEWAY_ENSURE_TIMEOUT"


class _Captured(Exception):
    """Raised by the stubbed runtime so the CLI's call can be inspected without a real boot."""


def _runtime():
    import hermes_cli.gateway_runtime as runtime

    return runtime


def _parse(*argv: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="hermes")
    subparsers = parser.add_subparsers(dest="command")
    build_gateway_parser(
        subparsers,
        cmd_gateway=lambda _args: None,
        cmd_proxy=lambda _args: None,
        cmd_gateway_enroll=lambda _args: None,
    )

    return parser.parse_args(list(argv))


def test_the_setting_is_named() -> None:
    runtime = _runtime()

    assert runtime.ENSURE_TIMEOUT_ENV == SETTING
    assert runtime.DEFAULT_ENSURE_TIMEOUT == 60.0


def test_unset_setting_keeps_the_product_default(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = _runtime()
    monkeypatch.delenv(SETTING, raising=False)

    assert runtime.ensure_timeout_default() == runtime.DEFAULT_ENSURE_TIMEOUT


def test_the_setting_names_a_longer_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SETTING, "180")

    assert _runtime().ensure_timeout_default() == 180.0


@pytest.mark.parametrize("raw", ["", "   ", "soon", "0", "-5", "nan", "inf"])
def test_a_malformed_setting_never_shortens_or_crashes_a_boot(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    runtime = _runtime()
    monkeypatch.setenv(SETTING, raw)

    value = runtime.ensure_timeout_default()

    assert value == runtime.DEFAULT_ENSURE_TIMEOUT
    assert math.isfinite(value) and value > 0


def test_ensure_without_a_timeout_flag_leaves_the_deadline_to_the_setting() -> None:
    args = _parse("gateway", "ensure", "--json")

    # A "60" here is what pinned every client to the product default regardless of the setting.
    assert args.timeout is None


def test_an_explicit_timeout_flag_still_wins() -> None:
    assert _parse("gateway", "ensure", "--json", "--timeout", "25").timeout == "25"


def test_ensure_hands_the_named_deadline_to_the_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    from hermes_cli.gateway_runtime_cli import cmd_gateway_ensure

    runtime = _runtime()
    seen: list[float | None] = []

    def fake_ensure(_home, timeout=None):
        seen.append(timeout)
        raise _Captured

    monkeypatch.setattr(runtime, "ensure_gateway_runtime", fake_ensure)
    monkeypatch.setenv(SETTING, "180")

    with pytest.raises(_Captured):
        cmd_gateway_ensure(_parse("gateway", "ensure", "--json"))

    assert seen == [180.0]


def test_ensure_without_the_setting_asks_for_the_default_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from hermes_cli.gateway_runtime_cli import cmd_gateway_ensure

    runtime = _runtime()
    seen: list[float | None] = []

    def fake_ensure(_home, timeout=None):
        seen.append(timeout)
        raise _Captured

    monkeypatch.setattr(runtime, "ensure_gateway_runtime", fake_ensure)
    monkeypatch.delenv(SETTING, raising=False)

    with pytest.raises(_Captured):
        cmd_gateway_ensure(_parse("gateway", "ensure", "--json"))

    assert seen == [runtime.DEFAULT_ENSURE_TIMEOUT]
