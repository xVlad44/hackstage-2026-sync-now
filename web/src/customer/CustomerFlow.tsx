// The customer's phone flow: start -> (pre-loaded clip) -> working -> results -> use and price -> outcome.
// The phone opens as one account (a scene's, else ?account=<id>, else the server's default): the account is the
// brand. The engine works out what is promoted from the clip and the optional words. /?scene=<scene_id> runs a
// rehearsed scene at once, for the stage. Every step is one browser history entry, so the phone's Back walks back
// through the steps; an outcome is final. A request that waits is kept for the tab and reopened after a reload.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ApiError,
  DEFAULT_OPTIONS,
  SERVER_ERROR,
  api,
  asCustomerKind,
  isMock,
  mediaUrl,
  tempoFromBeats,
  type CaptionRequest,
  type CatalogueSong,
  type ExplainResult,
  type MatchAndRenderRequest,
  type Options,
  type PreloadedClip,
  type RenderResult,
  type RenderedCandidate,
  type Sale,
  type SaleUse,
} from '../api'
import { postStage } from '../stageChannel'
import {
  FALLBACK_ACCOUNT,
  fetchAccounts,
  fetchScenes,
  liteUrlOf,
  readMatchMeta,
  type Account,
  type Scene,
} from './contracts'
import './flow.css'
import {
  accountIdFromUrl,
  briefOf,
  fromModel,
  isFinished,
  originOf,
  readStoredSale,
  ruleFor,
  sceneIdFromUrl,
  storeSale,
  isJoined,
  withView,
  DEFAULT_STYLE,
  accountsToSend,
  sameStyle,
  type BrandAccounts,
  styleDiff,
  type EditAdvice,
  type EditStyle,
  type AccountState,
  type Origin,
  type Run,
  type SongView,
  type Source,
} from './model'
import { fetchSale } from './commerce/commerceApi'
import { useDock } from './dock'
import { focusHeading } from './ui'
import StartScreen from './StartScreen'
import BriefScreen from './BriefScreen'
import WorkingScreen from './WorkingScreen'
import ResultsScreen from './ResultsScreen'
import UseScreen from './UseScreen'
import OutcomeScreen from './OutcomeScreen'
import AppBar from './AppBar'

type Step = 'start' | 'brief' | 'working' | 'results' | 'use' | 'outcome'
const STEPS: readonly Step[] = ['start', 'brief', 'working', 'results', 'use', 'outcome']

/** Where each screen sits in the four steps the app bar shows. */
const STEP_INDEX: Record<Step, number> = { start: 0, brief: 1, working: 1, results: 2, use: 3, outcome: 3 }

const POLL_MS = 700
const EXPLAIN_POLL_MS = 800
const EXPLAIN_GIVE_UP_MS = 30_000

/** "Arată alte 3 piese" is off once the catalogue has nothing more for this category. */
const ALL_SEEN = 'Ai văzut toate piesele potrivite din catalog pentru această categorie.'

/** The use the price screen opens with before the server's options arrive. */
const BASE_USE: SaleUse = { platforms: ['tiktok'], paid: false, territory: 'RO', videos: 1, months: 12, artist_appears: false }

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
const nowIso = () => new Date().toISOString()

/** A Romanian line for any failure: the server's own message, else a plain sentence (never engine text). */
function messageOf(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof TypeError) return 'Serverul nu răspunde. Verifică legătura.'
  if (e instanceof SyntaxError) return 'Serverul a dat un răspuns pe care nu îl putem citi.'
  return SERVER_ERROR
}

function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

/** The candidates of a match answer the screens can use (best first, at most three); malformed ones are dropped. */
/** `nudge_suggestions`: up to three short directions the model wrote for this clip; [] when none. */
function readNudges(raw: unknown): string[] {
  const list = isObj(raw) && Array.isArray(raw.nudge_suggestions) ? raw.nudge_suggestions : []
  const out: string[] = []
  for (const n of list) {
    const t = typeof n === 'string' ? n.replace(/\s+/g, ' ').trim() : ''
    if (t && t.length <= 120 && !out.includes(t)) out.push(t)
  }
  return out.slice(0, 3)
}

function readCandidates(raw: unknown): RenderedCandidate[] {
  const list = isObj(raw) && Array.isArray(raw.candidates) ? raw.candidates : []
  const out: RenderedCandidate[] = []
  for (const c of list) {
    if (!isObj(c) || !isObj(c.cut)) continue
    const songId = typeof c.song_id === 'string' ? c.song_id : ''
    const jobId = typeof c.job_id === 'string' ? c.job_id : ''
    const cut = c.cut
    if (!songId || !jobId || !isNum(cut.start) || !isNum(cut.end)) continue
    const nums = (v: unknown): number[] => (Array.isArray(v) ? v.filter(isNum) : [])
    const texts = (v: unknown): string[] =>
      Array.isArray(v) ? v.filter((r): r is string => typeof r === 'string' && r.trim() !== '') : []
    out.push({
      ...(c as unknown as RenderedCandidate),
      song_id: songId,
      job_id: jobId,
      score: isNum(c.score) ? c.score : 0,
      reasons: texts(c.reasons),
      reason_main: typeof c.reason_main === 'string' && c.reason_main.trim() ? c.reason_main : null,
      reasons_more: texts(c.reasons_more),
      cut: {
        ...(cut as unknown as RenderedCandidate['cut']),
        song_id: typeof cut.song_id === 'string' ? cut.song_id : songId,
        start: cut.start,
        end: cut.end,
        length: isNum(cut.length) ? cut.length : Math.max(0, cut.end - cut.start),
        fade_in: isNum(cut.fade_in) ? cut.fade_in : 0,
        fade_out: isNum(cut.fade_out) ? cut.fade_out : 0,
        beats: nums(cut.beats),
        downbeats: nums(cut.downbeats),
        reason: typeof cut.reason === 'string' ? cut.reason : '',
      },
    })
    if (out.length === 3) break
  }
  return out
}

/** The account to open as: the asked one when the list has it, else the server's default, else the first. */
function pickAccount(list: Account[], defaultId: string, preferId: string | null): Account {
  return (
    (preferId ? list.find((a) => a.account_id === preferId) : undefined) ??
    list.find((a) => a.account_id === defaultId) ??
    list[0] ??
    FALLBACK_ACCOUNT
  )
}

/** A scene's account when the accounts list does not have it (an older list, or the fallback). */
function accountFromScene(sc: Scene): Account | null {
  if (!sc.account_id || !sc.brand_name || !sc.customer_kind) return null
  const kind = sc.customer_kind
  return {
    account_id: sc.account_id,
    name: sc.brand_name,
    customer_kind: kind,
    kind_label: DEFAULT_OPTIONS.customer_kinds.find((k) => k.value === kind)?.label ?? kind,
    about: null,
    demo: true,
  }
}

/** A rehearsed scene as a run source. Its `request` is sent unchanged; only a missing customer_kind is added. */
function sceneSource(sc: Scene, who: Account): Source {
  const kind = asCustomerKind(sc.customer_kind ?? who.customer_kind)
  let request: MatchAndRenderRequest
  if (sc.request) {
    const sent = sc.request.customer_kind
    request = (typeof sent === 'string' && sent.trim() ? { ...sc.request } : { ...sc.request, customer_kind: kind }) as unknown as MatchAndRenderRequest
  } else {
    request = { customer_kind: kind, preloaded: sc.preloaded_clip, brief: sc.brief, category: sc.category }
  }
  return {
    type: 'preloaded',
    clipId: sc.preloaded_clip ?? '',
    brief: sc.brief ?? '',
    request,
    sceneId: sc.scene_id,
    sceneLabel: sc.label,
    pinned: sc.pinned,
  }
}

