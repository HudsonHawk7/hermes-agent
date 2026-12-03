"""Named failures for the Kalshi desk. A missing setting names itself."""
from __future__ import annotations


class KalshiError(Exception):
    def __init__(self, status, message, field=None):
        super().__init__(message)
        self.status = status
        self.field = field
