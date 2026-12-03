"""Only the connector's guarded send and cancel can sign or send a write, anywhere in the plugin.

A static hold over EVERY .py file in plugins/kalshi_desk (dashboard/ and desktop/ included), by AST, so a new
route, helper or tool that signs, reaches a transport, mints a clearance or prepares a write fails here. It names
each place the old live.py-only check missed: ``from .signing import signed_headers``, ``t = self._transport``,
a direct ``urllib_transport(...)`` or ``_OPENER`` call, and a route calling ``live._Cleared`` or ``conn._prepare``.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import plugins.kalshi_desk as package

PLUGIN_DIR = Path(package.__file__).resolve().parent
SIGNERS = {"sign", "signed_headers"}
CONNECTOR_PRIVATE = {"_prepare", "_send_gate", "_exchange", "_Cleared", "_transport", "_OPENER", "urllib_transport",
                     "_send_locked"}
HTTP_MODULES = ("urllib.request", "http.client", "requests", "httpx", "aiohttp", "urllib3", "socket")
HTTP_ALLOWED = {"live.py", "public.py"}
KEY_MODULES = {"live", "keystore", "signing", "seal", "journal"}
# ``create_order`` sends a caller-chosen id with no prepared confirm: kept as the connector tests' entry point, never
# called from production code. The desk's order entry points are called only from the owner's route logic.
UNCONFIRMED_SEND = "create_order"
ORDER_ENTRY_POINTS = {"prepare_order", "send_prepared", "cancel_order"}  # reconcile only reads Kalshi
ORDER_ENTRY_CALLERS = {"live.py", "live_desk.py"}


def _sources():
    return {path.relative_to(PLUGIN_DIR).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(PLUGIN_DIR.rglob("*.py")) if "__pycache__" not in path.parts}


def _refs(tree):
    """Every name use with the innermost enclosing function: ``(function, kind, name, node)``."""
    found = []

    def visit(node, where):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            where = node.name
        if isinstance(node, ast.Name):
            found.append((where, "name", node.id, node))
        elif isinstance(node, ast.Attribute):
            found.append((where, "attr", node.attr, node))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                found.append((where, "import", alias.name, node))
                found.append((where, "import", alias.asname or alias.name, node))
            found.append((where, "module", node.module or "", node))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.append((where, "module", alias.name, node))
        for child in ast.iter_child_nodes(node):
            visit(child, where)
    visit(tree, "<module>")
    return found


def _signing_aliases(tree):
    """Local names bound to the signing module or its signers by an import."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            from_signing = (node.module or "").split(".")[-1] == "signing"
            for alias in node.names:
                if from_signing or alias.name == "signing":
                    names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            names.update(alias.asname or alias.name for alias in node.names if alias.name.endswith(".signing"))
    return names


def _is_signer_use(kind, name, aliases):
    """``x.sign`` / ``x.signed_headers``, ``signed_headers`` by name, or a name imported from the signing module.
    A local variable that happens to be called ``sign`` (money.py's plus/minus) is not a signer."""
    if kind == "attr":
        return name in SIGNERS
    if kind in ("name", "import"):
        return (name == "signed_headers" or (name in SIGNERS and name in aliases)
                or (kind == "import" and name in SIGNERS))
    return False


def violations(sources):
    """Every reference that could sign or send a write outside the connector's guarded paths."""
    bad = []
    for path, text in sources.items():
        tree = ast.parse(text)
        aliases = _signing_aliases(tree)
        for where, kind, name, node in _refs(tree):
            spot = f"{path}:{getattr(node, 'lineno', '?')} in {where}: {kind} {name}"
            if path != "signing.py" and _is_signer_use(kind, name, aliases) \
                    and not (path == "live.py" and where == "_prepare"):
                bad.append(f"signs outside live._prepare: {spot}")
            # public.py's unauthenticated reader keeps its own ``_transport``; it holds no key (rule below)
            private = CONNECTOR_PRIVATE - ({"_transport"} if path == "public.py" else set())
            if name in private and path != "live.py":
                bad.append(f"reaches the connector's write internals: {spot}")
            if kind in ("attr", "name", "import") and name == UNCONFIRMED_SEND and path != "live.py":
                bad.append(f"sends without a prepared confirm (create_order): {spot}")
            if kind in ("attr", "import") and name in ORDER_ENTRY_POINTS and path not in ORDER_ENTRY_CALLERS:
                bad.append(f"calls an order entry point outside the owner's route logic: {spot}")
            # force_media_core/ is the shared media core (renders, providers): its HTTP never carries a Kalshi key
            if kind == "module" and path not in HTTP_ALLOWED and not path.startswith("force_media_core/") \
                    and name.startswith(HTTP_MODULES):
                bad.append(f"imports an HTTP client: {spot}")
            if path == "public.py" or path.startswith("force_media_core/"):
                if kind in ("module", "import") and name.split(".")[-1] in KEY_MODULES:
                    bad.append(f"an unauthenticated HTTP module reaches the key, signer or connector: {spot}")
        if path == "live.py":
            bad.extend(_live_rules(tree))
    return bad


