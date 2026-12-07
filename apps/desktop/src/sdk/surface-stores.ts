// Part of the plugin SDK facade. `sdk/index.ts` re-exports this file whole
// (`export *`), so every name here is importable from `@hermes/plugin-sdk`.
// Re-exports only: no logic, no side effects, and no `default` (`export *`
// skips it). Keep the statements sorted by source path (oxlint sort-exports).
//
// This slice: app stores, themes and wire types (`@/store/*`, `@/themes/*`,
// `@/types/*`). A new re-export from those goes here.

export { $artifactRegistry, artifactPreviewTarget, type ArtifactRecord } from '@/store/artifacts'
export { gatewayActivationEpoch, useGatewayActivationEpoch } from '@/store/gateway'
/** A kanban card the HOST asks the board to open — a bot's routine run chip.
 *  One-shot: the board consumes it on arrival and clears it. Plugins reach it
 *  here (never `@/store/*`), the same reason every other host surface is. */
export { $kanbanFocusTask, focusKanbanCard } from '@/store/kanban-focus'
export {
  type OverviewContribution,
  publishOverviewContribution,
  unpublishOverviewContribution
} from '@/store/overview-contributions'
export {
  defaultAvatarIndexFor, formatOrbShape, parseOrbShape, type PortalAgentAvatarConfig, setPortalAgentAvatar
} from '@/store/portal-agent-avatar'
export { openPreview } from '@/store/preview'
export { setProfileColor } from '@/store/profile'
/** Bot-mode scope of a chat opened as a bot's canonical forever-chat. A real
 *  canonical Bot Chat is `hidden` and excluded from `$sessions`, so a surface
 *  resolves its owner through this scope (or the roster's `canonical_session`),
 *  never through the stored title alone. */
export { $botChatScopes, $botChatSessionIds, type SessionTileWorkspaceScope } from '@/store/session-states'
/** THE unread store behind `SessionStatusDot`'s emerald dot. A plugin that
 *  learns out-of-band that a session produced something the user hasn't seen
 *  (a roster poll's activity watermark, say) writes HERE rather than keeping
 *  its own unread map — core's dot only paints what this store claims, and a
 *  parallel map means a second badge that drifts. Works for sessions core
 *  cannot see: a hidden session is never in the session list, so the backend
 *  watermark can never claim it, but the transient marker resolves to the id
 *  you pass. Key every call by the SAME stored id you hand the dot.
 *  `markSessionUnreadFinished` lights it, `ackStoredSessionId` clears it when
 *  the user opens the session, `forgetSessionUnread` drops it when the session
 *  is gone. Pass the owning profile — a hidden session has no row to read it
 *  from, and the persisted half is bucketed per profile. */
export { ackStoredSessionId, forgetSessionUnread, markSessionUnreadFinished } from '@/store/session-unread'
export { usePortalShell } from '@/store/shell-variant'
/** `sidebarNav.prefs`: hide / re-order the sidebar's nav rows by CONTRIBUTING a
 *  preference (union of hides, `capabilities` never hidden; the first order
 *  in registry area order — lowest `order`, then registration — wins). A
 *  contribution, not a `host.sidebar` verb, so it is attributed and dropped
 *  on disable. */
export { SIDEBAR_NAV_PREFS_AREA, type SidebarNavPrefsContribution } from '@/store/sidebar-nav'
/** Live accent override — set a hex and the ACTIVE theme repaints with its
 *  accent family re-seeded from it (see `retintTheme`); `null` restores the
 *  authored palette. Deliberately not persisted: it is an authoring knob, not
 *  a setting, so a plugin that sets it must clear it on dispose. */
export { $accentOverride, setAccentOverride } from '@/themes/accent-override'
/** OKLCH colour maths, for anything deriving a palette rather than hardcoding
 *  one: perceptual conversion, the sRGB gamut boundary, and hue-stable
 *  blending. `readableOn` is the SDK's public name for the desktop's ink pick
 *  (`#161616` or `#ffffff`, whichever measures better on the background). */
export {
  hexToOklch,
  hueDelta,
  maxChroma,
  mixOklab,
  normalizeHex,
  type Oklch,
  oklchToHex,
  oklchToSrgb255,
  readableInk as readableOn
} from '@/themes/color'
/** The painted theme, its name, and the appearance it resolved to — plus
 *  `setTheme` / `setMode` to change it from a component. */
export { useTheme } from '@/themes/context'
/** Switch the theme from outside React (a gateway event, a connection coming
 *  up, any callback with no component around it). Returns false and leaves the
 *  appearance alone when the name doesn't resolve, so it doubles as the "is
 *  this theme installed?" check. */
export { requestTheme } from '@/themes/request'
export { retintTheme, themeHue } from '@/themes/retint'
export type { DesktopTheme, DesktopThemeColors } from '@/themes/types'
export { THEMES_AREA } from '@/themes/user-themes'
export type { StatusResponse } from '@/types/hermes'
