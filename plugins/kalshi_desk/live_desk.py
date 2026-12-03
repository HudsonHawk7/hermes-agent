"""What the owner's desk live and settings routes do, once ``dashboard/plugin_api.py`` has checked the dashboard
session (Hermes's ``_require_token``) and that the request is served for the owner's default home.

Each function runs on a worker thread (the route hands it there), takes the request's own home, config reader
and Hermes writers, and returns plain JSON. None of them returns or logs a key: the key store answers only
"set" / "not set" / "damaged", and a fault that is not one of the desk's named refusals is reported by its kind.

The environment every call uses is ``kalshi.live_environment`` as config says it at that moment (NULL is
production). A connector is made per call for that one environment, so its key, seal, journal and confirms are
that environment's own.
"""
from __future__ import annotations

from . import desk_settings, keystore, live, seal, settings
from .errors import KalshiError


def environment(cfg):
    try:
        return settings.live_environment(cfg)
    except ValueError as exc:
        name = settings.setting_name(settings.LIVE_ENVIRONMENT)
        raise KalshiError(400, f"{exc}. Fix it in the desk settings; nothing was read or sent.", field=name) from None


def connector(read_config):
    return live.Connector(environment=environment(read_config()))


def clicked(body):
    """The environment the person's click named (what the pane showed). Never taken from config."""
    value = body.get("environment")
    if not isinstance(value, str) or value not in settings.ENVIRONMENTS:
        raise KalshiError(400, f"environment is one of {', '.join(settings.ENVIRONMENTS)}: the Kalshi the desk "
                               "showed when you clicked", field="environment")
    return value


def _click_environment(cfg, body):
    """The environment the click named, refused when config now names the other one: a config-only edit between the
    pane drawing and the click must not move the click to other money."""
    wanted, configured = clicked(body), environment(cfg)
    if wanted != configured:
        name = settings.setting_name(settings.LIVE_ENVIRONMENT)
        raise KalshiError(409, f"the desk showed Kalshi {wanted}, but {name} now says {configured} (it changed "
                               "after the desk drew it). Nothing was sent; look again and click again.", field=name)
    return wanted


def connector_for_click(read_config, body):
    return live.Connector(environment=_click_environment(read_config(), body))


def settled_config(home, read_config):
    """Config read inside the seal lock for every environment, revoking any seal config no longer matches (switch,
    caps, or the environment it names). Returns the config and the configured environment's reason, if any."""
    cfg, reason = read_config(), None
    try:
        configured = settings.live_environment(cfg)
    except ValueError:
        configured = None
    for env in settings.ENVIRONMENTS:
        cfg, said = seal.settle(home, read_config, environment=env)
        if env == configured:
            reason = said
    return cfg, reason


CONNECT_FIRST = "Connect your Kalshi account first."
SET_CAPS_FIRST = "Set a per-order and a per-day dollar cap first."
IN_PAPER = "The desk is in Paper mode. Paper sends nothing."
READ_ONLY = "This key is read-only."

# The one switch for real orders. A code constant on purpose: config.yaml and the environment are writable by any
# agent on this machine, and so is anything a request carries. Until a Send screen ships, the desk refuses to
# prepare or send a real order, and every screen draws this sentence.
SEND_INSTALLED = False
NO_SEND_SCREEN = "This build cannot send a real order: it has no Send screen."


def _refuse_without_send_screen():
    if not SEND_INSTALLED:
        raise KalshiError(410, NO_SEND_SCREEN, field="send")


def _presence(home):
    found = {}
    for env in settings.ENVIRONMENTS:
        try:
            found[env] = keystore.KeyStore(home, env).presence()["private_key"]
        except KalshiError:
            found[env] = None
    return found


def _connected(home, env):
    try:
        return keystore.KeyStore(home, env).connected()
    except KalshiError:
        return False


def _account(home, env):
    try:
        return keystore.KeyStore(home, env).account()
    except KalshiError as exc:
        return {"environment": env, "state": "damaged", "problem": str(exc)}


def _caps(cfg):
    caps, problems = {}, []
    for key in (settings.LIVE_ORDER_CAP, settings.LIVE_DAILY_CAP):
        try:
            caps[key] = settings.live_cap_cents(cfg, key)
        except ValueError as exc:
            caps[key] = None
            problems.append(str(exc))
    return caps, ("; ".join(problems) or None)


def _cap_text(cents):
    return None if cents is None else f"{cents // 100}.{cents % 100:02d}"


