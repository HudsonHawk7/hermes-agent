# Temple Guard (v1, watch-only)

A guard that watches this Windows machine, explains what it sees in plain words,
and logs everything. It runs nothing.

- **Sensors** (user mode, no admin, metadata only): new processes with signer and
  parent, new listening ports and outbound remote addresses, autostart changes
  (Run/RunOnce, Startup folders, Scheduled Tasks) against a baseline, and a
  SHA-256 baseline of folders you name.
- **Brain**: one pinned local model on `127.0.0.1` via Ollama.
  `templeguard.model_pin` holds the sha256 of the model manifest **and the sha256
  measured from the GGUF blob's bytes on disk**, so a blob rewritten under the
  same name is caught; start refuses on a mismatch. No cloud provider or fallback
  is allowed — a test fails if one appears.
- **Second check**: deterministic rules only (system paths, known signers, the
  allowlist, new-since-baseline, risky parents). It says agrees / disagrees / no
  opinion per alert, and the model cannot change it.
- **Audit**: append-only, hash-chained JSONL under `S:/ForceAgents/templeguard/audit`,
  one file per day with a write-once `.head` anchor. "Check the chain" recomputes
  every row; a rewritten row fails, and a test proves it.
- **Taps**: Quarantine, Block and Allow-once are drawn, say **v2**, and only log
  the intent. No action runs in v1.

Tamper-evident, not incorruptible. It never claims otherwise.

## Settings

Every setting starts **NULL**, and the screen names each one. NULL means off.

| Key | NULL means |
| --- | --- |
| `templeguard.watch_enabled` | Not watching (nothing is read) |
| `templeguard.egress_allow` | Off — no internet; `ask` is the only other value |
| `templeguard.model_pin` | No brain loaded |
| `templeguard.second_check` | Nothing runs, and the check gives no opinion |
| `templeguard.watched_folders` | No folders hashed |

`templeguard.root` (default `S:/ForceAgents/templeguard`) holds `audit/` and `state/`.
`templeguard.ollama_url` must be loopback.

## Use

- Desktop: **Temple Guard** in the sidebar, and Settings ▸ Temple Guard.
- Agent tools: `temple_guard_status`, `temple_guard_scan`, `temple_guard_chain`,
  `temple_guard_tap`.
- Slash command: `/temple-guard [status|scan|chain]`.
- CLI: `hermes temple-guard [status|scan|chain]`.
- API: `/api/plugins/temple_guard/…` (status, scan, alerts, tap, chain, watch, egress, model).

## Out of scope in v1 (v2, needs the GM's per-category OK)

The elevated helper, quarantine, firewall block, the guard's own egress rule,
sign-ins, and mail links.

## Tests

```
.venv/Scripts/python.exe -m pytest tests/plugins/test_temple_guard.py -q
npx playwright test e2e/temple-guard.e2e.spec.ts   # apps/desktop
```

The e2e runs on Windows only and needs a non-`C:` run directory (default: the
runner's own temp dir when it is not on `C:`, else the neutral
`S:/ForceAgents/_tmp/temple_guard_e2e`; `TEMPLEGUARD_E2E_ROOT` overrides it).
