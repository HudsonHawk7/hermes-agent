// Part of the plugin SDK facade. `sdk/index.ts` re-exports this file whole
// (`export *`), so every name here is importable from `@hermes/plugin-sdk`.
// Re-exports only: no logic, no side effects, and no `default` (`export *`
// skips it). Keep the statements sorted by source path (oxlint sort-exports).
//
// This slice: contribution contracts and helpers (`@/contrib/*`, `@/hermes`,
// `@/hooks/*`, `@/i18n`, `@/lib/*`). A new re-export from those goes here.

export type { GatewayEventListener } from '@/contrib/events'

// -- contracts ----------------------------------------------------------------
/** Mount-scoped contribution: while the rendering component is mounted, its
 *  children render in the target area's slot; unmount disposes it. Use for
 *  page-owned chrome (a page's titlebar control leaves with the page) —
 *  `ctx.register` stays the door for permanent contributions. Namespace the
 *  id with your plugin slug (`kanban:board-switcher`). */
export { Contribute, type ContributeProps } from '@/contrib/react/contribute'
/** Settings ▸ Plugins entries (`ctx.registerSettingsPage`); `pluginSettingsHref` deep-links one. */
export { pluginSettingsHref, SETTINGS_PLUGINS_AREA } from '@/contrib/settings-pages'

// -- contracts ----------------------------------------------------------------

export type { Contribution } from '@/contrib/types'
/** The live gateway instance type — for typing the `gateway` prop `ConnectorsTab`
 *  takes; obtain the instance from `host.getGateway()`. */
export type { HermesGateway } from '@/hermes'
/** Grab-to-pan for overflow containers (boards, timelines, wide tables) —
 *  the shared scrub primitive; don't hand-roll drag-to-scroll. */
export { type GrabScroll, useGrabScroll } from '@/hooks/use-grab-scroll'
/** Localized copy. `useI18n` reuses the app's strings; `usePluginI18n(id)` +
 *  `ctx.i18n.register` let a plugin ship its OWN locale bundles, scoped like
 *  `ctx.storage` and resolved against the app's active locale — no core edit.
 *  `translateNow` is the one-shot form for the places a hook can't reach —
 *  notably a `ctx.register` pane `title`, which is read at registration time
 *  and is why plugin pane titles otherwise strand as hardcoded English. It
 *  samples the locale at call time, so React should still use the hooks. A
 *  pane whose label must track the locale pairs that `title` with
 *  `data.tabTitle: () => <LocalizedTabTitle select={t => ...} />`. */
export {
  type AppLocaleRegistration,
  type BundledLocale,
  type LanguageOption,
  type Locale,
  LocalizedTabTitle,
  type PluginI18n,
  type PluginLocaleBundles,
  type PluginMessages,
  type PluginMessageValue,
  type PluginShellWording,
  type PluginTranslate,
  translateNow,
  useI18n,
  usePluginI18n
} from '@/i18n'
/** THE way to run a decorative rAF animation (avatars, shimmer, sprites):
 *  fps budget + hidden/minimized/unfocused pause + idle dormancy + teardown.
 *  Plugins must route animation clocks through this instead of raw rAF loops
 *  so a disabled plugin or an empty roster costs zero frames. */
export { type BudgetedLoop, type BudgetedLoopOptions, createBudgetedLoop } from '@/lib/budgeted-loop'
/** The blank transcript as a contribution area: claim the sessions you own and
 *  render what stands in the gap. Core's own splash keeps a fresh draft. */
export { CHAT_EMPTY_AREA, type ChatEmptyContribution, type ChatEmptyProps } from '@/lib/chat-empty'
/** Whose chat is open, as a contribution area: replace the stored session
 *  title with the owner's real name + compact artwork (a bot chat's badge). */
export {
  CHAT_HEADER_IDENTITY_AREA,
  type ChatHeaderIdentity,
  type ChatHeaderIdentityContribution,
  type ChatHeaderIdentityProps
} from '@/lib/chat-header-identity'
/** THE copy-to-clipboard path (CopyButton's): Electron's IPC first, the Clipboard API, and a
 *  selection copy where an insecure origin has no Clipboard API. Never call
 *  `navigator.clipboard.writeText` directly. */
export { writeClipboardText } from '@/lib/clipboard'
/** One short sentence for a request a proxy answered with an HTML error page, else null: show
 *  it instead of the page's markup wherever an error's text is shown inline. */
export { errorPageText } from '@/lib/error-page-text'
export { openExternalLink } from '@/lib/external-link'
/** THE confirm flow for guarded model switches — when a gateway model-switch
 *  RPC answers `confirm_required` (data-policy / expensive-model guard),
 *  route it through this shared applier instead of forking a per-surface
 *  dialog: it asks through the app's ConfirmDialog (Switch anyway / Keep
 *  current model) and only a confirmed answer resends with
 *  `confirm_expensive_model: true` (#95293, #112458). */
