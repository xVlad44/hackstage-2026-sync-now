// Mock API: believable canned answers and timings so the whole flow can be clicked through before the API is up.
// Test songs only ("Demo 1", "Demo 2") and fictional brands. Never a real artist or company.

import type {
  CutSpec,
  CustomerKind,
  MatchAndRenderRequest,
  RenderResult,
  Sale,
  SaleRequest,
  SaleUse,
} from './api'

interface UploadInit extends RequestInit {
  onProgress?: (p: { loaded: number; total: number }) => void
}

const MOCK_SONGS = [
  {
    song_id: 'demo-01',
    title: 'Demo 1',
    artist: 'Test',
    tempo_bpm: 100,
    rights: 'clear',
    tier: 'hit',
    rules: { refused_categories: ['betting', 'alcohol'], artist_share: 0.2 },
    rule_text: { betting: 'artistul nu acceptă pariuri', alcohol: 'artistul nu acceptă reclame la alcool' } as Record<string, string>,
  },
  {
    song_id: 'demo-02',
    title: 'Demo 2',
    artist: 'Test',
    tempo_bpm: 124,
    rights: 'clear',
    tier: 'new_release',
    rules: { refused_categories: ['betting'], artist_share: 0.25 },
    rule_text: { betting: 'artistul nu acceptă pariuri' } as Record<string, string>,
  },
]

const PRELOADED = [
  { clip_id: 'pre-cana', title: 'Cană pe masă, o singură tură', duration: 10.0, clip_path: 'clips/preloaded/pre-cana.mp4' },
  { clip_id: 'pre-sticla', title: 'Sticlă pe raft, trei cadre', duration: 9.2, clip_path: 'clips/preloaded/pre-sticla.mp4' },
  { clip_id: 'pre-pantof', title: 'Pantof sport, prim-plan', duration: 10.4, clip_path: 'clips/preloaded/pre-pantof.mp4' },
]

const OPTIONS = {
  customer_kinds: [
    { value: 'local_brand', label: 'Brand local' },
    { value: 'festival_sponsor', label: 'Sponsor de festival' },
    { value: 'creator_brand_deal', label: 'Creator cu un brand' },
    { value: 'agency', label: 'Agenție' },
  ],
  categories: [
    { value: 'coffee', label: 'Cafea' },
    { value: 'food', label: 'Mâncare și restaurante' },
    { value: 'soft_drinks', label: 'Băuturi răcoritoare' },
    { value: 'energy_drinks', label: 'Băuturi energizante' },
    { value: 'fashion', label: 'Modă' },
    { value: 'beauty', label: 'Cosmetice' },
    { value: 'tech', label: 'Tehnologie' },
    { value: 'alcohol', label: 'Alcool' },
    { value: 'betting', label: 'Pariuri și jocuri de noroc' },
    { value: 'other', label: 'Alt domeniu' },
  ],
  platforms: [
    { value: 'tiktok', label: 'TikTok' },
    { value: 'instagram', label: 'Instagram' },
    { value: 'youtube_shorts', label: 'YouTube Shorts' },
  ],
  territories: [
    { value: 'RO', label: 'România' },
    { value: 'CEE', label: 'Europa Centrală și de Est' },
    { value: 'worldwide', label: 'Global' },
  ],
  months: [1, 3, 6, 12],
  defaults: { platforms: ['tiktok', 'instagram'], paid: false, territory: 'RO', videos: 1, months: 12 },
}

/** The industry the mock "detects": from the words first, else from the pre-loaded clip, else an unsure guess for a
 *  filmed clip (so the results screen has to ask). Shapes as in CONTRACTS.md section 4. */
const DETECT_WORDS: { words: RegExp; id: string; label: string }[] = [
  { words: /cafe|espresso/i, id: 'coffee', label: 'Cafea' },
  { words: /suc|doz[ăa]|răcoritoare|racoritoare|limonad/i, id: 'soft_drinks', label: 'Băuturi răcoritoare' },
  { words: /pariu|cote|derby/i, id: 'betting', label: 'Pariuri și jocuri de noroc' },
  { words: /pantof|haine|rochi|mod[ăa]/i, id: 'fashion', label: 'Modă' },
]

const DETECT_CLIP: Record<string, { id: string; label: string; why: string }> = {
  'pre-cana': { id: 'coffee', label: 'Cafea', why: 'o cană albă pe o masă de lemn' },
  'pre-sticla': { id: 'soft_drinks', label: 'Băuturi răcoritoare', why: 'o sticlă de suc pe un raft' },
  'pre-pantof': { id: 'fashion', label: 'Modă', why: 'un pantof sport filmat de aproape' },
}

