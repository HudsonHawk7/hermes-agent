import assert from 'node:assert/strict'
import { test } from 'node:test'

import { pendingRows, progressLine, runSelected, selectAll, selectNone, toggle } from '../src/review-panel.mjs'

const SET = {
  sceneSet: 'desk-call',
  segments: [
    { id: 'base-sit-01', name: 'Sit', kind: 'base', state: 'pending', file: 'D:\\clips\\base-sit-01.mp4', tags: { outfit: 'sweater' } },
    { id: 'base-ready', name: 'Already', kind: 'base', state: 'ready', file: 'D:\\clips\\base-ready.mp4', tags: { outfit: 'sweater' } },
    { id: 'spark-wave', name: 'Wave', kind: 'spark', state: 'pending', file: 'D:\\clips\\spark-wave.mp4', tags: { outfit: ['sweater', 'skirt'] } },
    { id: 'bridge-stand-up-o3', name: 'Stand', kind: 'bridge', state: 'pending', file: 'D:\\clips\\bridge.mp4', tags: {} },
    { id: 'missing-one', name: 'Gone', kind: 'base', state: 'missing', file: '', tags: {} },
  ],
}

test('a ready clip is not in the pending list, and nothing is selected until he checks a box', () => {
  const rows = pendingRows(SET)
  assert.deepEqual(rows.map(row => row.id), ['base-sit-01', 'spark-wave', 'bridge-stand-up-o3'])
  assert.equal(rows.some(row => row.state === 'ready'), false)
  assert.deepEqual(selectNone(), [])
  assert.notDeepEqual(selectAll(rows), selectNone())
})

test('a failed clip stays selected and the ones before it do not', async () => {
  const rows = pendingRows(SET)
  const seen = []
  const result = await runSelected({
    rows,
    selected: selectAll(rows),
    verb: 'approve',
    post: async (verb, row) => {
      seen.push([verb, row.id])
      if (row.id === 'spark-wave') {
        throw new Error('the route refused spark-wave')
      }
    },
  })
  assert.deepEqual(seen, [
    ['approve', 'base-sit-01'],
    ['approve', 'spark-wave'],
    ['approve', 'bridge-stand-up-o3'],
  ])
  assert.deepEqual(result.selected, ['spark-wave'])
  assert.equal(result.errors['spark-wave'], 'the route refused spark-wave')
  assert.equal(result.done, 2)
  assert.equal(result.total, 3)
  assert.equal(result.line, '2 of 3 approved')
})

test('an empty selection does not call the route', async () => {
  let calls = 0
  const result = await runSelected({
    rows: pendingRows(SET),
    selected: selectNone(),
    verb: 'approve',
    post: async () => { calls += 1 },
  })
  assert.equal(calls, 0)
  assert.equal(result.line, 'Nothing is selected.')
  assert.deepEqual(result.selected, [])
})

test('select, outfit and reject progress', async () => {
  const rows = pendingRows(SET)
  assert.equal(rows[0].outfit, 'sweater')
  assert.equal(rows[1].outfit, 'sweater, skirt')
  assert.equal(rows[2].outfit, '')
  assert.equal(rows[0].words, 'Sit')
  const withWords = pendingRows({
    segments: [{ id: 'made-1', name: 'Smile', kind: 'spark', state: 'pending', tags: { words: 'smile for me' } }],
  })
  assert.equal(withWords[0].words, 'smile for me')
  let selected = toggle(selectNone(), 'spark-wave')
  selected = toggle(selected, 'base-sit-01')
  selected = toggle(selected, 'spark-wave')
  assert.deepEqual(selected, ['base-sit-01'])
  const seen = []
  const result = await runSelected({
    rows,
    selected: ['bridge-stand-up-o3', 'base-sit-01'],
    verb: 'reject',
    post: async (verb, row) => { seen.push([verb, row.id]) },
  })
  assert.deepEqual(seen, [['reject', 'base-sit-01'], ['reject', 'bridge-stand-up-o3']])
  assert.equal(result.line, '2 of 2 rejected')
  assert.equal(progressLine(12, 48, 'approve'), '12 of 48 approved')
  assert.deepEqual(result.selected, [])
})

test('a route that answers no keeps that clip selected', async () => {
  const rows = pendingRows(SET).slice(0, 1)
  const result = await runSelected({
    rows,
    selected: selectAll(rows),
    verb: 'approve',
    post: async () => ({ ok: false, error: 'waiting for the GM' }),
  })
  assert.deepEqual(result.selected, ['base-sit-01'])
  assert.equal(result.errors['base-sit-01'], 'waiting for the GM')
  assert.equal(result.done, 0)
})
