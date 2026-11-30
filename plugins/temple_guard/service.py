"""Temple Guard service: look, explain, second-check, log. Nothing runs.

v1 is watch-only. A tap is recorded as an intent and says "v2". No process is
ended, no port is closed, no rule is written, nothing is sent anywhere.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from plugins.temple_guard import audit, constants as C, explain, pin as pin_mod, second_check, settings
from plugins.temple_guard.sensors import Proc, Sources, command_executable

logger = logging.getLogger(__name__)
CT = ZoneInfo("America/Chicago")

_watcher_thread: Optional[threading.Thread] = None
_watcher_stop = threading.Event()


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def _now(now: Optional[datetime] = None) -> datetime:
    now = now or datetime.now(CT)
    return now if now.tzinfo else now.replace(tzinfo=CT)


def _iso(now: datetime) -> str:
    return now.astimezone(CT).isoformat(timespec="seconds")


def _clock(now: datetime) -> str:
    return now.astimezone(CT).strftime("%-I:%M %p") if os.name != "nt" else now.astimezone(CT).strftime("%I:%M %p").lstrip("0")


def event_id(kind: str, key: str) -> str:
    prefix = {
        C.KIND_PROCESS: "proc",
        C.KIND_PORT: "port",
        C.KIND_REMOTE: "net",
        C.KIND_AUTOSTART: "auto",
        C.KIND_FOLDER: "file",
    }.get(kind, kind)
    return f"{prefix}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:8]}"


def _state_path(name: str) -> Path:
    return settings.state_dir() / name


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("temple_guard: %s unreadable (%s)", path.name, exc)
    return default


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def baseline_path() -> Path:
    return _state_path("baseline.json")


def alerts_path() -> Path:
    return _state_path("last_alerts.json")


# --------------------------------------------------------------------------- #
# Baseline + diff
# --------------------------------------------------------------------------- #


def _baseline_from(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "created": _iso(_now()),
        "processes": {
            p.key: {"name": p.name, "path": p.path} for p in snapshot["processes"]
        },
        "listeners": sorted({c.key for c in snapshot["conns"] if c.state.upper() == "LISTEN"}),
        "remotes": sorted({c.key for c in snapshot["conns"] if c.state.upper() != "LISTEN"}),
        "autostarts": {
            a.key: {"where": a.where, "hive": a.hive, "name": a.name, "command": a.command}
            for a in snapshot["autostarts"]
        },
        "folders": {
            folder: {rel: info for rel, info in state.files.items()}
            for folder, state in snapshot["folders"].items()
        },
    }


def default_sources() -> Sources:
    """The sensor surface this run should use.

    A real run reads this machine. The hidden-Desktop proof points
    ``TEMPLEGUARD_E2E_EVENTS`` at a file of synthetic events so it never reads the
    operator's live machine.
    """
    events_file = os.environ.get("TEMPLEGUARD_E2E_EVENTS")
    if events_file:
        return Sources.synthetic(events_file)
    return Sources()


def ensure_baseline(sources: Optional[Sources] = None, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """First look seeds the baseline, so the first scan does not shout about everything."""
    path = baseline_path()
    existing = _read_json(path, None)
    if existing:
        return existing
    snapshot = (sources or default_sources()).snapshot(settings.watched_folders())
    baseline = _baseline_from(snapshot)
    _write_json(path, baseline)
    audit.append(
        {
            "kind": C.KIND_SETTING,
            "what": "baseline set: this is what the machine looked like when watching started",
            "ran": False,
            "when": _iso(_now(now)),
        }
    )
    return baseline


def _new_events(
    snapshot: dict[str, Any],
    baseline: dict[str, Any],
    sources: Sources,
    now: datetime,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    known_procs = baseline.get("processes") or {}
    for proc in snapshot["processes"]:
        if proc.key in known_procs:
            continue
        signer = proc.signer or sources.signer(proc.path)
        what = _process_words(proc, signer, known_procs)
        events.append(
            {
                "kind": C.KIND_PROCESS,
                "id": event_id(C.KIND_PROCESS, proc.key),
                "key": proc.key,
                "what": what,
                "path": proc.path,
                "signer": signer,
                "parent": _parent_name(proc, snapshot["processes"]),
                "when": _iso(now),
                "clock": _clock(now),
                "new_since_baseline": True,
                "detail": f"pid {proc.pid}",
            }
        )

    known_listeners = set(baseline.get("listeners") or [])
    for conn in snapshot["conns"]:
        if conn.state.upper() == "LISTEN":
            if conn.key in known_listeners:
                continue
            events.append(
                {
                    "kind": C.KIND_PORT,
                    "id": event_id(C.KIND_PORT, conn.key),
                    "key": conn.key,
                    "what": (
                        f"A program opened port {conn.local_port} on {conn.local_address or 'every address'}"
                        f"{' (' + Path(conn.path).name + ')' if conn.path else ''}."
                    ),
                    "path": conn.path,
                    "signer": sources.signer(conn.path) if conn.path else "unknown",
                    "local_address": conn.local_address,
                    "local_port": conn.local_port,
                    "when": _iso(now),
                    "clock": _clock(now),
                    "new_since_baseline": True,
                    "detail": f"{conn.proto} listener, pid {conn.pid}",
                }
            )
            continue
        if not conn.remote_address:
            continue
        if conn.key in set(baseline.get("remotes") or []):
            continue
        events.append(
            {
                "kind": C.KIND_REMOTE,
                "id": event_id(C.KIND_REMOTE, conn.key),
                "key": conn.key,
                "what": (
                    f"{Path(conn.path).name if conn.path else 'A program'} opened a connection to "
                    f"{conn.remote_address}:{conn.remote_port}."
                ),
                "path": conn.path,
                "signer": sources.signer(conn.path) if conn.path else "unknown",
                "remote_address": conn.remote_address,
                "remote_port": conn.remote_port,
                "when": _iso(now),
                "clock": _clock(now),
                "new_since_baseline": True,
                "detail": f"{conn.proto} outbound, pid {conn.pid}",
            }
        )

    known_auto = baseline.get("autostarts") or {}
    for item in snapshot["autostarts"]:
        if item.key in known_auto:
            continue
        # A Run value or Task is a command line; the thing that runs is its
        # executable, and that is what gets signed and checked against the
        # allowlist. Signing the whole command string always reads unsigned.
        exe = command_executable(item.command)
        events.append(
            {
                "kind": C.KIND_AUTOSTART,
                "id": event_id(C.KIND_AUTOSTART, item.key),
                "key": item.key,
                "what": f"Something was added to start with Windows: {item.name}.",
                "path": exe or item.command,
                "signer": sources.signer(exe or item.command) if item.command else "unknown",
                "parent": "",
                "when": _iso(now),
                "clock": _clock(now),
                "new_since_baseline": True,
                "detail": f"{item.where} in {item.hive}: {item.command}",
            }
        )

    known_folders = baseline.get("folders") or {}
    for folder, state in snapshot["folders"].items():
        if state.error:
            continue
        before = known_folders.get(folder) or {}
        for rel, info in state.files.items():
            old = before.get(rel)
            if old and old.get("sha256") == info.get("sha256"):
                continue
            changed = bool(old)
            events.append(
                {
                    "kind": C.KIND_FOLDER,
                    "id": event_id(C.KIND_FOLDER, f"{folder}|{rel}"),
                    "key": f"{folder}|{rel}",
                    "what": (
                        f"A file {'changed' if changed else 'appeared'} in a folder you watch: {rel}."
                    ),
                    "path": f"{folder}/{rel}",
                    "signer": "unknown",
                    "parent": "",
                    "when": _iso(now),
                    "clock": _clock(now),
                    "new_since_baseline": not changed,
                    "detail": "sha256 " + str(info.get("sha256") or "")[:12],
                }
            )
    return events


def _parent_name(proc: Proc, processes: list[Proc]) -> str:
    for other in processes:
        if other.pid == proc.ppid:
            return other.name or other.path
    return f"pid {proc.ppid}" if proc.ppid else ""


def _process_words(proc: Proc, signer: str, known: dict[str, Any]) -> str:
    where = "from the system folders" if proc.path.lower().startswith(("c:/windows", "c:\\windows", "c:/program files")) else (
        f"from {Path(proc.path).parent}" if proc.path else "with no readable path"
    )
    signed = "signed" if signer and signer.lower() not in ("unsigned", "unknown", "") else "not signed, or the signature could not be read"
    return f"A new program started: {proc.name} {where}, and it is {signed}."


# --------------------------------------------------------------------------- #
# One watch cycle
# --------------------------------------------------------------------------- #


def run_cycle(
    *,
    sources: Optional[Sources] = None,
    brain: Optional[Any] = None,
    now: Optional[datetime] = None,
    force: bool = False,
) -> dict[str, Any]:
    """Look once: diff, explain, second-check, log. Never acts."""
    now = _now(now)
    if not settings.is_watching() and not force:
        return {
            "ok": False,
            "watching": False,
            "reason": f"{C.SETTING_WATCH} is NULL: not watching, so nothing was read",
            "alerts": [],
        }
    sources = sources or default_sources()
    section = {
        "model_pin": settings.model_pin(),
        "ollama_url": settings.ollama_url(),
        "provider": settings.raw_section().get("provider"),
        "fallback": settings.raw_section().get("fallback"),
    }
    resolved = brain
    if resolved is None:
        try:
            resolved = explain.brain_for(section)
        except explain.LocalProviderError as exc:
            audit.append(
                {
                    "kind": C.KIND_SETTING,
                    "what": f"the brain was refused: {exc}",
                    "ran": False,
                    "when": _iso(now),
                }
            )
            return {"ok": False, "watching": True, "reason": str(exc), "alerts": []}
    if resolved is None:
        return {"ok": False, "watching": True, "reason": "no brain could be built; nothing ran", "alerts": []}
    brain = resolved

    baseline = ensure_baseline(sources, now=now)
    snapshot = sources.snapshot(settings.watched_folders())
    events = _new_events(snapshot, baseline, sources, now)

    allow = settings.allowlist()
    check_on = settings.is_second_check_on()
    alerts: list[dict[str, Any]] = []
    explained_by = "none"
    for event in events:
        explanation = brain.explain(event)
        explained_by = explanation.source
        check = second_check.evaluate(event, allowlist=allow, second_check_on=check_on)
        alert = {
            "id": event["id"],
            "kind": event["kind"],
            "kind_label": C.KIND_LABELS.get(event["kind"], event["kind"]),
            "when": event["when"],
            "clock": event["clock"],
            "what": event["what"],
            "words": explanation.text,
            "explained_by": explanation.source,
            "explain_ok": explanation.ok,
            "path": event.get("path") or "",
            "signer": event.get("signer") or "",
            "parent": event.get("parent") or "",
            "detail": event.get("detail") or "",
            "second_check": check,
            "taps": list(C.TAP_ACTIONS),
            "actions": "v2",
        }
        alerts.append(alert)
        audit.append(
            {
                "kind": event["kind"],
                "event": event["id"],
                "what": event["what"],
                "explained_by": explanation.source,
                "words": explanation.text,
                "second_check": check["verdict"],
                "risk": check["risk"],
                "ran": False,
                "when": _iso(now),
            }
        )

    updated = dict(baseline)
    updated["processes"] = dict(baseline.get("processes") or {})
    for proc in snapshot["processes"]:
        updated["processes"].setdefault(proc.key, {"name": proc.name, "path": proc.path})
    updated["listeners"] = sorted(
        set(baseline.get("listeners") or []) | {c.key for c in snapshot["conns"] if c.state.upper() == "LISTEN"}
    )
    updated["remotes"] = sorted(
        set(baseline.get("remotes") or []) | {c.key for c in snapshot["conns"] if c.state.upper() != "LISTEN"}
    )
    updated["autostarts"] = dict(baseline.get("autostarts") or {})
    for item in snapshot["autostarts"]:
        updated["autostarts"].setdefault(
            item.key, {"where": item.where, "hive": item.hive, "name": item.name, "command": item.command}
        )
    updated["folders"] = dict(baseline.get("folders") or {})
    for folder, state in snapshot["folders"].items():
        if not state.error:
            updated["folders"][folder] = dict(state.files)
    updated["last_scan"] = _iso(now)
    _write_json(baseline_path(), updated)

    if alerts:
        _write_json(
            alerts_path(),
            {"generated": _iso(now), "count": len(alerts), "alerts": alerts},
        )
    return {
        "ok": True,
        "watching": True,
        "scanned_at": _iso(now),
        "new": len(alerts),
        "alerts": alerts,
        "brain": {"source": explained_by},
    }


# --------------------------------------------------------------------------- #
# Taps (logged intent only) and the counts
# --------------------------------------------------------------------------- #


def tap(alert_id: str, action: str, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """A tap is an intent. In v1 it is logged and nothing runs."""
    action = (action or "").strip().lower()
    if action not in C.TAP_ACTIONS:
        return {"ok": False, "error": f"unknown tap {action!r}", "ran": False}
    label = C.TAP_LABELS.get(action, action)
    now = _now(now)
    stored = _read_json(alerts_path(), {"alerts": []})
    alert = next((a for a in stored.get("alerts") or [] if a.get("id") == alert_id), None)
    if alert is None:
        return {"ok": False, "error": f"no alert {alert_id!r} in this session", "ran": False}

    verdict = (alert.get("second_check") or {}).get("verdict")
    previous = [row for row in audit.read_rows(today_only=True) if (row.get("payload") or {}).get("event") == alert_id]
    earlier_taps = [row for row in previous if (row.get("payload") or {}).get("kind") == C.KIND_TAP]
    refused = verdict == C.CHECK_DISAGREE and not earlier_taps

    audit.append(
        {
            "kind": C.KIND_TAP,
            "event": alert_id,
            "action": action,
            "second_check": verdict,
            "refused": refused,
            "override": verdict == C.CHECK_DISAGREE and bool(earlier_taps),
            "ran": False,
            "v2": True,
            "what": (
                f"You tapped {label}. The second check {verdict}"
                + (" — the first tap was refused, as designed" if refused else "")
                + ". Nothing ran: taps only log in v1."
            ),
            "when": _iso(now),
        }
    )
    return {
        "ok": True,
        "ran": False,
        "v2": True,
        "logged": True,
        "refused": refused,
        "second_check": verdict,
        "message": (
            f"{label} is a v2 action. The second check {verdict}"
            + ("; the first tap was refused" if refused else "; this tap is logged as an override")
            if verdict == C.CHECK_DISAGREE
            else f"{label} is a v2 action. Logged; nothing ran."
        ),
    }


def counts(*, now: Optional[datetime] = None) -> dict[str, Any]:
    """Taps today. Nothing ran, so the label says taps, not blocks."""
    rows = audit.read_rows(today_only=True)
    tally = {C.TAP_QUARANTINE: 0, C.TAP_BLOCK: 0, C.TAP_ALLOW_ONCE: 0}
    for row in rows:
        payload = row.get("payload") or {}
        if payload.get("kind") == C.KIND_TAP and payload.get("action") in tally:
            tally[payload["action"]] += 1
    return {
        "quarantine": tally[C.TAP_QUARANTINE],
        "block": tally[C.TAP_BLOCK],
        "allow": tally[C.TAP_ALLOW_ONCE],
        "total": sum(tally.values()),
        "label": "taps today (nothing ran)",
    }


# --------------------------------------------------------------------------- #
# Status, settings, chain
# --------------------------------------------------------------------------- #


def status() -> dict[str, Any]:
    snap = settings.snapshot()
    verified = pin_mod.verify(snap["model_pin"])
    try:
        explain.assert_local_provider_only(settings.raw_section())
        provider_ok, provider_reason = True, ""
    except explain.LocalProviderError as exc:
        provider_ok, provider_reason = False, str(exc)
    chain = audit.verify()
    last = _read_json(alerts_path(), {"generated": None, "count": 0, "alerts": []})
    return {
        "plugin": C.PLUGIN_LABEL,
        "feature": C.FEATURE_CODE,
        "watching": snap["watch_enabled"],
        "settings": snap["settings"],
        "egress": snap["egress"],
        "egress_null": snap["egress"] is None,
        "second_check": snap["second_check"],
        "model": {
            "fingerprint": pin_mod.fingerprint(snap["model_pin"]),
            "verified": verified["ok"],
            "reasons": verified["reasons"],
            "url": snap["ollama_url"],
            "pin_null": snap["model_pin"] is None,
        },
        "provider": {"local_only": provider_ok, "reason": provider_reason},
        "audit": {
            "dir": str(settings.audit_dir()),
            "chain": chain.as_dict(),
            "today": audit.today_summary(),
        },
        "counts": counts(),
        "last_scan": (_read_json(baseline_path(), {}) or {}).get("last_scan"),
        "alerts": last.get("alerts") or [],
        "alerts_generated": last.get("generated"),
        "actions": "v2",
        "claim": "tamper-evident, not incorruptible",
    }


def verify_chain() -> dict[str, Any]:
    report = audit.verify().as_dict()
    audit.append(
        {
            "kind": C.KIND_SETTING,
            "what": "chain checked: " + ("holds" if report["ok"] else "broken — " + report["reason"]),
            "ran": False,
            "when": _iso(_now()),
        }
    )
    return report


def set_watch(on: bool) -> dict[str, Any]:
    settings.write(watch_enabled=bool(on))
    if on:
        ensure_baseline()
    audit.append(
        {
            "kind": C.KIND_SETTING,
            "what": f"{C.SETTING_WATCH} set to {'On' if on else 'NULL (off)'}",
            "ran": False,
            "when": _iso(_now()),
        }
    )
    return {"ok": True, "watch_enabled": bool(on)}


def set_egress(mode: Optional[str]) -> dict[str, Any]:
    if mode in ("", "off", "none"):
        mode = None
    if mode not in C.EGRESS_VALUES:
        return {
            "ok": False,
            "error": "egress is off (NULL) or ask me; there is no allow-all",
            "value": mode,
        }
    settings.write(egress_allow=mode)
    audit.append(
        {
            "kind": C.KIND_SETTING,
            "what": f"{C.SETTING_EGRESS} set to {mode or 'NULL (off)'}",
            "ran": False,
            "when": _iso(_now()),
        }
    )
    return {"ok": True, "egress": mode}


def stage_model_update(model: Optional[str] = None) -> dict[str, Any]:
    """Offer a pin; show old and new hashes. v1 never applies it."""
    current = pin_mod.fingerprint(settings.model_pin())
    offered: dict[str, Any]
    if not model:
        offered = {"state": "null", "short": "NULL", "full": "NULL", "model": ""}
        reason = "no model name was offered"
    else:
        try:
            candidate = pin_mod.make_pin(model)
            offered = pin_mod.fingerprint(candidate)
            reason = ""
        except pin_mod.PinError as exc:
            offered = {"state": "missing", "short": "not on this machine", "full": "", "model": model}
            reason = str(exc)
    audit.append(
        {
            "kind": C.KIND_SETTING,
            "what": "model update offered; v1 changes no weights and loads no model",
            "old": current,
            "new": offered,
            "applied": False,
            "reasons": [reason] if reason else [],
            "ran": False,
            "when": _iso(_now()),
        }
    )
    return {
        "ok": not reason,
        "applied": False,
        "needs_tap": True,
        "old": current,
        "new": offered,
        "reason": reason or "v1 does not load a model; the pin changes only by your tap in v2",
    }


def set_model_pin(pin: Optional[dict[str, Any]]) -> dict[str, Any]:
    """The user's own tap on a pin. Refused unless the model on disk matches it."""
    if pin is None:
        settings.write(model_pin=None)
        audit.append(
            {"kind": C.KIND_SETTING, "what": f"{C.SETTING_MODEL_PIN} set to NULL", "ran": False,
             "when": _iso(_now())}
        )
        return {"ok": True, "model_pin": None}
    check = pin_mod.verify(pin, max_cache_age=0)  # a tap reads the bytes again
    if not check["ok"]:
        return {"ok": False, "reasons": check["reasons"]}
    settings.write(model_pin=pin)
    audit.append(
        {
            "kind": C.KIND_SETTING,
            "what": f"{C.SETTING_MODEL_PIN} pinned to {pin_mod.fingerprint(pin)['short']}",
            "ran": False,
            "when": _iso(_now()),
        }
    )
    return {"ok": True, "model_pin": pin}


