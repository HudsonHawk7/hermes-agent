"""Kalshi request signing, per https://docs.kalshi.com/getting_started/api_keys.md.

Pre-sign text: timestamp (ms) + HTTP method + the path from ``/trade-api/v2``, query string stripped.
Ed25519 keys sign that text directly; RSA keys sign it with RSA-PSS over SHA-256, MGF1(SHA-256), salt length
equal to the digest length. The PEM header does not say which kind a key is, so the parsed key decides.

No message raised here quotes the key text: a refusal names what is wrong, never what was given.
"""
from __future__ import annotations

import base64

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from .errors import KalshiError

MIN_RSA_BITS = 2048
HEADER_KEY = "KALSHI-ACCESS-KEY"
HEADER_TIMESTAMP = "KALSHI-ACCESS-TIMESTAMP"
HEADER_SIGNATURE = "KALSHI-ACCESS-SIGNATURE"


def load_private_key(pem):
    """An Ed25519 or RSA (2048+) private key from unencrypted PEM text, else a named refusal."""
    data = pem.encode("utf-8") if isinstance(pem, str) else bytes(pem or b"")
    if not data.strip():
        raise KalshiError(400, "the private key is empty", field="private_key")
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except TypeError:
        raise KalshiError(400, "the private key is password-protected; the desk uses only an unencrypted key it "
                               "made itself", field="private_key") from None
    except Exception:  # ValueError / UnsupportedAlgorithm; their message can quote the input, so never pass it on
        raise KalshiError(400, "the private key is not a PEM private key", field="private_key") from None
    if isinstance(key, ed25519.Ed25519PrivateKey):
        return key
    if isinstance(key, rsa.RSAPrivateKey):
        if key.key_size < MIN_RSA_BITS:
            raise KalshiError(400, f"the RSA key is {key.key_size} bits; Kalshi keys are {MIN_RSA_BITS}",
                              field="private_key")
        return key
    raise KalshiError(400, "Kalshi keys are Ed25519 or RSA; this key is neither", field="private_key")


def key_type(key):
    if isinstance(key, ed25519.Ed25519PrivateKey):
        return "ed25519"
    if isinstance(key, rsa.RSAPrivateKey):
        return "rsa"
    raise KalshiError(400, "Kalshi keys are Ed25519 or RSA; this key is neither", field="private_key")


def pre_sign_text(timestamp_ms, method, path):
    return f"{int(timestamp_ms)}{str(method).upper()}{str(path).split('?', 1)[0]}"


def sign(key, text):
    message = text.encode("utf-8")
    if isinstance(key, ed25519.Ed25519PrivateKey):
        raw = key.sign(message)
    elif isinstance(key, rsa.RSAPrivateKey):
        raw = key.sign(
            message,
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
            hashes.SHA256(),
        )
    else:
        raise KalshiError(400, "Kalshi keys are Ed25519 or RSA; this key is neither", field="private_key")
    return base64.b64encode(raw).decode("ascii")


def signed_headers(api_key_id, key, timestamp_ms, method, path):
    return {
        HEADER_KEY: api_key_id,
        HEADER_TIMESTAMP: str(int(timestamp_ms)),
        HEADER_SIGNATURE: sign(key, pre_sign_text(timestamp_ms, method, path)),
    }
