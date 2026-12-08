"""One outside agent's mailbox folder: token.txt, the inbox files, outbox.jsonl, their state files and bridge.log.

Plain blocking file work with no Discord in it; the adapter calls it off the event loop. The agent's own, less
trusted account can write to this folder, so links are refused and every read has a size limit.
"""

import base64
import hashlib
import json
import logging
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path
from typing import IO, Any, Callable, Iterator, Optional

from utils import atomic_json_write

logger = logging.getLogger(__name__)

MAX_CONTENT = 2000  # Discord's limit for one bot message
MAX_LINE_BYTES = 64 * 1024
MAX_OUTBOX_BYTES = 10 * 1024 * 1024
TAIL_BYTES = 256 * 1024
KEEP_IDS = 500
_TOKEN_SHAPE = re.compile(r"([\w-]{20,40})\.[\w-]{5,20}\.[\w-]{20,100}", re.ASCII)
_CHANNEL_ID = re.compile(r"[0-9]{17,20}")
_JUNCTION = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


@dataclass(frozen=True)
class OutboxItem:
    """One complete outbox line. ``problem`` is set when it can never be posted."""

    number: int  # 1-based line number
    channel_id: int = 0
    content: str = ""
    nonce: str = ""
    problem: str = ""


def _own_file(path: Path) -> Path:
    """*path*, unless it or its folder leads to a file somewhere else."""
    for part in (path.parent, path):
        try:
            info = os.lstat(part)
        except FileNotFoundError:
            continue
        linked = stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == _JUNCTION
        if linked or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1):
            raise OSError(f"{part.name} is a link")
    return path


@contextmanager
def _open_own(path: Path, mode: str) -> Iterator[IO[bytes]]:
    """Open *path* and check the opened file itself, in case it was swapped for a link after the first look."""
    with _own_file(path).open(mode) as fh:
        opened, named = os.fstat(fh.fileno()), os.lstat(_own_file(path))
        if opened.st_nlink > 1 or not os.path.samestat(opened, named):
            raise OSError(f"{path.name} is a link")
        yield fh


def _ids(values: Any) -> set[int]:
    return {v for v in values if type(v) is int and v > 0} if isinstance(values, list) else set()


