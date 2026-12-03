// The Review panel in the avatar-map pane. Lists the open set's pending clips.
// Each row plays muted and looped. Nothing is selected until he checks a box.
// Relative imports are dropped by build.mjs; media.mjs and review-panel.mjs are earlier in ORDER.
import { Button } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { mediaUrl } from './media.mjs'
import { pendingRows, runSelected, selectAll, selectNone, toggle } from './review-panel.mjs'

export function ReviewPanel({ set, post, onDone }) {
  const rows = pendingRows(set)
  const setId = set && set.sceneSet
  const [selected, setSelected] = useState(selectNone())
  const [errors, setErrors] = useState({})
  const [line, setLine] = useState('')
  const [running, setRunning] = useState(false)
  useEffect(() => {
    setSelected(selectNone())
    setErrors({})
    setLine('')
  }, [setId])
  if (!set || rows.length === 0) {
    return null
  }
  const run = async verb => {
    if (running) {
      return
    }
    setRunning(true)
    setErrors({})
    try {
      const result = await runSelected({
        rows, selected, verb, post,
        onStep: step => setLine(step.line),
      })
      setSelected(result.selected)
      setErrors(result.errors)
      setLine(result.line)
      if (result.done > 0 && onDone) {
        await onDone()
      }
    } finally {
      setRunning(false)
    }
  }
  return jsxs('section', {
    'data-testid': 'avatar-review',
    className: 'flex flex-col gap-2 rounded-lg border border-(--ui-stroke-tertiary) p-2',
    children: [
      jsx('b', { children: 'Review' }),
      jsx('span', { className: 'text-(--ui-text-tertiary)', children: `${rows.length} pending` }),
      jsxs('div', { className: 'flex flex-wrap gap-1', children: [
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-review-all', disabled: running, onClick: () => setSelected(selectAll(rows)), children: 'Select all' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-review-none', disabled: running, onClick: () => setSelected(selectNone()), children: 'Select none' }),
      ] }),
      jsx('div', { className: 'flex max-h-80 flex-col gap-2 overflow-y-auto', children: rows.map(row => {
        const src = mediaUrl(row.file)
        const checked = selected.includes(row.id)
        return jsxs('label', {
          'data-testid': `avatar-review-row-${row.id}`,
          className: 'flex items-start gap-2',
          children: [
            jsx('input', {
              type: 'checkbox',
              'data-testid': `avatar-review-check-${row.id}`,
              checked, disabled: running,
              onChange: () => setSelected(current => toggle(current, row.id)),
            }),
            src
              ? jsx('video', {
                'data-testid': `avatar-review-player-${row.id}`,
                src, muted: true, loop: true, autoPlay: true, playsInline: true,
                style: { width: '72px', height: '96px', objectFit: 'cover', background: '#000' },
              })
              : jsx('span', {
                'data-testid': `avatar-review-player-${row.id}`,
                className: 'flex items-center justify-center border border-dashed text-[0.65rem]',
                style: { width: '72px', height: '96px' },
                children: 'no picture',
              }),
            jsxs('span', { className: 'flex min-w-0 flex-1 flex-col gap-0.5', children: [
              jsx('span', { className: 'truncate font-mono', children: row.id }),
              jsx('span', { children: `${row.kind || 'unknown kind'} · ${row.outfit || 'no outfit'}` }),
              errors[row.id] ? jsx('span', { 'data-testid': `avatar-review-error-${row.id}`, style: { color: 'var(--ui-red)' }, children: errors[row.id] }) : null,
            ] }),
          ],
        }, row.id)
      }) }),
      line ? jsx('span', { 'data-testid': 'avatar-review-progress', children: line }) : null,
      jsxs('div', { className: 'flex flex-wrap gap-1', children: [
        jsx(Button, { size: 'sm', 'data-testid': 'avatar-review-approve', disabled: running, onClick: () => run('approve'), children: 'Approve selected' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-review-reject', disabled: running, onClick: () => run('reject'), children: 'Reject selected' }),
      ] }),
    ],
  })
}
