import { describe, expect, it, vi } from 'vitest'

import { roomSpeakerMember } from './canonical-group-activity'
import type { CanonicalRoomMember } from './canonical-groups'
import type { RoomLogEvent, RoomMemberActivity } from './group-room-status'

const { host } = vi.hoisted(() => ({ host: {} as Record<string, unknown> }))

vi.mock('@hermes/plugin-sdk', async () => {
  const { pluginSdkMock } = await import('./group-test-utils')

  return pluginSdkMock(host)
})

// GM 12/1: in a room the call and scene panes follow the girl whose turn is
// running, with no manual "pick who this pane is for". A canonical room's turns
// run on the gateway, so the speaker is read from the room's own live task rows
// and log — never from a focused chat, which a room does not have.

const seat = (profile: string): CanonicalRoomMember => ({
  member_id: profile,
  profile,
  handle: profile,
  target: { kind: 'local', profile }
})

const solara = seat('solara')
const aura = seat('aura')
const members = [solara, aura]

const row = (member_id: string, status: string, started_at?: number): RoomMemberActivity =>
  ({ member_id, status, ...(started_at === undefined ? {} : { started_at }) })

const line = (seq: number, member_id: string): RoomLogEvent => ({
  seq,
  kind: 'message.member',
  payload: { member_id },
  actor: { kind: 'member', id: member_id }
})

describe('roomSpeakerMember', () => {
  it('follows the turn that just opened: solara, then aura, with no pick', () => {
    expect(roomSpeakerMember([row('solara', 'working', 10)], [], members)?.profile).toBe('solara')
    expect(roomSpeakerMember([row('aura', 'working', 20)], [], members)?.profile).toBe('aura')
  })

  it('when two turns run at once the one that started last is speaking', () => {
    expect(roomSpeakerMember([row('solara', 'working', 10), row('aura', 'working', 20)], [], members)?.profile).toBe('aura')
    expect(roomSpeakerMember([row('aura', 'working', 10), row('solara', 'working', 20)], [], members)?.profile).toBe('solara')
  })

  it('keeps the last member whose line landed when nothing is running; her clips may still play', () => {
    expect(roomSpeakerMember([], [line(1, 'solara'), line(2, 'aura')], members)?.profile).toBe('aura')
    expect(roomSpeakerMember([], [line(1, 'aura'), line(2, 'solara')], members)?.profile).toBe('solara')
  })

  it('a running turn outranks the last line: the next member speaks over the old one', () => {
    expect(roomSpeakerMember([row('aura', 'working', 20)], [line(1, 'solara')], members)?.profile).toBe('aura')
  })

  it('reads a line whose author is only in the actor, the room log shape newer gateways send', () => {
    const events: RoomLogEvent[] = [{ seq: 3, kind: 'message.member', payload: {}, actor: { kind: 'member', id: 'solara' } }]

    expect(roomSpeakerMember([], events, members)?.profile).toBe('solara')
  })

  it('ignores a queued row and a member the roster does not seat', () => {
    expect(roomSpeakerMember([row('aura', 'queued'), row('ghost', 'working', 5)], [], members)).toBe(solara)
    expect(roomSpeakerMember([row('ghost', 'working', 5)], [], members)).toBe(solara)
  })

  it('seeds a room nobody has spoken in from its first seated member, not an owner-less error', () => {
    expect(roomSpeakerMember([], [], members)?.profile).toBe('solara')
    expect(roomSpeakerMember(undefined, [], [])).toBeNull()
    // A seat with no profile (a peer that borrows none) cannot scope a pane; the next seat answers.
    expect(roomSpeakerMember([], [], [{ member_id: 'x', profile: '', handle: 'x' }, aura])?.profile).toBe('aura')
  })
})
