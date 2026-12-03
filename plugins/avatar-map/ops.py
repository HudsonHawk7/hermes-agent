"""The op-id handshake's store. Her tool runs in the gateway process; the renderer answers through the plugin's
dashboard router, which Hermes serves from its plugin host process. They meet in one small SQLite file under the
profile home: the tool opens an op, polls for its answer until the deadline, and the router writes the answer by
op id. An op whose deadline passed refuses a late answer, so the tool's "not open" and the player's "played" can
never both be true. The same file keeps the player's last reported state and the routes she planned; rows older
than a day are pruned about once an hour by whichever side writes next. Nothing in it is private: clip ids, pose
ids, set ids and the player's report, never words or pictures."""
import json
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .force_media_core.jobs import poll

RETENTION_S = 24 * 3600
PRUNE_EVERY_S = 3600
OPEN_ATTEMPTS = 5
OPEN_BACKOFF_S = 0.05
_TABLES = (
    "CREATE TABLE IF NOT EXISTS ops (op_id TEXT PRIMARY KEY, opened_at REAL NOT NULL, expires_at REAL, "
    "answer TEXT, answered_at REAL);"
    "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, payload TEXT NOT NULL, at REAL NOT NULL);"
    "CREATE TABLE IF NOT EXISTS plans (route_id TEXT PRIMARY KEY, record TEXT NOT NULL, at REAL NOT NULL);"
)
# Columns added after a table first shipped; each is added when absent, so an older file keeps working.
_LATER_COLUMNS = (("ops", "expires_at", "REAL"),)


LOCK_CODES = (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def is_lock(exc):
    """Decided by sqlite's own error code, never by the words (a path can say "busy")."""
    return getattr(exc, "sqlite_errorcode", None) in LOCK_CODES


class OpStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._open()
        self._prune_if_due()

    def _open(self):
        """The WAL pragma and the schema step, retried briefly: two processes opening a fresh file at the same
        moment lock each other out for a few milliseconds, and the second must not fail its import for that."""
        for attempt in range(1, OPEN_ATTEMPTS + 1):
            try:
                with self._connect() as db:
                    db.executescript(_TABLES)
                    for table, column, kind in _LATER_COLUMNS:
                        present = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                        if column not in present:
                            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                    db.commit()
                return
            except sqlite3.OperationalError as exc:
                if not is_lock(exc) or attempt == OPEN_ATTEMPTS:
                    raise sqlite3.OperationalError(
                        f"could not open {self.path} after {attempt} attempt{'s' if attempt > 1 else ''}: {exc}"
                    ) from None
                time.sleep(OPEN_BACKOFF_S * attempt)

    def _connect(self):
        db = sqlite3.connect(str(self.path), timeout=5)
        db.execute("PRAGMA journal_mode=WAL")
        return closing(db)

    def _prune_if_due(self):
        """Rows older than RETENTION_S go, at most once per PRUNE_EVERY_S, the last prune time kept in the file
        so a store that stays open for days (the gateway's) keeps pruning and two sides never race to do it."""
        now = time.time()
        with self._connect() as db:
            row = db.execute("SELECT at FROM state WHERE key = 'pruned_at'").fetchone()
            if row is not None and now - row[0] < PRUNE_EVERY_S:
                return
            cutoff = now - RETENTION_S
            db.execute("DELETE FROM ops WHERE opened_at < ?", (cutoff,))
            db.execute("DELETE FROM plans WHERE at < ?", (cutoff,))
            db.execute("INSERT OR REPLACE INTO state (key, payload, at) VALUES ('pruned_at', ?, ?)",
                       (json.dumps(now), now))
            db.commit()

    def new_op(self, expires_at=None):
        """A fresh op id; ``expires_at`` (epoch seconds) is when an answer stops being accepted."""
        self._prune_if_due()
        op_id = secrets.token_hex(6)
        with self._connect() as db:
            db.execute("INSERT INTO ops (op_id, opened_at, expires_at) VALUES (?, ?, ?)",
                       (op_id, time.time(), expires_at))
            db.commit()
        return op_id

    def ack(self, op_id, payload):
        """Stores the renderer's answer for an op this store opened and still waits on; False for an op nobody
        is waiting on, one already answered, or one whose deadline passed."""
        with self._connect() as db:
            changed = db.execute(
                "UPDATE ops SET answer = ?, answered_at = ? WHERE op_id = ? AND answer IS NULL "
                "AND (expires_at IS NULL OR expires_at > ?)",
                (json.dumps(payload), time.time(), op_id, time.time())).rowcount
            db.commit()
        return changed == 1

    def _answer(self, op_id):
        with self._connect() as db:
            row = db.execute("SELECT answer FROM ops WHERE op_id = ?", (op_id,)).fetchone()
        return None if row is None or row[0] is None else json.loads(row[0])

    def wait(self, op_id, budget_s, interval_s=0.05):
        """The answer, or None when none landed within ``budget_s``; from then on the op refuses an answer."""
        answer = poll(lambda: self._answer(op_id), budget_s, interval_s)
        if answer is None:
            with self._connect() as db:
                db.execute("UPDATE ops SET expires_at = ? WHERE op_id = ? AND answer IS NULL", (time.time(), op_id))
                db.commit()
        return answer

    def set_state(self, payload, at=None):
        """The player's report, stamped with the time it was RECEIVED (``at``), so a renderer that died ages
        out of "open" without any clock of its own being trusted."""
        stamped = dict(payload, at=time.time() if at is None else at)
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO state (key, payload, at) VALUES ('player', ?, ?)",
                       (json.dumps(stamped), stamped["at"]))
            db.commit()

    def get_payload(self, key):
        """One named row from the state table, or None. The picked look lives here, never in the player report."""
        if not isinstance(key, str) or not key:
            return None
        with self._connect() as db:
            row = db.execute("SELECT payload FROM state WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def set_payload(self, key, payload):
        """The only writer for a named row. The look picker is the one that stores a look."""
        if not isinstance(key, str) or not key:
            raise ValueError("state key is required")
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO state (key, payload, at) VALUES (?, ?, ?)",
                       (key, json.dumps(payload), time.time()))
            db.commit()

    def state(self):
        with self._connect() as db:
            row = db.execute("SELECT payload FROM state WHERE key = 'player'").fetchone()
        return None if row is None else json.loads(row[0])

    def save_plan(self, route_id, record):
        """Keeps a planned route under a NEW id; a taken id raises ``sqlite3.IntegrityError`` so the caller draws
        another instead of overwriting someone's plan."""
        self._prune_if_due()
        with self._connect() as db:
            db.execute("INSERT INTO plans (route_id, record, at) VALUES (?, ?, ?)",
                       (route_id, json.dumps(record), time.time()))
            db.commit()

    def plan(self, route_id):
        with self._connect() as db:
            row = db.execute("SELECT record FROM plans WHERE route_id = ?", (route_id,)).fetchone()
        return None if row is None else json.loads(row[0])
