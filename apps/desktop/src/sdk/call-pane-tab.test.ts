// The desktop host arms the call-pane guard from this window's profile tab.
// A blank tab stays unknown, so the doors stay refused. A pane cannot set this itself.
import { describe, expect, it } from 'vitest'

import { host } from '@/sdk'
import { $activeGatewayProfile } from '@/store/profile'

import { callPaneProfile } from './pane-profile'

describe('call pane tab profile', () => {
  it('the host follows this window tab, and a blank tab is unknown', () => {
    const previous = $activeGatewayProfile.get()

    try {
      $activeGatewayProfile.set('solara')
      expect(callPaneProfile()).toBe('solara')
      expect(host.voice.start).toBeTypeOf('function')
      expect(host.prompt.attachImage).toBeTypeOf('function')

      $activeGatewayProfile.set('   ')
      expect(callPaneProfile()).toBeNull()

      $activeGatewayProfile.set('darkeyes')
      expect(callPaneProfile()).toBe('darkeyes')
    } finally {
      $activeGatewayProfile.set(previous)
    }
  })
})
