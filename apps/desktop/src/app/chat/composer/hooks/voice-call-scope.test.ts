// The call-scoped voice target (t_8815af75). While the call's composer is on
// screen its own conversation loop speaks her replies; once the pane routes to
// #/call and that composer unmounts, the door's call scope speaks them — once,
// against the call's own chat.
import type { ReadableAtom } from 'nanostores'
import { atom } from 'nanostores'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ChatMessage } from '@/lib/chat-messages'
import { playSpeechText } from '@/lib/voice-playback'

import { closeVoiceCallScope, markVoiceCallSurface, openVoiceCallScope } from './voice-call-scope'

vi.mock('@/lib/voice-playback', () => ({
  playSpeechText: vi.fn(async () => undefined)
}))

const say = (id: string, text: string, pending = false): ChatMessage =>
  ({
    hidden: false,
    id,
    parts: [{ text, type: 'text' }],
    pending,
    role: 'assistant'
  }) as unknown as ChatMessage

const ask = (id: string): ChatMessage =>
  ({
    hidden: false,
    id,
    parts: [{ text: 'hello', type: 'text' }],
    role: 'user'
  }) as unknown as ChatMessage

const open = ($messages: ReadableAtom<ChatMessage[]>) =>
  openVoiceCallScope({
    $messages,
    connectionId: 'conn-1',
    profile: 'solara',
    submitLine: async text => ({ submitted: true, text, spokenTurn: true }),
    target: 'main'
  })

afterEach(() => {
  closeVoiceCallScope()
  vi.mocked(playSpeechText).mockClear()
})

describe('voice-call-scope — the reply speech bridge', () => {
  it('says nothing at all while no call is open (negative first)', () => {
    const $messages = atom<ChatMessage[]>([])

    $messages.set([say('a1', 'nothing should be spoken')])

    expect(playSpeechText).not.toHaveBeenCalled()
  })

  it('leaves her reply to a mounted composer instead of speaking twice (negative twin)', () => {
    const $messages = atom<ChatMessage[]>([ask('u1')])

    open($messages)
    $messages.set([ask('u1'), say('a1', 'spoken by the composer')])

    expect(playSpeechText).not.toHaveBeenCalled()
  })

  it('speaks her reply once the composer is gone (#/call)', () => {
    const $messages = atom<ChatMessage[]>([ask('u1')])

    open($messages)
    markVoiceCallSurface('main', false)
    $messages.set([ask('u1'), say('a1', 'spoken to the call')])

    expect(playSpeechText).toHaveBeenCalledOnce()
    expect(playSpeechText).toHaveBeenCalledWith('spoken to the call', {
      connectionId: 'conn-1',
      messageId: 'a1',
      profile: 'solara',
      source: 'voice-conversation'
    })
  })

  it('never speaks the same bubble twice (a re-render is not a reply)', () => {
    const $messages = atom<ChatMessage[]>([ask('u1')])

    open($messages)
    markVoiceCallSurface('main', false)

    const next = [ask('u1'), say('a1', 'only once')]

    $messages.set(next)
    $messages.set([...next])

    expect(playSpeechText).toHaveBeenCalledOnce()
  })

  it('waits for a streaming reply to settle before speaking it', () => {
    const $messages = atom<ChatMessage[]>([ask('u1')])

    open($messages)
    markVoiceCallSurface('main', false)

    $messages.set([ask('u1'), say('a1', 'half a thou', true)])

    expect(playSpeechText).not.toHaveBeenCalled()

    $messages.set([ask('u1'), say('a1', 'a whole thought', false)])

    expect(playSpeechText).toHaveBeenCalledOnce()
    expect(playSpeechText).toHaveBeenCalledWith('a whole thought', expect.objectContaining({ messageId: 'a1' }))
  })

  it('stops speaking for the call once it is released', () => {
    const $messages = atom<ChatMessage[]>([ask('u1')])

    open($messages)
    markVoiceCallSurface('main', false)
    closeVoiceCallScope()

    $messages.set([ask('u1'), say('a1', 'after the call ended')])

    expect(playSpeechText).not.toHaveBeenCalled()
  })

  it('ignores bubbles already on screen when the call opens', () => {
    const $messages = atom<ChatMessage[]>([ask('u1'), say('a0', 'before the call')])

    open($messages)
    markVoiceCallSurface('main', false)
    $messages.set([ask('u1'), say('a0', 'before the call'), say('a1', 'during the call')])

    expect(playSpeechText).toHaveBeenCalledOnce()
    expect(playSpeechText).toHaveBeenCalledWith('during the call', expect.objectContaining({ messageId: 'a1' }))
  })
})
