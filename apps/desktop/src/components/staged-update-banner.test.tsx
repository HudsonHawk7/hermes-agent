import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { createComposerStoreWriter } from '@/app/chat/composer/composer-store-writer'
import { registerComposerWriter, requestComposerDraftFlush, resetComposerWriters } from '@/app/chat/composer/composer-draft-registry'

import { STAGED_UPDATE_DONE, STAGED_UPDATE_READY, STAGED_UPDATE_RESTART, StagedUpdateBanner, StagedUpdateBannerHost } from './staged-update-banner'

afterEach(() => {
  resetComposerWriters()
  cleanup()
})

describe('staged update banner', () => {
  it('shows the banner and does not restart until Restart now, and the typed draft is saved first', () => {
    const store = new Map<string, string>()
    const writer = createComposerStoreWriter(value => store.set('chat-1', value))
    registerComposerWriter('chat-1', writer)
    writer.typing('keep this')
    writer.typing('keep this text')
    const restart = vi.fn()

    render(
      <StagedUpdateBanner
        onRestart={() => {
          requestComposerDraftFlush()
          restart()
        }}
        status={{ ready: true, updated: false, sessionId: 'chat-1', profile: 'hera', stagedCommit: 'abc' }}
      />
    )

    expect(screen.getByText(STAGED_UPDATE_READY)).toBeTruthy()
    expect(screen.getByRole('button', { name: STAGED_UPDATE_RESTART })).toBeTruthy()
    expect(restart).not.toHaveBeenCalled()
    expect(store.get('chat-1')).toBe('keep this')

    fireEvent.click(screen.getByRole('button', { name: STAGED_UPDATE_RESTART }))

    expect(store.get('chat-1')).toBe('keep this text')
    expect(restart).toHaveBeenCalledTimes(1)
  })

  it('shows Updated after a restart and does not offer another restart', () => {
    const restart = vi.fn()
    render(
      <StagedUpdateBanner
        onRestart={restart}
        status={{ ready: false, updated: true, sessionId: 'chat-1', profile: 'hera', stagedCommit: null }}
      />
    )
    expect(screen.getByText(STAGED_UPDATE_DONE)).toBeTruthy()
    expect(screen.queryByRole('button', { name: STAGED_UPDATE_RESTART })).toBeNull()
    expect(restart).not.toHaveBeenCalled()
  })

  it('a ready poll never restarts; the click flushes before it asks to restart', async () => {
    const order: string[] = []
    const readStatus = vi.fn(async () => ({
      ready: true,
      updated: false,
      sessionId: 'chat-1',
      profile: 'hera',
      stagedCommit: 'abc'
    }))
    render(
      <StagedUpdateBannerHost
        ack={async () => ({ ok: true })}
        flush={() => order.push('flush')}
        pollMs={60_000}
        profile="hera"
        readStatus={readStatus}
        restart={async () => {
          order.push('restart')
          return { ok: false, error: 'held' }
        }}
        sessionId="chat-1"
      />
    )

    expect(await screen.findByText(STAGED_UPDATE_READY)).toBeTruthy()
    expect(order).toEqual([])

    fireEvent.click(screen.getByRole('button', { name: STAGED_UPDATE_RESTART }))
    expect(order).toEqual(['flush', 'restart'])
    expect(await screen.findByText('held')).toBeTruthy()
  })
})