function mockDetect(brief: string, preloaded: string | null | undefined, sent: string | null | undefined) {
  const fromWords = brief ? DETECT_WORDS.find((d) => d.words.test(brief)) : undefined
  const fromClip = preloaded ? DETECT_CLIP[preloaded] : undefined
  const detected = fromWords
    ? { id: fromWords.id, label: fromWords.label, source: 'words', confidence: 0.7, why: `brief-ul spune „${brief.slice(0, 40)}”` }
    : fromClip
      ? { id: fromClip.id, label: fromClip.label, source: 'model', confidence: 0.82, why: fromClip.why }
      : !preloaded
        ? { id: 'soft_drinks', label: 'Băuturi răcoritoare', source: 'model', confidence: 0.45, why: 'un obiect pe masă, greu de recunoscut' }
        : { id: null, label: null, source: null, confidence: null, why: null }
  // docs/api-notes/match-category.md: category_used is never null ("other" as the last resort); suggestions only
  // when the customer is asked, the detected industry first.
  const needed = !sent && (detected.id === null || (detected.confidence ?? 0) < 0.6)
  const others = [
    { id: 'soft_drinks', label: 'Băuturi răcoritoare' },
    { id: 'energy_drinks', label: 'Băuturi energizante' },
    { id: 'food', label: 'Mâncare și restaurante' },
  ]
  const first = detected.id && detected.label ? [{ id: detected.id, label: detected.label }] : []
  return {
    detected_category: detected,
    category_used: sent || detected.id || 'other',
    category_conflict: null,
    category_confirm: {
      needed,
      reason: needed ? (detected.id === null ? 'no_signal' : 'low_confidence') : null,
      suggestions: needed ? [...first, ...others.filter((o) => o.id !== detected.id)].slice(0, 3) : [],
    },
    picked_by: 'model',
    picked_by_label: 'Ales de model',
    pinned: false,
  }
}

/** Timings in ms. Tests shrink them through `setMockSpeed`. */
let speed = 1
export function setMockSpeed(factor: number): void {
  speed = factor
}

