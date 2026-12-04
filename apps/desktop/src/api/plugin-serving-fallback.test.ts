import { afterEach, describe, expect, it, vi } from 'vitest'

import { setApiRequestConnection, setApiRequestProfile } from './client'
import { notePluginServingScan, PluginNotServedError, pluginRest, pluginServedFromLabel, pluginSocket, setPluginRestOwner, setPluginServingMap } from './plugins'

// The 2026-12-01 Kalshi desk 404. The chat on screen belonged to solara, which
// does not enable kalshi_desk. Desktop still showed the pane (the desktop half
// is on everywhere), and its REST went to solara, so the backend refused with
// 404 "Plugin not found". The host now sends plugin REST to a profile that
// serves the plugin: the launch profile if it does, else the first one found.
// The backend gate is unchanged; only the desktop's target profile moves.
describe('plugin REST falls back to a profile that serves the plugin', () => {
  const api = vi.fn(async (_req: { path?: string; profile?: string }) => ({ markets: [] }))

  const useDesktop = () =>
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { api }
    })

  afterEach(() => {
    api.mockReset()
    api.mockImplementation(async () => ({ markets: [] }))
    // A scan left unsettled by a test would make every later call wait on it.
    notePluginServingScan(Promise.resolve())
    setPluginRestOwner(null)
    setPluginServingMap(null)
    setApiRequestConnection(null)
    setApiRequestProfile(null)
    Reflect.deleteProperty(window, 'hermesDesktop')
  })

  it('(a) sends a chat whose profile lacks the plugin to the launch profile that has it', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('sabe')
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    await pluginRest('kalshi_desk', '/snapshot')

    expect(api).toHaveBeenCalledWith(expect.objectContaining({
      path: '/api/plugins/kalshi_desk/snapshot',
      profile: 'default'
    }))
    expect(api.mock.calls[0]?.[0]).not.toEqual(expect.objectContaining({ profile: 'sabe' }))
  })

  it('(a2) with no launch match, falls back to the first profile the reconcile found', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('voss')
    setPluginRestOwner({ connectionId: 'local', profile: 'voss' })
    setPluginServingMap({ served: { kalshi_desk: ['architect-eval'] }, launch: 'default' })

    await pluginRest('kalshi_desk', '/snapshot')

    expect(api).toHaveBeenCalledWith(expect.objectContaining({ profile: 'architect-eval' }))
  })

  it('(b) a chat whose profile has the plugin is unchanged', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('default')
    setPluginRestOwner({ connectionId: 'local', profile: 'architect-eval' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    await pluginRest('kalshi_desk', '/snapshot')

    expect(api).toHaveBeenCalledWith(expect.objectContaining({
      path: '/api/plugins/kalshi_desk/snapshot',
      profile: 'architect-eval'
    }))
  })

  it('(c) when no profile serves the plugin, it says so and sends no request', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('sabe')
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: [] }, launch: 'default' })

    await expect(pluginRest('kalshi_desk', '/snapshot')).rejects.toBeInstanceOf(PluginNotServedError)
    expect(api).not.toHaveBeenCalled()
  })

  it('leaves plugins the reconcile has not mapped on the chat profile, as before', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('darkeyes')
    setPluginRestOwner({ connectionId: 'local', profile: 'solara' })
    setPluginServingMap({ served: { 'avatar-map': ['solara'] }, launch: 'default' })

    await pluginRest('scene-builder', '/styles')

    expect(api).toHaveBeenCalledWith(expect.objectContaining({
      path: '/api/plugins/scene-builder/styles',
      profile: 'solara'
    }))
  })

  // 2026-12-03, the fix's own first app run: the pane mounted before the reconcile had
  // reported, so its very first read went to the chat's profile and the backend refused
  // with "Plugin not found". The desk stops polling after a failed read, so that one
  // guess left it on the error the GM photographed. These two hold the door shut.
  it('(e) waits for the serving scan in flight, then reads from the profile it names', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('sabe')
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })

    let land!: () => void

    notePluginServingScan(new Promise<void>(resolve => { land = resolve }))

    const pending = pluginRest('kalshi_desk', '/snapshot')

    await Promise.resolve()
    expect(api, 'nothing is sent while the scan is still out').not.toHaveBeenCalled()

    setPluginServingMap({ served: { kalshi_desk: ['default'] }, launch: 'default' })
    land()
    await pending

    expect(api).toHaveBeenCalledTimes(1)
    expect(api).toHaveBeenCalledWith(expect.objectContaining({ profile: 'default' }))
  })

  it('(f) retries once on the serving profile when the refusal arrives before the scan lands', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('sabe')
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    api.mockRejectedValueOnce(new Error('404: {"detail":"Plugin not found"}'))

    const pending = pluginRest('kalshi_desk', '/snapshot')

    await Promise.resolve()
    setPluginServingMap({ served: { kalshi_desk: ['default'] }, launch: 'default' })
    await expect(pending).resolves.toEqual({ markets: [] })

    expect(api).toHaveBeenCalledTimes(2)
    expect(api.mock.calls[0]?.[0]).toEqual(expect.objectContaining({ profile: 'sabe' }))
    expect(api.mock.calls[1]?.[0]).toEqual(expect.objectContaining({ profile: 'default' }))
  })

  it('(g) a scan that never finishes does not hold the call past its deadline', async () => {
    vi.useFakeTimers()

    try {
      useDesktop()
      setApiRequestConnection('local')
      setApiRequestProfile('sabe')
      setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
      notePluginServingScan(new Promise<void>(() => undefined))

      const pending = pluginRest('kalshi_desk', '/snapshot')

      await vi.advanceTimersByTimeAsync(20_001)
      await expect(pending).resolves.toEqual({ markets: [] })
      expect(api).toHaveBeenCalledWith(expect.objectContaining({ profile: 'sabe' }))
    } finally {
      vi.useRealTimers()
    }
  })

  it('(h) a refusal that the scan did not explain is still the plugin\'s own error', async () => {
    useDesktop()
    setApiRequestConnection('local')
    setApiRequestProfile('default')
    setPluginRestOwner({ connectionId: 'local', profile: 'default' })
    setPluginServingMap({ served: { kalshi_desk: ['default'] }, launch: 'default' })
    api.mockRejectedValueOnce(new Error('404: {"detail":"Plugin not found"}'))

    await expect(pluginRest('kalshi_desk', '/snapshot')).rejects.toThrow('Plugin not found')
    expect(api, 'no retry when the serving profile is the one that answered').toHaveBeenCalledTimes(1)
  })
})

