/**
 * Temple Guard — desktop half of plugins/temple_guard (v1, watch-only).
 *
 * The Guardian panel from Sabé's mock: status, live alerts, what I blocked
 * today, Internet, model fingerprint and the audit log. Every section is
 * collapsible (no scroll of doom) and the panel lives on its own page.
 *
 * v1 runs nothing. The Quarantine / Block / Allow-once taps are drawn, say "v2",
 * post their intent to the audit log, and answer honestly.
 */
import {
  atom,
  Button,
  cn,
  host,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  Tip,
  useQuery,
  useValue
} from '@hermes/plugin-sdk'
import { jsx, jsxs, Fragment } from 'react/jsx-runtime'

let rest = null

function bindRest(r) {
  rest = r
  return () => {
    rest = null
  }
}

/** One stable nanostore atom per key, so a re-render never drops local state. */
const _atoms = new Map()
function stableAtom(key, initial = null) {
  if (!_atoms.has(key)) _atoms.set(key, atom(initial))
  return _atoms.get(key)
}

async function api(path, opts) {
  if (!rest) throw new Error('temple_guard: rest not bound')
  return rest(path, opts)
}

const GREEN = 'var(--green, #55a583)'
const RED = 'var(--red, #e75e78)'
const AMBER = 'var(--amber, #fbbf24)'

function useStatus() {
  return useQuery({
    queryKey: ['temple_guard', 'status', useValue(host.state.connectionId) || 'local'],
    queryFn: () => api('/status'),
    refetchInterval: 5000
  })
}

function Dot({ color }) {
  return jsx('span', {
    'aria-hidden': true,
    className: 'inline-block h-2 w-2 rounded-full',
    style: { background: color, boxShadow: `0 0 8px ${color}` }
  })
}

function Chip({ tone, children }) {
  const color = tone === 'on' ? GREEN : tone === 'warn' ? AMBER : RED
  return jsxs('span', {
    className: 'inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs',
    style: { borderColor: `color-mix(in srgb, ${color} 45%, transparent)`, color },
    children: [jsx(Dot, { color }), children]
  })
}

function Section({ title, count, open, children, note }) {
  return jsxs('details', {
    open: !!open,
    className: 'rounded-xl border border-white/10 bg-black/20 overflow-hidden',
    children: [
      jsxs('summary', {
        className: 'cursor-pointer px-3 py-2 text-sm font-medium flex items-center justify-between gap-2',
        children: [
          jsx('span', { children: title }),
          jsx('span', {
            className: 'opacity-50 tabular-nums',
            children: count === undefined || count === null ? '' : String(count)
          })
        ]
      }),
      jsxs('div', {
        className: 'px-3 pb-3 flex flex-col gap-2 text-sm',
        children: [note ? jsx('p', { className: 'text-xs opacity-60', children: note }) : null, children]
      })
    ]
  })
}

/**
 * The green active glow with a travelling border line, on any place the guard
 * is working. Built in from the start (GM UI standard).
 */
function TravellingGlow({ active, label }) {
  if (!active) return null
  return jsxs(Fragment, {
    children: [
      jsx('style', {
        children:
          '@keyframes templeGuardScan{0%{background-position:200% 0}100%{background-position:-200% 0}}' +
          '@keyframes templeGuardBorder{0%{transform:translateX(-100%)}100%{transform:translateX(400%)}}'
      }),
      jsx('div', {
        'aria-hidden': true,
        className: 'pointer-events-none absolute inset-0 rounded-xl overflow-hidden',
        style: {
          boxShadow:
            '0 0 0 1px color-mix(in srgb, #22c55e 55%, transparent), 0 0 24px color-mix(in srgb, #22c55e 25%, transparent)'
        },
        children: jsx('div', {
          style: {
            position: 'absolute',
            top: 0,
            bottom: 0,
            width: '25%',
            background: 'linear-gradient(90deg, transparent, color-mix(in srgb, #22c55e 35%, transparent), transparent)',
            animation: 'templeGuardBorder 2.4s linear infinite'
          }
        })
      }),
      jsx('span', {
        className: 'absolute -top-0 left-3 -translate-y-1/2 rounded-full bg-black px-2 text-[10px] text-green-400',
        children: label || 'working'
      })
    ]
  })
}

