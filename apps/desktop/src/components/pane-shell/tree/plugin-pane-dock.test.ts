import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// A plugin pane that declares an EDGE dock (`dock: { pane: 'workspace', pos: 'right' }`) lives in a zone of its
// own beside the chat. A chat zone fronts whichever chat tab opens last, so a pane stacked into one is buried the
// moment a new session or a group chat opens. The shape below is the one the GM's saved layout carried: the
// desk as the third tab of the group-chat zone.

const TREE_KEY = 'hermes.desktop.layoutTree.v2'
const USER_PLACED_KEY = 'hermes.desktop.userPlacedPanes.v1'
const DESK = 'kalshi_desk:desk'
const COMPANIONS = 'plugin-workspace:hermes-bots:group:companions'
const DARKEYES = 'plugin-workspace:hermes-bots:group:canonical-local-darkeyes'

const grp = (id: string, panes: string[], active = panes[0]) => ({ type: 'group', id, panes, active })

// Pay the cold module-graph transform at collection, not inside the first test's
// 15 s `testTimeout`: under load the first `boot()` exceeded it on 3 of 6 runs
// (the flake always landed on this file's first test).
await import('@/components/pane-shell/tree/store')
await import('@/components/pane-shell/tree/model')
await import('@/contrib/registry')

interface Zones {
  chats: string[]
  files?: string[]
  workspace?: string[]
}

const savedTree = ({ chats, files = ['files'], workspace = ['workspace', 'session-tile:a'] }: Zones) => ({
  type: 'split',
  id: 'root',
  orientation: 'row',
  weights: [1, 1.8, 1, 1, 1],
  children: [
    grp('g-sessions', ['sessions']),
    {
      type: 'split',
      id: 'col',
      orientation: 'column',
      weights: [1.8, 1],
      children: [grp('g-main', workspace), grp('g-term', ['terminal'])]
    },
    grp('g-chats', chats, COMPANIONS),
    grp('g-review', ['review']),
    grp('g-files', files)
  ]
})

