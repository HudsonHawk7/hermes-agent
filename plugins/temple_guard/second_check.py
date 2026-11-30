"""The deterministic second check. Rules, not a second model.

It reads facts a machine can settle: the signer, the user's allowlist, the known
system paths, whether the thing is new since the baseline, and whether the
parent makes sense. It never asks a model, so it cannot be talked into an answer
by text it observed, and it must agree before any action would run (v2).
"""

from __future__ import annotations

import ntpath
from typing import Any, Iterable, Optional

from plugins.temple_guard import constants as C

SYSTEM_ROOTS = (
    "c:/windows/",
    "c:/program files/",
    "c:/program files (x86)/",
    "c:/programdata/microsoft/",
)

KNOWN_LAUNCHERS = (
    "explorer.exe",
    "services.exe",
    "svchost.exe",
    "winlogon.exe",
    "userinit.exe",
    "taskhostw.exe",
    "sihost.exe",
    "startmenuexperiencehost.exe",
    "runtimebroker.exe",
)

RISKY_PARENTS = (
    "winword.exe",
    "excel.exe",
    "powerpnt.exe",
    "outlook.exe",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "teams.exe",
    "slack.exe",
    "acrord32.exe",
)

RISKY_FOLDERS = ("/downloads/", "/temp/", "/tmp/", "/appdata/local/temp/")


def _norm(path: Optional[str]) -> str:
    if not path:
        return ""
    return str(path).replace("\\", "/").lower()


def _folder_of(path: str) -> str:
    return ntpath.dirname(path.replace("/", "\\")).replace("\\", "/").lower() + "/"


def _under_system(path: str) -> bool:
    return any(path.startswith(root) for root in SYSTEM_ROOTS)


def _allowlisted(path: str, allowlist: Iterable[str]) -> bool:
    for entry in allowlist:
        entry_norm = _norm(entry).rstrip("/")
        if not entry_norm:
            continue
        if path == entry_norm or path.startswith(entry_norm + "/") or path.startswith(entry_norm):
            return True
    return False


def evaluate(
    event: dict[str, Any],
    *,
    allowlist: Iterable[str] = (),
    second_check_on: bool = True,
) -> dict[str, Any]:
    """Return ``{verdict, risk, reasons}`` for one alert."""
    if not second_check_on:
        return {
            "verdict": C.CHECK_NO_OPINION,
            "risk": "unknown",
            "reasons": ["templeguard.second_check is NULL, so nothing runs"],
        }

    kind = event.get("kind")
    path = _norm(event.get("path"))
    signer = str(event.get("signer") or event.get("signature") or "").strip()
    parent = _norm(event.get("parent")).rsplit("/", 1)[-1]
    reasons: list[str] = []
    risk = "low"

    if kind in (C.KIND_PROCESS, C.KIND_AUTOSTART, C.KIND_FOLDER):
        if path and _allowlisted(path, allowlist):
            reasons.append("this path is on your allowlist")
        elif path and _under_system(path):
            reasons.append("this path is a known system folder")
        else:
            if signer and signer.lower() not in {"unsigned", "unknown", "none"}:
                reasons.append(f"the file is signed by {signer}")
            else:
                reasons.append("the file is unsigned, or its signature could not be read")
                risk = "high" if not signer else "medium"
            if path:
                reasons.append("the file is outside the system folders")
                if any(marker in path for marker in RISKY_FOLDERS):
                    reasons.append("it sits in a downloads or temp folder")
                    risk = "high"
            if event.get("new_since_baseline", True):
                reasons.append("it is new since the baseline")
        if kind == C.KIND_PROCESS and parent:
            if parent in KNOWN_LAUNCHERS:
                reasons.append(f"it was started by {parent}, which is a normal launcher")
            elif parent in RISKY_PARENTS:
                reasons.append(f"it was started by {parent}, which usually opens documents")
                risk = "high"
            else:
                reasons.append(f"it was started by {parent}")

    elif kind == C.KIND_PORT:
        local = str(event.get("local_address") or "")
        process = _norm(event.get("path"))
        if local.startswith(("127.", "::1", "[::1]")):
            reasons.append("the port listens on this machine only")
        else:
            reasons.append(f"the port listens on {local or 'every address'}, not just this machine")
            risk = "medium"
        if process and _under_system(process):
            reasons.append("a known system program opened it")
        elif process:
            reasons.append("the program that opened it is not a system program")
            risk = "high" if risk == "medium" else risk

    elif kind == C.KIND_REMOTE:
        address = str(event.get("remote_address") or "")
        if address.startswith(("127.", "10.", "192.168.", "::1", "172.16.", "172.17.", "172.18.",
                               "172.19.", "172.2", "172.30.", "172.31.")):
            reasons.append(f"{address or 'the address'} stays on your own networks")
        else:
            reasons.append(f"{address or 'the address'} is outside your own networks")
            risk = "medium"
        if signer and signer.lower() not in {"unsigned", "unknown", "none"}:
            reasons.append(f"the program that opened it is signed by {signer}")
        else:
            reasons.append("the program that opened it is unsigned, or its signature could not be read")
            risk = "high"
    else:
        return {
            "verdict": C.CHECK_NO_OPINION,
            "risk": "unknown",
            "reasons": [f"no rule covers a {kind or 'unknown'} alert"],
        }

    agree = risk == "low"
    if agree:
        reasons.append("nothing here needs a tap")
    return {
        "verdict": C.CHECK_AGREE if agree else C.CHECK_DISAGREE,
        "risk": risk,
        "reasons": reasons,
    }
