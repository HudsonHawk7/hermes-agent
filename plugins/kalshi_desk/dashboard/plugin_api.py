"""Hermes imports this file by path and mounts router at /api/plugins/kalshi_desk/.

Key values are never read into a response and never logged. No route accepts a private key: the desk makes its own
key pair (``/live/key/generate``) and answers only the public half. ``/live/key/id`` is the one route that accepts
a key value, the Key ID Kalshi shows, write-only.
"""
import importlib
import importlib.util
import json
import logging
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

PLUGIN_DIR = Path(__file__).resolve().parents[1]
PACKAGE = "hermes_plugins_kalshi_desk_api"
router = APIRouter()
logger = logging.getLogger(__name__)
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


def require_dashboard_session(request: Request):
    """Hermes's own guard for sensitive routes (session token, gated-mode session, native Desktop grant, or the
    plugin host's forwarded admission). A Hermes without it keeps the key routes shut."""
    try:
        from hermes_cli.web_server import _require_token
    except Exception:
        raise HTTPException(status_code=503, detail="this Hermes cannot guard the key routes") from None
    _require_token(request)


def _key_store(home=None, environment="production"):
    return _part("keystore").KeyStore(home if home is not None else profile_home(), environment)


def _owner_key_presence():
    """The key store's "set" / "not set" on the owner's desk; None on any other desk (no key state shown)."""
    try:
        return _key_store().presence()
    except Exception:
        return None


def _key_answer(action):
    try:
        return action()
    except Exception as exc:
        status = getattr(exc, "status", None)
        if status is None:  # not one of the desk's named refusals: say what kind, never the text
            raise HTTPException(status_code=500, detail=f"the key was not handled ({type(exc).__name__})") from None
        raise HTTPException(status_code=status, detail=str(exc)) from None


@router.get("/live/key", dependencies=[Depends(require_dashboard_session)])
def live_key(environment: str = "production"):
    return _key_answer(lambda: _key_store(environment=environment).presence())


PASTE_REFUSED = ("This desk only uses a key it made itself. Create one in the Account widget and register its public "
                 "key on Kalshi; a private key is never pasted in.")


@router.post("/live/key", dependencies=[Depends(require_dashboard_session)])
def live_key_paste():
    """The old paste route, kept only to refuse in words. The body is never read, so a pasted key is not parsed,
    stored or logged."""
    raise HTTPException(status_code=410, detail=PASTE_REFUSED)


def _settled_config():
    """The config this snapshot shows. On the owner's desk it is read inside the seal lock, and a live seal that
    config no longer matches (switched off, cap changed) is revoked in the same step, so a config-only OFF followed
    by a config-only ON stays OFF and a read taken before an arm can never undo it. A bot's desk has no seal.
    A revoke that cannot finish is logged, not shown: the next send refuses in words.

    Returns ``(cfg, live_mode)``: ``live_mode`` is whether this desk can choose Live (``live_desk.live_mode``), or
    None on a desk that is not the owner's."""
    home = profile_home()
    if not _is_owner(home):
        return config_reader(), None
    desk = _part("live_desk")
    try:
        cfg, _revoked = desk.settled_config(home, config_reader)
    except Exception as exc:
        logger.warning("kalshi desk: the live seal could not be settled on snapshot: %s", exc)
        cfg = config_reader()
    try:
        return cfg, desk.live_mode(home, cfg)
    except Exception as exc:
        return cfg, {"available": False, "reason": f"The desk could not read its key store ({type(exc).__name__})."}


def _is_owner(home):
    try:
        _part("owner").require_owner_home(home)
    except _part("errors").KalshiError:
        return False
    return True


@router.get("/snapshot")
def snapshot():
    try:
        writer, _unsetter = settings_writers()
        cfg, live_mode = _settled_config()
        feed = shared_feed()
        # a resting paper limit fills only from a book the feed read in the last 2 s, never the listed quote
        return _part("desk").snapshot(cfg, client=public_client(), writable=writer is not None,
                                      key_presence=_owner_key_presence(), books=feed.fresh_book,
                                      endpoints=feed.endpoints, live_mode=live_mode)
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
        )
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return {"placement": row}


