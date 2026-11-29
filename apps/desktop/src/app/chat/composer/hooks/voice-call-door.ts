/** Start/stop decisions for the call-pane voice door.

 *  The composer hook is the only writer. `start` while the mic is already on
 *  does not call activate — that would be a second recorder. */
export function applyVoiceStart(
  active: boolean,
  activate: () => void
): { active: boolean; alreadyOn: boolean } {
  if (active) {
    return { active: true, alreadyOn: true }
  }

  activate()

  return { active: true, alreadyOn: false }
}

/** Stop uses the same end path as the mic button. Already off is a no-op. */
export function applyVoiceStop(active: boolean, end: () => void): { active: false } {
  if (active) {
    end()
  }

  return { active: false }
}
