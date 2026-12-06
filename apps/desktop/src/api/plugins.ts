import { isStableOpen, reconnectBackoffDelayMs } from '@hermes/shared'

import type { HermesConnection } from '@/global'
import { hostHas } from '@/lib/host-capabilities'
import { RECONNECT_ATTEMPT_TIMEOUT_MS, withTimeout } from '@/lib/with-timeout'

import { $apiRequestScope, getApiRequestConnection, getApiRequestProfile, hermesApi, profileScoped } from './client'

export interface PluginRestOwner {
  connectionId?: null | string
  profile?: null | string
}

/**
 * A chat is on screen and this app cannot name the bot that owns it. Thrown
 * LOUDLY: the previous behaviour was to fall back to the ambient profile (the
 * socket's home), which silently pointed a chat's pane at a different bot.
 * A pane that catches this shows the message; nothing is guessed.
 */
export class PluginChatOwnerUnknownError extends Error {
  readonly chatId: string

  constructor(chatId: string) {
    super(
      `Hermes cannot tell which bot the open chat (${chatId}) belongs to, so the plugin stays closed. ` +
        'Open the chat from its bot in the roster to restore the owner.'
    )
    this.name = 'PluginChatOwnerUnknownError'
    this.chatId = chatId
  }
}

// The chat on screen. A primary-shared route serves that chat without moving
// the socket, so plugin REST that follows the socket home hits a profile
// where a user plugin is not enabled and the pane 404s "Plugin not found".
let pluginRestOwner: PluginRestOwner | null = null
// The stored id of the chat those calls are FOR. Empty means "no chat on
// screen" (a draft), where the socket home is genuinely the create route.
let pluginRestChatId = ''

export function setPluginRestOwner(owner: PluginRestOwner | null, chatId: null | string = null): void {
  const profile = owner?.profile?.trim()
  pluginRestOwner = profile ? { connectionId: owner?.connectionId ?? null, profile } : null
  pluginRestChatId = String(chatId ?? '').trim()
}

export function getPluginRestOwner(): PluginRestOwner | null {
  return pluginRestOwner
}

/** Which local profiles serve each plugin's backend, as the reconcile found
 *  them (`plugins.manage list` per profile). `launch` is the launch profile,
 *  which the fallback prefers. Null until the first sweep reports. */
export interface PluginServingMap {
  /** Plugin id (the namespace under `/api/plugins/`) -> profiles where it is enabled, launch first. */
  served: Record<string, string[]>
  launch: string
}

let pluginServingMap: PluginServingMap | null = null

const pluginServingListeners = new Set<() => void>()

/** Notified whenever the serving map is rebuilt, so pane banners repaint. */
export function subscribePluginServingMap(listener: () => void): () => void {
  pluginServingListeners.add(listener)

  return () => {
    pluginServingListeners.delete(listener)
  }
}

export function setPluginServingMap(map: PluginServingMap | null): void {
  pluginServingMap = map

  pluginServingListeners.forEach(listener => listener())
}

export function getPluginServingMap(): PluginServingMap | null {
  return pluginServingMap
}

/** The reconcile's serving scan while one is in flight. Plugin REST waits for it
 *  before it picks a target: the scan reports a moment after the panes mount, and a
 *  first call that guessed the chat's profile 404s exactly like 2026-12-01 — the pane
 *  then sits on that error until something else refreshes it (the Kalshi desk stops
 *  polling after a failed read). Null between scans, so later calls cost nothing. */
let pluginServingScan: null | Promise<unknown> = null

export function notePluginServingScan(scan: Promise<unknown>): void {
  const settled = scan.then(
    () => undefined,
    () => undefined
  )

  pluginServingScan = settled
  void settled.then(() => {
    if (pluginServingScan === settled) {
      pluginServingScan = null
    }
  })
}

/** A scan that cannot finish does not hold a pane hostage: past the deadline the call
 *  goes out as it would have without the map. */
const PLUGIN_SERVING_SCAN_WAIT_MS = 20_000

