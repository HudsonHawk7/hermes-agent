import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import { test } from 'vitest'

import { createDesktopProfilePreferences } from './desktop-profile'
import { decideDesktopStartProfile, decideFromPreferences, eligibleStartupProfiles, listStartupProfileNames, profileYamlOptsOut } from './start-profile'

const neverOptsOut = () => false
const probeOptsOut = (name: string) => name === 'probe'

test('close on solara, then a bare boot opens solara, not the background launch pin', () => {
  assert.equal(
    decideDesktopStartProfile({
      fixed: null,
      launchProfile: 'darkeyes',
      localLastChat: 'solara',
      optsOut: neverOptsOut
    }),
    'solara'
  )
})

test('a drifted active-profile.json opens the local last chat, not the launch pin', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'start-profile-'))
  const target = path.join(root, 'active-profile.json')

  try {
    const preferences = createDesktopProfilePreferences(target)

    preferences.remember('darkeyes')
    preferences.rememberConnectionProfile('local', 'solara', () => true)

    assert.equal(decideFromPreferences(preferences, neverOptsOut), 'solara')
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

test('the fixed-profile setting wins over last-used', () => {
  assert.equal(
    decideDesktopStartProfile({
      fixed: { connectionId: null, profile: 'writer' },
      launchProfile: 'darkeyes',
      localLastChat: 'solara',
      optsOut: neverOptsOut
    }),
    'writer'
  )
})

test('a cold --profile wins over the last local chat, and a fixed pin still wins over the flag', () => {
  assert.equal(
    decideDesktopStartProfile({
      argvProfile: 'writer',
      fixed: null,
      launchProfile: 'darkeyes',
      localLastChat: 'solara',
      optsOut: neverOptsOut
    }),
    'writer'
  )
  assert.equal(
    decideDesktopStartProfile({
      argvProfile: 'writer',
      fixed: { connectionId: null, profile: 'solara' },
      launchProfile: 'darkeyes',
      localLastChat: 'darkeyes',
      optsOut: neverOptsOut
    }),
    'solara'
  )
  assert.equal(
    decideDesktopStartProfile({
      argvProfile: 'probe',
      fixed: null,
      launchProfile: 'darkeyes',
      localLastChat: 'solara',
      optsOut: probeOptsOut
    }),
    'solara'
  )
})

test('a desktop_startup false profile is never chosen', () => {
  assert.notEqual(
    decideDesktopStartProfile({
      fixed: { connectionId: null, profile: 'probe' },
      launchProfile: 'probe',
      localLastChat: 'probe',
      optsOut: probeOptsOut
    }),
    'probe'
  )
  assert.equal(
    decideDesktopStartProfile({
      fixed: { connectionId: null, profile: 'probe' },
      launchProfile: 'darkeyes',
      localLastChat: 'solara',
      optsOut: probeOptsOut
    }),
    'solara'
  )
  assert.deepEqual(eligibleStartupProfiles(['default', 'solara', 'probe'], probeOptsOut), ['default', 'solara'])
})

test('a remote default does not replace the local last chat', () => {
  assert.equal(
    decideDesktopStartProfile({
      fixed: { connectionId: 'remote-work', profile: 'writer' },
      launchProfile: 'darkeyes',
      localLastChat: 'solara',
      optsOut: neverOptsOut
    }),
    'solara'
  )
})

test('a desktop_startup false yaml is excluded from the settings list', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'hermes-start-profile-'))

  try {
    fs.mkdirSync(path.join(root, 'profiles', 'probe'), { recursive: true })
    fs.mkdirSync(path.join(root, 'profiles', 'solara'), { recursive: true })
    fs.writeFileSync(path.join(root, 'profiles', 'probe', 'profile.yaml'), 'desktop_startup: false\n')
    fs.writeFileSync(path.join(root, 'profiles', 'solara', 'profile.yaml'), 'name: solara\n')

    const readFile = (filePath: string) => fs.readFileSync(filePath, 'utf8')
    const names = listStartupProfileNames(root, (dir: string) => fs.readdirSync(dir, { withFileTypes: true }))
    const choices = eligibleStartupProfiles(names, (name: string) => profileYamlOptsOut(root, name, readFile))

    assert.equal(profileYamlOptsOut(root, 'probe', readFile), true)
    assert.deepEqual(choices, ['default', 'solara'])
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})
