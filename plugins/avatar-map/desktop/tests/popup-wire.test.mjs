// The save sheet on the call screen: a delivered make_move clip plays twice, then Save / Make another /
// Discard. Make another queues. It does not render.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { KITCHEN, loadPlugin } from './load-bundle.mjs'

const RECIPE = 'recipe: minimax-h3-flf2v; LoRAs h3-mystic-xxx-v5 0.5; no music, only our voices and the room'

function madeClip(extra = {}) {
  return {
    id: 'made-smile-01', name: 'smile for me', kind: 'spark', anchorIn: 'A0', anchorOut: 'A0',
    durationMs: 4000, loopable: false, audio: 'muted', state: 'pending',
    file: 'D:\\\\clips\\\\made-smile-01.mp4', recipe: RECIPE,
    tags: { source: 'make_move', words: 'smile for me', keywords: ['smile for me'] },
    ...extra,
  }
}

function kitchenWith(clip) {
  return { ...KITCHEN, segments: [...KITCHEN.segments, clip] }
}

function nodes(node, found = []) {
  if (!node || typeof node !== 'object') {
    return found
  }
  if (typeof node.type === 'function') {
    return nodes(node.type(node.props), found)
  }
  found.push(node)
  const children = node.props && node.props.children
  for (const child of Array.isArray(children) ? children : [children]) {
    nodes(child, found)
  }
  return found
}

function renderCall(actions, contributions) {
  const route = contributions.find(item => item.area === 'routes')
  return route.render().type(route.render().props)
}

test('a pending clip that is not a delivered make_move does not cover the call', async () => {
  const loaded = await loadPlugin({ sets: { 'kitchen-morning': kitchenWith(madeClip({ tags: {}, recipe: '' })) } })
  await loaded.actions.open()
  const tree = renderCall(loaded.actions, loaded.contributions)
  assert.equal(nodes(tree).some(node => node.props && node.props['data-testid'] === 'avatar-save-popup'), false)
})

test('the new clip plays twice over the video, then the three buttons and the exact recipe, with no typing', async () => {
  const loaded = await loadPlugin({ sets: { 'kitchen-morning': kitchenWith(madeClip()) } })
  await loaded.actions.open()
  let tree = renderCall(loaded.actions, loaded.contributions)
  let popup = nodes(tree).find(node => node.props && node.props['data-testid'] === 'avatar-save-popup')
  assert.equal(popup.props['data-popup-phase'], 'playing')
  assert.equal(nodes(popup).some(node => node.props && node.props['data-testid'] === 'avatar-save-save'), false)
  assert.equal(nodes(popup).some(node => node.type === 'input' || node.type === 'textarea'), false)
  const video = nodes(popup).find(node => node.props && node.props['data-testid'] === 'avatar-save-video')
  assert.equal(video.props.loop, false)
  assert.equal(typeof video.props.onEnded, 'function')
  loaded.actions.popupEnded()
  tree = renderCall(loaded.actions, loaded.contributions)
  popup = nodes(tree).find(node => node.props && node.props['data-testid'] === 'avatar-save-popup')
  assert.equal(popup.props['data-popup-phase'], 'playing')
  assert.equal(nodes(popup).some(node => node.props && node.props['data-testid'] === 'avatar-save-save'), false)
  await loaded.actions.popupChoose('save')
  assert.equal(loaded.calls.some(call => call.path === '/segments/approve'), false, 'save is not a tap until the clip has played twice')
  loaded.actions.popupEnded()
  tree = renderCall(loaded.actions, loaded.contributions)
  popup = nodes(tree).find(node => node.props && node.props['data-testid'] === 'avatar-save-popup')
  assert.equal(popup.props['data-popup-phase'], 'choosing')
  const labels = nodes(popup).filter(node => node.type === 'button').map(node => node.props.children)
  assert.deepEqual(labels, ['Save as "smile for me"', 'Make another', 'Discard', 'Show recipe'])
  assert.equal(nodes(popup).some(node => node.type === 'input' || node.type === 'textarea'), false)
  loaded.actions.popupToggle()
  tree = renderCall(loaded.actions, loaded.contributions)
  const recipe = nodes(tree).find(node => node.props && node.props['data-testid'] === 'avatar-save-recipe')
  assert.equal(recipe.props.children, RECIPE)
})

test('Save approves with his words, Discard rejects, and Make another queues without rendering', async () => {
  const sets = { 'kitchen-morning': kitchenWith(madeClip()) }
  const loaded = await loadPlugin({ sets })
  await loaded.actions.open()
  loaded.actions.popupEnded()
  loaded.actions.popupEnded()
  await loaded.actions.popupChoose('save')
  const saved = loaded.calls.find(call => call.path === '/segments/approve')
  assert.equal(saved.method, 'POST')
  assert.deepEqual(saved.body, { sceneSet: 'kitchen-morning', segment: 'made-smile-01', words: 'smile for me' })
  let tree = renderCall(loaded.actions, loaded.contributions)
  assert.equal(nodes(tree).some(node => node.props && node.props['data-testid'] === 'avatar-save-popup'), false)

  sets['kitchen-morning'].segments.push(madeClip({ id: 'made-smile-02' }))
  await loaded.actions.noticeDelivery()
  loaded.actions.popupEnded()
  loaded.actions.popupEnded()
  await loaded.actions.popupChoose('discard')
  const discarded = loaded.calls.find(call => call.path === '/segments/reject' && call.body && call.body.segment === 'made-smile-02')
  assert.equal(discarded.method, 'POST')
  assert.equal(discarded.body.sceneSet, 'kitchen-morning')

  sets['kitchen-morning'].segments.push(madeClip({ id: 'made-smile-03' }))
  await loaded.actions.noticeDelivery()
  loaded.actions.popupEnded()
  loaded.actions.popupEnded()
  const before = loaded.calls.length
  await loaded.actions.popupChoose('another')
  const queued = loaded.calls.slice(before).find(call => call.path === '/moves/queue')
  assert.equal(queued.method, 'POST')
  assert.equal(queued.body.words, 'smile for me')
  assert.equal(typeof queued.body.fromPose, 'string')
  assert.equal(queued.body.fromPose.length > 0, true)
  const posted = loaded.calls.slice(before).filter(call => call.method === 'POST').map(call => call.path)
  assert.deepEqual(posted.filter(path => path !== '/state' && path !== '/moves/queue'), [])
  assert.equal(posted.some(path => /render|build|segment/.test(path) && path !== '/moves/queue'), false)
})

test('a delivered clip with no recipe is named, not given a made-up sheet', async () => {
  const loaded = await loadPlugin({ sets: { 'kitchen-morning': kitchenWith(madeClip({ recipe: 3 })) } })
  await loaded.actions.open()
  const tree = renderCall(loaded.actions, loaded.contributions)
  assert.equal(nodes(tree).some(node => node.props && node.props['data-testid'] === 'avatar-save-popup'), false)
  const pills = loaded.actions.pills()
  assert.equal(pills.some(pill => /exact recipe/.test(pill.detail || pill.text || '')), true)
})
