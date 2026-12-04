// A group room has several owners, so the focused-chat owner ladder answers
// "unresolved" there. The room surface publishes the member whose turn is
// running instead, and the call and scene panes read it from here — so this
// source must be exact: one speaker, her own profile, and null the moment no
// room is on screen (a 1:1 chat keeps the focused owner).
import { describe, expect, it } from 'vitest'

import { host, publishRoomSpeaker } from '@/sdk'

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
