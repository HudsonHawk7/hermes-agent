import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import { test } from 'vitest'

import { desktopBootAction, desktopBootFactsFrom, runDesktopBootStartup } from './desktop-boot'
import { createDesktopProfilePreferences } from './desktop-profile'
import { applyLaunchProfileOverride } from './launch-profile'
import { decideDesktopStartProfile, type DesktopStartFacts } from './start-profile'

const neverOptsOut = () => false
const probeOptsOut = (name: string) => name === 'probe'

function mainSource(): string {
  return fs.readFileSync(new URL('./main.ts', import.meta.url), 'utf8')
}

test('the saved-pin boot calls the start decision, not the raw default route', () => {
  const source = mainSource()
  const at = source.indexOf('const startup = ')
  const startup = source.slice(at, source.indexOf('\n', at))

  assert.equal(startup.includes('defaultRoute ? connectDesktopProfileRoute(defaultRoute)'), false)
  assert.match(source, /runDesktopBootStartup\(/)
})

test('the boot reader passes the cold --profile flag, not only the launch pin', () => {
  const source = mainSource()
  const at = source.indexOf('function currentDesktopBootFacts')
  const reader = source.slice(at, source.indexOf('function readDesktopStartProfile', at))

  assert.match(reader, /desktopBootFactsFrom\(/)
  assert.match(reader, /process\.argv/)
})

test('the startup line hands the decided profile to startHermes', () => {
  const source = mainSource()
  const at = source.indexOf('runDesktopBootStartup(')
  const block = source.slice(at, source.indexOf('startup.catch', at))

  assert.match(block, /profile => \(profile \? startHermes\(profile\) : startHermes\(\)\)/)
  assert.equal(block.includes('() => startHermes()'), false)
})

test('a saved pin that opts out is not passed to the backend connect', () => {
  const facts: DesktopStartFacts = {
    argvProfile: null,
    fixed: { connectionId: null, profile: 'probe' },
    launchProfile: 'darkeyes',
    localLastChat: 'solara',
    optsOut: probeOptsOut
  }

  const connected: string[] = []
  const started: Array<string | null> = []

  runDesktopBootStartup(
    { connectionId: null, profile: 'probe' },
    facts,
    route => {
      connected.push(route.profile)
    },
    profile => {
      started.push(profile)
    }
  )

  assert.deepEqual(connected, [])
  assert.deepEqual(started, ['solara'])
})

test('Hermes.exe --profile wins over the last local chat on the boot that runs', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'desktop-boot-'))
  const target = path.join(root, 'active-profile.json')

  try {
    const preferences = createDesktopProfilePreferences(target)

    preferences.remember('darkeyes')
    preferences.rememberConnectionProfile('local', 'solara', () => true)

    const argv = ['Hermes.exe', '--profile', 'writer']

    applyLaunchProfileOverride(argv, name => preferences.remember(name))

    const facts = desktopBootFactsFrom(preferences, argv, neverOptsOut)
    const connected: string[] = []
    const started: Array<string | null> = []

    runDesktopBootStartup(
      preferences.getDefault(),
      facts,
      route => {
        connected.push(route.profile)
      },
      profile => {
        started.push(profile)
      }
    )

    assert.deepEqual(connected, [])
    assert.deepEqual(started, ['writer'])
    assert.equal(preferences.connectionProfile('local'), 'solara')
    assert.equal(preferences.readActive(), 'writer')
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

test('an eligible saved pin is the route the boot connects, and it beats a cold --profile', () => {
  const facts: DesktopStartFacts = {
    argvProfile: 'writer',
    fixed: { connectionId: null, profile: 'solara' },
    launchProfile: 'darkeyes',
    localLastChat: 'darkeyes',
    optsOut: neverOptsOut
  }

  const connected: string[] = []

  runDesktopBootStartup(
    facts.fixed,
    facts,
    route => {
      connected.push(route.profile)
    },
    () => {
      throw new Error('startHermes should not run when the pin is eligible')
    }
  )

  assert.deepEqual(connected, ['solara'])
  assert.equal(desktopBootAction(facts.fixed, facts).action, 'connect')
})

test('a remote saved route still connects and is not rewritten to the local chat', () => {
  const route = { connectionId: 'remote-work', profile: 'probe' }

  const facts: DesktopStartFacts = {
    argvProfile: null,
    fixed: route,
    launchProfile: 'darkeyes',
    localLastChat: 'solara',
    optsOut: probeOptsOut
  }

  const connected: Array<{ connectionId: string | null; profile: string }> = []

  runDesktopBootStartup(
    route,
    facts,
    next => {
      connected.push(next)
    },
    () => {
      throw new Error('a remote route is not this machine\'s start decision')
    }
  )

  assert.deepEqual(connected, [route])
})

test('a cold --profile that opts out is not chosen over the last local chat', () => {
  const facts = desktopBootFactsFrom(
    {
      connectionProfile: () => 'solara',
      getDefault: () => null,
      readActive: () => 'probe'
    },
    ['Hermes.exe', '--profile', 'probe'],
    probeOptsOut
  )

  assert.equal(decideDesktopStartProfile(facts), 'solara')
  assert.equal(desktopBootAction(null, facts).action, 'start')
})