function Fact({ label, value }) {
  if (!value) return null
  return jsxs('div', {
    className: 'flex gap-2 text-xs',
    children: [
      jsx('span', { className: 'opacity-50 w-16 shrink-0', children: label }),
      jsx('span', { className: 'break-all opacity-80', children: String(value) })
    ]
  })
}

function tapLabel(action) {
  if (action === 'quarantine') return 'Quarantine'
  if (action === 'block') return 'Block'
  return 'Allow once'
}

function AlertCard({ alert }) {
  const [reply] = [stableAtom(`reply-${alert.id}`)]
  const setReply = reply.set
  const answer = useValue(reply)
  const check = alert.second_check || {}
  const agree = check.verdict === 'agrees'
  return jsxs('li', {
    className: 'rounded-lg border border-white/5 px-3 py-2 flex flex-col gap-1.5',
    children: [
      jsxs('div', {
        className: 'flex items-center justify-between gap-2',
        children: [
          jsxs('span', {
            className: 'text-xs uppercase tracking-wide opacity-70',
            children: [alert.kind_label || alert.kind, alert.clock ? ` · ${alert.clock}` : '']
          }),
          jsxs(Chip, {
            tone: agree ? 'on' : check.verdict === 'no opinion' ? 'warn' : 'off',
            children: [
              'Second check: ',
              check.verdict || 'not run',
              check.risk ? ` · ${check.risk} risk` : ''
            ]
          })
        ]
      }),
      jsx('div', { className: 'font-medium', children: alert.what }),
      jsxs('div', {
        className: 'text-xs leading-relaxed',
        children: [
          jsx('span', {
            className: 'opacity-50',
            children: alert.explained_by === 'model' ? 'Local model: ' : 'No model: '
          }),
          jsx('span', { className: 'opacity-90', children: alert.words })
        ]
      }),
      jsx(Fact, { label: 'Path', value: alert.path }),
      jsx(Fact, { label: 'Signer', value: alert.signer }),
      jsx(Fact, { label: 'Parent', value: alert.parent }),
      jsx(Fact, { label: 'Detail', value: alert.detail }),
      check.verdict
        ? jsxs('ul', {
            className: 'text-xs opacity-70 list-disc pl-4',
            children: (check.reasons || []).map((reason, index) =>
              jsx('li', { children: reason }, `${alert.id}-r${index}`)
            )
          })
        : null,
      jsxs('div', {
        className: 'flex flex-wrap items-center gap-2 pt-1',
        children: [
          ...alert.taps.map(action =>
            jsx(
              Button,
              {
                variant: 'ghost',
                onClick: async () => {
                  const out = await api('/tap', {
                    method: 'POST',
                    body: { id: alert.id, action }
                  })
                  setReply({
                    action,
                    text: out.message || (out.ran ? 'ran' : 'logged, nothing ran'),
                    refused: !!out.refused
                  })
                },
                children: `${tapLabel(action)} (v2)`
              },
              `${alert.id}-${action}`
            )
          ),
          jsx('span', { className: 'text-[10px] uppercase tracking-wide opacity-40', children: 'taps log only' })
        ]
      }),
      answer
        ? jsx('div', {
            className: 'text-xs rounded bg-white/5 px-2 py-1',
            style: { color: answer.refused ? AMBER : undefined },
            children: answer.text
          })
        : null
    ]
  })
}

