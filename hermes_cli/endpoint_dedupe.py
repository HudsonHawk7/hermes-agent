"""One provider per endpoint: a duplicate (same URL, same credentials) folds into the named one.

``ollama launch hermes`` writes ``providers.ollama-launch`` -- and ``ollama-launch-claude`` for its
desktop variant -- on top of the endpoint the user already named (``providers.ollama``), so
Settings > Endpoints shows the same server twice and two rows claim to be "Active".

The rule here is deliberately narrow: two provider entries are the same endpoint only when the
normalized base URL AND the credentials match. A different URL, key, key reference, key command or
hand-written header block is a different endpoint and is never merged.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

#: Keys a provider entry may spell its address with (``base_url`` is the documented one; ``url``
#: and ``api`` are the spellings older hand-written entries and ``custom_providers`` rows use).
_URL_KEYS = ("base_url", "url", "api")

#: Keys ``ollama launch hermes`` adds: ``ollama-launch`` and ``ollama-launch-claude``.
_LAUNCHER_MARKER = "-launch"


def entry_endpoint_url(entry: Mapping[str, Any]) -> str:
    """The entry's address, before normalization; ``""`` when it has none."""
    for key in _URL_KEYS:
        value = str(entry.get(key) or "").strip()
        if value:
            return value
    return ""


def normalized_endpoint_url(value: Any) -> str:
    """Comparable spelling of an endpoint URL.

    Scheme and host are lowercased and a trailing slash is dropped. The path is kept: chat POSTs
    ``{base_url}/chat/completions``, so ``/v1`` and the bare root are different addresses, not a
    duplicate pair.
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))
    return raw.rstrip("/").lower()


def endpoint_credential_identity(entry: Mapping[str, Any]) -> tuple:
    """What decides which account a request authenticates as.

    Every credential-carrying field of a provider entry is compared verbatim: an equal identity
    means the same account, and any difference means two endpoints that must stay apart. A key in
    ``api_key`` and the same key behind ``key_env`` do not compare equal -- the shapes differ, and
    guessing would merge two accounts.
    """
    headers = entry.get("extra_headers")
    headers_identity = (
        tuple(sorted((str(name), str(value)) for name, value in headers.items()))
        if isinstance(headers, Mapping)
        else ()
    )
    return (
        str(entry.get("api_key") or "").strip(),
        str(entry.get("key_env") or "").strip(),
        str(entry.get("key_cmd") or "").strip(),
        headers_identity,
    )


def endpoint_identity(entry: Mapping[str, Any]) -> Optional[tuple[str, tuple]]:
    """``(normalized url, credential identity)``, or ``None`` for an entry with no address."""
    url = normalized_endpoint_url(entry_endpoint_url(entry))
    return (url, endpoint_credential_identity(entry)) if url else None


def is_launcher_key(provider_key: str) -> bool:
    """True for a key Ollama's own launcher writes (``ollama-launch``, ``ollama-launch-claude``)."""
    lowered = str(provider_key).lower()
    return lowered.endswith(_LAUNCHER_MARKER) or f"{_LAUNCHER_MARKER}-" in lowered


def duplicate_endpoint_groups(providers: Mapping[str, Any]) -> list[list[str]]:
    """Provider keys that share one endpoint, as ``(url, credentials)`` groups of two or more."""
    groups: dict[tuple[str, tuple], list[str]] = {}
    for provider_key, entry in providers.items():
        if not isinstance(entry, dict):
            continue
        identity = endpoint_identity(entry)
        if identity is None:
            continue
        groups.setdefault(identity, []).append(str(provider_key))
    return [keys for keys in groups.values() if len(keys) > 1]


def endpoint_survivor(keys: Iterable[str]) -> str:
    """The user's own key wins over the launcher's: first non-launcher key, else the first."""
    ordered = list(keys)
    for key in ordered:
        if not is_launcher_key(key):
            return key
    return ordered[0]


def planned_folds(providers: Mapping[str, Any]) -> list[tuple[str, str]]:
    """``(donor, survivor)`` pairs a fold of *providers* applies, in fold order.

    The callers that own a cron store need the mapping too: the per-job provider pin lives in
    ``<home>/cron/jobs.json``, not in the config document this fold rewrites.
    """
    pairs: list[tuple[str, str]] = []
    for keys in duplicate_endpoint_groups(providers):
        survivor = endpoint_survivor(keys)
        pairs.extend((key, survivor) for key in keys if key != survivor)
    return pairs


