"""Write the isolated HERMES_HOME the phone proof's dashboard runs on. Never a live home.

    python -B seed-phone-home.py <hermes_home>

Env (set by kalshi-phone.spec.ts):
    KALSHI_PHONE_SANDBOX      the sandbox root; <hermes_home> must be inside it
    KALSHI_PHONE_USER         the test's own sign-in name
    KALSHI_PHONE_PASSWORD     the test's own random password; only its hash is written
    KALSHI_STANDIN_BASE       kalshi.public_base_url  (http://127.0.0.1:<port>/trade-api/v2)
    KALSHI_STANDIN_SPOT_REST  kalshi.spot_rest_url    (http://127.0.0.1:<port>/...)
    KALSHI_STANDIN_SPOT_STREAM kalshi.spot_stream_url (ws://127.0.0.1:<port>/...)

The non-loopback dashboard.public_url turns the dashboard's password gate on while the server stays bound to
127.0.0.1 (hermes_cli/web_server_boundary.py public_hosts_engage_gate), so the proof signs in the way the phone does.
The host is .invalid: nothing resolves it, and the browser never leaves 127.0.0.1.
"""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from plugins.dashboard_auth.basic import hash_password

LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def refuse(message: str) -> None:
    print(f"seed-phone-home: {message}", file=sys.stderr)
    raise SystemExit(2)


def live_homes() -> list[Path]:
    homes = [Path.home() / ".hermes"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        homes.append(Path(local) / "hermes")
    return [home.resolve() for home in homes]


def local_address(name: str, schemes: tuple[str, ...]) -> str:
    value = os.environ.get(name, "").strip()
    parts = urlsplit(value)
    if parts.scheme not in schemes or parts.hostname not in LOCAL_HOSTS:
        refuse(f"{name} must be {' or '.join(schemes)}:// on 127.0.0.1 or localhost (the stand-in), got {value!r}")
    return value


def main() -> None:
    if len(sys.argv) != 2:
        refuse("usage: seed-phone-home.py <hermes_home>")
    home = Path(sys.argv[1]).resolve()
    sandbox = Path(os.environ.get("KALSHI_PHONE_SANDBOX", "")).resolve()
    if not os.environ.get("KALSHI_PHONE_SANDBOX") or sandbox not in home.parents:
        refuse(f"{home} is not inside KALSHI_PHONE_SANDBOX")
    for live in live_homes():
        if home == live or live in home.parents:
            refuse(f"{home} is a live Hermes home")
    user = os.environ.get("KALSHI_PHONE_USER", "").strip()
    password = os.environ.get("KALSHI_PHONE_PASSWORD", "")
    if not user or len(password) < 16:
        refuse("KALSHI_PHONE_USER and a KALSHI_PHONE_PASSWORD of 16 or more characters are required")

    config = {
        "plugins": {"enabled": ["kalshi_desk"]},
        "dashboard": {
            "public_url": "https://kalshi-phone.invalid",
            "basic_auth": {"username": user, "password_hash": hash_password(password), "secret": secrets.token_urlsafe(32)},
        },
        "kalshi": {
            "public_base_url": local_address("KALSHI_STANDIN_BASE", ("http",)),
            "spot_rest_url": local_address("KALSHI_STANDIN_SPOT_REST", ("http",)),
            "spot_stream_url": local_address("KALSHI_STANDIN_SPOT_STREAM", ("ws",)),
            "paper_cash_usd": 100,
            "fee_rate": "0.07",
        },
    }
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    print(home.as_posix())


if __name__ == "__main__":
    main()
