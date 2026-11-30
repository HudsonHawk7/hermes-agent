/** Start/stop decisions for the call-pane voice door.
 *
 *  The composer hook is the only writer. `start` while the mic is already on
 *  does not call activate — that would be a second recorder.
 *
 *  Spoken replies (Read-replies-aloud / `$autoSpeakReplies`) arm for the call
 *  on start and restore the previous switch value on stop. The door never
 *  writes a TTS provider or voice name. A missing door is an error — there is
 *  no pretend spoken path.
 *
 *  Contract for `host.prompt.submit`: it does not set `awaitingSpokenResponseRef`
 *  and is not spoken by the voice-conversation loop, even when this door has
 *  armed spoken replies. Only a voice-submitted turn (conversation loop STT
 *  → submit, or `host.voice.submitLine`) sets that flag and can be spoken when
 *  the switch is on. The door never invents a TTS provider, voice name, or a
 *  private speak request — the existing speak loop is the only speech path.
 */

/** Previous Read-replies-aloud value held while a call has armed spoken replies.
 *  `null` means the call has not armed (or already restored). */
let spokenRepliesPrevious: boolean | null = null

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

/**
 * Arm Read-replies-aloud for this call. Saves the previous switch once (first
 * arm wins) and turns the switch on. Nested start does not overwrite the saved
 * value.
 */
export async function armSpokenRepliesForCall(
  getAutoSpeak: () => boolean,
  setAutoSpeak: (enabled: boolean) => void | Promise<void>
): Promise<{ armed: true; previous: boolean }> {
  if (spokenRepliesPrevious === null) {
    spokenRepliesPrevious = getAutoSpeak()
  }

  const previous = spokenRepliesPrevious

  if (!getAutoSpeak()) {
    await setAutoSpeak(true)
  }

  return { armed: true, previous }
}

/**
 * Restore the switch saved by `armSpokenRepliesForCall`. No-op when never
 * armed. Clears the arm slot so a later call can save a fresh previous.
 */
export async function restoreSpokenRepliesAfterCall(
  setAutoSpeak: (enabled: boolean) => void | Promise<void>
): Promise<{ restored: boolean | null }> {
  if (spokenRepliesPrevious === null) {
    return { restored: null }
  }

  const previous = spokenRepliesPrevious
  spokenRepliesPrevious = null
  await setAutoSpeak(previous)

  return { restored: previous }
}

/** True while a call has armed spoken replies and has not yet restored. */
export function spokenRepliesCallArmed(): boolean {
  return spokenRepliesPrevious !== null
}

/** Test-only: clear the arm slot without touching the switch. */
export function resetSpokenRepliesCallArmForTests(): void {
  spokenRepliesPrevious = null
}

/**
 * Scripted call line text for `host.voice.submitLine`.
 *
 * Empty or blank fails loud and does not mark a turn submitted. A real line is
 * trimmed once here so the door, bus, and conversation share one contract.
 */
export function requireVoiceSubmitLineText(text: unknown): string {
  const line = typeof text === 'string' ? text.trim() : ''

  if (!line) {
    throw new Error('host.voice.submitLine needs text')
  }

  return line
}

/** Outcome of a successful scripted voice submit (mic-path parity). */
export interface VoiceSubmitLineReply {
  /** Gateway path recorded this as a voice turn (`voice_turn: true`). */
  submitted: true
  /** Trimmed text that was submitted. */
  text: string
  /**
   * Speak-loop flag was armed (`awaitingSpokenResponseRef`), same as STT →
   * submit. Never true for a failed or blank attempt.
   */
  spokenTurn: true
}