function StatusPanel({ data, scanning, onScan }) {
  const settings = data.settings || []
  const watch = settings.find(s => s.key === 'templeguard.watch_enabled') || {}
  return jsxs('div', {
    className: 'relative rounded-xl border border-white/10 bg-black/20 p-3 flex flex-col gap-2',
    children: [
      jsx(TravellingGlow, { active: scanning, label: scanning ? 'looking' : '' }),
      jsxs('div', {
        className: 'flex items-center justify-between gap-2',
        children: [
          jsxs('div', {
            children: [
              jsx('div', { className: 'text-sm font-medium', children: 'This machine' }),
              jsx('div', {
                className: 'text-xs opacity-60',
                children: data.last_scan
                  ? `Last look ${new Date(data.last_scan).toLocaleString('en-US', { timeZone: 'America/Chicago' })} CT`
                  : 'No look yet'
              })
            ]
          }),
          jsx(Button, {
            variant: 'ghost',
            onClick: onScan,
            // The button carries the busy state so a click always lands on a
            // finished scan, and a second click can never stack two scans.
            disabled: scanning,
            children: scanning ? 'Looking…' : 'Scan now'
          })
        ]
      }),
      jsxs('div', {
        className: 'flex flex-wrap gap-2 text-xs',
        children: [
          jsx(Chip, {
            tone: data.watching ? 'on' : 'off',
            children: data.watching ? 'Watching · read only' : 'Not watching'
          }),
          jsx(Chip, {
            tone: data.second_check ? 'on' : 'off',
            children: data.second_check ? 'Second check on' : 'Second check NULL'
          }),
          jsx(Chip, {
            tone: data.model.verified ? 'on' : 'off',
            children: data.model.verified ? 'Brain pinned' : 'No brain'
          }),
          jsx(Chip, {
            tone: data.egress_null ? 'warn' : 'off',
            children: data.egress_null ? 'Internet off' : 'Internet: ask me'
          })
        ]
      }),
      data.watching
        ? null
        : jsxs('p', {
            className: 'text-xs',
            style: { color: RED },
            children: [
              'Not watching: ',
              jsx('code', { children: 'templeguard.watch_enabled' }),
              ' is NULL. Turn it on in Settings ▸ Temple Guard.'
            ]
          }),
      jsxs('p', {
        className: 'text-[11px] opacity-50',
        children: [
          'Tamper-evident, not incorruptible. It reads metadata only; no passwords, keys or money values. ',
          watch.shown ? `Watching setting: ${watch.shown}.` : ''
        ]
      })
    ]
  })
}

function TapsPanel({ counts }) {
  const rows = [
    ['Quarantine', counts.quarantine],
    ['Block', counts.block],
    ['Allow once', counts.allow]
  ]
  return jsxs('div', {
    className: 'flex flex-col gap-2',
    children: [
      jsxs('div', {
        className: 'flex items-end gap-4',
        children: [
          jsxs('div', {
            children: [
              jsx('div', { className: 'text-2xl font-semibold tabular-nums', children: String(counts.total || 0) }),
              jsx('div', { className: 'text-xs opacity-60', children: counts.label || 'taps today (nothing ran)' })
            ]
          }),
          jsx('div', {
            className: 'flex flex-col text-xs opacity-70',
            children: rows.map(([label, value]) => jsx('span', { children: `${label} ${value}` }, label))
          })
        ]
      }),
      jsx('p', {
        className: 'text-xs opacity-60',
        children:
          'v1 counts your taps, not blocks: nothing is quarantined or blocked until v2, and the log says so on every row.'
      })
    ]
  })
}

function InternetPanel({ data, onSet }) {
  return jsxs('div', {
    className: 'flex flex-col gap-2',
    children: [
      jsxs('div', {
        className: 'flex flex-wrap items-center gap-2',
        children: [
          jsx(Chip, { tone: data.egress_null ? 'warn' : 'off', children: data.egress_null ? 'Off' : 'Ask me' }),
          jsx(Button, {
            variant: 'ghost',
            onClick: () => onSet(data.egress_null ? 'ask' : null),
            children: data.egress_null ? 'Ask me' : 'Turn off'
          })
        ]
      }),
      jsx('p', {
        className: 'text-xs opacity-60',
        children:
          'Off is NULL, and the screen names it. Ask me holds each request for a tap. There is no allow-all, ever.'
      }),
      jsx('p', {
        className: 'text-xs opacity-60',
        children:
          'The guard itself opens no route off this machine: one loopback call to Ollama, nothing else.'
      })
    ]
  })
}

