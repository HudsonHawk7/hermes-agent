import assert from 'node:assert/strict'
import { test } from 'node:test'

import { claimPhrase, holdLine, releasePhrase, routeWords, afterPricePaint, PRICE_ON_SCREEN_MS } from '../src/chips.mjs'
import { admit, append } from '../src/queue.mjs'

test('empty words are ignored and never become a new move', () => {
  assert.deepEqual(routeWords('  ', []), { kind: 'ignore' })
  assert.deepEqual(routeWords(null, []), { kind: 'ignore' })
})

test('a ready chip plays and anything else is a new move', () => {
  const chips = [{ words: 'lean in', kind: 'ready', segmentId: 'closer-lean-01' }]
  assert.equal(routeWords('Lean in', chips).kind, 'ready')
  assert.equal(routeWords('stand up', chips).kind, 'new')
})

test('the hold line names the price that was shown', () => {
  assert.equal(holdLine('not measured'), 'okay, hold on a sec · not measured')
  assert.throws(() => holdLine(''), /price line/)
})

test('a phrase already rendering is not claimed again', async () => {
  const held = new Set()
  assert.equal(claimPhrase(held, '  '), null)
  let started = 0
  let release
  const gate = new Promise(resolve => { release = resolve })
  async function speak(words) {
    const key = claimPhrase(held, words)
    if (!key) return 0
    started += 1
    await gate
    releasePhrase(held, key)
    return 1
  }
  const pending = Promise.all([speak('Stand up'), speak('stand up')])
  assert.equal(started, 1)
  assert.equal(claimPhrase(held, 'Stand up'), null)
  release()
  const counts = await pending
  assert.equal(counts[0] + counts[1], 1)
  assert.equal(claimPhrase(held, 'Stand up'), 'stand up')
})

test('a clip that is not ready is not played', () => {
  assert.equal(admit({ id: 'x', state: 'pending' }).play, false)
  assert.equal(admit({ id: 'x', state: 'ready', anchorIn: 'A1' }, 'A0').play, false)
  const player = { queue: [] }
  assert.equal(append(player, { id: 'x', state: 'ready' }).play, true)
  assert.deepEqual(player.queue, ['x'])
  append(player, { id: 'x', state: 'ready' })
  assert.deepEqual(player.queue, ['x'])
})

test('the price line is not painted in the same turn the render would post', async () => {
  let painted = false
  const pending = afterPricePaint(() => new Promise(resolve => {
    setTimeout(() => { painted = true; resolve() }, 0)
  }))
  assert.equal(painted, false, 'a same-turn post would start before the line is on screen')
  await pending
  assert.equal(painted, true)
})

test('the price beat is long enough for a hidden shot and short of a client timeout', () => {
  assert.equal(PRICE_ON_SCREEN_MS >= 1000, true, 'one frame is not long enough for the hidden shot')
  assert.equal(PRICE_ON_SCREEN_MS <= 3000, true, 'longer than this and the held render times the client out')
})
