"""Hermes imports this file by path and mounts router at /api/plugins/kalshi_desk/.

Key values are never read into a response and never logged.
"""
import importlib
import importlib.util
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException

PLUGIN_DIR = Path(__file__).resolve().parents[1]
PACKAGE = "hermes_plugins_kalshi_desk_api"
router = APIRouter()
REFUSED_BODY_KEYS = frozenset({
    "api_key_id", "private_key", "kalshi.api_key_id", "kalshi.private_key",
    "KALSHI_API_KEY_ID", "KALSHI_PRIVATE_KEY",
})


def load_package():
    if PACKAGE in sys.modules:
        return sys.modules[PACKAGE]
    spec = importlib.util.spec_from_file_location(
        PACKAGE, PLUGIN_DIR / "__init__.py", submodule_search_locations=[str(PLUGIN_DIR)]
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("kalshi desk package did not load")
    module = importlib.util.module_from_spec(spec)
    module.__package__ = PACKAGE
    module.__path__ = [str(PLUGIN_DIR)]
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)
    return module


def _part(name):
    load_package()
    return importlib.import_module(PACKAGE + "." + name)


def config_reader():
    from hermes_cli.config import load_config_readonly
    return load_config_readonly()


def settings_writers():
    """Hermes's own config writers, what `hermes config set` and `unset` run. The plugin host is bound to one
    profile's home, so they write that profile's config.yaml, and the next read sees it (load_config is cached
    on the file signature). A Hermes without them keeps the desk read-only and the pane says so."""
    try:
        from hermes_cli import config as hermes_config
    except Exception:
        return None, None
    return getattr(hermes_config, "set_config_value", None), getattr(hermes_config, "unset_config_value", None)


def profile_home():
    from hermes_constants import get_hermes_home
    return get_hermes_home()


def _refuse_secrets(body):
    if not isinstance(body, dict):
        return
    found = REFUSED_BODY_KEYS.intersection(body)
    if found:
        raise HTTPException(status_code=400, detail="key fields are not accepted on this desk")


@router.get("/snapshot")
def snapshot():
    try:
        writer, _unsetter = settings_writers()
        cfg = config_reader()
        feed = shared_feed()
        feed.set_pinned(_part("watchlist").read(cfg)[0])
        # a resting paper limit fills only from a book the feed read in the last 2 s, never the listed quote
        return _part("desk").snapshot(cfg, client=public_client(), writable=writer is not None,
                                      books=feed.fresh_book, endpoints=feed.endpoints)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.post("/paper/setup")
def paper_setup(body: dict):
    """The GM turns paper trading on from the desk. Writes the named settings through Hermes's writer; never a
    key, never a live switch (``paper.setup`` refuses those before writing anything)."""
    _refuse_secrets(body)
    writer, unsetter = settings_writers()
    try:
        return _part("paper").setup(config_reader(), body, writer, profile_home(), unsetter=unsetter)
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None


@router.get("/ticket")
def ticket():
    return _part("desk").ticket(config_reader())


def _fill_book_reader(client):
    """A paper fill's book: the feed's own when at most 2 s old, else one depth-5 read through this request's
    client (the same addresses the feed reads from)."""
    feed = shared_feed()
    return lambda ticker: feed.book_for_fill(ticker, client)


@router.post("/paper")
def paper(body: dict):
    _refuse_secrets(body)
    try:
        cfg = config_reader()
        feed = shared_feed()
        # the pane sends the market's own open and close so the desk knows when to ask for the result
        row = _part("paper").propose(
            cfg,
            str(body.get("ticker") or ""),
            body.get("side"),
            body.get("action"),
            body.get("limit_cents"),
            body.get("contracts"),
            market_open=body.get("market_open"),
            market_close=body.get("market_close"),
            book_reader=_fill_book_reader(public_client()),
            test_data=bool(feed.endpoints.get("test_data")),
            title=body.get("title"),
        )
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return {"placement": row}


@router.post("/paper/cancel")
def paper_cancel(body: dict):
    """Cancel one resting paper order (``{id}``) or every one resting on a market (``{ticker}``)."""
    _refuse_secrets(body)
    try:
        return _part("paper").cancel(config_reader(), row_id=body.get("id"), ticker=body.get("ticker"))
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 400), detail=str(exc)) from None


@router.post("/paper/edit")
def paper_edit(body: dict):
    """Change a resting paper order's contracts and/or limit. An edit that reaches the book fills by the ticket's rule,
    priced from the same book a fill is."""
    _refuse_secrets(body)
    try:
        row = _part("paper").edit(config_reader(), body.get("id"), contracts=body.get("contracts"),
                                  limit_cents=body.get("limit_cents"), book_reader=_fill_book_reader(public_client()))
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 400), detail=str(exc)) from None
    return {"placement": row}


