"""Append-only, hash-chained audit log.

One JSONL file per day under ``<root>/audit/`` (default ``S:/ForceAgents/templeguard/audit``,
never C:). Every row holds ``prev_hash`` and ``row_hash = sha256(prev_hash + canonical_row)``.
``verify`` recomputes the whole chain, so a rewritten row fails it.

A write-once ``<date>.head`` file anchors the first hash of each day, so a whole day
cannot be swapped out cleanly. This makes the log tamper-EVIDENT. It does not make
it incorruptible, and nothing here claims that.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
GENESIS = "0" * 64

_write_lock = threading.Lock()


class AnchorError(RuntimeError):
    """The day's write-once anchor file disagrees with the chain on disk."""


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def row_hash(prev_hash: str, payload: Any) -> str:
    return hashlib.sha256((prev_hash + _canonical(payload)).encode("utf-8")).hexdigest()


def _day(now: Optional[datetime]) -> str:
    now = now or datetime.now(CT)
    if now.tzinfo is None:
        now = now.replace(tzinfo=CT)
    return now.astimezone(CT).strftime("%Y-%m-%d")


def _audit_dir(audit_dir: Optional[Path] = None) -> Path:
    if audit_dir is not None:
        return Path(audit_dir)
    from plugins.temple_guard import settings

    return settings.audit_dir()


def _refuse_c_drive(path: Path) -> None:
    """The audit log never lands on C: (ARCHITECTURE.md 6)."""
    drive = path.drive or (path.parts[0] if path.parts else "")
    if str(drive).upper() == "C:":
        raise ValueError("temple_guard: the audit log never goes on C:")


def day_file(day: str, audit_dir: Optional[Path] = None) -> Path:
    return _audit_dir(audit_dir) / f"{day}.jsonl"


def head_file(day: str, audit_dir: Optional[Path] = None) -> Path:
    return _audit_dir(audit_dir) / f"{day}.head"


def _day_files(adir: Path) -> list[Path]:
    if not adir.is_dir():
        return []
    return sorted(p for p in adir.glob("*.jsonl") if p.is_file())


def _last_hash(path: Path) -> str:
    last = GENESIS
    if not path.is_file():
        return last
    with path.open("rb") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                continue
            h = row.get("row_hash")
            if isinstance(h, str) and len(h) == 64:
                last = h
    return last


def _chain_anchor(day: str, adir: Path) -> str:
    """The hash this day's first row must chain to: the previous day's tail."""
    earlier = [p for p in _day_files(adir) if p.stem < day]
    if not earlier:
        return GENESIS
    return _last_hash(earlier[-1])


def _write_day_head(day: str, anchor: str, adir: Path) -> None:
    path = head_file(day, adir)
    payload = (anchor + "\n").encode("ascii")
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        existing = path.read_text(encoding="ascii", errors="replace").strip()
        if existing != anchor:
            raise AnchorError(
                f"audit day anchor for {day} says {existing[:12]}… but the chain starts at "
                f"{anchor[:12]}…"
            ) from None
        return
    try:
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)


def append(payload: dict[str, Any], *, audit_dir: Optional[Path] = None, now: Optional[datetime] = None) -> dict[str, Any]:
    """Append one row and return the stored row (payload + hashes)."""
    adir = _audit_dir(audit_dir)
    _refuse_c_drive(adir)
    adir.mkdir(parents=True, exist_ok=True)
    day = _day(now)
    with _write_lock:
        _write_day_head(day, _chain_anchor(day, adir), adir)
        path = day_file(day, adir)
        prev = _last_hash(path)
        row = {"payload": payload, "prev_hash": prev, "row_hash": row_hash(prev, payload)}
        line = (json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        fd = os.open(str(path), os.O_CREAT | os.O_APPEND | os.O_WRONLY)
        try:
            os.write(fd, line)
            os.fsync(fd)
        finally:
            os.close(fd)
    return row


def read_rows(*, audit_dir: Optional[Path] = None, today_only: bool = False) -> list[dict[str, Any]]:
    adir = _audit_dir(audit_dir)
    files = _day_files(adir)
    if today_only and files:
        files = [p for p in files if p.stem == _day(None)]
    rows: list[dict[str, Any]] = []
    for path in files:
        with path.open("r", encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    rows.append(json.loads(raw))
                except json.JSONDecodeError:
                    rows.append({"broken": raw[:200]})
    return rows


@dataclass
class ChainReport:
    ok: bool
    rows_checked: int = 0
    days_checked: int = 0
    broken_at: Optional[str] = None
    reason: str = ""
    head: str = GENESIS
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "rows_checked": self.rows_checked,
            "days_checked": self.days_checked,
            "broken_at": self.broken_at,
            "reason": self.reason,
            "head": self.head,
        }


def verify(*, audit_dir: Optional[Path] = None) -> ChainReport:
    """Recompute every hash. One rewritten row fails the check."""
    adir = _audit_dir(audit_dir)
    report = ChainReport(ok=True)
    files = _day_files(adir)
    running = GENESIS
    for path in files:
        day = path.stem
        anchor = _chain_anchor(day, adir)
        head_path = head_file(day, adir)
        if head_path.is_file():
            written = head_path.read_text(encoding="ascii", errors="replace").strip()
            if written != anchor:
                report.ok = False
                report.broken_at = f"{day}:head"
                report.reason = (
                    f"the day anchor says {written[:12]}… but the chain starts at {anchor[:12]}…"
                )
                return report
        running = anchor
        report.days_checked += 1
        with path.open("r", encoding="utf-8") as fh:
            for number, raw in enumerate(fh, start=1):
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError:
                    report.ok = False
                    report.broken_at = f"{day}:{number}"
                    report.reason = "a row is not valid JSON"
                    return report
                if set(row) != {"payload", "prev_hash", "row_hash"}:
                    report.ok = False
                    report.broken_at = f"{day}:{number}"
                    report.reason = "a row carries fields the chain does not write"
                    return report
                prev = row.get("prev_hash")
                if prev != running:
                    report.ok = False
                    report.broken_at = f"{day}:{number}"
                    report.reason = (
                        f"row {number} chains to {str(prev)[:12]}… but the row before it ends "
                        f"at {running[:12]}…"
                    )
                    return report
                expect = row_hash(running, row.get("payload"))
                if row.get("row_hash") != expect:
                    report.ok = False
                    report.broken_at = f"{day}:{number}"
                    report.reason = (
                        f"row {number}'s payload no longer matches its hash "
                        f"(expected {expect[:12]}…, found {str(row.get('row_hash'))[:12]}…)"
                    )
                    return report
                running = expect
                report.rows_checked += 1
        report.head = running
    return report


def today_summary(*, audit_dir: Optional[Path] = None) -> dict[str, Any]:
    rows = read_rows(audit_dir=audit_dir, today_only=True)
    counts: dict[str, int] = {}
    for row in rows:
        payload = row.get("payload") or {}
        kind = payload.get("kind") or "other"
        counts[kind] = counts.get(kind, 0) + 1
    return {"day": _day(None), "rows": len(rows), "counts": counts}


def _day_of_file(stamp: float) -> date:
    return datetime.fromtimestamp(stamp, CT).date()
