import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { $voiceNoiseHintVisible } from '@/store/voice-noise-hint'
import { $bargeInEnabled } from '@/store/voice-prefs'

import type { MicRecording } from './use-mic-recorder'
import { useVoiceConversation } from './use-voice-conversation'

// Behavior contract for the noise guard (card t_d963e584): a noise-only mic
// line must never reach onSubmit (the chat-turn sink), must raise the listening
// hint, and must be logged. A real short answer must still submit.

vi.mock('@/lib/voice-barge-in', () => ({
  monitorSpeechDuringPlayback: () => () => undefined
}))

vi.mock('@/lib/voice-playback', () => ({
  markVoicePlaybackInterrupted: vi.fn(),
  playSpeechText: vi.fn(async () => true),
  startSpeechStream: vi.fn(async () => null),
  stopVoicePlayback: vi.fn(),
  takeVoicePlaybackInterrupted: vi.fn(() => false)
}))

vi.mock('@/lib/thinking-sound', () => ({
  startThinkingSound: vi.fn(),
  stopThinkingSound: vi.fn()
}))

const micHandle = {
  cancel: vi.fn(),
  start: vi.fn(async () => undefined),
  stop: vi.fn<() => Promise<MicRecording | null>>(async () => null)
}

vi.mock('./use-mic-recorder', () => ({
  useMicRecorder: () => ({
    handle: micHandle,
    levelStore: { get: () => 0, listen: () => () => {}, set: () => {} },
    recording: false
  })
}))

vi.mock('@/i18n', () => ({
  useI18n: () => ({
    t: {
      notifications: {
        voice: {
          configureSpeechToText: 'configure STT',
          couldNotStartSession: 'could not start',
          microphoneFailed: 'mic failed',
          playbackFailed: 'playback failed',
          transcriptionFailed: 'transcription failed',
          unavailable: 'unavailable'
        }
      }
    }
  })
}))

vi.mock('@/store/notifications', () => ({
  notify: vi.fn(),
  notifyError: vi.fn()
}))

/** One mic turn whose transcript is `line`. Returns the submitted turns. */
async function speakOnce(line: string) {
  const onSubmit = vi.fn<(text: string) => Promise<void>>(async () => undefined)
  const onTranscribeAudio = vi.fn(async () => line)

  const hook = renderHook(() =>
    useVoiceConversation({
      busy: false,
      consumePendingResponse: vi.fn(),
      enabled: true,
      onInterrupt: vi.fn(),
      onStopWord: vi.fn(),
      onSubmit,
      onTranscribeAudio,
      pendingResponse: () => null
    })
  )

  await act(async () => {
    await hook.result.current.start()
  })
  await waitFor(() => expect(hook.result.current.status).toBe('listening'))

  micHandle.stop.mockResolvedValueOnce({
    audio: new Blob(['q'], { type: 'audio/webm' }),
    durationMs: 900,
    heardSpeech: true
  })

  await act(async () => {
    hook.result.current.stopTurn()
  })

  await waitFor(() => expect(onTranscribeAudio).toHaveBeenCalled())
  await act(async () => {
    await new Promise(resolve => setTimeout(resolve, 20))
  })

  return { hook, onSubmit }
}

describe('useVoiceConversation noise-only guard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    $bargeInEnabled.set(false)
    $voiceNoiseHintVisible.set(false)
    micHandle.start.mockResolvedValue(undefined)
    micHandle.stop.mockResolvedValue(null)
  })

  afterEach(() => {
    cleanup()
    $bargeInEnabled.set(true)
  })

  it.each([
    'UHHH uHH uHH uHH uHH uHH',
    'Cough, cough, cough, cough.',
    'I',
    'Oh',
    'Um',
    '[Music]',
    '(coughing)'
  ])('never submits a noise-only line as a turn: %s', async line => {
    const { onSubmit } = await speakOnce(line)

    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('shows the listening hint when a noise-only line is dropped', async () => {
    await speakOnce('Um')

    expect($voiceNoiseHintVisible.get()).toBe(true)
  })

  it.each(['yes', 'no', 'okay', 'Solara?', 'Oh no, the kettle is on'])(
    'still submits a real short answer: %s',
    async line => {
      const { onSubmit } = await speakOnce(line)

      expect(onSubmit).toHaveBeenCalledTimes(1)
      expect(onSubmit.mock.calls[0]?.[0] as unknown).toBe(line)
    }
  )
})