function wait(ms: number, signal?: AbortSignal | null): Promise<void> {
  return new Promise((resolve, reject) => {
    const t = setTimeout(resolve, ms * speed)
    signal?.addEventListener(
      'abort',
      () => {
        clearTimeout(t)
        reject(new DOMException('Aborted', 'AbortError'))
      },
      { once: true },
    )
  })
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function makeCut(songId: string, tempo: number, length: number, start: number, reason: string): CutSpec {
  const beat = 60 / tempo
  const beats: number[] = []
  const downbeats: number[] = []
  for (let t = 0, i = 0; t < length - 0.01; t += beat, i++) {
    const r = Math.round(t * 1000) / 1000
    beats.push(r)
    if (i % 4 === 0) downbeats.push(r)
  }
  return {
    song_id: songId,
    start,
    end: Math.round((start + length) * 100) / 100,
    length,
    fade_in: 0.02,
    fade_out: 0.35,
    beats,
    downbeats,
    reason,
    audio_path: `cuts/${songId}_${start.toFixed(2)}_${(start + length).toFixed(2)}.wav`,
  }
}

interface MockJob {
  job_id: string
  created: number
  readyAfter: number
  fail: boolean
  length: number
  songId: string
}

interface MockExplain {
  explain_id: string
  created: number
  readyAfter: number
  fromClip: boolean
  songIds: string[]
}

const jobs = new Map<string, MockJob>()
const explains = new Map<string, MockExplain>()
let explainSeq = 0
let jobSeq = 0
let saleSeq = 0
let clipSeq = 0
const sales: Sale[] = []

function jobResult(j: MockJob): RenderResult {
  const age = Date.now() - j.created
  if (age < 400 * speed) return { job_id: j.job_id, status: 'queued', error: null }
  if (age < j.readyAfter * speed) return { job_id: j.job_id, status: 'running', error: null }
  if (j.fail) {
    return {
      job_id: j.job_id,
      status: 'failed',
      error: 'ffmpeg nu a putut citi clipul (cod de ieșire 1)',
      elapsed_s: j.readyAfter / 1000,
    }
  }
  const n = j.songId === 'demo-01' ? 1 : 2
  return {
    job_id: j.job_id,
    status: 'done',
    video_path: `renders/${j.job_id}.mp4`,
    video_url: `/mock/demo-${n}.mp4`,
    duration: j.length,
    shots: [
      { src_start: 0, src_end: 2.1, dst_start: 0, dst_end: 2.4 },
      { src_start: 2.1, src_end: 4.6, dst_start: 2.4, dst_end: 4.8 },
    ],
    elapsed_s: j.readyAfter / 1000,
    error: null,
  }
}

function quoteFor(kind: CustomerKind, use: SaleUse): { amount: number; split: Sale['split'] } {
  const base = kind === 'agency' ? 220 : kind === 'festival_sponsor' ? 180 : 90
  const platforms = Math.max(1, use.platforms.length)
  const paid = use.paid ? 1.8 : 1
  const territory = use.territory === 'worldwide' ? 2.5 : use.territory === 'CEE' ? 1.6 : 1
  const months = Math.max(1, use.months) / 12
  const videos = Math.max(1, use.videos)
  const amount = base * (1 + 0.35 * (platforms - 1)) * paid * territory * (0.5 + 0.5 * months) * (1 + 0.6 * (videos - 1))
  return { amount: Math.round(amount / 5) * 5, split: { master: 0.5, composition: 0.3, artist: 0.2 } }
}

export async function mockFetch(input: string, init?: RequestInit): Promise<Response> {
  const method = (init?.method ?? 'GET').toUpperCase()
  const url = new URL(input, 'http://mock.local')
  const path = url.pathname
  const signal = init?.signal
  const body = (): Record<string, unknown> => {
    if (typeof init?.body !== 'string') return {}
    try {
      return JSON.parse(init.body) as Record<string, unknown>
    } catch {
      return {}
    }
  }

  if (method === 'POST' && path === '/api/clips') {
    const up = init as UploadInit
    const size = Number((init?.headers as Record<string, string> | undefined)?.['X-Upload-Size'] ?? 8_000_000) || 8_000_000
    const steps = 12
    for (let i = 1; i <= steps; i++) {
      await wait(110, signal)
      up.onProgress?.({ loaded: Math.round((size * i) / steps), total: size })
    }
    clipSeq++
    const id = `c_${String(clipSeq).padStart(3, '0')}`
    return json({ clip_id: id, clip_path: `clips/${id}.mp4` })
  }

  if (method === 'GET' && path === '/api/preloaded-clips') {
    await wait(250, signal)
    return json({ clips: PRELOADED })
  }

  if (method === 'GET' && path === '/api/options') {
    await wait(150, signal)
    return json(OPTIONS)
  }

  if (method === 'GET' && path === '/api/catalogue') {
    await wait(150, signal)
    return json({
      songs: MOCK_SONGS.map(({ rule_text: _r, ...s }) => s),
    })
  }

  if (method === 'POST' && (path === '/api/match-and-render' || path === '/api/match')) {
    const req = body() as unknown as MatchAndRenderRequest & { clip_path?: string | null }
    await wait(1800, signal)
    const pre = PRELOADED.find((p) => p.clip_id === req.preloaded)
    const clipLength = pre?.duration ?? 10.0
    const brief = (req.brief ?? '').trim()
    const words = brief ? `brief-ul vorbește despre „${brief.split(/\s+/).slice(0, 3).join(' ')}”` : 'clipul are mișcare lentă și lumină caldă'
    const candidates = MOCK_SONGS.map((s, i) => {
      const length = Math.round((Math.floor((clipLength * s.tempo_bpm) / 60 / 4) * 4 * 60) / s.tempo_bpm * 100) / 100
      const start = i === 0 ? 48.5 : 32.26
      const cut = makeCut(
        s.song_id,
        s.tempo_bpm,
        length,
        start,
        i === 0 ? 'refren; începe pe un timp tare; se termină la capăt de frază' : 'strofă; începe pe un timp tare; 4 măsuri',
      )
      const reasons =
        i === 0
          ? [`tempo ${s.tempo_bpm} se potrivește cu cadre lente`, words, 'motivele vin doar din datele audio (mod demo)']
          : [`tempo ${s.tempo_bpm}, mai alert, pentru tăieturi dese`, 'energie mare la începutul frazei']
      return { song_id: s.song_id, score: i === 0 ? 0.83 : 0.71, reasons, cut }
    })
    if (path === '/api/match') return json({ candidates })
    const now = Date.now()
    const failSecond = url.searchParams.get('fail') === '1' || brief.toLowerCase().includes('eșec')
    explainSeq++
    const explain_id = `x_${String(explainSeq).padStart(3, '0')}`
    explains.set(explain_id, {
      explain_id,
      created: now,
      readyAfter: 4800, // a few seconds after the first video (2.6 s)
      fromClip: !pre,
      songIds: candidates.map((c) => c.song_id),
    })
    return json({
      ...mockDetect(brief, req.preloaded, req.category),
      explain_id,
      candidates: candidates.map((c, i) => {
        jobSeq++
        const job_id = `r_${String(jobSeq).padStart(3, '0')}`
        jobs.set(job_id, {
          job_id,
          created: now,
          readyAfter: 2600 + i * 1700,
          fail: failSecond && i === 1,
          length: c.cut.length,
          songId: c.song_id,
        })
        return { ...c, job_id }
      }),
    })
  }

  if (method === 'POST' && path === '/api/render') {
    await wait(120, signal)
    jobSeq++
    const job_id = `r_${String(jobSeq).padStart(3, '0')}`
    const b = body() as { cut?: CutSpec }
    jobs.set(job_id, {
      job_id,
      created: Date.now(),
      readyAfter: 3000,
      fail: false,
      length: b.cut?.length ?? 10,
      songId: b.cut?.song_id ?? 'demo-01',
    })
    return json({ job_id })
  }

  const jobMatch = /^\/api\/jobs\/([^/]+)$/.exec(path)
  if (method === 'GET' && jobMatch) {
    await wait(60, signal)
    const j = jobs.get(decodeURIComponent(jobMatch[1] ?? ''))
    if (!j) return json({ detail: 'Nu există această lucrare.' }, 404)
    return json(jobResult(j))
  }

  const explainMatch = /^\/api\/explain\/([^/]+)$/.exec(path)
  if (method === 'GET' && explainMatch) {
    await wait(60, signal)
    const e = explains.get(decodeURIComponent(explainMatch[1] ?? ''))
    if (!e) return json({ detail: 'Nu există această explicație.' }, 404)
    if (Date.now() - e.created < e.readyAfter * speed) {
      return json({ explain_id: e.explain_id, status: 'running', backend: 'cli' })
    }
    const said: Record<string, { fit: number; reason: string }> = {
      'demo-01': {
        fit: 0.84,
        reason: 'Cana filmată lent, într-o singură tură, merge cu tempoul 100 și cu refrenul cald, care intră pe un timp tare.',
      },
      'demo-02': {
        fit: 0.58,
        reason: 'Strofa alertă la 124 de bătăi dă ritm prim-planurilor, dar e mai grăbită decât lumina caldă din clip.',
      },
    }
    return json({
      explain_id: e.explain_id,
      status: 'done',
      source: 'model',
      backend: 'cli',
      model: 'claude-sonnet (mod demo)',
      saw_frames: true,
      clip_summary: e.fromClip
        ? 'O cană albă pe o masă de lemn, în lumină caldă de dimineață, cu camera care se apropie încet.'
        : 'Un obiect pe o masă, filmat de aproape, în lumină caldă și cu mișcare lentă.',
      songs: e.songIds.filter((id) => id in said).map((id) => ({ song_id: id, ...said[id] })),
      note: null,
      elapsed_s: e.readyAfter / 1000,
    })
  }

  if (method === 'POST' && path === '/api/quote') {
    const b = body() as { customer_kind?: CustomerKind; use?: SaleUse }
    await wait(220, signal)
    if (!b.use) return json({ detail: 'Lipsește folosirea.' }, 422)
    const q = quoteFor(b.customer_kind ?? 'agency', b.use)
    return json({ price: { amount: q.amount, currency: 'EUR', example: true }, split: q.split })
  }

  if (method === 'POST' && path === '/api/sales') {
    const req = body() as unknown as SaleRequest
    await wait(900, signal)
    const song = MOCK_SONGS.find((s) => s.song_id === req.song_id)
    if (!song) return json({ detail: 'Piesa nu există în catalog.' }, 404)
    const refused = song.rules.refused_categories.includes(req.category)
    const q = quoteFor(req.customer_kind, req.use)
    saleSeq++
    const now = new Date()
    const started = typeof req.flow_started_at === 'string' ? Date.parse(req.flow_started_at) : NaN
    const from = Number.isFinite(started) && started <= now.getTime() ? started : now.getTime()
    const sale: Sale = {
      flow_started_at: Number.isFinite(started) ? new Date(started).toISOString() : null,
      issued_at: refused ? null : now.toISOString(),
      seconds_to_draft: refused ? null : Math.round((now.getTime() - from) / 1000),
      status_label: refused ? 'Refuzat' : 'Draft emis',
      sale_id: `s_${String(saleSeq).padStart(3, '0')}`,
      licence_id: refused ? null : `SN-2026-${String(saleSeq).padStart(4, '0')}`,
      created_at: new Date().toISOString(),
      customer_kind: req.customer_kind,
      customer_name: req.customer_name || 'Cafea Exemplu',
      category: req.category,
      song_id: req.song_id,
      use: req.use,
      price: { amount: q.amount, currency: 'EUR', example: true },
      split: q.split,
      status: refused ? 'refused' : 'draft_issued',
      refusal_reason: refused ? (song.rule_text[req.category] ?? 'artistul nu acceptă această categorie') : null,
      video_path: req.video_path ?? null,
    }
    sales.unshift(sale)
    return json(sale)
  }

  if (method === 'GET' && path === '/api/sales') {
    await wait(200, signal)
    return json(sales)
  }

  return json({ detail: `Mock: nu știu ${method} ${path}` }, 404)
}
