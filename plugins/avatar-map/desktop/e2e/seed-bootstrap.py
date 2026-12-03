"""Mark this install's custom-home bootstrap done so a fresh eval sandbox
does not start home maintenance. Maintenance writes an update marker and
the desktop then waits on it forever. Live profiles are named, not custom,
so this does not touch them.

Also seed a real already-set-up Desktop: a model provider and upstream
onboarding marked done. The real key is root config.yaml ``onboarding.run``
(hermes_cli/onboarding_run.py). false means done. Unset on a fresh machine
opens the first-run overlay, which has no No thanks and covers Call.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ONBOARDING_BLOCK = "onboarding:\n  run: false\n"
NOUS_BLOCK = "nous:\n  guest: false\n"
PROVIDER_BLOCK = (
    "model:\n"
    "  provider: ollama-local\n"
    "  default: llama3.1:8b\n"
    "  base_url: http://127.0.0.1:11434/v1\n"
    "  api_mode: chat_completions\n"
    "providers:\n"
    "  ollama-local:\n"
    "    name: Ollama (local, private)\n"
    "    api: http://127.0.0.1:11434/v1\n"
    "    base_url: http://127.0.0.1:11434/v1\n"
    "    default_model: llama3.1:8b\n"
    "    discover_models: false\n"
    "    api_mode: chat_completions\n"
)


def _upsert_onboarding(text: str) -> str:
    # (?m) only — DOTALL would let .* swallow every key after onboarding.
    pattern = re.compile(r"(?m)^onboarding:\n(?:[ \t]+.*\n)*")
    if pattern.search(text):
        return pattern.sub(ONBOARDING_BLOCK, text, count=1)
    if text and not text.endswith("\n"):
        text += "\n"
    return text + ONBOARDING_BLOCK


def _ensure_nous_guest_false(text: str) -> str:
    if re.search(r"(?m)^nous:\s*$", text):
        if re.search(r"(?m)^  guest:", text):
            return re.sub(r"(?m)^  guest:\s*.*$", "  guest: false", text, count=1)
        return re.sub(r"(?m)^nous:\s*$", "nous:\n  guest: false", text, count=1)
    if text and not text.endswith("\n"):
        text += "\n"
    return text + NOUS_BLOCK


def _has_provider(text: str) -> bool:
    return bool(re.search(r"(?m)^  provider:\s*\S+", text))


def apply_setup_config(text: str) -> str:
    """Merge provider + onboarding.run: false into a root config.yaml body."""
    text = (text or "").replace("\r\n", "\n")
    if not _has_provider(text):
        if text and not text.endswith("\n"):
            text += "\n"
        text += PROVIDER_BLOCK
    text = _ensure_nous_guest_false(text)
    return _upsert_onboarding(text)


def seed_setup_config(home: Path) -> Path:
    path = Path(home) / "config.yaml"
    current = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text(apply_setup_config(current), encoding="utf-8")
    return path


def seed_bootstrap_record(home: Path) -> Path:
    os.environ["HERMES_HOME"] = str(home)
    sys.path.insert(0, r"C:\Users\judso\AppData\Local\hermes\hermes-agent")
    from hermes_cli.boot_bootstrap import current_install_identity, record_path, _write_record

    root = Path(r"C:\Users\judso\AppData\Local\hermes\hermes-agent")
    identity = current_install_identity(root)
    if not identity:
        raise SystemExit("no install identity")
    path = record_path(root)
    _write_record(path, identity, {"seeded": "call-demo"})
    return path


def main() -> None:
    home = Path(sys.argv[1])
    seed_setup_config(home)
    path = seed_bootstrap_record(home)
    print(path)


if __name__ == "__main__":
    main()