export {
  type GuardedModelSwitchResult,
  surfaceModelSwitchConfirm,
  type SurfaceModelSwitchConfirmOptions
} from '@/lib/guarded-model-switch'
export { triggerHaptic as haptic } from '@/lib/haptics'
export type { HermesOpenTarget } from '@/lib/hermes-open-target'
/** The app's lucide icon set (RefreshCw, LayoutDashboard, Activity, …). */
export * as icons from '@/lib/icons'
/** IME-aware Enter: true only for a real submit Enter, never a CJK composition
 *  commit (`isComposing` or the legacy keyCode 229). Use it on every plugin
 *  text field whose bare Enter performs an action. */
export { isSubmitEnter } from '@/lib/ime'
export { type KeybindContribution, KEYBINDS_AREA, PLUGIN_APP_ACTIONS } from '@/lib/keybinds/actions'
export { formatModifierToken } from '@/lib/keybinds/combo'
/** A `Map` with a ceiling, for the module-level caches a plugin keeps across
 *  a renderer that stays open for days. Only for values that can be
 *  regenerated — eviction costs a recompute or a refetch, never correctness. */
export { LruCache } from '@/lib/lru-cache'
/** Capture a gateway file download alongside a REST read (see the SDK guide). */
export { captureGatewayFileDownload } from '@/lib/media'
/** True when a saved provider id names this `model.options` row: its slug,
 *  display name, or a custom-provider alias (`custom:<key>` vs the bare key). */
export { catalogProviderMatches } from '@/lib/model-options'
export type { PixelIconName } from '@/lib/pixel-icon-registry'
/** The app's deterministic identity color for a name (profiles, assignees,
 *  authors), its translucent tag fill, and the curated picker swatches — so
 *  plugin-rendered identities read the same hue as everywhere else. The
 *  swatches share the deterministic palette's saturation/lightness, so a
 *  hand-picked color still sits with the generated ones; reach for them
 *  instead of literal hex, which can't follow the theme. */
export { PORTAL_AGENT_MASKS, portalAgentSwatch } from '@/lib/portal-profile-color'
export { PROFILE_SWATCHES, profileColor, profileColorSoft } from '@/lib/profile-color'
/** The shared client itself, for invalidation OUTSIDE React (e.g. a
 *  `ctx.socket` frame invalidating a query). Inside components keep using
 *  `useQueryClient`. */
export { queryClient } from '@/lib/query-client'
/** Compact labels for the reasoning levels exported from @hermes/shared, so a
 *  plugin surfacing a thinking depth uses the same spelling as the app. */
export { reasoningEffortLabel } from '@/lib/reasoning-effort'
/** The app's own gateway-readiness evaluation (setup.status +
 *  setup.runtime_check, reconciled) — pass `host.request`. Don't hand-roll
 *  readiness from raw RPC shapes. */
export { evaluateRuntimeReadiness, type RuntimeReadinessResult } from '@/lib/runtime-readiness'

/** Row-decoration slots: register a `data` contribution with a `render` for
 *  `SESSION_ROW_AREAS.leading` / `.trailing` to decorate sidebar session rows
 *  (the props carry the row's stored session id). */
export { SESSION_ROW_AREAS, type SessionRowSlotContribution, type SessionRowSlotProps } from '@/lib/session-row-slots'
/** A sibling WebSocket beside the route's `/api/ws` (voice PCM, Bot Screen RFB):
 *  same origin, same auth resolution as chat. */
export { resolveSiblingWsUrl, type SiblingWsRoute } from '@/lib/sibling-ws-url'
/** Canonical time formatting — every surface pulls from here so timestamps read
 *  the same app-wide. For a row's AGE, bucket with `coarseElapsed` and render
 *  the compact suffixes (`t.sidebar.row.ageMin` → "52m"), which is what the
 *  session rows beside you do; `formatAgo` is the same buckets with an " ago"
 *  suffix. `relativeTime` is the bidirectional Intl form ("in 14 hr") — use it
 *  for a scheduled next-run, not for an age. */
export { type AgoLabels, coarseElapsed, fmtDateTime, fmtDayTime, formatAgo, relativeTime } from '@/lib/time'
/** The transcript as a contribution area: register a named `::directive{...}`
 *  and the model can render your component inline in assistant messages. */
export {
  TRANSCRIPT_DIRECTIVE_AREA,
  type TranscriptDirectiveContribution,
  type TranscriptDirectiveProps
} from '@/lib/transcript-directives'
export { cn } from '@/lib/utils'