@router.post("/paper/close")
def paper_close(body: dict):
    """Close a held paper position at the book bid, now. The one Sell the desk offers."""
    _refuse_secrets(body)
    try:
        client = public_client()
        row = _part("paper").close(config_reader(), body.get("id"), client, book_reader=_fill_book_reader(client),
                                   test_data=bool(shared_feed().endpoints.get("test_data")))
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return {"placement": row}


MODE_BODIES = {"paper": ("mode",), "live": ("mode", "environment", "order_cap_usd", "daily_cap_usd")}


@router.post("/mode", dependencies=[Depends(require_dashboard_session)])
async def mode(request: Request):
    """The desk's one mode control. On the owner's desk choosing Live is the arming click and choosing Paper the off
    (``live_desk.set_mode``); a Live click names the environment and both caps the desk showed. Any other desk is
    paper only. Behind the dashboard session guard like every live route."""
    raw = await request.body()
    try:
        wanted = json.loads(raw).get("mode") if raw.strip() else None
    except (ValueError, AttributeError):
        wanted = None
    body = await _live_body(request, MODE_BODIES.get(wanted, ("mode",)))
    writer, _unsetter = settings_writers()
    home = profile_home()
    if _is_owner(home):
        return await run_in_threadpool(_live_answer, lambda: _desk().set_mode(home, config_reader, writer, body))
    return _live_answer(lambda: _part("desk").set_mode(config_reader(), body, writer))


@router.post("/opening/rule")
def opening_rule(body: dict):
    _refuse_secrets(body)
    try:
        return _part("opening").save_rule(config_reader(), body)
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None


# ---- the owner's live desk and settings ---------------------------------------------------------------------------
# Every route: Hermes's own session guard first (``_require_token``: 401 without the dashboard session), then the
# owner's default home, checked on the request's own profile scope (a bot profile's desk gets 403), then the work on
# a worker thread. The answer is plain JSON; a key or secret is never in it and never logged.

MAX_LIVE_BODY_BYTES = 4 * 1024


async def _live_body(request, keys, allow=frozenset()):
    """The JSON object a live route takes, exactly ``keys``; refused in words that never repeat what was sent. A key
    field is refused unless the route names it in ``allow`` (only the Key ID route does)."""
    raw = await request.body()
    if len(raw) > MAX_LIVE_BODY_BYTES:
        raise HTTPException(status_code=413, detail="the body is too large")
    try:
        body = json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise HTTPException(status_code=400, detail="the body must be a JSON object") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="the body must be a JSON object")
    if REFUSED_BODY_KEYS.difference(allow).intersection(body):
        raise HTTPException(status_code=400, detail="key fields are not accepted on this desk")
    if set(body) != set(keys):
        takes = ", ".join(sorted(keys)) or "no fields"
        raise HTTPException(status_code=400, detail=f"this route takes exactly: {takes}")
    return body


def _live_answer(action):
    try:
        return action()
    except HTTPException:
        raise
    except Exception as exc:
        status = getattr(exc, "status", None)
        if status is None:  # not one of the desk's named refusals: say what kind, never the text
            raise HTTPException(status_code=500,
                                detail=f"the desk could not finish that ({type(exc).__name__})") from None
        raise HTTPException(status_code=status, detail=str(exc)) from None


async def _owner_work(work):
    """Run ``work(home)`` for the owner's desk only. The home is resolved and checked on the request's scope,
    before the work moves to a worker thread (which carries the same scope)."""
    home = profile_home()
    _live_answer(lambda: _part("owner").require_owner_home(home))
    return await run_in_threadpool(_live_answer, lambda: work(home))


def _desk():
    return _part("live_desk")


