// Call-pane doors: start/stop the focused chat's voice conversation, hear when
// her reply audio starts and ends, and hold a camera frame in memory for the
// next turn. An unknown pane profile is refused. Only the focused chat's
// own profile tab may drive that chat.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getPluginRestOwner } from '@/api/plugins'
import {
  onComposerVoiceCallTargetRequest,
  onComposerVoiceStartRequest,
  onComposerVoiceStopRequest,
  onComposerVoiceSubmitLineRequest,
  requestComposerVoiceStart,
  requestComposerVoiceStop
} from '@/app/chat/composer/focus'
import {
  applyVoiceStart,
  applyVoiceStop,
  requireVoiceSubmitLineText,
  resetSpokenRepliesCallArmForTests
} from '@/app/chat/composer/hooks/voice-call-door'
import type { VoiceSubmitLineReply } from '@/app/chat/composer/hooks/voice-call-door'
import { resetVoiceCallScopeForTests } from '@/app/chat/composer/hooks/voice-call-scope'
import { publishVoiceConversation, resetVoiceConversations } from '@/store/voice-conversation'
import {
  clearVoiceEnvelope,
  publishVoiceEnvelope,
  resetVoiceEnvelope,
  type VoicePlaybackEnvelope
} from '@/store/voice-playback'
import { $autoSpeakReplies, setAutoSpeakReplies } from '@/store/voice-prefs'

import { resolveComposerAddress } from './composer'
import { callPaneProfile, setCallPaneProfile } from './pane-profile'
import { createPromptHost, flushPrivacyFrames, resetPrivacyFrames } from './prompt'
import { createVoiceHost } from './voice'

vi.mock('@/api/plugins', () => ({
  getPluginRestOwner: vi.fn(() => ({ connectionId: 'conn-1', profile: 'solara' }))
}))

vi.mock('./composer', () => ({
  resolveComposerAddress: vi.fn(() => ({ ids: ['stored-solara'], stored: 'stored-solara', target: 'main' }))
}))

const track: VoicePlaybackEnvelope = {
  durationMs: 800,
  fps: 25,
  rms: [0, 0.4, 0],
  startedAtMs: 1_790_000_000_000
}

const request = vi.fn()
const voice = createVoiceHost(request)
const prompt = createPromptHost()
const unsubs: Array<() => void> = []

beforeEach(() => {
  resetVoiceEnvelope()
  resetVoiceConversations()
  resetPrivacyFrames()
  resetSpokenRepliesCallArmForTests()
  resetVoiceCallScopeForTests()
  void setAutoSpeakReplies(false)
  setCallPaneProfile(null)
  request.mockReset()
  vi.mocked(getPluginRestOwner).mockReturnValue({ connectionId: 'conn-1', profile: 'solara' })
  vi.mocked(resolveComposerAddress).mockReturnValue({
    ids: ['stored-solara'],
    stored: 'stored-solara',
    target: 'main'
  })
})

afterEach(() => {
  while (unsubs.length) {
    unsubs.pop()?.()
  }

  resetVoiceEnvelope()
  resetVoiceConversations()
  resetPrivacyFrames()
  resetSpokenRepliesCallArmForTests()
  resetVoiceCallScopeForTests()
  void setAutoSpeakReplies(false)
  setCallPaneProfile(null)
})

// A composer's transcript atom, as the call target sees it.
const emptyTranscript = () =>
  ({
    get: () => [],
    listen: () => () => undefined,
    set: () => undefined,
    subscribe: () => () => undefined
  }) as never

// The composer hands its spoken path over when the call starts; the door keeps
// it after the surface unmounts (#/call).
function handOverCallTarget(
  target: 'main' | (string & {}),
  submitLine: (text: string) => Promise<VoiceSubmitLineReply>
) {
  unsubs.push(
    onComposerVoiceCallTargetRequest(target, () => ({
      $messages: emptyTranscript(),
      connectionId: 'conn-1',
      profile: 'solara',
      submitLine,
      target: 'main'
    }))
  )
}