def _caps_note(home, env, caps):
    """``seal.CAPS_OUTSIDE`` when both caps are set but are not the caps this desk last armed with in ``env``, else
    None (no caps yet is said by ``SET_CAPS_FIRST`` instead)."""
    order_cap, daily_cap = caps[settings.LIVE_ORDER_CAP], caps[settings.LIVE_DAILY_CAP]
    if order_cap is None or daily_cap is None:
        return None
    return None if seal.remembered_caps(home, env) == (order_cap, daily_cap) else seal.CAPS_OUTSIDE


def live_mode(home, cfg):
    """Whether the owner's desk can choose Live now, and what a Live click must name: the configured Kalshi
    environment and the caps config holds (each "5.00" or None). Live needs only a connected key for that
    environment; caps and the key's trade scope gate the Send, not the mode. ``send_reason`` is the sentence every
    screen draws about sending a real order; ``caps_note`` says when a Live click would not arm because config's
    caps are not the ones this desk armed with."""
    try:
        env = settings.live_environment(cfg)
    except ValueError as exc:
        return {"available": False, "reason": f"{exc}. Fix it in the Account widget.", "send_reason": _send_reason(),
                "caps_note": None}
    caps, _problem = _caps(cfg)
    shown = {"environment": env, "order_cap_usd": _cap_text(caps[settings.LIVE_ORDER_CAP]),
             "daily_cap_usd": _cap_text(caps[settings.LIVE_DAILY_CAP]), "send_reason": _send_reason(),
             "caps_note": None}
    if not _connected(home, env):
        return {"available": False, "reason": CONNECT_FIRST, **shown}
    return {"available": True, "reason": None, **shown, "caps_note": _caps_note(home, env, caps)}


def status(home, read_config, writer):
    """The live desk as the Account widget and the Real ticket draw it. Settles every seal first, so what it says is
    what a send would meet.

    ``armed`` is True only when config says Live and ON for this environment with both caps and a valid desk seal
    matches them: exactly the gate a send passes before its per-order checks; ``armed_reason`` says why not.
    ``caps_note`` is ``seal.CAPS_OUTSIDE`` when config's caps are not the ones this desk last armed with.
    ``send_ready`` is False and ``send_reason`` is ``NO_SEND_SCREEN`` in this build, armed or not."""
    cfg, reason = settled_config(home, read_config)
    answer = {"mode": "live" if settings.mode_is_live(cfg) else "paper", "environment": None,
              "environment_setting": settings.setting_name(settings.LIVE_ENVIRONMENT),
              "environment_problem": None, "hosts": dict(live.ENVIRONMENTS),
              "live_orders_enabled": settings.live_orders_on(cfg), "armed": False, "armed_reason": None,
              "send_ready": False, "send_reason": None,
              "order_cap_cents": None, "daily_cap_cents": None, "cap_problem": None, "spent_today_cents": None,
              "remaining_today_cents": None, "key": _presence(home), "account": None, "writable": writer is not None,
              "unresolved_orders": [], "journal_problem": None, "caps_note": None}
    try:
        env = settings.live_environment(cfg)
    except ValueError as exc:
        answer.update(environment_problem=str(exc), armed_reason=f"Live orders are OFF: {exc}",
                      send_reason=_send_reason(f"Live orders are OFF: {exc}"))
        return answer
    caps, cap_problem = _caps(cfg)
    order_cap, daily_cap = caps[settings.LIVE_ORDER_CAP], caps[settings.LIVE_DAILY_CAP]
    account = _account(home, env)
    answer.update(environment=env, order_cap_cents=order_cap, daily_cap_cents=daily_cap, cap_problem=cap_problem,
                  account=account, caps_note=_caps_note(home, env, caps))
    conn = live.Connector(environment=env)
    try:
        spent = conn.spent_today_cents()
        answer.update(spent_today_cents=spent, unresolved_orders=conn.unresolved(),
                      remaining_today_cents=None if daily_cap is None else daily_cap - spent)
    except KalshiError as exc:
        answer["journal_problem"] = str(exc)
    if answer["mode"] != "live":
        answer["armed_reason"] = IN_PAPER
    elif reason:
        answer["armed_reason"] = reason
    elif account.get("state") != "connected":
        answer["armed_reason"] = account.get("problem") or CONNECT_FIRST
    elif account.get("can_trade") is False:
        answer["armed_reason"] = READ_ONLY
    elif order_cap is None or daily_cap is None:
        answer["armed_reason"] = cap_problem or SET_CAPS_FIRST
    elif answer["caps_note"]:
        answer["armed_reason"] = answer["caps_note"]
    elif not answer["live_orders_enabled"]:
        answer["armed_reason"] = f"{settings.setting_name(settings.LIVE_ORDERS)} is off: choose Live again."
    else:
        try:
            seal.verify(home, order_cap, daily_cap, environment=env)
            answer["armed"] = True
        except KalshiError as exc:
            answer["armed_reason"] = str(exc)
    answer["send_ready"] = SEND_INSTALLED and answer["armed"]
    answer["send_reason"] = _send_reason(None if answer["armed"] else answer["armed_reason"])
    return answer


