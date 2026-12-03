function linesOf(edit) {
  return {
    always: (edit.always || []).filter(row => row && typeof row.text === 'string').map(row => ({
      text: row.text,
      source: row.source || null,
    })),
    avoid: (edit.avoid || []).filter(item => typeof item === 'string'),
    refuseWords: (edit.refuseWords || []).filter(item => typeof item === 'string'),
  }
}

export async function loadStyles(ctx, { patch, restPath, reasonOf }) {
  try {
    const body = await ctx.rest(restPath('/styles'))
    if (!body || !Array.isArray(body.styles)) {
      patch({ stylesError: (body && body.error) || 'styles came back without a list', styles: [] })
      return
    }
    patch({
      styles: body.styles,
      stylesError: body.error || null,
      activeStyle: body.activeStyle ?? null,
      styleOff: body.off || null,
    })
  } catch (err) {
    patch({ stylesError: reasonOf(err), styles: [] })
  }
}

export function styleActions(ctx, { patch, restPath, reasonOf, getUi, submitToComposer }) {
  function edit() {
    return linesOf((getUi() || {}).styleEdit || {})
  }

  async function openDetail(id, screen) {
    if (!id) {
      patch({ styleSaveError: 'Pick a saved style first', screen: 'quick' })
      return
    }
    try {
      const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(id)))
      const current = (body && body.current) || {}
      patch({
        screen,
        styleId: id,
        styleDetail: body,
        styleEdit: linesOf(current),
        styleSaveError: null,
        styleCustom: null,
        newStyleNote: null,
      })
    } catch (err) {
      patch({ styleSaveError: reasonOf(err), screen: 'quick' })
    }
  }

  async function writeActive(id) {
    try {
      const body = await ctx.rest(restPath('/active-style'), { method: 'POST', body: { id } })
      patch({
        activeStyle: body && 'activeStyle' in body ? body.activeStyle : id,
        styleOff: (body && body.off) || null,
        stylesError: null,
        newStyleNote: null,
      })
      await loadStyles(ctx, { patch, restPath, reasonOf })
    } catch (err) {
      patch({ stylesError: reasonOf(err) })
    }
  }

  return {
    loadStyles: () => loadStyles(ctx, { patch, restPath, reasonOf }),
    openRules: id => openDetail(id, 'rules'),
    openHistory: id => openDetail(id, 'history'),
    activateStyle: id => writeActive(id),
    turnStyleOff: () => writeActive(null),
    backToStyles() {
      patch({ screen: 'quick', styleCustom: null, styleSaveError: null })
    },
    newStyleTile() {
      patch({
        screen: 'draft',
        styleId: null,
        newStyleNote: null,
        styleSaveError: null,
        styleDraft: { notes: '', name: '', takes: [], diff: [], feedback: [] },
      })
    },
    async openDraft(tile) {
      const id = tile && tile.id
      const name = (tile && tile.name) || 'That draft'
      if (!id) {
        patch({ styleSaveError: 'That draft has no id', screen: 'quick' })
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(id)))
        const draft = (body && body.draft) || {}
        patch({
          screen: 'draft',
          styleId: id,
          newStyleNote: null,
          styleSaveError: null,
          styleDraft: {
            id,
            name: draft.name || name,
            revision: draft.revision || tile.revision || null,
            notes: '',
            diff: [],
            takes: draft.takes || [],
            feedback: draft.feedback || [],
            look: draft.look || tile.look || null,
          },
        })
      } catch (err) {
        patch({ styleSaveError: reasonOf(err), screen: 'quick' })
      }
    },
    typeDraftName(text) {
      const draft = (getUi() || {}).styleDraft || {}
      patch({ styleDraft: { ...draft, name: text, error: null } })
    },
    typeDraftNotes(text) {
      const draft = (getUi() || {}).styleDraft || {}
      patch({ styleDraft: { ...draft, notes: text, error: null } })
    },
    async makeDraft() {
      const ui = getUi() || {}
      const draft = ui.styleDraft || {}
      const notes = typeof draft.notes === 'string' ? draft.notes.trim() : ''
      if (!notes) {
        patch({ styleDraft: { ...draft, error: 'Type the notes first' } })
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/drafts'), {
          method: 'POST',
          body: { notes, name: draft.name || undefined, id: draft.id || undefined },
        })
        const diff = Array.isArray(body && body.diff) ? body.diff : []
        const next = {
          ...draft,
          id: body.id,
          name: body.name || draft.name,
          revision: body.revision,
          diff,
          look: body.look,
          error: null,
          savedVersion: null,
        }
        patch({ styleDraft: next, styleId: body.id })
        const message = [next.name || next.id, ...diff, 'Saved style unchanged until Save.'].filter(Boolean).join('\n')
        const delivered = typeof submitToComposer === 'function' ? await submitToComposer(message) : false
        if (!delivered) {
          patch({ styleDraft: { ...next, chatError: 'the diff is on the pane; her chat has no open composer' } })
        }
        await loadStyles(ctx, { patch, restPath, reasonOf })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    async quoteTake(kind, again) {
      const draft = (getUi() || {}).styleDraft || {}
      if (!draft.id || !draft.revision) {
        patch({ styleDraft: { ...draft, error: 'Make the draft first' } })
        return
      }
      const takes = draft.takes || []
      if (kind === 'clip' && !takes.some(row => row.kind === 'still')) {
        patch({ styleDraft: { ...draft, error: 'Quote the still first' } })
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(draft.id) + '/takes'), {
          method: 'POST',
          body: { kind, again: Boolean(again), revision: draft.revision },
        })
        patch({
          styleDraft: {
            ...draft,
            sparkLine: body.sparkLine,
            capOff: body.cap && body.cap.off,
            takes: takes.concat([{ take: body.take, kind: body.kind, sparkLine: body.sparkLine, again: Boolean(body.again) }]),
            error: null,
            styleUnchanged: body.again === true ? true : draft.styleUnchanged,
          },
        })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    againTake() {
      const draft = (getUi() || {}).styleDraft || {}
      const last = (draft.takes || [])[draft.takes.length - 1]
      if (!last) {
        patch({ styleDraft: { ...draft, error: 'Quote the still first' } })
        return
      }
      return this.quoteTake(last.kind, true)
    },
    async postFeedback(clips, extra) {
      const draft = (getUi() || {}).styleDraft || {}
      const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(draft.id) + '/feedback'), {
        method: 'POST',
        body: { revision: draft.revision, clips },
      })
      patch({
        styleDraft: {
          ...draft,
          ...extra,
          feedback: body.feedback || clips,
          styleUnchanged: body.styleUnchanged === true,
          error: null,
        },
      })
    },
    async thumb(clip, which) {
      const draft = (getUi() || {}).styleDraft || {}
      if (!draft.id || !draft.revision) {
        patch({ styleDraft: { ...draft, error: 'Make the draft first' } })
        return
      }
      const clips = (draft.feedback || []).filter(row => row.clip !== clip)
      clips.push({ clip, thumb: which, chips: [] })
      try {
        await this.postFeedback(clips, { thumbClip: which === 'down' ? clip : null })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    async addAvoid(text) {
      const draft = (getUi() || {}).styleDraft || {}
      const clip = draft.thumbClip
      if (!clip) {
        return
      }
      const clips = (draft.feedback || []).map(row => ({ ...row, chips: [...(row.chips || [])] }))
      const row = clips.find(item => item.clip === clip)
      if (!row) {
        clips.push({ clip, thumb: 'down', chips: [text] })
      } else if (!row.chips.includes(text)) {
        row.chips.push(text)
      }
      try {
        await this.postFeedback(clips, { thumbClip: clip })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    async sendMyNotes() {
      const draft = (getUi() || {}).styleDraft || {}
      const notes = typeof draft.notes === 'string' ? draft.notes.trim() : ''
      if (!notes) {
        patch({ styleDraft: { ...draft, error: 'Type the notes first' } })
        return
      }
      const delivered = typeof submitToComposer === 'function' ? await submitToComposer(notes) : false
      if (!delivered) {
        patch({ styleDraft: { ...draft, chatError: 'her chat has no open composer' } })
        return
      }
      patch({ styleDraft: { ...draft, chatError: null, sentNotes: true, error: null } })
    },
    async saveDraft() {
      const ui = getUi() || {}
      const draft = ui.styleDraft || {}
      if (!draft.id || !draft.revision) {
        patch({ styleDraft: { ...draft, error: 'Make the draft first' } })
        return
      }
      if (draft.savedVersion) {
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(draft.id) + '/save'), {
          method: 'POST',
          body: { savedBy: ui.girl || 'gm', fromRevision: draft.revision },
        })
        const saved = { ...draft, savedVersion: body.version, error: null }
        patch({ styleDraft: saved })
        const line = 'Saved as v' + body.version + '. Not on until you tap the tile.'
        const delivered = typeof submitToComposer === 'function' ? await submitToComposer(line) : false
        if (!delivered) {
          patch({ styleDraft: { ...saved, chatError: 'Saved on the pane; her chat has no open composer' } })
        }
        await loadStyles(ctx, { patch, restPath, reasonOf })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    removeRule(kind, index) {
      const next = edit()
      const list = next[kind]
      if (!Array.isArray(list) || index < 0 || index >= list.length) {
        return
      }
      next[kind] = list.filter((_, i) => i !== index)
      patch({ styleEdit: next, styleSaveError: null })
    },
    addChip(text) {
      const next = edit()
      if (next.always.some(row => row.text === text)) {
        return
      }
      next.always = next.always.concat([{ text, source: 'action' }])
      patch({ styleEdit: next, styleSaveError: null })
    },
    openStyleCustom(target) {
      const known = target === 'avoid' || target === 'refuseWords' ? target : 'always'
      const cur = (getUi() || {}).styleCustom
      patch({ styleCustom: { target: known, text: cur && cur.target === known ? cur.text : '', error: null } })
    },
    typeStyleCustom(text) {
      const cur = (getUi() || {}).styleCustom || { target: 'always' }
      patch({ styleCustom: { target: cur.target, text, error: null } })
    },
    addCustomRule() {
      const cur = (getUi() || {}).styleCustom
      const text = cur && typeof cur.text === 'string' ? cur.text.trim() : ''
      if (!text) {
        patch({ styleCustom: { ...(cur || { target: 'always' }), error: 'Type a line first' } })
        return
      }
      const next = edit()
      const target = cur.target === 'avoid' || cur.target === 'refuseWords' ? cur.target : 'always'
      if (target === 'always') {
        next.always = next.always.concat([{ text, source: 'custom' }])
      } else {
        next[target] = next[target].concat([text])
      }
      patch({ styleEdit: next, styleCustom: null, styleSaveError: null })
    },
    async saveStyleVersion() {
      const ui = getUi() || {}
      if (!ui.styleId) {
        patch({ styleSaveError: 'Pick a saved style first' })
        return
      }
      const next = edit()
      try {
        await ctx.rest(restPath('/styles/' + encodeURIComponent(ui.styleId) + '/versions'), {
          method: 'POST',
          body: { savedBy: ui.girl || 'gm', always: next.always, avoid: next.avoid, refuseWords: next.refuseWords },
        })
        await openDetail(ui.styleId, 'rules')
      } catch (err) {
        patch({ styleSaveError: reasonOf(err) })
      }
    },
    async goBackVersion(version) {
      const ui = getUi() || {}
      if (!ui.styleId) {
        patch({ styleSaveError: 'Pick a saved style first' })
        return
      }
      try {
        await ctx.rest(restPath('/styles/' + encodeURIComponent(ui.styleId) + '/versions'), {
          method: 'POST',
          body: { savedBy: ui.girl || 'gm', fromVersion: version },
        })
        await openDetail(ui.styleId, 'history')
      } catch (err) {
        patch({ styleSaveError: reasonOf(err) })
      }
    },
  }
}
