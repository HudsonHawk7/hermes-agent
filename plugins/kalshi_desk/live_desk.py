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


def connector_for_click(read_config, body):
    """A connector for the environment the click named, refused when config now names the other one: a config-only
    edit between the pane drawing and the click must not move the click to other money."""
    wanted, configured = clicked(body), environment(read_config())
    if wanted != configured:
        name = settings.setting_name(settings.LIVE_ENVIRONMENT)
        raise KalshiError(409, f"the desk showed Kalshi {wanted}, but {name} now says {configured} (it changed "
                               "after the desk drew it). Nothing was sent; look again and click again.", field=name)
    return live.Connector(environment=wanted)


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


def _presence(home):
    found = {}
    for env in settings.ENVIRONMENTS:
        try:
            found[env] = keystore.KeyStore(home, env).presence()["private_key"]
        except KalshiError:
            found[env] = None
    return found


def _caps(cfg):
    caps, problems = {}, []
    for key in (settings.LIVE_ORDER_CAP, settings.LIVE_DAILY_CAP):
        try:
            caps[key] = settings.live_cap_cents(cfg, key)
        except ValueError as exc:
            caps[key] = None
            problems.append(str(exc))
    return caps, ("; ".join(problems) or None)


def status(home, read_config, writer):
    """The live switch as the desk draws it. Settles every seal first, so what it says is what a send would meet.

    ``armed`` is True only when config says ON for this environment with both caps and a valid desk seal matches
    them: exactly the gate a send passes before its per-order checks."""
    cfg, reason = settled_config(home, read_config)
    answer = {"environment": None, "environment_setting": settings.setting_name(settings.LIVE_ENVIRONMENT),
              "environment_problem": None, "hosts": dict(live.ENVIRONMENTS),
              "live_orders_enabled": settings.live_orders_on(cfg), "armed": False, "armed_reason": None,
              "order_cap_cents": None, "daily_cap_cents": None, "cap_problem": None, "spent_today_cents": None,
              "remaining_today_cents": None, "key": _presence(home), "writable": writer is not None,
              "unresolved_orders": [], "journal_problem": None}
    try:
        env = settings.live_environment(cfg)
    except ValueError as exc:
        answer.update(environment_problem=str(exc), armed_reason=f"Live orders are OFF: {exc}")
        return answer
    caps, cap_problem = _caps(cfg)
    order_cap, daily_cap = caps[settings.LIVE_ORDER_CAP], caps[settings.LIVE_DAILY_CAP]
    answer.update(environment=env, order_cap_cents=order_cap, daily_cap_cents=daily_cap, cap_problem=cap_problem)
    conn = live.Connector(environment=env)
    try:
        spent = conn.spent_today_cents()
        answer.update(spent_today_cents=spent, unresolved_orders=conn.unresolved(),
                      remaining_today_cents=None if daily_cap is None else daily_cap - spent)
    except KalshiError as exc:
        answer["journal_problem"] = str(exc)
    if reason:
        answer["armed_reason"] = reason
    elif not answer["live_orders_enabled"]:
        answer["armed_reason"] = f"{settings.setting_name(settings.LIVE_ORDERS)} is off."
    elif order_cap is None or daily_cap is None:
        answer["armed_reason"] = cap_problem or "both live caps must be set; there is no default cap."
    else:
        try:
            seal.verify(home, order_cap, daily_cap, environment=env)
            answer["armed"] = True
        except KalshiError as exc:
            answer["armed_reason"] = str(exc)
    return answer


def arm(home, read_config, writer, body):
    """The person's click turning live orders ON with both caps (dollars, whole cents) for the environment the
    click named, refused when config names the other. Config is written first, the seal second; the answer is the
    new status."""
    caps = {}
    for key, field in ((settings.LIVE_ORDER_CAP, "order_cap_usd"), (settings.LIVE_DAILY_CAP, "daily_cap_usd")):
        value = body.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise KalshiError(400, f"{field} takes a dollar amount as text, such as \"5.00\"", field=field)
        try:
            caps[key] = settings.live_cap_cents({settings.SECTION: {key: value}}, key)
        except ValueError as exc:
            raise KalshiError(400, f"{exc}. Live orders stay OFF.", field=field) from None
        if caps[key] is None:
            raise KalshiError(400, f"{field} is required; there is no default cap. Live orders stay OFF.",
                              field=field)
    seal.arm_from_desk(home, writer, caps[settings.LIVE_ORDER_CAP], caps[settings.LIVE_DAILY_CAP],
                       environment=clicked(body), read_config=read_config)
    return status(home, read_config, writer)


def disarm(home, read_config, writer):
    """The person's click turning live orders OFF: every environment's seal goes, then config says off."""
    seal.disarm_from_desk(home, writer)
    return status(home, read_config, writer)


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
    conn = connector_for_click(read_config, body)
    return conn.prepare_order(body["ticker"], body["side"], body["price_cents"], body["count"])


def send(read_config, body):
    """The environment is in the digest of the terms the person saw, and the send refuses a confirm prepared for
    another environment than config names now."""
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
