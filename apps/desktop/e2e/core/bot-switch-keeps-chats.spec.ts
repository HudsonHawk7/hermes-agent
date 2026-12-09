/**
 * Bots: a roster click is VIEW-ONLY, and A -> B -> A leaves the chat you were
 * in one click away.
 *
 * The GM, 12/1: "It doesn't seem very functional switching from one bot to
 * another. Chats just disappear now." And his ruling the same day: a bot click
 * must not start the chat or instantiate the model — it may wait for the first
 * send. So this spec walks the person's path and reads the truth off disk:
 *
 *   1. Click a bot with no Bot Chat yet: nothing is created, nothing is sent,
 *      no model is woken. The view is an empty chat.
 *   2. Say something: THAT is when the canonical "Bot Chat" row appears, still
 *      found and adopted by its title.
 *   3. Open a side-chat on the same bot and use it.
 *   4. Switch to another bot and back: the side-chat is still one click away,
 *      and neither chat was reaped from under an open tab.
 *
 * Only the LLM is faked (a scripted provider). The app, the gateways and the
 * state.db files are real. Two profiles on one `HERMES_HOME`, both cold, are
 * what make the switch real. A's orphan grace is shortened to 3 s so a reap
 * under an open tab shows up inside a test, not after 5 min.
 *
 * Every observation is collected first and asserted at the end, so one red run
 * reports the whole picture instead of stopping at the first breach.
 */

import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { DatabaseSync } from 'node:sqlite'

import { expect, type Page, test } from '@playwright/test'

import {
  coreAppEnv,
  type CoreSandbox,
  createCoreSandbox,
  currentSessionId,
  launchCoreApp,
  recordWebSockets,
  send,
  storedSessionForMarker,
  waitForInteractive,
  writeProviderHome
} from './harness'
import { startScriptedProvider } from './provider'

/** Bot A: the one the GM was chatting with. Bot B: the one he switched to. */
const A = 'sabe'
const B = 'voss'
const A_LABEL = 'Sabe Fixture'
const B_LABEL = 'Voss Fixture'

const nonce = Math.random()
  .toString(36)
  .slice(2, 8)
  .replace(/[^a-z0-9]/g, 'x')
  .padEnd(4, 'q')

const U = (n: number) => `U${n}-${nonce}`

const SHOTS = process.env.BOT_SWITCH_SHOTS ?? path.join(os.tmpdir(), 'bot-switch-chats')

interface SessionRow {
  ended_at: null | number
  end_reason: null | string
  hidden: number
  id: string
  message_count: number
  title: null | string
}

function dbPath(sandbox: CoreSandbox, profile: string): string {
  return profile === 'default'
    ? path.join(sandbox.hermesHome, 'state.db')
    : path.join(sandbox.hermesHome, 'profiles', profile, 'state.db')
}

/** Every stored session row for a profile, oldest first — straight off disk. */
function sessionRows(sandbox: CoreSandbox, profile: string): SessionRow[] {
  const file = dbPath(sandbox, profile)

  if (!fs.existsSync(file)) {
    return []
  }

  const db = new DatabaseSync(file, { readOnly: true })

  try {
    return db
      .prepare(
        'SELECT id, title, hidden, message_count, ended_at, end_reason FROM sessions ORDER BY started_at'
      )
      .all() as unknown as SessionRow[]
  } catch {
    return []
  } finally {
    db.close()
  }
}

/** Every stored message row for a profile (any session) — the send receipt. */
function messageCount(sandbox: CoreSandbox, profile: string): number {
  const file = dbPath(sandbox, profile)

  if (!fs.existsSync(file)) {
    return 0
  }

  const db = new DatabaseSync(file, { readOnly: true })

  try {
    const row = db.prepare('SELECT COUNT(*) AS n FROM messages').get() as undefined | { n: number }

    return Number(row?.n ?? 0)
  } catch {
    return 0
  } finally {
    db.close()
  }
}

