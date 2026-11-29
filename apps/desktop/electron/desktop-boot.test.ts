import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import { test } from 'vitest'

import { desktopBootAction, desktopBootFactsFrom, runDesktopBootStartup, windowBootEnsureProfile } from './desktop-boot'
import { createDesktopProfilePreferences, resolveDesktopConnectionRequest } from './desktop-profile'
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

test('the window connection applies the start decision before the backend dial', () => {
  const source = mainSource()
  const at = source.indexOf("ipcMain.handle('hermes:connection'")
  const handler = source.slice(at, source.indexOf('async function connectDesktopProfileRoute', at))
  const decision = handler.indexOf('windowBootEnsureProfile(')
  const connect = handler.indexOf('connectDesktopProfileRoute(')

  assert.ok(decision >= 0)
  assert.ok(connect > decision)
})

function windowDial(requested: string, boot: boolean, facts: DesktopStartFacts): string {
  const name = windowBootEnsureProfile(requested, boot, facts)
  const route = resolveDesktopConnectionRequest(name, { connectionId: null, profile: 'probe', registryScoped: false }, 'darkeyes')
  const ensured: string[] = []

  ensured.push(route.profile)

  return ensured[0]
}

test('the window boot dial does not pass an opted-out pin to ensureBackend', () => {
  const facts: DesktopStartFacts = {
    argvProfile: null,
    fixed: { connectionId: null, profile: 'probe' },
    launchProfile: 'darkeyes',
    localLastChat: 'solara',
    optsOut: probeOptsOut
  }

  assert.equal(windowDial('probe', true, facts), 'solara')
})

test('a cold --profile wins over the saved pin on the window boot dial', () => {
  const facts: DesktopStartFacts = {
    argvProfile: 'writer',
    fixed: { connectionId: null, profile: 'probe' },
    launchProfile: 'darkeyes',
    localLastChat: 'solara',
    optsOut: probeOptsOut
  }

  assert.equal(windowDial('probe', true, facts), 'writer')
})

test('an eligible pin still beats a cold --profile on the window boot dial', () => {
  const facts: DesktopStartFacts = {
    argvProfile: 'writer',
    fixed: { connectionId: null, profile: 'solara' },
    launchProfile: 'darkeyes',
    localLastChat: 'darkeyes',
    optsOut: neverOptsOut
  }

  assert.equal(windowDial('solara', true, facts), 'solara')
})

test('a later switch is not rewritten by the window boot decision', () => {
  const facts: DesktopStartFacts = {
    argvProfile: 'writer',
    fixed: { connectionId: null, profile: 'probe' },
    launchProfile: 'darkeyes',
    localLastChat: 'solara',
    optsOut: probeOptsOut
  }

  assert.equal(windowBootEnsureProfile('aurora', false, facts), 'aurora')
})

test('the window boot marks the startup dial instead of sending the raw pin alone', () => {
  const source = fs.readFileSync(new URL('../src/app/gateway/hooks/use-gateway-boot.ts', import.meta.url), 'utf8')
  const at = source.indexOf('async function getWindowBackend')
  const fn = source.slice(at, source.indexOf('function primaryProfileOverride', at))

  assert.match(fn, /boot:\s*true/)
  assert.match(fn, /startup && !profile && !peer/)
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