@router.get("/portfolio")
def portfolio():
    """The portfolio in the one shape every account answers with (README-widgets.md). Reads the ledger and the
    feed's memory; never the network."""
    try:
        cfg = config_reader()
        feed = shared_feed()
        mode, _note = _part("desk").mode_view(cfg)
        return _part("portfolio").build(cfg, books=lambda ticker: feed.fresh_book(ticker, max_age=3.0), mode=mode)
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 502), detail=str(exc)) from None


@router.post("/watchlist")
def watchlist(body: dict):
    """Pin or unpin a market: ``{ticker, pinned}``, written to kalshi.watchlist through Hermes's writer."""
    _refuse_secrets(body)
    writer, _unsetter = settings_writers()
    try:
        answer = _part("watchlist").change(config_reader(), body, writer)
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 400), detail=str(exc)) from None
    shared_feed().set_pinned(answer["tickers"])
    return answer


@router.get("/markets/search")
def markets_search(q: str | None = None):
    """Every open Kalshi market whose words hold the query's, at most 25 (search.py says how and its limits)."""
    try:
        return _part("search").shared().search(public_client(), q)
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 502), detail=str(exc)) from None


@router.post("/paper/close")
def paper_close(body: dict):
    """Close a held paper position at the book bid, now, or refuse; a sell that may rest is POST /paper with
    ``action: sell``."""
    _refuse_secrets(body)
    try:
        client = public_client()
        row = _part("paper").close(config_reader(), body.get("id"), client, book_reader=_fill_book_reader(client),
                                   test_data=bool(shared_feed().endpoints.get("test_data")))
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return {"placement": row}


@router.post("/mode")
def mode(body: dict):
    """The desk's one mode, paper or live. Live is refused in words while this build has no live trading."""
    _refuse_secrets(body)
    writer, _unsetter = settings_writers()
    try:
        return _part("desk").set_mode(config_reader(), body, writer)
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 400), detail=str(exc)) from None


@router.post("/opening/rule")
def opening_rule(body: dict):
    _refuse_secrets(body)
    try:
        return _part("opening").save_rule(config_reader(), body)
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None


# ---- the canvas: real-time feed, market picker, one market's history -------------------------------------------

def shared_feed():
    """The process's feed. Its read addresses come from the config the first time it is made, and only then."""
    return _part("feed").shared(lambda: _part("settings").saved_endpoints(config_reader()))


def public_client():
    endpoints = shared_feed().endpoints
    return _part("public").PublicClient(base=endpoints["public_base"], spot_url=endpoints["spot_rest"])


def owner():
    return _part("desk").owner_name(profile_home())


@router.get("/live")
def live(ticker: str | None = None, tickers: str | None = None, since_seq: int | None = None,
         books: str | None = None):
    """The feed's memory, now. Watches the asked-for markets for 30 s, reads the asked-for books, and starts the feed
    if it is idle; never a network call, a config read or a ledger read inside the request (the config is read once,
    when the process's feed is first made)."""
    feed = _part("feed")
    try:
        selected, others = feed.parse_watch(ticker, tickers)
        booked = feed.parse_books(books)
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 400), detail=str(exc)) from None
    shared = shared_feed()
    others, booked = shared.plan(selected, others, booked)
    shared.touch(selected, others, books=booked)
    return shared.live(selected, others, since_seq=since_seq, owner=owner(), books=booked)


@router.get("/markets/list")
def markets_list(series: str | None = None, event: str | None = None):
    try:
        return _part("desk").markets_list(config_reader(), public_client(), series=series, event=event)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.get("/market/history")
def market_history(ticker: str, minutes: int | None = None):
    try:
        return _part("desk").market_history(config_reader(), ticker, minutes=minutes, client=public_client())
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status", 502), detail=str(exc)) from None


# ---- the Kalshi Cup: files only; the runner thread is never asked anything ---------------------------------------

CUP_NOW_STALE_MS = 10_000
CUP_OWNER_STALE_MS = 15_000
CUP_LADDER_COLUMNS = (
    "net_cc", "pooled_hours", "pooled_hours_won", "pooled_net_cc", "peak_stake", "peak_stake_cc",
    "peak_hourly_exposure", "peak_hourly_exposure_cc", "longest_losing_run", "at_cap_bets", "at_cap_losses",
    "net_without_worst_run_cc", "four_loss_run_chance", "skips_thin_book", "skips_ask_out_of_range",
    "skips_while_stake_high", "stale_ladder_bets", "saved_cc", "at_risk_cc", "lowest_at_risk_cc",
)
CUP_TABLES = ("combined", "m15", "hourly")


