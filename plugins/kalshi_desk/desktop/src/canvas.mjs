// The canvas: a 12-column grid of widgets (one column under about 720 px of pane), each with a header to drag,
// expand or close it, and docked widgets in a right column (first, under 720 px). "+ Widget" brings a closed one
// back and "Reset layout" restores the default. Drag by the grip or move it with the arrow keys; every move, close,
// add and reset is said in a polite live region. The same Desk draws in the right-dock pane and on the /kalshi page,
// both on the one store, so every id is made unique per mount.
import { useEffect, useId, useRef, useState } from 'react'
import { h } from './jsx.mjs'
import { DESK_CSS } from './desk-theme.mjs'
import { CANVAS_CSS } from './canvas-css.mjs'
import { addWidget, arrange, closeWidget, defaultLayout, moveWidget, nudgeWidget, toggleExpand } from './layout.mjs'
import { widgetList } from './registry.mjs'
import { TopBar } from './topbar.mjs'
import { useDesk } from './ui.mjs'

const KEY_MOVES = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }

function WidgetFrame({ widget, state, store, uid, docked, expanded, dragId, focusToken, onDragId, onDrop, onNudge, onClose, onExpand }) {
  const [over, setOver] = useState(false)
  const grip = useRef(null)
  // a keyboard move re-orders the DOM and an added widget mounts below the fold: the grip takes focus and comes into view
  useEffect(() => {
    if (focusToken == null || !grip.current) return
    grip.current.focus()
    if (typeof grip.current.scrollIntoView === 'function') grip.current.scrollIntoView({ block: 'nearest' })
  }, [focusToken])
  const Body = widget.render
  const canDrop = !docked && dragId && dragId !== widget.id
  const titleId = `kd-title-${widget.id}${uid}`
  const note = widget.note ? widget.note(state) : null
  return h('article', {
    className: `kd-w${expanded ? ' expanded' : ''}${docked ? ' docked' : ''}${over ? ' drop' : ''}${dragId === widget.id ? ' dragging' : ''}`,
    'data-widget': widget.id,
    'aria-labelledby': titleId,
    style: { '--kd-span': String(widget.span) },
    onDragOver: event => {
      if (!canDrop) return
      event.preventDefault()
      if (!over) setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: event => {
      setOver(false)
      if (!canDrop) return
      event.preventDefault()
      onDrop(dragId, widget.id)
    },
  },
  h('header', { className: 'kd-w-head' },
    docked
      ? null
      : h('button', {
        ref: grip,
        type: 'button',
        className: 'kd-grip',
        draggable: true,
        'aria-label': `Move ${widget.title}. Drag it, or use the arrow keys.`,
        onDragStart: event => {
          onDragId(widget.id)
          if (event.dataTransfer) {
            event.dataTransfer.effectAllowed = 'move'
            event.dataTransfer.setData('text/plain', widget.id)
          }
        },
        onDragEnd: () => onDragId(null),
        onKeyDown: event => {
          const delta = KEY_MOVES[event.key]
          if (!delta) return
          event.preventDefault()
          onNudge(delta)
        },
      }, '⠿'),
    h('h2', { id: titleId }, widget.title),
    note ? h('span', { className: 'kd-w-note' }, note) : null,
    docked ? null : h('button', { type: 'button', className: 'kd-wbtn kd-expand', 'aria-pressed': expanded ? 'true' : 'false', 'aria-label': `Expand ${widget.title}`, onClick: onExpand }, expanded ? '⤡' : '⤢'),
    docked ? null : h('button', { type: 'button', className: 'kd-wbtn', 'aria-label': `Close ${widget.title} widget`, onClick: onClose }, '✕')),
  h('div', { className: 'kd-w-body' }, h(Body, { state, store })))
}

export function Desk({ state, store, where = 'pane', onOpenPage = null }) {
  const widgets = widgetList()
  const layout = state.layout
  const { canvas, dock, closed } = arrange(widgets, layout)
  const uid = useId()
  const [menu, setMenu] = useState(false)
  const [dragId, setDragId] = useState(null)
  const [focus, setFocus] = useState({ id: null, n: 0 })
  const [said, setSaid] = useState('')
  const addButton = useRef(null)
  const menuId = `kd-widget-menu${uid}`
  const save = next => store.setLayout(next)
  const place = (next, id) => `${widgets.find(item => item.id === id).title} moved to position ${next.order.indexOf(id) + 1} of ${next.order.length}`
  const focusAdd = () => {
    if (addButton.current) addButton.current.focus()
  }
  return h('div', { className: `kalshi-desk fdesk kd kd-${where}` },
    h('style', null, DESK_CSS),
    h('style', null, CANVAS_CSS),
    h(TopBar, { state, store, onOpenPage }),
    h('div', { className: 'kd-bar' },
      h('span', { className: 'kd-bar-label' }, 'Canvas'),
      h('button', { ref: addButton, type: 'button', className: 'kd-ghost', 'aria-expanded': menu ? 'true' : 'false', 'aria-controls': menuId, onClick: () => setMenu(!menu) }, '+ Widget'),
      h('button', {
        type: 'button',
        className: 'kd-ghost',
        onClick: () => {
          save(defaultLayout(widgets))
          setMenu(false)
          setSaid('Layout reset to the default')
        },
      }, 'Reset layout'),
      state.layoutKept ? null : h('span', { className: 'fdesk-fine kd-nokeep' }, 'This Hermes gives the pane no storage, so the layout resets when the pane reloads.')),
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
              setFocus(current => ({ id: widget.id, n: current.n + 1 }))
            },
          }, `+ ${widget.title}`))
          : [h('p', { key: 'none', className: 'fdesk-fine' }, 'Every widget is on the canvas.')]))
      : null,
    h('p', { className: 'kd-sr', role: 'status', 'aria-live': 'polite' }, said),
    // a snapshot that could not be read is said above every widget; the last good snapshot, if any, stays underneath
    state.shot.read_error ? h('p', { className: 'kalshi-null fdesk-null kalshi-read-error kd-read-error' }, `The desk could not be read: ${state.shot.read_error}`) : null,
    h('div', { className: `kd-stage${dock.length ? ' with-dock' : ''}` },
      h('div', { className: 'kd-canvas' },
        ...canvas.map(widget => h(WidgetFrame, {
          key: widget.id,
          widget,
          state,
          store,
          uid,
          expanded: layout.expanded === widget.id,
          dragId,
          focusToken: focus.id === widget.id ? focus.n : null,
          onDragId: setDragId,
          onDrop: (from, to) => {
            const next = moveWidget(layout, from, to)
            save(next)
            setDragId(null)
            setSaid(place(next, from))
          },
          onNudge: delta => {
            const next = nudgeWidget(layout, widget.id, delta)
            save(next)
            setFocus(current => ({ id: widget.id, n: current.n + 1 }))
            setSaid(place(next, widget.id))
          },
          onClose: () => {
            save(closeWidget(layout, widget.id))
            setSaid(`${widget.title} closed. + Widget brings it back.`)
            focusAdd()
          },
          onExpand: () => {
            save(toggleExpand(layout, widget.id))
            setSaid(layout.expanded === widget.id ? `${widget.title} back to its size` : `${widget.title} expanded`)
          },
        })),
        canvas.length ? null : h('p', { className: 'fdesk-fine kd-empty' }, 'Every widget is closed. + Widget brings one back.')),
      dock.length
        ? h('aside', { className: 'kd-dock', 'aria-label': 'Docked widgets' }, ...dock.map(widget => h(WidgetFrame, { key: widget.id, widget, state, store, uid, docked: true })))
        : null),
  )
}

// The right-dock pane. "Open full desk" goes to the /kalshi page when the host can navigate.
export function DeskPane({ store, onOpenPage = null }) {
  const state = useDesk(store)
  return h('div', { className: 'kalshi-pane', style: { height: '100%' } }, h(Desk, { state, store, where: 'pane', onOpenPage }))
}

// The /kalshi page: the same store as the pane. While it is mounted the desk counts as on screen (`onView` returns
// the call that says it left), so the timers run with the pane hidden.
export function DeskPage({ store, onView = null }) {
  const state = useDesk(store)
  useEffect(() => (onView ? onView() : undefined), [onView])
  return h('div', { className: 'kalshi-page', style: { height: '100%' } }, h(Desk, { state, store, where: 'page' }))
}
