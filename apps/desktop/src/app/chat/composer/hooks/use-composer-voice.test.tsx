import { act, cleanup, renderHook } from '@testing-library/react'
import type * as Nanostores from 'nanostores'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useComposerVoice } from './use-composer-voice'

const mocks = vi.hoisted(() => ({
  callTargetHandlers: [] as Array<() => unknown>,
  clearDraft: vi.fn(),
  conversationSubmits: [] as Array<(text: string) => Promise<void>>,
  /** Engine `voice.voice_chat_mode` selects at call start (null → chained). */
  engineMode: { value: null as null | 'gpt-live' },
  onSubmit: vi.fn(async () => true),
  resetBrowseState: vi.fn(),
  startHandlers: [] as Array<() => unknown>,
  submitLineHandlers: [] as Array<(text: string) => Promise<unknown>>,
  submitScriptedLine: vi.fn(async (text: string) => ({ submitted: true as const, text, spokenTurn: true as const })),
  triggerHaptic: vi.fn()
}))

vi.mock('@nanostores/react', () => ({
  useStore: (store: unknown) => store
}))

// The real `computed` builds a live store; a hook test only needs a readable
// stand-in that evaluates its dependencies on read. Returning the raw function
// (the old mock) crashed every store that builds a real computed store during
// import (interface-mode → layout → preview), so the whole file failed to
// collect.
vi.mock('nanostores', async () => {
  const actual = await vi.importActual<typeof Nanostores>('nanostores')

  const isStore = (dep: unknown) => typeof (dep as { listen?: unknown } | null)?.listen === 'function'

  // The stores mocked below are plain values, which a real `computed` cannot listen to: those
  // derive to their function. Real stores loaded along the way keep the real `computed`.
  return {
    ...actual,
    computed: (deps: unknown, fn: unknown) =>
      [deps].flat().every(isStore) ? actual.computed(deps as never, fn as never) : fn
  }
})

vi.mock('@/i18n', () => ({
  useI18n: () => ({
    t: {
      assistant: { thread: { readAloudFailed: '' } },
      notifications: { voice: { sayStopToEnd: () => '' } },
      settings: { config: { autosaveFailed: '' } }
    }
  })
}))

vi.mock('@/lib/haptics', () => ({
  triggerHaptic: mocks.triggerHaptic
}))

vi.mock('@/lib/spoken-reply', () => ({
  adoptSpokenReplySession: vi.fn(),
  markAssistantIdSpoken: vi.fn(),
  resolveSpokenReply: vi.fn(() => null)
}))

vi.mock('@/lib/tts-lease', () => ({
  CONVERSATION_LEASE: 'conversation',
  READ_ALOUD_LEASE: 'read-aloud',
  syncTtsLease: vi.fn(async () => undefined)
}))

vi.mock('@/lib/wake-indicator', () => ({
  clearWakeIndicator: vi.fn(),
  syncWakeIndicatorWithVoice: vi.fn(() => false)
}))

vi.mock('@/store/composer', () => ({
  $voiceConversationStartRequest: { get: () => null },
  freshDraftScope: () => 'draft',
  takeVoiceConversationStart: vi.fn(() => false)
}))

vi.mock('@/store/composer-input-history', () => ({
  resetBrowseState: mocks.resetBrowseState
}))

vi.mock('@/store/gateway', () => ({
  $gateway: { get: () => null }
}))

vi.mock('@/store/notifications', () => ({
  notify: vi.fn(),
  notifyError: vi.fn()
}))

vi.mock('@/store/voice-live', () => ({
  $voiceLiveStatus: {
    get: () => ({ available: true, mode: mocks.engineMode.value, model: 'gpt-live', reason: null, voice: 'marin' })
  },
  refreshVoiceLiveStatus: vi.fn(async () => undefined),
  selectedVoiceChatMode: () => mocks.engineMode.value ?? 'chained'
}))

vi.mock('@/store/voice-prefs', () => ({
  $autoSpeakReplies: { get: () => false },
  $voiceStopPhrase: { get: () => null },
  setAutoSpeakReplies: vi.fn(async () => undefined)
}))

vi.mock('@/store/wake-word', () => ({
  resumeWakeAfterVoice: vi.fn(async () => undefined)
}))

// Capture the call-pane doors this composer answers, so a test drives the same
// verbs `host.voice.start` / `host.voice.submitLine` reach at runtime.
vi.mock('../focus', () => ({
  onComposerDictationRequest: vi.fn(() => () => undefined),
  onComposerVoiceCallTargetRequest: (_target: string, handler: () => unknown) => {
    mocks.callTargetHandlers.push(handler)

    return () => undefined
  },
  onComposerVoiceMuteRequest: vi.fn(() => () => undefined),
  onComposerVoiceStartRequest: (_target: string, handler: () => unknown) => {
    mocks.startHandlers.push(handler)

    return () => undefined
  },
  onComposerVoiceStopRequest: vi.fn(() => () => undefined),
  onComposerVoiceSubmitLineRequest: (_target: string, handler: (text: string) => Promise<unknown>) => {
    mocks.submitLineHandlers.push(handler)

    return () => undefined
  },
  onComposerVoiceToggleRequest: vi.fn(() => () => undefined)
}))