def _send_reason(armed_reason=None):
    return armed_reason if SEND_INSTALLED else NO_SEND_SCREEN


def _body_caps(body, required):
    """Both caps from a click's body, in cents. ``required`` False lets each be null (Live with no caps yet)."""
    caps = {}
    for key, field in ((settings.LIVE_ORDER_CAP, "order_cap_usd"), (settings.LIVE_DAILY_CAP, "daily_cap_usd")):
        value = body.get(field)
        if value is None and not required:
            caps[key] = None
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise KalshiError(400, f"{field} takes a dollar amount as text, such as \"5.00\"", field=field)
        try:
            caps[key] = settings.live_cap_cents({settings.SECTION: {key: value}}, key)
        except ValueError as exc:
            raise KalshiError(400, f"{exc}. Live orders stay OFF.", field=field) from None
        if caps[key] is None:
            raise KalshiError(400, f"{field} is required; there is no default cap. Live orders stay OFF.",
                              field=field)
    return caps


def arm(home, read_config, writer, body):
    """The person's click saving both caps (dollars, whole cents) while the desk is in Live mode, for the
    environment the click named: it arms live orders with them. Refused in Paper mode and when config names the
    other environment. Config is written first, the seal second; the answer is the new status."""
    caps = _body_caps(body, required=True)
    seal.arm_from_desk(home, writer, caps[settings.LIVE_ORDER_CAP], caps[settings.LIVE_DAILY_CAP],
                       environment=clicked(body), read_config=read_config)
    return status(home, read_config, writer)


def set_mode(home, read_config, writer, body):
    """``POST /mode`` on the owner's desk: the one mode control.

    Paper is the off: every environment's seal and secret go, then config says off and paper (always reachable;
    a revoke that cannot finish is said, and without a seal nothing is sent). Live is the arming click: refused
    unless the configured environment's key is connected, and unless the environment and both caps the click names
    are what config holds now (the pane showed them). With both caps, and only when they are the caps this desk last
    armed with in this environment (``seal.remembered_caps``), it arms with them (config, then seal, one locked
    step). Otherwise it puts the desk in Live with reads only: with no caps the status says the caps come first;
    with caps the desk never armed (raised in config.yaml, or placed there before the first arm) it says
    ``seal.CAPS_OUTSIDE``, pointing to Account, where ``/live/arm`` takes the caps he types."""
    if body.get("mode") == "paper":
        seal.disarm_from_desk(home, writer)
        return status(home, read_config, writer)
    if body.get("mode") != "live":
        raise KalshiError(400, "mode must be paper or live", field=settings.setting_name(settings.MODE))
    cfg = read_config()
    env = _click_environment(cfg, body)
    shown = live_mode(home, cfg)
    if not shown["available"]:
        raise KalshiError(409, f"{shown['reason']} The desk stays on Paper.",
                          field=settings.setting_name(settings.MODE))
    wanted = _body_caps(body, required=False)
    configured, _problem = _caps(cfg)
    for key in (settings.LIVE_ORDER_CAP, settings.LIVE_DAILY_CAP):
        if wanted[key] != configured[key]:
            name = settings.setting_name(key)
            raise KalshiError(409, f"the desk showed {name} as {_dollars_or_unset(wanted[key])}, but it now says "
                                   f"{_dollars_or_unset(configured[key])} (it changed after the desk drew it). The "
                                   "desk stays on Paper; look again and click again.", field=name)
    order_cap, daily_cap = wanted[settings.LIVE_ORDER_CAP], wanted[settings.LIVE_DAILY_CAP]
    if order_cap is not None and daily_cap is not None and _caps_note(home, env, wanted) is None:
        seal.arm_from_desk(home, writer, order_cap, daily_cap, environment=env, read_config=read_config,
                           live_click=True)
    else:
        if writer is None:
            raise KalshiError(409, "this Hermes cannot write settings from the desk; the desk stays on Paper",
                              field=settings.setting_name(settings.MODE))
        settings.write_setting(writer, settings.setting_name(settings.MODE), "live")
    return status(home, read_config, writer)


