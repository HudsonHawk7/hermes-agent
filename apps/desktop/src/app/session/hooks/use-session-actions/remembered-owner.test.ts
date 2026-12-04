import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { $sessions, _resetSessionOwnersForTests, getSessionOwner, setSessionOwner } from '@/store/session'
import type { SessionInfo } from '@/types/hermes'

import { rememberedOwnerForResume } from './remembered-owner'

const REMOTE = { connectionId: 'ssh-proxmox', profile: 'bot' }

describe('rememberedOwnerForResume', () => {
  beforeEach(() => {
    _resetSessionOwnersForTests({ storage: true })
    $sessions.set([])
  })

  afterEach(() => {
    _resetSessionOwnersForTests({ storage: true })
    $sessions.set([])
  })

  it('keeps the hint of a session with no row (hidden Bot Chat)', () => {
    setSessionOwner('stored-1', REMOTE)

    expect(rememberedOwnerForResume('stored-1')).toMatchObject(REMOTE)
    expect(getSessionOwner('stored-1')).toMatchObject(REMOTE)
  })

  it('drops a hint an untagged row contradicts (#97809)', () => {
    setSessionOwner('stored-1', REMOTE)
    $sessions.set([{ id: 'stored-1' } as SessionInfo])

    expect(rememberedOwnerForResume('stored-1')).toBeUndefined()
    expect(getSessionOwner('stored-1')).toBeUndefined()
  })
})