def cup_folder():
    return _part("cup.lock").cup_dir()


def cup_default_root():
    from hermes_constants import get_default_hermes_root
    return get_default_hermes_root()


def cup_clock_ms():
    import time
    return time.time_ns() // 1_000_000


def cup_pid():
    import os
    return os.getpid()


class _CupRefused(Exception):
    def __init__(self, status, sentence):
        super().__init__(sentence)
        self.status = status


def _cup_route(handler):
    """Every Cup error reaches the screen as one plain sentence, never a stack trace."""
    import functools

    @functools.wraps(handler)
    def wrapped(*args, **kwargs):
        try:
            return handler(*args, **kwargs)
        except _CupRefused as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from None
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"The cup's files could not be read: {exc}") from None
    return wrapped


def _cup_json(name):
    import json
    path = cup_folder() / name
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    except ValueError as exc:
        raise _CupRefused(500, f"{name} is not readable JSON ({exc})") from None


def _cup_store():
    return _part("cup.store").CupStore(cup_folder(), None)


def _cup_events(store):
    try:
        stat = store.events_path.stat()
        key = (stat.st_size, stat.st_mtime_ns)
    except FileNotFoundError:
        key = (0, 0)
    return key, store.events() if key != (0, 0) else []


def _cup_board(cup):
    """The runner's ``standings.json`` for this cup, or None when it has not written one yet."""
    body = _cup_json(_part("cup.board").STANDINGS_FILE)
    return body if body is not None and body.get("cup_id") == cup["id"] else None


