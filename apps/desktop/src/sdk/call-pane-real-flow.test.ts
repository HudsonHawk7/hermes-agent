// The GM's real call: the window stays on darkeyes, and the solara chat is
// served on a primary-shared route (PR 85). The call pane for that chat must
// be allowed. A pane bound to another profile's tab is still refused.
import { afterEach, describe, expect, it } from 'vitest'

import { getPluginRestOwner } from '@/api/plugins'
import { onComposerVoiceCallTargetRequest, onComposerVoiceStartRequest } from '@/app/chat/composer/focus'
import { resetVoiceCallScopeForTests } from '@/app/chat/composer/hooks/voice-call-scope'
import { $activeTreeGroup } from '@/components/pane-shell/tree/store'
import { host } from '@/sdk'
import { $activeGatewayProfile } from '@/store/profile'
import { $selectedStoredSessionId, _resetSessionOwnerHintsForTests, setSessionOwnerHint } from '@/store/session'

import { bindCallPaneTab, callPaneProfile, setCallPaneProfile } from './pane-profile'
import { resetPrivacyFrames } from './prompt'

const CHAT = 't-b58c118e-solara'

describe('call pane on the GM real flow', () => {
  const previousWindow = $activeGatewayProfile.get()

  afterEach(() => {
    _resetSessionOwnerHintsForTests({ storage: true })
    $activeTreeGroup.set(null)
    $selectedStoredSessionId.set(null)
    $activeGatewayProfile.set(previousWindow)
    setCallPaneProfile(null)
    resetVoiceCallScopeForTests()
    resetPrivacyFrames()
  })

  function focusSolaraOnDarkeyesWindow(): void {
    _resetSessionOwnerHintsForTests({ storage: true })
    $activeTreeGroup.set(null)
    $selectedStoredSessionId.set(null)
    $activeGatewayProfile.set('darkeyes')
    setSessionOwnerHint(CHAT, {
      connectionId: 'local',
      mode: 'local',
      profile: 'solara'
    })
    $selectedStoredSessionId.set(CHAT)
  }

  it('allows voice.start and prompt.attachImage when the window is darkeyes and the chat owner is solara', async () => {
    focusSolaraOnDarkeyesWindow()

    const stop = onComposerVoiceStartRequest('main', () => ({ active: true, alreadyOn: false }))

    // The composer hands the call its spoken path over at start (t_8815af75).
    const stopTarget = onComposerVoiceCallTargetRequest('main', () => ({
      $messages: { get: () => [], listen: () => () => undefined, subscribe: () => () => undefined } as never,
      connectionId: 'local',
      profile: 'solara',
      submitLine: async text => ({ submitted: true, text, spokenTurn: true }),
      target: 'main'
    }))

    try {
      expect($activeGatewayProfile.get()).toBe('darkeyes')
      expect(getPluginRestOwner()).toEqual({ connectionId: 'local', profile: 'solara' })

      await expect(host.voice.start()).resolves.toMatchObject({ active: true, alreadyOn: false })
      await expect(host.prompt.attachImage(new Blob([new Uint8Array(2)]))).resolves.toEqual({
        bytes: 2,
        held: true
      })
    } finally {
      stopTarget()
      stop()
    }
  })

  it('refuses a pane bound to another profile tab', async () => {
    focusSolaraOnDarkeyesWindow()

    const stop = onComposerVoiceStartRequest('main', () => ({ active: true, alreadyOn: false }))

    const unbind = bindCallPaneTab({
      get: () => 'aura',
      subscribe: () => () => undefined
    })

    try {
      expect(callPaneProfile()).toBe('aura')
      expect(getPluginRestOwner()?.profile).toBe('solara')

      await expect(host.voice.start()).rejects.toThrow(/pane is in aura, focused chat is solara/)
      await expect(host.prompt.attachImage(new Blob([new Uint8Array(2)]))).rejects.toThrow(/pane is in aura/)
    } finally {
      unbind()
      stop()
    }
  })
})