function listenStart(
  target: 'main' | (string & {}),
  handler: () => { active: boolean; alreadyOn?: boolean },
  submitLine: (text: string) => Promise<VoiceSubmitLineReply> = async text => ({
    submitted: true,
    text,
    spokenTurn: true
  })
) {
  unsubs.push(onComposerVoiceStartRequest(target, handler as () => { active: boolean; alreadyOn: boolean }))
  handOverCallTarget(target, submitLine)
}

function listenStop(target: 'main' | (string & {}), handler: () => { active: false }) {
  unsubs.push(onComposerVoiceStopRequest(target, handler))
}

describe('voice.start / voice.stop — the composer mic, not a second recorder', () => {
  it('start while the conversation is already on does not start a second stream', () => {
    const activate = vi.fn()

    expect(applyVoiceStart(true, activate)).toEqual({ active: true, alreadyOn: true })
    expect(activate).not.toHaveBeenCalled()
  })

  it('start while off uses the composer start, and stop uses the composer stop', () => {
    const activate = vi.fn()
    const end = vi.fn()

    expect(applyVoiceStart(false, activate)).toEqual({ active: true, alreadyOn: false })
    expect(activate).toHaveBeenCalledOnce()
    expect(applyVoiceStop(true, end)).toEqual({ active: false })
    expect(end).toHaveBeenCalledOnce()
    expect(applyVoiceStop(false, end)).toEqual({ active: false })
    expect(end).toHaveBeenCalledOnce()
  })

  it('start() asks only the focused composer, and a second start is a no-op reply', async () => {
    let starts = 0

    setCallPaneProfile('solara')
    listenStart('main', () => {
      starts += 1

      return applyVoiceStart(starts > 1, () => undefined)
    })

    await expect(voice.start()).resolves.toMatchObject({ active: true, alreadyOn: false })
    await expect(voice.start()).resolves.toMatchObject({ active: true, alreadyOn: true })
    expect(starts).toBe(2)
    expect(requestComposerVoiceStart).toBeTypeOf('function')
  })

  it('a pane in a different profile tab cannot start or stop this chat', async () => {
    const starts = vi.fn()

    listenStart('main', () => {
      starts()

      return { active: true, alreadyOn: false }
    })
    setCallPaneProfile('darkeyes')

    await expect(voice.start()).rejects.toThrow(/darkeyes/)
    await expect(voice.stop()).rejects.toThrow(/darkeyes/)
    expect(() => voice.state()).toThrow(/darkeyes/)
    expect(starts).not.toHaveBeenCalled()
  })

  it('a pane with no profile cannot start, stop, or read this chat', async () => {
    const starts = vi.fn()

    listenStart('main', () => {
      starts()

      return { active: true, alreadyOn: false }
    })

    await expect(voice.start()).rejects.toThrow(/pane profile is unknown/)
    await expect(voice.stop()).rejects.toThrow(/pane profile is unknown/)
    expect(() => voice.state()).toThrow(/pane profile is unknown/)
    expect(starts).not.toHaveBeenCalled()
  })
})
describe('voice.start / voice.stop — arm spoken replies for the call', () => {
  // Contract (t_a9fbb6fe): host.prompt.submit does not set awaitingSpokenResponseRef
  // and is not spoken by the voice-conversation loop, even when this door has
  // armed spoken replies. Only a voice-submitted turn (STT → conversation
  // submit, or host.voice.submitLine) sets that flag and can be spoken when
  // $autoSpeakReplies is on. The door never writes tts.provider or a voice name.

  it('start arms Read-replies-aloud so a voice-submitted reply can be spoken', async () => {
    setCallPaneProfile('solara')
    await setAutoSpeakReplies(false)
    listenStart('main', () => applyVoiceStart(false, () => undefined))
    listenStop('main', () => applyVoiceStop(true, () => undefined))

    expect($autoSpeakReplies.get()).toBe(false)

    await expect(voice.start()).resolves.toMatchObject({ active: true, alreadyOn: false })
    expect($autoSpeakReplies.get()).toBe(true)

    // Voice-submitted path: conversation loop reads $autoSpeakReplies and
    // speaks when awaitingSpokenResponseRef is set (use-voice-conversation).
    // Arming the switch is what makes the next voice-submitted reply spoken.
  })

  it('stop restores the previous switch value, including the default off', async () => {
    setCallPaneProfile('solara')
    await setAutoSpeakReplies(false)
    listenStart('main', () => applyVoiceStart(false, () => undefined))
    listenStop('main', () => applyVoiceStop(true, () => undefined))

    await voice.start()
    expect($autoSpeakReplies.get()).toBe(true)

    await expect(voice.stop()).resolves.toEqual({ active: false })
    expect($autoSpeakReplies.get()).toBe(false)
  })

  it('stop restores a prior on switch after the call', async () => {
    setCallPaneProfile('solara')
    await setAutoSpeakReplies(true)
    listenStart('main', () => applyVoiceStart(false, () => undefined))
    listenStop('main', () => applyVoiceStop(true, () => undefined))

    await voice.start()
    expect($autoSpeakReplies.get()).toBe(true)

    await voice.stop()
    expect($autoSpeakReplies.get()).toBe(true)
  })

  it('a nested start keeps the first previous; one stop restores it', async () => {
    setCallPaneProfile('solara')
    await setAutoSpeakReplies(false)
    let starts = 0

    listenStart('main', () => {
      starts += 1

      return applyVoiceStart(starts > 1, () => undefined)
    })
    listenStop('main', () => applyVoiceStop(true, () => undefined))

    await voice.start()
    await voice.start()
    expect($autoSpeakReplies.get()).toBe(true)

    await voice.stop()
    expect($autoSpeakReplies.get()).toBe(false)
  })

  it('states the prompt.submit contract: not spoken through this door', () => {
    // Documented contract for Aurora / call pane (t_a9fbb6fe):
    // host.prompt.submit is a normal turn. It does not set
    // awaitingSpokenResponseRef. Even with spoken replies armed, that path
    // is not spoken by the voice-conversation loop. The pane must not guess
    // otherwise. Voice-submitted turns only.
    expect(typeof voice.start).toBe('function')
    expect(typeof voice.stop).toBe('function')
    // No tts.provider / voice name on the door surface.
    expect(voice).not.toHaveProperty('tts')
    expect(voice).not.toHaveProperty('provider')
    expect(voice).not.toHaveProperty('voiceName')
  })

  it('refuses arming when the pane cannot drive (fail closed)', async () => {
    await setAutoSpeakReplies(false)
    listenStart('main', () => applyVoiceStart(false, () => undefined))
    setCallPaneProfile('darkeyes')

    await expect(voice.start()).rejects.toThrow(/darkeyes/)
    expect($autoSpeakReplies.get()).toBe(false)
  })
})