function FingerprintPanel({ model, onOffer }) {
  const print = model.fingerprint || {}
  const offered = stableAtom('model-offer')
  const offer = useValue(offered)
  const name = stableAtom('model-offer-name', print.model || '')
  const wanted = useValue(name)
  return jsxs('div', {
    className: 'flex flex-col gap-2',
    children: [
      jsxs('div', {
        className: 'flex items-center justify-between gap-2',
        children: [
          jsxs('div', {
            children: [
              jsx('div', {
                className: 'font-mono text-sm',
                style: { color: model.verified ? GREEN : RED },
                children: print.short || 'NULL'
              }),
              jsx('div', {
                className: 'text-xs opacity-60',
                children: model.verified
                  ? `${print.model || 'local model'} · manifest and GGUF match the pin`
                  : model.pin_null
                    ? 'No brain: templeguard.model_pin is NULL'
                    : 'Pin does not match the model on disk'
              })
            ]
          }),
          jsx(Button, {
            variant: 'ghost',
            onClick: async () => {
              // The service pins one named model; an empty body could never work.
              const model_name = String(wanted || '').trim()
              if (!model_name) {
                offered.set({ reason: 'Type the model name first, for example llama3.2:3b.' })
                return
              }
              try {
                const out = await onOffer(model_name)
                offered.set(out || { reason: 'Offered. v1 loads no model.' })
              } catch (err) {
                offered.set({ reason: `The offer request failed: ${err && err.message ? err.message : err}` })
              }
            },
            children: 'Offer a pin'
          })
        ]
      }),
      jsx('input', {
        'aria-label': 'Local model name',
        className: 'w-full rounded bg-white/5 border border-white/10 px-2 py-1 text-xs font-mono',
        placeholder: 'local model name, for example llama3.2:3b',
        value: wanted || '',
        onChange: (e) => name.set(e.target.value)
      }),
      print.full && print.full !== 'NULL'
        ? jsx('div', { className: 'text-[10px] font-mono opacity-40 break-all', children: print.full })
        : null,
      model.reasons && model.reasons.length
        ? jsx('ul', {
            className: 'text-xs list-disc pl-4',
            style: { color: RED },
            children: model.reasons.map((reason, index) => jsx('li', { children: reason }, `m${index}`))
          })
        : null,
      offer
        ? jsxs('div', {
            className: 'text-xs rounded bg-white/5 px-2 py-1 flex flex-col gap-1',
            children: [
              jsx('div', {
                children:
                  offer.reason || 'Offered. v1 loads no model; a pin changes only by your tap.'
              }),
              offer.old || offer.new
                ? jsxs('div', {
                    className: 'font-mono text-[10px] opacity-70 break-all',
                    children: [
                      `old ${(offer.old && offer.old.short) || 'NULL'}`,
                      jsx('br', {}),
                      `new ${(offer.new && offer.new.short) || 'NULL'}`
                    ]
                  })
                : null
            ]
          })
        : null,
      jsx('p', {
        className: 'text-xs opacity-60',
        children:
          'Start refuses on a mismatch. A new pin shows the old hash and the new hash and needs your tap.'
      })
    ]
  })
}