def _dollars_or_unset(cents):
    return "not set" if cents is None else f"${_cap_text(cents)}"


# ---- connecting the account: the desk makes the key pair; Kalshi gets only the public key -----------------------

def generate_key(home, body):
    """``POST /live/key/generate``: a new key pair for the environment the click named (it moves no money, so
    config need not name it yet). Answers ONLY the public key, its fingerprint, its kind and when it was made.
    Replacing a saved key needs ``replace: true`` and revokes that environment's seal first, in one locked step."""
    env = clicked(body)
    replace = body.get("replace")
    if not isinstance(replace, bool):
        raise KalshiError(400, "replace is true or false", field="replace")
    store = keystore.KeyStore(home, env)
    made = seal.change_key(home, env, lambda: store.generate(replace=replace),
                           check=lambda: store.check_generate(replace))
    return {key: made[key] for key in ("public_key_pem", "fingerprint", "key_type", "created_ts")}


def save_key_id(home, body):
    """``POST /live/key/id``: the Key ID Kalshi showed for the registered public key. A new Key ID revokes that
    environment's seal (it is untested). Answers the account view, never the Key ID."""
    env = clicked(body)
    store = keystore.KeyStore(home, env)
    seal.change_key(home, env, lambda: store.set_key_id(body.get("api_key_id")),
                    check=lambda: store.check_key_id(body.get("api_key_id")))
    return {"account": _account(home, env)}


def test_key(home, body):
    """``POST /live/key/test``: one signed balance read (and the key list, for its scopes) for the environment the
    click named. Reads only. What it learned is kept with the key, unless the key changed while it ran."""
    env = clicked(body)
    store = keystore.KeyStore(home, env)
    if not store.connected():
        account = store.account()
        raise KalshiError(409, account.get("problem") or (keystore.NO_KEY_ID if account["state"] == "key_made"
                                                          else CONNECT_FIRST), field="api_key_id")
    tested = store.identity()
    result = live.Connector(environment=env).test_key()
    seal.under_lock(home, lambda: store.record_test(result["ok"], result["message"], result["scopes"], tested))
    return {"ok": result["ok"], "message": result["message"], "account": _account(home, env)}


def disconnect(home, body):
    """``POST /live/key/clear``: remove this environment's key and its seal. Always allowed for the owner."""
    env = clicked(body)
    seal.change_key(home, env, lambda: keystore.KeyStore(home, env).clear())
    return {"account": _account(home, env)}


def _with_environment(conn, answer):
    return {"environment": conn.environment, **answer}


def balance(read_config):
    conn = connector(read_config)
    return _with_environment(conn, conn.balance())


def open_orders(read_config, ticker=None):
    conn = connector(read_config)
    return _with_environment(conn, conn.open_orders(ticker))


def fills(read_config, ticker=None, limit=100):
    conn = connector(read_config)
    return _with_environment(conn, conn.fills(ticker, limit))


def positions(read_config):
    conn = connector(read_config)
    return _with_environment(conn, conn.positions())


def prepare(read_config, body):
    """Refused in this build (``SEND_INSTALLED``) before config, the journal or a transport is touched."""
    _refuse_without_send_screen()
    conn = connector_for_click(read_config, body)
    return conn.prepare_order(body["ticker"], body["side"], body["price_cents"], body["count"])


def send(read_config, body):
    """Refused in this build (``SEND_INSTALLED``) before config, the journal or a transport is touched. With a Send
    screen: the environment is in the digest of the terms the person saw, and the send refuses a confirm prepared
    for another environment than config names now."""
    _refuse_without_send_screen()
    return connector(read_config).send_prepared(body["client_order_id"], body["terms_digest"])


def cancel(read_config, body):
    return connector_for_click(read_config, body).cancel_order(body["order_id"], body["ticker"])


def reconcile(read_config, body):
    return connector_for_click(read_config, body).reconcile(body["client_order_id"])


def settings_view(home, read_config, writer):
    cfg = read_config()
    try:
        env = settings.live_environment(cfg)
    except ValueError:
        env = None
    presence = keystore.KeyStore(home, env).presence() if env else None
    return desk_settings.view(cfg, home, presence, writer is not None)


def settings_write(home, read_config, writer, unsetter, body):
    written = desk_settings.write(read_config(), home, body["setting"], body["value"], writer, unsetter)
    return {"written": written, **settings_view(home, read_config, writer)}
