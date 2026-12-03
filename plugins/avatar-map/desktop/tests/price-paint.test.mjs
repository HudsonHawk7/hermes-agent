import assert from 'node:assert/strict'
import { test } from 'node:test'

import { PRICE_ON_SCREEN_MS } from '../src/chips.mjs'
import { loadPlugin } from './load-bundle.mjs'

function findTestId(node, id, seen = new Set()) {
  if (!node || typeof node !== 'object' || seen.has(node)) return null
  seen.add(node)
  if (node.props && node.props['data-testid'] === id) return node
  const kids = node.props && node.props.children
  const list = Array.isArray(kids) ? kids.flat() : kids ? [kids] : []
  for (const kid of list) {
    if (!kid || typeof kid !== 'object') continue
    const next = typeof kid.type === 'function' ? kid.type(kid.props) : kid
    const found = findTestId(next, id, seen)
    if (found) return found
  }
  return null
}

function quoteLine(path) {
  if (path === '/moves/quote') return { ok: true, line: 'not measured' }
}

test('a new move paints the price line before it posts the render', async () => {
  const { actions, calls, contributions } = await loadPlugin({ onRest: quoteLine })
  await actions.open()
  const route = contributions.find(entry => entry.area === 'routes')
  const started = Date.now()
  const pending = actions.newMove('stand up')
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(calls.some(call => call.path === '/moves/render'), false, 'the render is not posted in the same turn as the price line')
  const page = route.render()
  const hold = findTestId(page.type(page.props), 'hold-line')
  assert.ok(hold, 'the price line is on the call screen before the render starts')
  assert.match(String(hold.props.children), /not measured/)
  await pending
  const renders = calls.filter(call => call.path === '/moves/render')
  assert.equal(renders.length, 1)
  assert.equal(renders[0].method, 'POST')
  assert.ok(Date.now() - started >= PRICE_ON_SCREEN_MS - 100, 'the post waits until the line has been on screen')
})

test('a quote that fails does not wait out the price beat', async () => {
  const { actions, calls } = await loadPlugin({
    onRest: path => {
      if (path === '/moves/quote') throw new Error('no price')
    },
  })
  await actions.open()
  const started = Date.now()
  await actions.newMove('stand up')
  assert.equal(calls.some(call => call.path === '/moves/render'), false)
  assert.ok(Date.now() - started < 500, 'a failed quote does not hold the screen for the price beat')
})