describe('voice.submitLine — scripted line is a spoken turn (t_6edacb30, t_8815af75)', () => {
  // Negative case first: blank text fails loud and does not mark a turn.
  it('empty or blank text fails loud and does not mark a turn submitted', async () => {
    const submits = vi.fn()

    setCallPaneProfile('solara')
    unsubs.push(
      onComposerVoiceSubmitLineRequest('main', text => {
        submits(text)

        return { submitted: true, text, spokenTurn: true }
      })
    )

    await expect(voice.submitLine('')).rejects.toThrow(/needs text/)
    await expect(voice.submitLine('   ')).rejects.toThrow(/needs text/)
    await expect(voice.submitLine('\n\t')).rejects.toThrow(/needs text/)
    expect(submits).not.toHaveBeenCalled()
  })

  it('requireVoiceSubmitLineText rejects blank before any bus hop', () => {
    expect(() => requireVoiceSubmitLineText('')).toThrow(/needs text/)
    expect(() => requireVoiceSubmitLineText('  ')).toThrow(/needs text/)
    expect(() => requireVoiceSubmitLineText(null)).toThrow(/needs text/)
    expect(requireVoiceSubmitLineText('  hello  ')).toBe('hello')
  })

  it('no call started fails loud with "start the call first" (t_8815af75)', async () => {
    setCallPaneProfile('solara')
    // No call: no composer handed a submit target over.

    await expect(voice.submitLine('hi there')).rejects.toThrow(/start the call first/)
  })

  it('after stop the line refuses again: the target was released (t_8815af75)', async () => {
    const submits = vi.fn()

    setCallPaneProfile('solara')
    listenStart(
      'main',
      () => applyVoiceStart(false, () => undefined),
      async text => {
        submits(text)

        return { submitted: true, text, spokenTurn: true }
      }
    )
    listenStop('main', () => applyVoiceStop(true, () => undefined))

    await voice.start()
    await voice.stop()

    await expect(voice.submitLine('hi there')).rejects.toThrow(/start the call first/)
    expect(submits).not.toHaveBeenCalled()
  })

  it('the call target outlives the composer: the line lands with no composer mounted (t_8815af75)', async () => {
    const seen: string[] = []

    setCallPaneProfile('solara')
    // The composer answers start and hands its spoken path over; then the pane
    // routes to #/call and that composer unmounts (its bus listener goes away).
    listenStart(
      'main',
      () => applyVoiceStart(false, () => undefined),
      async text => {
        seen.push(text)

        return { submitted: true, text, spokenTurn: true }
      }
    )
    await voice.start()

    await expect(voice.submitLine('  hello from the call  ')).resolves.toEqual({
      submitted: true,
      text: 'hello from the call',
      spokenTurn: true
    })
    expect(seen).toEqual(['hello from the call'])
  })

  it('the same tick: start, route change while it settles, then the line (t_8815af75)', async () => {
    const seen: string[] = []

    setCallPaneProfile('solara')
    listenStart(
      'main',
      () => applyVoiceStart(false, () => undefined),
      async text => {
        seen.push(text)

        return { submitted: true, text, spokenTurn: true }
      }
    )

    // The plugin does not wait for the route to settle: it starts the call and
    // the pane swaps to #/call in the same tick, then speaks its first line.
    const started = voice.start()
    const line = voice.submitLine('first line')

    await started
    await expect(line).resolves.toMatchObject({ spokenTurn: true })
    expect(seen).toEqual(['first line'])
  })

  it('a failed call reply is not reported as a spoken turn', async () => {
    setCallPaneProfile('solara')
    listenStart(
      'main',
      () => applyVoiceStart(false, () => undefined),
      async () => {
        throw new Error('composer refused the line')
      }
    )

    await voice.start()

    await expect(voice.submitLine('hi there')).rejects.toThrow(/composer refused/)
  })

  // A call whose composer never answered: start already failed, so a line is
  // refused rather than falling back to a prompt submit.
  it('a start with no composer handing a target fails loud, and no line pretends to be spoken', async () => {
    const submits = vi.fn()

    setCallPaneProfile('solara')
    unsubs.push(onComposerVoiceStartRequest('main', () => applyVoiceStart(false, () => undefined)))
    unsubs.push(
      onComposerVoiceSubmitLineRequest('main', text => {
        submits(text)

        return { submitted: true, text, spokenTurn: true }
      })
    )

    await expect(voice.start()).rejects.toThrow(/call target/)
    await expect(voice.submitLine('hi there')).rejects.toThrow(/start the call first/)
    expect(submits).not.toHaveBeenCalled()
  })

  it('a pane in a different profile tab cannot submit a line to this chat', async () => {
    const submits = vi.fn()

    listenStart(
      'main',
      () => applyVoiceStart(false, () => undefined),
      async text => {
        submits(text)

        return { submitted: true, text, spokenTurn: true }
      }
    )
    setCallPaneProfile('darkeyes')

    await expect(voice.submitLine('hi there')).rejects.toThrow(/darkeyes/)
    expect(submits).not.toHaveBeenCalled()
  })

  it('a pane with no profile cannot submit a line', async () => {
    const submits = vi.fn()

    listenStart(
      'main',
      () => applyVoiceStart(false, () => undefined),
      async text => {
        submits(text)

        return { submitted: true, text, spokenTurn: true }
      }
    )

    await expect(voice.submitLine('hi there')).rejects.toThrow(/pane profile is unknown/)
    expect(submits).not.toHaveBeenCalled()
  })

  it('does not invent a TTS provider, voice name, or private speak request', () => {
    expect(typeof voice.submitLine).toBe('function')
    expect(voice).not.toHaveProperty('tts')
    expect(voice).not.toHaveProperty('provider')
    expect(voice).not.toHaveProperty('voiceName')
    expect(voice).not.toHaveProperty('speak')
  })
})

