// Call-pane doors: start/stop the focused chat's voice conversation, hear when
// her reply audio starts and ends, and hold a camera frame in memory for the
// next turn. An unknown pane profile is refused. Only the focused chat's
// own profile tab may drive that chat.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getPluginRestOwner } from '@/api/plugins'
import {
  onComposerVoiceStartRequest,
  onComposerVoiceStopRequest,
  requestComposerVoiceStart,
  requestComposerVoiceStop
} from '@/app/chat/composer/focus'
import { applyVoiceStart, applyVoiceStop } from '@/app/chat/composer/hooks/voice-call-door'
import { publishVoiceConversation, resetVoiceConversations } from '@/store/voice-conversation'
import {
  clearVoiceEnvelope,
  publishVoiceEnvelope,
  resetVoiceEnvelope,
  type VoicePlaybackEnvelope
} from '@/store/voice-playback'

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

beforeEach(() => {
  resetVoiceEnvelope()
  resetVoiceConversations()
  resetPrivacyFrames()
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
  resetVoiceEnvelope()
  resetVoiceConversations()
  resetPrivacyFrames()
  setCallPaneProfile(null)
})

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
    onComposerVoiceStartRequest('main', () => {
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

    onComposerVoiceStartRequest('main', () => {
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

    onComposerVoiceStartRequest('main', () => {
      starts()

      return { active: true, alreadyOn: false }
    })

    await expect(voice.start()).rejects.toThrow(/pane profile is unknown/)
    await expect(voice.stop()).rejects.toThrow(/pane profile is unknown/)
    expect(() => voice.state()).toThrow(/pane profile is unknown/)
    expect(starts).not.toHaveBeenCalled()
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
  it('holds the blob and flushes it on the next turn as a privacy image', async () => {
    setCallPaneProfile('solara')

    const blob = new Blob([Uint8Array.from([1, 2, 3, 4])], { type: 'image/jpeg' })

    await expect(prompt.attachImage(blob)).resolves.toEqual({ held: true, bytes: 4 })
    request.mockResolvedValue({ attached: true, path: '', privacy: true })

    await flushPrivacyFrames('stored-solara', request)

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
    onComposerVoiceStopRequest('tile:other', () => ({ active: false }))

    await expect(requestComposerVoiceStop('main')).resolves.toBeNull()
  })
})
