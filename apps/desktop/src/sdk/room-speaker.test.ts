// @vitest-environment jsdom
// A group room has several owners, so the focused-chat owner ladder answers
// "unresolved" there. The room surface publishes the member whose turn is
// running instead, and the call and scene panes read it from here — so this
// source must be exact: one speaker, her own profile, and null the moment no
// room is on screen (a 1:1 chat keeps the focused owner). Plugin REST follows
// the same source: her clips come from her plugin, not the ambient profile.
import { afterEach, describe, expect, it, vi } from 'vitest'

import { setApiRequestConnection, setApiRequestProfile } from '@/api/client'
import {
  getPluginRestOwner,
  notePluginServingScan,
  PluginChatOwnerUnknownError,
  pluginRest,
  setPluginRestOwner,
  setPluginServingMap
} from '@/api/plugins'
import { host, publishRoomSpeaker } from '@/sdk'
import { $selectedStoredSessionId, $sessions } from '@/store/session'

describe('room speaker', () => {
  it('publishes the girl whose turn is running', () => {
    publishRoomSpeaker({ connectionId: 'local', profile: 'solara', room: 'girls' })

    expect(host.state.roomSpeaker.get()).toEqual({ connectionId: 'local', profile: 'solara', room: 'girls' })
  })

  it('moves to the next girl on the next turn', () => {
    publishRoomSpeaker({ connectionId: 'local', profile: 'aura', room: 'girls' })

    expect(host.state.roomSpeaker.get()?.profile).toBe('aura')
  })

  it('clears with null, so a 1:1 chat goes back to the focused owner', () => {
    publishRoomSpeaker({ connectionId: 'local', profile: 'aura', room: 'girls' })
    publishRoomSpeaker(null)

    expect(host.state.roomSpeaker.get()).toBeNull()
  })

  it('never publishes half a scope: no profile or no room clears instead', () => {
    publishRoomSpeaker({ connectionId: 'local', profile: 'aura', room: 'girls' })
    publishRoomSpeaker({ connectionId: 'local', profile: '   ', room: 'girls' })

    expect(host.state.roomSpeaker.get()).toBeNull()
    publishRoomSpeaker({ connectionId: 'local', profile: 'aura', room: '' })

    expect(host.state.roomSpeaker.get()).toBeNull()
  })

  it('keeps the profile exactly as the room named her, trimmed', () => {
    publishRoomSpeaker({ connectionId: 'local', profile: ' aura ', room: 'girls' })

    expect(host.state.roomSpeaker.get()?.profile).toBe('aura')
  })
})

describe('room speaker owns plugin REST', () => {
  const api = vi.fn(async () => ({ clips: [] }))

  const useDesktop = () =>
    Object.defineProperty(window, 'hermesDesktop', {
      configurable: true,
      value: { api }
    })

  afterEach(() => {
    publishRoomSpeaker(null)
    $sessions.set([])
    $selectedStoredSessionId.set(null)
    api.mockReset()
    api.mockImplementation(async () => ({ clips: [] }))
    notePluginServingScan(Promise.resolve())
    setPluginServingMap(null)
    setPluginRestOwner(null)
    setApiRequestConnection(null)
    setApiRequestProfile(null)
    Reflect.deleteProperty(window, 'hermesDesktop')
  })

  it('follows girl A then girl B, and a clear restores the focused owner', async () => {
    // Earlier atom tests leave a speaker published. A room with no speaker
    // must start unresolved, not inherit that girl.
    publishRoomSpeaker(null)
    useDesktop()
    notePluginServingScan(Promise.resolve())
    setPluginServingMap(null)
    setApiRequestConnection('local')
    setApiRequestProfile('architect')
    $sessions.set([{ connection_id: 'local', id: 'keeper-chat', profile: 'keeper' } as never])
    $selectedStoredSessionId.set('room-chat')

    expect(host.state.focusedChatOwnerState.get()).toEqual({
      owner: null,
      sessionId: 'room-chat',
      status: 'unresolved'
    })
    expect(getPluginRestOwner()).toBeNull()
    await expect(pluginRest('avatar_map', '/clips')).rejects.toBeInstanceOf(PluginChatOwnerUnknownError)

    publishRoomSpeaker({ connectionId: 'local', profile: 'solara', room: 'girls' })

    expect(getPluginRestOwner()).toEqual({ connectionId: 'local', profile: 'solara' })
    await expect(pluginRest('avatar_map', '/clips')).resolves.toEqual({ clips: [] })
    expect(api).toHaveBeenCalledWith(expect.objectContaining({ profile: 'solara' }))
    expect(api).not.toHaveBeenCalledWith(expect.objectContaining({ profile: 'architect' }))

    publishRoomSpeaker({ connectionId: 'room-gw', profile: 'aura', room: 'girls' })

    expect(getPluginRestOwner()).toEqual({ connectionId: 'room-gw', profile: 'aura' })
    api.mockClear()
    await pluginRest('avatar_map', '/clips')
    expect(api).toHaveBeenCalledWith(expect.objectContaining({ connectionId: 'room-gw', profile: 'aura' }))

    $selectedStoredSessionId.set('keeper-chat')

    expect(host.state.focusedChatOwnerState.get()).toEqual({
      owner: { connectionId: 'local', profile: 'keeper' },
      sessionId: 'keeper-chat',
      status: 'owner'
    })
    expect(getPluginRestOwner()).toEqual({ connectionId: 'room-gw', profile: 'aura' })

    publishRoomSpeaker(null)

    expect(host.state.roomSpeaker.get()).toBeNull()
    expect(getPluginRestOwner()).toEqual({ connectionId: 'local', profile: 'keeper' })
  })
})