async function shot(page: Page, name: string): Promise<string> {
  fs.mkdirSync(SHOTS, { recursive: true })
  const file = path.join(SHOTS, `${name}.png`)
  await page.screenshot({ path: file })
  console.log(`[shot] ${file}`)

  return file
}

/** Front the Bots pane the way a person does and wait for its roster rows. */
async function openBots(page: Page) {
  const tab = page
    .getByRole('button', { name: 'Bots', exact: true })
    .or(page.getByRole('tab', { name: 'Bots', exact: true }))
    .first()

  await tab.click()
  await expect(page.locator('[data-roster-key]').first()).toBeVisible({ timeout: 60_000 })
}

async function clickBot(page: Page, key: string, label: string) {
  const row = page.locator(`[data-roster-key*="${key}"]`).first()
  await expect(row, `the roster shows ${label}`).toBeVisible({ timeout: 60_000 })
  await row.click({ timeout: 20_000 })
}

test('a bot click is view-only and A to B to A leaves the side-chat in reach', async () => {
  test.setTimeout(1_800_000)

  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('bot-switch')

  // Both bots are cold at the click: no backend has been dialled for either.
  writeProviderHome(sandbox.hermesHome, provider.url)
  writeProviderHome(path.join(sandbox.hermesHome, 'profiles', A), provider.url)
  writeProviderHome(path.join(sandbox.hermesHome, 'profiles', B), provider.url)
  // A short orphan grace on A's profile: a reap under an open tab becomes
  // visible in seconds instead of after the 300 s default.
  fs.writeFileSync(
    path.join(sandbox.hermesHome, 'profiles', A, 'config.yaml'),
    fs.readFileSync(path.join(sandbox.hermesHome, 'profiles', A, 'config.yaml'), 'utf8') +
      'sessions:\n  orphan_end_grace_s: 3\n'
  )
  fs.writeFileSync(
    path.join(sandbox.hermesHome, 'profiles', A, 'profile.yaml'),
    `display_name: "${A_LABEL}"\n`
  )
  fs.writeFileSync(
    path.join(sandbox.hermesHome, 'profiles', B, 'profile.yaml'),
    `display_name: "${B_LABEL}"\n`
  )

  const { app, page } = await launchCoreApp(coreAppEnv(sandbox))
  const ws = recordWebSockets(page)
  const facts: Record<string, unknown> = {}
  const failures: string[] = []

  const check = (ok: boolean, message: string) => {
    if (!ok) {
      failures.push(message)
    }
  }

  try {
    await waitForInteractive(app, page)
    await openBots(page)
    await shot(page, '00-roster')

    // ---- 1. A click with no Bot Chat yet is view-only ----------------------
    const rowsBefore = sessionRows(sandbox, A)
    const messagesBefore = messageCount(sandbox, A)

    await clickBot(page, A, A_LABEL)
    await page.waitForTimeout(6_000)

    const rowsAfterClick = sessionRows(sandbox, A)
    const messagesAfterClick = messageCount(sandbox, A)

    await shot(page, '01-after-first-click')

    facts.click = {
      rowsAfter: rowsAfterClick,
      rowsBefore,
      messagesAfter: messagesAfterClick,
      messagesBefore,
      viewHash: await currentSessionId(page)
    }

    // ---- 2. The first send is what mints the canonical row ----------------
    const sayHello = U(1)
    provider.script(sayHello, [{ text: ['hello back ', sayHello] }])
    await send(page, `${sayHello} first thing I say`, 'Enter', ws)
    await page
      .getByText(`hello back ${sayHello}`)
      .first()
      .waitFor({ timeout: 120_000 })
      .catch(() => {})

    const botChatId = storedSessionForMarker(sandbox, A, sayHello)
    const afterFirstSend = sessionRows(sandbox, A)

    facts.firstSend = { afterFirstSend, botChatId, hash: await currentSessionId(page) }
    await shot(page, '02-first-send')


    // ---- 3. A side-chat on the same bot ----------------------------------
    const rowA = page.locator(`[data-roster-key*="${A}"]`).first()
    await rowA.click({ button: 'right', timeout: 20_000 })

    const newChat = page.getByRole('menuitem', { name: /new chat with/i }).first()

    const sideChatOffered = await newChat
      .waitFor({ timeout: 20_000 })
      .then(() => true)
      .catch(() => false)

    let sideChatId: null | string = null

    if (sideChatOffered) {
      await newChat.click()

      const sideSay = U(2)
      provider.script(sideSay, [{ text: ['side reply ', sideSay] }])
      await send(page, `${sideSay} side chat line`, 'Enter', ws)
      await page
        .getByText(`side reply ${sideSay}`)
        .first()
        .waitFor({ timeout: 120_000 })
        .catch(() => {})

      sideChatId = storedSessionForMarker(sandbox, A, sideSay)
    }

    facts.sideChat = { rowsA: sessionRows(sandbox, A), sideChatId, sideChatOffered }
    await shot(page, '03-side-chat')

    // ---- 4. A -> B -> A --------------------------------------------------
    await clickBot(page, B, B_LABEL)
    await page.waitForTimeout(12_000) // longer than A's 3 s orphan grace
    await shot(page, '04-on-b')

    await clickBot(page, A, A_LABEL)
    await page.waitForTimeout(5_000)
    await shot(page, '05-back-on-a')

    const rowsBackOnA = sessionRows(sandbox, A)
    const hashBackOnA = await currentSessionId(page)
    const sideRow = rowsBackOnA.find(row => row.id === sideChatId)
    const pageText = await page.evaluate(() => document.body.innerText)

    facts.switchBack = {
      hashBackOnA,
      rowsBackOnA,
      sideChatListed: Boolean(sideRow?.title) && pageText.includes(String(sideRow?.title)),
      sideRow,
      wsFrames: (ws.sent ?? []).length
    }

    // ---- The contract, asserted once the whole picture is on disk ---------

    // AC 1: the click created no row, sent nothing, and the view is empty.
    check(
      rowsAfterClick.length === 0,
      `AC1: clicking ${A_LABEL} created no session row — got ${JSON.stringify(rowsAfterClick)}`
    )
    check(
      messagesAfterClick === messagesBefore,
      `AC1: clicking ${A_LABEL} sent nothing — ${messagesAfterClick} message rows, was ${messagesBefore}`
    )

    // AC 2: the first send mints exactly the canonical row, by title.
    check(Boolean(botChatId), 'AC2: the first send stored its turn in A')
    check(
      afterFirstSend.filter(row => row.id === botChatId && row.title === 'Bot Chat').length === 1,
      `AC2: the row the first send minted is the canonical Bot Chat — got ${JSON.stringify(afterFirstSend)}`
    )

    // AC 4: the side-chat survives the switch and stays one click away.
    check(sideChatOffered, 'AC4: the roster offers a side-chat')
    check(Boolean(sideChatId), 'AC4: the side-chat stored its turn in A')
    check(sideChatId !== botChatId, 'AC4: the side-chat is not the Bot Chat')

    for (const id of [botChatId, sideChatId]) {
      const row = rowsBackOnA.find(candidate => candidate.id === id)

      check(Boolean(row), `AC4: A still has ${id} on disk after A -> B -> A`)

      if (row) {
        check(
          row.end_reason === null,
          `AC4: ${id} was reaped from under an open tab (end_reason=${row.end_reason})`
        )
      }
    }

    check(
      hashBackOnA === botChatId,
      `AC4: the roster click lands on the canonical Bot Chat — landed on ${hashBackOnA}`
    )
    check(
      Boolean(sideRow?.title) && pageText.includes(String(sideRow?.title)),
      `AC4: the side-chat "${sideRow?.title}" is visible after A -> B -> A`
    )

    expect(failures, failures.join('\n\n')).toEqual([])
  } finally {
    fs.mkdirSync(SHOTS, { recursive: true })
    fs.writeFileSync(path.join(SHOTS, 'facts.json'), JSON.stringify(facts, null, 2))
    await app.close()
    await provider.close()
  }
})
