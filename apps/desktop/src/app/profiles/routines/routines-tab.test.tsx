// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent } from '@testing-library/dom'
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type * as HermesApi from '@/hermes'
import { en } from '@/i18n/en'
import type { CronJob } from '@/types/cron'
import type { SessionInfo } from '@/types/hermes'

import { RoutinesTab } from './routines-tab'

const createCronJob = vi.fn()
const getCronJobRuns = vi.fn()
const getCronJobs = vi.fn()
const pauseCronJob = vi.fn()
const pluginRest = vi.fn()
const resumeCronJob = vi.fn()
const triggerCronJob = vi.fn()

vi.mock('@/hermes', async importOriginal => ({
  ...(await importOriginal<typeof HermesApi>()),
  createCronJob: (payload: unknown, profile?: string) => createCronJob(payload, profile),
  getCronJobRuns: (jobId: string, limit?: number, profile?: string) => getCronJobRuns(jobId, limit, profile),
  getCronJobs: (profile?: string) => getCronJobs(profile),
  pauseCronJob: (jobId: string, profile?: string) => pauseCronJob(jobId, profile),
  resumeCronJob: (jobId: string, profile?: string) => resumeCronJob(jobId, profile),
  triggerCronJob: (jobId: string, profile?: string) => triggerCronJob(jobId, profile)
}))

vi.mock('@/api/plugins', () => ({
  pluginRest: (...args: unknown[]) => pluginRest(...args)
}))

vi.mock('@/store/notifications', () => ({
  notify: vi.fn(),
  notifyError: vi.fn()
}))

// The tab reuses the cron page's editor; the editor has its own tests. Here a
// stub proves the SAVE lands on the bot whose page is open.
vi.mock('@/app/cron/index', () => ({
  DEFAULT_DELIVER: 'local',
  CronEditorDialog: ({ onSave }: { onSave: (values: Record<string, unknown>) => Promise<void> }) => (
    <button
      onClick={() =>
        void onSave({
          catchUp: undefined,
          deliver: '',
          model: '',
          name: 'Nightly export check',
          prompt: 'Check the export',
          provider: '',
          schedule: '0 8 * * *'
        })
      }
      type="button"
    >
      Save routine
    </button>
  )
}))

const job = (over: Partial<CronJob> & { id: string }): CronJob =>
  ({
    deliver: 'local',
    enabled: true,
    prompt: 'Do the work',
    schedule: { expr: '0 8,13 * * 1-5', kind: 'cron' },
    state: 'scheduled',
    ...over
  }) as CronJob

const intake = job({
  id: 'job-intake',
  last_run_at: '2026-12-03T19:00:00Z',
  name: 'MyMeter intake',
  next_run_at: '2026-12-04T14:00:00Z'
})

const pAce = job({
  id: 'job-7pace',
  last_run_at: '2026-12-03T22:30:00Z',
  name: '7pace check',
  next_run_at: '2026-12-04T22:30:00Z',
  schedule: { expr: '30 16 * * 1-5', kind: 'cron' }
})

let client = new QueryClient({ defaultOptions: { queries: { retry: false } } })

async function renderTab(profile = 'bb8') {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  let result!: ReturnType<typeof render>

  await act(async () => {
    result = render(
      <QueryClientProvider client={client}>
        <RoutinesTab
          copy={en.profiles}
          cronCopy={en.cron}
          onOpenCard={vi.fn()}
          onOpenSession={vi.fn()}
          profile={profile}
        />
      </QueryClientProvider>
    )
  })

  return result
}

const rows = () => Array.from(window.document.querySelectorAll('[data-slot="routine"]')) as HTMLElement[]

beforeEach(() => {
  getCronJobs.mockResolvedValue([intake, pAce])
  getCronJobRuns.mockResolvedValue([])
  pauseCronJob.mockImplementation(async (jobId: string) => job({ enabled: false, id: jobId }))
  pluginRest.mockResolvedValue({ columns: [] })
  resumeCronJob.mockImplementation(async (jobId: string) => job({ enabled: true, id: jobId }))
  triggerCronJob.mockResolvedValue(intake)
})

afterEach(() => {
  cleanup()
  client.clear()
  vi.clearAllMocks()
})

