"""Temple Guard v1 constants (watch-only; no secrets).

The product is tamper-evident and least-privilege. It is not incorruptible and
must never claim to be (DESIGN-NOTE rule 1).
"""

from __future__ import annotations

PLUGIN_NAME = "temple_guard"
PLUGIN_LABEL = "Temple Guard"
FEATURE_CODE = "TempleGuard"

# Named settings (DESIGN-NOTE "Named settings"). Every one starts NULL and the
# screen names it. NULL means off; it is never defaulted.
SETTING_WATCH = "templeguard.watch_enabled"
SETTING_EGRESS = "templeguard.egress_allow"
SETTING_MODEL_PIN = "templeguard.model_pin"
SETTING_SECOND_CHECK = "templeguard.second_check"
SETTING_WATCHED_FOLDERS = "templeguard.watched_folders"

# Egress is a two-way switch: off (NULL) or ask-me. There is no allow-all.
EGRESS_NULL = None
EGRESS_ASK = "ask"
EGRESS_VALUES = (EGRESS_NULL, EGRESS_ASK)

# Audit log lives on S:, never on C: (ARCHITECTURE.md 6).
DEFAULT_ROOT = "S:/ForceAgents/templeguard"
AUDIT_DIRNAME = "audit"
STATE_DIRNAME = "state"

# The brain is one local model through Ollama on loopback only.
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
# Any provider named here in the templeguard section is refused: the brain is local.
CLOUD_PROVIDER_MARKERS = (
    "xai",
    "openai",
    "anthropic",
    "groq",
    "moonshot",
    "kimi",
    "gemini",
    "google",
    "openrouter",
    "azure",
    "bedrock",
    "mistral",
    "deepseek",
)

# Alert kinds (sensors + the panel's filter chips).
KIND_PROCESS = "process"
KIND_PORT = "port"
KIND_REMOTE = "remote"
KIND_AUTOSTART = "autostart"
KIND_FOLDER = "folder"
KIND_SETTING = "setting"
KIND_TAP = "tap"

KIND_LABELS = {
    KIND_PROCESS: "New program",
    KIND_PORT: "New port",
    KIND_REMOTE: "New address",
    KIND_AUTOSTART: "Autostart",
    KIND_FOLDER: "Watched folder",
    KIND_SETTING: "Setting",
    KIND_TAP: "Tap",
}

# The three taps are drawn in v1 and only LOG the intent. No action runs.
TAP_QUARANTINE = "quarantine"
TAP_BLOCK = "block"
TAP_ALLOW_ONCE = "allow"
TAP_ACTIONS = (TAP_QUARANTINE, TAP_BLOCK, TAP_ALLOW_ONCE)
# The words the panel uses for each tap. The log stores the key; anything a
# person reads uses this label, never the lowercased key.
TAP_LABELS = {
    TAP_QUARANTINE: "Quarantine",
    TAP_BLOCK: "Block",
    TAP_ALLOW_ONCE: "Allow once",
}
V2_NOTICE = "v2"

# Second-check outcomes (shown on each alert).
CHECK_AGREE = "agrees"
CHECK_DISAGREE = "disagrees"
CHECK_NO_OPINION = "no opinion"