function AuditPanel({ data, onCheck }) {
  const chain = data.audit.chain || {}
  const today = data.audit.today || {}
  const checked = stableAtom('chain-result')
  const result = useValue(checked)
  return jsxs('div', {
    className: 'flex flex-col gap-2',
    children: [
      jsxs('div', {
        className: 'flex flex-wrap items-center justify-between gap-2',
        children: [
          jsxs('div', {
            className: 'text-xs opacity-70',
            children: [
              `${chain.rows_checked || 0} rows · ${chain.days_checked || 0} day(s) · today ${today.rows || 0}`,
              jsx('div', {
                className: 'font-mono text-[10px] opacity-50 break-all',
                children: `head ${String(chain.head || '').slice(0, 16)}…`
              })
            ]
          }),
          jsx(Button, {
            variant: 'ghost',
            onClick: async () => {
              // A failed request must say so on screen; swallowing it would leave
              // the panel silent with no result and look like a hang.
              try {
                const out = await onCheck()
                checked.set(out || null)
              } catch (err) {
                checked.set({
                  ok: false,
                  broken_at: 'request',
                  reason: String((err && err.message) || err)
                })
              }
            },
            children: 'Check the chain'
          })
        ]
      }),
      result
        ? jsx('div', {
            className: 'text-xs rounded px-2 py-1',
            style: {
              color: result.ok ? GREEN : RED,
              background: result.ok ? 'color-mix(in srgb, #22c55e 12%, transparent)' : 'color-mix(in srgb, #e75e78 12%, transparent)'
            },
            children: result.ok
              ? `Chain holds: ${result.rows_checked} rows recomputed from the day anchor.`
              : `Chain broken at ${result.broken_at}: ${result.reason}`
          })
        : null,
      jsx('p', { className: 'text-xs opacity-60', children: `Append-only, on S: (${data.audit.dir}). A rewritten row fails the check.` })
    ]
  })
}

function GuardianPage() {
  const statusQ = useStatus()
  const scanning = stableAtom('scanning', false)
  const busy = useValue(scanning)
  const data = statusQ.data

  async function runScan() {
    scanning.set(true)
    try {
      await api('/scan', { method: 'POST' })
      statusQ.refetch?.()
    } finally {
      scanning.set(false)
    }
  }

  if (!data) {
    return jsx('div', { className: 'p-4 text-sm opacity-60', children: 'Reading the guard…' })
  }
  const alerts = data.alerts || []

  return jsxs('div', {
    className: 'relative flex h-full flex-col gap-3 p-4 overflow-auto',
    children: [
      jsxs('div', {
        className: 'flex items-end justify-between gap-3',
        children: [
          jsxs('div', {
            children: [
              jsx('h1', { className: 'text-lg font-semibold', children: 'Temple Guard' }),
              jsx('p', {
                className: 'text-xs opacity-60',
                children: 'Watches this machine, explains what it sees in plain words, and logs everything. It runs nothing in v1.'
              })
            ]
          }),
          jsx('span', { className: 'text-[10px] uppercase tracking-wide opacity-40', children: 'watch-only v1' })
        ]
      }),
      jsx(StatusPanel, { data, scanning: busy, onScan: runScan }),
      jsx(Section, {
        title: 'Live alerts',
        count: alerts.length,
        open: true,
        note: alerts.length
          ? 'Each one is explained, second-checked and logged. The taps say v2.'
          : data.watching
            ? 'Nothing new since the last look.'
            : 'Not watching yet — nothing has been read.',
        children: alerts.length
          ? jsx('ul', {
              className: 'flex flex-col gap-2',
              children: alerts.map(alert => jsx(AlertCard, { alert }, alert.id))
            })
          : null
      }),
      jsx(Section, {
        title: 'What I blocked today',
        count: (data.counts && data.counts.total) || 0,
        open: true,
        children: jsx(TapsPanel, { counts: data.counts || {} })
      }),
      jsx(Section, {
        title: 'Internet',
        count: data.egress_null ? 'off' : 'ask',
        open: true,
        children: jsx(InternetPanel, {
          data,
          onSet: async mode => {
            await api('/egress', { method: 'POST', body: { mode } })
            statusQ.refetch?.()
          }
        })
      }),
      jsx(Section, {
        title: 'Model fingerprint',
        count: data.model.verified ? 'pinned' : 'NULL',
        open: true,
        children: jsx(FingerprintPanel, {
          model: data.model,
          onOffer: async model_name => {
            const out = await api('/model/offer', { method: 'POST', body: { model: model_name } })
            statusQ.refetch?.()
            return out
          }
        })
      }),
      jsx(Section, {
        title: 'Audit log',
        count: (data.audit.chain && data.audit.chain.rows_checked) || 0,
        open: true,
        children: jsx(AuditPanel, {
          data,
          onCheck: async () => {
            // One POST returns the report; return it so the panel can show it.
            const out = await api('/chain/check', { method: 'POST' })
            statusQ.refetch?.()
            return out
          }
        })
      })
    ]
  })
}