vi.mock('../scope', () => ({
  useComposerScope: () => ({ $messages: { get: () => [] } }),
  useComposerSurfaceId: () => null
}))

vi.mock('./use-auto-speak-replies', () => ({
  useAutoSpeakReplies: vi.fn()
}))

vi.mock('./use-voice-conversation', () => ({
  useVoiceConversation: ({ onSubmit }: { onSubmit: (text: string) => Promise<void> }) => {
    mocks.conversationSubmits.push(onSubmit)

    return {
      end: vi.fn(async () => undefined),
      levelStore: { get: () => 0, listen: () => () => {}, set: () => {} },
      muted: false,
      start: vi.fn(async () => undefined),
      status: 'idle',
      stopTurn: vi.fn(),
      submitScriptedLine: mocks.submitScriptedLine,
      toggleMute: vi.fn()
    }
  }
}))

vi.mock('./use-voice-live-conversation', () => ({
  useVoiceLiveConversation: () => ({
    end: vi.fn(async () => undefined),
    levelStore: { get: () => 0, listen: () => () => {}, set: () => {} },
    muted: false,
    start: vi.fn(async () => undefined),
    status: 'idle',
    stopTurn: vi.fn(),
    toggleMute: vi.fn()
  })
}))

vi.mock('./use-voice-recorder', () => ({
  useVoiceRecorder: () => ({
    dictate: vi.fn(),
    voiceActivityState: {
      elapsedSeconds: 0,
      levelStore: { get: () => 0, listen: () => () => {}, set: () => {} },
      status: 'idle'
    },
    voiceStatus: 'idle'
  })
}))

interface VoiceProps {
  busy: boolean
  disabled?: boolean
}

function renderVoice(initialProps: VoiceProps = { busy: false }) {
  return renderHook(
    ({ busy, disabled = false }: VoiceProps) =>
      useComposerVoice({
        busy,
        clearDraft: mocks.clearDraft,
        disabled,
        focusInput: vi.fn(),
        insertText: vi.fn(),
        maxRecordingSeconds: 60,
        onSubmit: mocks.onSubmit,
        onTranscribeAudio: vi.fn(async () => ''),
        sessionId: 'session-1',
        target: 'tile:test'
      }),
    { initialProps }
  )
}

/** The door handler the LAST mount registered for `host.voice.submitLine`. */
const submitLine = () => mocks.submitLineHandlers.at(-1)!

/** Turn the call on through the same door `host.voice.start` uses. */
async function startCall() {
  await act(async () => {
    await mocks.startHandlers.at(-1)!()
  })
}

describe('useComposerVoice voice submission', () => {
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    mocks.conversationSubmits.length = 0
    mocks.engineMode.value = null
    mocks.startHandlers.length = 0
    mocks.submitLineHandlers.length = 0
    mocks.submitScriptedLine.mockImplementation(async (text: string) => ({
      submitted: true as const,
      text,
      spokenTurn: true as const
    }))
  })

  it('uses live busy state when a retained voice callback submits after barge-in', async () => {
    const hook = renderHook(
      ({ busy }) =>
        useComposerVoice({
          busy,
          clearDraft: mocks.clearDraft,
          disabled: false,
          focusInput: vi.fn(),
          insertText: vi.fn(),
          maxRecordingSeconds: 60,
          onSubmit: mocks.onSubmit,
          onTranscribeAudio: vi.fn(async () => ''),
          sessionId: 'session-1',
          target: 'tile:test'
        }),
      { initialProps: { busy: true } }
    )

    const retainedSubmit = mocks.conversationSubmits[0]

    hook.rerender({ busy: false })
    await act(async () => retainedSubmit('change direction'))

    expect(mocks.onSubmit).toHaveBeenCalledWith('change direction', { voiceTurn: true })
    expect(mocks.clearDraft).toHaveBeenCalledTimes(1)
    expect(mocks.resetBrowseState).toHaveBeenCalledWith('session-1')
    expect(mocks.triggerHaptic).toHaveBeenCalledWith('submit')

    hook.rerender({ busy: true })
    await act(async () => retainedSubmit('do not double-submit'))

    expect(mocks.onSubmit).toHaveBeenCalledTimes(1)
    expect(mocks.clearDraft).toHaveBeenCalledTimes(1)
  })
})