describe('RoutinesTab', () => {
  it('lists the bot’s routines with their schedule and state, active first', async () => {
    getCronJobs.mockResolvedValue([pAce, intake])

    await renderTab()

    await screen.findByText('MyMeter intake')
    expect(rows()).toHaveLength(2)
    expect(within(rows()[0]).getByText('MyMeter intake')).toBeTruthy()
    expect(within(rows()[0]).getByText(/^Weekdays at 8:00/)).toBeTruthy()
    expect(within(rows()[0]).getByText('Active')).toBeTruthy()
    expect(within(rows()[1]).getByText('7pace check')).toBeTruthy()
    expect(getCronJobs).toHaveBeenCalledWith('bb8')
  })

  it('shows four routines and hides the rest behind Show more', async () => {
    getCronJobs.mockResolvedValue([
      intake,
      pAce,
      job({ id: 'c', name: 'Drive space watch', next_run_at: '2026-12-04T15:00:00Z' }),
      job({ id: 'd', name: 'Nightly export check', next_run_at: '2026-12-04T16:00:00Z' }),
      job({ id: 'e', name: 'Weekly summary', next_run_at: '2026-12-05T16:00:00Z' }),
      job({ id: 'f', name: 'Log prune', next_run_at: '2026-12-06T16:00:00Z' })
    ])

    await renderTab()
    await screen.findByText('MyMeter intake')

    expect(rows()).toHaveLength(4)
    expect(screen.queryByText('Log prune')).toBeNull()

    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Show more (2)' })))

    expect(rows()).toHaveLength(6)
    expect(screen.getByText('Log prune')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Show less' })).toBeTruthy()
  })

  it('pauses the job of the bot whose page is open, whatever the sidebar shows', async () => {
    await renderTab('bb8')
    await screen.findByText('MyMeter intake')

    await act(async () => fireEvent.click(within(rows()[0]).getByRole('switch')))

    await waitFor(() => expect(pauseCronJob).toHaveBeenCalledWith('job-intake', { profile: 'bb8' }))
    // The row comes back from the server, so the bot's routines are re-read.
    await waitFor(() => expect(getCronJobs.mock.calls.length).toBeGreaterThan(1))
  })

  it('creates a new routine in the open bot’s profile', async () => {
    await renderTab('bb8')
    await screen.findByText('MyMeter intake')

    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Add routine' })))
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Save routine' })))

    await waitFor(() =>
      expect(createCronJob).toHaveBeenCalledWith(expect.objectContaining({ prompt: 'Check the export' }), { profile: 'bb8' })
    )
  })

  it('says a bot has no routines yet instead of showing an empty list', async () => {
    getCronJobs.mockResolvedValue([])

    await renderTab()

    await screen.findByText('No routines on this bot yet')
    expect(screen.getByRole('button', { name: 'Add routine' })).toBeTruthy()
  })

  it('shows a failed load with a working Retry, never an empty list', async () => {
    getCronJobs.mockRejectedValueOnce(new Error('gateway down'))

    await renderTab()

    await screen.findByText('Failed to load routines')
    expect(screen.queryByText('No routines on this bot yet')).toBeNull()

    getCronJobs.mockResolvedValue([intake])
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Retry' })))

    await screen.findByText('MyMeter intake')
  })

  it('opens a routine’s detail with its schedule, prompt and run history', async () => {
    getCronJobRuns.mockResolvedValue([
      {
        id: 'run-1',
        preview: 'intake bb8-intake-2026-11-30-am created t_deadbeef',
        started_at: Math.floor(new Date('2026-12-03T19:00:00Z').getTime() / 1000),
        title: 'COMPLETED · intake bb8-intake-2026-11-30-am'
      } as unknown as SessionInfo
    ])
    pluginRest.mockResolvedValue({ columns: [{ tasks: [{ id: 't_deadbeef', title: 'Nightly export check' }] }] })

    await renderTab()
    await screen.findByText('MyMeter intake')

    await act(async () => fireEvent.click(within(rows()[0]).getByRole('button', { expanded: false })))

    await screen.findByText('Do the work')
    expect(screen.getByText('Schedule')).toBeTruthy()
    expect(screen.getByText('0 8,13 * * 1-5')).toBeTruthy()
    expect(screen.getByText('Deliver')).toBeTruthy()
    expect(screen.getByText(/^Last run/)).toBeTruthy()
    expect(screen.getByText('Next run')).toBeTruthy()

    expect(await screen.findByRole('button', { name: 'Open Nightly export check' })).toBeTruthy()
    expect(screen.getByText('t_deadbeef · Nightly export check')).toBeTruthy()
  })

  it('names a card the board cannot find instead of showing a dead chip', async () => {
    getCronJobRuns.mockResolvedValue([
      {
        id: 'run-1',
        preview: 'intake created t_feedface',
        title: 'COMPLETED · intake'
      } as unknown as SessionInfo
    ])

    await renderTab()
    await screen.findByText('MyMeter intake')

    await act(async () => fireEvent.click(within(rows()[0]).getByRole('button', { expanded: false })))

    await screen.findByText('t_feedface · card not found')
    expect(screen.queryByRole('button', { name: /^Open t_feedface/ })).toBeNull()
  })

  it('shows a failed run in red with Run again, which fires that bot’s job once', async () => {
    getCronJobs.mockResolvedValue([job({ ...intake, last_error: 'script exited 1', state: 'error' })])

    await renderTab('bb8')
    await screen.findByText('MyMeter intake')

    await act(async () => fireEvent.click(within(rows()[0]).getByRole('button', { expanded: false })))

    await screen.findByText('script exited 1')

    const again = screen.getByRole('button', { name: 'Run again' })

    await act(async () => fireEvent.click(again))

    await waitFor(() => expect(triggerCronJob).toHaveBeenCalledWith('job-intake', { profile: 'bb8' }))
    await waitFor(() => expect(triggerCronJob).toHaveBeenCalledTimes(1))
  })
})
