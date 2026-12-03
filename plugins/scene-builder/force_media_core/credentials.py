"""Credentials come from the Force DB first; the profile .env is used only when the DB cannot answer, and the
result says why. A refusal from the DB (not granted, bad token) is an error, never a reason to fall back."""
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .jobs import no_proxy_opener

FORCE_DB_TIMEOUT_S = 3
CACHE_TTL_S = 60
TOKEN_NAME = "HOLOCRON_AGENT_TOKEN"
# Every secret this package reads; none of them may reach a provider program.
# FORCE_HIGGSFIELD_API_KEY is no longer a provider key here, but scrub it from child envs
# so a leftover host/profile value never rides into sogni-agent.
PACKAGE_SECRET_NAMES = (TOKEN_NAME, "SOGNI_API_KEY", "FORCE_HIGGSFIELD_API_KEY")
NO_BINDING = "no Force DB binding for this profile"
ROUTE_NOT_DEPLOYED = "Force DB route not deployed"
UNREACHABLE = "Force DB unreachable"


class CredentialError(RuntimeError):
    pass


class NotGranted(CredentialError):
    pass


class ForceAuthError(CredentialError):
    pass


@dataclass(frozen=True)
class Credential:
    key: str
    base_url: str
    source: str
    note: str


_cache = {}


def _local(local_env_name, read_local_secret, reason):
    key = (read_local_secret(local_env_name) or "").strip()
    if not key:
        raise CredentialError(f"{local_env_name} is not set in this profile's .env ({reason})")
    return Credential(key, "", "profile-env", reason)


def _binding(profile_home, read_local_secret):
    path = Path(profile_home) / "holocron.json"
    if not path.is_file():
        return None
    try:
        base_url = json.loads(path.read_text(encoding="utf-8"))["base_url"].rstrip("/")
    except (OSError, ValueError, KeyError, AttributeError):
        return None
    token = (read_local_secret(TOKEN_NAME) or "").strip()
    if not base_url.startswith(("http://", "https://")) or not token:
        return None
    return base_url, token


def _ask_force_db(provider, profile_home, base_url, token, local_env_name, read_local_secret):
    request = urllib.request.Request(base_url + "/integrations/" + provider + "/credential",
                                     headers={"Authorization": "Bearer " + token})
    try:
        with no_proxy_opener().open(request, timeout=FORCE_DB_TIMEOUT_S) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read())
        except (ValueError, TypeError, OSError):
            body = None
        if exc.code == 404 and isinstance(body, dict) and body.get("error") == "not_granted":
            raise NotGranted(f"{provider} is not granted to this agent in the Force DB") from None
        if exc.code in (401, 403):
            raise ForceAuthError(f"the Force DB refused this agent's token (profile {Path(profile_home).name})") from None
        if exc.code == 404:
            return _local(local_env_name, read_local_secret, ROUTE_NOT_DEPLOYED)
        reason = f"Force DB answered HTTP {exc.code}" if exc.code >= 500 else UNREACHABLE
        return _local(local_env_name, read_local_secret, reason)
    except (urllib.error.URLError, TimeoutError, OSError):
        return _local(local_env_name, read_local_secret, UNREACHABLE)
    try:
        payload = json.loads(raw)
    except ValueError:
        raise CredentialError("the Force DB credential answer was not JSON") from None
    fields = ("provider", "baseUrl", "key")
    if not isinstance(payload, dict) or not all(isinstance(payload.get(name), str) and payload[name] for name in fields):
        raise CredentialError("the Force DB credential answer was malformed")
    return Credential(payload["key"], payload["baseUrl"].rstrip("/"), "force-db", "")


def resolve(provider, profile_home, local_env_name, read_local_secret):
    cache_key = (provider, str(profile_home), local_env_name)
    cached = _cache.get(cache_key)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    binding = _binding(profile_home, read_local_secret)
    if binding is None:
        result = _local(local_env_name, read_local_secret, NO_BINDING)
    else:
        result = _ask_force_db(provider, profile_home, binding[0], binding[1], local_env_name, read_local_secret)
    if result.source == "force-db":
        _cache[cache_key] = (time.monotonic() + CACHE_TTL_S, result)
    return result


def has_binding(profile_home, read_local_secret):
    """Cheap and offline: the profile can ask the Force DB (used by tool-list availability checks)."""
    return _binding(profile_home, read_local_secret) is not None


def clear_cache():
    _cache.clear()
