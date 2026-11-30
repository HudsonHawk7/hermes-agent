/**
 * Fail a Windows vitest run that creates a new top-level folder on a fixed drive.
 *
 * A POSIX absolute path is drive-relative on Windows: '/nope/x' is '\nope\x'
 * on the current drive. A test that meant the path to be fake creates a real
 * folder on a drive root, outside any temp root the run made. Snapshot each
 * fixed drive's top-level directories before the run and fail the run, naming
 * the test files that ran, when new ones appear.
 */
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'

import type { TestProject } from 'vitest/node'

const FIXED_DRIVE = /fixed drive/i

/** Drive roots Windows reports as fixed. Empty off Windows. */
function fixedDriveRoots(): string[] {
  if (process.platform !== 'win32') {
    return []
  }

  const roots: string[] = []

  for (let code = 'A'.charCodeAt(0); code <= 'Z'.charCodeAt(0); code += 1) {
    const root = `${String.fromCharCode(code)}:\\`

    if (!fs.existsSync(root)) {
      continue
    }

    try {
      const kind = execFileSync('fsutil', ['fsinfo', 'drivetype', root.slice(0, 2)], {
        encoding: 'utf8',
        timeout: 5000
      })

      if (FIXED_DRIVE.test(kind)) {
        roots.push(root)
      }
    } catch {
      // A drive that vanished, or fsutil missing: it cannot be snapshotted.
    }
  }

  return roots
}

/** Directory names directly under *root*. null if the root cannot be listed. */
function topLevelDirs(root: string): Set<string> | null {
  try {
    const names = new Set<string>()

    for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
      if (entry.isDirectory()) {
        names.add(entry.name)
      }
    }

    return names
  } catch {
    return null
  }
}

function snapshotFixedDrives(): Map<string, Set<string>> {
  const found = new Map<string, Set<string>>()

  for (const root of fixedDriveRoots()) {
    const names = topLevelDirs(root)

    if (names) {
      found.set(root, names)
    }
  }

  return found
}

/**
 * Absolute paths of directories present in *after* but not *before*.
 *
 * A drive that could not be listed on one side is skipped, so a transient
 * access error is not reported as a new folder. A drive that appears only in
 * *after* is skipped too: its existing folders are not this run's.
 */
function newTopLevelDirs(before: Map<string, Set<string>>, after: Map<string, Set<string>>): string[] {
  const created: string[] = []

  for (const [root, names] of after) {
    const earlier = before.get(root)

    if (!earlier) {
      continue
    }

    for (const name of [...names].sort()) {
      if (!earlier.has(name)) {
        created.push(root + name)
      }
    }
  }

  return created
}

function filesThatRan(project: TestProject): string[] {
  try {
    const root = project.config.root

    return project.vitest.state
      .getFilepaths()
      .map(file => (file.startsWith(root) ? file.slice(root.length).replace(/^[\\/]+/, '') : file))
      .sort()
  } catch {
    return []
  }
}

export default function setup(project: TestProject): () => void {
  if (process.platform !== 'win32') {
    return () => {}
  }

  const before = snapshotFixedDrives()

  return () => {
    const created = newTopLevelDirs(before, snapshotFixedDrives())

    if (created.length === 0) {
      return
    }

    const files = filesThatRan(project)
    const ran = files.length > 0 ? files.join('\n  ') : '(no test files reported)'

    // A throw from globalSetup teardown is only logged by vitest ("error during
    // close") and does not change the exit code, so set it as well.
    process.exitCode = 1

    throw new Error(
      `drive-root guard: this run created new top-level folder(s) on a fixed drive: ${created.join(', ')}\n` +
        `Test files that ran:\n  ${ran}\n` +
        'A leading-slash path is drive-relative on Windows (/tmp/d is <current drive>:\\tmp\\d), ' +
        'so a fake path creates a real folder on a drive root. Point the test at os.tmpdir() plus ' +
        'mkdtemp (and clean it up), or at a path that cannot land on a drive root.'
    )
  }
}
