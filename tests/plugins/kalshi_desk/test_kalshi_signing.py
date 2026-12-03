"""Kalshi request signing, per https://docs.kalshi.com/getting_started/api_keys.md (read 12/3):

- pre-sign text = timestamp in ms + HTTP method + path from ``/trade-api/v2``, query string stripped;
- Ed25519 keys sign that text directly (RFC 8032);
- RSA keys sign with RSA-PSS over SHA-256, MGF1(SHA-256), salt length = digest length;
- the signature header is the base64 of the raw signature.

Every key here is a throwaway generated in the test. Nothing is sent anywhere.
"""
from __future__ import annotations

import base64

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

from plugins.kalshi_desk import signing
from plugins.kalshi_desk.errors import KalshiError


def _ed25519_pem():
    key = ed25519.Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    return key, pem


def _rsa_pem(fmt=serialization.PrivateFormat.TraditionalOpenSSL):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, fmt, serialization.NoEncryption())
    return key, pem


def test_pre_sign_text_is_timestamp_method_and_path_without_query():
    text = signing.pre_sign_text(1715793600123, "get", "/trade-api/v2/portfolio/orders?limit=5&status=resting")
    assert text == "1715793600123GET/trade-api/v2/portfolio/orders"


def test_ed25519_signature_verifies_with_the_public_key():
    key, pem = _ed25519_pem()
    loaded = signing.load_private_key(pem)
    assert signing.key_type(loaded) == "ed25519"
    sig = signing.sign(loaded, "1715793600123GET/trade-api/v2/portfolio/balance")
    raw = base64.b64decode(sig, validate=True)
    assert len(raw) == 64
    key.public_key().verify(raw, b"1715793600123GET/trade-api/v2/portfolio/balance")


@pytest.mark.parametrize("fmt", [serialization.PrivateFormat.TraditionalOpenSSL, serialization.PrivateFormat.PKCS8])
def test_rsa_signature_is_pss_sha256_with_digest_length_salt(fmt):
    # Kalshi hands out PKCS#1 ("BEGIN RSA PRIVATE KEY"); openssl genpkey writes PKCS#8. Both must load.
    key, pem = _rsa_pem(fmt)
    loaded = signing.load_private_key(pem)
    assert signing.key_type(loaded) == "rsa"
    text = "1715793600123POST/trade-api/v2/portfolio/events/orders"
    raw = base64.b64decode(signing.sign(loaded, text), validate=True)
    key.public_key().verify(
        raw, text.encode("utf-8"),
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
        hashes.SHA256(),
    )
    with pytest.raises(InvalidSignature):  # a PSS salt of any other length must not be what we produce
        key.public_key().verify(
            raw, text.encode("utf-8"),
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=0),
            hashes.SHA256(),
        )


def test_signed_headers_carry_key_id_timestamp_and_signature():
    key, pem = _ed25519_pem()
    headers = signing.signed_headers("key-id-123", signing.load_private_key(pem), 1715793600123, "GET",
                                     "/trade-api/v2/portfolio/fills?limit=100")
    assert set(headers) == {"KALSHI-ACCESS-KEY", "KALSHI-ACCESS-TIMESTAMP", "KALSHI-ACCESS-SIGNATURE"}
    assert headers["KALSHI-ACCESS-KEY"] == "key-id-123"
    assert headers["KALSHI-ACCESS-TIMESTAMP"] == "1715793600123"
    key.public_key().verify(base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"]),
                            b"1715793600123GET/trade-api/v2/portfolio/fills")


def test_an_encrypted_key_is_refused_without_echoing_it():
    key = ed25519.Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.BestAvailableEncryption(b"pw-not-real"))
    with pytest.raises(KalshiError) as exc:
        signing.load_private_key(pem)
    assert "ENCRYPTED" not in str(exc.value) and pem.decode()[40:80] not in str(exc.value)


def test_a_key_type_kalshi_does_not_take_is_refused():
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    with pytest.raises(KalshiError) as exc:
        signing.load_private_key(pem)
    assert "Ed25519 or RSA" in str(exc.value)


def test_a_small_rsa_key_is_refused():
    key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                            serialization.NoEncryption())
    with pytest.raises(KalshiError):
        signing.load_private_key(pem)


@pytest.mark.parametrize("junk", [b"", b"not a key", b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"])
def test_text_that_is_not_a_key_is_refused_without_echoing_it(junk):
    with pytest.raises(KalshiError) as exc:
        signing.load_private_key(junk)
    if junk:
        assert junk.decode() not in str(exc.value)
