import { afterEach, describe, expect, it, vi } from 'vitest'

import { setApiRequestConnection, setApiRequestProfile } from './client'
import { pluginRest, setPluginRestOwner } from './plugins'

// The 2026-11-27 Desktop repack routes solara through the shared primary
// socket (darkeyes) instead of a secondary connection. avatar-map is enabled
// on solara only, and scene-builder's styles live on solara, not darkeyes.
// Plugin REST that follows the socket home asks darkeyes: the pane 404s
// "Plugin not found", or scene-builder 503s on darkeyes' empty roots.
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

  it('sends scene-builder to the focused profile, not the socket home', async () => {
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { api }
    })
    setApiRequestConnection('local')
    setApiRequestProfile('darkeyes')
    setPluginRestOwner({ connectionId: 'local', profile: 'solara' })

    await pluginRest('scene-builder', '/styles')

    expect(api).toHaveBeenCalledWith(expect.objectContaining({
      path: '/api/plugins/scene-builder/styles',
      profile: 'solara'
    }))
    expect(api.mock.calls[0]?.[0]).not.toEqual(expect.objectContaining({ profile: 'darkeyes' }))
  })
})
