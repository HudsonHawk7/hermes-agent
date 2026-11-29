import { sessionRoute } from '@/app/routes'

/**
 * After the staged swap, open the chat the GM was in. A resume atom alone does
 * not change the hash, so a cold start would land on a fresh draft.
 */
export function reopenStagedChat(
  sessionId: string,
  resume: (id: string) => void,
  navigate: (to: string) => void
): void {
  const id = sessionId.trim()
  if (!id) return
  resume(id)
  navigate(sessionRoute(id))
}
