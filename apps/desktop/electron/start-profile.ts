import path from 'node:path'

import { LOCAL_CONNECTION_ID } from './connection-registry'
import { DESKTOP_PROFILE_NAME_RE, type DesktopProfileRoute } from './desktop-profile'
import { profileOptsOutOfDesktopStartup } from './profile-migration'

/**
 * Which profile a bare desktop boot opens on.
 *
 * Looked first. These already exist; this does not add a second store:
 * - `defaultRoute` / `setDefault` is the explicit fixed route. startHermes
 *   did not read it. createWindow only used it as a window route, and a
 *   null connection id did not restore a profile.
 * - `profile` is the last launch pin. It can be a background primary while
 *   the person was chatting on another profile.
 * - `connectionProfiles.local` is the last profile the local connection was
 *   showing (the last chat on this machine).
 * - Gateways `launchMode` picks a gateway, not a profile. Appearance ▸
 *   General is theme and layout, not a start profile.
 *
 * A fixed local defaultRoute wins over last-used. A cold `--profile` wins over
 * the last local chat. Otherwise the last local chat wins over the launch pin.
 * A profile whose yaml sets desktop_startup false is never chosen. A remote
 * defaultRoute stays a window route; it does not replace this machine's launch
 * profile.
 */
export interface DesktopStartFacts {
  /** Cold `Hermes.exe --profile`. Wins over the last local chat, not over a fixed local pin. */
  argvProfile?: string | null
  fixed: DesktopProfileRoute | null
  launchProfile: string | null
  localLastChat: string | null
  optsOut: (profile: string) => boolean
}

function eligible(name: string | null | undefined, optsOut: (profile: string) => boolean): string | null {
  const profile = typeof name === 'string' ? name.trim() : ''

  if (!profile || optsOut(profile)) {
    return null
  }

  return profile
}

/** A local fixed route is the Settings choice. A remote route is not. */
export function localFixedProfile(fixed: DesktopProfileRoute | null): string | null {
  if (!fixed) {
    return null
  }

  if (fixed.connectionId != null && fixed.connectionId !== LOCAL_CONNECTION_ID) {
    return null
  }

  return fixed.profile
}

export function decideDesktopStartProfile(facts: DesktopStartFacts): string | null {
  const fixed = eligible(localFixedProfile(facts.fixed), facts.optsOut)

  if (fixed) {
    return fixed
  }

  return eligible(facts.argvProfile, facts.optsOut)
    ?? eligible(facts.localLastChat, facts.optsOut)
    ?? eligible(facts.launchProfile, facts.optsOut)
    ?? null
}

export function decideFromPreferences(
  preferences: {
    connectionProfile: (id: string | null) => string | null
    getDefault: () => DesktopProfileRoute | null
    readActive: () => string | null
  },
  optsOut: (profile: string) => boolean
): string | null {
  return decideDesktopStartProfile({
    fixed: preferences.getDefault(),
    launchProfile: preferences.readActive(),
    localLastChat: preferences.connectionProfile(LOCAL_CONNECTION_ID),
    optsOut
  })
}

/** Profiles the Settings list may offer. desktop_startup false is excluded. */
export function eligibleStartupProfiles(names: readonly string[], optsOut: (profile: string) => boolean): string[] {
  const seen = new Set<string>()
  const choices: string[] = []

  for (const name of names) {
    const profile = eligible(name, optsOut)

    if (!profile || seen.has(profile)) {
      continue
    }

    seen.add(profile)
    choices.push(profile)
  }

  return choices
}

/** Saved choice the Settings control shows. An opted-out profile is not a choice. */
export function savedStartupChoice(
  fixed: DesktopProfileRoute | null,
  optsOut: (profile: string) => boolean
): string | null {
  if (!fixed || optsOut(fixed.profile)) {
    return null
  }

  return fixed.profile
}

export function profileYamlPath(hermesHome: string, name: string): string {
  if (name === 'default') {
    return path.join(hermesHome, 'profile.yaml')
  }

  return path.join(hermesHome, 'profiles', name, 'profile.yaml')
}

export function listStartupProfileNames(
  hermesHome: string,
  readDir: (dir: string) => Array<{ name: string; isDirectory: () => boolean }>
): string[] {
  const names = ['default']

  try {
    for (const entry of readDir(path.join(hermesHome, 'profiles'))) {
      if (entry.isDirectory() && entry.name !== 'default' && DESKTOP_PROFILE_NAME_RE.test(entry.name)) {
        names.push(entry.name)
      }
    }
  } catch {
    // A missing profiles directory still offers the built-in default profile.
  }

  return names
}

/** Missing yaml may be chosen. A top-level desktop_startup false may not. */
export function profileYamlOptsOut(hermesHome: string, name: string, readFile: (filePath: string) => string): boolean {
  try {
    return profileOptsOutOfDesktopStartup(readFile(profileYamlPath(hermesHome, name)))
  } catch {
    return false
  }
}
