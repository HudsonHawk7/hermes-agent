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
        return _part("desk").snapshot(config_reader(), writable=writer is not None)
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
