// Noise-only voice transcripts: a line that is only filler, a non-speech caption,
// or nothing at all is never submitted as a chat turn.
//
// One word list, two readers: tools/voice_mode_transcript.py carries the same
// rule (is_noise_only_transcript / noise_only_reason), and the fixtures in
// voice-noise-only.test.ts and tests/tools/test_voice_noise_only.py pin both
// to the same answers. Change them together.
//
// Deliberately narrow. Real short answers ("yes", "no", "okay", "stop",
// "Solara?") and normal sentences that merely START with a filler word
// ("Um, can you check the build log?") are real turns and always submit.

export type NoiseOnlyReason = 'empty' | 'filler' | 'non-speech' | 'too-short'

/** Whisper-style non-speech captions, matched whole after lowercasing and
 *  stripping surrounding brackets, asterisks and punctuation. The server's
 *  list (tools/voice_mode_transcript.py) is the source; these are the fallback
 *  used before the server config arrives. */
let NON_SPEECH = new Set([
  'music',
  'blank audio',
  'blank_audio',
  'silence',
  'coughing',
  'cough',
  'sigh',
  'sighs',
  'laughter',
  'laughs',
  'laughing',
  'background noise',
  'noise',
  'applause',
  'inaudible',
  'clicking',
  'typing',
  'breathing'
])

/** Filler tokens a mic picks up as sound, not speech. */
let FILLER = new Set(['um', 'umm', 'uh', 'uhh', 'uhhh', 'uhm', 'hm', 'hmm', 'hmmm', 'mhm', 'mm', 'mmm', 'ah', 'ahh', 'oh', 'ooh', 'eh', 'er', 'erm'])

/** A lone letter or a bare cough sound. "I" is the one single letter the card
 *  reported; a real one-word answer is never this short. */
let LONE_TOKEN = new Set(['i', 'a', 'o', 'ha', 'cough', 'coughs'])

/** The server's noise-only word lists, as shipped in the direct-STT payload
 *  (tools/voice_client_config.noise_only_filter). Replaces the fallback sets so
 *  the desktop and the server read one list. Missing or malformed fields keep
 *  the fallback for that set. */
export interface NoiseOnlyLists {
  non_speech?: string[]
  filler?: string[]
  lone_tokens?: string[]
}

export function configureNoiseOnly(lists: NoiseOnlyLists | null | undefined): void {
  if (!lists) {
    return
  }

  const pick = (words: string[] | undefined, fallback: Set<string>) =>
    Array.isArray(words) && words.every(w => typeof w === 'string') && words.length > 0 ? new Set(words) : fallback

  NON_SPEECH = pick(lists.non_speech, NON_SPEECH)
  FILLER = pick(lists.filler, FILLER)
  LONE_TOKEN = pick(lists.lone_tokens, LONE_TOKEN)
}

/** The fallback lists, exported so a test can pin them to the server's. */
export function noiseOnlyFallbackLists(): Required<NoiseOnlyLists> {
  return {
    non_speech: [...NON_SPEECH],
    filler: [...FILLER],
    lone_tokens: [...LONE_TOKEN]
  }
}

function normalize(text: string): string {
  return text
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[[\](){}*_]/g, ' ')
    .replace(/[^\p{L}\p{N}\s'\u2019]/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

/** Why a transcript is noise, or null when it is a real turn. */
export function noiseOnlyReason(transcript: string): NoiseOnlyReason | null {
  const raw = transcript.trim()

  if (!raw) {
    return 'empty'
  }

  const cleaned = normalize(raw)

  if (!cleaned) {
    return 'non-speech'
  }

  if (NON_SPEECH.has(cleaned)) {
    return 'non-speech'
  }

  const tokens = cleaned.split(' ')

  if (tokens.length === 1 && LONE_TOKEN.has(tokens[0])) {
    return 'too-short'
  }

  // Every word is filler: "UHHH uHH uHH", "uhhh um hmm", "Um", "Oh".
  // A line with one real word in it ("Oh no") falls through and submits.
  if (tokens.every(token => FILLER.has(token) || /^u+h+$/.test(token) || /^u+m+$/.test(token))) {
    return 'filler'
  }

  // Repeated bare cough or sigh words: "Cough, cough, cough, cough."
  if (tokens.length > 1 && tokens.every(token => token === 'cough' || token === 'coughs' || token === 'sigh')) {
    return 'non-speech'
  }

  return null
}

/** True when the transcript must NOT be submitted as a turn. */
export function isNoiseOnlyTranscript(transcript: string): boolean {
  return noiseOnlyReason(transcript) !== null
}
