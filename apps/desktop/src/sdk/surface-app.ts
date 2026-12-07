// Part of the plugin SDK facade. `sdk/index.ts` re-exports this file whole
// (`export *`), so every name here is importable from `@hermes/plugin-sdk`.
// Re-exports only: no logic, no side effects, and no `default` (`export *`
// skips it). Keep the statements sorted by source path (oxlint sort-exports).
//
// This slice: core app surfaces (`@/app/*`), plus the settings and viewport
// types. A new `@/app/*` re-export goes here.

// -- react bridge -------------------------------------------------------------

export type { DesktopSettingKey, DesktopSettingValues } from './settings'

// -- ui: the design language --------------------------------------------------

export type { ViewportRect } from './viewport'
/** THE whole Capabilities surface (Skills / Tools / MCP tabs, installed
 *  lists, full-skill detail pane, embedded hub picker with one-click
 *  installs). For plugin dialogs pass `embedded` (tab state stays local —
 *  never touches the page router) and `fixedProfile` to pin every tab to one
 *  bot's backend; the internal profile selector hides itself. Add
 *  `fixedConnection` (registry connection id) to pin a bot living on another
 *  registered gateway — probe `CapabilitiesView.supportsFixedConnection` first;
 *  builds without it would route the pin to the ACTIVE gateway. Bot Mode's
 *  Advanced section is the reference consumer. */
export { CapabilitiesView } from '@/app/capabilities'
/** THE Connectors tab core Capabilities renders — managed apps, the user's
 *  own MCP servers, plugin servers and the catalog, with per-server enable,
 *  sign-in and live probes. Renders anywhere under the app router (a plugin
 *  dialog); pass a live `gateway` (see `host.getGateway()`) and the `profile`
 *  to scope it to one bot. */
export { ConnectorsTab } from '@/app/capabilities/connectors/connectors-tab'
// Every contribution surface, plugin-reachable: register keybinds, palette
// commands, routes, themes, panes, composer extensions, and bar items with
// the same area ids + payload types core uses.
export {
  COMPOSER_AREAS,
  type ComposerAtCompletionItem,
  type ComposerAtCompletionSource,
  type ComposerAttachmentProvider,
  type ComposerContextMenuAction,
  type ComposerContextMenuContext,
  type ComposerContextMenuItem,
  type ComposerContextMenuProvider,
  type ComposerMiddleware,
  type ComposerModelPillContext,
  type ComposerModelPillProvider
} from '@/app/chat/composer/contrib'
/** The main composer's surface pieces, so a plugin composer (Bot Mode rooms) reads as the
 *  same input: the ring, the fill layer behind the editor, and the ghost / primary icon buttons. */
export { GHOST_ICON_BTN, PRIMARY_ICON_BTN } from '@/app/chat/composer/control-classes'
export { useChatItemsCopy } from '@/app/chat/items/chat-items-copy'
/** VH8 listening light — Hub-driven LISTENING indicator + one-click stop. One
 *  canonical component for 1:1 chat header and group-chat header; plugins must
 *  import it from here (never `@/app/chat/listening-light`). */
export { ListeningLight } from '@/app/chat/listening-light'
/** Hover/tap actions on a picture or clip in a chat message. A plugin registers
 *  data (`label`, optional `icon`, `when`, `run`); the host paints the button
 *  and passes `{ path, kind, sessionId, profile }`. Not a pane — see areas.ts. */
export {
  type ChatMediaAction,
  type ChatMediaActionContext,
  type ChatMediaKind,
  MEDIA_ACTION_AREA
} from '@/app/chat/media-actions'
/** THE session status dot — the one primitive the sidebar row, the pane tabs
 *  and the session switcher render, so a session's status can never disagree
 *  between surfaces. Pass the STORED session id and it resolves the rest
 *  itself: the live state (needs-input / working / stalled / background /
 *  unread / draft / idle) and the project color. Never hand-roll a status
 *  circle beside it — a plugin's own dot inverts core's color vocabulary the
 *  moment either side moves. */
export { SessionStatusDot, type SessionStatusDotProps } from '@/app/chat/session-status-dot'
/** The sidebar row's leading cell — the fixed box a dot, icon or handle sits in.
 *  Reserve it and your label starts on the same left edge as every session row
 *  above you; spell the classes yourself and the row drifts. The session row is
 *  canonical; `row-geometry.ts` explains what each measurement belongs to. */
export { SidebarRowLead } from '@/app/chat/sidebar/chrome'
/** One glyph per gateway kind — device, cloud, terminal, network. The statusbar
 *  switcher, the fleet profile rail and any plugin rail listing gateways share
 *  it, so a connection looks the same wherever it is named. */
