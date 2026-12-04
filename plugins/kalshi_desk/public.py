"""Public Kalshi read. GET only. No key. No portfolio write."""
from __future__ import annotations

import json
import ssl
from email.utils import parsedate_to_datetime
from http.client import HTTPConnection, HTTPException, HTTPSConnection, RemoteDisconnected
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from .errors import KalshiError, UpstreamAnswer

PUBLIC_BASE = "https://external-api.kalshi.com/trade-api/v2"
SPOT_URL = "https://api.coinbase.com/v2/prices/BTC-USD/spot"
SPOT_STREAM_URL = "wss://ws-feed.exchange.coinbase.com"
ALLOWED_METHODS = frozenset({"GET"})
SERIES = "KXBTC15M"
# Where the desk reads from, by setting. NULL is the real address; a test stand-in may only be on this machine.
REAL_ENDPOINTS = {"public_base": PUBLIC_BASE, "spot_rest": SPOT_URL, "spot_stream": SPOT_STREAM_URL}
ENDPOINT_SETTINGS = {"public_base": "public_base_url", "spot_rest": "spot_rest_url", "spot_stream": "spot_stream_url"}
_SECURE = {"public_base": "https", "spot_rest": "https", "spot_stream": "wss"}
_LOCAL = {"public_base": "http", "spot_rest": "http", "spot_stream": "ws"}
LOCAL_HOSTS = ("127.0.0.1", "localhost")


def endpoint_refusal(key, value):
    """None when ``value`` may be read from for ``key``; else the sentence that says why it is not used."""
    name = f"kalshi.{ENDPOINT_SETTINGS[key]}"
    if not isinstance(value, str) or not value.strip():
        return f"{name} is not an address; the desk reads from {REAL_ENDPOINTS[key]}."
    try:
        parts = urlsplit(value.strip())
        host = parts.hostname
    except ValueError:
        parts, host = None, None
    if parts is not None and host and parts.scheme == _SECURE[key]:
        return None
    if parts is not None and parts.scheme == _LOCAL[key] and host in LOCAL_HOSTS:
        return None
    return (f"{name} is {value.strip()[:80]!r}: only {_SECURE[key]}:// addresses, or {_LOCAL[key]}:// on 127.0.0.1 "
            f"or localhost, are read from; the desk reads from {REAL_ENDPOINTS[key]}.")


def endpoints_from(saved):
    """``(endpoints in use, refusal sentences)`` from the three saved values (each None when NULL)."""
    chosen, notes = {}, []
    for key, real in REAL_ENDPOINTS.items():
        value = saved.get(key)
        refusal = None if value is None else endpoint_refusal(key, value)
        if value is None or refusal:
            chosen[key] = real
            if refusal:
                notes.append(refusal)
        else:
            chosen[key] = value.strip().rstrip("/") if key == "public_base" else value.strip()
    chosen["test_data"] = any(chosen[key] != real for key, real in REAL_ENDPOINTS.items())
    return chosen, notes


class PublicClient:
    """Reads the public book. A non-GET call is a hard failure, not a skip.

    ``transport(url, timeout)`` returns the body; ``dated_transport(url, timeout)`` returns ``(body, Date
    header or None)`` for the reads that also need the server's clock."""

    def __init__(self, transport=None, base=PUBLIC_BASE, timeout=8, dated_transport=None, spot_url=SPOT_URL):
        self._transport = transport or urllib_get
        self._dated_transport = dated_transport or urllib_get_dated
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.spot_url = spot_url

    def _url(self, path, query):
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("/portfolio"):
            raise KalshiError(400, "public read refuses that path", field="path")
        url = self.base + path
        if query:
            # a list value is the key repeated (?tickers=A&tickers=B): Kalshi's multi-market reads take it that way
            url = url + "?" + urlencode(query, doseq=True)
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
        body = self._read(self.spot_url, timeout)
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


def open_connection(scheme, host, timeout):
    if scheme == "http":
        return HTTPConnection(host, timeout=timeout)
    return HTTPSConnection(host, timeout=timeout, context=ssl.create_default_context())


# A kept-open connection the server closed while idle fails on its next request before any answer; that read is
# tried once more on a new connection instead of being counted as Kalshi failing.
_IDLE_CLOSED = (RemoteDisconnected, ConnectionResetError, BrokenPipeError)


class KeepAliveGet:
    """A transport that keeps one HTTPS connection open per host, for a loop that reads every second: a new TLS
    handshake on every read is most of a slow read. One per loop, never shared between threads. A failed read drops
    its connection, so the next read opens a new one."""

    def __init__(self, connect=None):
        self._connect = connect or open_connection
        self._open = {}

    def __call__(self, url, timeout):
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http"):
            raise KalshiError(400, "the kept-open transport reads http(s) only", field="url")
        if parts.scheme == "http" and parts.hostname not in LOCAL_HOSTS:
            raise KalshiError(400, "the kept-open transport reads plain http on 127.0.0.1 or localhost only", field="url")
        host = (parts.scheme, parts.netloc)
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        reused = host in self._open
        try:
            return self._get(host, target, url, timeout)
        except _IDLE_CLOSED:
            if not reused:
                raise
            return self._get(host, target, url, timeout)

    def _get(self, host, target, url, timeout):
        conn = self._open.get(host)
        if conn is None:
            conn = self._open[host] = self._connect(host[0], host[1], timeout)
        else:
            conn.timeout = timeout
            if getattr(conn, "sock", None) is not None:
                conn.sock.settimeout(timeout)
        try:
            conn.request("GET", target, headers={"Accept": "application/json", "User-Agent": "kalshi-desk"})
            response = conn.getresponse()
            body = response.read()
        except BaseException:
            self.drop(host)
            raise
        if response.will_close:
            self.drop(host)
        if response.status >= 400:
            raise HTTPError(url, response.status, response.reason, response.headers, None)
        return body.decode("utf-8")

    def drop(self, host):
        conn = self._open.pop(host, None)
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
