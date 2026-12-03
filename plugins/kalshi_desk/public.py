"""Public Kalshi read. GET only. No key. No portfolio write."""
from __future__ import annotations

import json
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
    """Reads the public book. A non-GET call is a hard failure, not a skip."""

    def __init__(self, transport=None, base=PUBLIC_BASE, timeout=8):
        self._transport = transport or urllib_get
        self.base = base.rstrip("/")
        self.timeout = timeout

    def get_json(self, path, query=None, timeout=None):
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("/portfolio"):
            raise KalshiError(400, "public read refuses that path", field="path")
        url = self.base + path
        if query:
            url = url + "?" + urlencode(query)
        return self._read(url, timeout)

    def spot(self, timeout=None):
        body = self._read(SPOT_URL, timeout)
        data = body.get("data") if isinstance(body, dict) else None
        amount = data.get("amount") if isinstance(data, dict) else None
        if not amount:
            raise KalshiError(502, "BTC spot came back without an amount", field="spot")
        return {"source": "Coinbase BTC-USD", "amount": str(amount)}

    def _read(self, url, timeout=None):
        try:
            body = self._transport(url, self.timeout if timeout is None else timeout)
        except KalshiError:
            raise
        except HTTPError as exc:
            raise UpstreamAnswer(exc.code, f"public read failed: {exc}", field="public") from None
        # a truncated body is an HTTPException, an undecodable one a ValueError: both are failed reads, not crashes
        except (URLError, TimeoutError, OSError, HTTPException, ValueError) as exc:
            raise KalshiError(502, f"public read failed: {exc}", field="public") from None
        if isinstance(body, (bytes, str)):
            try:
                body = json.loads(body)
            except ValueError:
                raise KalshiError(502, "public read was not valid JSON", field="public") from None
        if not isinstance(body, dict):
            raise KalshiError(502, "public read was not an object", field="public")
        return body


def urllib_get(url, timeout):
    request = Request(url, method="GET")
    if request.method not in ALLOWED_METHODS:
        raise KalshiError(400, "public client allows GET only", field="method")
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")