def verify_start() -> dict[str, Any]:
    """Would the guard start? A NULL or mismatched pin refuses."""
    snap = settings.snapshot()
    verified = pin_mod.verify(snap["model_pin"], max_cache_age=0)  # start reads the bytes
    try:
        explain.assert_local_provider_only(settings.raw_section())
        provider_ok, provider_reason = True, ""
    except explain.LocalProviderError as exc:
        provider_ok, provider_reason = False, str(exc)
    return {
        "start_ok": bool(verified["ok"] and provider_ok),
        "pin": verified["ok"],
        "pin_null": snap["model_pin"] is None,
        "reasons": verified["reasons"] + ([provider_reason] if provider_reason else []),
        "provider_local_only": provider_ok,
    }


# --------------------------------------------------------------------------- #
# Optional background watcher (read-only; no egress, no actions)
# --------------------------------------------------------------------------- #


def start_watcher(interval: float = 60.0) -> None:
    global _watcher_thread
    if os.environ.get("TEMPLEGUARD_NO_WATCHER"):
        return
    if not settings.is_watching():
        return
    if _watcher_thread and _watcher_thread.is_alive():
        return
    _watcher_stop.clear()

    def loop() -> None:
        while not _watcher_stop.wait(interval):
            if not settings.is_watching():
                return
            try:
                run_cycle()
            except Exception as exc:  # a failed scan is logged, never hidden
                logger.warning("temple_guard scan failed: %s", exc)
                audit.append(
                    {"kind": C.KIND_SETTING, "what": f"scan failed: {type(exc).__name__}",
                     "ran": False, "when": _iso(_now())}
                )

    _watcher_thread = threading.Thread(target=loop, name="temple-guard-watch", daemon=True)
    _watcher_thread.start()


def stop_watcher() -> None:
    _watcher_stop.set()
    global _watcher_thread
    _watcher_thread = None
