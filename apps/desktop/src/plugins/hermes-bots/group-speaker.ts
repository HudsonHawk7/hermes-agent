/**
 * Who is speaking in the group room the user has open.
 *
 * A room has several owners, so `host.state.focusedSessionOwner` answers
 * `unresolved` there and the call and scene panes would sit behind "pick who
 * this pane is for" — the user would pick a girl by hand every turn (GM 12/1:
 * "the group chat too needs the call functionality or a way to do a pick for
 * each turn automatically").
 *
 * The room knows the turn order, so it publishes the member whose turn is
 * running as the SDK's room speaker and keeps her there until the next member
 * speaks: her clips are still playing her line when her turn ends, so the pane
 * must not jump away from her mid-line. The panes read the result through
 * `host.state.roomSpeaker`.
 *
 * Nothing here speaks. room_voices still plays every line in the speaker's own
 * voice through one player, so a room never has two players talking over each
 * other.
 */
import { publishRoomSpeaker } from '@hermes/plugin-sdk'

import { $groupChats, $groupChatWorkspace } from './group-chat'
import type { GroupChatRoom } from './group-chat'
import type { GroupMember } from './types'

interface RoomSpeaker {
  connectionId: string
  profile: string
}

/** Last member heard in each room. Kept after her turn ends; her line is still playing. */
const lastSpeakerByRoom = new Map<string, RoomSpeaker>()

const speakerProfile = (member: GroupMember) =>
  String(member.route?.targetProfile ?? member.targetProfile ?? member.name ?? '').trim()

/**
 * The room's first member with a profile — the seed used before anyone has
 * spoken. A freshly opened room otherwise answers `unresolved` until its first
 * turn, and the panes show "no chat owner yet" as an error instead of a girl.
 * The first speaker replaces her the moment the turn opens.
 */
function firstMemberSpeaker(rooms: Record<string, GroupChatRoom>, room: string): null | RoomSpeaker {
  for (const member of rooms[room]?.members || []) {
    const profile = speakerProfile(member)

    if (profile) {
      return { connectionId: String(member.connectionId || '').trim(), profile }
    }
  }

  return null
}

/** Publish for whichever room is on screen — null while no room is open. */
function publishOpenRoomSpeaker(rooms: Record<string, GroupChatRoom> = $groupChats.get()): void {
  const room = $groupChatWorkspace.get()
  const speaker = room ? lastSpeakerByRoom.get(room) ?? firstMemberSpeaker(rooms, room) : null

  publishRoomSpeaker(room && speaker ? { connectionId: speaker.connectionId, profile: speaker.profile, room } : null)
}

/** A member's turn just started: she is the room's speaker from now on. */
export function noteGroupSpeaker(room: string, member: GroupMember): void {
  const key = String(room || '').trim()
  const profile = speakerProfile(member)

  if (!key || !profile) {
    return
  }

  lastSpeakerByRoom.set(key, { connectionId: String(member.connectionId || '').trim(), profile })

  if ($groupChatWorkspace.get() === key) {
    publishOpenRoomSpeaker()
  }
}

// Opening another room, opening a 1:1 bot, closing the room's tab and the
// in-panel Back button all move this atom: the panes follow a speaker only
// while her room is the surface on screen.
$groupChatWorkspace.subscribe(() => publishOpenRoomSpeaker())

// A disbanded room must not leave a speaker behind for the next room to
// inherit, and a room opened before its members were read re-seeds as soon as
// they arrive. publishRoomSpeaker is idempotent, so a plain re-read is safe.
$groupChats.subscribe((rooms: Record<string, GroupChatRoom>) => {
  for (const room of [...lastSpeakerByRoom.keys()]) {
    if (!rooms[room] || rooms[room].tombstone) {
      lastSpeakerByRoom.delete(room)
    }
  }

  publishOpenRoomSpeaker(rooms)
})