async function awaitPluginServingScan(): Promise<void> {
  const scan = pluginServingScan

  if (!scan) {
    return
  }

  await withTimeout(scan, PLUGIN_SERVING_SCAN_WAIT_MS, 'plugin serving scan').catch(() => undefined)
}

/** The backend's own refusal for a plugin that this profile does not enable — the
 *  shape `_plugin_api_request_refused` answers with (#46435 / GHSA-mcfc-hp25-cjv7). */
function pluginNotServedByProfile(error: unknown): boolean {
  return /Plugin not found/.test(String((error as Error | undefined)?.message ?? error))
}

/** Thrown when no profile serves a plugin's backend. The pane shows this in words;
 *  no request is sent, so nothing answers with a stale or blank result. */
export class PluginNotServedError extends Error {
  constructor(readonly pluginId: string) {
    super(`The ${pluginId} plugin is not turned on in any profile, so there is no backend to read from.`)
    this.name = 'PluginNotServedError'
  }
}

/** The profile a plugin's REST and socket go to. The chat's profile when it
 *  serves the plugin (or nothing is mapped yet); otherwise the launch profile
 *  if it serves it, else the first profile the reconcile found. Never turns the
 *  plugin on anywhere: it only chooses among profiles that already enabled it.
 *  Returns null when no profile serves it. */
export function servingProfileFor(pluginId: string, chatProfile: null | string): null | string {
  const map = pluginServingMap
  const served = map?.served[pluginId]

  if (!map || !served) {
    return chatProfile
  }

  if (served.length === 0) {
    return null
  }

  if (chatProfile && served.includes(chatProfile)) {
    return chatProfile
  }

  return served.includes(map.launch) ? map.launch : served[0]
}

function pluginRestScope(
  pluginId: string
): { connectionId?: string; priority?: 'foreground'; profile?: string } {
  const profile = pluginRestOwner?.profile?.trim()

  if (!profile) {
    // No chat on screen: the socket home is where a new chat will be created.
    if (!pluginRestChatId) {
      return profileScoped()
    }

    // A chat IS on screen and its owner is unknown. Never the ambient profile.
    throw new PluginChatOwnerUnknownError(pluginRestChatId)
  }

  const serving = servingProfileFor(pluginId, profile)

  if (serving === null) {
    throw new PluginNotServedError(pluginId)
  }

  const ambientConnection = getApiRequestConnection()
  const ownerConnection = pluginRestOwner?.connectionId?.trim() || ''

  const connectionOverride =
    ownerConnection && ambientConnection && ownerConnection !== ambientConnection
      ? { connectionId: ownerConnection }
      : {}

  return {
    ...profileScoped(serving),
    ...connectionOverride
  }
}

/** Resolve the ACTIVE backend's connection descriptor, (connectionId,
 *  profile)-scoped — mirroring how store/profile resolves $connection: a
 *  registry agent's descriptor comes from getConnectionFor (its SOURCE
 *  connection), everything else from the profile-keyed local pool. The
 *  getConnectionFor bridge is optional (older Desktop mains); without it the
 *  profile-scoped pool lookup is the best available answer.
 *
 *  Both branches are IPC round-trips into the main process with no timeout of
 *  their own (#93454) — a wedged main-process round-trip otherwise hangs
 *  pluginSocket's connect() forever instead of falling back to the polling
 *  fallback every consumer already has. Bound the same way store/gateway's
 *  openSecondary bounds the same *For/plain pair.
 *
 *  Exported for tests. */
export async function activeConnection(profileOverride?: string): Promise<HermesConnection> {
  const getConnectionFor = window.hermesDesktop.getConnectionFor
  const connectionId = getApiRequestConnection()
  const profile = profileOverride ?? getApiRequestProfile()

  if (connectionId && getConnectionFor) {
    return withTimeout(
      getConnectionFor({ connectionId, profile }),
      RECONNECT_ATTEMPT_TIMEOUT_MS,
      `Timed out connecting to profile "${profile}"`
    )
  }

  return withTimeout(
    window.hermesDesktop.getConnection(profile),
    RECONNECT_ATTEMPT_TIMEOUT_MS,
    `Timed out connecting to profile "${profile}"`
  )
}

