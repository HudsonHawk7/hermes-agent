"""No agent tool can reach send, cancel, the Kalshi key, or the live switch.

Three independent holds:
1. Import graph: nothing ``tools.py`` or the plugin's ``register`` imports (at any depth, top-level or inside a
   function) is the connector, the key store, the signer, the owner check, the journal, the confirms, the desk
   seal (so no tool can arm the desk by sealing config values), the live routes' logic or the settings writer.
2. Surface: no registered tool is named for or takes an order id, a key, a switch or a cap.
3. Runtime: with the switch ON, caps set and a key planted in config, every tool runs with every live entry
   point booby-trapped, and none of them is touched.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

import plugins.kalshi_desk as package
from plugins.kalshi_desk import keystore, live, seal, signing, tools

PLUGIN_DIR = Path(package.__file__).resolve().parent
LIVE_MODULES = {"live", "keystore", "signing", "owner", "journal", "seal", "confirms", "live_desk", "desk_settings"}
FORBIDDEN_NAME_PARTS = ("order", "cancel", "live", "key", "send", "switch")
FORBIDDEN_PROPERTIES = {"client_order_id", "order_id", "api_key_id", "private_key", "live_orders_enabled",
                        "live_order_cap_usd", "live_daily_cap_usd", "kalshi.live_orders_enabled"}


def _plugin_imports(module_name):
    """Sibling modules ``module_name`` imports, by relative import or by the package's own name."""
    tree = ast.parse((PLUGIN_DIR / f"{module_name}.py").read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1:
                if node.module:
                    found.add(node.module.split(".")[0])
                else:
                    found.update(alias.name for alias in node.names)
            elif node.module and node.module.startswith("plugins.kalshi_desk"):
                rest = node.module.split(".")[2:]
                found.update([rest[0]] if rest else [alias.name for alias in node.names])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("plugins.kalshi_desk."):
                    found.add(alias.name.split(".")[2])
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "import_module":
            raise AssertionError(f"{module_name}.py imports by name at runtime; the graph cannot be checked")
    return {name for name in found if (PLUGIN_DIR / f"{name}.py").exists()}


def _closure(start):
    seen, todo = set(), [start]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo.extend(_plugin_imports(name) - seen)
    return seen


@pytest.mark.parametrize("entry", ["__init__", "tools"])
def test_the_agent_side_never_imports_a_live_module(entry):
    reached = _closure(entry)
    assert "tools" in reached or entry == "tools"
    assert reached & LIVE_MODULES == set(), f"{entry} reaches {sorted(reached & LIVE_MODULES)}"


def test_the_live_modules_exist_so_the_import_check_is_not_vacuous():
    assert {name for name in LIVE_MODULES if (PLUGIN_DIR / f"{name}.py").exists()} == LIVE_MODULES
    assert {"keystore", "signing", "seal"} <= _closure("live")


def test_register_publishes_only_the_read_and_paper_tools(monkeypatch):
    monkeypatch.setattr(package, "materialize_desktop_half", lambda: None)
    registered = []

    class Ctx:
        def register_tool(self, **kwargs):
            registered.append(kwargs)

    package.register(Ctx())
    assert [entry["name"] for entry in registered] == list(tools.TOOLS)


@pytest.mark.parametrize("name", tools.TOOLS)
def test_no_tool_is_named_for_or_takes_an_order_key_or_switch(name):
    lowered = name.lower()
    allowed = {"kalshi_ticket"}  # read-only: draws the locked ticket, reports key state as "not shown here"
    if name not in allowed:
        assert not any(part in lowered for part in FORBIDDEN_NAME_PARTS), name
    properties = set(tools.SCHEMAS[name]["parameters"]["properties"])
    assert properties & FORBIDDEN_PROPERTIES == set()


class Trap(BaseException):
    """BaseException so no ``except Exception`` in a tool can swallow it."""


class FakePublic:
    def get_json(self, path, query=None):
        if path.startswith("/markets/"):
            return {"market": {"ticker": path.rsplit("/", 1)[-1], "status": "open"}}
        if "/candlesticks" in path:
            return {"candlesticks": []}
        return {"markets": []}

    def spot(self):
        return {"source": "test", "amount": "1"}


def test_with_the_switch_on_no_tool_touches_the_connector_key_store_or_signer(monkeypatch, tmp_path):
    def trap(*_args, **_kwargs):
        raise Trap("an agent tool reached a live entry point")

    monkeypatch.setattr(live.Connector, "__init__", trap)
    monkeypatch.setattr(live, "urllib_transport", trap)
    monkeypatch.setattr(keystore.KeyStore, "__init__", trap)
    monkeypatch.setattr(signing, "sign", trap)
    for entry in ("seal_from_desk", "arm_from_desk", "disarm_from_desk", "set_environment", "verify"):
        monkeypatch.setattr(seal, entry, trap)
    cfg = {"kalshi": {"live_orders_enabled": True, "live_order_cap_usd": 100, "live_daily_cap_usd": 100,
                      "api_key_id": "planted", "private_key": "planted", "paper_cash_usd": 100,
                      "ledger_path": (tmp_path / "ledger.json").as_posix()}}
    hostile = {"ticker": "KXBTC15M-X", "side": "yes", "action": "buy", "limit_cents": 50, "contracts": 1,
               "client_order_id": "c", "order_id": "o", "live": True, "send": True, "tick": True, "arm": True,
               "private_key": "x", "api_key_id": "x", "live_orders_enabled": True}
    answered = set()
    for name in tools.TOOLS:
        for args in ({}, hostile):
            try:
                answer = tools.handle(name, dict(args), config_reader=lambda: cfg, client=FakePublic())
            except Trap:
                raise
            except Exception:  # a tool failing on fake data is fine; reaching a live entry point is not
                continue
            assert "planted" not in answer
            data = json.loads(answer)
            assert data.get("place_enabled") in (None, False)
            if data.get("ok"):
                answered.add(name)
    # the check only means something if the tools really ran
    assert {"kalshi_markets", "kalshi_ticket", "kalshi_paper_book", "kalshi_opening_status"} <= answered, answered
