import { atom } from 'nanostores'

/** A kanban card the bot page asks the `/kanban` page to open. The kanban
 *  plugin consumes and clears it, the same one-shot handoff `$newTaskLane`
 *  uses for a new task. */
export const $kanbanFocusTask = atom<null | string>(null)

export function focusKanbanCard(taskId: string): void {
  $kanbanFocusTask.set(taskId)
}
