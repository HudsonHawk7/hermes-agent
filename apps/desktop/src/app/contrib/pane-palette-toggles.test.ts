import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// The way back to a pane the user lost: every plugin pane that tiles beside the chat has a ⌘K toggle, not only
// the hide-only chrome. The toggle reads the on-screen truth (`isPaneVisible`), collapses a visible pane's zone,
// and reveals a hidden or closed one.

const DESK = 'kalshi_desk:desk'

// Pay the cold module-graph transform at collection, not inside the first test's
// 15 s `testTimeout`: under load the first `boot()` exceeded it on 3 of 6 runs
// (the flake always landed on this file's first test).
await import('@/app/command-palette/contrib')
await import('@/components/pane-shell/tree/store')
await import('@/contrib/registry')

const TREE = {
  type: 'split',
  id: 'root',
  orientation: 'row',
  weights: [3, 1],
  children: [
    { type: 'group', id: 'g-main', panes: ['workspace'], active: 'workspace' },
    { type: 'group', id: 'g-desk', panes: [DESK], active: DESK }
  ]
}

describe('pane palette toggles', () => {
  beforeEach(() => {
    window.localStorage.clear()
    // Pins the classic shell, whose layout keeps the keys asserted here.
    window.localStorage.setItem('hermes.desktop.agentShell.v1', 'false')
    window.localStorage.setItem('hermes.desktop.layoutTree.v2', JSON.stringify(TREE))
    vi.resetModules()
  })

  afterEach(() => vi.resetModules())

  async function boot() {
    const { PALETTE_AREA } = await import('@/app/command-palette/contrib')
    const { watchPaneToggles } = await import('./pane-palette-toggles')
    const store = await import('@/components/pane-shell/tree/store')
    const { registry } = await import('@/contrib/registry')

    const reg = (id: string, data: object, source?: string) =>
      registry.register({ id, area: 'panes', title: id, data, render: () => null, source })

    reg('workspace', { placement: 'main', uncloseable: true })
    reg('files', { placement: 'right' })

    const disposeDesk = reg(
      DESK,
      { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' } },
      'plugin:kalshi_desk'
    )

    reg('plugin-workspace:hermes-bots:group:x', { placement: 'main' }, 'plugin:hermes-bots')

    watchPaneToggles()

    const row = (paneId: string) =>
      registry.getArea(PALETTE_AREA).find(c => c.id === `strip-tab.${paneId}`)?.data as
        | { detail: () => string; label: string; run: () => void }
        | undefined

    return { disposeDesk, registry, reg, row, store }
  }

  it('lists a plugin pane, and nothing for core panes or a plugin chat tab', async () => {
    const { row } = await boot()

    expect(row(DESK)?.detail()).toBe('on')
    expect(row('files')).toBeUndefined()
    expect(row('workspace')).toBeUndefined()
    expect(row('plugin-workspace:hermes-bots:group:x')).toBeUndefined()
  })

  it('collapses the pane when it is showing and brings it back when it is not', async () => {
    const { row, store } = await boot()

    row(DESK)!.run()
    expect(store.isPaneVisible(DESK)).toBe(false)
    expect(row(DESK)!.detail()).toBe('off')

    row(DESK)!.run()
    expect(store.isPaneVisible(DESK)).toBe(true)
  })

  it('brings back a pane the user closed', async () => {
    const { row, store } = await boot()

    store.dismissTreePane(DESK)
    expect(store.isPaneVisible(DESK)).toBe(false)

    row(DESK)!.run()
    expect(store.isPaneVisible(DESK)).toBe(true)
  })

  it('gives no row to a floating plugin pane', async () => {
    const { reg, row } = await boot()

    reg('float:card', { placement: 'floating' }, 'plugin:float')
    expect(row('float:card')).toBeUndefined()
  })

  it('keeps the plugin name out of a label that is already unique', async () => {
    const { row } = await boot()

    expect(row(DESK)?.label).toBe('Toggle kalshi_desk:desk tab')
  })

  it('adds the plugin name to the labels of two plugin panes that share a title', async () => {
    const { registry, reg, row } = await boot()

    const same = (id: string, source: string) =>
      registry.register({ id, area: 'panes', title: 'Desk', data: { placement: 'right' }, render: () => null, source })

    same('alpha:desk', 'plugin:alpha')
    same('beta:desk', 'plugin:beta')
    reg('gamma:other', { placement: 'right' }, 'plugin:gamma')

    const labels = [row('alpha:desk')?.label, row('beta:desk')?.label]

    expect(labels[0]).toContain('alpha')
    expect(labels[1]).toContain('beta')
    expect(new Set(labels).size).toBe(2)
    expect(row('gamma:other')?.label).toBe('Toggle gamma:other tab')
  })

  it('relabels a row when a later plugin pane takes its title', async () => {
    const { registry, row } = await boot()

    const same = (id: string, source: string) =>
      registry.register({ id, area: 'panes', title: 'Desk', data: { placement: 'right' }, render: () => null, source })

    same('alpha:desk', 'plugin:alpha')
    expect(row('alpha:desk')?.label).toBe('Toggle Desk tab')

    same('beta:desk', 'plugin:beta')
    expect(row('alpha:desk')?.label).toContain('alpha')
    expect(row('beta:desk')?.label).toContain('beta')
  })

  it('drops the row when the plugin unloads', async () => {
    const { disposeDesk, row } = await boot()

    disposeDesk()
    expect(row(DESK)).toBeUndefined()
  })
})
