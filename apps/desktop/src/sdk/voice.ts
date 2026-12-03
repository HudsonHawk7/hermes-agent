/**
 * THE voice door (#voice-doors): what a desktop plugin can see and do during a
 * voice call, without reaching into a component.
 *
 * Four verbs, one namespace, and every one of them fails closed:
 *
 *  - `conversation(sessionId?)` / `subscribe(fn)` — the call-status light:
 *    `idle` / `listening` / `transcribing` / `thinking` / `speaking`, plus the
 *    mic's muted state. READ-ONLY: the only writer is the composer that owns the
 *    conversation (`store/voice-conversation`), so a plugin cannot invent a
 *    state or make the call screen claim the other side is speaking.
 *  - `toggleMic(sessionId?)` — the mic button. Asks the mounted composer to
 *    toggle and answers with the state it actually reached. There is no
 *    `set(muted)` verb anywhere in this door: a plugin can never force the
 *    microphone open or closed.
 *  - `note(sessionId, text)` — one system line in a live session's transcript
 *    (the "Call ended · 2:14" promise). Always a system line: there is no role
 *    parameter, so a plugin cannot write as the user or as the assistant. The
 *    gateway refuses a caller that does not own the session's transport.
 *  - `playback()` / `subscribePlayback(fn)` — the mouth track of the sentence
 *    playing right now: `{ startedAtMs, durationMs, fps: 25, rms }`, one row per
 *    frame between a closed head and a closed tail. READ-ONLY and cleared the
 *    moment the sentence ends or the playback is stopped, so an avatar can
 *    never draw a stale mouth. There is no setter and no second TTS: it is
 *    derived from the audio that is actually playing.
 *
 * Addressing matches `composerHost`: `null` = the active composer, a session id
 * (stored or runtime) = that session's composer, `'new'` = the fresh draft. An
 * address with no live surface yields `null` — never a broadcast.
 */
import { getPluginRestOwner } from '@/api/plugins'
import {
  activeComposerTarget,
  type ComposerTarget,
  requestComposerVoiceCallTarget,
  requestComposerVoiceMute,
  requestComposerVoiceStart,
  requestComposerVoiceStop
} from '@/app/chat/composer/focus'
import {
  armSpokenRepliesForCall,
  requireVoiceSubmitLineText,
  restoreSpokenRepliesAfterCall
} from '@/app/chat/composer/hooks/voice-call-door'
import {
  closeVoiceCallScope,
  currentVoiceCallScope,
  openVoiceCallScope,
  pendingVoiceCallStart,
  trackVoiceCallStart
} from '@/app/chat/composer/hooks/voice-call-scope'
import { $sessionTiles, requestForOwnedSession } from '@/store/session-states'
import {
  subscribeVoiceConversation,
  type VoiceConversationChange,
  voiceConversationFor,
  voiceConversationForTarget,
  type VoiceConversationSnapshot
} from '@/store/voice-conversation'
import { subscribePlaybackEnvelope, type VoicePlaybackEnvelope, voicePlaybackEnvelope } from '@/store/voice-playback'
import { $autoSpeakReplies, setAutoSpeakReplies } from '@/store/voice-prefs'

import { resolveComposerAddress } from './composer'
import { assertPaneMayDrive, paneMayDrive } from './pane-profile'

export type {
  VoiceConversationChange,
  VoiceConversationSnapshot,
  VoiceConversationStatus
} from '@/store/voice-conversation'
export type { VoicePlaybackEnvelope } from '@/store/voice-playback'

export interface VoiceNoteResult {
  ok: boolean
  session_id: string
}

export interface VoiceToggleMicResult {
  muted: boolean
}

type AmbientRequest = <R>(
  method: string,
  params?: Record<string, unknown>,
  timeoutMs?: number,
  signal?: AbortSignal
) => Promise<R>

/** The transcript RPC carries the LIVE session id; a stored id is translated
 *  through the published snapshot or the tile that holds it. Unknown ids pass
 *  through so the gateway answers `session not found` instead of the door
 *  guessing at a session the caller does not have. */
const runtimeIdForNote = (id: string): string => {
  const published = voiceConversationFor([id])

  if (published?.sessionId) {
    return published.sessionId
  }

  const tile = $sessionTiles.get().find(candidate => candidate.storedSessionId === id)

  return tile?.runtimeId || id
}

