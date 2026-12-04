"""The Kalshi connector: the owner's signed reads, and the only path that sends or cancels a real order.

Contract: https://docs.kalshi.com/openapi.yaml (Trade API v3.39.0) and its order-errors and API-key pages.
- Reads: GET /portfolio/balance, /portfolio/orders?status=resting, /portfolio/fills,
  /portfolio/positions?count_filter=position, and /api_keys (the key test learns its scopes there, never by
  ordering).
- Create: POST /portfolio/events/orders, V2 body. ``side`` is the YES book: ``bid`` buys YES at ``price``;
  ``ask`` sells YES, which Kalshi defines as buying NO at 1 - price. Count and price are fixed-point strings.
- Cancel: DELETE /portfolio/events/orders/{order_id}?market_ticker=... (routed to the right shard by ticker).
- A 408, any 5xx, a timeout or a dropped connection does not say whether Kalshi acted. That is reported as
  UNKNOWN and never re-sent; ``reconcile`` looks the order up by its client order id with reads only.

A connector is made for one Kalshi environment (production, or demo at the demo host) and uses only that
environment's folder: its key, journal, confirms and seal. A demo key is never used for production or the reverse.

Send is refused, inside this module, unless ALL hold at the moment of sending: this is the owner's default home,
``kalshi.live_environment`` still names this connector's environment, ``kalshi.mode`` is live,
``kalshi.live_orders_enabled`` is on, the desk's own key and its Key ID are stored and the last test did not find
the key read-only, ``kalshi.live_order_cap_usd`` and
``kalshi.live_daily_cap_usd`` are both set (there are no default caps), the desk seal (``seal.py``) matches that
switch and those caps exactly (so a config edit cannot arm the desk or raise a cap), the order fits both, and its
client order id has never been journaled. A cap counts contract cost plus the worst-case taker fee (Kalshi's
standard schedule, multiplier 1, rounded up) of orders sent from this desk; a series with a non-standard fee
multiplier, and orders placed anywhere else, are not counted. Cancel needs only the owner's home and the key.

Only the owner's desk routes (``live_desk.py``, behind the dashboard session guard) construct a ``Connector``; no
agent tool imports this module (test_kalshi_tools_boundary.py and test_kalshi_write_boundary.py hold that).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from . import fees, keystore, seal, settings, signing
from .confirms import Confirms
from .errors import KalshiError
from .journal import Journal
from .keystore import KeyStore
from .owner import require_owner_home

ENVIRONMENTS = {
    "production": "https://external-api.kalshi.com/trade-api/v2",
    "demo": "https://external-api.demo.kalshi.co/trade-api/v2",
}
CT = ZoneInfo("America/Chicago")
TIMEOUT_SECONDS = 10
MAX_PAGES = 20
CONFIRM_SECONDS = 120  # a confirm the person has not clicked within two minutes is prepared again, at today's price

_CLIENT_ORDER_ID = re.compile(r"^[A-Za-z0-9_\-:+=/]{1,64}$")  # Kalshi's documented client_order_id alphabet
_TICKER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ORDER_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_READS = frozenset({"/portfolio/balance", "/portfolio/orders", "/portfolio/fills", "/portfolio/positions",
                    "/api_keys"})
_CREATE_PATH = "/portfolio/events/orders"
_CANCEL_PATH = re.compile(r"^/portfolio/events/orders/[A-Za-z0-9-]{1,64}$")
# Kalshi's order-errors page: on these statuses an unknown code is still a rejection; 408 and 5xx are not.
_REJECTED_STATUSES = frozenset({400, 401, 403, 404, 409, 410, 429})
_UNKNOWN_CODES = frozenset({"order_already_exists"})  # the id is in use: an order with it exists somewhere
_NOT_RESENT = "It is not re-sent. Reconcile looks it up by its client order id."
_COUNTED = ("Caps count contract cost plus the worst-case taker fee of orders sent from this desk; orders placed "
            "outside this desk (kalshi.com, other apps) are not counted.")
_FEE_BASIS = ("Worst case: the whole order matches at once and pays Kalshi's taker fee, round up(0.07 x C x P x "
              "(1 - P)), standard schedule (multiplier 1). A part that rests pays less.")


_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_DIGESTED = ("ticker", "side", "price_cents", "count", "environment", "prepared_at", "expires_at")


def _terms_digest(client_order_id, terms):
    """SHA-256 over the id and every stored term, in one fixed JSON form. A missing or retyped term changes it."""
    payload = {"client_order_id": client_order_id, **{key: terms.get(key) for key in _DIGESTED}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _said(status, code):
    return f"{status} {code}" if code else str(status)


class _Outcome(Exception):
    """The transport could not say what happened (timeout, dropped connection)."""


class _Cleared:
    """What ``_prepare`` needs before it signs a write: made only at the end of ``_send_gate`` (every send check
    passed, under the journal lock) and by ``cancel_order``, for one method and path. A test holds both."""

    __slots__ = ("method", "path", "credentials")

    def __init__(self, method, path, credentials=None):
        self.method, self.path, self.credentials = method, path, credentials

    def __repr__(self):
        return f"<cleared {self.method} {self.path}>"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # a redirect would carry the signed headers elsewhere: hand the 3xx back instead


_OPENER = build_opener(_NoRedirect)


def urllib_transport(method, url, headers, body, timeout):
    """One HTTP exchange: ``(status, body bytes)`` for any status, an exception when no answer came back."""
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except HTTPError as exc:  # a non-2xx answer is still an answer
        try:
            return exc.code, exc.read()
        finally:
            exc.close()


def _error_fields(payload):
    if not isinstance(payload, dict):
        return None, None
    error = payload.get("error") if isinstance(payload.get("error"), dict) else payload
    code, details = error.get("code"), error.get("details")
    return (str(code) if code else None), (str(details) if details else None)


def _decode(raw):
    try:
        return json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
    except (ValueError, UnicodeDecodeError, AttributeError):
        return None


def _whole(value, low, high, field):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise KalshiError(400, f"{field} must be a whole number from {low} to {high}", field=field)
    return value


def _price_text(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def _contracts_text(amount):
    """A Kalshi fixed-point count as people say it: 5, not 5.00; 2.5 stays 2.5."""
    return format(amount.normalize(), "f") if amount != amount.to_integral_value() else str(int(amount))


def _same_dir(left, right):
    return os.path.normcase(str(Path(left).resolve())) == os.path.normcase(str(Path(right).resolve()))


class Connector:
    """Bound to the home the current request is served for. It takes no home and no config from its caller:
    both come from that one profile scope, so one profile's home cannot be paired with another's settings."""

    def __init__(self, transport=None, now=None, environment="production", timeout=TIMEOUT_SECONDS):
        from hermes_constants import get_hermes_home
        if environment not in ENVIRONMENTS:
            raise KalshiError(400, f"the Kalshi environment is one of {', '.join(ENVIRONMENTS)}", field="environment")
        self._home = require_owner_home(get_hermes_home())
        folder = self._home / keystore.subdir(environment)  # one environment's key, journal and confirms only
        self._store = KeyStore(self._home, environment)
        self._journal = Journal(folder)
        self._confirms = Confirms(folder)
        self._transport = transport or urllib_transport
        self._now = now or (lambda: datetime.now(UTC))
        self._environment = environment
        self._base = ENVIRONMENTS[environment]
        self._timeout = timeout

    def __repr__(self):
        return "<Kalshi connector>"

    # ------------------------------------------------------------------ reads

    def balance(self):
        body = self._read("/portfolio/balance")
        return {
            "balance_cents": body.get("balance"),
            "balance_dollars": body.get("balance_dollars"),
            "portfolio_value_dollars": body.get("portfolio_value_dollars"),
            "updated_ts": body.get("updated_ts"),
        }

    def open_orders(self, ticker=None):
        query = {"status": "resting"}
        if ticker is not None:
            query["ticker"] = self._ticker(ticker)
        orders, complete = self._pages("/portfolio/orders", query, "orders")
        return {"orders": orders, "complete": complete}

    def fills(self, ticker=None, limit=100):
        query = {"limit": _whole(limit, 1, 1000, "limit")}
        if ticker is not None:
            query["ticker"] = self._ticker(ticker)
        body = self._read("/portfolio/fills", query)
        return {"fills": body.get("fills") or [], "cursor": body.get("cursor") or ""}

    def positions(self):
        positions, complete = self._pages("/portfolio/positions", {"count_filter": "position"}, "market_positions")
        return {"market_positions": positions, "complete": complete}

    def spent_today_cents(self):
        return self._journal.spent_cents(self._today())

    def journal_rows(self):
        return self._journal.rows()

    def unresolved(self):
        """Each order whose result the desk does not know (unknown, or sending with no outcome): reconcile these."""
        keep = ("client_order_id", "ticker", "side", "price_cents", "count", "cost_cents", "day", "at", "state",
                "message")
        return [{key: row.get(key) for key in keep} for row in self._journal.orders().values()
                if row.get("state") in ("unknown", "sending")]

    @property
    def environment(self):
        return self._environment

    def test_key(self):
        """The Account widget's test: one signed GET /portfolio/balance, then GET /api_keys to learn what the key may
        do. Reads only; it never orders. Answers ``{ok, message, scopes}``; the message is one plain sentence."""
        where = f"Kalshi {self._environment}"
        try:
            status, payload = self._exchange(self._prepare("GET", "/portfolio/balance"))
        except _Outcome:
            return {"ok": False, "scopes": None,
                    "message": f"{where} did not answer within {self._timeout} seconds. Nothing changed; test again."}
        code, _details = _error_fields(payload)
        if status == 200 and isinstance(payload, dict) and type(payload.get("balance")) is int:
            cents = payload["balance"]
            return {"ok": True, "scopes": self._key_scopes(),
                    "message": f"Connected. Cash ${cents // 100:,}.{cents % 100:02d}."}
        if status == 404 or (code or "").lower() == "not_found":
            other = "demo" if self._environment == "production" else "production"
            return {"ok": False, "scopes": None,
                    "message": f"{where} does not know this Key ID. A key registered on Kalshi {other} works only "
                               f"there; register the public key on Kalshi {self._environment}, or switch the desk "
                               f"to {other}."}
        if status == 401:
            return {"ok": False, "scopes": None,
                    "message": f"{where} did not accept the signature for this Key ID. Check that the Key ID is the "
                               "one Kalshi showed for the public key this desk made."}
        if status == 403:
            return {"ok": False, "scopes": None,
                    "message": f"{where} says this key may not read your balance. Give the key read access on "
                               "Kalshi's API keys page, then test again."}
        return {"ok": False, "scopes": None,
                "message": f"{where} answered {_said(status, code)}. Nothing changed; test again."}

    def _key_scopes(self):
        """This key's scopes as GET /api_keys lists them, or None when Kalshi does not say."""
        try:
            status, payload = self._exchange(self._prepare("GET", "/api_keys"))
        except _Outcome:
            return None
        if status != 200 or not isinstance(payload, dict) or not isinstance(payload.get("api_keys"), list):
            return None
        key_id = self._store.credentials().api_key_id
        mine = next((row for row in payload["api_keys"] if isinstance(row, dict) and row.get("api_key_id") == key_id),
                    None)
        scopes = mine.get("scopes") if mine else None
        return [scope for scope in scopes if isinstance(scope, str)] if isinstance(scopes, list) else None

    # ------------------------------------------------------------------ send

    def prepare_order(self, ticker, side, price_cents, count):
        """Open a confirm: every check a send makes (switch, seal, caps, key, today's dollars), a client order id
        minted here, the stored terms, and what the confirm dialog must say. Sends nothing."""
        cid = f"desk-{uuid.uuid4().hex}"
        row, _body = self._order_parts(cid, ticker, side, price_cents, count)
        with self._journal.locked():
            limits = self._gate_checks(row)
        netting, warnings = self._netting(row["ticker"], row["side"], row["count"])
        moment = self._now()
        expires = moment + timedelta(seconds=CONFIRM_SECONDS)
        terms = {"ticker": row["ticker"], "side": row["side"], "price_cents": row["price_cents"],
                 "count": row["count"], "environment": self._environment, "prepared_at": moment.isoformat(),
                 "expires_at": expires.isoformat()}
        with self._journal.locked():
            self._confirms.add(cid, terms, moment)
        remaining = limits["daily_cap"] - limits["spent"]
        return {
            "client_order_id": cid, **terms, "terms_digest": _terms_digest(cid, terms), "action": "buy",
            "contract_cents": row["contract_cents"], "fee_cents": row["fee_cents"], "total_cents": row["cost_cents"],
            "order_cap_cents": limits["order_cap"], "daily_cap_cents": limits["daily_cap"],
            "spent_today_cents": limits["spent"], "remaining_today_cents": remaining,
            "remaining_after_cents": remaining - row["cost_cents"],
            "netting": netting, "warnings": warnings, "counted": _COUNTED, "fee_basis": _FEE_BASIS,
        }

    def send_prepared(self, client_order_id, terms_digest):
        """Send the confirm the desk prepared under this id, with its stored terms, at most once. ``terms_digest``
        is what prepare answered for the terms the person saw; a stored record that no longer hashes to it (the
        file was edited) is refused, so the click can only ever send what was shown."""
        cid = client_order_id if isinstance(client_order_id, str) else ""
        if not _CLIENT_ORDER_ID.fullmatch(cid):
            raise KalshiError(400, "that is not a client order id this desk minted", field="client_order_id")
        if not isinstance(terms_digest, str) or not _DIGEST.fullmatch(terms_digest):
            raise KalshiError(400, "terms_digest must be the 64-character digest the prepare answered. Nothing was "
                                   "sent.", field="terms_digest")
        with self._journal.locked():
            record = self._confirms.get(cid)
            if record is None:
                raise KalshiError(404, "the desk has no open confirm with that id (it never prepared it, or the "
                                       "record is gone). Nothing was sent.", field="client_order_id")
            if not hmac.compare_digest(_terms_digest(cid, record), terms_digest):
                raise KalshiError(409, "the stored confirm no longer matches the terms you confirmed (it was changed "
                                       "after it was prepared, or this is another confirm's digest). Prepare the "
                                       "ticket again. Nothing was sent.", field="terms_digest")
            if record.get("environment") != self._environment:
                raise KalshiError(409, f"that confirm was prepared for Kalshi {record.get('environment')}, but this "
                                       f"desk now trades {self._environment}. Nothing was sent.", field="environment")
            expires = datetime.fromisoformat(str(record["expires_at"]))
            if self._now() > expires:
                raise KalshiError(410, f"that confirm expired at {expires.isoformat()} ({CONFIRM_SECONDS} s after it "
                                       "opened); prepare the ticket again. Nothing was sent.", field="client_order_id")
            row, body = self._order_parts(cid, record["ticker"], record["side"], record["price_cents"],
                                          record["count"])
            return self._send_locked(row, body)

    def create_order(self, client_order_id, ticker, side, price_cents, count):
        """A limit BUY of YES or NO at ``price_cents`` (that side's price) for ``count`` whole contracts.

        The same client order id is never sent twice, whatever the first attempt returned. It takes the id from its
        caller and skips the confirm, so nothing in production calls it: the desk's ticket goes through
        ``prepare_order`` / ``send_prepared``. test_kalshi_write_boundary.py fails on any caller outside the tests."""
        row, body = self._order_parts(client_order_id, ticker, side, price_cents, count)
        with self._journal.locked():
            return self._send_locked(row, body)

    def _order_parts(self, client_order_id, ticker, side, price_cents, count):
        """The checked journal row and the V2 body for one buy."""
        cid = client_order_id if isinstance(client_order_id, str) else ""
        if not _CLIENT_ORDER_ID.fullmatch(cid):
            raise KalshiError(400, "the client order id must be 1-64 letters, digits or _ - : + = /",
                              field="client_order_id")
        ticker = self._ticker(ticker)
        if side not in ("yes", "no"):
            raise KalshiError(400, "side is yes or no", field="side")
        price = _whole(price_cents, 1, 99, "price_cents")
        count = _whole(count, 1, 1_000_000, "count")
        contract = price * count
        # worst case: the order matches at once and pays the taker fee at the schedule's standard rate (M = 1),
        # rounded up the way the plugin's fee module does for paper fills
        fee = fees.fee_cents(count, price, fees.SCHEDULE_TAKER_RATE)
        cost = contract + fee
        body = {
            "ticker": ticker,
            "client_order_id": cid,
            "side": "bid" if side == "yes" else "ask",
            "count": str(count),
            "price": _price_text(price if side == "yes" else 100 - price),
            "time_in_force": "good_till_canceled",
            "self_trade_prevention_type": "taker_at_cross",
        }
        row = {"kind": "create", "client_order_id": cid, "ticker": ticker, "side": side, "price_cents": price,
               "count": count, "contract_cents": contract, "fee_cents": fee, "cost_cents": cost}
        return row, body

    def _netting(self, ticker, side, count):
        """Whether this buy nets against the other side already held on this market, from Kalshi's own position
        (``position_fp``: positive YES, negative NO; ``netting_enabled`` per event). Read, never assumed."""
        word = side.upper()
        try:
            body = self._read("/portfolio/positions", {"ticker": ticker, "count_filter": "position"})
            rows = body.get("market_positions")
            if not isinstance(rows, list):  # required by GetPositionsResponse: missing is unread, not "nothing"
                raise ValueError("the answer has no market_positions list")
            position = next((item for item in rows if isinstance(item, dict) and item.get("ticker") == ticker), None)
            held = Decimal(0)
            if position is not None:
                # MarketPosition requires position_fp, a signed fixed-point string; anything else is unread
                fp = position.get("position_fp")
                if not isinstance(fp, str):
                    raise ValueError("the position row has no position_fp string")
                held = Decimal(fp)
            if not held.is_finite():
                raise ValueError("position_fp is not a number")
        except (KalshiError, ValueError, ArithmeticError) as exc:  # decimal.InvalidOperation is an ArithmeticError
            note = (f"The desk could not read your position on {ticker} ({exc}), so it cannot say whether this {word} "
                    f"buy nets against contracts you hold there.")
            return {"read": False, "held_side": None, "held_count": None, "netting_enabled": None,
                    "nets_against_held": None}, [note]
        held_side = "yes" if held > 0 else ("no" if held < 0 else None)
        enabled = position.get("netting_enabled") if position else None
        enabled = enabled if isinstance(enabled, bool) else None
        opposite = held_side is not None and held_side != side
        netting = {"read": True, "held_side": held_side,
                   "held_count": str(position.get("position_fp")).lstrip("-") if held_side else None,
                   "netting_enabled": enabled, "nets_against_held": opposite and enabled is True}
        if not opposite:
            return netting, []
        if not netting["nets_against_held"]:
            netting["nets_against_held"] = None if enabled is None else False
        amount, other = _contracts_text(abs(held)), held_side.upper()
        if enabled is True:
            closes = _contracts_text(min(abs(held), Decimal(count)))
            note = (f"This {word} buy nets against the {amount} {other} contracts you hold on this market: up to "
                    f"{closes} of them are closed instead of a new {word} position being added.")
        elif enabled is False:
            note = (f"You hold {amount} {other} on this market and netting is off for this event, so this {word} buy "
                    f"is held beside them, not netted against them.")
        else:
            note = (f"You hold {amount} {other} on this market; Kalshi did not say whether netting applies, so this "
                    f"{word} buy may net against them.")
        return netting, [note]

    def _send_locked(self, row, body):
        """The one send. The caller holds the journal lock; every check runs again here, at the moment of sending."""
        cleared = self._send_gate(row)
        request = self._prepare("POST", _CREATE_PATH, body=body, cleared=cleared)
        self._journal.append({**row, "state": "sending", "day": self._today(), "at": self._now().isoformat()})
        # from here on the order may be at Kalshi: every failure is UNKNOWN, recorded, and never re-sent
        try:
            try:
                status, payload = self._exchange(request)
            except _Outcome as exc:
                return self._record(row, "unknown", message=f"No answer from Kalshi ({exc}). {_NOT_RESENT}")
            return self._create_outcome(row, status, payload)
        except Exception as exc:
            return self._unknown_after_send(row, exc)

    def _unknown_after_send(self, row, exc):
        try:
            return self._record(row, "unknown", message=f"The desk hit {type(exc).__name__} after the order left; "
                                                        f"Kalshi may have it. {_NOT_RESENT}")
        except Exception as again:
            raise KalshiError(500, f"UNKNOWN: the order left for Kalshi, but its result could not be written to the "
                                   f"journal ({type(again).__name__}). It is still counted against today's cap as "
                                   f"sending. {_NOT_RESENT}", field="journal") from None

    def _send_gate(self, row):
        """Every check, then the key and the one clearance ``_prepare`` accepts for this POST."""
        self._gate_checks(row)
        try:
            credentials = self._store.credentials()
        except KalshiError as exc:
            raise KalshiError(exc.status, f"{exc}. Nothing was sent.", field=exc.field) from None
        return _Cleared("POST", _CREATE_PATH, credentials)

    def _gate_checks(self, row):
        """Everything a send must pass at this moment; the caller holds the journal lock. Returns the caps and
        today's counted dollars, so a confirm can show them."""
        cost, cid = row["cost_cents"], row["client_order_id"]
        counted = (f"${_price_text(row['contract_cents'])} contract cost + ${_price_text(row['fee_cents'])} "
                   f"worst-case taker fee = ${_price_text(cost)}")
        # one locked step: read config, and revoke an armed seal that config no longer matches
        cfg, revoked = seal.settle(self._home, self._config, environment=self._environment)
        env_name = settings.setting_name(settings.LIVE_ENVIRONMENT)
        try:
            configured = settings.live_environment(cfg)
        except ValueError as exc:
            raise KalshiError(400, f"{exc}. Nothing was sent.", field=env_name) from None
        if configured != self._environment:
            raise KalshiError(409, f"{env_name} now says {configured}, but this desk was opened for Kalshi "
                                   f"{self._environment}. Nothing was sent.", field=env_name)
        if not settings.mode_is_live(cfg):
            mode = settings.setting_name(settings.MODE)
            raise KalshiError(403, f"the desk is in Paper mode ({mode}). Nothing was sent.", field=mode)
        if not settings.live_orders_on(cfg):
            raise KalshiError(403, f"{settings.setting_name(settings.LIVE_ORDERS)} is off. Nothing was sent.",
                              field=settings.setting_name(settings.LIVE_ORDERS))
        caps = {}
        for key in (settings.LIVE_ORDER_CAP, settings.LIVE_DAILY_CAP):
            name = settings.setting_name(key)
            try:
                caps[key] = settings.live_cap_cents(cfg, key)
            except ValueError as exc:
                raise KalshiError(400, f"{exc}. Nothing was sent.", field=name) from None
            if caps[key] is None:
                raise KalshiError(403, f"{name} is not set. There is no default cap; nothing was sent.", field=name)
        if revoked:
            raise KalshiError(403, revoked, field="seal")
        seal.verify(self._home, caps[settings.LIVE_ORDER_CAP], caps[settings.LIVE_DAILY_CAP],
                    environment=self._environment)
        presence = self._store.presence()
        if keystore.DAMAGED in presence.values():
            raise KalshiError(409, "the saved Kalshi key is damaged or was not made by this desk; Disconnect it and "
                                   "create a new one in the Account widget. Nothing was sent.", field="keystore")
        if presence["private_key"] != keystore.SET or presence["api_key_id"] != keystore.SET:
            raise KalshiError(403, "Connect your Kalshi account first. Nothing was sent.", field="api_key_id")
        if self._store.can_trade() is False:
            raise KalshiError(403, "This key is read-only. Nothing was sent.", field="scopes")
        if cost > caps[settings.LIVE_ORDER_CAP]:
            name = settings.setting_name(settings.LIVE_ORDER_CAP)
            raise KalshiError(403, f"this order counts {counted}, over {name} "
                                   f"${_price_text(caps[settings.LIVE_ORDER_CAP])}. {_COUNTED} Nothing was sent.",
                              field=name)
        if self._journal.used(cid):
            raise KalshiError(409, "this client order id was already sent once; the desk never sends it again. "
                                   "Nothing was sent.", field="client_order_id")
        spent = self._journal.spent_cents(self._today())
        if spent + cost > caps[settings.LIVE_DAILY_CAP]:
            name = settings.setting_name(settings.LIVE_DAILY_CAP)
            raise KalshiError(403, f"today's live orders count ${_price_text(spent)}; this one ({counted}) would pass "
                                   f"{name} ${_price_text(caps[settings.LIVE_DAILY_CAP])}. {_COUNTED} "
                                   "Nothing was sent.", field=name)
        return {"order_cap": caps[settings.LIVE_ORDER_CAP], "daily_cap": caps[settings.LIVE_DAILY_CAP], "spent": spent}

    def _create_outcome(self, row, status, payload):
        code, details = _error_fields(payload)
        if status == 201 and isinstance(payload, dict) and payload.get("order_id"):
            return self._record(row, "accepted", order_id=str(payload["order_id"]),
                                fill_count=payload.get("fill_count"), remaining_count=payload.get("remaining_count"),
                                message="Kalshi accepted the order.")
        if status in _REJECTED_STATUSES and code not in _UNKNOWN_CODES:
            return self._record(row, "rejected", kalshi_status=status, kalshi_code=code or "",
                                message=f"Kalshi refused the order ({status} {code or 'no code'}"
                                        f"{': ' + details if details else ''}). Nothing was placed.")
        return self._record(row, "unknown", kalshi_status=status, kalshi_code=code or "",
                            message=f"Kalshi answered {_said(status, code)} without saying whether the order was "
                                    f"placed. {_NOT_RESENT}")

    def _record(self, row, state, **fields):
        outcome = {"kind": row["kind"], "client_order_id": row["client_order_id"], "state": state,
                   "at": self._now().isoformat(), **fields}
        self._journal.append(outcome)
        return {**row, **outcome}

    # ------------------------------------------------------------------ cancel and reconcile

    def cancel_order(self, order_id, ticker):
        """Cancel one resting order. Allowed with the live switch off. Sent once; never retried."""
        oid = order_id if isinstance(order_id, str) else ""
        if not _ORDER_ID.fullmatch(oid):
            raise KalshiError(400, "that is not a Kalshi order id", field="order_id")
        ticker = self._ticker(ticker)
        path = f"/portfolio/events/orders/{oid}"
        request = self._prepare("DELETE", path, query={"market_ticker": ticker}, cleared=_Cleared("DELETE", path))
        row = {"kind": "cancel", "order_id": oid, "ticker": ticker, "at": self._now().isoformat()}
        self._journal.append({**row, "state": "sending"})
        try:
            return self._cancel_outcome(row, request)
        except Exception as exc:  # the cancel may be at Kalshi: unknown, never re-sent
            try:
                return self._cancel_record(row, "unknown", f"The desk hit {type(exc).__name__} after the cancel left. "
                                                           f"{_NOT_RESENT}")
            except Exception as again:
                raise KalshiError(500, f"UNKNOWN: the cancel left for Kalshi, but its result could not be written to "
                                       f"the journal ({type(again).__name__}). {_NOT_RESENT}",
                                  field="journal") from None

    def _cancel_outcome(self, row, request):
        try:
            status, payload = self._exchange(request)
        except _Outcome as exc:
            return self._cancel_record(row, "unknown", f"No answer from Kalshi ({exc}). {_NOT_RESENT}")
        code, details = _error_fields(payload)
        if status == 200 and isinstance(payload, dict):
            return self._cancel_record(row, "canceled", "Kalshi canceled the order.",
                                       reduced_by=payload.get("reduced_by"))
        if status == 404:
            return self._cancel_record(row, "not_found", "Kalshi has no open order with that id on this market's "
                                                         "shard: it may have filled, been canceled or expired.",
                                       kalshi_code=code or "")
        if status in _REJECTED_STATUSES:
            return self._cancel_record(row, "rejected", f"Kalshi refused the cancel ({status} {code or 'no code'}"
                                                        f"{': ' + details if details else ''}).",
                                       kalshi_code=code or "")
        return self._cancel_record(row, "unknown", f"Kalshi answered {_said(status, code)} without saying whether "
                                                   f"the order was canceled. {_NOT_RESENT}", kalshi_code=code or "")

    def _cancel_record(self, row, state, message, **fields):
        outcome = {**row, "state": state, "message": message, **fields}
        self._journal.append(outcome)
        return outcome

    def reconcile(self, client_order_id):
        """Look a journaled order up on Kalshi by its client order id. Reads only; nothing is ever re-sent."""
        if not isinstance(client_order_id, str) or not _CLIENT_ORDER_ID.fullmatch(client_order_id):
            raise KalshiError(400, "that is not a client order id this desk sent", field="client_order_id")
        orders = self._journal.orders()
        if client_order_id not in orders:
            raise KalshiError(404, "the desk never sent an order with that client order id", field="client_order_id")
        row = orders[client_order_id]
        base = {key: row.get(key) for key in ("kind", "client_order_id", "ticker", "side", "price_cents", "count",
                                              "cost_cents")}
        found, _complete = self._pages("/portfolio/orders", {"ticker": row["ticker"]}, "orders")
        match = next((order for order in found if order.get("client_order_id") == client_order_id), None)
        if match is None:
            return {**base, "state": row.get("state"),
                    "message": "Kalshi does not list it (order reads can lag a write). It stays "
                               f"{row.get('state')}; nothing was re-sent."}
        return self._record(base, "accepted", order_id=str(match.get("order_id") or ""), reconciled=True,
                            kalshi_order_status=match.get("status"), message="Found on Kalshi.")

    # ------------------------------------------------------------------ plumbing

    def _today(self):
        return self._now().astimezone(CT).date().isoformat()

    def _check_scope(self):
        """The request must still be served for the home this connector was made for, and so must the config."""
        from hermes_cli.config import get_config_path
        from hermes_constants import get_hermes_home
        if not (_same_dir(get_hermes_home(), self._home) and _same_dir(get_config_path().parent, self._home)):
            raise KalshiError(409, "this connector was made for the owner's desk, but the request is now served for "
                                   "another profile. Nothing was sent.", field="profile")

    def _config(self):
        from hermes_cli.config import load_config_readonly
        self._check_scope()
        return load_config_readonly()

    @staticmethod
    def _ticker(ticker):
        text = ticker if isinstance(ticker, str) else ""
        if not _TICKER.fullmatch(text):
            raise KalshiError(400, "that is not a Kalshi market ticker", field="ticker")
        return text

    def _read(self, path, query=None):
        try:
            status, payload = self._exchange(self._prepare("GET", path, query=query))
        except _Outcome as exc:
            raise KalshiError(504, f"Kalshi did not answer the read ({exc})", field="kalshi") from None
        if status != 200 or not isinstance(payload, dict):
            code, details = _error_fields(payload)
            raise KalshiError(502, f"Kalshi answered {_said(status, code)}{': ' + details if details else ''}",
                              field="kalshi")
        return payload

    def _pages(self, path, query, field):
        rows, cursor = [], ""
        for _ in range(MAX_PAGES):
            body = self._read(path, {**query, **({"cursor": cursor} if cursor else {})})
            rows.extend(item for item in (body.get(field) or []) if isinstance(item, dict))
            cursor = body.get("cursor") or ""
            if not cursor:
                return rows, True
        return rows, False

    def _prepare(self, method, path, query=None, body=None, cleared=None):
        """Sign one request. A read needs only an allow-listed path. A write (create or cancel) also needs the
        ``_Cleared`` its guarded path made for this exact method and path; nothing else can mint one."""
        is_create = method == "POST" and path == _CREATE_PATH
        is_cancel = method == "DELETE" and isinstance(path, str) and bool(_CANCEL_PATH.fullmatch(path))
        if not ((method == "GET" and path in _READS) or is_create or is_cancel):
            raise KalshiError(400, f"the desk does not sign {method} {path}", field="path")
        if method != "GET" and not (type(cleared) is _Cleared and cleared.method == method and cleared.path == path):
            raise KalshiError(403, f"the desk signs {method} only from its guarded send or cancel; nothing was sent",
                              field="path")
        self._check_scope()
        creds = (cleared.credentials if cleared is not None else None) or self._store.credentials()
        url = self._base + path + (f"?{urlencode(query)}" if query else "")
        timestamp_ms = int(self._now().timestamp() * 1000)
        headers = signing.signed_headers(creds.api_key_id, creds.key, timestamp_ms, method,
                                         urlsplit(self._base).path + path)
        headers["Accept"] = "application/json"
        data = None
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        return method, url, headers, data

    def _exchange(self, request):
        method, url, headers, data = request
        try:
            status, raw = self._transport(method, url, headers, data, self._timeout)
            status = int(status)
        except Exception as exc:  # timeout, dropped connection, or a transport fault: no answer to go on
            raise _Outcome(type(exc).__name__) from None
        return status, _decode(raw)
