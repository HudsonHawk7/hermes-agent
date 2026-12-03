import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

test('Generate stays disabled until the quote returns, then Spark each + total show', async () => {
  let release
  const quoteWait = new Promise(resolve => {
    release = resolve
  })
  const plugin = await loadPlugin({
    quoteWait,
    quoteBody: { spark: { perPart: 162, total: 486, unit: 'Spark' } },
  })
  plugin.actions.setParts(3)
  plugin.actions.setScreen('send')
  let tree = plugin.render()
  let send = findScreen(tree, 'send')
  let generate = findTestId(send, 'sb-generate')
  let spark = findTestId(send, 'sb-spark')
  assert.ok(generate, 'Generate button missing on send (screen 3)')
  assert.equal(generate.props.disabled, true)
  const quoting = plugin.actions.quote()
  tree = plugin.render()
  generate = findTestId(tree, 'sb-generate')
  spark = findTestId(tree, 'sb-spark')
  assert.equal(generate.props.disabled, true)
  assert.match(textOf(spark), /quoting/)
  release()
  await quoting
  tree = plugin.render()
  generate = findTestId(tree, 'sb-generate')
  spark = findTestId(tree, 'sb-spark')
  assert.equal(generate.props.disabled, false)
  const line = textOf(spark)
  assert.match(line, /162/)
  assert.match(line, /each/i)
  assert.match(line, /486/)
  assert.match(line, /total/i)
  const quoteCall = plugin.calls.find(c => c.path === '/quote' || c.path.endsWith('/quote'))
  assert.ok(quoteCall)
  assert.equal(quoteCall.method, 'POST')
  assert.equal(quoteCall.body.parts, 3)
  assert.equal(quoteCall.body.engine.model, 'minimax-h3-i2v')
})
