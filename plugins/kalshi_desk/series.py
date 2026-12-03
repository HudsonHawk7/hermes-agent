"""The series the desk lists: the setting kalshi.series, a list of {ticker, label}. NULL means the three below."""
from __future__ import annotations

from .errors import KalshiError
from .markets import clean_ticker
from .settings import SECTION, raw

SERIES = "series"
SERIES_SETTING = f"{SECTION}.{SERIES}"
DEFAULT_SERIES = (
    {"ticker": "KXBTC15M", "label": "BTC 15 min"},
    {"ticker": "KXBTCD", "label": "BTC hourly above/below"},
    {"ticker": "KXBTC", "label": "BTC hourly range"},
)
MAX_SERIES = 20
MAX_LABEL_CHARS = 60


def _entry(item):
    if not isinstance(item, dict):
        raise KalshiError(400, f"{SERIES_SETTING} has an entry that is not {{ticker, label}}: {str(item)[:80]!r}",
                          field=SERIES_SETTING)
    ticker = clean_ticker(item.get("ticker"), field=SERIES_SETTING)
    label = item.get("label")
    label = label.strip() if isinstance(label, str) else ""
    if not label or len(label) > MAX_LABEL_CHARS:
        raise KalshiError(400, f"{SERIES_SETTING} entry {ticker} needs a label of 1 to {MAX_LABEL_CHARS} characters",
                          field=SERIES_SETTING)
    return {"ticker": ticker, "label": label}


def configured(cfg):
    """``(series list, error sentence or None)``. A set value that is not a list of {ticker, label} is named, and
    the desk shows the default three meanwhile so the Markets tab still draws."""
    value = raw(cfg, SERIES)
    if value is None:
        return [dict(item) for item in DEFAULT_SERIES], None
    try:
        if not isinstance(value, list) or not value:
            raise KalshiError(400, f"{SERIES_SETTING} is set but is not a list of {{ticker, label}}", field=SERIES_SETTING)
        if len(value) > MAX_SERIES:
            raise KalshiError(400, f"{SERIES_SETTING} lists {len(value)} series; the desk takes at most {MAX_SERIES}",
                              field=SERIES_SETTING)
        entries = [_entry(item) for item in value]
    except KalshiError as exc:
        return [dict(item) for item in DEFAULT_SERIES], f"{exc}. Showing the default series."
    seen, unique = set(), []
    for entry in entries:
        if entry["ticker"] not in seen:
            seen.add(entry["ticker"])
            unique.append(entry)
    return unique, None