@router.get("/live/status", dependencies=[Depends(require_dashboard_session)])
async def live_status():
    writer, _unsetter = settings_writers()
    return await _owner_work(lambda home: _desk().status(home, config_reader, writer))


@router.post("/live/arm", dependencies=[Depends(require_dashboard_session)])
async def live_arm(request: Request):
    body = await _live_body(request, ("order_cap_usd", "daily_cap_usd", "environment"))
    writer, _unsetter = settings_writers()
    return await _owner_work(lambda home: _desk().arm(home, config_reader, writer, body))


@router.post("/live/key/generate", dependencies=[Depends(require_dashboard_session)])
async def live_key_generate(request: Request):
    body = await _live_body(request, ("environment", "replace"))
    return await _owner_work(lambda home: _desk().generate_key(home, body))


@router.post("/live/key/id", dependencies=[Depends(require_dashboard_session)])
async def live_key_id(request: Request):
    body = await _live_body(request, ("environment", "api_key_id"), allow=frozenset({"api_key_id"}))
    return await _owner_work(lambda home: _desk().save_key_id(home, body))


@router.post("/live/key/test", dependencies=[Depends(require_dashboard_session)])
async def live_key_test(request: Request):
    body = await _live_body(request, ("environment",))
    return await _owner_work(lambda home: _desk().test_key(home, body))


@router.post("/live/key/clear", dependencies=[Depends(require_dashboard_session)])
async def live_key_clear(request: Request):
    body = await _live_body(request, ("environment",))
    return await _owner_work(lambda home: _desk().disconnect(home, body))


@router.get("/live/balance", dependencies=[Depends(require_dashboard_session)])
async def live_balance():
    return await _owner_work(lambda _home: _desk().balance(config_reader))


@router.get("/live/orders", dependencies=[Depends(require_dashboard_session)])
async def live_orders(ticker: str | None = None):
    return await _owner_work(lambda _home: _desk().open_orders(config_reader, ticker))


@router.get("/live/fills", dependencies=[Depends(require_dashboard_session)])
async def live_fills(ticker: str | None = None, limit: int = 100):
    return await _owner_work(lambda _home: _desk().fills(config_reader, ticker, limit))


@router.get("/live/positions", dependencies=[Depends(require_dashboard_session)])
async def live_positions():
    return await _owner_work(lambda _home: _desk().positions(config_reader))


@router.post("/live/ticket/prepare", dependencies=[Depends(require_dashboard_session)])
async def live_ticket_prepare(request: Request):
    body = await _live_body(request, ("ticker", "side", "price_cents", "count", "environment"))
    return await _owner_work(lambda _home: _desk().prepare(config_reader, body))


@router.post("/live/ticket/send", dependencies=[Depends(require_dashboard_session)])
async def live_ticket_send(request: Request):
    body = await _live_body(request, ("client_order_id", "terms_digest"))
    return await _owner_work(lambda _home: _desk().send(config_reader, body))


@router.post("/live/orders/cancel", dependencies=[Depends(require_dashboard_session)])
async def live_order_cancel(request: Request):
    body = await _live_body(request, ("order_id", "ticker", "environment"))
    return await _owner_work(lambda _home: _desk().cancel(config_reader, body))


@router.post("/live/orders/reconcile", dependencies=[Depends(require_dashboard_session)])
async def live_order_reconcile(request: Request):
    body = await _live_body(request, ("client_order_id", "environment"))
    return await _owner_work(lambda _home: _desk().reconcile(config_reader, body))


@router.get("/settings", dependencies=[Depends(require_dashboard_session)])
async def desk_settings_view():
    writer, _unsetter = settings_writers()
    return await _owner_work(lambda home: _desk().settings_view(home, config_reader, writer))


@router.post("/settings", dependencies=[Depends(require_dashboard_session)])
async def desk_settings_write(request: Request):
    body = await _live_body(request, ("setting", "value"))
    writer, unsetter = settings_writers()
    return await _owner_work(lambda home: _desk().settings_write(home, config_reader, writer, unsetter, body))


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