def _live_rules(tree):
    bad = []
    functions = {node.name: node for node in ast.walk(tree)
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def where(predicate):
        return {name for name, fn in functions.items() for node in ast.walk(fn) if predicate(node)}

    def call_to(node, attr):
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == attr

    def named(node, name):
        return isinstance(node, ast.Name) and node.id == name

    def write_prepare(node):
        if not call_to(node, "_prepare"):
            return False
        method = node.args[0] if node.args else None
        return not (isinstance(method, ast.Constant) and method.value == "GET")

    checks = {
        "_transport is touched only where it is stored and called": (
            where(lambda n: isinstance(n, ast.Attribute) and n.attr == "_transport"), {"__init__", "_exchange"}),
        "urllib_transport / _OPENER only in the transport itself and the default": (
            where(lambda n: named(n, "urllib_transport") or named(n, "_OPENER")), {"__init__", "urllib_transport"}),
        "a clearance is minted only by the send gate and cancel": (
            where(lambda n: isinstance(n, ast.Call) and named(n.func, "_Cleared")), {"_send_gate", "cancel_order"}),
        "the send gate runs only inside the locked send": (where(lambda n: call_to(n, "_send_gate")), {"_send_locked"}),
        "a non-GET request is prepared only by the locked send and cancel": (
            where(write_prepare), {"_send_locked", "cancel_order"}),
        "nothing in the connector calls the unconfirmed create_order": (
            where(lambda n: call_to(n, UNCONFIRMED_SEND) or (isinstance(n, ast.Call) and named(n.func, UNCONFIRMED_SEND))),
            set()),
    }
    for rule, (found, allowed) in checks.items():
        if found != allowed:
            bad.append(f"live.py: {rule}: found in {sorted(found)}, allowed {sorted(allowed)}")
    return bad


def test_nothing_in_the_plugin_signs_or_sends_a_write_outside_the_guarded_paths():
    sources = _sources()
    assert {"live.py", "signing.py", "dashboard/plugin_api.py"} <= set(sources)  # the scan is not vacuous
    bad = violations(sources)
    assert not bad, "\n".join(bad)


EVASIONS = {
    "from .signing import signed_headers": "from .signing import signed_headers\n",
    "an alias of the signer": "from . import signing as s\nh = s.sign(k, b'x')\n",
    "self._transport aliased": "def f(conn):\n    t = conn._transport\n    return t('POST', 'u', {}, b'', 1)\n",
    "a direct urllib_transport call": "from .live import urllib_transport\nurllib_transport('POST', 'u', {}, b'', 1)\n",
    "the opener": "from . import live\nlive._OPENER.open('u')\n",
    "a route minting a clearance": "from . import live\ndef route():\n    return live._Cleared('POST', '/x')\n",
    "a route preparing a write": "def route(conn):\n    return conn._prepare('POST', '/portfolio/events/orders')\n",
    "a route calling the send gate": "def route(conn, row):\n    return conn._send_gate(row)\n",
    "an HTTP client in a route": "import urllib.request\n",
    "requests in a helper": "import requests\n",
    "a renamed signer import": "from .signing import sign as quiet\nquiet(k, b'x')\n",
    "a route sending without a confirm": "def route(conn):\n    return conn.create_order('c-1', 'T', 'yes', 1, 1)\n",
    "a getattr-free alias of create_order": "def route(conn):\n    send = conn.create_order\n    return send()\n",
    "a tool sending a prepared confirm": "def tool(conn, body):\n    return conn.send_prepared(body['c'], body['d'])\n",
    "a tool cancelling an order": "def tool(conn):\n    return conn.cancel_order('ord-1', 'T')\n",
}


def test_a_new_caller_of_create_order_inside_the_connector_is_caught():
    sources = _sources()
    sources["live.py"] += "\n\ndef _shortcut(self, row):\n    return self.create_order('c', 'T', 'yes', 1, 1)\n"
    assert any("create_order" in item for item in violations(sources))


def test_the_public_reader_reaching_the_key_store_is_caught():
    sources = _sources()
    sources["public.py"] += "\nfrom .keystore import KeyStore\n"
    assert any("unauthenticated HTTP module" in item for item in violations(sources))


@pytest.mark.parametrize("label", EVASIONS)
@pytest.mark.parametrize("path", ["dashboard/plugin_api.py", "desk.py", "tools.py"])
def test_each_known_evasion_is_caught_anywhere_in_the_package(label, path):
    sources = _sources()
    sources[path] = sources[path] + "\n" + EVASIONS[label]
    assert violations(sources), f"{label} in {path} was not caught"


def test_a_new_write_path_inside_live_is_caught():
    sources = _sources()
    sources["live.py"] += ("\n\ndef _signed_request(self, method, path):\n"
                           "    return self._exchange(self._prepare(method, path))\n")
    assert any("non-GET" in item for item in violations(sources))