describe('a plugin pane with an edge dock is never a tab of a chat zone', () => {
  beforeEach(() => {
    window.localStorage.clear()
    // Pins the classic shell, whose layout keeps the keys asserted here.
    window.localStorage.setItem('hermes.desktop.agentShell.v1', 'false')
    vi.resetModules()
  })

  afterEach(() => vi.resetModules())

  async function boot(tree: object) {
    window.localStorage.setItem(TREE_KEY, JSON.stringify(tree))
    const store = await import('@/components/pane-shell/tree/store')
    const model = await import('@/components/pane-shell/tree/model')
    const { registry } = await import('@/contrib/registry')

    const reg = (id: string, data: object, source?: string) =>
      registry.register({ id, area: 'panes', title: id, data, render: () => null, source })

    reg('sessions', { placement: 'left' })
    reg('workspace', { placement: 'main', uncloseable: true })
    reg('session-tile:a', { placement: 'main' })
    reg('terminal', { placement: 'bottom' })
    reg('files', { placement: 'right', dock: { pane: 'workspace', pos: 'right' } })
    reg('review', { placement: 'right' })
    reg(COMPANIONS, { placement: 'main', dock: { pane: 'workspace', pos: 'center' } })
    reg(DARKEYES, { placement: 'main', dock: { pane: 'workspace', pos: 'center' } })

    const regDesk = () =>
      reg(
        DESK,
        { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' }, width: '380px' },
        'plugin:kalshi_desk'
      )

    const tabsOf = (paneId: string) => model.findGroupOfPane(store.$layoutTree.get()!, paneId)?.panes

    return { model, reg, regDesk, store, tabsOf }
  }

  it('lifts the desk out of the group-chat zone on load, beside the chat it declared', async () => {
    const { model, regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS, DARKEYES, DESK] }))

    regDesk()
    store.watchContributedPanes()

    expect(tabsOf(DESK)).toEqual([DESK])
    expect(tabsOf(COMPANIONS)).toEqual([COMPANIONS, DARKEYES])

    const order = model.allPaneIds(store.$layoutTree.get()!)

    expect(order.indexOf(DESK)).toBe(order.indexOf('session-tile:a') + 1)
    expect(window.localStorage.getItem(TREE_KEY)).not.toContain(`"${DARKEYES}","${DESK}"`)
  })

  it('lifts it out of the workspace zone too', async () => {
    const { regDesk, store, tabsOf } = await boot(
      savedTree({ chats: [COMPANIONS], workspace: ['workspace', 'session-tile:a', DESK] })
    )

    regDesk()
    store.watchContributedPanes()

    expect(tabsOf(DESK)).toEqual([DESK])
    expect(tabsOf('workspace')).not.toContain(DESK)
  })

  it('leaves a pane the user stacked with tool panes alone', async () => {
    const { regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS], files: ['files', DESK] }))

    regDesk()
    store.watchContributedPanes()

    expect(tabsOf(DESK)).toEqual(['files', DESK])
  })

  it('repairs a user-placed pane once per boot, so a drag back into a chat zone sticks until the next launch', async () => {
    window.localStorage.setItem(USER_PLACED_KEY, JSON.stringify([DESK]))

    const { regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS, DESK] }))

    regDesk()
    store.watchContributedPanes()
    expect(tabsOf(DESK)).toEqual([DESK])

    store.moveTreePane(DESK, { groupId: 'g-chats', pos: 'center' })
    expect(tabsOf(DESK)).toEqual([COMPANIONS, DESK])

    store.adoptContributedPanes()
    expect(tabsOf(DESK)).toEqual([COMPANIONS, DESK])
  })

  it('lifts a pane the app stacked (not the user) every time it finds it there', async () => {
    const { regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS] }))

    regDesk()
    store.watchContributedPanes()
    expect(tabsOf(DESK)).toEqual([DESK])

    store.$layoutTree.set(savedTree({ chats: [COMPANIONS, DESK] }) as never)
    store.adoptContributedPanes()

    expect(tabsOf(DESK)).toEqual([DESK])
  })

  it('lifts it when a saved layout deck carrying that shape is applied', async () => {
    const { regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS] }))

    regDesk()
    store.watchContributedPanes()

    store.applyTree(savedTree({ chats: [COMPANIONS, DESK] }) as never, 'user-deck')

    expect(tabsOf(DESK)).toEqual([DESK])
    expect(tabsOf(COMPANIONS)).toEqual([COMPANIONS])
  })

  it('does not undo a drag into a chat zone made before any repair ran, when a new group chat registers', async () => {
    const { reg, regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS] }))

    regDesk()
    store.watchContributedPanes()
    expect(tabsOf(DESK)).toEqual([DESK])

    // Nothing was stranded at boot, so no repair ran. The drag below is the user's.
    store.moveTreePane(DESK, { groupId: 'g-chats', pos: 'center' })
    expect(tabsOf(DESK)).toEqual([COMPANIONS, DESK])

    reg('plugin-workspace:hermes-bots:group:fresh', {
      placement: 'main',
      dock: { pane: 'workspace', pos: 'center' }
    })

    expect(tabsOf(DESK)).toContain(COMPANIONS)
  })

  describe('core panes are never lifted', () => {
    const coreStacked = () => {
      const tree = savedTree({ chats: [COMPANIONS, 'files'] }) as { children: { id: string }[]; weights: number[] }

      tree.children = tree.children.filter(c => c.id !== 'g-files')
      tree.weights = tree.weights.slice(0, tree.children.length)

      return tree
    }

    it('keeps Files tabbed into a chat zone on load', async () => {
      const { regDesk, store, tabsOf } = await boot(coreStacked())

      regDesk()
      store.watchContributedPanes()

      expect(tabsOf('files')).toEqual([COMPANIONS, 'files'])
    })

    it('keeps Files tabbed into a chat zone when a layout deck is applied', async () => {
      const { regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS] }))

      regDesk()
      store.watchContributedPanes()
      store.applyTree(coreStacked() as never, 'user-deck')

      expect(tabsOf('files')).toEqual([COMPANIONS, 'files'])
    })
  })

  it('adopts a new pane into a zone of its own even when the chat zone already holds group chats', async () => {
    const { regDesk, store, tabsOf } = await boot(savedTree({ chats: [COMPANIONS, DARKEYES] }))

    store.watchContributedPanes()
    regDesk()

    expect(tabsOf(DESK)).toEqual([DESK])
  })
})
