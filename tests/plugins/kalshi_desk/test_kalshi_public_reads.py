"""Where the desk reads from and how: ``public.KeepAliveGet`` (one kept-open connection per loop) and the read
addresses as settings (``public.endpoints_from``). Connections are stand-ins that record what was asked; nothing here
opens a socket."""
from __future__ import annotations

from http.client import RemoteDisconnected
from urllib.error import HTTPError

import pytest

from plugins.kalshi_desk import public
from plugins.kalshi_desk.errors import KalshiError, UpstreamAnswer

KALSHI = "https://external-api.kalshi.com/trade-api/v2"


class Answer:
    def __init__(self, status=200, body=b'{"ok": true}', will_close=False):
        self.status, self.reason, self.headers, self.will_close, self._body = status, "Reason", {}, will_close, body

    def read(self):
        return self._body


class Conn:
    """One fake kept-open connection: answers (or raises) from its script, in order, and records each request."""

    def __init__(self, made, scheme, host, timeout, script):
        self.scheme, self.host, self.timeout, self.script = scheme, host, timeout, script
        self.requests, self.closed, self.sock = [], False, None
        made.append(self)

    def request(self, method, target, headers=None):
        self.requests.append((method, target, headers))

    def getresponse(self):
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def close(self):
        self.closed = True


class Connect:
    def __init__(self, *scripts):
        self.scripts, self.made = list(scripts), []

    def __call__(self, scheme, host, timeout):
        return Conn(self.made, scheme, host, timeout, self.scripts.pop(0))


def test_one_connection_is_kept_open_per_host_and_reused_for_every_read():
    connect = Connect([Answer(body=b'{"n": 1}'), Answer(body=b'{"n": 2}')], [Answer()])
    get = public.KeepAliveGet(connect)
    assert get(f"{KALSHI}/markets?tickers=A", 2.5) == '{"n": 1}'
    assert get(f"{KALSHI}/markets/A/orderbook?depth=15", 2.5) == '{"n": 2}'
    get("https://api.coinbase.com/v2/prices/BTC-USD/spot", 2.5)
    first, coinbase = connect.made
    assert (first.scheme, first.host, first.timeout) == ("https", "external-api.kalshi.com", 2.5)
    assert [target for _method, target, _headers in first.requests] == [
        "/trade-api/v2/markets?tickers=A", "/trade-api/v2/markets/A/orderbook?depth=15"]
    assert {method for method, _target, _headers in first.requests} == {"GET"}
    assert first.requests[0][2] == {"Accept": "application/json", "User-Agent": "kalshi-desk"}
    assert coinbase.host == "api.coinbase.com"
    assert first.closed is False


def test_a_failed_read_drops_its_connection_and_the_next_read_opens_a_new_one():
    connect = Connect([Answer(), TimeoutError("timed out")], [Answer(body=b'{"again": 1}')])
    get = public.KeepAliveGet(connect)
    get(f"{KALSHI}/markets", 2.5)
    with pytest.raises(TimeoutError):
        get(f"{KALSHI}/markets", 2.5)
    assert connect.made[0].closed is True
    assert get(f"{KALSHI}/markets", 2.5) == '{"again": 1}'
    assert len(connect.made) == 2


def test_a_kept_connection_the_server_closed_while_idle_is_tried_once_more_on_a_new_one():
    connect = Connect([Answer(), RemoteDisconnected("closed")], [Answer(body=b'{"fresh": 1}')])
    get = public.KeepAliveGet(connect)
    get(f"{KALSHI}/markets", 2.5)
    assert get(f"{KALSHI}/markets", 2.5) == '{"fresh": 1}'
    assert len(connect.made) == 2


def test_a_first_connection_that_is_refused_is_not_retried():
    connect = Connect([RemoteDisconnected("closed")])
    with pytest.raises(RemoteDisconnected):
        public.KeepAliveGet(connect)(f"{KALSHI}/markets", 2.5)
    assert len(connect.made) == 1


def test_an_answer_that_closes_the_connection_drops_it_and_an_error_status_is_an_http_error():
    connect = Connect([Answer(will_close=True)], [Answer(status=429)])
    get = public.KeepAliveGet(connect)
    get(f"{KALSHI}/markets", 2.5)
    assert connect.made[0].closed is True
    with pytest.raises(HTTPError) as answered:
        get(f"{KALSHI}/markets", 2.5)
    assert answered.value.code == 429
    client = public.PublicClient(transport=public.KeepAliveGet(Connect([Answer(status=429)])))
    with pytest.raises(UpstreamAnswer) as named:
        client.get_json("/markets")
    assert named.value.answered == 429


