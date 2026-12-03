/**
 * A Bot Mode open from outside the roster (a plugin's host.openSession with
 * workspaceMode 'bots') publishes its owner key first. The roster's own owner
 * re-publish (every refetch while the pane is visible) must agree with it, so
 * the selection follows the published owner the way a row click selects before
 * it opens. Before this, the refetch moved the owner back to the stale selection
 * and the SDK stranded the open as "superseded" (Force 2.1 PR 302).
 */

import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { RosterRow } from './types'

interface Store<T> {
  get: () => T
  listen: (listener: (value: T) => void) => () => void
  set: (value: T) => void
}

function fakeStore<T>(initial: T): Store<T> {
  const listeners = new Set<(value: T) => void>()
  let value = initial

  return {
    get: () => value,
    listen: listener => {
      listeners.add(listener)

      return () => {
        listeners.delete(listener)
      }
    },
    set: next => {
      value = next
      listeners.forEach(listener => listener(value))
    }
  }
}

const { state } = vi.hoisted(() => ({
  state: {
    hasWorkspaceAtoms: true,
    workspaceMode: null as null | { get: () => string; listen: (fn: (value: string) => void) => () => void; set: (value: string) => void },
    workspaceOwnerKey: null as null | {
      get: () => null | string
      listen: (fn: (value: null | string) => void) => () => void
      set: (value: null | string) => void
    }
  }
}))

vi.mock('@hermes/plugin-sdk', async () => {
  const { atom } = await import('nanostores')

  return {
    atom,
    host: {
      activeConnectionId: () => 'local',
      state: {
        connectionId: { get: () => 'local', listen: () => () => undefined },
        profile: { get: () => 'default', listen: () => () => undefined },
        // Feature-detected on older desktops: absent means no atoms at all.
        get workspaceMode() {
          return state.hasWorkspaceAtoms ? state.workspaceMode : undefined
        },
        get workspaceOwnerKey() {
          return state.hasWorkspaceAtoms ? state.workspaceOwnerKey : undefined
        }
      }
    },
    queryClient: { getQueryData: () => undefined, invalidateQueries: vi.fn() },
    useQuery: vi.fn(),
    useValue: vi.fn()
  }
})

vi.mock('./shared', () => ({ getPluginCtx: () => null, ID: 'hermes-bots' }))

const row = (name: string): RosterRow =>
  ({ connectionId: 'local', connectionKind: 'local', name, sourceScoped: true }) as RosterRow

const ROSTER = [row('default'), row('companion-fixture')]

async function load() {
  vi.resetModules()

  const [botState, data, sync] = await Promise.all([
    import('./bot-state'),
    import('./data'),
    import('./workspace-owner-sync')
  ])

  data.$lastRoster.set(ROSTER)
  botState.saveSelectedRosterBot(ROSTER[0])

  return { ...botState, ...sync, $lastRoster: data.$lastRoster }
}

beforeEach(() => {
  state.hasWorkspaceAtoms = true
  state.workspaceMode = fakeStore('bots')
  state.workspaceOwnerKey = fakeStore<null | string>('bot:local::default')
})

describe('adoptWorkspaceOwner', () => {
  it('selects the bot a published Bot Mode owner names', async () => {
    const { adoptWorkspaceOwner, $selectedRosterKey, $selectedBot } = await load()

    expect(adoptWorkspaceOwner('bot:local::companion-fixture')).toBe(true)
    expect($selectedRosterKey.get()).toBe('local::companion-fixture')
    expect($selectedBot.get()).toBe('local::companion-fixture')
  })

  it('is a no-op for the bot that is selected already', async () => {
    const { adoptWorkspaceOwner, $selectedRosterKey } = await load()

    expect(adoptWorkspaceOwner('bot:local::default')).toBe(false)
    expect($selectedRosterKey.get()).toBe('local::default')
  })

  it('leaves the selection alone for a group, an unknown bot, or no owner', async () => {
    const { adoptWorkspaceOwner, $selectedRosterKey } = await load()

    expect(adoptWorkspaceOwner('group:design')).toBe(false)
    expect(adoptWorkspaceOwner('bot:local::nobody')).toBe(false)
    expect(adoptWorkspaceOwner(null)).toBe(false)
    expect($selectedRosterKey.get()).toBe('local::default')
  })

  it('never selects in the Sessions workspace', async () => {
    state.workspaceMode = fakeStore('sessions')
    const { adoptWorkspaceOwner, $selectedRosterKey } = await load()

    expect(adoptWorkspaceOwner('bot:local::companion-fixture')).toBe(false)
    expect($selectedRosterKey.get()).toBe('local::default')
  })
})

describe('bindWorkspaceOwnerSync', () => {
  it('reseeds from the current owner, follows later ones, and stops on unbind', async () => {
    state.workspaceOwnerKey = fakeStore<null | string>('bot:local::companion-fixture')
    const { bindWorkspaceOwnerSync, $selectedRosterKey } = await load()

    const unbind = bindWorkspaceOwnerSync()
    expect($selectedRosterKey.get()).toBe('local::companion-fixture')

    state.workspaceOwnerKey.set('bot:local::default')
    expect($selectedRosterKey.get()).toBe('local::default')

    unbind()
    state.workspaceOwnerKey.set('bot:local::companion-fixture')
    expect($selectedRosterKey.get()).toBe('local::default')
  })

  it('is a no-op on a host without the workspace atoms', async () => {
    state.hasWorkspaceAtoms = false
    const { bindWorkspaceOwnerSync, $selectedRosterKey } = await load()

    const unbind = bindWorkspaceOwnerSync()
    expect(typeof unbind).toBe('function')
    expect($selectedRosterKey.get()).toBe('local::default')
    unbind()
  })
})
