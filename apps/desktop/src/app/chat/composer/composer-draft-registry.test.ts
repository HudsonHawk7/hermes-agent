import { afterEach, describe, expect, it } from 'vitest'

import { createComposerStoreWriter } from './composer-store-writer'
import { flushAllComposerWriters, registerComposerWriter, resetComposerWriters, unregisterComposerWriter } from './composer-draft-registry'

describe('composer draft registry', () => {
  const stores: Array<Map<string, string>> = []

  afterEach(() => {
    resetComposerWriters()
    for (const store of stores) store.clear()
  })

  function writer(id: string) {
    const store = new Map<string, string>()
    stores.push(store)
    const created = createComposerStoreWriter(value => store.set(id, value))
    registerComposerWriter(id, created)
    return { store, created }
  }

  it('flushes every open chat, not only the one that was focused', () => {
    const first = writer('chat-1')
    const second = writer('chat-2')
    first.created.typing('keep the first')
    first.created.typing('keep the first still')
    second.created.typing('keep the second')
    second.created.typing('keep the second still')

    expect(first.store.get('chat-1')).toBe('keep the first')
    expect(second.store.get('chat-2')).toBe('keep the second')
    expect(flushAllComposerWriters().sort()).toEqual(['chat-1', 'chat-2'])
    expect(first.store.get('chat-1')).toBe('keep the first still')
    expect(second.store.get('chat-2')).toBe('keep the second still')
  })

  it('drops a writer when its chat unmounts', () => {
    const first = writer('chat-1')
    first.created.typing('keep')
    first.created.typing('keep more')
    unregisterComposerWriter('chat-1', first.created)
    expect(flushAllComposerWriters()).toEqual([])
    expect(first.store.get('chat-1')).toBe('keep')
  })
})