describe('voice reply audio', () => {
  it('emits start when her reply audio begins and end when it stops', () => {
    const events: string[] = []

    setCallPaneProfile('solara')

    const stop = voice.subscribeReplyAudio(event => {
      events.push(event.phase)

      if (event.phase === 'start') {
        expect(event.envelope).toEqual(track)
      }
    })

    publishVoiceEnvelope(track)
    clearVoiceEnvelope()
    stop()

    expect(events).toEqual(['start', 'end'])
  })

  it('does not emit this chat audio to a pane in another profile tab', () => {
    const events: string[] = []

    setCallPaneProfile('darkeyes')

    const stop = voice.subscribeReplyAudio(event => events.push(event.phase))

    publishVoiceEnvelope(track)
    clearVoiceEnvelope()
    stop()

    expect(events).toEqual([])
  })

  it('does not emit this chat audio when the pane profile is unknown', () => {
    const events: string[] = []
    const stop = voice.subscribeReplyAudio(event => events.push(event.phase))

    publishVoiceEnvelope(track)
    clearVoiceEnvelope()
    stop()

    expect(events).toEqual([])
    expect(callPaneProfile()).toBeNull()
  })
})

describe('voice.state', () => {
  it('reads the focused chat conversation and nothing else', () => {
    setCallPaneProfile('solara')
    publishVoiceConversation({
      active: true,
      muted: false,
      sessionId: 'run-solara',
      status: 'listening',
      storedSessionId: 'stored-solara',
      target: 'main'
    })
    publishVoiceConversation({
      active: true,
      muted: false,
      sessionId: 'run-dark',
      status: 'speaking',
      storedSessionId: 'stored-dark',
      target: 'tile:stored-dark'
    })

    expect(voice.state()).toMatchObject({ storedSessionId: 'stored-solara', status: 'listening' })
  })
})

