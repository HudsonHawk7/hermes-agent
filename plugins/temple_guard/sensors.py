"""Read-only sensors, user mode, no admin.

Processes (toolhelp snapshot + image path + parent + signer), listening ports and
outbound addresses (Get-NetTCPConnection / Get-NetUDPEndpoint), autostarts
(Run/RunOnce, Startup folders, Scheduled Tasks) and SHA-256 of the folders the
user names.

Every read is metadata. The only place file bytes are read is the SHA-256 of a
watched folder, and even there the bytes are hashed and dropped. Nothing here
writes, elevates, kills or blocks.
"""

from __future__ import annotations

import csv
import ctypes
import hashlib
import io
import json
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform.startswith("win")

# PROCESS_QUERY_LIMITED_INFORMATION (0x1000) works for a user on their own processes.
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TH32CS_SNAPPROCESS = 0x00000002
_MAX_PATH = 32768


@dataclass
class Proc:
    pid: int
    ppid: int
    name: str
    path: str
    signer: str = ""

    @property
    def key(self) -> str:
        return f"{self.name.lower()}|{self.path.lower()}"


@dataclass
class Conn:
    proto: str
    local_address: str
    local_port: int
    remote_address: str = ""
    remote_port: int = 0
    state: str = ""
    pid: int = 0
    path: str = ""

    @property
    def key(self) -> str:
        if self.proto == "udp":
            return f"udp|{self.local_address}:{self.local_port}"
        if self.state.upper() == "LISTEN":
            return f"{self.proto}|listen|{self.local_address}:{self.local_port}|{self.pid}"
        return f"{self.proto}|{self.remote_address}:{self.remote_port}|{self.pid}"


@dataclass
class Autostart:
    where: str  # run | runonce | startup | task
    hive: str  # hkcu | hklm | user | common | task
    name: str
    command: str

    @property
    def key(self) -> str:
        return f"{self.where}|{self.hive}|{self.name.lower()}"


@dataclass
class FolderState:
    folder: str
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    error: str = ""


# --------------------------------------------------------------------------- #
# Processes
# --------------------------------------------------------------------------- #


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _image_path(pid: int) -> str:
    if not IS_WINDOWS:
        return ""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            size = ctypes.c_ulong(_MAX_PATH)
            buffer = ctypes.create_unicode_buffer(_MAX_PATH)
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size))
            return buffer.value if ok else ""
        finally:
            kernel32.CloseHandle(handle)
    except OSError:
        return ""


def list_processes() -> list[Proc]:
    """Every process, from a toolhelp snapshot. No admin needed."""
    if not IS_WINDOWS:
        return []
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snapshot in (0, -1):
        raise OSError("CreateToolhelp32Snapshot failed")
    procs: list[Proc] = []
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            pid = int(entry.th32ProcessID)
            name = entry.szExeFile or ""
            procs.append(Proc(pid=pid, ppid=int(entry.th32ParentProcessID), name=name,
                              path=_image_path(pid)))
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return procs


_signer_cache: dict[str, str] = {}

_EXE_MARKERS = (".exe", ".com", ".bat", ".cmd", ".lnk", ".scr")


def command_executable(command: str) -> str:
    """The program a Run key, Scheduled Task or shortcut command actually starts.

    ``"C:\\Program Files\\App\\app.exe" --background`` gives the quoted path;
    ``C:\\Tools\\app.exe -x`` gives the path up to ``.exe``; a bare name with no
    arguments is returned as it stands. Pure: no I/O, safe to call anywhere.
    """
    text = (command or "").strip()
    if not text:
        return ""
    if text[0] in ("\"", "'"):
        end = text.find(text[0], 1)
        return text[1:end] if end > 0 else text[1:]
    lowered = text.lower()
    for marker in _EXE_MARKERS:
        index = lowered.find(marker)
        if index >= 0:
            return text[: index + len(marker)]
    return text.split(" ", 1)[0]


def _ps_literal(value: str) -> str:
    """A single-quoted PowerShell string literal.

    Watched text (a Run value, a shortcut name) is data, never code. Inside
    single quotes PowerShell expands nothing, and an embedded quote is escaped
    by doubling it, so a planted ``$(...)`` or ``$env:`` stays text. Splicing
    ``json.dumps`` into a double-quoted PowerShell string did the opposite: a
    Startup shortcut named ``$(New-Item ...).lnk`` ran at scan time.
    """
    text = str(value).replace("\x00", "")
    return "'" + text.replace("'", "''") + "'"


