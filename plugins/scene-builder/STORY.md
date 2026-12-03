# Story: SCENE-BUILDER-v2 — one scene, her engine, his mix pinned

**Author:** Dark Eye, 2026-11-05
**Parent card:** t_fd2f5581 (this STORY + slices 1–2). Design: t_7dc479ff.
**Design:** `S:/ForceAgents/architect/work/scene-builder-v2/DESIGN.md` (this agent cannot write that folder; this STORY is the copy in Dark Eye's work and in the Force_2.1 PR).
**Brief / Questions:** same folder. All five QUESTIONS answered A, 2026-11-05.
**Mockup:** `mockup/index.html` (6 screens).
**Status:** slices 1–2 in build. Slices 3–6 are specified here and not in this PR.

## The story

As the GM, I want to pick a look (his H3 mix is already there, pinned), see Spark per clip and the batch total **before** anything renders, then send one scene to Solara as N parts so she renders it with `continue_from` + `video_stitch` — never Seedream, never Wan, never a kind→model table.

As Solara, I want a recipe I can save (JSON + an `.md` in my folder) and a live tool that already knows the engine, so I do not guess MiniMax vs Wan.

## Locked answers (QUESTIONS.md, all A)

1. Quote the ~20-clip swatch batch total first, then run it once.
2. Live = tool path first; auto-nudge is a follow-up card.
3. One JSON store + an `.md` mirror in her folder; his H3 mix is pinned read-only.
4. Pictures stay on her current model; picture Looks come later.
5. The not-set-up button files the enable card, then auto re-probes.

## Placement

- **Repo:** Force_2.1 `Tools/hermes-force-media/scene_builder/` + tests. Branch from `origin/develop` at `2e3394c` or newer.
- **JSON store:** `scene_builder.recipes_root` in the profile's config.yaml (Solara: `S:/ForceAgents/shared/scene-recipes/`). No default in code.
- **`.md` mirror:** `scene_builder.md_mirror_root` (Solara: her own `S:/ForceAgents/solara/work/recipes/`, DESIGN §5). Tests use a temp dir.
- **Results:** `scene_builder.results_dir` = her video renders folder (`<workDir>/renders`, the same folder `video_gen.sogni.output_dir` names). Every clip carries `<clip>.json` (`force.scene.sent.v1`) written by the one writer in `force_media_core/sent_recipe.py`, from both the Sogni video path and the scene builder.
- **Swatch clips:** `scene_builder.swatch_root` (Solara: `S:/ForceAgents/shared/scene-swatches/`). A Repos write target is refused.
- All four keys are written by `install.py` from `packages.scene_builder.settings` (`deploy/ilum-live.json`, `deploy/probe.json`). A missing key is a named 503 (`scene_builder.<key> is not set in this profile's config.yaml`) and the pane's Not-set-up screen; nothing is defaulted (GM 10/15).
- **Plugin id:** `scene-builder`. Dashboard router mounts at `/api/plugins/scene-builder/`.
- **No** `force/carry` commit. **No** install onto Solara or Aura in slices 1–2 (slice 6).
- **PR 213** (`continue_from` + `video_stitch`) is the multi-part seam. Slices 1–2 do not reimplement last-frame extract; send tells her to use those tools. If 213 is not merged yet, quote/send still compile and test against the named seam.

## Assumptions stated

1. Spark 162 / 10 s (i2v and t2v) and 101 / 10 s (r2v-balanced) are the **measured** 11/04 dashboard numbers for **his exact H3 mix** at 10 seconds. Anything else (other seconds, other LoRAs, other model) is **unknown**, never 0, never interpolated.
2. Tests run on temp dirs and the `probe` profile name. Never Solara or Aura for tests. Proof is on probe.
3. v1 disk plugin at `S:/ForceAgents/hera/work/scene-builder` is the live pane until slice 4; this PR is the backend source of truth for recipes + quote/send.

---

## Must not

1. Never overwrite an existing recipe JSON (import is hash-checked; a different source hash skips).
2. Never overwrite or `recipe_save` the pinned id `judsons-h3-mix`.
3. Never write swatch clips under `C:/Users/judso/Projects/Repos`. Default root is `S:/ForceAgents/shared/scene-swatches/`.
4. Never map kind→model (no Seedream for picture+refs, no `wan3.0-spicy-video` for video). Quote and send take `engine` + `parts`.
5. Never invent a Spark number. Unknown engine → omit `perPart`/`total`; never 0 as a fake quote.
6. Never render inside `/send`. Send writes the chat card only.
7. Never put secrets, tokens, or face file paths in the send message.
8. Never use Solara or Aura as the test profile. Tests use temp dirs and `sendTo: probe`.
9. Never auto-default a setting. NULL is off, named. Missing `engine` on quote/send is 400 naming the field, not a silent Wan/H3 swap.
10. Never open a visible window. No probe scripts. No GM ask for a reversible choice.
11. Never store recipes as one free-text blob. JSON is typed (`force.recipe.v2`); `.md` is a mirror of the same fields.
12. Never enable the plugin on Solara/Aura in this PR (slice 6).

## Must (whole story)

13. His mix is seeded when the JSON is absent: MiniMax H3 + mystic 0.5 / better-motion 0.6 / vbvr 0.8, `pinned: true`, `readOnly: true`.
14. `recipe_save` writes the JSON and the `.md` mirror. Tests prove both from a temp dir.
15. `/quote` returns Spark per part and total **before** any render, for an engine whose fingerprint is in the measured table.
16. `/send` with `parts` > 1 names `continue_from` (next clip) and `video_stitch` (after the last part) in the message.
17. Pictures quote as `coveredByPlan: true` with no Spark estimate (her current image model, passed in `engine`, not looked up from kind).

---

## Build slices

Each slice: deliverable → files → proof → depends on → GM hands.

Gate for Python slices (same as video-map S1):

```
<hermes venv python> -I -m pytest -q -p no:cacheprovider Tools/hermes-force-media/tests
```

Hermes venv: `%LOCALAPPDATA%\hermes\hermes-agent\venv\Scripts\python.exe`. Isolated `-I` so pytest must live in that venv.

### S1 — Recipe store + import + pinned H3 mix — landed PR 214

- **Exit criteria:** must-not 1, 2, 8, 11; must 13, 14.
- **Delivers:** JSON store; seed of Judson's H3 mix from the PR 211 stack; import of `*.md` that never overwrites; `recipe_save` → JSON + `.md`.
- **Files:** `Tools/hermes-force-media/scene_builder/recipes.py`, `errors.py`, `tests/test_scene_recipes.py`, fixture `tests/fixtures/scene-builder/judsons-h3-mix.md`.
- **Proof:** pytest, temp dir only. Negative first: overwrite refused; save of pinned id refused; missing store is seeded, not an empty list. Positive: import of the fixture md creates JSON once; second import with the same hash is a no-op; `recipe_save` of a new id writes both files.
- **Depends on:** nothing.
- **GM hands:** none.

### S2 — `/quote` and `/send` take `engine` + `parts` — landed PR 214

- **Exit criteria:** must-not 4, 5, 6, 7, 9; must 15, 16, 17.
- **Delivers:** quote Spark per part from the measured H3 table; send chat card with engine + parts; multi-part names the PR 213 seam (`continue_from`, `video_stitch`); kind→model table is gone from this path.
- **Files:** `scene_builder/quote.py`, `send.py`, `api.py`, `dashboard/plugin_api.py`, `plugin.yaml`, `tests/test_scene_quote.py`, `tests/test_scene_send.py`, `tests/test_scene_builder_api.py`.
- **Proof:** pytest. Negative first: missing `engine` → 400 naming `engine`; `parts` 0 or negative → 400; unknown engine → no `perPart`/`total` (not 0); send without `focusedProfile` → 400; send does not mention Seedream or `wan3.0-spicy-video`. Positive: H3 mix × 3 parts → perPart 162, total 486; picture → `coveredByPlan: true`; video `parts` 2 message contains `continue_from` and `video_stitch`.
- **Depends on:** S1 (pinned mix is the default look id, not a silent engine default).
- **GM hands:** none.

### S3 — Swatch batch (total first, then one run) — landed PR 222

- **Exit criteria:** must-not 3, 5, 10; Q1 A.
- **Delivers:** catalog of 6 Looks + 4 H3 modes + 4 LoRAs whose default strength is already in this tree. API quotes the **batch Spark total** first and waits. A run without that quote is refused. Unknown fingerprints omit total (never 0) and cannot run. One confirmed run of a fully-quoted subset writes clips + recipe JSON + `LEDGER.json` under `S:/ForceAgents/shared/scene-swatches/` (or `SCENE_BUILDER_SWATCH_ROOT`). A Repos write target is refused. Live Sogni render is a later probe gate; this PR's run path refuses live and pytest injects a stub.
- **Files:** `scene_builder/swatches.py`, `api.py`, `plugin.yaml`, `dashboard/manifest.json`, `tests/test_scene_swatches.py`, `tests/test_scene_builder_api.py`.
- **Proof:** pytest. Negative first: run without `quoteId` → 400; run with unknown quote → 409 "prior quote"; confirm not true → 400; Repos root → 400; missing `audio` → 400; slow-motion words → 400; full catalog quote omits total and run is 409 "will not invent Spark"; default renderer → 409 later gate. Positive: measured Looks quote total 162 × N; confirmed stub run writes `.mp4` + recipe JSON with model, LoRAs in order, prompt, negative, seed, size, fps, duration, audio.
- **Depends on:** S1, S2. Paid Sogni for the later live gate only.
- **GM hands:** none for the quote-first gate. Live probe proof is its own gate card.

### S4 — Pane v2 (six screens from the mockup) — **this PR (t_51043d86)**

- **Exit criteria:** mockup screens 1–6 plus Results (newest first; exact recipe as sent, or `recipe missing`); no scroll of doom; green active-state glow; Sabé framing (preview is the UI); Spark each + total on screen 3 before Generate.
- **Delivers:** desktop pane talking to this backend. Looks rail with his mix pinned (lock). Parts stepper. Quote on send (screen 3 / Generate). Honest empty swatch holes until S3. One canonical sidecar writer (`results.write_sent_recipe`) of the recipe as sent to Sogni.
- **Files:** `scene_builder/desktop/src/*.mjs`, `desktop/plugin.js`, `desktop/build.mjs`, `desktop/tests/*.test.mjs`, `scene_builder/results.py`, `tests/test_scene_builder_desktop_js.py`, `tests/test_scene_results.py`.
- **Proof:** `node --test` on the committed bundle (Generate disabled until quote returns; pinned H3 mix has no edit path; six screens plus Results render). Hidden HTML capture in the test; PNG via `HERMES_DESKTOP_E2E_HIDDEN=1`. Probe / Critiquo / JocastaNu on the SHA. Nine-voter UI rule applies when the pane is claimed.
- **Depends on:** S1, S2. S3 for real swatch thumbs (pane ships with “no swatch yet” named).
- **GM hands:** UI vote when the pane is up.

### S5 — Live with her (tool path) — **this PR**

- **Exit criteria:** Q2 A. One tool, already on, with engine from the recipe. Auto-nudge is **not** this slice (follow-up card).
- **Delivers:** One Hermes tool (`scene_quote_send`, op=quote|send) wrapping quote/send. Engine comes from the recipe store (pinned H3 mix). A caller engine is discarded. Pane can call `live.quote` / `live.send`. Enable on a companion profile is slice 6.
- **Files:** `scene_builder/live.py`, `tools.py`, `results.py`, `__init__.py`, `plugin.yaml`, `tests/test_scene_live.py`.
- **Proof:** pytest, negative first: bad op → 400; unknown recipe → 404; caller engine discarded; missing audio → 400; slow-motion words → 400; audio on without the no-music line → 400; send without focusedProfile → 400; modules do not read a profile generator config. Positive: pinned mix × 3 parts → 162 / 486; result shows model, LoRAs in order, prompt, negative, seed, size, fps, duration, audio; send writes the JSON receipt; one tool, `check_fn` already on. Probe first; her live pass is a later gate with GM go.
- **Depends on:** S1–S2 (S3/S4 pane/swatch not required for the tool wrap).
- **GM hands:** go for her live pass.

### S6 — Send through her composer + results from her renders + Solara install — **this PR (t_796ac752)**

- **Delivers:** Generate = `POST /send` (who/place/outfit/action, engine LoRAs with strengths in the message) then `host.composer.submit(focusedSessionId, message)`; the pane says `sent to <girl>` only after submit resolves true, and names the failure otherwise (composer refused, chat moved, server reason). `GET /results` lists `scene_builder.results_dir` newest first with each `<clip>.json`. `video_gen` sogni writes that JSON beside every clip through `force_media_core.sent_recipe` (also beside the dest of a still-running render, so the late fetch lands next to its recipe). The four folders are profile settings; every code default and `SCENE_BUILDER_*` env override is gone. `ilum-live.json` gives Solara the four keys; `probe.json` points them at probe work folders.
- **Which pane loads:** Hermes Desktop syncs `<home>/plugins/<id>/desktop/` into `<home>/desktop-plugins/<id>/` and leaves `.hermes-package.json` there (avatar-map's marker shows it). `install.py --verify` now reports `desktop-plugins/<id>`: a synced identical copy passes, nothing synced yet passes, a hand copy (no marker) or a stale copy fails by name. On 2026-11-06 the live `desktop-plugins/scene-builder/plugin.js` is a hand copy of v1 (no marker) — the v2 pane is not what Desktop loads until that is replaced by the synced package build (GM hands).
- **Proof:** pytest (`tests/test_scene_*`, `test_sogni_video`, `test_install`), `node --test scene_builder/desktop/tests`, hidden captures `send-before` / `send-after` / `results` on the probe (results from a real `GET /results` over `S:/ForceAgents/probe/work/renders`).
- **Not in this PR:** the enable card from Not-set-up (Q5 A) — the screen names the missing setting; filing the card is a later slice. No install onto Solara or Aura (GM hands: `python install.py --destination ilum-live --profile solara --apply`).

### S7 — Not set up → file enable card, then auto re-probe

- **Exit criteria:** Q5 A. Button files the enable card (names the model), then re-probes without a second click.
- **Delivers:** empty-state button. No silent enable on Solara/Aura.
- **Proof:** probe. The enable card exists and names its model.
- **Depends on:** S4, S5, S6.
- **GM hands:** the enable card itself (consequential).

---

## Slices 1–2 branch and gate

- Branch: `darkeyes/2.1/media/scene-builder-v2-s1-t_fd2f5581` from `origin/develop` (`2e3394c` or newer).
- Independent receipt: Probe, not the author.
- JocastaNu on the exact SHA before merge.
- Next card (filed before this one completes): slices 3–4.

## Spark table (measured, not a formula)

Locked for quote. Any other fingerprint is unknown.

| model | seconds | LoRAs (id @ strength) | premiumSpark |
|---|---|---|---|
| `minimax-h3-i2v` | 10 | mystic 0.5, better-motion 0.6, vbvr 0.8 | 162 |
| `minimax-h3-t2v` | 10 | same | 162 |
| `minimax-h3-r2v-balanced` | 10 | same | 101 |

Source: Architect BRIEF 2026-11-04 (GM dashboard). The 6 s lab clip at 94 Spark is a different fingerprint (no mix, 6 s) and is **not** in this table.
