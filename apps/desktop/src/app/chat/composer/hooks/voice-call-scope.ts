/**
 * The call-scoped voice target (t_8815af75).
 *
 * `host.voice.start` is answered by a mounted chat composer, and the call pane
 * then routes to `#/call`, where no composer is mounted at all. The composer
 * focus bus has nobody to hand a scripted line to there, so `submitLine` used
 * to fail loud with "no composer answered". A call now owns its submit target
 * here instead: the composer hands one detached submitter over at `start`, the
 * voice door keeps it across the route change, and `stop` releases it. Nothing
 * in this module reads a route or a DOM surface.
 *
 * The reply speech bridge is the same rule read the other way. The loop that
 * normally speaks her answer lives in the composer, so while the call's
 * composer is off screen this module speaks the reply itself — the same
 * `playSpeechText` the read-aloud loop uses — and it stays silent while any
 * composer for the call is mounted, so a call never speaks with two voices.
 */
import type { ChatMessage } from '@/lib/chat-messages'
import { chatMessageText } from '@/lib/chat-messages'
import { playSpeechText } from '@/lib/voice-playback'

import type { ComposerTarget, ComposerVoiceCallTarget } from '../focus'

export interface VoiceCallScope extends ComposerVoiceCallTarget {
  /** True while a composer for `target` is mounted and can speak for itself. */
  composerMounted: boolean
  /** Assistant messages this call has already spoken (or deliberately left to
   *  the composer). Ids only, so a re-render cannot speak one twice. */
  spoken: Set<string>
  /** Stops the reply subscription (set by {@link openVoiceCallScope}). */
  unsubscribe: (() => void) | null
}

let scope: VoiceCallScope | null = null

/** The `start` in flight, if any. A line spoken in the same tick as `start`
 *  waits for this call to open rather than refusing a call that is already on. */
let pendingStart: null | Promise<unknown> = null

/** Record a call start so a line sent before it settles can wait for it. */
export const trackVoiceCallStart = (opening: Promise<unknown>) => {
  pendingStart = opening

  void opening
    .catch(() => undefined)
    .finally(() => {
      if (pendingStart === opening) {
        pendingStart = null
      }
    })
}

export const pendingVoiceCallStart = (): null | Promise<unknown> => pendingStart

const assistantMessages = (messages: ChatMessage[]): ChatMessage[] =>
  messages.filter(message => message.role === 'assistant' && !message.hidden)

const speakNewReplies = () => {
  const current = scope

  if (!current) {
    return
  }

  for (const message of assistantMessages(current.$messages.get())) {
    if (current.spoken.has(message.id)) {
      continue
    }

    // A mounted composer runs the conversation loop and speaks this reply
    // itself.
    if (current.composerMounted) {
      current.spoken.add(message.id)

      continue
    }

    // A streaming row is spoken once it settles, and not marked until then.
    if (message.pending) {
      continue
    }

    current.spoken.add(message.id)

    const text = chatMessageText(message).trim()

    if (!text) {
      continue
    }

    void playSpeechText(text, {
      connectionId: current.connectionId,
      messageId: message.id,
      profile: current.profile,
      source: 'voice-conversation'
    }).catch(() => undefined)
  }
}

/** Open the call's scope and arm reply speech. Called by the voice door at
 *  `start`, once the composer has handed its submit target over. Any earlier
 *  call is released first: one window holds one call at a time. */
export const openVoiceCallScope = (next: ComposerVoiceCallTarget) => {
  closeVoiceCallScope()

  const opened: VoiceCallScope = {
    ...next,
    composerMounted: true,
    spoken: new Set(assistantMessages(next.$messages.get()).map(message => message.id)),
    unsubscribe: null
  }

  opened.unsubscribe = next.$messages.subscribe(() => speakNewReplies())
  scope = opened
}

/** Release the call's scope. Called by the voice door at `stop`, and safe to
 *  call twice: a stopped call has no submit target left to claim. */
export const closeVoiceCallScope = () => {
  scope?.unsubscribe?.()
  scope = null
}

export const currentVoiceCallScope = (): VoiceCallScope | null => scope

/** Track whether the call's composer is on screen. While it is, the composer
 *  speaks her replies; once it unmounts (`#/call`) this bridge does. */
export const markVoiceCallSurface = (target: ComposerTarget, mounted: boolean) => {
  if (scope?.target === target) {
    scope.composerMounted = mounted
  }
}

/** Tests only: drop every call back to "no call started". */
export const resetVoiceCallScopeForTests = () => {
  closeVoiceCallScope()
  pendingStart = null
}