def _lnk_target(path: str) -> str:
    """Where a Windows shortcut points. Reads the link's metadata only."""
    if not path or not IS_WINDOWS:
        return ""
    ps = (
        "$ErrorActionPreference='Stop';"
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({_ps_literal(path)});"
        "if($s.TargetPath){$s.TargetPath}else{''}"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("temple_guard: shortcut target read failed for %s (%s)", path, exc)
        return ""
    return (out.stdout or "").strip()


def signer_for(path: str) -> str:
    """Authenticode signer subject, 'unsigned', or 'unknown'. Metadata only.

    The caller hands over a whole Run/Task command line or a shortcut path; the
    executable is resolved first, because asking for the signature of a command
    string (or of a ``.lnk``) always comes back unsigned and makes the second
    check cry wolf about signed programs.
    """
    if not path or not IS_WINDOWS:
        return "unknown"
    target = command_executable(path)
    if target and not os.path.dirname(target):
        # A bare name ("notepad") is not a path: ask Windows where it actually
        # is, or a genuinely signed program launched by name reads "unsigned".
        resolved = shutil.which(target)
        if resolved:
            target = resolved
    if target.lower().endswith(".lnk"):
        target = _lnk_target(target) or target
    key = target.lower()
    if key in _signer_cache:
        return _signer_cache[key]
    ps = (
        "$ErrorActionPreference='Stop';"
        f"$s=Get-AuthenticodeSignature -LiteralPath {_ps_literal(target)};"
        "if($s.Status -eq 'Valid' -and $s.SignerCertificate){"
        "$s.SignerCertificate.Subject}else{'unsigned'}"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=20, check=False,
        )
        value = (out.stdout or "").strip() or "unsigned"
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("temple_guard: signer read failed for %s (%s)", target, exc)
        value = "unknown"
    _signer_cache[key] = value
    return value


# --------------------------------------------------------------------------- #
# Network (local connection table only — no packets, no egress)
# --------------------------------------------------------------------------- #


def _ps_json(script: str) -> Any:
    if not IS_WINDOWS:
        return []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("temple_guard: connection table unreadable (%s)", exc)
        return []
    text = (out.stdout or "").strip()
    if not text:
        return []
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.warning("temple_guard: connection table was not JSON")
        return []


_TCP_SCRIPT = (
    "Get-NetTCPConnection | Select-Object LocalAddress,LocalPort,RemoteAddress,"
    "RemotePort,State,OwningProcess | ConvertTo-Json -Compress"
)
_UDP_SCRIPT = (
    "Get-NetUDPEndpoint | Select-Object LocalAddress,LocalPort,OwningProcess | "
    "ConvertTo-Json -Compress"
)


def _rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [r for r in value if isinstance(r, dict)]
    return []


def list_connections() -> list[Conn]:
    """Listeners and outbound remotes, from the local TCP/UDP tables."""
    paths = {p.pid: p.path for p in list_processes()}
    conns: list[Conn] = []
    for row in _rows(_ps_json(_TCP_SCRIPT)):
        pid = int(row.get("OwningProcess") or 0)
        conns.append(
            Conn(
                proto="tcp",
                local_address=str(row.get("LocalAddress") or ""),
                local_port=int(row.get("LocalPort") or 0),
                remote_address=str(row.get("RemoteAddress") or ""),
                remote_port=int(row.get("RemotePort") or 0),
                state=str(row.get("State") or ""),
                pid=pid,
                path=paths.get(pid, ""),
            )
        )
    for row in _rows(_ps_json(_UDP_SCRIPT)):
        pid = int(row.get("OwningProcess") or 0)
        conns.append(
            Conn(
                proto="udp",
                local_address=str(row.get("LocalAddress") or ""),
                local_port=int(row.get("LocalPort") or 0),
                state="LISTEN",
                pid=pid,
                path=paths.get(pid, ""),
            )
        )
    return conns


# --------------------------------------------------------------------------- #
# Autostarts
# --------------------------------------------------------------------------- #

_RUN_KEYS = (
    ("hkcu", r"Software\Microsoft\Windows\CurrentVersion\Run"),
    ("hkcu", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("hklm", r"Software\Microsoft\Windows\CurrentVersion\Run"),
    ("hklm", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
)


def _startup_dirs() -> list[tuple[str, Path]]:
    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    dirs: list[tuple[str, Path]] = []
    if appdata:
        dirs.append(("user", Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup"))
    if programdata:
        dirs.append(("common", Path(programdata) / "Microsoft/Windows/Start Menu/Programs/Startup"))
    return dirs


def list_autostarts() -> list[Autostart]:
    out: list[Autostart] = []
    if IS_WINDOWS:
        import winreg

        for hive, sub in _RUN_KEYS:
            root = winreg.HKEY_CURRENT_USER if hive == "hkcu" else winreg.HKEY_LOCAL_MACHINE
            where = "runonce" if sub.endswith("RunOnce") else "run"
            try:
                with winreg.OpenKey(root, sub) as key:
                    index = 0
                    while True:
                        try:
                            name, value, _ = winreg.EnumValue(key, index)
                        except OSError:
                            break
                        out.append(Autostart(where=where, hive=hive, name=name, command=str(value)))
                        index += 1
            except OSError:
                continue  # a key that is not there is not an error
        for hive, folder in _startup_dirs():
            try:
                for entry in folder.iterdir():
                    if entry.name.lower() == "desktop.ini":
                        continue
                    out.append(
                        Autostart(where="startup", hive=hive, name=entry.name, command=str(entry))
                    )
            except OSError:
                continue
        out.extend(_scheduled_tasks())
    return out


def _scheduled_tasks() -> list[Autostart]:
    try:
        res = subprocess.run(
            ["schtasks", "/query", "/fo", "CSV", "/nh"],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    tasks: list[Autostart] = []
    for row in csv.reader(io.StringIO(res.stdout or "")):
        if len(row) < 3 or not row[0]:
            continue
        tasks.append(
            Autostart(where="task", hive="task", name=row[0].strip('"'), command=row[2])
        )
    return tasks


# --------------------------------------------------------------------------- #
# Watched folders
# --------------------------------------------------------------------------- #

MAX_HASH_BYTES = 256 * 1024 * 1024


def hash_folder(folder: str) -> FolderState:
    """SHA-256 of each file under the folder. Bytes are hashed and dropped."""
    root = Path(folder)
    state = FolderState(folder=str(root))
    if not root.is_dir():
        state.error = f"{folder} is not a folder"
        return state
    try:
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            try:
                digest = hashlib.sha256()
                size = path.stat().st_size
                with path.open("rb") as fh:
                    read = 0
                    while True:
                        chunk = fh.read(1024 * 1024)
                        if not chunk:
                            break
                        read += len(chunk)
                        if read > MAX_HASH_BYTES:
                            raise ValueError("too large to hash")
                        digest.update(chunk)
                rel = str(path.relative_to(root)).replace("\\", "/")
                state.files[rel] = {"sha256": digest.hexdigest(), "size": size}
            except (OSError, ValueError) as exc:
                rel = str(path.relative_to(root)).replace("\\", "/")
                state.files[rel] = {"error": type(exc).__name__}
    except OSError as exc:
        state.error = f"could not read {folder}: {exc}"
    return state


# --------------------------------------------------------------------------- #
# One injectable surface
# --------------------------------------------------------------------------- #


@dataclass
class Sources:
    """The whole sensor surface, injectable so the e2e can use synthetic events."""

    processes: Callable[[], list[Proc]] = list_processes
    connections: Callable[[], list[Conn]] = list_connections
    autostarts: Callable[[], list[Autostart]] = list_autostarts
    folder: Callable[[str], FolderState] = hash_folder
    signer: Callable[[str], str] = signer_for

    @classmethod
    def synthetic(cls, events_path: str | Path) -> Sources:
        """E2E only: read the sensor surface from a JSON file of synthetic events.

        The hidden-Desktop proof must never read the operator's live machine, so
        the harness points ``TEMPLEGUARD_E2E_EVENTS`` at a file that names a test
        program, a test listener, a test startup file and test folders.
        """
        data = json.loads(Path(events_path).read_text(encoding="utf-8"))
        procs = [Proc(**row) for row in data.get("processes", [])]
        conns = [Conn(**row) for row in data.get("connections", [])]
        autos = [Autostart(**row) for row in data.get("autostarts", [])]
        folders = {
            name: FolderState(
                folder=name,
                files={rel: dict(info) for rel, info in files.items()},
            )
            for name, files in (data.get("folders") or {}).items()
        }
        signers = dict(data.get("signers") or {})
        return cls(
            processes=lambda: list(procs),
            connections=lambda: list(conns),
            autostarts=lambda: list(autos),
            folder=lambda name: folders.get(name, FolderState(folder=name)),
            signer=lambda path: signers.get(path, data.get("default_signer", "unsigned")),
        )

    def snapshot(self, watched_folders: Optional[list[str]] = None) -> dict[str, Any]:
        procs = self.processes()
        conns = self.connections()
        autos = self.autostarts()
        paths = {p.pid: p.path for p in procs}
        for conn in conns:
            if not conn.path:
                conn.path = paths.get(conn.pid, "")
        folders = {str(f): self.folder(str(f)) for f in (watched_folders or [])}
        return {
            "processes": procs,
            "conns": conns,
            "autostarts": autos,
            "folders": folders,
        }
