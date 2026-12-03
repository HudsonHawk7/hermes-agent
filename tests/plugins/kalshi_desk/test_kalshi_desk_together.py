"""The desk's parts side by side: the Contest's ledger and the paper book stay apart.

The desk is ``plugin_api.py`` loaded by path with fake Kalshi reads (the phone no-secrets fixture); the cup is the
Cup routes' fixture cup, written into the desk's cup folder in tmp_path. Nothing opens a socket.
"""
from __future__ import annotations

from tests.plugins.kalshi_desk.test_kalshi_cup_routes import FIRST, K1, MINUTE, T0, Clock, build
from tests.plugins.kalshi_desk import test_kalshi_phone_no_secrets as phone
from tests.plugins.kalshi_desk.test_kalshi_phone_no_secrets import PREFIX, desk, iso, scan

__all__ = ["desk"]

CUP_PLAYER = "gm-blackjack-a-early"


def _files(folder):
    return {path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8", errors="replace")
            for path in sorted(folder.rglob("*")) if path.is_file()}


def test_a_contest_fill_never_reaches_the_paper_book_and_a_paper_fill_never_reaches_the_contest(desk, tmp_path):
    client, feed, _http, _writes, cup = desk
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