def _cup_about_hours(target):
    windows_mod = _part("cup.windows")
    per_hour = windows_mod.HOURLY_MS // windows_mod.M15_MS + 1
    return -(-target // per_hour)


def _cup_now():
    body = _cup_json(_part("cup.runner").NOW_FILE)
    if body is None:
        return None, None
    age = cup_clock_ms() - body.get("ts_ms", 0)
    return body, age


def _cup_runner_view(now_body, now_age):
    owner = _cup_json(_part("cup.lock").OWNER_FILE)
    fresh_now = now_body is not None and now_age <= CUP_NOW_STALE_MS
    problems = now_body.get("problems", []) if fresh_now else []
    if owner is None:
        return {"state": "no runner", "owner_pid": None, "heartbeat_age_s": None, "problems": problems}
    age_ms = cup_clock_ms() - owner["heartbeat_ms"]
    view = {"owner_pid": owner["pid"], "heartbeat_age_s": round(age_ms / 1000, 1), "problems": problems}
    if age_ms > CUP_OWNER_STALE_MS:
        return dict(view, state="no runner")
    if owner["pid"] == cup_pid():
        return dict(view, state="running")
    return dict(view, state=f"standby here, owner pid {owner['pid']}")


def _cup_paused(cup, store):
    paused = False
    for record in store.read_controls(after=cup.get("control_seq", 0)):
        if record["command"] in ("pause", "resume"):
            paused = record["command"] == "pause"
    return paused


def _cup_standings_note(board, behind):
    if not behind:
        return None
    if board is None:
        return "No standings yet: the contest runner works them out after each window."
    return f"Standings as of window {board['scored']}; window {board['scored'] + 1} is being scored."


@router.get("/cup")
@_cup_route
def cup_status():
    """cup.json, standings.json and now.json (plus the owner and control files the runner view and pause need);
    never the event log and never a standings run: the runner writes standings.json off its tick."""
    store = _cup_store()
    cup = store.load_cup()
    now_body, now_age = _cup_now()
    runner_view = _cup_runner_view(now_body, now_age)
    fresh_now = now_body is not None and now_age <= CUP_NOW_STALE_MS
    if cup is None:
        target = _part("cup.runner").TARGET
        return {
            "cup": {"status": "not started", "scored": 0, "target": target, "in_flight": 0,
                    "starts_at": None, "sha": None, "primary": None, "primary_group": [], "paused": False,
                    "test_data": False,
                    "about_hours": _cup_about_hours(target)},
            "runner": runner_view, "void_rate_by_hour": [], "tables": {name: [] for name in CUP_TABLES},
            "ladder": [], "verdict": {"state": "not started", "text": "No cup has been started.", "leader": None,
                                      "primary": None},
            "verdicts": {}, "windows": [], "standings_as_of_window": None, "standings_ts_ms": None,
            "standings_ms": None, "standings_behind": False, "standings_note": None,
        }
    board = _cup_board(cup)
    behind = board is None or (fresh_now and (now_body.get("scored"), now_body.get("closed")) !=
                               (board["scored"], board["closed"]))
    scored = now_body["scored"] if fresh_now else (board["scored"] if board else 0)
    in_flight = now_body["in_flight"] if fresh_now else (board["in_flight"] if board else 0)
    if fresh_now:
        status = now_body["status"]
    else:
        status = "finished" if scored >= cup["target"] else "waiting for a runner"
    tables = dict(board["tables"]) if board else {name: [] for name in CUP_TABLES}
    by_family = {name: {row["id"]: row for row in tables[name]} for name in ("m15", "hourly")}
    runner_mod = _part("cup.runner")
    ladder = []
    for row in tables["combined"]:
        if row["id"] in (*cup.get("primary_group", []), *runner_mod.LUCK_CONTROLS):
            ladder.append({"id": row["id"], "says": row["says"], "control": row["control"],
                           **{column: row[column] for column in CUP_LADDER_COLUMNS},
                           "m15_net_cc": by_family["m15"].get(row["id"], {}).get("net_cc"),
                           "hourly_net_cc": by_family["hourly"].get(row["id"], {}).get("net_cc")})
    waiting = {"state": "waiting", "text": "No standings yet: the contest runner works them out after each window.",
               "leader": None}
    return {
        "cup": {"status": status, "scored": scored, "target": cup["target"], "in_flight": in_flight,
                "starts_at": cup["starts_ms"], "sha": cup["rules_sha256"], "primary": cup.get("primary"),
                "primary_group": cup.get("primary_group", []), "paused": _cup_paused(cup, store),
                "test_data": cup.get("test_data") is True,
                "about_hours": _cup_about_hours(cup["target"])},
        "runner": runner_view,
        "void_rate_by_hour": board["void_rate_by_hour"] if board else [],
        "tables": tables,
        "ladder": ladder,
        "verdict": dict(board["verdict"] if board else waiting, primary=cup.get("primary")),
        "verdicts": board["verdicts"] if board else {},
        "windows": board["windows"] if board else [],
        "standings_as_of_window": board["scored"] if board else None,
        "standings_ts_ms": board["ts_ms"] if board else None,
        "standings_ms": board["standings_ms"] if board else None,
        "standings_behind": behind,
        "standings_note": _cup_standings_note(board, behind),
    }


@router.get("/cup/now")
@_cup_route
def cup_now():
    body, age = _cup_now()
    if body is None:
        raise _CupRefused(404, "The cup runner has not written what it is doing yet.")
    return dict(body, age_ms=age, stale=age > CUP_NOW_STALE_MS)


@router.get("/cup/rules")
@_cup_route
def cup_rules():
    cup = _cup_store().load_cup()
    rules_mod = _part("cup.rules")
    frozen = cup is not None
    listed = cup["rules"] if frozen else rules_mod.load_default()
    runner_mod = _part("cup.runner")
    return {"frozen": frozen,
            "primary": cup.get("primary") if frozen else runner_mod.PRIMARY,
            "primary_group": cup.get("primary_group", []) if frozen else list(runner_mod.PRIMARY_GROUP),
            "rules": [{"id": rule["id"], "owner": rule["owner"], "control": rule["control"],
                       "family": rule["family"], "says": rules_mod.says(rule), "rule": rule}
                      for rule in listed]}


def _cup_require():
    store = _cup_store()
    cup = store.load_cup()
    if cup is None:
        raise _CupRefused(404, "No cup has been started.")
    return cup, store


def _cup_window_nets(events, window_id):
    """{strategy: net in cc or None while a held market has not settled}."""
    engine = _part("cup.engine")
    fills, settles = {}, []
    for event in events:
        if event.get("window") != window_id:
            continue
        if event["kind"] == "fill":
            fills.setdefault(event["strategy"], []).append(event)
        elif event["kind"] == "settle":
            settles.append(event)
    nets = {}
    for strategy, seen in fills.items():
        try:
            nets[strategy] = engine.score_window(seen, settles)
        except ValueError:
            nets[strategy] = None
    return nets


@router.get("/cup/window")
@_cup_route
def cup_window(id: str):
    _cup, store = _cup_require()
    _key, events = _cup_events(store)
    mine =[event for event in events if event.get("window") == id]
    opened = next((event for event in mine if event["kind"] == "window_open"), None)
    if opened is None:
        raise _CupRefused(404, f"No window {id} in this cup.")
    void = next((event["reason"] for event in mine if event["kind"] == "void" and event.get("strategy") is None),
                None)
    summary_file = _cup_json(f"windows/{id.replace(':', '_')}.json")
    return {
        "summary": {"id": id, "family": opened["family"], "n": opened["n"], "opens_ms": opened["opens_ms"],
                    "closes_ms": opened["closes_ms"], "legs": opened["legs"],
                    "closed": any(event["kind"] == "window_close" for event in mine),
                    "settles": {event["ticker"]: event["result"] for event in mine if event["kind"] == "settle"},
                    "void": void, "nets_cc": _cup_window_nets(events, id), "file": summary_file},
        "events": mine,
    }


@router.get("/cup/strategy")
@_cup_route
def cup_strategy(id: str):
    cup, store = _cup_require()
    rule = next((rule for rule in cup["rules"] if rule["id"] == id), None)
    if rule is None:
        raise _CupRefused(404, f"No rule {id} in this cup.")
    _key, events = _cup_events(store)
    engine = _part("cup.engine")
    by_window = {}
    for event in events:
        by_window.setdefault(event.get("window"), []).append(event)
    opened = [event for event in events if event["kind"] == "window_open" and event.get("n") is not None
              and rule["family"] in ("both", event["family"])]
    nets = {"m15": [], "hourly": []}
    results = []
    for event in sorted(opened, key=lambda item: (item["closes_ms"], item["family"] != "m15", item["window"])):
        window, family = event["window"], event["family"]
        mine = by_window.get(window, [])
        line = {"window": window, "family": family, "n": event["n"], "opens_ms": event["opens_ms"],
                "closes_ms": event["closes_ms"], "net_cc": None, "bet": None, "result": None, "void": None,
                "skip_reason": None, "next_bet": None, "at_cap": None}
        void = next((item.get("reason") for item in mine
                     if item["kind"] == "void" and item.get("strategy") in (None, id)), None)
        if void is not None:
            results.append(dict(line, result="void", void=void))
            continue
        settles = [item for item in mine if item["kind"] == "settle"]
        if not settles:
            continue
        fills = [item for item in mine if item["kind"] == "fill" and item.get("strategy") == id]
        try:
            net = engine.score_window(fills, settles) if fills else 0
        except ValueError:
            continue
        if fills:
            nets[family].append(net)
        skips = [item["reason"] for item in mine if item["kind"] == "skip" and item.get("strategy") == id]
        next_bet, at_cap = engine.ladder(rule, tuple(nets[family]))
        bet = sum(item["contracts"] for item in fills if item["action"] == "buy" and item["why"] == "entry")
        results.append(dict(line, net_cc=net, bet=bet or None, next_bet=next_bet, at_cap=at_cap,
                            result=("won" if net > 0 else "lost" if net < 0 else "even") if fills else "did not trade",
                            skip_reason=None if fills or not skips else skips[-1]))
    return {"id": id, "says": _part("cup.rules").says(rule), "rule": rule, "windows": results,
            "ladder_path": [item["bet"] for item in results if item["bet"] is not None]}


def _cup_post(command):
    store = _cup_store()
    return {"posted": store.write_control(command)}


@router.post("/cup/start")
@_cup_route
def cup_start(body: dict | None = None):
    if not isinstance(body, dict) or body.get("confirm") is not True:
        raise _CupRefused(400, 'Starting a cup needs {"confirm": true}; nothing was posted.')
    owner = _cup_json(_part("cup.lock").OWNER_FILE)
    mine = str(cup_default_root())
    if owner is not None and owner.get("root") != mine:
        raise _CupRefused(409, f"This process's Hermes root is {mine}, but the cup runner's is {owner.get('root')}; "
                               "start the cup from the runner's Hermes.")
    cup = _cup_store().load_cup()
    if cup is not None:
        raise _CupRefused(409, f"A cup is already here ({cup['id']}); archive it before starting a new one.")
    return _cup_post("start")


@router.post("/cup/pause")
@_cup_route
def cup_pause():
    return _cup_post("pause")


@router.post("/cup/resume")
@_cup_route
def cup_resume():
    return _cup_post("resume")


def _start_cup_runner():
    """The web server mounts these routes when it starts, so the runner comes up with the desk closed. A failure is
    logged and never stops the routes from mounting."""
    try:
        _part("cup.runner").ensure_running()
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Kalshi Cup runner hook failed; the desk's routes are mounted without it")


_start_cup_runner()
