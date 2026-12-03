// Plays Electron's main process for the Jump door tests: the REAL door and the REAL deps (spawn, log, handshake)
// against whatever `<hermesHome>\bin\hermes.cmd` is. Run: node --import tsx jump-door-runner.ts <hermesHome> [holdMs]
// On ACCEPTED the door calls quit; this prints QUIT, then exits after `holdMs` (default 0), like Electron closing.

import { createJumpDoor } from '../hyperdrive-jump'
import { realJumpDeps } from '../hyperdrive-jump-ipc'

const [home, holdMs] = process.argv.slice(2)

const door = createJumpDoor(
  realJumpDeps(home, {
    activeChatCount: () => 0,
    quit: () => {
      process.stdout.write('QUIT\n')
      setTimeout(() => process.exit(0), Number(holdMs ?? 0))
    }
  })
)

void door({ action: 'switch' }).then(result => process.stdout.write(`RESULT ${JSON.stringify(result)}\n`))