def test_the_kept_open_transport_reads_http_and_https_only():
    with pytest.raises(KalshiError):
        public.KeepAliveGet(Connect())("file:///etc/passwd", 2.5)


def test_the_kept_open_transport_reads_plain_http_from_loopback_only():
    for url in ("http://127.0.0.1:8765/trade-api/v2/markets", "http://localhost:8765/trade-api/v2/markets"):
        connect = Connect([Answer(body=b'{"markets": []}')])
        assert public.KeepAliveGet(connect)(url, 2.5) == '{"markets": []}'
        made = connect.made[0]
        assert (made.scheme, made.host) == ("http", url.split("/")[2])
        assert made.requests[0][1] == "/trade-api/v2/markets"
    refuse = Connect()
    with pytest.raises(KalshiError) as refused:
        public.KeepAliveGet(refuse)("http://192.168.1.5:8765/trade-api/v2/markets", 2.5)
    assert "127.0.0.1 or localhost" in str(refused.value)
    assert refuse.made == []


def test_a_local_http_stand_in_gets_a_plain_http_connection():
    assert type(public.open_connection("http", "127.0.0.1:8765", 2.5)).__name__ == "HTTPConnection"
    assert type(public.open_connection("https", "external-api.kalshi.com", 2.5)).__name__ == "HTTPSConnection"


# ---- read addresses as settings -----------------------------------------------------------------------------------

def test_null_addresses_are_the_real_ones_and_not_test_data():
    chosen, notes = public.endpoints_from({"public_base": None, "spot_rest": None, "spot_stream": None})
    assert chosen == {"public_base": KALSHI, "spot_rest": "https://api.coinbase.com/v2/prices/BTC-USD/spot",
                      "spot_stream": "wss://ws-feed.exchange.coinbase.com", "test_data": False}
    assert notes == []


@pytest.mark.parametrize(("key", "value"), [
    ("public_base", "https://demo-api.kalshi.co/trade-api/v2"),
    ("public_base", "http://127.0.0.1:8765/trade-api/v2"),
    ("public_base", "http://localhost:8765/trade-api/v2"),
    ("spot_rest", "https://example.test/spot"),
    ("spot_rest", "http://127.0.0.1:9/spot"),
    ("spot_stream", "wss://example.test/feed"),
    ("spot_stream", "ws://localhost:9/feed"),
])
def test_https_and_wss_addresses_and_plain_ones_on_this_machine_are_read_from(key, value):
    chosen, notes = public.endpoints_from({key: value})
    assert (chosen[key], chosen["test_data"], notes) == (value, True, [])


@pytest.mark.parametrize(("key", "value", "allowed"), [
    ("public_base", "http://192.168.1.5:8765/trade-api/v2", "https:// addresses, or http://"),
    ("public_base", "ftp://127.0.0.1/x", "https:// addresses, or http://"),
    ("spot_rest", "http://example.com/spot", "https:// addresses, or http://"),
    ("spot_stream", "ws://10.0.0.2/feed", "wss:// addresses, or ws://"),
    ("spot_stream", "https://127.0.0.1/feed", "wss:// addresses, or ws://"),
    ("public_base", "not a url", "https:// addresses, or http://"),
    ("public_base", 42, None),
])
def test_any_other_address_is_refused_in_a_sentence_and_the_real_one_is_used(key, value, allowed):
    chosen, notes = public.endpoints_from({key: value})
    assert chosen[key] == public.REAL_ENDPOINTS[key]
    assert chosen["test_data"] is False
    assert len(notes) == 1 and notes[0].startswith(f"kalshi.{public.ENDPOINT_SETTINGS[key]} is ")
    assert notes[0].endswith(f"the desk reads from {public.REAL_ENDPOINTS[key]}.")
    if allowed:
        assert allowed in notes[0]


def test_the_client_reads_spot_from_its_own_address():
    seen = []
    client = public.PublicClient(transport=lambda url, timeout: seen.append(url) or '{"data": {"amount": "5"}}',
                                 base="http://127.0.0.1:8765/trade-api/v2/", spot_url="http://127.0.0.1:8765/spot")
    assert client.spot()["amount"] == "5"
    client.get_json("/markets")
    assert seen == ["http://127.0.0.1:8765/spot", "http://127.0.0.1:8765/trade-api/v2/markets"]
