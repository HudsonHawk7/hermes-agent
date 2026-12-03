import { afterEach, describe, expect, it, vi } from 'vitest'

import { setApiRequestConnection, setApiRequestProfile } from './client'
import { PluginChatOwnerUnknownError, pluginRest, setPluginRestOwner } from './plugins'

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

// GM 12/1: every chat belongs to exactly ONE bot, and a chat whose owner
// cannot be named must say so. Before this, an unresolved owner fell through
// `profileScoped()` to the socket home — a pane silently talked to the wrong
// bot. Nothing may fall back; only a draft (no chat at all) uses the socket
// home, because that is where the new chat will be created.
describe('plugin REST refuses a chat whose bot is unknown', () => {
  const api = vi.fn(async (_req: { path?: string; profile?: string }) => ({ rows: [] }))

  afterEach(() => {
    api.mockClear()
    setPluginRestOwner(null)
    setApiRequestConnection(null)
    setApiRequestProfile(null)
    Reflect.deleteProperty(window, 'hermesDesktop')
  })

  it('throws instead of asking the socket-home profile', async () => {
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { api }
    })
    setApiRequestConnection('local')
    setApiRequestProfile('darkeyes')
    setPluginRestOwner(null, 'sess-ambiguous')

    const call = pluginRest('avatar-map', '/looks')

    await expect(call).rejects.toBeInstanceOf(PluginChatOwnerUnknownError)
    await expect(call).rejects.toThrow(/sess-ambiguous/)
    expect(api).not.toHaveBeenCalled()
  })

  it('names the unknown chat in the message a pane shows', async () => {
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { api }
    })
    setPluginRestOwner(null, 'sess-42')

    await expect(pluginRest('avatar-map', '/looks')).rejects.toThrow(
      'Hermes cannot tell which bot the open chat (sess-42) belongs to'
    )
  })

  it('still uses the socket home for a draft (no chat on screen)', async () => {
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { api }
    })
    setApiRequestConnection('local')
    setApiRequestProfile('darkeyes')
    setPluginRestOwner(null, null)

    await pluginRest('avatar-map', '/looks')

    expect(api).toHaveBeenCalledWith(expect.objectContaining({ profile: 'darkeyes' }))
  })
})
