import type { ComposerStoreWriter } from './composer-store-writer'

/** Fired by Restart now so every open composer stashes its latest keystrokes before the window closes. */
export const FLUSH_COMPOSER_DRAFTS_EVENT = 'hermes:flush-composer-drafts'

const writers = new Map<string, ComposerStoreWriter>()

export function registerComposerWriter(id: string, writer: ComposerStoreWriter): void {
  writers.set(id, writer)
}

export function unregisterComposerWriter(id: string, writer: ComposerStoreWriter): void {
  if (writers.get(id) === writer) writers.delete(id)
}

export function resetComposerWriters(): void {
  writers.clear()
}

/** Flush every mounted chat's writer. A restart must not save only the focused one. */
export function flushAllComposerWriters(): string[] {
  const ids = [...writers.keys()]
  for (const writer of writers.values()) writer.flush()
  return ids
}

export function requestComposerDraftFlush(): string[] {
  const ids = flushAllComposerWriters()
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(FLUSH_COMPOSER_DRAFTS_EVENT))
  }
  return ids
}