def _route_names(provider_key: str, entry: Mapping[str, Any]) -> set[str]:
    """The spellings ``model.provider`` may use for this entry (bare key, lowercased name)."""
    names = {provider_key.strip().lower()}
    name = str(entry.get("name") or "").strip().lower()
    if name:
        names.add(name)
    return names


def _retarget_route_provider(cfg: dict[str, Any], donor_key: str, donor_entry: Mapping[str, Any],
                             survivor_key: str) -> None:
    """Point every route that names the donor at the surviving key.

    The main route, the fallback/auxiliary/moa routes and the subagent routes (top-level
    ``delegation.*``) all pin a provider by key, so a fold that skips any of them leaves it naming
    a provider that no longer exists.
    """
    donor_names = _route_names(donor_key, donor_entry)
    survivor_names = _route_names(survivor_key, {})

    def rewrite(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        raw = value.strip()
        prefix = "custom:" if raw.lower().startswith("custom:") else ""
        bare = raw.lower().removeprefix("custom:")
        if bare in donor_names:
            return prefix + survivor_key if prefix else survivor_key
        return value

    model_cfg = cfg.get("model")
    if isinstance(model_cfg, dict) and "provider" in model_cfg:
        model_cfg["provider"] = rewrite(model_cfg["provider"])

    for block in (cfg.get("fallback_providers") or []):
        if isinstance(block, dict):
            if "provider" in block:
                block["provider"] = rewrite(block["provider"])
            model = str(block.get("model") or "").strip().lower()
            if model and model in survivor_names and not block.get("provider"):
                block["provider"] = survivor_key

    auxiliary = cfg.get("auxiliary")
    if isinstance(auxiliary, dict):
        for block in auxiliary.values():
            if isinstance(block, dict) and "provider" in block:
                block["provider"] = rewrite(block["provider"])

    moa = cfg.get("moa")
    presets = moa.get("presets") if isinstance(moa, dict) else None
    if isinstance(presets, dict):
        for preset in presets.values():
            if not isinstance(preset, dict):
                continue
            for slot in preset.get("reference_models") or []:
                if isinstance(slot, dict) and "provider" in slot:
                    slot["provider"] = rewrite(slot["provider"])
            aggregator = preset.get("aggregator")
            if isinstance(aggregator, dict) and "provider" in aggregator:
                aggregator["provider"] = rewrite(aggregator["provider"])

    delegation = cfg.get("delegation")
    if isinstance(delegation, dict):
        if "provider" in delegation:
            delegation["provider"] = rewrite(delegation["provider"])
        for route in (delegation.get("fallback_providers") or []):
            if isinstance(route, dict) and "provider" in route:
                route["provider"] = rewrite(route["provider"])
        backends = delegation.get("backends")
        model_map = backends.get("model_map") if isinstance(backends, dict) else None
        options = model_map.get("options") if isinstance(model_map, dict) else None
        for option in (options or []):
            if isinstance(option, dict) and "provider" in option:
                option["provider"] = rewrite(option["provider"])

    cron = cfg.get("cron")
    if isinstance(cron, dict):
        # ``cron.model_provider`` and a job's own ``provider`` pin an inference provider by key, so
        # they follow the fold. ``cron.provider`` names the SCHEDULER plugin (the built-in ticker,
        # ``chronos``), never an endpoint; rewriting it would hand cron to another scheduler.
        # A job list here has no reader (``cron.jobs.load_jobs()`` reads the profile's
        # ``cron/jobs.json``), so this loop only keeps the document self-consistent; the store the
        # scheduler reads is rewritten by ``retarget_cron_job_pins`` from the fold's callers.
        if "model_provider" in cron:
            cron["model_provider"] = rewrite(cron["model_provider"])
        for job in (cron.get("jobs") or []):
            if isinstance(job, dict) and "provider" in job:
                job["provider"] = rewrite(job["provider"])


def _normalized_models(models: Any) -> tuple[dict[str, Any], bool]:
    """A provider's ``models`` as ``(id -> row)`` plus whether the catalogue was discovered.

    ``providers.<key>.models`` is written either as that mapping or as a plain list of ids /
    ``[{id: ...}]`` rows, and the boot migration reads the file exactly as written, so both shapes
    reach the fold. ``config_providers._normalize_provider_models`` is the one reader of both.
    """
    from hermes_cli.config_providers import _normalize_provider_models

    return _normalize_provider_models(models)


def _merge_provider(target: dict[str, Any], donor: Mapping[str, Any]) -> None:
    """Fold the donor's catalogue and any field the survivor does not set into the survivor."""
    donor_models, donor_discovered = _normalized_models(donor.get("models"))
    if donor_models:
        target_models, target_discovered = _normalized_models(target.get("models"))
        merged: dict[str, Any] = dict(donor_models)
        merged.update(target_models)
        target["models"] = merged
        if (donor_discovered or target_discovered) and target.get("models_discovered") is not True:
            target["models_discovered"] = True
    for key in ("model", "default_model", "api_mode", "transport", "context_length", "discover_models"):
        if target.get(key) in (None, "") and donor.get(key) not in (None, ""):
            target[key] = donor[key]


def retarget_cron_job_pins(
    pairs: Iterable[tuple[str, str]],
    home: str | Path,
    *,
    log: Optional[Callable[[str], None]] = None,
) -> list[str]:
    """Point every cron job in *home*'s job store that pins a folded provider at its survivor.

    A job's ``provider`` pin is stored in ``<home>/cron/jobs.json`` by ``cron.jobs`` -- the file the
    Desktop cron editor and ``hermes cron`` write -- and ``load_jobs()`` has no config-side fallback,
    so folding only the config document would leave the pin naming a key no provider serves and the
    next run would stop with ``AuthError: Unknown provider``.

    ``update_job`` is the writer: it takes the store's cross-process lock, so a concurrently ticking
    scheduler rewriting the same file is not clobbered. Only ``provider`` moves. ``model`` is the
    user's own choice and stays, and ``pinned`` is not passed because that would recompute the pair
    from the main model; the survivor serves the same models by the fold's own identity rule (same
    normalized URL, same credentials).
    """
    mapping = {donor: survivor for donor, survivor in pairs if donor != survivor}
    if not mapping:
        return []
    jobs_file = Path(home).expanduser().resolve() / "cron" / "jobs.json"
    if not jobs_file.exists():
        return []
    from cron.jobs import load_jobs, update_job, use_cron_store

    emit = log or logger.info
    lines: list[str] = []
    with use_cron_store(jobs_file.parent.parent):
        for job in load_jobs():
            job_id = str(job.get("id") or "").strip()
            pin = str(job.get("provider") or "").strip()
            survivor = mapping.get(pin)
            if not job_id or not survivor:
                continue
            update_job(job_id, {"provider": survivor})
            line = f"cron job {job_id}: provider {pin} -> {survivor}"
            lines.append(line)
            emit(f"provider fold: {line}")
    return lines


def fold_duplicate_providers(
    cfg: dict[str, Any],
    *,
    log: Optional[Callable[[str], None]] = None,
) -> list[str]:
    """Fold every duplicate provider in *cfg* into its named survivor; return the fold lines.

    Mutates *cfg* in place. Each fold names both keys in the log line, so the change is traceable
    from ``hermes doctor`` or the boot migration output. A config with no duplicates is untouched
    and returns an empty list (safe to run on every start). The per-job cron pins live outside the
    config document: a caller that knows the home follows up with :func:`retarget_cron_job_pins`
    using :func:`planned_folds` computed before this call.
    """
    providers = cfg.get("providers")
    if not isinstance(providers, dict):
        return []
    emit = log or logger.info
    lines: list[str] = []
    for donor_key, survivor_key in planned_folds(providers):
        target = providers[survivor_key]
        donor = providers[donor_key]
        url = normalized_endpoint_url(entry_endpoint_url(target))
        _merge_provider(target, donor)
        _retarget_route_provider(cfg, donor_key, donor, survivor_key)
        del providers[donor_key]
        line = f"folded providers.{donor_key} into providers.{survivor_key} (same endpoint {url}, same credentials)"
        lines.append(line)
        emit(f"provider fold: {line}")
    if lines:
        cfg["providers"] = providers
    return lines
