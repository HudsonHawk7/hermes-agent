// Prints the exact POST /send body the pane builds for an i2v card with one Who face tapped, as JSON on
// stdout. tests/test_scene_builder_send_refs.py feeds that body to the Python /send so the message is
// proven against the same state/plugin code the pane runs, never a hand-written refs list
// (JocastaNu FAIL on PR 228 @ c84d779: the pane priced the card, then sent it without refs).
import { loadPlugin } from './load-bundle.mjs'

const CAST = { cast: [{ id: 'solara', name: 'Solara', face: '1.png' }], reason: null }
const OPTIONS = { groups: { place: ['kitchen'], outfit: [], action: [], camera: [], light: [] } }

const plugin = await loadPlugin({ optionsBody: OPTIONS, castBody: CAST })
plugin.actions.setScreen('parts')
plugin.actions.toggleWho('solara')
plugin.actions.pick('place', 'kitchen')
plugin.actions.setScreen('send')
await plugin.actions.quote()
await plugin.actions.generate()
const sendCall = plugin.calls.find(c => c.method === 'POST' && (c.path === '/send' || c.path.endsWith('/send')))
const quoteCall = plugin.calls.filter(c => c.method === 'POST' && (c.path === '/quote' || c.path.endsWith('/quote'))).pop()
if (!sendCall || !quoteCall) {
  console.error('the pane did not post both /quote and /send')
  process.exit(2)
}
process.stdout.write(JSON.stringify({ send: sendCall.body, quote: quoteCall.body }))
