// The desk on a phone: the web dashboard's /kalshi page on a window under PHONE_MAX_PX. One column, every widget full
// width in its saved order with the docked ones first; no drag grid and no resize handle. Each widget header has Move
// up, Move down and Close, and "+ Widget" brings a closed one back. This layout is saved apart from the wide one
// (`phone.` keys in the same plugin storage), so arranging the phone never moves the desk on a big screen. Anything the
// desk shows on hover (a `title`) is also shown in a line under the bar when it is tapped or focused.
import { useEffect, useId, useRef, useState } from 'react'
import { h } from './jsx.mjs'
import { DESK_CSS } from './desk-theme.mjs'
import { CANVAS_CSS } from './canvas-css.mjs'
import { addWidget, arrange, closeWidget, defaultLayout, nudgeWidget, readLayout, writeLayout } from './layout.mjs'
import { widgetList } from './registry.mjs'
import { SaidAloud, SaidInBar, sameLayout, useSaying } from './said.mjs'
import { TopBar } from './topbar.mjs'

export const PHONE_MAX_PX = 700
export const PHONE_QUERY = `(max-width: ${PHONE_MAX_PX - 0.02}px)`

export function phoneStorage(storage) {
  if (!storage) return null
  return {
    get: (key, fallback) => storage.get(`phone.${key}`, fallback),
    set: (key, value) => storage.set(`phone.${key}`, value),
  }
}

// The words a tap or focus on `target` shows: the nearest `title` inside the desk, unless it only repeats the text.
function tipFor(target, root) {
  const node = target && typeof target.closest === 'function' ? target.closest('[title]') : null
  if (!node || !root.contains(node)) return null
  const words = (node.getAttribute('title') || '').trim()
  if (!words || words === (node.textContent || '').trim()) return null
  return words
}

function PhoneFrame({ widget, state, store, uid, docked = false, first = false, last = false, focus = null, onMove = null, onClose = null }) {
  const up = useRef(null)
  const down = useRef(null)
  // after a move the same button keeps focus on the moved widget; at the top or bottom it is off, so its twin takes it
  useEffect(() => {
    if (!focus) return
    const wanted = focus.dir < 0 ? up.current : down.current
    const twin = focus.dir < 0 ? down.current : up.current
    const target = wanted && !wanted.disabled ? wanted : twin
    if (!target) return
    target.focus()
    if (typeof target.scrollIntoView === 'function') target.scrollIntoView({ block: 'nearest' })
  }, [focus && focus.n])
  const Body = widget.render
  const titleId = `kd-ptitle-${widget.id}${uid}`
  const note = widget.note ? widget.note(state) : null
  return h('article', { className: `kd-w kd-pw${docked ? ' docked' : ''}`, 'data-widget': widget.id, 'aria-labelledby': titleId },
    h('header', { className: 'kd-w-head kd-pw-head' },
      h('h2', { id: titleId }, widget.title),
      note ? h('span', { className: 'kd-w-note' }, note) : null,
      docked
        ? null
        : h('span', { className: 'kd-pw-tools' },
          h('button', { ref: up, type: 'button', className: 'kd-wbtn kd-move-up', 'aria-label': `Move ${widget.title} up`, disabled: first, onClick: () => onMove(-1) }, '↑'),
          h('button', { ref: down, type: 'button', className: 'kd-wbtn kd-move-down', 'aria-label': `Move ${widget.title} down`, disabled: last, onClick: () => onMove(1) }, '↓'),
          h('button', { type: 'button', className: 'kd-wbtn kd-pw-close', 'aria-label': `Close ${widget.title} widget`, onClick: onClose }, '✕'))),
    h('div', { className: 'kd-w-body' }, h(Body, { state, store })))
}

