import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findAll, findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

test('saved recipe renders every field in LoRA order', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('results')
  plugin.actions.openResult('clip-new')
  const tree = plugin.render()
  const screen = findScreen(tree, 'results')
  assert.ok(screen)
  const rows = findAll(tree, item => item.props && item.props['data-testid'] === 'sb-result-row')
  assert.equal(rows[0].props['data-result'], 'clip-new')
  const recipe = findTestId(tree, 'sb-result-recipe')
  assert.ok(recipe)
  const body = textOf(recipe)
  assert.match(body, /minimax-h3-i2v/)
  assert.match(body, /she walks to the door/)
  assert.match(body, /blur, extra fingers/)
  assert.match(body, /42/)
  assert.match(body, /768x1376/)
  assert.match(body, /25/)
  assert.match(body, /10/)
  assert.match(body, /off/)
  const loras = findTestId(tree, 'sb-result-loras')
  const lines = findAll(loras, item => item.props && item.props['data-lora'])
  assert.equal(lines.map(item => item.props['data-lora']).join(','),
    'h3-mystic-xxx-v5,h3-better-motion,h3-vbvr-video-reasoning')
  assert.match(textOf(lines[0]), /0\.5/)
  assert.match(textOf(lines[0]), /myst1c/)
  assert.match(textOf(lines[1]), /0\.6/)
  assert.match(textOf(lines[1]), /b3tt3r/)
  assert.match(textOf(lines[2]), /0\.8/)
  assert.match(textOf(lines[2]), /vbvr/)
})

test('missing JSON says recipe missing and invents nothing', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('results')
  plugin.actions.openResult('clip-old')
  const tree = plugin.render()
  const missing = findTestId(tree, 'sb-recipe-missing')
  assert.ok(missing)
  assert.equal(textOf(missing), 'recipe missing')
  assert.equal(findTestId(tree, 'sb-result-recipe'), null)
  const row = findAll(tree, item => item.props && item.props['data-result'] === 'clip-old')[0]
  assert.ok(row)
  assert.doesNotMatch(textOf(row), /h3-mystic-xxx-v5/)
})

test('counts and pills open the recipe detail', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('results')
  let tree = plugin.render()
  assert.equal(findTestId(tree, 'sb-result-recipe'), null)
  const count = findTestId(tree, 'sb-result-count')
  assert.ok(count)
  count.props.onClick({ stopPropagation() {} })
  tree = plugin.render()
  assert.ok(findTestId(tree, 'sb-result-recipe'))
})

function mediaIn(row) {
  return findAll(row, item => item.props && item.props['data-media-renderer'] === 'MessageTextContent')
}

function rowById(tree, id) {
  return findAll(tree, item => item.props && item.props['data-result'] === id)[0]
}

const ONE_LORA = {
  schema: 'force.scene.sent.v1',
  model: 'minimax-h3-i2v',
  loras: [{ id: 'h3-mystic-xxx-v5', strength: 0.5, trigger: 'myst1c' }],
  prompt: 'she walks to the door',
  audio: 'off',
}

function mediaRow(id, name, path, extra = {}) {
  return {
    id,
    name,
    path,
    mtime: 100,
    recipeMissing: false,
    recipe: ONE_LORA,
    ...extra,
  }
}

test('an mp4 row renders the video through the chat media renderer', async () => {
  const plugin = await loadPlugin({
    results: [mediaRow('clip-a', 'clip-a.mp4', 'C:/scenes/results/clip-a.mp4')],
  })
  plugin.actions.setScreen('results')
  const tree = plugin.render()
  const row = rowById(tree, 'clip-a')
  assert.ok(row)
  const media = mediaIn(row)
  assert.equal(media.length, 1)
  assert.equal(media[0].type, 'video')
  assert.equal(media[0].props.controls, true)
  assert.notEqual(media[0].props.loop, true)
  assert.notEqual(media[0].props.autoPlay, true)
  assert.equal(media[0].props['data-path'], 'C:/scenes/results/clip-a.mp4')
  assert.match(String(media[0].props['data-directive'] || ''), /^MEDIA:/)
  assert.doesNotMatch(String(media[0].props['data-directive'] || ''), /file:/)
  const pill = findAll(row, item => item.props && item.props['data-testid'] === 'sb-result-count')[0]
  assert.ok(pill)
  assert.match(textOf(pill), /1 LoRAs/)
})

