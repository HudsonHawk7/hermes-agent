// The desktop host arms the call-pane guard from the chat the pane renders
// (its owner), not from this window's gateway profile. An unknown owner stays
// refused. A pane cannot set this itself.
import { describe, expect, it } from 'vitest'

import { host } from '@/sdk'
import { $activeGatewayProfile } from '@/store/profile'
import {
  $selectedStoredSessionId,
  _resetSessionOwnerHintsForTests,
  setSessionOwnerHint
} from '@/store/session'

import { callPaneProfile } from './pane-profile'

const CHAT = 't-b58c118e-tab'

describe('call pane tab profile', () => {
  it('the host follows the focused chat owner, and an unknown owner stays refused', () => {
    const previous = $activeGatewayProfile.get()

    _resetSessionOwnerHintsForTests({ storage: true })
    $selectedStoredSessionId.set(null)

    try {
      $activeGatewayProfile.set('darkeyes')
      setSessionOwnerHint(CHAT, { connectionId: 'local', mode: 'local', profile: 'solara' })
      $selectedStoredSessionId.set(CHAT)

      expect($activeGatewayProfile.get()).toBe('darkeyes')
      expect(callPaneProfile()).toBe('solara')
      expect(host.voice.start).toBeTypeOf('function')
      expect(host.prompt.attachImage).toBeTypeOf('function')
      expect('setCallPaneProfile' in host).toBe(false)

      setSessionOwnerHint(CHAT, { connectionId: 'other', mode: 'local', profile: 'solara' })
      $selectedStoredSessionId.set(null)
      $selectedStoredSessionId.set(CHAT)

      expect(host.state.focusedSessionOwner.get()).toBeNull()
      expect(callPaneProfile()).toBeNull()
    } finally {
      _resetSessionOwnerHintsForTests({ storage: true })
      $selectedStoredSessionId.set(null)
      $activeGatewayProfile.set(previous)
    }
  })
})
