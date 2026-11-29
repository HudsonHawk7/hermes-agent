import { LOCAL_CONNECTION_ID } from './connection-registry'
import type { DesktopProfileRoute } from './desktop-profile'
import { parseLaunchProfile } from './launch-profile'
import {
  decideDesktopStartProfile,
  type DesktopStartFacts,
  localFixedProfile
} from './start-profile'

export function isRemoteDesktopRoute(route: DesktopProfileRoute): boolean {
  return route.connectionId != null && route.connectionId !== LOCAL_CONNECTION_ID
}

/** The stores the createWindow startup line and startHermes both read. */
export function desktopBootFactsFrom(
  preferences: {
    connectionProfile: (id: string | null) => string | null
    getDefault: () => DesktopProfileRoute | null
    readActive: () => string | null
  },
  argv: readonly string[],
  optsOut: (profile: string) => boolean
): DesktopStartFacts {
  return {
    argvProfile: parseLaunchProfile(argv),
    fixed: preferences.getDefault(),
    launchProfile: preferences.readActive(),
    localLastChat: preferences.connectionProfile(LOCAL_CONNECTION_ID),
    optsOut
  }
}

export type DesktopBootAction =
  | { action: 'connect'; route: DesktopProfileRoute }
  | { action: 'start'; profile: string | null }

/**
 * The createWindow startup choice.
 *
 * A saved local pin is decided here. An opted-out pin is not a connect route,
 * so it never reaches ensureBackend. A remote pin stays a window route. A cold
 * `--profile` wins over the last local chat when startHermes is the boot.
 */
export function desktopBootAction(
  defaultRoute: DesktopProfileRoute | null,
  facts: DesktopStartFacts
): DesktopBootAction {
  const decided = decideDesktopStartProfile({
    ...facts,
    fixed: facts.fixed ?? defaultRoute
  })

  if (defaultRoute && isRemoteDesktopRoute(defaultRoute)) {
    return { action: 'connect', route: defaultRoute }
  }

  if (
    defaultRoute &&
    decided &&
    localFixedProfile(defaultRoute) === decided &&
    !facts.optsOut(decided)
  ) {
    return { action: 'connect', route: defaultRoute }
  }

  return { action: 'start', profile: decided }
}

/**
 * What the startup line runs. `connect` is the ensureBackend door. An opted-out
 * saved pin is not passed to it. `start` receives the profile the boot decided,
 * which is what startHermes must launch.
 */
export function runDesktopBootStartup<T>(
  defaultRoute: DesktopProfileRoute | null,
  facts: DesktopStartFacts,
  connect: (route: DesktopProfileRoute) => T,
  start: (profile: string | null) => T
): T {
  const action = desktopBootAction(defaultRoute, facts)

  if (action.action === 'connect') {
    if (!isRemoteDesktopRoute(action.route) && facts.optsOut(action.route.profile)) {
      return start(decideDesktopStartProfile({ ...facts, fixed: null }))
    }

    return connect(action.route)
  }

  return start(action.profile)
}

/** True when the window's startup dial asked main to apply the start decision. */
export function isWindowBootDial(opts: unknown): boolean {
  return opts != null && typeof opts === 'object' && (opts as { boot?: unknown }).boot === true
}

/**
 * Profile the window startup dial may pass on toward ensureBackend.
 * The renderer still reads the raw saved pin. A boot dial replaces that name
 * with the start decision: an opted-out pin is never the result, and a cold
 * `--profile` wins over that pin. An eligible pin still beats `--profile`.
 * A later switch (boot false) is left alone.
 */
export function windowBootEnsureProfile(
  requested: string | null,
  boot: boolean,
  facts: DesktopStartFacts
): string | null {
  if (!boot) {
    return requested
  }

  return decideDesktopStartProfile(facts)
}
