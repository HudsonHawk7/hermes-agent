"""Public Kalshi read. GET only. No key. No portfolio write."""
from __future__ import annotations

import json
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .errors import KalshiError, UpstreamAnswer

PUBLIC_BASE = "https://external-api.kalshi.com/trade-api/v2"
SPOT_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
ALLOWED_METHODS = frozenset({"GET"})
SERIES = "KXBTC15M"


class PublicClient:
    """Reads the public book. A non-GET call is a hard failure, not a skip.

    ``transport(url, timeout)`` returns the body; ``dated_transport(url, timeout)`` returns ``(body, Date
    header or None)`` for the reads that also need the server's clock."""

    def __init__(self, transport=None, base=PUBLIC_BASE, timeout=8, dated_transport=None):
        self._transport = transport or urllib_get
        self._dated_transport = dated_transport or urllib_get_dated
        self.base = base.rstrip("/")
        self.timeout = timeout

    def _url(self, path, query):
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("/portfolio"):
            raise KalshiError(400, "public read refuses that path", field="path")
        url = self.base + path
        if query:
            url = url + "?" + urlencode(query)
        return url

    def get_json(self, path, query=None, timeout=None):
        return self._read(self._url(path, query), timeout)

    def get_json_dated(self, path, query=None, timeout=None):
        """``(body, server_ms)``: the body and the response's ``Date`` header in UTC milliseconds (None when it
        is missing or not a date). ``Date`` has whole seconds, so the server's clock is somewhere in the
        1000 ms after it."""
        url = self._url(path, query)
        body, date = self._call(lambda: self._dated_transport(url, self.timeout if timeout is None else timeout))
        return _body(body), _date_ms(date)

    def spot(self, timeout=None):
        body = self._read(SPOT_URL, timeout)
        data = body.get("data") if isinstance(body, dict) else None
        amount = data.get("amount") if isinstance(data, dict) else None
        if not amount:
            raise KalshiError(502, "BTC spot came back without an amount", field="spot")
        return {"source": "Coinbase BTC-USD", "amount": str(amount)}

    def _read(self, url, timeout=None):
        return _body(self._call(lambda: self._transport(url, self.timeout if timeout is None else timeout)))

    @staticmethod
    def _call(read):
        try:
            return read()
        except KalshiError:
            raise
        except HTTPError as exc:
            raise UpstreamAnswer(exc.code, f"public read failed: {exc}", field="public") from None
        # a truncated body is an HTTPException, an undecodable one a ValueError: both are failed reads, not crashes
        except (URLError, TimeoutError, OSError, HTTPException, ValueError) as exc:
            raise KalshiError(502, f"public read failed: {exc}", field="public") from None


def _body(body):
    if isinstance(body, (bytes, str)):
        try:
            body = json.loads(body)
        except ValueError:
            raise KalshiError(502, "public read was not valid JSON", field="public") from None
    if not isinstance(body, dict):
        raise KalshiError(502, "public read was not an object", field="public")
    return body


def _date_ms(header):
    if not header:
        return None
    try:
        moment = parsedate_to_datetime(header)
    except (TypeError, ValueError, IndexError):
        return None
    if moment.tzinfo is None:
        return None
    return int(moment.timestamp()) * 1000


def urllib_get(url, timeout):
    request = Request(url, method="GET")
    if request.method not in ALLOWED_METHODS:
        raise KalshiError(400, "public client allows GET only", field="method")
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def urllib_get_dated(url, timeout):
    request = Request(url, method="GET")
    if request.method not in ALLOWED_METHODS:
        raise KalshiError(400, "public client allows GET only", field="method")
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8"), response.headers.get("Date")
