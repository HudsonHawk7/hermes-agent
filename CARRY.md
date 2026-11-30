# Force fork branch policy

**`force/carry` is canonical.** Evidence as of 2026-11-05 (card t_d259821d):

- The live install (`%LOCALAPPDATA%\hermes\hermes-agent`) is on `force/carry`.
- PRs 15, 17, 19, 20, 21, and 22 targeted `force/carry`.
- The landing plan uses `force/carry`. Architect fast-forwards this branch into the install at a quiet moment. This card does not touch the live install.

Future HudsonHawk7/hermes-agent PRs target **`force/carry`**.

## `force/live` is retired

`force/live` diverged both ways (32 commits not in carry, 78 not in live), so it cannot fast-forward to carry. Do not open or merge new PRs against `force/live`. Leave the branch as historical snapshot. Retarget leftover open PRs (including #23) to `force/carry`.

## Live-only PRs brought onto `force/carry` (this card)

Cherry-picks of each original merge's first-parent diff:

| Original PR | Carry SHA | What |
|---|---|---|
| #9 `a48ba3e725b` | `62a257c2a94` | native Local media send + cron MEDIA auto-append |
| #7 `413d7bd9dab` | `1303736579c` | group-chat image drop + vision saw/miss receipts |
| #6 `0ba37c12457` | `ec58f9df0f6` | group chat follow-latest + Enter sends |
| #5 `18a1013144d` | `0235ac72aa3` | cuBLAS 12 so local whisper transcribes on GPU |
| #4 `2f319e5041a` | `bdcff002ce2` | kanban pre-heartbeat stall rule 5/15 |
| #13 `7a296075ef4` | `94c7c442c48` | inherited apps-desktop gate noise |
| leftover unique live commit `318d6935545` | `ea70ba44229` | bound version_info git probes (not in the six PRs; brought so nothing is lost) |

After these land, `git diff force/live force/carry` is carry-ahead work only (the 78 commits live never received).

## Ongoing Force plugin carries (scene_builder, image_gen, etc.)

`force/carry` is the long-lived development branch for the local install.

**Preferred update model (GM direction 2026-11-06):** stay on `force/carry` permanently. When upstream advances, merge latest `origin/main` into `force/carry` (exactly as a normal feature branch). Build and run from the merged branch.

Set in the relevant `config.yaml` (profile or install):

```yaml
updates:
  parked_branch_strategy: update_in_place
  auto_switch_parked_branch: false
```

`hermes update` (when safe) will then automatically merge `origin/main` **into** `force/carry` instead of switching away or stashing. Your carry commits (including config preservation for Force plugins) travel forward automatically on every update. On divergence it creates a merge commit behind a safety tag. Conflicts stop cleanly for resolution — the "hard cherry-pick" work happens at merge time, once.

After merge + update, full desktop/gateway restart to pick up source + plugin changes. Verify with:

`HERMES_PROFILE=darkeyes python -c "
from hermes_cli.config import load_config_readonly
cfg = load_config_readonly()
print('scene_builder present:', 'scene_builder' in cfg)
print('recipes_root:', cfg.get('scene_builder', {}).get('recipes_root'))
"`

## Current carries on force/carry (in addition to historical live ports)

<!-- carry-ledger:begin -->
<!-- Generated from carry.d/*.md by scripts/rebuild_carry_ledger.py. Do not edit these rows. Add a fragment instead. -->
| Commit | What | Notes |
|--------|------|-------|
| 8027813a14c | preserve unknown top-level config sections (scene_builder etc) in load_config_readonly() | Hermes core fix so Force plugins always see their sections after merge/canonicalize. Paired with Force_2.1 side patch in Tools/hermes-force-media. |
| 7eb0c0cbf09 | sample video frames when the model cannot take a video part | video_analyze and vision_analyze fall back to ffmpeg frames on a local OpenAI-compatible route or a 400 invalid message format. Card t_56bef84c. |
| 77d2ec30694 | reload a swapped desktop plugin on the next disk poll | The visible-tab poll stays up after folder watches succeed, and a known plugin.js whose mtime or size changed reloads without Reload desktop plugins. Card t_28520a5d. |
| f5c6f1efcd3 | record a stuck worker-temp path once; ACL tests leave a liftable deny | A killed test no longer leaves Everyone (F) on a 0o700 folder. The janitor logs an unremovable path once. Card t_eaf8020a. Upstream not opened. |
| f60589632df | record a desktop plugin fingerprint after a watch reload | A file-watch save and a linked-source resync now store the new mtime and size, so the next poll does not register the pane a second time. Card t_28520a5d. |
| 9eff2de7d72 | pin worker temp from the root config when a profile has no kanban section | A profile-scoped spawn reads the root kanban.worker_temp_* values unless that profile set its own. Card t_b11af14f. Upstream not opened. |
| ac2a1fcb19c | profile-scoped kanban gc self-resolves worker temp settings | `_cmd_gc` no longer passes a load_config snapshot into the sweep. Card t_2f029367. Upstream not opened. |
| 4c7e2f8d05e | refuse a gated model unless the GM answered Yes | models.gm_gated is named and never defaulted. A matching card is not dispatched, and a matching profile model is skipped, unless the GM answered Yes on a hermes kanban ask. An agent cannot approve its own card. Card t_76f52a9c. |
| fb3f882c14b | a later Yes and a thrown check do not unlock a gated model | The Yes must be on that ask and name that model. The profile Yes is filed and looked up on one key. A thrown check does not launch the model and does not keep the gated chain. Card t_76f52a9c. |
| 0c3b3953a6b | an unreadable gate list does not launch a gated model | A thrown config load is not an empty list. The dispatch is refused, and the gated fallback, moa, aux, and profile chain are not kept. Card t_76f52a9c. |
| c5a50c47e85 | a broken settings file does not launch a gated model | A returned FailedConfigRead with no last-known-good list is not an empty list. The dispatch is refused, and the gated fallback, moa, aux, and profile chain are not kept. Card t_76f52a9c. |
| e2b5496fb58 | a good backup does not serve a gated model | A broken settings file is filtered before the backup is returned or cached. A backup with no list does not keep the profile, fallback, moa, or aux chain. Card t_76f52a9c. |
| 560c5b7e361 | report code skew only when runtime files changed | A desktop-only or docs-only fast-forward no longer locks the model picker. Git errors still report skew. Card t_60621b61. Upstream not opened. |
| 673f13534dd | a plugin save does not put a gated model back in memory | save_config stored the merged dict before the gate. A broken file is filtered before that copy is stored, returned, or cached. Card t_76f52a9c. |
| 277f5b0ae3d | skip a gated model on the profile start load | The gateway loader and the CLI start path skip model.default unless the GM answered Yes. A backup or last-known-good on that loader does not put the gated model back. Card t_76f52a9c. |
| 9a32014c4c7 | say so in chat when a reply names a file that was never made | A missing MEDIA file is replaced with the plain notice, and the next turn is told. Card t_4b0bc393. Not installed live. |
| 23d5d4a529e | do not strand Desktop on first-run setup when Hermes is only slow | A timed-out probe no longer starts first-run setup when the checkout is present. The installer URL comes from the checkout remote. The startup launcher lookup stays off the main thread. Card t_713e0080. Upstream not opened. |
| 417f9c66f92 | adopt root xAI pair on stale 403; never burn shared refresh | Empty 10/19 profile stubs no longer shadow root; force recovery adopts the newer pair without POSTing the single-use refresh. Card t_99a52155. Upstream not opened. |
| 7394973f315 | a met park wait can wake, and a landed PR is not a wait | A park note that says still parked is not a hold. A PR already in live HEAD is not a wait. A list of PRs is kept whole. The daily list reads the human note. An assignee the dispatcher will not run stays parked. Card t_8e458816. Not installed. |
| 6348ea86626 | a landed phrase does not cancel the next PR wait | Cancellation stays in the same sentence. "PR 19 is already in live HEAD. Waiting on PR 20." keeps Force_2.1#20. A landed-only sentence still records nothing. Card t_8e458816. Not installed. |
| d29216e1b30 | a stored wake=none does not hide the park note | Backfill and the dry-run read the human note. A stored none is replaced when that note has a real wait. The daily list is the first pass at or after 7 AM Central. hermes kanban wake-pass uses the dispatch allowlist. Card t_8e458816. Not installed. |
| c1c5845acc7 | the daily list names a wait that a stored none hid | A parked card whose human note names a card or a PR shows that wait, not wake=none. Card t_8e458816. Not installed. |
| ad11f7217a0 | the park note is the newest human comment | A task id in an older comment is not a wait. A hold in the newest comment still blocks when a backfill line sits on top. The dry-run walks the same order as promote. Card t_8e458816. Not installed. |
| 31c896e3f06 | the dispatcher tick calls the wake pass | The gateway tick and the standalone daemon both call the version-controlled wake pass. A failure is logged and does not stop dispatch. Card t_8e458816. Not installed. |
| 709b922ed32 | a hidden e2e window stays unthrottled after idle | Stream-throttle no longer turns background throttling back on at register or 5s after a turn when hidden e2e is on. Visible runs are unchanged. Card t_5257eea6. Not installed. |
| 50385ceae94 | only the install owner changes the live HermesForce install | A worker is refused for a desktop stop, a pack move, a live-root package install, a gateway lifecycle command, or a write under the live install. The install owner is not. The refusal names hermesforce-build-protocol. Card t_1ce4e426. Not installed. |
| 0b906a1128c | a config-enabled agent half shows its desktop pane | A marker'd desktop half whose agent half is enabled in any local profile (config.yaml plugins.enabled, not just the install dialog or the Agent switch) turns on with keepUserChoice, so its pane and composer button register; an explicit OFF decision still wins and a remote backend is untouched. The Plugins card shows a "Desktop off" pill when the halves disagree. Card t_2c5afefa. Not installed. |
| 7ab10820be8 | raise a compression cap that sits under the fixed prompt | A cap at or below the unreclaimable prompt no longer compacts every turn. The session trigger sits above that floor, the chat notice shows once per session, and the prune trigger has the same guard. Card t_7bd9b9ce. Upstream not opened. Not installed. |
| 59aeea37023 | a remembered desktop profile survives a bare boot | remember() and the default setters drop _migrated, and a well-formed active-profile.json is not re-scored. A profile.yaml desktop_startup false is never auto-picked. Windows process checks use CIM. Card t_5efef963. Not installed. |
| 7ba601de7c4 | a broken memory operations string returns an error | A JSON-array string that cannot be parsed is no longer wrapped into a list and crashed with AttributeError. The tool returns an error naming operations as a list of objects with action, content, and old_text, before formatting or gating. Card t_d29ffc77. Upstream not opened. Not installed. |
| 54787ed5597 | withhold a reply that names a picture which is not on this host | A final MEDIA path that is not a file is not delivered. One correction, then the honest line. Card t_747e0799. Upstream not opened. Not installed. |
| 6e85c1ce737 | stop a killed oneshot client from leaving its turn running | A oneshot client that disconnects while it is the last viewer interrupts that turn. A desktop session keeps running so it can reattach. Card t_ef50b22c. Upstream not opened. Not installed. |
| 6d81a9c6230 | add hermes sessions interrupt for a running turn | hermes sessions interrupt <session-id> resumes, then sends session.interrupt with that generation. It does not start a new turn. Card t_ef50b22c. Upstream not opened. Not installed. |
| 1809e4d5dd7 | lift active_pr when a blocked author is promoted back to ready | A run that ended blocked, then a later promoted or promoted_manual event, is a resume of the named PR, not a duplicate. A crash or reclaim stays guarded. Card t_508ee6d7. Upstream not opened. Not installed. |
| 93547304423 | desktop update never hands the checkout upstream main or master | A missing source probe, a detached HEAD and an explicit main or master land on force/carry; a real non-upstream branch is kept. The desktop-update scripts fall back to force/carry too. A set source channel is not rewritten. Card t_e909e0f1. Upstream not opened. Never upstream (fork-specific). Not installed. |
| f94b5a0ab3e | refuse a carry checkout whose origin is not the fork | A checkout with CARRY.md stops before fetch unless origin is HudsonHawk7/hermes-agent. The Nous remote is named nous, never upstream. Card t_63f48d71. Upstream not opened. Never upstream (fork-specific). Not installed. |
| fecc3d65396 | regenerate the gateway contract on this catch-up | ProfileCreateReceipt had an extra additionalProperties line the generator does not emit. Ran scripts/gen_gateway_contracts.py. A gateway group picture stays in settings, not New group chat. Member previews mount in the read-only chip. Earlier messages wait until the gate settles. Card t_ab8c4eee. Upstream not opened. Not installed. |
| 12e393fa219 | preview-signins uses the machine lock dir | Carry imported gateway.status._get_lock_dir after upstream renamed it to machine_lock_dir. Desktop preview-signins died at boot. Card t_3a59eb71. Upstream not opened. Not installed. |
| 262bac30b0e | never delete a tracked file during checkout cleanup | An added-list from a detached upstream checkout includes carry files HEAD already tracks. drop_added_files and the interrupted-pull restore leave those paths alone, and a successful move restores a tracked file the worktree is missing. Card t_3a59eb71. Upstream not opened. Never upstream (fork-specific). Not installed. |
| 4a70132c49c | a profile with no gate list uses the root models.gm_gated | A profile process reads the root Hermes home list unless that profile set the key. An unreadable or malformed root list fails closed and is logged. The list is not copied into profile files. Card t_3800ce1f. Upstream not opened. Not installed. |
| 03269443358 | sweep privacy pictures only in the image cache folders | Boot no longer walks the whole home. A leftover is deleted only from cache/images or profiles/<name>/cache/images, and only when it is a regular privacy_ image the stager writes. gateway/privacy_images.py stays. A sweep error logs at warning. Card t_93ea8f35. Upstream not opened. Never upstream (fork-specific). Not installed. |
| 6a48a491e95 | stop stamping clarify_batch on session.resume | A closed clarify card is not a new batch. session.resume no longer mints a submission_id or sets clarify_batch. Card t_9e8a7a47. PR 84. Upstream not opened. Not installed. |
| a65a35ac1c2 | let the desktop lint job run from a Windows worktree | lefthook 2.2.1 wraps the script in double quotes, so a quoted template died before eslint. The unquoted form runs. A path with a space still fails, as it already would. Card t_9e8a7a47. PR 84. Upstream not opened. Not installed. |
| 3b721462c09 | send plugin REST to the focused chat | A solara pane on the darkeyes socket asks solara, not the socket home. Card t_9e8a7a47. PR 85. Upstream not opened. Not installed. |
| 936007dab60 | open desktop on the last chat, with a Settings pin | A bare boot opens the last local chat, not the launch pin. Settings, General, Open Hermes on, saves on the existing default route. Last used clears that route. A profile with desktop_startup false is never chosen. Card t_ff191801. Upstream not opened. Not installed. |
| 13fc4aa1645 | one command runs the HermesForce live-update protocol | `hermes force-live-update` refuses a busy board, keeps a rollback point, fast-forwards only, and rolls back when boot or MyMeter proof fails. Card t_d3552f80. Not run against the live install. |
| 5a2932c286b | quiet window uses hermes pause (privacy restore later dropped) | The live-update command pauses first and lifts the pause on every exit. Privacy restore was temporary until PR 82 landed on carry; dropped in 8154f844223. Card t_b93272dd. Not run against the live install. |
| 8154f844223 | live-update waits source+plugins, stages Desktop only | Drops restore_privacy_images (PR 82 on carry). Never swap_release or launch_desktop; stage pack and wait for GM Restart now. Waits source-completion-pending clear + install-stamp, default_plugins settled, and C: free floor before restart. Card t_8e41ace5. Not run against the live install. |
| 0a4e7660647 | name the kanban run when a managed worker is lost | The lost-worker line carries task id, run id, profile, and ended or running. An ended run logs INFO. Card t_63abdada. Upstream not opened (origin/main has no common history). |
| 578685c7f04 | never start a tui-fanout thread on the event loop | write() no longer calls Thread.start. One drain thread per peer is started off the loop by a process spawner. A busy drain is woken, not joined. Card t_61d8e184. Upstream not opened. Not installed. |
| 656acf4e39e | refuse an opted-out pin on the window boot dial | The window startup dial asks main to apply the start decision before ensureBackend. An opted-out pin is not the dial, and a cold --profile wins over that pin. A later switch is unchanged. Card t_ff191801. PR 88. Upstream not opened. Not installed. |
| 66c17a3154f | a call pane can start the focused chat's mic and hold a private frame | voice.start and voice.stop use the composer mic. Her reply audio start and end are events. prompt.attachImage holds the frame in memory and sends it as a privacy image on the next turn. A pane in another profile cannot drive this chat. Card t_f370b38b. Upstream not opened. Not installed. |
| a2b6d05fe6b | refuse a call pane whose profile tab is unknown | An unset pane profile cannot start or stop the focused chat, hear her reply audio, or attach a frame. The host arms the guard from this window's profile tab. Card t_f370b38b. PR 87. Upstream not opened. Not installed. |
| b7805089b58 | arm the call pane from the chat it renders | A darkeyes window serving a solara chat no longer refuses the doors. The pane follows that chat's owner, not the window gateway profile. An unknown owner stays refused. A pane on another profile tab still cannot drive the chat. Card t_b58c118e. PR 87. Upstream not opened. Not installed. |
| f8840f66986 | fail the session when a test creates a drive-root folder | On Windows a POSIX path like /nope is a top-level folder on the current drive. The suite snapshots every fixed drive and fails the test that adds one. Card t_7e4dfe57. |
| 738da9b8244 | point fake POSIX paths off the Windows drive root | Tests that meant /nope, /fake, /srv/hermes-profile, or /dev/null/nope to be missing now use tmp_path, or a temp-dir path the helper does not create. Card t_7e4dfe57. |
| b40fe0cfbb1 | merge NousResearch main (8b1f3640) into force/carry | Catch-up #2: 1,859 upstream commits since 8fc03744 (11/23), 10 conflicted files resolved keeping every carry behaviour, gateway contract regenerated plus the one carry-owed `additionalProperties: false` on ProfileCreateReceipt. Card t_9e56dd31. |
| 28674db8045 | serve the new startup-choice members from the browser profile bridge | Upstream extended the profile API with `clearDefault` / `startupChoices`; the browser bridge now implements them against localStorage and `/api/profiles` instead of throwing in browser mode. Card t_9e56dd31. |
| 0bd5723dbfb | only the command position names the Hermes runtime | `commandLineIsHermesRuntime` matched a `hermes` token anywhere, so a shell pipeline that greps for hermes, or a log path, counted as a live runtime and could be reaped. Card t_9e56dd31. |
| 946b10c3393 | follow the removed session store in two carry gateway tests | Upstream's refactor deleted `hermes_state_runtime`, so `test_privacy_attach_wire.py` and `test_unserve_interrupt_failsafe.py` failed at import and their coverage silently stopped running. Both now open the profile store through `open_persistence` and pass `persistence=` to `SessionAuthority`. Card t_9e56dd31. |
| 4605e441842 | temple_guard: watch-only guard — local sensors, a pinned local Ollama model explains, a rules second check, a hash-chained audit log | New plugin `plugins/temple_guard/` (HermesForce desktop + dashboard half) plus `tests/plugins/test_temple_guard.py` and `apps/desktop/e2e/temple-guard.e2e.spec.ts`. v1 reads metadata only (processes with signer and parent, listening ports and outbound remotes, Run/RunOnce + Startup folders + Scheduled Tasks, and SHA-256 of folders the user names), explains each new event with ONE local model reached over 127.0.0.1 only, runs a rules-only second check that shows agree/disagree per alert, and appends every look and every tap to a hash-chained JSONL under `S:/ForceAgents/templeguard/audit` (refuses a C: root). Settings start NULL and the screen names each one; egress is `None` or `ask`, never allow-all. The Quarantine / Block / Allow-once taps are drawn, say "v2", and only log intent — no module contains an action path. A test patches `socket.socket.connect` and proves every connect target is loopback. Card t_f96c2824. Not installed; landing is Architect_ClaudeCode's. |
| f294645cdd3 | follow the deferred idle summary in the catch-up reference tests | Upstream's three idle-reference tests asserted the compress inside the prologue, but carry schedules the summary and runs it after the reply, so they now assert the pending summary first and the deferred compress second. The IDLE_DEFER guard test opened its store through `hermes_state.SessionDB`, whose carry stand-in has no `.sessions`, so it now uses `storage_handle` and `seed_session` and its coverage actually runs. Card t_9f0140da. |
| 7978a98c144 | age install-state trees without follow_symlinks on Windows | os.utime follow_symlinks=False is NotImplemented on CPython Windows. One helper keeps the no-follow path on posix and drops the arg elsewhere. Card t_eb7832c7. Upstream not opened. Not installed. |
| 95766e0da58 | clear desktop electron tsc debt still open on force/carry | BrowserWindowLikeOptions accepts Electron constructor options, and the apply return exposes paintWhenInitiallyHidden. tsconfig.e2e already listed e2e-hidden.ts, and needs-you already uses the describe timeout, so those hunks are not kept. Card t_7939f5ad. Upstream not opened. Not installed. |
| 1e750cc190d | bound installs/ to live plus newest after install | After a successful pm install (and pm gc), keep the live gateway install plus the newest other state dir; drop the rest. Held locks still fail closed. Startup worktree maintenance stays orphan-only. Green run_tests drops test-environment; HERMES_TESTENV_ROOT can move it off C after a free-space check. Card t_58836784. Not installed. |
| 9a842e9461a | empty live detection fails closed on install retention | When live install cannot be detected, skip mtime retention (orphans-only) and keep every state dir so a missed live install is never deleted. Warning logged. Test covers empty-live path. Card t_58836784. Not installed. |
| 387c970831c | walk up lock argv to checkout; trust held locks only | Published launcher argv[0] is hermes_cli/main.py. Walk up to the checkout that contains hermes_cli, and ignore lock argv unless the flock is held, so a worktree gateway is not pruned when sibling hermes-agent alone makes live non-empty. Card t_ab878aac. PR 70. Not installed. |
| b8bad75b847 | a custom e2e core root does not leave its sandbox gateway running | The scratch root is recorded and reaped only after its owner is dead. The sandbox gateway stays in a kill-on-close job and does not inherit the worker detach flags. The live home and a real profiles name home are never signaled. Card t_76d369d9. Upstream not opened. Not installed. |
| 7e92a31c306 | one package that will not load does not keep the rest dark | A twin test seeds two marker'd packages, makes enablePackageDesktopHalf throw for one, and asserts the other still reaches loaded with the could-not-enable log line naming the failing package. The importActual calls and seed helpers are typed so renderer tsc stays green. Card t_f71da6f6. Not installed. |
| d6bb190d872 | a gate card completes on the check it owns | A bare URL owns every repository-required check and does not require a merged PR. #merged is separate. The docs sentence that lumped the bare URL with a merged PR is corrected. Card t_41009b6b. Upstream not opened. Not installed. |
| f0dd5e931a2 | let a plugin add an action on a chat picture or clip | Host slot `chat.mediaActions`. The Refine button stays a plugin. Card t_aa52bbd5. Upstream not opened. |
| 0cd638479c8 | record the CRLF archive trap in the sdlc-review skill | Sandbox isolation bullet now names the Windows archive CRLF mismatch, root junction placement, and the @hermes/shared archive need. Card t_82c5163c. Upstream not opened. Not installed. |
| a3e9e36a14c | arm spoken replies on call voice.start; restore switch on stop | host.voice arms $autoSpeakReplies for the call and restores the previous Read-replies-aloud value on stop (including default off). prompt.submit is not spoken through this door. No tts.provider or voice name. Card t_a9fbb6fe. Upstream not opened. Not installed. |
| f40af36ec0c | skip a borrowed dependency sync when an e2e sandbox starts the gateway | A hidden Desktop proof home borrows the checkout. Rebuilding its dependencies before gateway ensure writes an update marker and outlasts the isolated deadline, so the sandbox never gets a gateway. HERMES_E2E_SANDBOX skips that rebuild. Card t_bf7415f1. Upstream not opened. Not installed. |
| cffb8b362d | a sandbox Desktop gets its own honest gateway deadline and keeps its log | `Gateway starting (deadline)` is the product's own 60 s `DEFAULT_ENSURE_TIMEOUT` verdict, not Desktop's client kill, so a core sandbox colder than a plain cold boot died just short of it. The deadline is now a named setting, `HERMES_GATEWAY_ENSURE_TIMEOUT` (seconds; malformed or non-positive falls back to 60 so a typo cannot shorten a boot), and `hermes gateway ensure/attach --timeout` resolves `None` through it. The e2e harness, which owns the sandbox, sets 180 and the Desktop client waits `deadline + 15 s` (isolated: 210 s) before it kills the ensure child. `cleanup()` keeps the sandbox home, copies the gateway's own `logs/`, and writes `BOOT-FAILED.txt` whenever the boot never reached "Hermes gateway is ready". New `e2e/core/sandbox-gateway-boot.spec.ts` boots the hidden Desktop beside the running live gateway and asserts ready, one gateway for that home, and live `/health` still 200. Card t_4b7d3905. Upstream not opened. Not installed. |
| d0413229057 | a Windows reader holding config.yaml no longer fails a publish, and the gate stops re-reading it | The publication rename retries on WinError 5/32 for ~3s before refusing and names the file that was held; the plugin-tree renames retry too. The GM model gate now parses the root config.yaml once per file change instead of on every config read (200/200 opens before, 1/200 after). Card t_dcd216b6. Not installed. |
| 901b26f1a9 | keep Git Bash path conversion on for native programs; guard slash-switch tools per command | The child env set MSYS_NO_PATHCONV=1 / MSYS2_ARG_CONV_EXCL=* for every Windows terminal command, so native programs got literal /s/..., /c/... and /tmp arguments and Windows made S:\s, C:\c and \tmp folders (about 3.3 GB). Conversion stays on; the opt-out rides the one command line that invokes a slash-switch tool, including a .exe basename, a path ending in .exe, net, and an unquoted or double-quoted $(...) or backtick. cmd /c stays guarded. Detection snapshots before the command and scans after, so the warning and the terminal-tool mangled_paths field name the command that created the folder. Card t_f9d6409e. Upstream not opened. Not installed. |
| ada21c998f4 | host.voice.submitLine turns a scripted call line into a spoken turn | Blank text fails loud and never marks a turn. A real line takes the composer-mic path (awaitingSpokenResponseRef + voiceTurn: true) so the existing speak loop can answer after voice.start arms $autoSpeakReplies. No TTS provider, voice name, or private speak request. Card t_6edacb30. Not installed. |
| be0d4c90a5e | Refuse a scripted line the GPT-Live engine cannot speak | The gpt-live branch submitted a plain turn and returned spokenTurn: true while nothing could speak it (the auto-speak loop bails during a call, the live reply-drive needs a delegationRef, and live mode releases the TTS lease). It now rejects loudly. Hook tests drive the real door handler and prove the chained line arms the flag and its reply is spoken. Card t_6edacb30. Not installed. |
| 0c5b35123b0 | A busy conversation refuses a scripted line | Test-only: the seam that owns the busy check rejects with 'composer is busy' and never reaches the composer's submit. Card t_6edacb30. |
| 66440e05690 | keep desktop ssh tests off drive roots, and fail a Windows vitest run that creates a top-level folder on a fixed drive | '/tmp/d' is drive-relative on Windows, so the ssh tests' controlDir made SshConnection.open() create S:\tmp\d and C:\tmp\d. They now use per-test os.tmpdir() mkdtemp dirs. A new globalSetup (vitest.drive-root-guard.ts) snapshots the top-level folders of every fixed drive and fails the run (exit 1), naming the folders and the test files that ran, when new ones appear. Card t_13561f74. Upstream not opened. Not installed. |
| e85a777f01e | hold new workers when free commit is under `kanban.min_free_commit_gb` | The dispatcher admitted workers by count alone while the host had no commit headroom left, so gates refused to start and the pagefile grew onto C:. It now reads free commit once per tick (`GlobalMemoryStatusEx` `ullAvailPageFile` on Windows, `MemAvailable` plus free swap on Linux; None = fail open) and holds new claims below the configured GB floor. A held card stays ready/review with one `memory_held` event carrying the reason (`waiting for memory: 3.1 GB free, needs 8`), the hold shows in `dispatch --json`/`--dry-run`, it logs one line on start and one on lift, `tick_is_stuck` ignores it, and running workers are never killed or paused. Default null = off. Card t_08faeaa8. Upstream not opened. |
| 53500cec79e | start a profile's plugin host without a dependency sync, and name the 502's cause | The profile's plugin host waits 30 s for its child's hello, then answers 502 "could not run in this profile's plugin host" to every request of that profile when it never comes. That child could begin prepare_launch's dependency sync -- minutes of work for a home that borrows the checkout and carries no install facts -- so a sandbox run lost the plugin, and the call button with it, on nothing worse than a cold start. The child now skips the launch sync, because its interpreter is the gateway's and the gateway's own launch already ran it; the 502 body also carries a cause (host-start-timeout, host-start-failed, host-exited, plugin-import-failed, plugin-error), so a log that keeps only response bodies names the failure instead of repeating "could not run". Measured on an isolated home: before, the child provisioned past the deadline and the host raised PluginHostUnavailable; after, the host starts and serves 200 with every skip flag unset. Card t_0f46e1a3. Upstream not opened. Not installed. |
| 1f1f0fc9d3f | record the stale-cwd trap in the sdlc-review skill | `terminal` keeps its working directory between calls, so a `cd` from earlier in the session silently became the target of a later mkdir and extract; the reviewer's pitfall list now says run `pwd` (or pass `workdir=`) before any extraction or redirect, clean up at once if the write landed in another agent's tree, and stay read-only outside your own workspace. Card t_326826b0. Upstream not opened. Not installed. |
| 3d175c6a5b6 | carry merge: refresh each profile's bundled skill copies | A merge updated only the checkout, so a skill landed on force/carry stayed invisible to the profile skill trees until the next update (the stale sdlc-review pitfall bullet). The merge now runs the same per-profile seed the update flow runs, after the rebuild; profiles that opted out of bundled skills are skipped, and a failed sync warns without failing the merge. Card t_dbe4e4bb. Upstream not opened. Not installed. |
<!-- carry-ledger:end -->

Add one new file `carry.d/<card-or-branch>.md` with this PR's row. Do not edit the table above, and do not edit another PR's fragment. CI rebuilds the table on force/carry after the fragment merges. Upstream the individual fix as a normal PR from a short-lived branch off origin/main when appropriate.

## Ledger fragments

The table above is generated from `carry.d/`. Add one new file per PR. Do not edit the table, and do not edit a file another open PR added.

- Name it `carry.d/t_<card>.md`. If that name is taken, use `carry.d/t_<card>-<11-char-sha>.md`. A branch name is fine: replace each `/` with `__`.
- One row per line, same three columns. Leave the `order` comment out. Those comments only keep the migrated rows in their old order. CI sorts a new fragment after them.
- A pull request adds the fragment and leaves the table as it is. That job fails if the generated table is edited. Do not commit a `--write`. After the fragment merges, CI runs `--write` on `force/carry`, then `--check`.

## Automation

Two helper scripts live in `scripts/`:

- `carry-merge-upstream.ps1` (Windows, primary for this machine)
- `carry-merge-upstream.sh` (bash)

Run either when you want to bring upstream forward while keeping the branch + all carries.

They do the merge (carries come along), then the pm install / rebuild step, and print the exact verify command + restart instructions.

You can also just run `hermes update` (after the config setting above) — the `update_in_place` strategy makes Hermes itself perform the merge into `force/carry`.

Either way, the result is the same fluent model: your branch is the source of truth for the local install, upstream is merged in on demand, carries persist without manual cherry-picks after every release.