describe('pluginServedFromLabel says who serves the pane', () => {
  afterEach(() => {
    setPluginRestOwner(null)
    setPluginServingMap(null)
  })

  it('names the serving profile when the chat profile lacks the plugin', () => {
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    expect(pluginServedFromLabel('kalshi_desk')).toBe('Served from default')
  })

  it('says nothing when the chat profile serves the plugin itself', () => {
    setPluginRestOwner({ connectionId: 'local', profile: 'default' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    expect(pluginServedFromLabel('kalshi_desk')).toBeNull()
  })

  it('(c) says in words when no profile serves the plugin, never blank', () => {
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: [] }, launch: 'default' })

    const label = pluginServedFromLabel('kalshi_desk')

    expect(label).toContain('No profile has the kalshi_desk plugin turned on')
    expect(label).not.toBe('')
  })
})

// AC1 names REST *and* socket. A pane that streams (`ctx.socket`) on a chat whose
// profile lacks the plugin must dial the profile that serves it — and dial nothing
// at all when no profile does, instead of burning MAX_REFUSED_PLUGIN_DIALS on 404s.
describe('the plugin socket follows the profile that serves the plugin', () => {
  class FakeSocket {
    static all: FakeSocket[] = []
    closed = false
    onclose: (() => void) | null = null
    onmessage: ((event: { data: unknown }) => void) | null = null
    onopen: (() => void) | null = null

    constructor(readonly url: string) {
      FakeSocket.all.push(this)
    }

    close() {
      this.closed = true
      this.onclose?.()
    }
  }

  const local = { authMode: 'native', baseUrl: 'http://127.0.0.1:9', token: '' }

  const desktop = () => {
    const getPluginWsUrl = vi.fn(async (): Promise<unknown> => null)
    const getConnection = vi.fn(async () => local)

    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { getConnection, getPluginWsUrl }
    })

    return { getConnection, getPluginWsUrl }
  }

  afterEach(() => {
    FakeSocket.all = []
    vi.useRealTimers()
    vi.unstubAllGlobals()
    setPluginRestOwner(null)
    setPluginServingMap(null)
    setApiRequestConnection(null)
    setApiRequestProfile(null)
    Reflect.deleteProperty(window, 'hermesDesktop')
  })

  it('(a) a chat whose profile lacks the plugin dials and mints the profile that has it', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    setApiRequestConnection('local')
    setApiRequestProfile('sabe')
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    const { getConnection, getPluginWsUrl } = desktop()
    const dispose = pluginSocket('kalshi_desk', '/events', () => undefined)
    await vi.advanceTimersByTimeAsync(0)

    expect(getConnection).toHaveBeenCalledWith('default')
    expect(getPluginWsUrl).toHaveBeenCalledWith(
      expect.objectContaining({ pluginId: 'kalshi_desk', profile: 'default' })
    )
    dispose()
  })

  it('(b) a chat whose profile has the plugin dials the chat profile, unchanged', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    setApiRequestConnection('local')
    setApiRequestProfile('default')
    setPluginRestOwner({ connectionId: 'local', profile: 'architect-eval' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    const { getConnection, getPluginWsUrl } = desktop()
    const dispose = pluginSocket('kalshi_desk', '/events', () => undefined)
    await vi.advanceTimersByTimeAsync(0)

    expect(getConnection).toHaveBeenCalledWith('architect-eval')
    expect(getPluginWsUrl).toHaveBeenCalledWith(
      expect.objectContaining({ pluginId: 'kalshi_desk', profile: 'architect-eval' })
    )
    dispose()
  })

  it('(c) when no profile serves the plugin, it dials nothing', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    setApiRequestConnection('local')
    setApiRequestProfile('sabe')
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: [] }, launch: 'default' })

    const { getConnection, getPluginWsUrl } = desktop()
    const dispose = pluginSocket('kalshi_desk', '/events', () => undefined)
    await vi.advanceTimersByTimeAsync(0)

    expect(getConnection).not.toHaveBeenCalled()
    expect(getPluginWsUrl).not.toHaveBeenCalled()
    expect(FakeSocket.all).toHaveLength(0)
    dispose()
  })

  it('redials the serving profile when the reconcile map lands after the pane mounted', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    setApiRequestConnection('local')
    setApiRequestProfile('sabe')
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })

    const { getPluginWsUrl } = desktop()
    const dispose = pluginSocket('kalshi_desk', '/events', () => undefined)
    await vi.advanceTimersByTimeAsync(0)

    // No map yet: the chat profile is the only answer, so the first mint is sabe's.
    expect(getPluginWsUrl).toHaveBeenLastCalledWith(
      expect.objectContaining({ pluginId: 'kalshi_desk', profile: 'sabe' })
    )

    setPluginServingMap({ served: { kalshi_desk: ['default'] }, launch: 'default' })
    await vi.advanceTimersByTimeAsync(0)

    expect(getPluginWsUrl).toHaveBeenLastCalledWith(
      expect.objectContaining({ pluginId: 'kalshi_desk', profile: 'default' })
    )
    dispose()
  })
})
