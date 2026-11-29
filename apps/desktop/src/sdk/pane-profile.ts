/**
 * Which profile tab the call pane is sitting in.
 *
 * The desktop host arms this from the chat the pane renders (its owner), not
 * from the window's gateway profile. An unknown owner is refused. Only that
 * chat's own profile may drive it. A pane bound to another profile's tab is
 * refused.
 */

type PaneTab = {
  get: () => string
  subscribe: (listener: (value: string) => void) => () => void
}

let paneProfile: null | string = null

export function setCallPaneProfile(profile: null | string): void {
  const trimmed = typeof profile === 'string' ? profile.trim() : ''

  paneProfile = trimmed.length > 0 ? trimmed : null
}

export function callPaneProfile(): null | string {
  return paneProfile
}

/** The host calls this once. Later tab changes keep the guard in step. */
export function bindCallPaneTab(tab: PaneTab): () => void {
  const apply = (value: string) => setCallPaneProfile(value)

  apply(tab.get())

  return tab.subscribe(apply)
}

function ownerKey(ownerProfile: null | string): string {
  return typeof ownerProfile === 'string' ? ownerProfile.trim() : ''
}

export function paneMayDrive(ownerProfile: null | string): boolean {
  const owner = ownerKey(ownerProfile)

  return Boolean(paneProfile && owner && paneProfile === owner)
}

export function assertPaneMayDrive(ownerProfile: null | string, door: string): void {
  const owner = ownerKey(ownerProfile)

  if (!owner) {
    throw new Error(`${door} needs a focused chat`)
  }

  if (!paneProfile) {
    throw new Error(`${door} refused: pane profile is unknown`)
  }

  if (paneProfile !== owner) {
    throw new Error(`${door} refused: pane is in ${paneProfile}, focused chat is ${owner}`)
  }
}
