/** Camera frames for the next turn of the focused chat.

 *  Bytes stay in this map until submit flushes them through `image.attach_bytes`
 *  with `privacy: true`. Nothing here writes a file. */
import { getPluginRestOwner } from '@/api/plugins'
import { $activeSessionId, $selectedStoredSessionId } from '@/store/session'

import { resolveComposerAddress } from './composer'
import { assertPaneMayDrive } from './pane-profile'

type GatewayRequest = (method: string, params: Record<string, unknown>) => Promise<unknown>

const held = new Map<string, Uint8Array[]>()

function focusedKey(): string {
  const id = $activeSessionId.get() || $selectedStoredSessionId.get()
  const { stored } = resolveComposerAddress(id)

  return stored || id || ''
}

function toBase64(bytes: Uint8Array): string {
  let binary = ''

  for (const byte of bytes) {
    binary += String.fromCharCode(byte)
  }

  return btoa(binary)
}

export function resetPrivacyFrames(): void {
  held.clear()
}

/** Send held frames for one session and name where each one staged.
 *
 * Called from the submit path, not the pane: the staged path has to ride the
 * same submit as an image attachment, or the turn carries no frame at all. The
 * gateway keeps no copy past the turn, so the path is the only hand-off. */
export async function flushPrivacyFrames(sessionId: string, request: GatewayRequest): Promise<string[]> {
  const key = sessionId.trim()
  const frames = key ? held.get(key) : undefined

  if (key) {
    held.delete(key)
  }

  if (!frames?.length) {
    return []
  }

  const staged: string[] = []

  for (const bytes of frames) {
    const reply = (await request('image.attach_bytes', {
      content_base64: toBase64(bytes),
      filename: 'camera.jpg',
      privacy: true,
      session_id: key
    })) as { path?: unknown } | null | undefined

    const path = typeof reply?.path === 'string' ? reply.path.trim() : ''

    if (!path) {
      // No path means the frame staged nowhere and cannot ride this turn. Say so
      // instead of letting the turn go out looking like it carried a frame.
      throw new Error('image.attach_bytes staged no path for a held camera frame')
    }

    staged.push(path)
  }

  return staged
}

export function createPromptHost() {
  return {
    /** Hold `blob` for the next turn of the focused chat. Memory only. */
    attachImage: async (blob: Blob): Promise<{ bytes: number; held: true }> => {
      const owner = getPluginRestOwner()

      assertPaneMayDrive(owner?.profile ?? null, 'prompt.attachImage')

      const key = focusedKey()

      if (!key) {
        throw new Error('prompt.attachImage needs a focused chat')
      }

      const bytes = new Uint8Array(await blob.arrayBuffer())
      const list = held.get(key) ?? []

      list.push(bytes)
      held.set(key, list)

      return { bytes: bytes.byteLength, held: true }
    }
  }
}

export type PromptHost = ReturnType<typeof createPromptHost>
