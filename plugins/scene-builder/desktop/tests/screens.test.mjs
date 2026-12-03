import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findAll, findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

const SCREENS = ['quick', 'finetune', 'recipes', 'parts', 'notsetup', 'send']

test('all six screens render from the real plugin', async () => {
  const plugin = await loadPlugin()
  for (const id of SCREENS) {
    plugin.actions.setScreen(id)
    const tree = plugin.render()
    const screen = findScreen(tree, id)
    assert.ok(screen, `missing screen ${id}`)
    assert.equal(tree.props['data-sb-active'], id)
  }
})

test('not-set-up is the landing screen when the backend is missing', async () => {
  const plugin = await loadPlugin({ recipesFail: true })
  plugin.actions.setScreen('notsetup')
  const tree = plugin.render()
  const line = findTestId(tree, 'sb-notsetup-line')
  assert.ok(line)
  assert.match(textOf(line), /probe/)
  assert.equal(plugin.actions.snapshot().setup, 'missing')
})

test('styles tab replaces look tiles and never draws a fake image', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('quick')
  const tree = plugin.render()
  assert.equal(findTestId(tree, 'sb-looks'), null)
  const grid = findTestId(tree, 'sb-styles')
  assert.ok(grid, 'styles grid')
  const saved = findAll(tree, item => item.props && item.props['data-style'] === 'his-style')[0]
  assert.equal(saved.props['data-active'], 'true')
  const draft = findAll(tree, item => item.props && item.props['data-style'] === 'soft-look')[0]
  assert.equal(draft.props['data-status'], 'draft')
  assert.equal(draft.props['data-active'], 'false')
  assert.ok(findTestId(tree, 'sb-new-style'))
  assert.equal(findAll(grid, item => item.type === 'img').length, 0)
  assert.match(textOf(tree), /Styles/)
})

test('REST stays on ctx.rest paths (no window.fetch)', async () => {
  const plugin = await loadPlugin()
  const paths = plugin.calls.map(c => c.path)
  assert.ok(paths.some(p => p === '/recipes' || p.endsWith('/recipes')))
  assert.ok(paths.some(p => p === '/styles' || p.endsWith('/styles')))
  assert.ok(paths.every(p => p.startsWith('/')))
})
