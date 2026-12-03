import { describe, expect, it } from 'vitest'

import { isNoiseOnlyTranscript, noiseOnlyReason } from './voice-noise-only'

// Shared fixture table. tools/voice_mode_transcript.py and
// tests/tools/test_voice_noise_only.py carry the SAME two lists, so the
// Python rule and this TS rule give one answer per line.
const NOISE_LINES = [
  'UHHH uHH uHH ...', // today's card line, verbatim
  'Cough, cough, cough, cough.', // today's card line, verbatim
  'I', // today's card line, verbatim
  'Oh', // today's card line, verbatim
  'Um', // today's card line, verbatim
  '[Music]', // whisper non-speech caption
  '(coughing)', // whisper non-speech caption
  'uhhh um hmm', // filler run
  'mhm',
  '*sigh*',
  'BLANK_AUDIO',
  'background noise'
]

const REAL_TURNS = [
  'yes',
  'no',
  'okay',
  'stop',
  'Solara?',
  'Oh no, the kettle is on', // starts with a filler word but is a real sentence
  'Um, can you check the build log?',
  'I want the tests rerun'
]

describe('isNoiseOnlyTranscript', () => {
  it('drops every noise-only line (RED at base: module missing)', () => {
    for (const line of NOISE_LINES) {
      expect(isNoiseOnlyTranscript(line), `should drop ${JSON.stringify(line)}`).toBe(true)
    }
  })

  it('lets real short answers and normal sentences through', () => {
    for (const line of REAL_TURNS) {
      expect(isNoiseOnlyTranscript(line), `should submit ${JSON.stringify(line)}`).toBe(false)
    }
  })

  it('treats an empty transcript as noise', () => {
    expect(isNoiseOnlyTranscript('')).toBe(true)
    expect(isNoiseOnlyTranscript('   ')).toBe(true)
  })

  it('gives a reason for every drop, for the log line', () => {
    expect(noiseOnlyReason('Um')).toBe('filler')
    expect(noiseOnlyReason('[Music]')).toBe('non-speech')
    expect(noiseOnlyReason('yes')).toBeNull()
  })
})