test('a png row renders the image through the chat media renderer', async () => {
  const plugin = await loadPlugin({
    results: [mediaRow('still-a', 'still-a.png', 'C:/scenes/results/still-a.png')],
  })
  plugin.actions.setScreen('results')
  const tree = plugin.render()
  const row = rowById(tree, 'still-a')
  const media = mediaIn(row)
  assert.equal(media.length, 1)
  assert.equal(media[0].type, 'img')
  assert.equal(media[0].props['data-path'], 'C:/scenes/results/still-a.png')
  assert.equal(findAll(row, item => item.type === 'video').length, 0)
})

test('a JSON-only receipt renders no media and says no file yet', async () => {
  const plugin = await loadPlugin({
    results: [mediaRow('receipt-1', '20261117T093418.json', 'C:/scenes/results/20261117T093418.json')],
  })
  plugin.actions.setScreen('results')
  plugin.actions.openResult('receipt-1')
  const tree = plugin.render()
  const row = rowById(tree, 'receipt-1')
  assert.equal(mediaIn(row).length, 0)
  assert.equal(findAll(row, item => item.type === 'video' || item.type === 'img').length, 0)
  const missing = findAll(row, item => item.props && item.props['data-testid'] === 'sb-no-file')[0]
  assert.ok(missing)
  assert.equal(textOf(missing), 'no file yet')
  assert.ok(findTestId(tree, 'sb-result-recipe'))
  assert.match(textOf(findTestId(tree, 'sb-result-loras')), /h3-mystic-xxx-v5/)
})

test('the 11th row shows no media until Show more', async () => {
  const results = Array.from({ length: 11 }, (_, index) => {
    const n = String(index + 1).padStart(2, '0')
    return mediaRow(`clip-${n}`, `clip-${n}.mp4`, `C:/scenes/results/clip-${n}.mp4`, { mtime: 100 - index })
  })
  const plugin = await loadPlugin({ results })
  plugin.actions.setScreen('results')
  let tree = plugin.render()
  assert.equal(rowById(tree, 'clip-01').props['data-result'], 'clip-01')
  assert.equal(mediaIn(rowById(tree, 'clip-01')).length, 1)
  assert.equal(mediaIn(rowById(tree, 'clip-10')).length, 1)
  assert.equal(mediaIn(rowById(tree, 'clip-11')).length, 0)
  assert.equal(findAll(rowById(tree, 'clip-11'), item => item.type === 'video').length, 0)
  const more = findTestId(tree, 'sb-results-more')
  assert.ok(more)
  assert.equal(textOf(more), 'Show more')
  more.props.onClick({ stopPropagation() {} })
  tree = plugin.render()
  assert.equal(mediaIn(rowById(tree, 'clip-11')).length, 1)
  assert.equal(mediaIn(rowById(tree, 'clip-11'))[0].type, 'video')
  assert.equal(findTestId(tree, 'sb-results-more'), null)
})

test('media without a JSON still shows the clip and says recipe missing', async () => {
  const plugin = await loadPlugin({
    results: [mediaRow('clip-bare', 'clip-bare.mp4', 'C:/scenes/results/clip-bare.mp4', {
      recipeMissing: true,
      recipe: null,
    })],
  })
  plugin.actions.setScreen('results')
  plugin.actions.openResult('clip-bare')
  const tree = plugin.render()
  const row = rowById(tree, 'clip-bare')
  assert.equal(mediaIn(row).length, 1)
  assert.equal(mediaIn(row)[0].type, 'video')
  assert.equal(textOf(findTestId(tree, 'sb-recipe-missing')), 'recipe missing')
  assert.equal(findTestId(tree, 'sb-result-recipe'), null)
})
