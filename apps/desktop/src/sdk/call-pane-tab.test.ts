// The desktop host arms the call-pane guard from the chat the pane renders
// (its owner), not from this window's gateway profile. An unknown owner stays
// refused. A pane cannot set this itself.
import { describe, expect, it } from 'vitest'

import { host } from '@/sdk'
import { $activeGatewayProfile } from '@/store/profile'
import {
  $selectedStoredSessionId,
  _resetSessionOwnersForTests,
  setSessionOwner
} from '@/store/session'

import { callPaneProfile } from './pane-profile'

const CHAT = 't-b58c118e-tab'

describe('call pane tab profile', () => {
  it('the host follows the focused chat owner, and an unknown owner stays refused', () => {
    const previous = $activeGatewayProfile.get()

    _resetSessionOwnersForTests({ storage: true })
    $selectedStoredSessionId.set(null)

    try {
      $activeGatewayProfile.set('darkeyes')
      setSessionOwner(CHAT, { connectionId: 'local', mode: 'local', profile: 'solara' })
      $selectedStoredSessionId.set(CHAT)

      expect($activeGatewayProfile.get()).toBe('darkeyes')
      expect(callPaneProfile()).toBe('solara')
      expect(host.voice.start).toBeTypeOf('function')
      expect(host.prompt.attachImage).toBeTypeOf('function')
      expect('setCallPaneProfile' in host).toBe(false)

      // One record is an answer even when the chat lives on another
      // connection: the pane follows the chat, not this window's socket.
      setSessionOwner(CHAT, { connectionId: 'other', mode: 'local', profile: 'solara' })
      $selectedStoredSessionId.set(null)
      $selectedStoredSessionId.set(CHAT)

      expect(host.state.focusedSessionOwner.get()).toEqual({ connectionId: 'other', profile: 'solara' })
      expect(callPaneProfile()).toBe('solara')

      // No record and no row is an unknown owner: refused, never guessed from
      // the socket home.
      _resetSessionOwnersForTests({ storage: true })
      $selectedStoredSessionId.set(null)
      $selectedStoredSessionId.set(CHAT)

      expect(host.state.focusedSessionOwner.get()).toBeNull()
      expect(callPaneProfile()).toBeNull()
    } finally {
      _resetSessionOwnersForTests({ storage: true })
      $selectedStoredSessionId.set(null)
      $activeGatewayProfile.set(previous)
    }
  })
})
