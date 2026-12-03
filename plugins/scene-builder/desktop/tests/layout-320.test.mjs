import assert from 'node:assert/strict'
import { test } from 'node:test'
import { measurePane, toHtml } from './chrome-layout.mjs'
import { loadPlugin } from './load-bundle.mjs'

const TAB_IDS = ['quick', 'finetune', 'recipes', 'parts', 'send', 'results']
const TAB_LABELS = ['Styles', 'Fine-tune', 'Recipes', 'Scene', 'Send', 'Results']
const STYLE_IDS = ['his-style', 'soft-look', 'new']
const STYLE_LABELS = ['His Style', 'Soft look', 'New style']

function assertTabsVisible(report, width) {
  assert.equal(report.width, width, `pane width ${report.width} != ${width}`)
  const ids = report.tabs.map(tab => tab.id)
  assert.deepEqual(ids, TAB_IDS)
  for (const [i, tab] of report.tabs.entries()) {
    assert.equal(tab.text, TAB_LABELS[i], `${tab.id} label`)
    assert.equal(tab.inside, true, `${tab.id} clipped at ${width}px box=${tab.left},${tab.top},${tab.right},${tab.bottom}`)
    assert.equal(tab.labelInside, true, `${tab.id} label paint clipped at ${width}px`)
    assert.equal(tab.overflowing, false, `${tab.id} label overflows its tab at ${width}px w=${tab.width}`)
    assert.equal(tab.lines, 1, `${tab.id} wrapped to ${tab.lines} lines at ${width}px w=${tab.width}`)
    assert.equal(tab.clickable, true, `${tab.id} not clickable at ${width}px`)
  }
}

function assertStylesVisible(report, width) {
  const ids = report.styles.map(tile => tile.id)
  assert.deepEqual(ids, STYLE_IDS)
  for (const [i, tile] of report.styles.entries()) {
    assert.match(tile.text, new RegExp(STYLE_LABELS[i].replace(' ', '\\s+')))
    assert.equal(tile.inside, true, `${tile.id} clipped at ${width}px box=${tile.left},${tile.top},${tile.right},${tile.bottom}`)
    assert.equal(tile.labelInside, true, `${tile.id} label paint clipped at ${width}px`)
    assert.equal(tile.clickable, true, `${tile.id} not clickable at ${width}px`)
  }
}

test('nav css wraps instead of clipping destinations', async () => {
  const plugin = await loadPlugin()
  const tree = plugin.render()
  let css = ''
  const walk = node => {
    if (!node || typeof node !== 'object') {
      return
    }
    if (Array.isArray(node)) {
      node.forEach(walk)
      return
    }
    if (node.type === 'style' && typeof node.props.children === 'string') {
      css += node.props.children
    }
    walk(node.props && node.props.children)
  }
  walk(tree)
  assert.match(css, /\.sb-nav\{[^}]*grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/)
  assert.doesNotMatch(css, /\.sb-nav\{[^}]*overflow:hidden/)
  assert.doesNotMatch(css, /\.sb-nav\{[^}]*flex-wrap:nowrap/)
  assert.match(css, /\.sb-styles\{[^}]*grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/)
})

test('every tab and style tile is visible and clickable at 320 and 360', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('quick')
  const inner = toHtml(plugin.render())
  for (const width of [320, 360]) {
    const report = measurePane(inner, { width })
    assertTabsVisible(report, width)
    assertStylesVisible(report, width)
  }
})
