"""The desk's parts side by side: the Contest's ledger and the paper book stay apart, and nothing that runs on its
own (the Contest runner, the opening rule, the feed and search threads) can reach the live send.

The desk is ``plugin_api.py`` loaded by path with fake Kalshi reads (the phone no-secrets fixture); the cup is the
Cup routes' fixture cup, written into the desk's cup folder in tmp_path. Nothing opens a socket and nothing is sent
to Kalshi.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import plugins.kalshi_desk as package
from plugins.kalshi_desk.errors import KalshiError
from tests.plugins.kalshi_desk import test_kalshi_phone_no_secrets as phone
from tests.plugins.kalshi_desk.test_kalshi_connector import LIVE_ON, FakeTransport, write_config
from tests.plugins.kalshi_desk.test_kalshi_cup_routes import FIRST, K1, MINUTE, T0, Clock, build
from tests.plugins.kalshi_desk.test_kalshi_phone_no_secrets import PREFIX, desk, iso, scan

__all__ = ["desk"]

CUP_PLAYER = "gm-blackjack-a-early"
PLUGIN_DIR = Path(package.__file__).resolve().parent
# the modules that hold a key, sign, or send to the signed Kalshi API
LIVE_SEND = {"live", "live_desk", "keystore", "signing", "seal", "journal", "confirms"}
# what runs without a person's click: every Contest module, the opening rule, and the feed and search threads
UNATTENDED = {"opening", "feed", "search"}


def _files(folder):
    return {path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8", errors="replace")
            for path in sorted(folder.rglob("*")) if path.is_file()}


def test_a_contest_fill_never_reaches_the_paper_book_and_a_paper_fill_never_reaches_the_contest(desk, tmp_path):
    client, feed, _http, _writes, cup, _kalshi, _cfg = desk
    build(cup, tmp_path, Clock(T0 + 20 * MINUTE))
    answers = []

    def call(method, path, **kwargs):
        response = client.request(method, PREFIX + path, **kwargs)
        answers.append((f"{method} {path}", response.text))
        assert response.status_code == 200, f"{method} {path}: {response.status_code} {response.text}"
        return response

    feed.touch(phone.WINDOW, [])
    feed.read_book_once()
    bought = call("POST", "/paper", json={
        "ticker": phone.WINDOW, "side": "yes", "action": "buy", "limit_cents": 62, "contracts": 1,
        "market_open": iso(phone.OPEN), "market_close": iso(phone.CLOSE),
    }).json()["placement"]
    assert bought["status"] == "filled", bought

    board = call("GET", "/cup").json()
    played = call("GET", "/cup/strategy", params={"id": CUP_PLAYER}).json()
    window = call("GET", "/cup/window", params={"id": FIRST}).json()
    assert [row["bet"] for row in played["windows"] if row["bet"]] == [10], "the cup holds its own fill"
    assert [leg["ticker"] for leg in window["summary"]["legs"]] == [K1]
    assert any(row["id"] == CUP_PLAYER for row in board["tables"]["combined"])

    portfolio = call("GET", "/portfolio")
    held = portfolio.json()
    assert [(item["ticker"], item["contracts"]) for item in held["positions"]] == [(phone.WINDOW, 1)]
    assert {item["order_id"] for item in held["history"]} == {bought["id"]}
    snapshot = call("GET", "/snapshot")

    for label, text in answers:
        if label.startswith("GET /cup"):
            assert phone.WINDOW not in text and bought["id"] not in text, f"{label} carries the paper fill"
    for response in (portfolio, snapshot):
        assert K1 not in response.text and FIRST not in response.text, "the paper book carries a contest fill"

    ledger = _files(tmp_path / "kalshi")
    assert ledger and all(K1 not in text for text in ledger.values()), "the paper ledger file holds no contest fill"
    assert all(phone.WINDOW not in text and bought["id"] not in text for text in _files(cup).values()), \
        "the cup's files hold no paper fill"
    assert scan(answers) == []


def _module_names():
    """``{dotted name inside the plugin: path}`` for every .py file, ``cup/runner.py`` as ``cup.runner``."""
    names = {}
    for path in sorted(PLUGIN_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        parts = list(path.relative_to(PLUGIN_DIR).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        names[".".join(parts)] = path
    return names


def _imported(name, path, known):
    """The plugin modules ``name`` imports anywhere in its file (a function's own import too): relative imports
    resolved, ``from . import x`` counted when ``x`` is a module, ``plugins.kalshi_desk.x`` absolute ones too."""
    package_parts = name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = package_parts[:len(package_parts) - (node.level - 1)] if node.level > 1 else package_parts
                stem = ".".join([*base, *(node.module.split(".") if node.module else [])])
            elif node.module and node.module.startswith("plugins.kalshi_desk"):
                stem = node.module.removeprefix("plugins.kalshi_desk").lstrip(".")
            else:
                continue
            if stem in known or stem == "":
                found.add(stem)
            for alias in node.names:
                child = f"{stem}.{alias.name}" if stem else alias.name
                if child in known:
                    found.add(child)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("plugins.kalshi_desk."):
                    found.add(alias.name.removeprefix("plugins.kalshi_desk."))
    return found - {name}


def test_no_import_path_leads_from_the_contest_the_opening_rule_or_a_feed_thread_to_the_live_send():
    known = _module_names()
    graph = {name: _imported(name, path, known) for name, path in known.items()}
    assert {"cup.runner", "opening", "feed", "live", "live_desk"} <= set(graph), "the graph reads the real plugin"
    assert "live" in graph["live_desk"], "the walk sees an import path where there is one"
    starts = {name for name in graph if name == "cup" or name.startswith("cup.")} | UNATTENDED
    reached, todo, via = set(), list(starts), {}
    while todo:
        name = todo.pop()
        if name in reached:
            continue
        reached.add(name)
        for child in graph.get(name, ()):
            via.setdefault(child, name)
            todo.append(child)
    paths = []
    for name in sorted(reached & LIVE_SEND):
        chain = [name]
        while chain[-1] in via and chain[-1] not in starts:
            chain.append(via[chain[-1]])
        paths.append(" <- ".join(chain))
    assert paths == []


def test_the_live_send_refuses_any_call_that_is_not_a_confirm_the_desk_prepared_and_a_person_saw(homes, keychain,
                                                                                                    connect):
    """The send takes only a client order id the desk minted on prepare and the digest of the terms the confirm
    showed. Anything else is refused before Kalshi is asked anything."""
    from plugins.kalshi_desk import live, seal
    root, _bot = homes
    connect(root)
    write_config(root, LIVE_ON)
    seal.seal_from_desk(root, True, 500, 800)
    no_position = (200, {"market_positions": [], "event_positions": [], "cursor": ""})
    transport = FakeTransport(no_position)
    conn = live.Connector(transport=transport)
    refused = []
    for cid, digest in (("made-up", "0" * 64), ("desk-" + "0" * 32, "0" * 64), ("desk-1", "not a digest"),
                        (None, None)):
        with pytest.raises(KalshiError) as exc:
            conn.send_prepared(cid, digest)
        refused.append(exc.value.status)
    assert refused == [404, 404, 400, 400]
    confirm = conn.prepare_order(ticker="KXBTC15M-26DEC031215-15", side="yes", price_cents=40, count=1)
    with pytest.raises(KalshiError) as exc:
        conn.send_prepared(confirm["client_order_id"], "f" * 64)
    assert exc.value.status == 409, "a digest of other terms than the confirm showed"
    assert transport.posts() == [] and conn.journal_rows() == [], "nothing was sent and nothing was journaled"


def test_in_live_mode_the_snapshot_and_portfolio_say_live_and_every_paper_number_is_still_the_paper_books(desk):
    """Live is the Kalshi account's mode; the Portfolio, the rail, the ticket and the top bar's cash read the paper
    book in both modes, and /portfolio says so (``source: paper``) beside the desk's real mode."""
    client, feed, _http, _writes, _cup, kalshi, cfg = desk

    def ok(method, path, **kwargs):
        response = client.request(method, PREFIX + path, **kwargs)
        assert response.status_code == 200, f"{method} {path}: {response.status_code} {response.text}"
        return response.json()

    feed.touch(phone.WINDOW, [])
    feed.read_book_once()
    ok("POST", "/paper", json={"ticker": phone.WINDOW, "side": "yes", "action": "buy", "limit_cents": 62,
                               "contracts": 1, "market_open": iso(phone.OPEN), "market_close": iso(phone.CLOSE)})
    paper_shot, paper_book = ok("GET", "/snapshot"), ok("GET", "/portfolio")
    ok("POST", "/live/key/generate", json={"environment": "production", "replace": False})
    ok("POST", "/live/key/id", json={"environment": "production", "api_key_id": phone.KEY_ID})
    cfg["kalshi"]["mode"] = "live"
    live_shot, live_book = ok("GET", "/snapshot"), ok("GET", "/portfolio")
    assert (paper_shot["mode"], live_shot["mode"]) == ("paper", "live")
    assert (paper_book["mode"], live_book["mode"]) == ("paper", "live")
    assert live_book["source"] == "paper"
    for key in ("summary", "positions", "orders", "history"):
        assert live_book[key] == paper_book[key], f"/portfolio {key} is the paper book's in Live too"
    assert live_shot["paper"]["summary"] == paper_shot["paper"]["summary"], "the top bar's paper cash"
    assert kalshi.writes == []
