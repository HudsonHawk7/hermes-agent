"""Hermes imports this file by path and mounts router at /api/plugins/kalshi_desk/.

Key values are never read into a response and never logged. ``/live/key`` is the one route that accepts them,
write-only: it answers "set" / "not set" and nothing else.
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
KEY_BODY_KEYS = frozenset({"api_key_id", "private_key"})
MAX_KEY_BODY_BYTES = 16 * 1024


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


def _key_store(home=None):
    return _part("keystore").KeyStore(home if home is not None else profile_home())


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
def live_key():
    return _key_answer(lambda: _key_store().presence())


@router.post("/live/key", dependencies=[Depends(require_dashboard_session)])
async def live_key_save(request: Request):
    """Save the owner's Kalshi key id and private key. The body is read here, not by FastAPI's validator, so a
    malformed body is refused in words that never repeat what was sent."""
    raw = await request.body()
    if len(raw) > MAX_KEY_BODY_BYTES:
        raise HTTPException(status_code=413, detail="the key body is too large")
    try:
        body = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="the key body must be a JSON object") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="the key body must be a JSON object")
    if set(body) != KEY_BODY_KEYS:
        raise HTTPException(status_code=400, detail="the key body takes exactly api_key_id and private_key")
    home = profile_home()  # resolved on the request's own scope, before the save moves to a worker thread
    return await run_in_threadpool(_key_answer, lambda: _key_store(home).save(body["api_key_id"], body["private_key"]))


@router.post("/live/key/clear", dependencies=[Depends(require_dashboard_session)])
def live_key_clear():
    return _key_answer(lambda: _key_store().clear())


def _settled_config():
    """The config this snapshot shows. On the owner's desk it is read inside the seal lock, and a live seal that
    config no longer matches (switched off, cap changed) is revoked in the same step, so a config-only OFF followed
    by a config-only ON stays OFF and a read taken before an arm can never undo it. A bot's desk has no seal.
    A revoke that cannot finish is logged, not shown: the next send refuses in words."""
    home = profile_home()
    errors = _part("errors")
    try:
        _part("owner").require_owner_home(home)
    except errors.KalshiError:
        return config_reader()
    try:
        cfg, _revoked = _part("seal").settle(home, config_reader)
        return cfg
    except Exception as exc:
        logger.warning("kalshi desk: the live seal could not be settled on snapshot: %s", exc)
        return config_reader()


@router.get("/snapshot")
def snapshot():
    try:
        writer, _unsetter = settings_writers()
        cfg = _settled_config()
        return _part("desk").snapshot(cfg, writable=writer is not None, key_presence=_owner_key_presence())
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


@router.post("/paper")
def paper(body: dict):
    _refuse_secrets(body)
    try:
        # the pane sends the market's own open and close so the desk knows when to ask for the result
        row = _part("paper").propose(
            config_reader(),
            str(body.get("ticker") or ""),
            body.get("side"),
            body.get("action"),
            body.get("limit_cents"),
            body.get("contracts"),
            market_open=body.get("market_open"),
            market_close=body.get("market_close"),
        )
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return {"placement": row}


@router.post("/paper/close")
def paper_close(body: dict):
    """Close a held paper position at the live bid, now. The one Sell the desk offers."""
    _refuse_secrets(body)
    try:
        row = _part("paper").close(config_reader(), body.get("id"), _part("public").PublicClient())
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return {"placement": row}


@router.post("/opening/rule")
def opening_rule(body: dict):
    _refuse_secrets(body)
    try:
        return _part("opening").save_rule(config_reader(), body)
    except Exception as exc:
        status = getattr(exc, "status", 400)
        raise HTTPException(status_code=status, detail=str(exc)) from None
