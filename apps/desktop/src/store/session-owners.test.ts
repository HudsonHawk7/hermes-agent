// A chat lives on ONE backend, so Desktop stores ONE owner per session id.
// The pre-v2 map keyed records by (connectionId, profile, sessionId), which let
// a chat hold several routes at once; a reader that found more than one had to
// call the owner unknown, so a chat merely opened from two sources showed as
// "owner unresolved" forever. These pin the single-record rule and its one-time
// migration.

import { beforeEach, describe, expect, it, vi } from 'vitest'

const LEGACY_KEY = 'hermes.desktop.sessionOwnerHints.v1'
const RECORDS_KEY = 'hermes.desktop.sessionOwners.v2'

async function load() {
  const storage = await import('@/lib/storage')
  const session = await import('./session')

  return { session, storage }
}

beforeEach(() => {
  window.localStorage.clear()
  vi.resetModules()
})

describe('one owner record per chat', () => {
  it('replaces the record on a second open instead of accumulating routes', async () => {
    const { session } = await load()

    session.setSessionOwner('chat-1', { connectionId: 'source-a', profile: 'worker' })
    session.setSessionOwner('chat-1', { connectionId: 'source-b', profile: 'worker', targetProfile: 'w' })

    // One record, not two: the newest route is the owner.
    expect(session.getSessionOwners('chat-1')).toEqual([
      { connectionId: 'source-b', profile: 'worker', targetProfile: 'w' }
    ])
    expect(session.getSessionOwner('chat-1')).toEqual({
      connectionId: 'source-b',
      profile: 'worker',
      targetProfile: 'w'
    })
  })

  it('persists one record per chat and rehydrates it', async () => {
    const { session, storage } = await load()

    session.setSessionOwner('chat-1', { connectionId: 'source-a', profile: 'worker' })
    session.setSessionOwner('chat-1', { connectionId: 'source-b', profile: 'worker' })

    expect(storage.readJson<unknown>(RECORDS_KEY)).toEqual([
      ['chat-1', { connectionId: 'source-b', profile: 'worker' }]
    ])

    // "Relaunch": memory gone, storage kept.
    session._resetSessionOwnersForTests()
    expect(session.getSessionOwner('chat-1')).toBeUndefined()

    session.hydrateSessionOwners()
    expect(session.getSessionOwner('chat-1')).toEqual({ connectionId: 'source-b', profile: 'worker' })
  })

  it('answers a scoped read only for the connection and profile it recorded', async () => {
    const { session } = await load()

    session.setSessionOwner('chat-1', { connectionId: 'source-b', profile: 'worker', targetProfile: 'w' })

    expect(session.getSessionOwner('chat-1', { connectionId: 'source-b', profile: 'worker' })).toMatchObject({
      connectionId: 'source-b'
    })
    expect(session.getSessionOwner('chat-1', { connectionId: 'source-a', profile: 'worker' })).toBeUndefined()
    expect(session.getSessionOwner('chat-1', { connectionId: 'source-b', profile: 'other' })).toBeUndefined()
  })

  it('forgets one chat without touching its neighbours', async () => {
    const { session } = await load()

    session.setSessionOwner('chat-1', { connectionId: 'local', profile: 'a' })
    session.setSessionOwner('chat-2', { connectionId: 'local', profile: 'b' })

    session.forgetSessionOwnerForSession('chat-1')

    expect(session.getSessionOwner('chat-1')).toBeUndefined()
    expect(session.getSessionOwner('chat-2')).toEqual({ connectionId: 'local', profile: 'b' })
  })
})

describe('migrating the pre-v2 owner map', () => {
  it('collapses a chat that held two routes to the newest one and clears the old key', async () => {
    const storage = await import('@/lib/storage')

    storage.writeJson(LEGACY_KEY, [
      ['chat-1', { connectionId: 'source-a', profile: 'worker', targetProfile: 'a' }],
      ['chat-1', { connectionId: 'source-b', profile: 'worker', targetProfile: 'b' }],
      ['chat-2', { connectionId: 'local', profile: 'solo' }]
    ])

    const { session } = await load()

    expect(session.getSessionOwners('chat-1')).toEqual([
      { connectionId: 'source-b', profile: 'worker', targetProfile: 'b' }
    ])
    expect(session.getSessionOwner('chat-2')).toEqual({ connectionId: 'local', profile: 'solo' })
    // Moved to v2, and the ambiguous old map is gone.
    expect(Array.isArray(storage.readJson<unknown>(RECORDS_KEY))).toBe(true)
    expect(storage.readJson<unknown>(LEGACY_KEY)).toBeNull()
  })

  it('does not migrate twice, and a present v2 map always wins', async () => {
    const storage = await import('@/lib/storage')

    storage.writeJson(LEGACY_KEY, [['chat-1', { connectionId: 'stale', profile: 'old' }]])
    storage.writeJson(RECORDS_KEY, [['chat-1', { connectionId: 'current', profile: 'new' }]])

    const { session } = await load()

    expect(session.getSessionOwner('chat-1')).toEqual({ connectionId: 'current', profile: 'new' })
    // The legacy map is untouched because v2 answered: nothing was migrated.
    expect(storage.readJson<unknown>(LEGACY_KEY)).toEqual([['chat-1', { connectionId: 'stale', profile: 'old' }]])
  })

  it('skips malformed entries and never throws', async () => {
    const storage = await import('@/lib/storage')

    storage.writeJson(LEGACY_KEY, [
      'junk',
      ['no-route', null],
      ['bad-shape', { connectionId: 7, profile: 'x' }],
      ['good', { connectionId: 'local', profile: 'omar', mode: 'sideways' }]
    ])

    const { session } = await load()

    expect(session.getSessionOwner('good')).toEqual({ connectionId: 'local', profile: 'omar' })
    expect(session.getSessionOwner('no-route')).toBeUndefined()
    expect(session.getSessionOwner('bad-shape')).toBeUndefined()
  })
})