class Inbox:
    """An append-only message file, and a state file that remembers what is in it if the agent empties it."""

    def __init__(self, folder: Path, name: str, log: Callable[[str], None], log_once: Callable[[str], None]):
        self.path, self.state = folder / f"{name}.jsonl", folder / f"{name}.state.json"
        self._log, self._log_once = log, log_once
        self._recent: list[int] = []

    def load_recent(self) -> None:
        """Learn which messages are already recorded, from memory, the state file and the end of the inbox."""
        known = set(self._recent)
        try:
            with _open_own(self.state, "rb") as fh:
                known |= _ids(json.loads(fh.read(MAX_LINE_BYTES))["recent"])
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, RecursionError):
            self._log(f"{self.state.name} is damaged; using the end of {self.path.name} instead")
        try:
            with _open_own(self.path, "rb") as fh:
                fh.seek(max(0, fh.seek(0, os.SEEK_END) - TAIL_BYTES))
                tail = fh.read(TAIL_BYTES).split(b"\n")
        except FileNotFoundError:
            tail = []
        for line in tail:
            try:
                known.add(int(json.loads(line)["id"]))
            except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
                continue
        self._recent = sorted(known)[-KEEP_IDS:]

    def newest(self) -> int:
        return max(self._recent, default=0)

    def start_from(self, message_id: int) -> None:
        """Mark where an empty inbox begins, so that a gap before its first message is caught up too."""
        self._remember(message_id)

    def record(self, entry: dict[str, Any]) -> bool:
        """Append one message; False when it is already there. Raises OSError when it could not be written."""
        message_id = int(entry["id"])
        if message_id in self._recent:
            return False
        # backslashreplace turns a lone surrogate into a valid JSON escape
        line = (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8", errors="backslashreplace")
        with _open_own(self.path, "ab") as fh:
            fh.write(line)
        self._remember(message_id)
        return True

    def _remember(self, message_id: int) -> None:
        self._recent = [*self._recent, message_id][-KEEP_IDS:]
        try:
            atomic_json_write(_own_file(self.state), {"recent": self._recent}, indent=None)
        except OSError as exc:  # the inbox itself still shows what is recorded
            self._log_once(f"cannot save {self.state.name} ({type(exc).__name__})")


class Mailbox:
    def __init__(self, name: str, folder: Path, bot_id: int, token_file: Optional[Path] = None):
        self.name = name
        self.folder = folder
        self.token_file = token_file or folder / "token.txt"
        self._token_start = base64.urlsafe_b64encode(str(bot_id).encode()).decode().rstrip("=")
        self._last_note = ""
        self.inbox = Inbox(folder, "inbox", self.log, self.log_once)
        self.dms = Inbox(folder, "inbox-dm", self.log, self.log_once)
        self._done: Optional[int] = None
        self._done_unsaved = False
        self._drained: Optional[tuple[int, int]] = None  # outbox size and mtime when nothing was left to send
        self._shrunk: Optional[tuple[int, int]] = None

    # -- log ------------------------------------------------------------------

    def log(self, message: str) -> None:
        logger.info("[discord_mailbox:%s] %s", self.name, message)
        stamp = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        try:
            with _open_own(self.folder / "bridge.log", "ab") as fh:
                fh.write(f"[{stamp}] {message}\n".encode("utf-8", errors="replace"))
        except OSError as exc:
            logger.warning("[discord_mailbox:%s] cannot write bridge.log: %s", self.name, exc)

    def log_once(self, message: str) -> None:
        """For states polled every few seconds: log a change, not every look."""
        if message != self._last_note:
            self._last_note = message
            self.log(message)

    # -- token ----------------------------------------------------------------

    def read_token(self) -> str:
        """This lead's bot token, or "" with the reason logged. A Discord token starts with its bot's id, so
        another bot's token or any other secret is recognised here and never sent anywhere."""
        try:
            with _open_own(self.token_file, "rb") as fh:
                raw = fh.read(4096).decode("utf-8-sig", errors="replace").strip()
        except OSError as exc:
            self.log_once(f"cannot read the token file ({type(exc).__name__}); waiting")
            return ""
        token = re.sub(r"^Bot\s+", "", raw, flags=re.IGNORECASE)
        if not token:
            self.log_once("the token file is empty; waiting for the token")
            return ""
        shape = _TOKEN_SHAPE.fullmatch(token)
        if not shape or shape[1] != self._token_start:
            self.log_once("the token file does not hold this bot's token; nothing was sent; waiting for a new one")
            return ""
        return token

    # -- outbox ---------------------------------------------------------------

    def next_outbox_item(self) -> Optional[OutboxItem]:
        """The first line not yet done. A line without its newline is still being written."""
        if self._done is None:
            self._done = self._load_done()
        if self._done_unsaved:
            self._save_done()
        path = _own_file(self.folder / "outbox.jsonl")
        try:
            info = path.stat()
            seen = (info.st_size, info.st_mtime_ns)
            if seen == self._drained:
                return None
            if info.st_size > MAX_OUTBOX_BYTES:
                self.log_once("outbox.jsonl is over 10 MB; nothing is posted until it is started over")
                return None
            with _open_own(path, "rb") as fh:
                lines = fh.read(MAX_OUTBOX_BYTES).split(b"\n")[:-1]
        except FileNotFoundError:
            return None
        if self._done > len(lines):
            # Started over, or caught halfway through a rewrite: only a file that stays short is a new one.
            if self._shrunk != seen:
                self._shrunk = seen
                return None
            self._done = 0
            self._save_done()
        self._shrunk = None
        for index in range(self._done, len(lines)):
            if lines[index].strip():
                return self._parse(index + 1, lines[index].strip())
        self._drained = seen
        return None

    def mark_done(self, item: OutboxItem) -> None:
        """Never raises for a file problem: a posted line must not be posted again in this run."""
        self._done = item.number
        self._save_done()

    def _save_done(self) -> None:
        try:
            atomic_json_write(_own_file(self.folder / "outbox.state.json"), {"sent": self._done}, indent=None)
            self._done_unsaved = False
        except OSError as exc:
            self._done_unsaved = True
            self.log_once(f"cannot save outbox.state.json ({type(exc).__name__}); will retry")

    def _load_done(self) -> int:
        try:
            with _open_own(self.folder / "outbox.state.json", "rb") as fh:
                sent = json.loads(fh.read(4096))["sent"]
        except FileNotFoundError:
            return 0
        except (ValueError, KeyError, TypeError, RecursionError):
            sent = None
        if type(sent) is not int or sent < 0:
            raise ValueError('outbox.state.json is damaged; write {"sent": <number of lines already posted>} in it')
        return sent

    @staticmethod
    def _parse(number: int, line: bytes) -> OutboxItem:
        if len(line) > MAX_LINE_BYTES:
            return OutboxItem(number, problem="the line is too long")
        try:
            data = json.loads(line.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            return OutboxItem(number, problem="not valid JSON")
        if not isinstance(data, dict):
            return OutboxItem(number, problem="not a JSON object")
        channel, content = data.get("channel_id"), data.get("content")
        if not isinstance(channel, str) or not _CHANNEL_ID.fullmatch(channel):
            return OutboxItem(number, problem="channel_id is missing or wrong (send it as a string)")
        if not isinstance(content, str) or not content.strip():
            return OutboxItem(number, problem="content is empty")
        if len(content) > MAX_CONTENT:
            return OutboxItem(number, problem=f"content is {len(content)} characters; Discord allows {MAX_CONTENT}")
        # Discord drops a quick repeat of the same nonce: covers a crash between posting and mark_done.
        nonce = hashlib.sha256(f"{number}:".encode() + line).hexdigest()[:24]
        return OutboxItem(number, int(channel), content, nonce)
