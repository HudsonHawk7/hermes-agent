"""Prepared confirms: the exact terms of each order the desk showed a person, by its server-minted client order id.

``Connector.prepare_order`` adds one; ``Connector.send_prepared`` reads it back and sends those terms, never the
caller's. Read and written only under the journal lock. An entry stays until it expires, so a second click on a
sent confirm reaches the journal's used-id refusal (409) instead of looking unknown. It holds no key material.
"""
from __future__ import annotations

import json
from datetime import datetime

FILENAME = "confirms.json"


class Confirms:
    def __init__(self, directory):
        self._dir = directory
        self._path = directory / FILENAME

    def _load(self):
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return {}  # a damaged file loses only open confirms: each is prepared again, the journal still guards
        return data if isinstance(data, dict) else {}

    def get(self, client_order_id):
        record = self._load().get(client_order_id)
        return record if isinstance(record, dict) else None

    def add(self, client_order_id, record, now):
        """Store one confirm, dropping every expired one."""
        from hermes_dir_acl import make_user_dir
        from utils import atomic_write_bytes
        kept = {cid: entry for cid, entry in self._load().items()
                if isinstance(entry, dict) and _still_open(entry, now)}
        kept[client_order_id] = record
        make_user_dir(self._dir, mode=0o700, parents=True, exist_ok=True)
        atomic_write_bytes(self._path, json.dumps(kept, indent=2, sort_keys=True).encode("utf-8"), mode=0o600,
                           fsync_dir=True)


def _still_open(entry, now):
    try:
        return datetime.fromisoformat(str(entry.get("expires_at"))) >= now
    except ValueError:
        return False