export function PhoneDesk({ state, store, storage = null }) {
  const widgets = widgetList()
  const kept = useRef(phoneStorage(storage))
  const [layout, setLayout] = useState(() => readLayout(kept.current, widgets))
  const [layoutKept, setLayoutKept] = useState(kept.current != null)
  const { canvas, dock, closed } = arrange(widgets, layout)
  const uid = useId()
  const [menu, setMenu] = useState(false)
  const [focus, setFocus] = useState({ id: null, n: 0, dir: 0 })
  const [said, setSaid] = useSaying(store)
  const [tip, setTip] = useState(null)
  const addButton = useRef(null)
  const menuId = `kd-phone-menu${uid}`
  const save = next => {
    setLayout(next)
    setLayoutKept(writeLayout(kept.current, next))
  }
  const place = (next, id, before = null) => `${widgets.find(item => item.id === id).title} ${before && sameLayout(next, before) ? 'is already at' : 'moved to'} position ${next.order.indexOf(id) + 1} of ${next.order.length}`
  const focusAdd = () => {
    if (addButton.current) addButton.current.focus()
  }
  const showTip = event => {
    const words = tipFor(event.target, event.currentTarget)
    if (words) setTip(words)
  }
  return h('div', { className: 'kalshi-desk fdesk kd kd-phone-desk', onClick: showTip, onFocus: showTip },
    h('style', null, DESK_CSS),
    h('style', null, CANVAS_CSS),
    h(TopBar, { state, store }),
    h('div', { className: 'kd-bar' },
      h('span', { className: 'kd-bar-label' }, 'Canvas'),
      h('button', { ref: addButton, type: 'button', className: 'kd-ghost', 'aria-expanded': menu ? 'true' : 'false', 'aria-controls': menuId, onClick: () => setMenu(!menu) }, '+ Widget'),
      h('button', {
        type: 'button',
        className: 'kd-ghost',
        onClick: () => {
          const next = defaultLayout(widgets)
          const already = sameLayout(next, layout)
          if (!already) save(next)
          setMenu(false)
          setSaid(already ? 'Layout is already the default' : 'Layout reset to the default')
        },
      }, 'Reset layout'),
      h(SaidInBar, { said }),
      layoutKept ? null : h('span', { className: 'fdesk-fine kd-nokeep' }, 'This browser keeps no storage for the page, so the layout resets when it reloads.')),
    menu
      ? h('div', { id: menuId, className: 'kd-menu', role: 'group', 'aria-label': 'Closed widgets', onKeyDown: event => { if (event.key === 'Escape') { setMenu(false); focusAdd() } } },
        ...(closed.length
          ? closed.map(widget => h('button', {
            key: widget.id,
            type: 'button',
            className: 'kd-ghost',
            'aria-label': `Add ${widget.title}`,
            onClick: () => {
              const next = addWidget(layout, widget.id)
              save(next)
              setMenu(false)
              setSaid(`${widget.title} added at position ${next.order.indexOf(widget.id) + 1} of ${next.order.length}`)
              setFocus(current => ({ id: widget.id, n: current.n + 1, dir: -1 }))
            },
          }, `+ ${widget.title}`))
          : [h('p', { key: 'none', className: 'fdesk-fine' }, 'Every widget is on the canvas.')]))
      : null,
    tip
      ? h('div', { className: 'kd-tip' },
        h('p', { role: 'status' }, tip),
        h('button', { type: 'button', className: 'kd-ghost', onClick: () => setTip(null) }, 'Hide'))
      : null,
    h(SaidAloud, { said }),
    state.shot.read_error ? h('p', { className: 'kalshi-null fdesk-null kalshi-read-error kd-read-error' }, `The desk could not be read: ${state.shot.read_error}`) : null,
    h('div', { className: 'kd-stage kd-phone-stage' },
      ...dock.map(widget => h(PhoneFrame, { key: `dock-${widget.id}`, widget, state, store, uid, docked: true })),
      h('div', { className: 'kd-canvas' },
        ...canvas.map((widget, index) => h(PhoneFrame, {
          key: widget.id,
          widget,
          state,
          store,
          uid,
          first: index === 0,
          last: index === canvas.length - 1,
          focus: focus.id === widget.id ? focus : null,
          onMove: delta => {
            const next = nudgeWidget(layout, widget.id, delta)
            save(next)
            setFocus(current => ({ id: widget.id, n: current.n + 1, dir: delta }))
            setSaid(place(next, widget.id, layout))
          },
          onClose: () => {
            save(closeWidget(layout, widget.id))
            setSaid(`${widget.title} closed. + Widget brings it back.`)
            focusAdd()
          },
        })),
        canvas.length ? null : h('p', { className: 'fdesk-fine kd-empty' }, 'Every widget is closed. + Widget brings one back.'))),
  )
}