function SettingsPage() {
  const statusQ = useStatus()
  const data = statusQ.data
  if (!data) return jsx('div', { className: 'p-4 text-sm opacity-60', children: 'Reading settings…' })
  return jsxs('div', {
    className: 'flex flex-col gap-3 p-4',
    children: [
      jsxs('div', {
        children: [
          jsx('h1', { className: 'text-lg font-semibold', children: 'Temple Guard' }),
          jsx('p', {
            className: 'text-xs opacity-60',
            children: 'Every setting starts NULL. NULL means off, and it is shown as NULL, never a friendly default.'
          })
        ]
      }),
      jsx('ul', {
        className: 'flex flex-col gap-2',
        children: (data.settings || []).map(setting =>
          jsxs(
            'li',
            {
              className: 'rounded-lg border border-white/10 px-3 py-2',
              children: [
                jsxs('div', {
                  className: 'flex items-center justify-between gap-2',
                  children: [
                    jsx('span', { className: 'text-sm font-medium', children: setting.label }),
                    jsx('span', {
                      className: 'text-xs font-mono',
                      style: { color: setting.null ? RED : GREEN },
                      children: setting.null ? 'NULL' : setting.shown
                    })
                  ]
                }),
                jsx('div', { className: 'text-[11px] font-mono opacity-40', children: setting.key }),
                jsx('div', { className: 'text-xs opacity-60', children: setting.meaning })
              ]
            },
            setting.key
          )
        )
      }),
      jsxs('div', {
        className: 'flex flex-wrap gap-2',
        children: [
          jsx(Button, {
            onClick: async () => {
              await api('/watch', { method: 'POST', body: { on: !data.watching } })
              statusQ.refetch?.()
            },
            children: data.watching ? 'Stop watching' : 'Start watching'
          }),
          jsx(Button, {
            variant: 'ghost',
            onClick: () => host.navigate('/temple-guard'),
            children: 'Open Temple Guard'
          })
        ]
      }),
      jsx(Tip, {
        children:
          'v1 reads metadata only: processes, ports, addresses, autostarts and SHA-256 of folders you name. No passwords, keys, mail or money values.'
      })
    ]
  })
}

export default {
  id: 'temple_guard',
  name: 'Temple Guard',
  description: 'Watch-only guard: local sensors, one pinned local model explains, a second check, a hash-chained audit log.',
  defaultEnabled: true,
  register(ctx) {
    const unbind = bindRest(ctx.rest)
    ctx.onDispose?.(unbind)

    ctx.registerSettingsPage?.({
      id: 'settings',
      title: 'Temple Guard',
      icon: 'shield',
      order: 41,
      render: () => jsx(SettingsPage, {})
    })

    ctx.register({
      id: 'temple-guard-route',
      area: ROUTES_AREA,
      order: 41,
      // ROUTES_AREA reads `path` from `data` and the renderer from the
      // CONTRIBUTION itself (routes.ts `render: c.render!`). A render nested in
      // `data` is dropped, the path never registers, and every navigate lands
      // back on the home screen.
      data: { path: '/temple-guard' },
      render: () => jsx(GuardianPage, {})
    })

    ctx.register({
      id: 'temple-guard-nav',
      area: SIDEBAR_NAV_AREA,
      order: 43,
      data: {
        id: 'temple-guard',
        path: '/temple-guard',
        label: 'Temple Guard',
        codicon: 'shield'
      }
    })
  }
}