export { ConnectionGlyph } from '@/app/chat/sidebar/connection-glyph'
export { SIDEBAR_ROW_LEAD, SIDEBAR_TRUNCATED_LEADING } from '@/app/chat/sidebar/row-geometry'
export { PALETTE_AREA, type PaletteContribution } from '@/app/command-palette/contrib'
/** Page-owned header control (the kanban board switcher): projected into the
 *  workspace page header when the page renders in the workspace pane, and
 *  rendered inline, in place, anywhere else (a split route tile). Prefer it
 *  over a raw `<Contribute area={WORKSPACE_PAGE_HEADER_AREA}>`, which nothing
 *  paints outside the workspace pane. */
export { WorkspacePageHeaderControl } from '@/app/contrib/workspace-page-header'
/** THE overdue test for a cron job's `next_run_at`: non-null once the stored slot
 *  sits past the scheduler grace and the job is expected to fire. Every surface
 *  that prints a next run switches its label on this (`t.cron.next` →
 *  `t.cron.overdueSince`) so a dead scheduler never reads as "Next: 7 hr ago". */
export { nextRunOverdueMs } from '@/app/cron/job-state'
/** Master-detail components for pane content; the overlay-bound Panel root is deliberately private. */
export {
  PanelAction,
  PanelAddButton,
  PanelBlock,
  PanelBody,
  PanelDetail,
  PanelEmpty,
  PanelHeader,
  PanelList,
  PanelListRow,
  type PanelMenuItem,
  PanelMeta,
  type PanelMetaRow,
  PanelPill,
  type PanelPillTone,
  PanelRowMenu,
  PanelSectionLabel
} from '@/app/overlays/panel'
export { OVERVIEW_STATUS_LABELS, type OverviewStatus } from '@/app/redesign/overview-status'
export {
  type ProfileGroupHeaderContribution,
  type ProfileGroupRoute,
  type RouteContribution,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  SIDEBAR_PROFILE_GROUP_HEADER_AREA,
  type SidebarNavContribution,
  WORKSPACE_PAGE_HEADER_AREA
} from '@/app/routes'
/** Appearance settings' plugin seam: register a render contribution at
 *  `APPEARANCE_AREAS.extra` to add controls at the end of the Appearance page.
 *  `ColorSwatches` is the app's own swatch grid (profile rail / project dialog
 *  look) — use it for colour picking instead of driving app widgets through
 *  React internals; pair it with `host.sessions.setColor` for session colours. */
export { APPEARANCE_AREAS } from '@/app/settings/appearance-contrib'
/** THE settings rows: `ListRow` is label + description with the control beside
 *  it (wide) or under it (narrow); `ToggleRow` is the one on/off row — a Switch,
 *  never an Off/On pill pair. Use them for preference rows in plugin panes and
 *  dialogs so they line up with core Settings. */
export { ListRow, ToggleRow } from '@/app/settings/primitives'
/** THE full per-toolset config panel core Settings renders — provider picker,
 *  env vars / API keys, model catalog picker, and post-setup runners. Route-
 *  decoupled (the "manage keys" deep link is a no-op outside the router); pass
 *  `toolset`, optional `onConfiguredChange`, and an optional `profile`. */
export { ToolsetConfigPanel } from '@/app/settings/toolset-config-panel'
/** THE model catalog menu — the same searchable, provider-grouped, family-
 *  collapsing picker the chat composer uses, including the per-row
 *  thinking/effort/fast submenu. Drive it with a `ModelMenuController`: the
 *  menu renders and navigates, your controller decides what a selection MEANS
 *  (write to a session, hold a per-task override, …). Never fork it — a copy
 *  drifts from the composer the first time either side changes. */
export {
  ModelCatalogMenu,
  type ModelChoice,
  ModelMenuCloseContext,
  type ModelMenuController
} from '@/app/shell/model-catalog-menu'
/** Per-model marks inside that same menu: register a `MODEL_MENU_ROW_AREA`
 *  data contribution whose `decorate({ provider, model, label })` returns
 *  `{ icon?, badge? }` (or `null`). Core paints the leading icon slot and a
 *  trailing badge chip; per slot the first usable answer wins, and a throwing
 *  decorator is skipped. Never patch the menu's rows yourself. */
export {
  MODEL_MENU_ROW_AREA,
  type ModelMenuRowContext,
  type ModelMenuRowContribution,
  type ModelMenuRowDecoration
} from '@/app/shell/model-menu-row-decorations'
export type { StatusbarItem } from '@/app/shell/statusbar-controls'
export type { TitlebarTool } from '@/app/shell/titlebar-controls'