/**
 * Open a call on the focused chat's composer. The composer that answers `start`
 * also hands over its submit target, and the call keeps it: `#/call` mounts no
 * composer, so a line sent after the route change has nobody else to claim it
 * (t_8815af75). That target is released by `stop`.
 */
const openVoiceCall = async () => {
  const owner = getPluginRestOwner()

  assertPaneMayDrive(owner?.profile ?? null, 'voice.start')

  const { target } = resolveComposerAddress(null)

  if (target === null) {
    throw new Error('voice.start needs a focused chat')
  }

  const reply = await requestComposerVoiceStart(target as ComposerTarget | 'active')

  if (!reply) {
    throw new Error('voice.start: no composer answered')
  }

  const claimed = requestComposerVoiceCallTarget(target as ComposerTarget | 'active')

  if (!claimed) {
    throw new Error('voice.start: no composer answered with a call target')
  }

  openVoiceCallScope(claimed)

  await armSpokenRepliesForCall(
    () => $autoSpeakReplies.get(),
    enabled => setAutoSpeakReplies(enabled)
  )

  return reply
}

/** Build the door with the caller's ambient gateway request (the `host`
 *  aggregate passes its own `request`, so this module never imports it back). */
export const createVoiceHost = (ambientRequest: AmbientRequest) => ({
  /** The conversation light for one composer, or null when nothing holds it. */
  conversation: (sessionId: null | string = null): null | VoiceConversationSnapshot => {
    const { ids, target } = resolveComposerAddress(sessionId)

    if (ids.length) {
      return voiceConversationFor(ids)
    }

    // null/empty is the active composer — the same surface toggleMic() with no
    // id reaches. Empty ids is not "no conversation". Null only when that
    // surface has not published, or no mounted surface can own the address.
    if (target !== 'active') {
      return null
    }

    return voiceConversationForTarget(activeComposerTarget())
  },

  /** One transcript line (system role, live-only). Resolves with the gateway's
   *  result; rejects when the session's owner cannot be resolved — the same
   *  fail-closed rule every session-scoped RPC follows. */
  note: async (sessionId: null | string, text: string): Promise<VoiceNoteResult> => {
    const id = typeof sessionId === 'string' ? sessionId.trim() : ''
    const line = typeof text === 'string' ? text.trim() : ''

    if (!id) {
      throw new Error('host.voice.note needs a session id')
    }

    if (!line) {
      throw new Error('host.voice.note needs text')
    }

    const runtimeId = runtimeIdForNote(id)

    return requestForOwnedSession<VoiceNoteResult>(runtimeId, ambientRequest, 'session.note', {
      session_id: runtimeId,
      text: line
    })
  },

  /** The mouth track of the sentence playing right now, or null when nothing
   *  is: `{ startedAtMs, durationMs, fps, rms }` with `rms` 0..1 per frame. The
   *  first and last frame are closed, so a sentence always starts and ends with
   *  a shut mouth. Frozen — a plugin cannot rewrite what the user heard. */
  playback: (): null | VoicePlaybackEnvelope => voicePlaybackEnvelope(),

  /** Every playback publish and every clear (sentence end, stop, barge-in), for
   *  an overlay that wants an event instead of a poll. Returns the unsubscribe. */
  subscribePlayback: (listener: (next: null | VoicePlaybackEnvelope) => void): (() => void) =>
    subscribePlaybackEnvelope(listener),

  /** Every conversation publish or clear in this window.
   *  Key a session's light on `change.storedSessionId`, not
   *  `change.snapshot.sessionId`: a clear (session switch or unmount) emits
   *  `{ snapshot: null, storedSessionId }`, and `snapshot === null` means that
   *  light dropped. Filtering on `snapshot.sessionId` keeps the old speaking
   *  light. Returns the unsubscribe. */
  subscribe: (listener: (change: VoiceConversationChange) => void): (() => void) =>
    subscribeVoiceConversation(listener),

  /** Flip one composer's mic and answer with the state it reached; null when no
   *  mounted composer answered (nothing on screen holds that conversation). */
  toggleMic: async (sessionId: null | string = null): Promise<null | VoiceToggleMicResult> => {
    const { target } = resolveComposerAddress(sessionId)

    if (target === null) {
      return null
    }

    return requestComposerVoiceMute(target as ComposerTarget | 'active')
  },

  /** The focused chat's conversation, or null when no composer owns it. */
  state: (): null | VoiceConversationSnapshot => {
    const owner = getPluginRestOwner()

    assertPaneMayDrive(owner?.profile ?? null, 'voice.state')

    const { ids, target } = resolveComposerAddress(null)

    return (
      voiceConversationFor(ids) ?? voiceConversationForTarget(target === 'active' ? activeComposerTarget() : target)
    )
  },

  /** Start the focused chat's voice conversation. Same recorder as the mic
   *  button. Already on is a no-op (`alreadyOn`), not a second stream.
   *  Also arms Read-replies-aloud (`$autoSpeakReplies`) for this call so a
   *  voice-submitted reply can be spoken. Does not write a TTS provider or
   *  voice name. `host.prompt.submit` is not spoken through this door — only
   *  voice-submitted turns (mic STT or `submitLine`; see voice-call-door). */
  start: async () => {
    const opening = openVoiceCall()

    trackVoiceCallStart(opening)

    return opening
  },

  /**
   * Scripted call line as a spoken turn. Same path as the composer mic: arms
   * the speak-loop flag and submits with `voiceTurn: true`. Empty text fails
   * loud and does not mark a turn. Does not set a TTS provider or voice name —
   * `voice.start`'s arm + the existing speak loop are the only speech path.
   *
   * Only the chained (classic) engine can speak a scripted line: the GPT-Live
   * engine speaks what its own voice model delegates back to Hermes, so a line
   * pushed in behind it would be a silent turn. That mode rejects loudly rather
   * than reporting a spoken turn.
   */
  submitLine: async (text: string) => {
    const line = requireVoiceSubmitLineText(text)
    const owner = getPluginRestOwner()

    assertPaneMayDrive(owner?.profile ?? null, 'voice.submitLine')

    // The call's own submit target, claimed once at start. It survives a route
    // change that unmounts every composer (#/call). With no call open there is
    // nothing to claim, so this fails loud rather than falling back to a prompt
    // submit or a stale surface. A line sent in the same tick as start waits for
    // that call to open first.
    if (!currentVoiceCallScope()) {
      const opening = pendingVoiceCallStart()

      if (opening) {
        await opening.catch(() => undefined)
      }
    }

    const call = currentVoiceCallScope()

    if (!call) {
      throw new Error('voice.submitLine: start the call first')
    }

    const reply = await call.submitLine(line)

    if (!reply) {
      throw new Error('voice.submitLine: the call did not answer')
    }

    return reply
  },

  /** Stop the focused chat's voice conversation. Same end path as the mic
   *  button. Restores the Read-replies-aloud switch saved when start armed it
   *  (including the default off). */
  stop: async () => {
    const owner = getPluginRestOwner()

    assertPaneMayDrive(owner?.profile ?? null, 'voice.stop')

    const { target } = resolveComposerAddress(null)

    if (target === null) {
      throw new Error('voice.stop needs a focused chat')
    }

    try {
      const reply = await requestComposerVoiceStop(target as ComposerTarget | 'active')

      if (!reply) {
        throw new Error('voice.stop: no composer answered')
      }

      return reply
    } finally {
      // The call's submit target is released at stop: a later line refuses with
      // "start the call first" (t_8815af75).
      closeVoiceCallScope()
      await restoreSpokenRepliesAfterCall(enabled => setAutoSpeakReplies(enabled))
    }
  },

  /** Her reply audio started or ended. An unknown or other profile tab hears nothing. */
  subscribeReplyAudio: (
    listener: (event: { envelope: null | VoicePlaybackEnvelope; phase: 'end' | 'start' }) => void
  ): (() => void) => {
    let open = false

    return subscribePlaybackEnvelope(next => {
      const owner = getPluginRestOwner()?.profile ?? null

      if (!paneMayDrive(owner)) {
        open = next != null

        return
      }

      if (next) {
        if (open) {
          listener({ envelope: null, phase: 'end' })
        }

        open = true
        listener({ envelope: next, phase: 'start' })

        return
      }

      if (open) {
        open = false
        listener({ envelope: null, phase: 'end' })
      }
    })
  }
})

export type VoiceHost = ReturnType<typeof createVoiceHost>
