import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

function click(node) {
  const fn = node && node.props && node.props.onClick
  assert.equal(typeof fn, 'function', 'missing click')
  return fn({ target: { value: node.props.value } })
}

test('refine sheet shows Edit, Again and Make it a clip, and mood is a chip group', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('results')
  await click(findTestId(plugin.render(), 'sb-refine-clip-new'))
  const tree = plugin.render()
  assert.ok(findScreen(tree, 'refine'))
  assert.match(textOf(findTestId(tree, 'sb-refine-source')), /clip-new/)
  assert.match(textOf(findTestId(tree, 'sb-refine-edit')), /Edit this picture/)
  assert.match(textOf(findTestId(tree, 'sb-refine-again')), /Again/)
  assert.match(textOf(findTestId(tree, 'sb-refine-clip')), /Make it a clip/)
  assert.ok(findTestId(tree, 'sb-group-mood'))
  assert.equal(findTestId(tree, 'sb-group-doing'), null)
  await click(findTestId(tree, 'sb-refine-edit'))
  const posted = plugin.calls.filter(call => call.path.endsWith('/refine') && call.method === 'POST')
  assert.equal(posted.length, 1)
  assert.equal(posted[0].body.kind, 'edit')
  assert.equal(posted[0].body.resultId, 'clip-new')
  assert.match(textOf(findTestId(plugin.render(), 'sb-refine-receipt')), /wrote refine-still\.json/)
  assert.equal(/saved version/.test(textOf(plugin.render())), false)
})