/** Options for a plugin REST call — mirrors the app's own `hermesDesktop.api`
 *  shape, minus the path (which is namespace-derived). */
export interface PluginRestOptions {
  method?: string
  body?: unknown
  /** Single-file multipart upload (see HermesApiRequest.upload). */
  upload?: { filename: string; contentType?: string; bytes: ArrayBuffer }
  timeoutMs?: number
}

// Normalize `path` to a leading-slash suffix relative to `/api/plugins/<id>`.
// The namespace is the boundary — reject `..` so a relative segment can't
// normalize out into another plugin's API or a core route. Check the path
// portion only (before any query/hash).
function pluginPathSuffix(caller: string, path: string): string {
  const suffix = path.startsWith('/') ? path : `/${path}`

  if (suffix.split(/[?#]/, 1)[0].split('/').includes('..')) {
    throw new Error(`${caller}: illegal path traversal in "${path}"`)
  }

  return suffix
}

/** The plugin REST door. Every call is scoped BY CONSTRUCTION to the plugin's
 *  own backend namespace — `path` is relative to `/api/plugins/<pluginId>`
 *  ('/board' → `/api/plugins/kanban/board`), so a plugin can't address another
 *  plugin's API or a core route through it. When a chat is on screen, the
 *  call follows that chat's profile, not the socket home: a primary-shared
 *  route would otherwise ask a profile where a user plugin is not enabled.
 *  Broader reach (core endpoints, another namespace) is the future
 *  declared-capability seam; today the namespace IS the boundary. */
export async function pluginRest<T>(pluginId: string, path: string, opts: PluginRestOptions = {}): Promise<T> {
  if (!window.hermesDesktop?.api) {
    throw new Error('Hermes desktop bridge unavailable')
  }

  const suffix = pluginPathSuffix('pluginRest', path)

  const send = (scope: { connectionId?: string; profile?: string }) =>
    hermesApi<T>({
      path: `/api/plugins/${pluginId}${suffix}`,
      method: opts.method,
      body: opts.body,
      upload: opts.upload,
      timeoutMs: opts.timeoutMs,
      ...scope
    })

  await awaitPluginServingScan()

  let scope = pluginRestScope(pluginId)

  try {
    return await send(scope)
  } catch (error) {
    // A scan can also land while this call is in flight, and the profile it names can
    // change the answer. Retry once against the profile that serves the plugin, and
    // only for the backend's "not enabled here" refusal: anything else is the plugin's.
    const retry = pluginRestScope(pluginId)

    if (!pluginNotServedByProfile(error) || (retry.profile ?? '') === (scope.profile ?? '') || !retry.profile) {
      throw error
    }

    scope = retry

    return await send(scope)
  }
}

/** Refusals in a row that do not clear by themselves before the socket stops for its current
 *  (connection, profile) scope. Every attempt is gateway traffic that keeps an idle-exit gateway awake. */
const MAX_REFUSED_PLUGIN_DIALS = 5

/** What a plugin socket dials: a URL, a subprotocol-authenticated dial, null to stay on polling,
 *  or main's named refusal. */
type PluginSocketTarget = null | string | { protocols: string[]; url: string } | { refused: 'permission' }

/** The target a plugin socket dials, or null to stay on polling. A local Electron gateway
 *  (`authMode: 'native'`) mints a one-use URL whose native grant rides a header — minted for
 *  `profile`, the profile that serves the plugin, which is not necessarily the chat's; the
 *  browser Webapp (`!hostHas('urlTokenAuth')`) mints a single-use scoped ticket carried via
 *  subprotocol (never in the URL); OAuth remotes in native Electron resolve null (polling
 *  fallback). */
async function pluginSocketUrl(
  connection: HermesConnection,
  pluginId: string,
  suffix: string,
  profile: null | string
): Promise<PluginSocketTarget> {
  if (connection.authMode === 'native' || !hostHas('urlTokenAuth')) {
    const mint = window.hermesDesktop.getPluginWsUrl

    // An IPC round-trip (Electron) or same-origin ticket mint (Webapp) with no deadline of its
    // own, bounded like activeConnection().
    return mint
      ? withTimeout(
          mint({ connectionId: getApiRequestConnection(), path: suffix, pluginId, profile }),
          RECONNECT_ATTEMPT_TIMEOUT_MS,
          `Timed out preparing plugin socket "${pluginId}"`
        )
      : null
  }

  if (connection.authMode === 'oauth') {
    return null
  }

  const base = connection.baseUrl.replace(/^http/, 'ws')
  const join = suffix.includes('?') ? '&' : '?'

  return `${base}/api/plugins/${pluginId}${suffix}${join}token=${encodeURIComponent(connection.token)}`
}

/** The profile a plugin's socket dials, and the scope key it re-dials on. The
 *  chat's profile when it serves the plugin, otherwise the profile that does
 *  (see `servingProfileFor`); null when nothing serves it — there is no backend
 *  to dial, and the pane already says so. */
function pluginSocketServing(pluginId: string): null | string {
  const chatProfile = pluginRestOwner?.profile?.trim() || getApiRequestProfile()

  // Before the first serving scan there is no map, so the chat's own profile is
  // the answer — the same dial the socket made before the serving map existed.
  // Only a map that has answered can say "no profile serves it".
  if (!pluginServingMap) {
    return chatProfile
  }

  return servingProfileFor(pluginId, chatProfile)
}

const pluginRequestScopeKey = (pluginId: string) =>
  `${getApiRequestConnection() ?? ''}\n${pluginSocketServing(pluginId) ?? getApiRequestProfile() ?? ''}`

/** The host-owned line a plugin pane shows about where its data comes from. Null
 *  when the chat's own profile serves the plugin (nothing to say). Words only:
 *  the plugin cannot change it, so every pane says the same thing. */
export function pluginServedFromLabel(pluginId: string): null | string {
  const chatProfile = pluginRestOwner?.profile?.trim() || null
  const serving = servingProfileFor(pluginId, chatProfile)

  if (serving === null) {
    return `No profile has the ${pluginId} plugin turned on, so this pane has nothing to read from.`
  }

  if (chatProfile && serving !== chatProfile) {
    return `Served from ${serving}`
  }

  return null
}

/** The plugin WebSocket door — the live twin of `pluginRest`, scoped the same
 *  way: `path` is relative to `/api/plugins/<pluginId>` ('/events' → the
 *  plugin's own event stream), and the dial follows the profile that serves the
 *  plugin, not the chat's, when the chat's profile does not enable it. Nothing
 *  serves it → no dial at all. Token-mode backends auth via the same query
 *  credential the app's own sockets use, a local gateway via the native grant
 *  its REST twin uses; OAuth remotes resolve null (callers keep their polling
 *  fallback — every consumer must have one anyway, since a socket can drop).
 *
 *  Auto-reconnects with capped backoff until disposed. A dial that never opens,
 *  or a connection descriptor or grant that can't be resolved yet, keeps
 *  retrying: the browser cannot tell a refused upgrade from a gateway that is
 *  restarting, draining or being re-ensured. It stops after
 *  MAX_REFUSED_PLUGIN_DIALS refusals in a row that do not clear by themselves:
 *  main refusing the grant mint for a permission reason, or a server that
 *  accepts and closes at once. A connection or serving-profile change drops a
 *  dial still resolving for the old scope, closes a socket bound to it, resets
 *  the count and dials for the new scope. */
export function pluginSocket(pluginId: string, path: string, onMessage: (data: unknown) => void): () => void {
  const suffix = pluginPathSuffix('pluginSocket', path)

  let socket: null | WebSocket = null
  let disposed = false
  let attempt = 0
  let refused = 0
  let scope = pluginRequestScopeKey(pluginId)
  // Bumped on every connection or profile change. A lookup, backoff timer or socket started under an
  // older generation belongs to another scope: its result is dropped and never counts as a refusal.
  let generation = 0

  const retry = (dial: number, refusal: boolean) => {
    if (disposed || dial !== generation) {
      return
    }

    refused = refusal ? refused + 1 : refused

    if (refused >= MAX_REFUSED_PLUGIN_DIALS) {
      return
    }

    // Full-jitter exponential backoff: same rationale as the gateway
    // socket reconnect loops — an immediate-retry loop across many
    // desktop clients floods the gateway with connection attempts
    // during a restart.
    window.setTimeout(() => {
      if (dial === generation) {
        void connect()
      }
    }, reconnectBackoffDelayMs(attempt, { baseDelayMs: 500, capMs: 30_000 }))
    attempt += 1
  }

  const connect = async () => {
    const dial = generation
    const stale = () => disposed || dial !== generation

    // No bridge: stay on the polling fallback.
    if (!window.hermesDesktop?.getConnection) {
      return
    }

    // Nothing serves this plugin: there is no backend to dial. The pane shows
    // the host-owned "no profile has it" line instead of a socket that 404s.
    // Only a serving map that has answered can say so; before the scan the chat's
    // own profile is the dial, exactly as it was before the map existed.
    const serving = pluginSocketServing(pluginId)

    if (serving === null && pluginServingMap !== null) {
      return
    }

    let connection: HermesConnection

    try {
      connection = await activeConnection(serving ?? undefined)
    } catch {
      // The descriptor can't be resolved yet or the lookup timed out (gateway starting, draining,
      // or re-ensured after a stale ticket): a connection failure, like a dial that never opened.
      return retry(dial, false)
    }

    if (stale() || !connection) {
      return
    }

    let target: PluginSocketTarget

    try {
      target = await pluginSocketUrl(connection, pluginId, suffix, serving)
    } catch {
      // The local mint or ticket request failed or timed out (owner away, re-ensuring): a connection failure.
      return retry(dial, false)
    }

    if (stale() || !target) {
      return
    }

    if (typeof target === 'object' && 'refused' in target) {
      return retry(dial, true)
    }

    const current = typeof target === 'string' ? new WebSocket(target) : new WebSocket(target.url, target.protocols)
    socket = current
    let openedAt: null | number = null

    current.onopen = () => {
      openedAt = Date.now()
    }

    current.onmessage = event => {
      if (stale()) {
        return
      }

      attempt = 0

      try {
        onMessage(JSON.parse(String(event.data)))
      } catch {
        // Non-JSON frame — plugin streams are JSON by contract; skip it.
      }
    }

    current.onclose = () => {
      if (socket === current) {
        socket = null
      }

      if (stale()) {
        return
      }

      // Only a socket that stayed up resets the ladder. An accept-then-close server
      // (Kanban on an archived board) is up and answering, so it counts as a refusal.
      if (isStableOpen(openedAt)) {
        attempt = 0
        refused = 0
      }

      retry(dial, openedAt !== null && !isStableOpen(openedAt))
    }
  }

  // Another connection, or a different profile serving the plugin (the chat changed, or the
  // reconcile answered): another gateway or another consent. A socket bound to the old scope
  // would show that profile's stream in this view: close it, and dial for the new scope with a
  // fresh count.
  const rescope = () => {
    const next = pluginRequestScopeKey(pluginId)

    if (next === scope || disposed) {
      return
    }

    scope = next
    generation += 1
    attempt = 0
    refused = 0
    const old = socket
    socket = null
    old?.close()
    void connect()
  }

  const unlisten = $apiRequestScope.listen(rescope)
  // The serving map lands after the first inventory sweep: a pane mounted before it
  // knew who serves the plugin must redial the profile that does.
  const unlistenServing = subscribePluginServingMap(rescope)

  void connect()

  return () => {
    disposed = true
    unlisten()
    unlistenServing()
    socket?.close()
  }
}