// `host.voice.submitLine` — a scripted call line must be a SPOKEN turn. These
// drive the composer's own door handler (the same one the plugin bus reaches),
// so a hook that reports `spokenTurn: true` for an unspoken turn fails here.
describe('useComposerVoice scripted call line (host.voice.submitLine)', () => {
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    mocks.engineMode.value = null
    mocks.callTargetHandlers.length = 0
    mocks.startHandlers.length = 0
    mocks.submitLineHandlers.length = 0
    mocks.submitScriptedLine.mockImplementation(async (text: string) => ({
      submitted: true as const,
      text,
      spokenTurn: true as const
    }))
  })

  it('refuses a line while the composer is disabled (negative first)', async () => {
    renderVoice({ busy: false, disabled: true })

    await expect(submitLine()('hello there')).rejects.toThrow(/composer is disabled/)

    expect(mocks.submitScriptedLine).not.toHaveBeenCalled()
    expect(mocks.onSubmit).not.toHaveBeenCalled()
  })

  it('refuses a line before the call has started (negative first)', async () => {
    renderVoice()

    await expect(submitLine()('hello there')).rejects.toThrow(/start the call first/)

    expect(mocks.submitScriptedLine).not.toHaveBeenCalled()
    expect(mocks.onSubmit).not.toHaveBeenCalled()
  })

  it('refuses blank text without marking a turn (negative first)', async () => {
    renderVoice()
    await startCall()

    await expect(submitLine()('   ')).rejects.toThrow(/needs text/)

    expect(mocks.submitScriptedLine).not.toHaveBeenCalled()
    expect(mocks.onSubmit).not.toHaveBeenCalled()
  })

  it('never claims a spoken turn under the GPT-Live engine (negative first)', async () => {
    mocks.engineMode.value = 'gpt-live'

    try {
      renderVoice()
      await startCall()

      // The live engine speaks only what its own voice model delegates back to
      // Hermes; a scripted line pushed in behind it is silent. The door must
      // fail loud instead of resolving `spokenTurn: true`.
      await expect(submitLine()('hello there')).rejects.toThrow(/GPT-Live/)

      expect(mocks.submitScriptedLine).not.toHaveBeenCalled()
      expect(mocks.onSubmit).not.toHaveBeenCalled()
    } finally {
      mocks.engineMode.value = null
    }
  })

  it('a failed submit is not reported as a spoken turn (negative first)', async () => {
    mocks.submitScriptedLine.mockRejectedValueOnce(new Error('gateway rejected the turn'))

    renderVoice()
    await startCall()

    await expect(submitLine()('hello there')).rejects.toThrow(/gateway rejected the turn/)

    expect(mocks.submitScriptedLine).toHaveBeenCalledWith('hello there')
    expect(mocks.onSubmit).not.toHaveBeenCalled()
  })

  it('a real line goes down the mic path, not the plain submit (happy path)', async () => {
    renderVoice()
    await startCall()

    const reply = await submitLine()('  hello there  ')

    // Trimmed line handed to the voice conversation — the path that arms the
    // speak flag and submits `voiceTurn: true`.
    expect(mocks.submitScriptedLine).toHaveBeenCalledWith('hello there')
    // The plain composer submit (not spoken) is never used.
    expect(mocks.onSubmit).not.toHaveBeenCalled()
    expect(reply).toEqual({ submitted: true, text: 'hello there', spokenTurn: true })
  })

  it('hands the call a target that still speaks after this composer unmounts (t_8815af75)', async () => {
    const hook = renderVoice()

    await startCall()

    const handed = mocks.callTargetHandlers.at(-1)!() as {
      submitLine: (text: string) => Promise<{ spokenTurn: boolean; submitted: boolean; text: string }>
    }

    // The pane routes to #/call: every chat composer unmounts, and its focus
    // listeners with it. The submit target the door claimed at start does not
    // depend on either.
    hook.unmount()

    await expect(handed.submitLine('  hello from the call  ')).resolves.toEqual({
      spokenTurn: true,
      submitted: true,
      text: 'hello from the call'
    })
    expect(mocks.submitScriptedLine).toHaveBeenCalledWith('hello from the call')
    expect(mocks.onSubmit).not.toHaveBeenCalled()
  })

  // t_7990b32a: `host.voice.start` immediately followed by
  // `host.voice.submitLine`. The line must be claimed by the listener that was
  // already registered — re-subscribing on the call flags left a window where
  // the submit found no claimant ("voice.submitLine: no composer answered").
  it('claims a line sent in the same tick as the call start (happy path)', async () => {
    renderVoice()

    // The listener the door holds BEFORE the call is on. The start door flips
    // the flag in this same tick, with no render or effect flush in between.
    const beforeStart = submitLine()
    const start = mocks.startHandlers.at(-1)!

    let reply: unknown

    await act(async () => {
      start()
      reply = await beforeStart('hello there')
    })

    expect(mocks.submitScriptedLine).toHaveBeenCalledWith('hello there')
    expect(reply).toEqual({ submitted: true, text: 'hello there', spokenTurn: true })
    expect(mocks.onSubmit).not.toHaveBeenCalled()
  })

  it('keeps ONE line listener across re-renders and the call-start flip (happy path)', async () => {
    const hook = renderVoice({ busy: false })

    hook.rerender({ busy: true })
    hook.rerender({ busy: false })

    // `start` flips the call flags — the old registration deps re-subscribed
    // the listener here as well.
    await startCall()

    expect(mocks.submitLineHandlers).toHaveLength(1)
  })

  it('the stable listener still refuses a line with no call active (negative twin)', async () => {
    const hook = renderVoice({ busy: false })

    hook.rerender({ busy: true })

    await expect(submitLine()('hello there')).rejects.toThrow(/start the call first/)

    expect(mocks.submitScriptedLine).not.toHaveBeenCalled()
    expect(mocks.onSubmit).not.toHaveBeenCalled()
  })
})
