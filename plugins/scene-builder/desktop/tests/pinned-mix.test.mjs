import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findAll, findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

function editControls(node) {
  return findAll(node, item => {
    const props = item.props || {}
    if (item.type === 'input' && (props.type === 'range' || props.type === 'text' || props.contentEditable)) {
      return true
    }
    if (props.contentEditable) {
      return true
    }
    const id = props['data-testid']
    if (id === 'sb-add-lora' || id === 'sb-save-recipe' || id === 'sb-remove-lora') {
      return true
    }
    const label = `${props.label || ''} ${typeof props.children === 'string' ? props.children : ''}`
    return /add lora|remove lora|edit mix|save as recipe/i.test(label)
  })
}

test('pinned H3 mix is read-only: mystic 0.5, better-motion 0.6, vbvr 0.8, no edit path', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('recipes')
  const recipes = findScreen(plugin.render(), 'recipes')
  const pinned = findTestId(recipes, 'sb-pinned-mix')
  assert.ok(pinned)
  assert.equal(pinned.props['data-readonly'], 'true')
  const loras = textOf(findTestId(pinned, 'sb-pinned-loras'))
  assert.match(loras, /h3-mystic-xxx-v5 0\.5/)
  assert.match(loras, /h3-better-motion 0\.6/)
  assert.match(loras, /h3-vbvr-video-reasoning 0\.8/)
  assert.equal(editControls(pinned).length, 0)

  plugin.actions.setScreen('finetune')
  const fine = findScreen(plugin.render(), 'finetune')
  assert.ok(findTestId(fine, 'sb-finetune-locked'))
  assert.equal(editControls(fine).length, 0)
  plugin.actions.setLora('h3-mystic-xxx-v5', 0.9)
  plugin.actions.addLora()
  const after = plugin.actions.snapshot()
  const mix = after.recipes.find(row => row.id === 'judsons-h3-mix')
  assert.equal(mix.engine.loras[0].strength, 0.5)
  assert.equal(mix.engine.loras.length, 3)
})
