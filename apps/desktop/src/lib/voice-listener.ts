// The mic's identity on the renderer side (t_c5a41e71).
//
// One chat owns the mic at a time. The backend mints the `listener_id` when the
// voice-input lease is taken (it is the only place that knows a mic is live, so
// a window cannot invent one) and hands it back with the lease reply. This
// module holds that id for the renderer, and a spoken line stamps it.
//
// Why it exists: on 12/1 the mic was armed in one chat while its transcript —
// TV noise, coughs, "um" — was submitted into another, and the agent answered
// in character. The gateway now refuses a line whose id is not the live
// listener of the chat it names, so the id has to travel with the line.
//
// The id is deliberately NOT persisted: after a restart nothing is listening, so
// nothing may claim to be. It lives only as long as the lease that minted it.

let claimed: { listenerId: string; sessionId: string | null } | null = null

/** Record the listener the last lease reply named. A release clears it. */
export function rememberVoiceListener(answer: {
  listener_id?: null | string
  listener_session_id?: null | string
}): void {
  const listenerId = answer.listener_id ?? null
  claimed = listenerId ? { listenerId, sessionId: answer.listener_session_id ?? null } : null
}

/** The live listener's id, or null when this window holds no mic. */
export function currentVoiceListenerId(): null | string {
  return claimed?.listenerId ?? null
}

/** The chat the live listener is bound to, or null when it is not known yet. */
export function currentVoiceListenerSessionId(): null | string {
  return claimed?.sessionId ?? null
}

/** The mic stopped: the next line carries no id until a new lease mints one. */
export function forgetVoiceListener(): void {
  claimed = null
}

/** Test seam. */
export function resetVoiceListenerForTests(): void {
  claimed = null
}
