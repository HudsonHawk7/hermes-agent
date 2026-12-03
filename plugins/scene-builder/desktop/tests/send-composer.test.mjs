// AC (a): Generate on the Send screen makes the card through POST /send and types it into her chat
// through host.composer.submit. "sent to <girl>" shows only after submit resolves true; a composer
// that refuses, or a chat that moved, is a named failure and never "sent".
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

const CARD = [
  'Scene card for probe.',
  'kind: video',
  'who: Judson and Solara',
  'place: the porch at dusk',
  'outfit: the red dress',
  'action: she turns and laughs',
  'engine.model: minimax-h3-i2v',
  'loras: h3-mystic-xxx-v5 0.5, h3-better-motion 0.6, h3-vbvr-video-reasoning 0.8',
  'parts: 1',
  'spark: 162 per part, 162 total Spark',
].join('\n')

async function ready(plugin) {
  plugin.actions.setField('who', 'Judson and Solara')
  plugin.actions.setField('place', 'the porch at dusk')
  plugin.actions.setField('outfit', 'the red dress')
  plugin.actions.setField('action', 'she turns and laughs')
  plugin.actions.setScreen('send')
  await plugin.actions.quote()
}

function status(plugin) {
  return findTestId(findScreen(plugin.render(), 'send'), 'sb-send-status')
}

test('Generate: POST /send with the scene, then host.composer.submit with the card; sent only after submit', async () => {
  let release
  const submitWait = new Promise(resolve => {
    release = resolve
  })
  const plugin = await loadPlugin({
    sendBody: body => ({ ok: true, message: CARD, card: body }),
    sessionId: 'sess-42',
    composerSubmit: async () => {
      await submitWait
      return true
    },
  })
  await ready(plugin)
  assert.equal(status(plugin).props['data-send'], 'idle')
  const generating = plugin.actions.generate()
  await new Promise(resolve => setTimeout(resolve, 0))
  await new Promise(resolve => setTimeout(resolve, 0))
  const sendCall = plugin.calls.find(c => c.path === '/send' || c.path.endsWith('/send'))
  assert.ok(sendCall, 'POST /send was not called')
  assert.equal(sendCall.method, 'POST')
  assert.equal(sendCall.body.sendTo, 'probe')
  assert.equal(sendCall.body.focusedProfile, 'probe')
  assert.equal(sendCall.body.who, 'Judson and Solara')
  assert.equal(sendCall.body.place, 'the porch at dusk')
  assert.equal(sendCall.body.wardrobe, 'the red dress')
  assert.equal(sendCall.body.action, 'she turns and laughs')
  assert.equal(sendCall.body.engine.model, 'minimax-h3-i2v')
  assert.equal(plugin.composerCalls.length, 1, 'composer.submit was not called once')
  assert.equal(plugin.composerCalls[0].sessionId, 'sess-42')
  assert.equal(plugin.composerCalls[0].text, CARD, 'the composer did not get the exact /send message')
  // submit has not resolved: still sending, never "sent" early
  assert.equal(status(plugin).props['data-send'], 'sending')
  assert.doesNotMatch(textOf(status(plugin)), /sent to/)
  release()
  await generating
  const line = status(plugin)
  assert.equal(line.props['data-send'], 'sent')
  assert.equal(textOf(line), 'sent to probe')
  assert.ok(plugin.calls.filter(c => c.path.endsWith('/results')).length >= 2, 'results were not reloaded after the send')
})

test('a composer that refuses the card is a named failure, not "sent"', async () => {
  const plugin = await loadPlugin({
    sendBody: { ok: true, message: CARD },
    composerSubmit: () => false,
  })
  await ready(plugin)
  await plugin.actions.generate()
  const line = status(plugin)
  assert.equal(line.props['data-send'], 'error')
  assert.match(textOf(line), /not sent: .*no open composer/)
  assert.doesNotMatch(textOf(line), /sent to/)
  assert.equal(plugin.composerCalls.length, 1)
})

test('no focused session means nothing is typed anywhere', async () => {
  const plugin = await loadPlugin({ sendBody: { ok: true, message: CARD }, sessionId: null })
  await ready(plugin)
  await plugin.actions.generate()
  assert.equal(plugin.composerCalls.length, 0)
  assert.equal(status(plugin).props['data-send'], 'error')
})

test('the chat moving to another profile while the card is made is refused before submit', async () => {
  const plugin = await loadPlugin({
    sendBody: body => {
      plugin.setGirl('aura-never-a-real-send')
      return { ok: true, message: CARD, card: body }
    },
  })
  await ready(plugin)
  await plugin.actions.generate()
  assert.equal(plugin.composerCalls.length, 0, 'the card was typed into the wrong chat')
  const line = status(plugin)
  assert.equal(line.props['data-send'], 'error')
  assert.match(textOf(line), /chat changed to aura-never-a-real-send/)
})

test('a /send failure shows the server reason and never touches the composer', async () => {
  const plugin = await loadPlugin({
    sendBody: () => {
      throw new Error('focused profile is probe, not solara')
    },
  })
  await ready(plugin)
  await plugin.actions.generate()
  assert.equal(plugin.composerCalls.length, 0)
  const line = status(plugin)
  assert.equal(line.props['data-send'], 'error')
  assert.match(textOf(line), /focused profile is probe, not solara/)
})

test('the Send screen has one action: Generate. No dead second button', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('send')
  const send = findScreen(plugin.render(), 'send')
  const buttons = []
  const walk = node => {
    if (!node || typeof node !== 'object') return
    if (node.type === 'Button' || node.type === 'button') buttons.push(node)
    const kids = node.props && node.props.children
    for (const kid of Array.isArray(kids) ? kids : [kids]) walk(kid)
  }
  walk(send)
  assert.equal(buttons.length, 1)
  assert.equal(buttons[0].props['data-testid'], 'sb-generate')
})
