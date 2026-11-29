/** The profile tab a call pane is rendered in.

 *  Unset means the pane beside the focused chat (it may drive that chat).
 *  A set profile that is not the focused chat's owner cannot drive it. */
let paneProfile: string | null = null

export function setCallPaneProfile(profile: null | string): void {
  const trimmed = typeof profile === 'string' ? profile.trim() : ''

  paneProfile = trimmed || null
}

export function callPaneProfile(): null | string {
  return paneProfile
}

/** Refuse when this pane's tab is a different profile than the focused chat. */
export function assertPaneMayDrive(ownerProfile: null | string, door: string): void {
  if (!ownerProfile) {
    throw new Error(`${door} needs a focused chat`)
  }

  if (paneProfile && paneProfile !== ownerProfile) {
    throw new Error(`${door} refused: pane is in ${paneProfile}, focused chat is ${ownerProfile}`)
  }
}
