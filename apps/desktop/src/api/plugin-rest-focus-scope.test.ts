import { afterEach, describe, expect, it, vi } from 'vitest'

import { setApiRequestConnection, setApiRequestProfile } from './client'
import { pluginRest, setPluginRestOwner } from './plugins'

// The 2026-11-27 Desktop repack routes solara through the shared primary
// socket (darkeyes) instead of a secondary connection. avatar-map is enabled
// on solara only. Plugin REST that follows the socket home asks darkeyes and
// the pane shows 404 Plugin not found.
describe('plugin REST follows the focused chat, not the socket home', () => {
  const api = vi.fn(async (_req: { path?: string; profile?: string }) => ({ looks: [] }))

  afterEach(() => {
    api.mockClear()
    setPluginRestOwner(null)
    setApiRequestConnection(null)
    setApiRequestProfile(null)
    Reflect.deleteProperty(window, 'hermesDesktop')
  })

  it('sends the focused profile when the socket home is another profile', async () => {
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { api }
    })
    setApiRequestConnection('local')
    setApiRequestProfile('darkeyes')
    setPluginRestOwner({ connectionId: 'local', profile: 'solara' })

    await pluginRest('avatar-map', '/looks')

    expect(api).toHaveBeenCalledWith(expect.objectContaining({
      path: '/api/plugins/avatar-map/looks',
      profile: 'solara'
    }))
    expect(api.mock.calls[0]?.[0]).not.toEqual(expect.objectContaining({ profile: 'darkeyes' }))
  })
})