/** "doza_de_suc.mp4" and "doza_de_suc" name the same pre-loaded clip. */
const stem = (name: string) => name.replace(/\.[^./]+$/, '')

// ---- browser history: one entry per step ----

function readHist(s: unknown): { step: Step; index: number } | null {
  if (!isObj(s)) return null
  const step = s.snStep
  const index = s.snIndex
  if (typeof step !== 'string' || !(STEPS as readonly string[]).includes(step) || !isNum(index)) return null
  return { step: step as Step, index }
}

function writeHist(step: Step, index: number, push: boolean): void {
  try {
    const base: Obj = isObj(window.history.state) ? window.history.state : {}
    const state = { ...base, snStep: step, snIndex: index }
    if (push) window.history.pushState(state, '')
    else window.history.replaceState(state, '')
  } catch {
    // a sandboxed frame without history: the steps still work, Back just leaves
  }
}

export default function CustomerFlow() {
  const [step, setStep] = useState<Step>('start')
  const [account, setAccount] = useState<AccountState>({ state: 'loading', account: null })
  const [words, setWords] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [sceneLoading, setSceneLoading] = useState(() => sceneIdFromUrl() !== null)
  const [restoring, setRestoring] = useState(() => sceneIdFromUrl() === null && !isMock() && readStoredSale() !== null)
  const [category, setCategory] = useState<string | null>(null)
  const [options, setOptions] = useState<Options>(DEFAULT_OPTIONS)
  const [catalogue, setCatalogue] = useState<CatalogueSong[]>([])
  const [preloaded, setPreloaded] = useState<{ state: 'loading' | 'ready' | 'error'; clips: PreloadedClip[]; error?: string }>({
    state: 'loading',
    clips: [],
  })
  const [briefFallback, setBriefFallback] = useState(false)
  const [run, setRun] = useState<Run | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [userPicked, setUserPicked] = useState(false)
  const [refused, setRefused] = useState<Record<string, string>>({})
  const [use, setUse] = useState<SaleUse>(BASE_USE)
  const [sale, setSale] = useState<Sale | null>(null)
  /** The accounts the brand posts from, typed on the price screen; kept while a platform is switched off. */
  const [brandAccounts, setBrandAccounts] = useState<BrandAccounts>({})
  /** "Ce ar schimba Claude", per song, kept for the session; `adviceGone` when the server has no such route. */
  const [advice, setAdvice] = useState<Record<string, EditAdvice>>({})
  const [adviceGone, setAdviceGone] = useState(false)
  const adviceAbort = useRef<AbortController | null>(null)
  /** "Durata montajului" on the start screen: null is as long as the clip; else 15 or 30 seconds. */
  const [targetLength, setTargetLength] = useState<number | null>(null)
  const targetRef = useRef<number | null>(null)
  targetRef.current = targetLength
  const [saleOrigin, setSaleOrigin] = useState<Origin | null>(null)
  const runAbort = useRef<AbortController | null>(null)
  /** The pending "Arată alte 3 piese" request. */
  const moreAbort = useRef<AbortController | null>(null)
  /** When the current flow started (file chosen, clip submitted, scene started); a retry keeps it. */
  const flowStart = useRef<{ source: Source; at: string } | null>(null)
  const resultsShownFor = useRef<Source | null>(null)
  const draftPosted = useRef(new Set<string>())
  const saleStatus = useRef<{ id: string; status: string } | null>(null)
  const booted = useRef(false)
  /** The account the page was opened with (the address's, else the default): "Începe din nou" goes back to it. */
  const openAccount = useRef<Account | null>(null)
  /** The use a scene set for its run; the server's defaults arriving late must not undo it. */
  const sceneUse = useRef<Partial<SaleUse> | null>(null)
  const defaultUse = useRef<SaleUse>(BASE_USE)
  const stepRef = useRef<Step>('start')
  const hist = useRef<{ index: number; stack: Step[]; expect: number | null }>({ index: 0, stack: ['start'], expect: null })

  const activeAccount = account.account ?? FALLBACK_ACCOUNT

  // ---- steps and the browser's Back ----

  const show = useCallback((next: Step, how: 'push' | 'replace' = 'push') => {
    const h = hist.current
    if (how === 'push' && h.stack[h.index] !== next) {
      h.index += 1
      h.stack = [...h.stack.slice(0, h.index), next]
      writeHist(next, h.index, true)
    } else {
      h.stack = [...h.stack.slice(0, h.index), next, ...h.stack.slice(h.index + 1)]
      writeHist(next, h.index, false)
    }
    stepRef.current = next
    setStep(next)
  }, [])

  /** The screen's own Back: the previous history entry, never past the start. */
  const back = useCallback(() => {
    if (hist.current.index > 0) {
      try {
        window.history.back()
        return
      } catch {
        // fall through
      }
    }
    show('start', 'replace')
  }, [show])

  /** Back to the newest entry of `target` below the current one; false when there is none. */
  const backTo = useCallback((target: Step): boolean => {
    const h = hist.current
    let i = h.index - 1
    while (i >= 0 && h.stack[i] !== target) i--
    if (i < 0) return false
    const n = h.index - i
    h.expect = i
    h.index = i
    stepRef.current = target
    setStep(target)
    try {
      window.history.go(-n)
    } catch {
      h.expect = null
    }
    return true
  }, [])

  /** All the way back to the first entry (the start), so Back after a new start never reaches the old run. */
  const rewind = useCallback(() => {
    const h = hist.current
    const n = h.index
    h.index = 0
    h.stack = ['start']
    stepRef.current = 'start'
    setStep('start')
    if (n > 0) {
      h.expect = 0
      try {
        window.history.go(-n)
        return
      } catch {
        h.expect = null
      }
    }
    writeHist('start', 0, false)
  }, [])

  // What the Back handler needs to know about the run, kept fresh on every render.
  const latest = useRef<{ run: Run | null; sale: Sale | null; canUse: boolean }>({ run: null, sale: null, canUse: false })

  const histBooted = useRef(false)
  useEffect(() => {
    // The first entry is the start. After a reload deeper in the flow, go back to it once: the run is gone.
    // Once only: StrictMode runs this twice, and a second jump would leave the site.
    if (!histBooted.current) {
      histBooted.current = true
      const st = readHist(window.history.state)
      if (st && st.index > 0) {
        hist.current.expect = 0
        try {
          window.history.go(-st.index)
        } catch {
          hist.current.expect = null
          writeHist('start', 0, false)
        }
      } else {
        writeHist('start', 0, false)
      }
    }

    const onPop = (e: PopStateEvent) => {
      const h = hist.current
      const st = readHist(e.state)
      if (!st) return // an entry the flow did not write
      if (h.expect !== null && st.index === h.expect) {
        h.expect = null
        h.index = st.index
        return
      }
      h.expect = null
      const from = stepRef.current
      if (from === 'outcome' && st.index < h.index) {
        // An outcome is final: Back stays on it; the screen's own button starts over.
        h.index = st.index + 1
        h.stack = [...h.stack.slice(0, h.index), 'outcome']
        writeHist('outcome', h.index, true)
        return
      }
      h.index = st.index
      const L = latest.current
      if (from === 'working' && st.step !== 'working') {
        // Leaving the working screen cancels the run, as "Renunță" does.
        runAbort.current?.abort()
        flowStart.current = null
        resultsShownFor.current = null
        L.run = null
        setRun(null)
      }
      const valid = (s: Step): boolean => {
        switch (s) {
          case 'start':
          case 'brief':
            return true
          case 'working':
            return L.run !== null && L.run.phase !== 'rendering'
          case 'results':
            return L.run !== null && L.run.candidates.length > 0
          case 'use':
            return L.canUse
          case 'outcome':
            return L.sale !== null
        }
      }
      const fallback: Record<Step, Step> = { outcome: 'use', use: 'results', working: 'results', results: 'start', brief: 'start', start: 'start' }
      let next = st.step
      for (let guard = 0; !valid(next) && guard < 5; guard++) next = fallback[next]
      if (!valid(next)) next = 'start'
      h.stack = [...h.stack.slice(0, h.index), next, ...h.stack.slice(h.index + 1)]
      if (next !== st.step) writeHist(next, h.index, false)
      stepRef.current = next
      setStep(next)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  // Every new step starts at the top, with the keyboard and the screen reader on its heading.
  const firstStep = useRef(true)
  useEffect(() => {
    if (firstStep.current) {
      firstStep.current = false
      return
    }
    window.scrollTo(0, 0)
    focusHeading(document.querySelector('.flow main'))
  }, [step])

  useDock(`${step}:${sale?.status ?? ''}:${run ? run.phase : ''}:${sceneLoading}:${restoring}`)

  // ---- options, catalogue and pre-loaded clips: the screens work with defaults while these load ----

  useEffect(() => {
    const ac = new AbortController()
    api.options(ac.signal).then((o) => {
      setOptions(o)
      defaultUse.current = { ...BASE_USE, ...(o.defaults ?? {}) }
      // The defaults apply while nobody has started on the price screen yet.
      if (stepRef.current !== 'use' && stepRef.current !== 'outcome') {
        setUse({ ...defaultUse.current, ...(sceneUse.current ?? {}) })
      }
    }, () => undefined)
    api.catalogue(ac.signal).then(
      (c) => setCatalogue(c.songs.filter((s) => isObj(s) && typeof s.song_id === 'string')),
      () => undefined,
    )
    return () => ac.abort()
  }, [])

  const loadPreloaded = useCallback(() => {
    setPreloaded((p) => ({ ...p, state: 'loading', error: undefined }))
    api.preloadedClips().then(
      (clips) => setPreloaded({ state: 'ready', clips }),
      (e: unknown) => setPreloaded({ state: 'error', clips: [], error: messageOf(e) }),
    )
  }, [])

  useEffect(() => {
    loadPreloaded()
  }, [loadPreloaded])

  useEffect(
    () => () => {
      runAbort.current?.abort()
      moreAbort.current?.abort()
    },
    [],
  )

  // ---- a run: upload (for a filmed clip), then match and render together ----

  const start = useCallback(
    async (source: Source, who: Account) => {
      runAbort.current?.abort()
      const ac = new AbortController()
      runAbort.current = ac
      if (flowStart.current?.source !== source) {
        const at = nowIso()
        flowStart.current = { source, at }
        postStage({ type: 'flow_started', at, source: originOf(source) })
      }
      storeSale(null) // a new clip: a request that waited is no longer reopened
      resultsShownFor.current = null
      setSelected(null)
      setUserPicked(false)
      setRefused({})
      setSale(null)
      setCategory(null)
      setNotice(null)
      setRun({
        source,
        phase: source.type === 'clip' ? 'uploading' : 'matching',
        upload: source.type === 'clip' ? { loaded: 0, total: source.file.size } : null,
        error: null,
        failedAt: null,
        candidates: [],
        jobs: {},
        startedAt: Date.now(),
        explainId: null,
        explain: null,
        meta: null,
        clipUrl: null,
        sets: [],
        view: 0,
        more: { state: 'idle', message: null },
        pick: { state: 'idle', message: null },
        request: null,
      })
      show('working')
      try {
        let clipId: string | null = null
        /** The server may say on the upload that it kept only the first seconds of a long clip. */
        let trimmedOnUpload: number | null = null
        if (source.type === 'clip') {
          const up = await api.uploadClip(
            source.files && source.files.length > 1 ? source.files : source.file,
            (p) => setRun((r) => (r && r.source === source ? { ...r, upload: p } : r)),
            ac.signal,
          )
          clipId = isObj(up) && typeof up.clip_id === 'string' && up.clip_id ? up.clip_id : null
          if (!clipId) throw new ApiError(200, 'Serverul nu a confirmat clipul încărcat. Încearcă din nou.', up)
          const upObj = up as unknown as Obj
          const t: unknown = upObj.clip_trimmed_to_s
          trimmedOnUpload = isNum(t) && t > 0 ? t : null
          // Several clips: how many the server joined; an older server keeps the first only and does not say.
          const parts = isNum(upObj.parts) && upObj.parts > 0 ? Math.round(upObj.parts) : null
          setRun((r) =>
            r && r.source === source ? { ...r, phase: 'matching', uploadTrimmedTo: trimmedOnUpload, parts } : r,
          )
        }
        // No category is sent: the engine works it out from the clip and the words. A scene sends its own body.
        const target = targetRef.current
        // The account goes with every pick: its name and the song's credit close each montage (the end card).
        const body: MatchAndRenderRequest =
          source.type === 'preloaded' && source.request
            ? { ...source.request, account_id: source.request.account_id ?? who.account_id }
            : {
                brief: briefOf(source) || null,
                clip_id: clipId,
                preloaded: source.type === 'preloaded' ? source.clipId : null,
                customer_kind: asCustomerKind(who.customer_kind),
                category: null,
                account_id: who.account_id,
                ...(target ? { target_length_s: target } : {}),
              }
        const res: unknown = await api.matchAndRender(body, ac.signal)
        if (ac.signal.aborted) return
        const read = readMatchMeta(res)
        const meta = read.clipTrimmedTo == null && trimmedOnUpload !== null ? { ...read, clipTrimmedTo: trimmedOnUpload } : read
        const candidates = readCandidates(res)
        const rawClip = isObj(res) && typeof res.clip_url === 'string' && res.clip_url ? res.clip_url : null
        const clipUrl = rawClip ? mediaUrl(rawClip) : null
        const clipPath = isObj(res) && typeof res.clip_path === 'string' && res.clip_path ? res.clip_path : null
        const clipLiteUrl = liteUrlOf(res, 'clip_lite_url')
        setCategory(meta.categoryUsed ?? 'other')
        if (!candidates.length) {
          setRun((r) =>
            r && r.source === source
              ? {
                  ...r,
                  meta,
                  clipUrl,
                  phase: 'failed',
                  failedAt: 'match',
                  error: 'Nu am găsit nicio piesă potrivită în catalog pentru acest clip.',
                }
              : r,
          )
          return
        }
        const explainId = isObj(res) && typeof res.explain_id === 'string' && res.explain_id ? res.explain_id : null
        const explain: ExplainResult | null = explainId ? { explain_id: explainId, status: 'running' } : null
        setRun((r) =>
          r && r.source === source
            ? {
                ...r,
                meta,
                clipUrl,
                clipPath,
                clipLiteUrl,
                phase: 'rendering',
                candidates,
                explainId,
                explain,
                sets: [
                  {
                    candidates,
                    explainId,
                    explain,
                    label: null,
                    fresh: false,
                    // the answer's word only: null when the whole clip was used (or an older server)
                    target: meta.targetLength ?? null,
                    clipLength: meta.clipLength ?? null,
                    note: null,
                    nudges: readNudges(res),
                  },
                ],
                view: 0,
                request: body,
              }
            : r,
        )
      } catch (e) {
        if (isAbort(e) || ac.signal.aborted) return
        setRun((r) =>
          r && r.source === source
            ? { ...r, phase: 'failed', failedAt: r.phase === 'uploading' ? 'upload' : 'match', error: messageOf(e) }
            : r,
        )
      }
    },
    [show],
  )

  // ---- first load: the account, then a rehearsed scene or a request that waits ----

  useEffect(() => {
    if (booted.current) return // StrictMode runs mount effects twice in development; a scene must start once
    booted.current = true
    const sceneId = sceneIdFromUrl()
    void (async () => {
      let list: Account[] = [FALLBACK_ACCOUNT]
      let usual = FALLBACK_ACCOUNT
      let ok = true
      try {
        const got = await fetchAccounts()
        list = got.accounts.length ? got.accounts : [FALLBACK_ACCOUNT]
        usual = pickAccount(list, got.defaultId, accountIdFromUrl())
      } catch {
        ok = false
      }
      openAccount.current = usual
      const state: AccountState['state'] = ok ? 'ready' : 'error'
      setAccount({ state, account: usual })

      if (!sceneId) {
        const stored = isMock() ? null : readStoredSale()
        if (!stored) {
          setRestoring(false)
          return
        }
        try {
          const s = await fetchSale(stored.saleId)
          saleStatus.current = { id: s.sale_id, status: s.status }
          if (s.status !== 'pending_approval') storeSale(null) // decided meanwhile: shown once, then forgotten
          setSale(s)
          setSaleOrigin(stored.origin)
          setRestoring(false)
          show('outcome')
        } catch (e) {
          if (e instanceof ApiError && e.status === 404) storeSale(null)
          setRestoring(false)
        }
        return
      }

      const stop = (text: string) => {
        setNotice(text)
        setSceneLoading(false)
      }
      let scene: Scene | undefined
      try {
        scene = (await fetchScenes()).find((s) => s.scene_id === sceneId)
      } catch {
        stop(`Nu am putut încărca scena „${sceneId}”. Poți porni de aici.`)
        return
      }
      if (!scene) {
        stop(`Scena „${sceneId}” nu există. Poți porni de aici.`)
        return
      }
      if (!scene.ready) {
        const why = scene.problems.slice(0, 2).join(' ')
        stop(`Scena „${scene.label}” nu e pregătită.${why ? ` ${why}` : ''}`)
        return
      }
      const sc = scene
      const who = list.find((a) => a.account_id === sc.account_id) ?? accountFromScene(sc) ?? usual
      // A scene's account is for that run only: "Începe din nou" goes back to the account the page opened with.
      setAccount({ state, account: who })
      // A scene may set part of the use (a paid, worldwide campaign): the price screen opens with it.
      if (sc.use) {
        sceneUse.current = sc.use as Partial<SaleUse>
        setUse((u) => ({ ...u, ...(sc.use as Partial<SaleUse>) }))
      }
      setSceneLoading(false)
      // The scene runs once: drop ?scene from the address (before the first step is written) so a reload or Back
      // to the start does not run it again.
      try {
        const u = new URL(window.location.href)
        u.searchParams.delete('scene')
        window.history.replaceState(window.history.state, '', u.pathname + u.search + u.hash)
      } catch {
        // The address stays as it is.
      }
      void start(sceneSource(sc, who), who)
    })()
  }, [start, show])

  // ---- render jobs and the model's reasons ----

  // Poll every render job every 700 ms until all are done or failed.
  const jobIds = useMemo(() => (run?.candidates ?? []).map((c) => c.job_id).join('|'), [run?.candidates])
  useEffect(() => {
    if (!jobIds) return
    const ids = jobIds.split('|')
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const ac = new AbortController()
    const finished = new Set<string>()
    const tick = async () => {
      const pending = ids.filter((id) => !finished.has(id))
      const results = await Promise.all(
        pending.map((id) =>
          api.job(id, ac.signal).catch((e: unknown): RenderResult | null => {
            if (isAbort(e)) return null
            if (e instanceof ApiError && e.status === 404) {
              return { job_id: id, status: 'failed', error: 'Serverul nu mai găsește montajul.' }
            }
            return null // a dropped poll is retried on the next tick
          }),
        ),
      )
      if (stopped) return
      const fresh = results.filter((r): r is RenderResult => isObj(r) && typeof r.job_id === 'string')
      for (const r of fresh) if (isFinished(r)) finished.add(r.job_id)
      if (fresh.length) {
        setRun((r) => {
          if (!r) return r
          const jobs = { ...r.jobs }
          for (const j of fresh) jobs[j.job_id] = j
          return { ...r, jobs }
        })
      }
      if (finished.size < ids.length) timer = setTimeout(tick, POLL_MS)
    }
    void tick()
    return () => {
      stopped = true
      ac.abort()
      if (timer) clearTimeout(timer)
    }
  }, [jobIds])

  // The model's reasons: poll every 800 ms until done, off or failed; give up quietly after 30 s.
  const explainId = run?.explainId ?? null
  useEffect(() => {
    if (!explainId) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const ac = new AbortController()
    const until = Date.now() + EXPLAIN_GIVE_UP_MS
    const settle = (e: ExplainResult) =>
      setRun((r) =>
        r && r.explainId === explainId
          ? { ...r, explain: e, sets: r.sets.map((s) => (s.explainId === explainId ? { ...s, explain: e } : s)) }
          : r,
      )
    const tick = async () => {
      let res: ExplainResult | null = null
      try {
        res = await api.explain(explainId, ac.signal)
      } catch (e) {
        if (isAbort(e)) return
        if (e instanceof ApiError && e.status === 404) res = { explain_id: explainId, status: 'failed' }
        // other errors: a dropped poll is retried on the next tick
      }
      if (stopped) return
      if (res && isObj(res) && res.status !== 'running') {
        settle(res)
        return
      }
      if (Date.now() >= until) {
        settle({ explain_id: explainId, status: 'failed' })
        return
      }
      timer = setTimeout(tick, EXPLAIN_POLL_MS)
    }
    timer = setTimeout(tick, EXPLAIN_POLL_MS)
    return () => {
      stopped = true
      ac.abort()
      if (timer) clearTimeout(timer)
    }
  }, [explainId])

  const songs: SongView[] = useMemo(() => {
    if (!run) return []
    const modelSongs = fromModel(run.explain) && Array.isArray(run.explain.songs) ? run.explain.songs : []
    return run.candidates.map((c) => {
      const cat = catalogue.find((s) => s.song_id === c.song_id)
      const extra = c as RenderedCandidate & { title?: unknown; artist?: unknown; tempo_bpm?: unknown }
      const said = modelSongs.find((s) => isObj(s) && s.song_id === c.song_id)?.reason
      const reason = typeof said === 'string' ? said.trim() : ''
      const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
      const catTempo: unknown = cat?.tempo_bpm
      const catDuration: unknown = cat?.duration
      return {
        candidate: c,
        title: text(extra.title) ?? text(cat?.title) ?? c.song_id,
        artist: text(extra.artist) ?? text(cat?.artist) ?? null,
        tempo: isNum(extra.tempo_bpm) ? extra.tempo_bpm : isNum(catTempo) ? catTempo : tempoFromBeats(c.cut.beats),
        job: run.jobs[c.job_id] ?? null,
        modelReason: reason || null,
        rule: ruleFor(cat, category),
        tier: text(cat?.tier),
        duration: isNum(catDuration) && catDuration > 0 ? catDuration : null,
      }
    })
  }, [run, catalogue, category])

  // First finished render: select it and leave the working screen (the working entry becomes the results).
  const firstDone = songs.find((s) => s.job?.status === 'done' && !refused[s.candidate.song_id])
  const allFinished = songs.length > 0 && songs.every((s) => isFinished(s.job))
  useEffect(() => {
    if (step !== 'working' || run?.phase !== 'rendering') return
    if (firstDone || allFinished) {
      if (!userPicked) setSelected((firstDone ?? songs[0])?.candidate.song_id ?? null)
      show('results', 'replace')
    }
  }, [step, run?.phase, firstDone, allFinished, songs, userPicked, show])

  // While the user has not picked, follow the first finished render.
  useEffect(() => {
    if (step === 'results' && !userPicked && firstDone && selected !== firstDone.candidate.song_id) {
      const current = songs.find((s) => s.candidate.song_id === selected)
      if (!current || current.job?.status !== 'done') setSelected(firstDone.candidate.song_id)
    }
  }, [step, userPicked, firstDone, selected, songs])

  // The set's first song is its best match: once its montage is ready, the selection moves to it, once per set,
  // unless the person has picked a card (or asked for a song) themselves.
  const firstSong = songs[0] ?? null
  const firstReady = Boolean(firstSong && firstSong.job?.status === 'done' && !refused[firstSong.candidate.song_id])
  const firstKey = run && firstSong ? `${run.startedAt}:${run.view}:${firstSong.candidate.song_id}` : null
  const movedToFirst = useRef<string | null>(null)
  useEffect(() => {
    if (step !== 'results' || userPicked || !firstReady || !firstSong || !firstKey) return
    if (movedToFirst.current === firstKey) return
    movedToFirst.current = firstKey
    if (selected !== firstSong.candidate.song_id) setSelected(firstSong.candidate.song_id)
  }, [step, userPicked, firstReady, firstSong, firstKey, selected])

  // The stage page hears when the results first appear for a run, and whether they replay a saved pick.
  const runSource = run?.source ?? null
  const runPinned = run?.meta?.pinned === true
  useEffect(() => {
    if (step !== 'results' || !runSource || resultsShownFor.current === runSource) return
    resultsShownFor.current = runSource
    postStage({ type: 'results_shown', at: nowIso(), pinned: runPinned })
  }, [step, runSource, runPinned])

  // The customer's own clip with its own sound: a local URL for a filmed clip, released when the run goes.
  // (several joined clips have no local file that matches: their sound is the server's joined clip)
  const ownFile = run?.source.type === 'clip' && !isJoined(run.source) ? run.source.file : null
  const [ownClipUrl, setOwnClipUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!ownFile) {
      setOwnClipUrl(null)
      return
    }
    let url: string | null = null
    try {
      url = URL.createObjectURL(ownFile)
    } catch {
      url = null
    }
    setOwnClipUrl(url)
    return () => {
      if (url) URL.revokeObjectURL(url)
    }
  }, [ownFile])

  const clipUrl = useMemo((): string | null => {
    if (!run) return null
    if (run.source.type === 'clip') return isJoined(run.source) ? (run.clipUrl ?? null) : ownClipUrl
    const name = stem(run.source.clipId)
    const listed = name ? preloaded.clips.find((c) => stem(c.clip_id) === name)?.video_url : undefined
    return run.clipUrl ?? listed ?? null
  }, [run, ownClipUrl, preloaded.clips])

  // Its light copy for slow links: only for the server's own clip (a filmed clip plays from this phone's memory).
  const clipLiteUrl = useMemo((): string | null => {
    if (!run || !run.clipUrl || !run.clipLiteUrl) return null
    if (run.source.type === 'clip' && !isJoined(run.source)) return null
    return run.clipLiteUrl
  }, [run])

  // ---- other songs: "Arată alte 3 piese" asks again, leaving out every song shown in this run ----

  const askMore = useCallback(
    async (nudgeRaw: string) => {
      if (!run || !run.request || run.more.state === 'loading' || run.more.state === 'done' || run.pick.state === 'loading') return
      const source = run.source
      const shown = Array.from(new Set(run.sets.flatMap((s) => s.candidates.map((c) => c.song_id))))
      const nudge = nudgeRaw.trim()
      const body: MatchAndRenderRequest = {
        ...run.request,
        category: category ?? run.meta?.categoryUsed ?? null,
        category_confirmed: true,
        account_id: activeAccount.account_id,
        exclude_song_ids: shown,
        ...(nudge ? { nudge } : {}),
      }
      moreAbort.current?.abort()
      const ac = new AbortController()
      moreAbort.current = ac
      const setMore = (more: Run['more']) => setRun((r) => (r && r.source === source ? { ...r, more } : r))
      setMore({ state: 'loading', message: null })
      try {
        const res: unknown = await api.matchAndRender(body, ac.signal)
        if (ac.signal.aborted) return
        const o: Obj = isObj(res) ? res : {}
        const said = typeof o.message === 'string' && o.message.trim() ? o.message.trim() : null
        const allSeen = said ?? ALL_SEEN
        const candidates = readCandidates(res)
        if (!candidates.length) {
          setMore({ state: 'done', message: allSeen })
          return
        }
        // An older server ignores the songs to leave out and answers the same ones: keep the set in view.
        const fresh = candidates.filter((c) => !shown.includes(c.song_id))
        if (!fresh.length) {
          setMore({ state: 'done', message: 'Nu am găsit alte piese pentru acest clip' })
          return
        }
        const meta = readMatchMeta(res)
        const sentLabel = typeof o.picked_by_label === 'string' && o.picked_by_label.trim() ? o.picked_by_label.trim() : null
        // A fresh pick: the answer's own words, never the saved-run sentence.
        const label =
          sentLabel && !meta.pinned
            ? sentLabel
            : meta.pickedBy === 'features'
              ? 'Alte piese, alese după măsurători audio'
              : 'Alte piese alese de Claude, fără cele pe care le-ai dat la o parte'
        const explainId = typeof o.explain_id === 'string' && o.explain_id ? o.explain_id : null
        const explain: ExplainResult | null = explainId ? { explain_id: explainId, status: 'running' } : null
        const more: Run['more'] = o.more_available === false ? { state: 'done', message: allSeen } : { state: 'idle', message: null }
        const nudges = readNudges(res)
        setRun((r) => {
          if (!r || r.source !== source) return r
          const prev = r.sets[r.view]
          const sets = [
            ...r.sets,
            {
              candidates: fresh,
              explainId,
              explain,
              label,
              fresh: true,
              target: meta.targetLength ?? null,
              clipLength: meta.clipLength ?? prev?.clipLength ?? null,
              note: null,
              // directions for this clip: the newest answer's, else the ones already offered
              nudges: nudges.length ? nudges : prev?.nudges,
            },
          ]
          return withView({ ...r, sets, more }, sets.length - 1)
        })
        setSelected(fresh[0]?.song_id ?? null)
        setUserPicked(false)
      } catch (e) {
        if (isAbort(e) || ac.signal.aborted) return
        setMore({ state: 'error', message: messageOf(e) })
      }
    },
    [run, category, activeAccount],
  )

  /** Brings an earlier (or later) set back into view, without a new request; with `songId`, that song chosen. */
  const showSet = useCallback(
    (i: number, songId?: string) => {
      if (!run || !run.sets[i] || run.more.state === 'loading' || run.pick.state === 'loading') return
      const set = run.sets[i]
      const ready = set.candidates.find((c) => run.jobs[c.job_id]?.status === 'done' && !refused[c.song_id])
      const asked = songId ? set.candidates.find((c) => c.song_id === songId) : undefined
      setRun((r) => (r ? withView(r, i) : r))
      setSelected((asked ?? ready ?? set.candidates[0])?.song_id ?? null)
      setUserPicked(Boolean(asked))
    },
    [run, refused],
  )

  // ---- the customer's own song: "Caută o piesă anume" cuts and renders the chosen song as a new set ----

  const askSong = useCallback(
    async (songId: string) => {
      if (!run || !run.request || run.more.state === 'loading' || run.pick.state === 'loading') return
      // A song already shown is not asked for again: its set comes back into view with it chosen.
      const at = run.sets.findIndex((s) => s.candidates.some((c) => c.song_id === songId))
      if (at >= 0) {
        showSet(at, songId)
        return
      }
      const source = run.source
      const body: MatchAndRenderRequest = {
        ...run.request,
        category: category ?? run.meta?.categoryUsed ?? null,
        category_confirmed: true,
        account_id: activeAccount.account_id,
        song_ids: [songId],
      }
      moreAbort.current?.abort()
      const ac = new AbortController()
      moreAbort.current = ac
      const setPick = (pick: Run['pick']) => setRun((r) => (r && r.source === source ? { ...r, pick } : r))
      setPick({ state: 'loading', message: null })
      try {
        const res: unknown = await api.matchAndRender(body, ac.signal)
        if (ac.signal.aborted) return
        const o: Obj = isObj(res) ? res : {}
        const candidates = readCandidates(res)
        if (!candidates.length) {
          const said = typeof o.message === 'string' && o.message.trim() ? o.message.trim() : null
          const first = Array.isArray(o.not_offered) ? o.not_offered[0] : null
          const why = isObj(first) && typeof first.reason === 'string' && first.reason.trim() ? first.reason.trim() : null
          const text = [said, why].filter((t): t is string => t !== null).join(' ')
          setPick({ state: 'error', message: text || 'Piesa aleasă nu a putut fi montată acum' })
          return
        }
        // An older server ignores the chosen song and picks others: keep the set in view.
        const chosen = candidates.filter((c) => c.song_id === songId).slice(0, 1)
        if (!chosen.length) {
          setPick({ state: 'error', message: 'Piesa aleasă nu a putut fi montată acum' })
          return
        }
        const sentLabel = typeof o.picked_by_label === 'string' && o.picked_by_label.trim() ? o.picked_by_label.trim() : null
        const label = sentLabel && o.pinned !== true ? sentLabel : 'Piesă aleasă de tine, tăiată și montată automat'
        const lengths = readMatchMeta(res)
        const explainId = typeof o.explain_id === 'string' && o.explain_id ? o.explain_id : null
        const explain: ExplainResult | null = explainId ? { explain_id: explainId, status: 'running' } : null
        setRun((r) => {
          if (!r || r.source !== source) return r
          const prev = r.sets[r.view]
          const sets = [
            ...r.sets,
            {
              candidates: chosen,
              explainId,
              explain,
              label,
              fresh: true,
              target: lengths.targetLength ?? null,
              clipLength: lengths.clipLength ?? prev?.clipLength ?? null,
              note: null,
            },
          ]
          return withView({ ...r, sets, pick: { state: 'idle', message: null } }, sets.length - 1)
        })
        setSelected(songId)
        setUserPicked(true)
      } catch (e) {
        if (isAbort(e) || ac.signal.aborted) return
        setPick({ state: 'error', message: messageOf(e) })
      }
    },
    [run, category, activeAccount, showSet],
  )

  // ---- "Editează montajul": the selected song rendered again with the customer's style, in the set in view ----

  const askEdit = useCallback(
    async (songId: string, style: EditStyle) => {
      if (!run || !run.request || run.more.state === 'loading' || run.pick.state === 'loading') return
      const view = run.view
      const set = run.sets[view]
      const inSet = set?.candidates.find((c) => c.song_id === songId)
      if (!set || !inSet) return
      const before = set.edited?.[songId]
      const original = before?.original ?? inSet
      const source = run.source
      // Back to the default: the first render, with no request.
      if (sameStyle(style, DEFAULT_STYLE)) {
        if (!before) return
        setRun((r) => {
          if (!r || r.source !== source) return r
          const sets = r.sets.map((x, i) => {
            if (i !== view) return x
            const edited = { ...(x.edited ?? {}) }
            delete edited[songId]
            return { ...x, candidates: x.candidates.map((c) => (c.song_id === songId ? original : c)), edited }
          })
          return withView({ ...r, sets }, r.view)
        })
        return
      }
      if (before && sameStyle(style, before.style)) return
      const base: MatchAndRenderRequest = { ...run.request }
      delete base.target_length_s
      delete base.exclude_song_ids
      delete base.nudge
      delete base.style
      const body: MatchAndRenderRequest = {
        ...base,
        category: category ?? run.meta?.categoryUsed ?? null,
        category_confirmed: true,
        account_id: activeAccount.account_id,
        song_ids: [songId],
        ...(set.target ? { target_length_s: set.target } : run.request.target_length_s ? { target_length_s: run.request.target_length_s } : {}),
        style: styleDiff(style),
      }
      moreAbort.current?.abort()
      const ac = new AbortController()
      moreAbort.current = ac
      const setPick = (pick: Run['pick']) => setRun((r) => (r && r.source === source ? { ...r, pick } : r))
      setPick({ state: 'loading', message: null, label: 'Montăm din nou, cu editările tale' })
      try {
        const res: unknown = await api.matchAndRender(body, ac.signal)
        if (ac.signal.aborted) return
        const o: Obj = isObj(res) ? res : {}
        const got = readCandidates(res).find((c) => c.song_id === songId)
        if (!got) {
          const said = typeof o.message === 'string' && o.message.trim() ? o.message.trim() : null
          setPick({ state: 'error', message: said ?? 'Nu am putut monta din nou piesa cu editările tale' })
          return
        }
        // The same song: its reasons stay; the new render, its cut and its end card come from the answer.
        const edited: RenderedCandidate = {
          ...original,
          job_id: got.job_id,
          cut: got.cut ?? original.cut,
          ...(got.end_card_lines !== undefined ? { end_card_lines: got.end_card_lines } : {}),
        }
        setRun((r) => {
          if (!r || r.source !== source) return r
          const sets = r.sets.map((x, i) =>
            i === view
              ? {
                  ...x,
                  candidates: x.candidates.map((c) => (c.song_id === songId ? edited : c)),
                  edited: { ...(x.edited ?? {}), [songId]: { original, style } },
                }
              : x,
          )
          return withView({ ...r, sets, pick: { state: 'idle', message: null } }, r.view)
        })
        setSelected(songId)
        setUserPicked(true)
      } catch (e) {
        if (isAbort(e) || ac.signal.aborted) return
        setPick({ state: 'error', message: messageOf(e) })
      }
    },
    [run, category, activeAccount],
  )

  // ---- "Ce ar schimba Claude": up to three edits the model recommends for the selected song ----

  const askAdvice = useCallback(
    async (songId: string) => {
      if (!run || adviceGone) return
      const set = run.sets[run.view]
      const style = set?.edited?.[songId]?.style ?? DEFAULT_STYLE
      adviceAbort.current?.abort()
      const ac = new AbortController()
      adviceAbort.current = ac
      const put = (a: EditAdvice | ((prev: EditAdvice | undefined) => EditAdvice)) =>
        setAdvice((m) => ({ ...m, [songId]: typeof a === 'function' ? a(m[songId]) : a }))
      put((prev) => ({
        ...(prev ?? { edits: [], framesUsed: null, note: null, writtenBy: null, message: null }),
        state: 'loading',
        message: null,
      }))
      try {
        const res = await api.edits(
          {
            clip_path: run.clipPath ?? null,
            song_id: songId,
            account_id: activeAccount.account_id,
            category: category ?? run.meta?.categoryUsed ?? null,
            target_length_s: set?.target ?? run.request?.target_length_s ?? null,
            current_style: { pace: style.pace, zoom: style.zoom, look: style.look, format: style.format, title: style.title.trim() },
          },
          ac.signal,
        )
        if (ac.signal.aborted) return
        put({
          state: 'done',
          edits: res.edits,
          framesUsed: res.framesUsed,
          note: res.note,
          writtenBy: res.writtenBy,
          message: res.edits.length ? null : (res.message ?? 'Nu avem recomandări pentru acest montaj'),
        })
      } catch (e) {
        if (isAbort(e) || ac.signal.aborted) return
        // An older server has no such route (a 404 with no error code): the button goes.
        if (e instanceof ApiError && e.status === 404 && e.code === null) {
          setAdviceGone(true)
          setAdvice((m) => {
            const next = { ...m }
            delete next[songId]
            return next
          })
          return
        }
        put((prev) => ({
          ...(prev ?? { edits: [], framesUsed: null, note: null, writtenBy: null }),
          state: 'error',
          message: messageOf(e),
        }))
      }
    },
    [run, adviceGone, activeAccount, category],
  )

  // ---- "Altă durată": the songs of the set in view, cut and rendered again at another length ----

  const askLength = useCallback(
    async (seconds: number | null) => {
      if (!run || !run.request || run.more.state === 'loading' || run.pick.state === 'loading') return
      const from = run.sets[run.view]
      if (!from) return
      const songIds = from.candidates.map((c) => c.song_id)
      const source = run.source
      // The first pick's body, without what belonged to other requests, with the same songs and the new length.
      const base: MatchAndRenderRequest = { ...run.request }
      delete base.target_length_s
      delete base.exclude_song_ids
      delete base.nudge
      const body: MatchAndRenderRequest = {
        ...base,
        category: category ?? run.meta?.categoryUsed ?? null,
        category_confirmed: true,
        account_id: activeAccount.account_id,
        song_ids: songIds,
        ...(seconds ? { target_length_s: seconds } : {}),
      }
      const words = seconds ? `${seconds} s` : 'cât clipul'
      moreAbort.current?.abort()
      const ac = new AbortController()
      moreAbort.current = ac
      const setPick = (pick: Run['pick']) => setRun((r) => (r && r.source === source ? { ...r, pick } : r))
      setPick({ state: 'loading', message: null, label: `Montăm aceleași piese, ${words}` })
      try {
        const res: unknown = await api.matchAndRender(body, ac.signal)
        if (ac.signal.aborted) return
        const o: Obj = isObj(res) ? res : {}
        // The same songs, in the same order; an older server that picks others gives nothing to show here.
        const got = readCandidates(res)
        const same = songIds
          .map((id) => got.find((c) => c.song_id === id))
          .filter((c): c is RenderedCandidate => c !== undefined)
        if (!same.length) {
          const said = typeof o.message === 'string' && o.message.trim() ? o.message.trim() : null
          setPick({ state: 'error', message: said ?? 'Nu am putut monta din nou piesele la altă durată' })
          return
        }
        const lengths = readMatchMeta(res)
        // Chosen songs come back with no reasons from the model: the same songs keep the reasons they had.
        const sentId = typeof o.explain_id === 'string' && o.explain_id ? o.explain_id : null
        const explainId = sentId ?? from.explainId
        const explain: ExplainResult | null = sentId ? { explain_id: sentId, status: 'running' } : from.explain
        setRun((r) => {
          if (!r || r.source !== source) return r
          const sets = [
            ...r.sets,
            {
              candidates: same,
              explainId,
              explain,
              // the same songs from the same pick: the same words about who picked them
              label: from.label,
              fresh: from.fresh,
              target: lengths.targetLength ?? null,
              clipLength: lengths.clipLength ?? from.clipLength ?? null,
              note: `aceleași piese, ${words}`,
            },
          ]
          // Later requests of this run ("other songs", a chosen song) keep the length chosen last.
          const request: MatchAndRenderRequest = { ...base, ...(seconds ? { target_length_s: seconds } : {}) }
          return withView({ ...r, sets, request, pick: { state: 'idle', message: null } }, sets.length - 1)
        })
        const keep = same.find((c) => c.song_id === selected) ?? same[0]
        setSelected(keep?.song_id ?? null)
        setUserPicked(Boolean(keep && keep.song_id === selected))
      } catch (e) {
        if (isAbort(e) || ac.signal.aborted) return
        setPick({ state: 'error', message: messageOf(e) })
      }
    },
    [run, category, activeAccount, selected],
  )
  /** "Începe din nou": the account the page opened with, the default use, no run, no request kept. */
  const reset = useCallback(() => {
    runAbort.current?.abort()
    moreAbort.current?.abort()
    flowStart.current = null
    resultsShownFor.current = null
    sceneUse.current = null
    saleStatus.current = null
    storeSale(null)
    setRun(null)
    setSale(null)
    setSaleOrigin(null)
    setSelected(null)
    setUserPicked(false)
    setRefused({})
    setCategory(null)
    setWords('')
    setNotice(null)
    setBriefFallback(false)
    setUse(defaultUse.current)
    setTargetLength(null)
    adviceAbort.current?.abort()
    setAdvice({})
    setBrandAccounts({})
    const opened = openAccount.current
    if (opened) setAccount((a) => ({ ...a, account: opened }))
    rewind()
    postStage({ type: 'reset', at: nowIso() })
  }, [rewind])

  // ---- the sale ----

  const selectedSong = songs.find((s) => s.candidate.song_id === selected) ?? null

  latest.current = {
    run,
    sale,
    canUse: Boolean(selectedSong && selectedSong.job?.status === 'done' && category && !refused[selectedSong.candidate.song_id]),
  }

  /** What a sale means for the screens and the stage: a refusal marks the song, a draft is told once. */
  const noteSale = useCallback((s: Sale) => {
    if (s.status === 'refused' && s.song_id) {
      setRefused((r) => ({ ...r, [s.song_id]: s.refusal_reason ?? 'regula artistului' }))
    }
    if (s.status === 'draft_issued' && s.sale_id && !draftPosted.current.has(s.sale_id)) {
      draftPosted.current.add(s.sale_id)
      postStage({
        type: 'draft_issued',
        at: nowIso(),
        sale_id: s.sale_id,
        seconds: isNum(s.seconds_to_draft) ? s.seconds_to_draft : null,
      })
    }
  }, [])

  const submitSale = useCallback(
    async (signal: AbortSignal, quotedTotal: number | null): Promise<void> => {
      if (!selectedSong) return
      const sentAccounts = accountsToSend(brandAccounts, use.platforms)
      const created = await api.createSale(
        {
          customer_kind: asCustomerKind(activeAccount.customer_kind),
          customer_name: activeAccount.name,
          account_id: activeAccount.account_id,
          category: category ?? 'other',
          song_id: selectedSong.candidate.song_id,
          use,
          video_path: selectedSong.job?.video_path ?? null,
          job_id: selectedSong.candidate.job_id,
          flow_started_at: flowStart.current?.at ?? (run ? new Date(run.startedAt).toISOString() : null),
          quoted_total: quotedTotal,
          ...(sentAccounts ? { accounts: sentAccounts } : {}),
        },
        signal,
      )
      if (!isObj(created) || typeof created.sale_id !== 'string') {
        throw new ApiError(200, 'Serverul nu a confirmat cererea. Încearcă din nou.', created)
      }
      const origin = run ? originOf(run.source) : null
      saleStatus.current = { id: created.sale_id, status: String(created.status ?? '') }
      if (created.status === 'pending_approval') storeSale({ saleId: created.sale_id, origin })
      setSale(created)
      setSaleOrigin(origin)
      postStage({ type: 'sale_created', at: nowIso(), sale_id: created.sale_id, status: String(created.status ?? '') })
      noteSale(created)
      show('outcome')
    },
    [selectedSong, activeAccount, category, use, run, noteSale, show, brandAccounts],
  )

  // The outcome screen watches the request and hands over each newer copy.
  const onSaleUpdate = useCallback(
    (s: Sale) => {
      if (!isObj(s) || typeof s.sale_id !== 'string') return
      if (sale && s.sale_id !== sale.sale_id) return
      const was = saleStatus.current
      if (!was || was.id !== s.sale_id || was.status !== s.status) {
        postStage({ type: 'sale_status', at: nowIso(), sale_id: s.sale_id, status: String(s.status ?? '') })
      }
      saleStatus.current = { id: s.sale_id, status: String(s.status ?? '') }
      if (s.status !== 'pending_approval') storeSale(null)
      setSale(s)
      noteSale(s)
    },
    [sale, noteSale],
  )

  // Another song is worth offering only when the catalogue does not refuse it for this category as well.
  const outcomeCategory = sale?.category ?? category

  // "Scrie textul postării" on the draft: the account, the category of the draft, what the model saw in the clip
  // (when it said) and the words that went with the run.
  const postText = useMemo((): Omit<CaptionRequest, 'song_id'> | null => {
    if (!sale) return null
    const summaries = [run?.explain ?? null, ...(run?.sets ?? []).map((x) => x.explain)]
      .map((e) => (typeof e?.clip_summary === 'string' ? e.clip_summary.trim() : ''))
      .filter(Boolean)
    const said = run ? briefOf(run.source) : words.trim()
    return {
      account_id: activeAccount.account_id,
      category: outcomeCategory ?? null,
      ...(summaries[0] ? { clip_summary: summaries[0].slice(0, 300) } : {}),
      ...(said ? { words: said } : {}),
    }
  }, [sale, run, words, activeAccount.account_id, outcomeCategory])
  const others = useMemo(
    () =>
      sale
        ? songs.filter(
            (s) =>
              s.candidate.song_id !== sale.song_id &&
              !refused[s.candidate.song_id] &&
              s.job?.status !== 'failed' &&
              ruleFor(
                catalogue.find((c) => c.song_id === s.candidate.song_id),
                outcomeCategory,
              ) !== 'refused',
          )
        : [],
    [sale, songs, refused, catalogue, outcomeCategory],
  )

  const pickAnother = useCallback(() => {
    const next = others.find((s) => s.job?.status === 'done') ?? others[0]
    setSelected(next?.candidate.song_id ?? null)
    setUserPicked(true)
    setSale(null)
    saleStatus.current = null
    if (!backTo('results')) show('results', 'replace')
  }, [others, backTo, show])

  const meta = run?.meta ?? null
  const labelOf = useCallback(
    (id: string | null | undefined): string => {
      if (!id) return ''
      const detected = meta?.detected ?? null
      return (
        options.categories.find((c) => c.value === id)?.label ??
        (detected && detected.id === id ? detected.label : null) ??
        DEFAULT_OPTIONS.categories.find((c) => c.value === id)?.label ??
        id
      )
    },
    [options.categories, meta],
  )
  const categoryLabel = labelOf(category)

  const kind = asCustomerKind(activeAccount.customer_kind)

  /** The clip's length when the answer does not give it: read on the phone, or the prepared clip's listed length. */
  const measuredClipLength = useMemo((): number | null => {
    if (!run) return null
    if (run.source.type === 'clip') return isJoined(run.source) ? null : (run.source.seconds ?? null)
    const name = stem(run.source.clipId)
    const d = name ? preloaded.clips.find((c) => stem(c.clip_id) === name)?.duration : undefined
    return typeof d === 'number' && d > 0 ? d : null
  }, [run, preloaded.clips])

  return (
    <div className="flow">
      <AppBar current={STEP_INDEX[step]} onHome={reset} />
      {step === 'start' && (sceneLoading || restoring) && (
        <main className="screen">
          <header className="intro">
            <h1>{sceneLoading ? 'Pregătim scena' : 'Deschidem cererea ta'}</h1>
            <p className="lead" role="status">
              {sceneLoading ? 'Încărcăm contul și clipul' : 'Verificăm dacă a venit răspunsul'}
            </p>
          </header>
        </main>
      )}
      {step === 'start' && !sceneLoading && !restoring && (
        <StartScreen
          account={account}
          words={words}
          onWords={setWords}
          notice={notice}
          onFile={(file, seconds) => void start({ type: 'clip', file, brief: words.trim() || undefined, seconds }, activeAccount)}
          onFiles={(files, seconds) => {
            const first = files[0]
            if (!first) return
            void start(
              { type: 'clip', file: first, files: files.length > 1 ? files : undefined, brief: words.trim() || undefined, seconds },
              activeAccount,
            )
          }}
          length={targetLength}
          onLength={setTargetLength}
          onPreloaded={() => {
            setBriefFallback(false)
            show('brief')
          }}
        />
      )}
      {step === 'brief' && (
        <BriefScreen
          fallback={briefFallback}
          preloaded={preloaded}
          initialBrief={words}
          onRetryClips={loadPreloaded}
          onBack={back}
          onSubmit={(clipId, brief) => {
            setWords(brief)
            void start({ type: 'preloaded', clipId, brief }, activeAccount)
          }}
        />
      )}
      {step === 'working' && run && (
        <WorkingScreen
          run={run}
          songs={songs}
          onRetry={() => void start(run.source, activeAccount)}
          onPreloaded={() => {
            runAbort.current?.abort()
            setBriefFallback(true)
            show('brief')
          }}
          onCancel={reset}
        />
      )}
      {step === 'results' && run && (
        <ResultsScreen
          songs={songs}
          explain={run.explain}
          hasBrief={briefOf(run.source) !== ''}
          filmed={run.source.type === 'clip'}
          selected={selected}
          refused={refused}
          userPicked={userPicked}
          onSelect={(id) => {
            setSelected(id)
            setUserPicked(true)
          }}
          onChoose={() => show('use')}
          onPreloaded={() => {
            setBriefFallback(true)
            show('brief')
          }}
          onRestart={reset}
          meta={meta}
          category={category}
          categories={options.categories}
          categoryGroups={options.categoryGroups ?? null}
          edited={run.sets[run.view]?.edited ?? {}}
          onEdit={(songId, style) => void askEdit(songId, style)}
          advice={advice}
          adviceGone={adviceGone}
          onAdvice={(songId) => void askAdvice(songId)}
          nudges={run.sets[run.view]?.nudges ?? run.sets[0]?.nudges ?? []}
          onCategory={(id: string) => setCategory(id)}
          clipUrl={clipUrl}
          clipLiteUrl={clipLiteUrl}
          sets={{
            index: run.view,
            count: run.sets.length,
            note: run.sets[run.view]?.note ?? null,
            target: run.sets[run.view]?.target ?? null,
            clipLength: run.sets[run.view]?.clipLength ?? measuredClipLength,
          }}
          setLabel={run.sets[run.view]?.fresh ? (run.sets[run.view]?.label ?? null) : null}
          more={run.request ? run.more : { state: 'done', message: null }}
          onMore={(nudge) => void askMore(nudge)}
          onSet={showSet}
          pick={run.pick}
          canPick={run.request !== null}
          catalogue={catalogue}
          onPickSong={(id) => void askSong(id)}
          onLength={(seconds) => void askLength(seconds)}
          joined={isJoined(run.source) ? { asked: run.source.type === 'clip' ? (run.source.files?.length ?? 0) : 0, parts: run.parts ?? null } : null}
        />
      )}
      {step === 'use' && selectedSong && category && (
        <UseScreen
          song={selectedSong}
          kind={kind}
          account={activeAccount}
          category={category}
          categoryLabel={categoryLabel}
          options={options}
          use={use}
          onUse={setUse}
          onBack={back}
          onSubmit={submitSale}
          accounts={brandAccounts}
          onAccounts={setBrandAccounts}
        />
      )}
      {step === 'outcome' && sale && (
        <OutcomeScreen
          sale={sale}
          song={songs.find((s) => s.candidate.song_id === sale.song_id) ?? null}
          categoryLabel={labelOf(sale.category)}
          origin={saleOrigin}
          brand={activeAccount.name}
          hasOther={others.length > 0}
          onPickAnother={pickAnother}
          onRestart={reset}
          onSale={onSaleUpdate}
          postText={postText}
          pinned={run?.meta?.pinned === true}
        />
      )}
    </div>
  )
}