describe('prompt.attachImage — memory only, privacy path', () => {
  it('a frame that staged nowhere is reported, never flushed as if it rode', async () => {
    setCallPaneProfile('solara')

    await prompt.attachImage(new Blob([Uint8Array.from([1, 2, 3, 4])], { type: 'image/jpeg' }))
    request.mockResolvedValue({ attached: true, path: '', privacy: true })

    await expect(flushPrivacyFrames('stored-solara', request)).rejects.toThrow(/staged no path/)
  })

  it('holds the blob and flushes it on the next turn as a privacy image', async () => {
    setCallPaneProfile('solara')

    const blob = new Blob([Uint8Array.from([1, 2, 3, 4])], { type: 'image/jpeg' })

    await expect(prompt.attachImage(blob)).resolves.toEqual({ held: true, bytes: 4 })
    request.mockResolvedValue({ attached: true, path: '/cache/images/privacy_abc.jpg', privacy: true })

    await expect(flushPrivacyFrames('stored-solara', request)).resolves.toEqual(['/cache/images/privacy_abc.jpg'])

    expect(request).toHaveBeenCalledWith(
      'image.attach_bytes',
      expect.objectContaining({ privacy: true, session_id: 'stored-solara' })
    )
    const params = request.mock.calls[0][1] as { content_base64: string }

    expect(params.content_base64).toBe(btoa(String.fromCharCode(1, 2, 3, 4)))
  })

  it('a pane in a different profile tab cannot attach a frame to this chat', async () => {
    setCallPaneProfile('darkeyes')

    await expect(prompt.attachImage(new Blob([new Uint8Array(2)]))).rejects.toThrow(/darkeyes/)
    await flushPrivacyFrames('stored-solara', request)
    expect(request).not.toHaveBeenCalled()
  })

  it('a pane with no profile cannot attach a frame to this chat', async () => {
    await expect(prompt.attachImage(new Blob([new Uint8Array(2)]))).rejects.toThrow(/pane profile is unknown/)
    await flushPrivacyFrames('stored-solara', request)
    expect(request).not.toHaveBeenCalled()
  })
})

describe('composer voice bus', () => {
  it('stop is addressed to one composer', async () => {
    listenStop('tile:other', () => ({ active: false }))

    await expect(requestComposerVoiceStop('main')).resolves.toBeNull()
  })
})
