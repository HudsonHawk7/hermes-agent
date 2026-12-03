import assert from 'node:assert/strict'
import { test } from 'node:test'

import { attachCamera } from '../src/camera.mjs'

function fakeStream() {
  const stopped = []
  return { stopped, getTracks: () => [{ stop: () => stopped.push('video') }] }
}

test('the camera stream reaches the element and stops on cleanup', async () => {
  const stream = fakeStream()
  const element = { srcObject: null, play: async () => {} }
  const errors = []
  const cancel = attachCamera({ getUserMedia: async () => stream }, () => element, message => errors.push(message))
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(element.srcObject, stream)
  cancel()
  assert.deepEqual(stream.stopped, ['video'])
  assert.deepEqual(errors, [])
})

test('a stream that arrives after cleanup is stopped at once, never left live (camera late-stream leak)', async () => {
  const stream = fakeStream()
  let resolveLater
  const element = { srcObject: null, play: async () => {} }
  const cancel = attachCamera({ getUserMedia: () => new Promise(resolve => { resolveLater = resolve }) }, () => element, () => {})
  cancel()
  resolveLater(stream)
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(stream.stopped, ['video'], 'the late stream was stopped')
  assert.equal(element.srcObject, null, 'and never shown')
})

test('a refused camera names its reason, and no stream exists to stop', async () => {
  const errors = []
  const cancel = attachCamera({ getUserMedia: async () => { throw new Error('Permission denied') } }, () => null, message => errors.push(message))
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(errors, ['Permission denied'])
  cancel()
})

test('no mediaDevices means no camera and one honest reason', () => {
  const errors = []
  attachCamera(null, () => null, message => errors.push(message))
  assert.deepEqual(errors, ['this window has no camera access (navigator.mediaDevices is missing)'])
})
