// Part of the plugin SDK facade. `sdk/index.ts` re-exports this file whole
// (`export *`), so every name here is importable from `@hermes/plugin-sdk`.
// Re-exports only: no logic, no side effects, and no `default` (`export *`
// skips it). Keep the statements sorted by source path (oxlint sort-exports).
//
// This slice: packages (`@hermes/shared*`, nanostores, TanStack Query,
// blobatar, streamdown). A new package re-export goes here.

/** Public SDK name for the shared gateway wire event; kept stable for plugins. */
export type { GatewayEvent as RpcEvent } from '@hermes/shared'
/** Bot Screen wire shapes, generated from `tui_gateway/contracts/display.py`. */
export type { DisplayLease, DisplayObserveResult, DisplayStatus, DisplayThumbnailResult } from '@hermes/shared'
/** Profile creation and session rows, generated from `tui_gateway/contracts`. */
export type { ProfilesCreateResult, ProfileSessionPreview, SessionListRow } from '@hermes/shared'
/** THE compact-number formatter — every user-facing count/token figure goes
 *  through here (1230 → "1.2k", 1_500_000 → "1.5M"). Don't hand-roll `/1000`. */
export { compactNumber } from '@hermes/shared'
/** Client deadline for `approval.respond`: matches the backend's
 *  `approvals.timeout` (300s) so a plugin answering an approval never rejects
 *  its own RPC while the backend still applies the decision (#60654). */
export { APPROVAL_RESPOND_TIMEOUT_MS } from '@hermes/shared'
/** THE id minter: a v4 UUID on every origin. `crypto.randomUUID` exists only in secure contexts,
 *  so a Webapp opened over plain HTTP from another machine has none. */
export { randomUuid } from '@hermes/shared'
/** Hermes' reasoning levels, so a plugin surfacing a thinking depth uses the
 *  same scale as the rest of the app (labels: `reasoningEffortLabel`). */
export {
  DEFAULT_REASONING_EFFORT,
  REASONING_EFFORT_VALUES,
  REASONING_EFFORTS,
  type ReasoningEffort
} from '@hermes/shared'
/** WCAG contrast, from the sRGB primitives shared with the TUI (`null` for
 *  an unparseable colour, never a fake 0). */
export { contrastRatio } from '@hermes/shared/color'
/** THE profile-id grammar (`^[a-z0-9][a-z0-9_-]{0,63}$`, Python's PROFILE_ID_RE), so a plugin
 *  that names a profile validates it exactly as the backend will. */
export { PROFILE_ID_ARG_RE } from '@hermes/shared/profile-id'
/** Subscribe a component to a `host.state` atom. */
export { useStore as useValue } from '@nanostores/react'
/** The app's data-fetching layer. Plugins share the ONE QueryClient mounted at
 *  the app root, so their queries cache, dedupe, poll (`refetchInterval`), and
 *  invalidate exactly like core screens — no hand-rolled atoms or polls. */
export { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
/** Deterministic soft-body avatars from any string (name → face). String
 *  renderer for rasterization; React component for live rendering. */
export { blobatar as blobatarSvg } from 'blobatar/blob'
export { Blobatar } from 'blobatar/react'
/** Plugin-local reactive state (share between a trigger and its panel, poll
 *  loops, cross-component signals) — the same primitive `host.state` uses. */
export { atom, computed } from 'nanostores'
/** Markdown renderer (same pipeline core chat surfaces use) so plugins render
 *  message text as a preview instead of raw Markdown source. */
export { Streamdown } from 'streamdown'
