"""One outside agent's mailbox folder: token.txt, inbox.jsonl, outbox.jsonl, outbox.state.json, bridge.log.

Plain blocking file work with no Discord in it; the adapter calls it off the event loop.
"""

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MAX_CONTENT = 2000  # Discord's limit for one bot message
_TOKEN_SHAPE = re.compile(r"[\w-]{20,}\.[\w-]{5,}\.[\w-]{20,}", re.ASCII)
_CHANNEL_ID = re.compile(r"[0-9]{17,20}")


@dataclass(frozen=True)
class OutboxItem:
    """One complete outbox line. ``problem`` is set when it can never be posted."""

    number: int  # 1-based line number
    channel_id: int = 0
    content: str = ""
    nonce: str = ""
    problem: str = ""


class Mailbox:
    def __init__(self, name: str, folder: Path, token_file: Optional[Path] = None):
        self.name = name
        self.folder = folder
        self.token_file = token_file or folder / "token.txt"
        self._last_note = ""
        self._drained: Optional[tuple[int, int]] = None  # outbox size and mtime when nothing was left to send

    def _file(self, name: str) -> Path:
        """The agent's own account can write here, so a link to somewhere else is refused, not followed."""
        path = self.folder / name
        if path.is_symlink() or self.folder.is_symlink() or self.folder.is_junction():
            raise OSError(f"{name} is a link")
        return path

    def log(self, message: str) -> None:
        logger.info("[discord_mailbox:%s] %s", self.name, message)
        stamp = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        try:
            with self._file("bridge.log").open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(f"[{stamp}] {message}\n")
        except OSError as exc:
            logger.warning("[discord_mailbox:%s] cannot write bridge.log: %s", self.name, exc)

    def log_once(self, message: str) -> None:
        """For states polled every few seconds: log a change, not every look."""
        if message != self._last_note:
            self._last_note = message
            self.log(message)

    def read_token(self) -> str:
        """The bot token, or "" with the reason logged. Text that is not a bot token is never returned,
        so a wrong file pasted here is not sent to Discord."""
        try:
            raw = self.token_file.read_text(encoding="utf-8-sig", errors="replace").strip()
        except OSError as exc:
            self.log_once(f"cannot read the token file ({type(exc).__name__}); waiting")
            return ""
        token = re.sub(r"^Bot\s+", "", raw, flags=re.IGNORECASE)
        if not token:
            self.log_once("the token file is empty; waiting for the token")
            return ""
        if not _TOKEN_SHAPE.fullmatch(token):
            self.log_once("the token file does not hold a Discord bot token; nothing was sent; waiting for a new one")
            return ""
        return token

    def append_inbox(self, entry: dict[str, Any]) -> None:
        with self._file("inbox.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def last_inbox_id(self) -> int:
        """The newest message id recorded so far, or 0: where to catch up from after a restart."""
        try:
            with self._file("inbox.jsonl").open("rb") as fh:
                fh.seek(max(0, fh.seek(0, 2) - 256 * 1024))
                tail = fh.read().split(b"\n")
        except FileNotFoundError:
            return 0
        newest = 0
        for line in tail:
            try:
                newest = max(newest, int(json.loads(line)["id"]))
            except (ValueError, KeyError, TypeError):
                continue
        return newest

    def next_outbox_item(self) -> Optional[OutboxItem]:
        """The first line not yet done. A line without its newline is still being written."""
        path = self._file("outbox.jsonl")
        try:
            stat = path.stat()
            if (stat.st_size, stat.st_mtime_ns) == self._drained:
                return None
            lines = path.read_bytes().split(b"\n")[:-1]
        except FileNotFoundError:
            return None
        done = self._done_count()
        if done > len(lines):  # the file was started over
            done = 0
        for index in range(done, len(lines)):
            if lines[index].strip():
                return self._parse(index + 1, lines[index].strip())
        self._drained = (stat.st_size, stat.st_mtime_ns)
        return None

    def mark_done(self, item: OutboxItem) -> None:
        self._file("outbox.state.json").write_text(json.dumps({"sent": item.number}), encoding="utf-8")

    def _done_count(self) -> int:
        try:
            sent = json.loads(self._file("outbox.state.json").read_text(encoding="utf-8"))["sent"]
        except FileNotFoundError:
            return 0
        if not isinstance(sent, int) or sent < 0:
            raise ValueError("outbox.state.json is damaged")
        return sent

    @staticmethod
    def _parse(number: int, line: bytes) -> OutboxItem:
        try:
            data = json.loads(line.decode("utf-8-sig"))
        except ValueError:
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
        # Discord drops a repeat of the same nonce, so a crash between posting and mark_done does not post twice.
        nonce = hashlib.sha256(f"{number}:".encode() + line).hexdigest()[:24]
        return OutboxItem(number, int(channel), content, nonce)
