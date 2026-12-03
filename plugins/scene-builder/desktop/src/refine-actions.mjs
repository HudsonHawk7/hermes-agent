const CLIP_SECONDS = 5

function requestBody(ui, kind, confirmed) {
  return {
    kind,
    resultId: ui.refineId,
    chips: ui.refineChips || {},
    typed: ui.refineTyped || '',
    seconds: CLIP_SECONDS,
    confirmed: Boolean(confirmed),
    engine: ui.refineEngine || undefined,
  }
}

export function refineActions(ctx, { patch, restPath, reasonOf, getUi }) {
  return {
    openRefine(id) {
      patch({
        screen: 'refine',
        refineId: id,
        refineChips: {},
        refineTyped: '',
        refineChipGroup: 'mood',
        refineQuote: null,
        refineDraft: null,
        refineReceipt: null,
        refineError: null,
        glow: true,
      })
    },
    closeRefine() {
      patch({ screen: 'results', refineId: null, refineQuote: null, refineError: null })
    },
    pickRefine(group, label) {
      if (group === 'doing' || !label) {
        return
      }
      const chips = { ...(getUi().refineChips || {}) }
      if (chips[group] === label) {
        delete chips[group]
      } else {
        chips[group] = label
      }
      patch({ refineChips: chips, refineQuote: null })
    },
    setRefineTyped(text) {
      patch({ refineTyped: text == null ? '' : String(text), refineQuote: null })
    },
    setRefineChipGroup(group) {
      if (group === 'doing') {
        return
      }
      patch({ refineChipGroup: group })
    },
    async addRefineChip() {
      const ui = getUi()
      const label = (ui.refineTyped || '').trim()
      const group = ui.refineChipGroup || 'mood'
      if (!label || group === 'doing') {
        patch({ refineError: 'Type a word, then add it as a chip.' })
        return
      }
      try {
        const res = await ctx.rest(restPath('/options'), { method: 'POST', body: { group, label } })
        const list = res && Array.isArray(res.options) ? res.options : [...((ui.options && ui.options[group]) || []), label]
        patch({
          options: { ...(ui.options || {}), [group]: list },
          refineChips: { ...(ui.refineChips || {}), [group]: label },
          refineTyped: '',
          refineError: null,
        })
      } catch (error) {
        patch({ refineError: reasonOf(error) })
      }
    },
    async refine(kind) {
      const ui = getUi()
      const priced = ui.refineQuote && ui.refineQuote.spark && ui.refineQuote.spark.total != null && !ui.refineQuote.spark.reason
      if (kind === 'clip' && !priced) {
        try {
          const res = await ctx.rest(restPath('/refine'), { method: 'POST', body: requestBody(ui, 'clip', false) })
          patch({ refineQuote: res && res.quote ? res.quote : null, refineReceipt: null, refineError: res && res.quote ? null : 'No price came back.' })
        } catch (error) {
          patch({ refineError: reasonOf(error), refineQuote: null })
        }
        return
      }
      try {
        const res = await ctx.rest(restPath('/refine'), { method: 'POST', body: requestBody(ui, kind, kind === 'clip') })
        patch({
          refineReceipt: res && res.receipt ? res.receipt : null,
          refineQuote: res && res.quote ? res.quote : ui.refineQuote,
          refineError: res && res.wrote ? null : (res && res.quote && res.quote.spark && res.quote.spark.reason) || 'Nothing was written.',
        })
      } catch (error) {
        patch({ refineError: reasonOf(error) })
      }
    },
    confirmClip() {
      return this.refine('clip')
    },
    async alwaysDo() {
      const ui = getUi()
      const line = (ui.refineTyped || '').trim() || Object.values(ui.refineChips || {}).find(Boolean)
      if (!line) {
        patch({ refineError: 'Type the line to always do.' })
        return
      }
      try {
        const res = await ctx.rest(restPath('/refine/always'), { method: 'POST', body: { line, resultId: ui.refineId } })
        patch({ refineDraft: res, refineError: res && res.saved === false ? null : 'The draft was not marked unsaved.' })
      } catch (error) {
        patch({ refineError: reasonOf(error) })
      }
    },
  }
}
