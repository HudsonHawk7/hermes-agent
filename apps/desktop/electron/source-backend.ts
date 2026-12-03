import { existsSync } from 'node:fs'
import path from 'node:path'

import { buildDesktopBackendEnv } from './backend-env'
import { execProbe, PROBE_TIMEOUT_MS } from './backend-probes'
import { enterRuntimeProbe, noteProbeFailure, probeWithBackoff } from './startup-resilience'
import { type InstallationLauncherIdentity, resolveInstallationLauncherIdentity } from './updater-process'

export interface SourceBackend {
  kind: 'command' | 'python'
  label: string
  command: string
  args: string[]
  env: NodeJS.ProcessEnv
  root: string
  bootstrap: false
  shell: boolean
  local: 'installed'
}

interface SourceOptions {
  isWindows?: boolean
  env?: NodeJS.ProcessEnv
  hermesHome?: string
  /**
   * What a probe that times out on every attempt means.
   *
   * A timeout is "unknown", not "broken": the launcher answered slowly, it did not
   * say the install is gone. The two callers need opposite answers, so the policy is
   * explicit rather than a widened default.
   *
   *  - 'reject' (default) — an unproven runtime is not runnable. Keeps
   *    `isSourceRuntimeUsable()` strict so `chooseUpdaterArgs()` picks `--repair`
   *    for unproven pairs (`windows-hermes-path.ts`: only a runnable pair may
   *    use `--update`).
   *  - 'accept' — the boot rung, where the only alternative is the first-run setup
   *    card. Presence beats a probe that never ran, so a stalled machine must not be
   *    reported as a missing install (#79087).
   */
  onProbeTimeout?: 'reject' | 'accept'
  /** Records an accepted timeout, so desktop.log says why an unproven runtime launched. */
  log?: (message: string) => void
  sleep?: (ms: number) => Promise<void>
  probe?: () => Promise<void>
}

/** Keep the validated command. PM owns interpreter and generation selection. */
export async function resolveSourceInstallationBackend(
  root: string,
  args: string[],
  options: SourceOptions = {}
): Promise<SourceBackend | null> {
  if (!existsSync(path.join(root, 'hermes_cli', 'main.py'))) {
    return null
  }

  const isWindows: boolean = options.isWindows ?? process.platform === 'win32'
  const identity: InstallationLauncherIdentity = resolveInstallationLauncherIdentity(root, isWindows, options.hermesHome)
  const launcher: string | null = identity.launcher

  if (!launcher) {
    // The same timeout policy as --version below: a launcher that never answered the
    // identity probe is unknown, so the boot rung refuses instead of reading "not installed".
    if (identity.timedOut && options.onProbeTimeout === 'accept') {
      throw new Error(`Hermes at ${identity.timedOut} did not answer in time. Retry the gateway connection.`)
    }

    return null
  }

  const shell: boolean = isWindows && /\.(cmd|bat)$/i.test(launcher)
  const command: string = shell ? `"${launcher}"` : launcher
  const env: NodeJS.ProcessEnv = buildDesktopBackendEnv({ currentEnv: options.env ?? process.env })

  const backend: SourceBackend = {
    kind: 'command',
    label: `Hermes at ${root}`,
    command,
    args: [...args],
    env,
    root,
    bootstrap: false,
    shell,
    local: 'installed'
  }

  // Carry (card t_713e0080): local-gateway reads this to attach to the running
  // gateway instead of restarting it while a launch probe is in flight.
  const leaveProbe = enterRuntimeProbe()

  try {
    const probe: () => Promise<void> =
      options.probe ??
      (() =>
        execProbe(
          command,
          ['--version'],
          {
            cwd: root,
            env: { ...process.env, ...options.env, ...env },
            shell,
            stdio: 'ignore',
            timeout: PROBE_TIMEOUT_MS,
            windowsHide: true
          },
          // The backoff below is the whole retry budget: execProbe's own
          // on-timeout retry would multiply it (#157543 review).
          false
        ))

    const probed = await probeWithBackoff(probe, { sleep: options.sleep })

    // strictNullChecks:false (tsconfig.electron) does not narrow `if (!ok)` on
    // a boolean-literal discriminant under tsc 6.0.3 — use === false.
    if (probed.ok === false) {
      noteProbeFailure(probed.failure)
      options.log?.(
        `[bootstrap] hermes --version probe ${probed.failure.reason} (exit ${probed.failure.exitCode ?? 'n/a'}) after ${probed.failure.elapsedMs}ms, ${probed.failure.attempts} tries, at ${root}`
      )

      // A definitive failure (ENOENT, non-zero exit) proves the install is unusable.
      // A timeout on the boot rung is not proof: the install is present and its
      // launcher answered, so launch it rather than show first-run setup (#79087).
      if (probed.failure.reason !== 'timeout' || options.onProbeTimeout !== 'accept') {
        return null
      }

      options.log?.(
        `[bootstrap] --version probe for ${root} timed out after ${probed.failure.attempts} tries ` +
          `(${PROBE_TIMEOUT_MS}ms each); launching the existing install instead of first-run setup`
      )

      return backend
    }
  } finally {
    leaveProbe()
  }

  return backend
}

/** Developer overrides retain their interpreter, even outside the checkout. */
export function createSourcePythonBackend(
  root: string,
  python: string | null,
  args: string[],
  options: SourceOptions = {}
): SourceBackend | null {
  if (!python) {
    return null
  }

  let command: string = python

  if ((options.isWindows ?? process.platform === 'win32') && /[\\/]pythonw\.exe$/i.test(python)) {
    // Use only the console interpreter beside the selected windowless one.
    const consolePython: string = python.replace(/pythonw\.exe$/i, 'python.exe')

    if (existsSync(consolePython)) {
      command = consolePython
    }
  }

  return {
    kind: 'python',
    label: `Hermes source at ${root}`,
    command,
    args: ['-m', 'hermes_cli.main', ...args],
    // The backend runs in the user's workspace cwd, and the selected
    // interpreter need not have this checkout installed: name it explicitly.
    // (The scrubbed inherited value could point at another checkout.)
    env: { ...buildDesktopBackendEnv({ currentEnv: options.env ?? process.env }), PYTHONPATH: root },
    root,
    bootstrap: false,
    shell: false,
    local: 'installed'
  }
}
