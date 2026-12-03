"""Named failures for the Kalshi desk. A missing setting names itself."""
from __future__ import annotations


class KalshiError(Exception):
    def __init__(self, status, message, field=None):
        super().__init__(message)
        self.status = status
        self.field = field


class UpstreamAnswer(KalshiError):
    """A public read the upstream answered with an HTTP error status (``answered``), told apart from a dropped
    connection so a 429 can slow a loop and a 404 can stop a retry. The desk still answers 502 for it."""

    def __init__(self, answered, message, field=None):
        super().__init__(502, message, field=field)
        self.answered = answered
