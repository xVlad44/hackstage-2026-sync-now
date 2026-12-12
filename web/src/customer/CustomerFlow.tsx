// The customer's phone flow: start -> (pre-loaded clip) -> working -> results -> use and price -> outcome.
// The phone opens as a demo account, so who the customer is is known; the engine works out what is promoted from the
// clip and the optional words. /?scene=<scene_id> runs a rehearsed scene at once, for the stage.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ApiError,
  DEFAULT_OPTIONS,
  api,
  asCustomerKind,
  mediaUrl,
  tempoFromBeats,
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
import { FALLBACK_ACCOUNT, fetchAccounts, fetchScenes, readMatchMeta, type Account, type Scene } from './contracts'
import './flow.css'
import {
  briefOf,
  fromModel,
  isFinished,
  readStoredAccountId,
  sceneIdFromUrl,
  storeAccountId,
  type AccountsState,
  type Run,
  type SongView,
  type Source,
} from './model'
import StartScreen from './StartScreen'
import BriefScreen from './BriefScreen'
import WorkingScreen from './WorkingScreen'
import ResultsScreen from './ResultsScreen'
import UseScreen from './UseScreen'
import OutcomeScreen from './OutcomeScreen'
import AppBar from './AppBar'

type Step = 'start' | 'brief' | 'working' | 'results' | 'use' | 'outcome'

/** Where each screen sits in the four steps the app bar shows. */
const STEP_INDEX: Record<Step, number> = { start: 0, brief: 1, working: 1, results: 2, use: 3, outcome: 3 }

const POLL_MS = 700
const EXPLAIN_POLL_MS = 800
const EXPLAIN_GIVE_UP_MS = 30_000

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
const nowIso = () => new Date().toISOString()

function messageOf(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof TypeError) return 'Serverul nu răspunde. Verifică legătura.'
  if (e instanceof SyntaxError) return 'Serverul a trimis un răspuns pe care nu îl putem citi.'
  if (e instanceof Error && e.message) return e.message
  return 'Eroare necunoscută'
}

function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

/** The candidates of a match answer the screens can use (best first, at most three); malformed ones are dropped. */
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
    out.push({
      ...(c as unknown as RenderedCandidate),
      song_id: songId,
      job_id: jobId,
      score: isNum(c.score) ? c.score : 0,
      reasons: Array.isArray(c.reasons) ? c.reasons.filter((r): r is string => typeof r === 'string' && r.trim() !== '') : [],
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

/** The account to open as: the preferred one when the list has it, else the server's default, else the first. */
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
  }
}

/** "doza_de_suc.mp4" and "doza_de_suc" name the same pre-loaded clip. */
const stem = (name: string) => name.replace(/\.[^./]+$/, '')

export default function CustomerFlow() {
  const [step, setStep] = useState<Step>('start')
  const [account, setAccount] = useState<Account | null>(null)
  const [accounts, setAccounts] = useState<AccountsState>({ state: 'loading', list: [] })
  const [words, setWords] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [sceneLoading, setSceneLoading] = useState(() => sceneIdFromUrl() !== null)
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
  const [use, setUse] = useState<SaleUse>({ platforms: ['tiktok'], paid: false, territory: 'RO', videos: 1, months: 12 })
  const [customerName, setCustomerName] = useState('')
  const [sale, setSale] = useState<Sale | null>(null)
  const runAbort = useRef<AbortController | null>(null)
  /** When the current flow started (file chosen, clip submitted, scene started); a retry keeps it. */
  const flowStart = useRef<{ source: Source; at: string } | null>(null)
  const resultsShownFor = useRef<Source | null>(null)
  const draftPosted = useRef(new Set<string>())
  const booted = useRef(false)

  const activeAccount = account ?? FALLBACK_ACCOUNT

  // Options, catalogue and pre-loaded clips: the screens work with defaults while these load.
  useEffect(() => {
    const ac = new AbortController()
    api.options(ac.signal).then((o) => {
      setOptions(o)
      if (o.defaults) setUse((u) => ({ ...u, ...o.defaults }))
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

  useEffect(() => () => runAbort.current?.abort(), [])

  // ---- the demo account ----

  const chooseAccount = useCallback((a: Account, remember: boolean) => {
    setAccount(a)
    setCustomerName(a.name)
    if (remember) storeAccountId(a.account_id)
  }, [])

  /** Loads the accounts; when they cannot be loaded the list is the built-in account, so nothing waits on it. */
  const loadAccounts = useCallback(async (): Promise<{ list: Account[]; defaultId: string; ok: boolean }> => {
    setAccounts((s) => ({ ...s, state: 'loading', error: undefined }))
    try {
      const { accounts: list, defaultId } = await fetchAccounts()
      const safe = list.length ? list : [FALLBACK_ACCOUNT]
      setAccounts({ state: 'ready', list: safe })
      return { list: safe, defaultId, ok: true }
    } catch (e) {
      setAccounts({ state: 'error', list: [FALLBACK_ACCOUNT], error: messageOf(e) })
      return { list: [FALLBACK_ACCOUNT], defaultId: FALLBACK_ACCOUNT.account_id, ok: false }
    }
  }, [])

  const retryAccounts = useCallback(() => {
    void loadAccounts().then(({ list, defaultId, ok }) => {
      if (ok) chooseAccount(pickAccount(list, defaultId, account?.account_id ?? readStoredAccountId()), false)
    })
  }, [loadAccounts, chooseAccount, account])

  // ---- a run: upload (for a filmed clip), then match and render together ----

  const start = useCallback(async (source: Source, who: Account) => {
    runAbort.current?.abort()
    const ac = new AbortController()
    runAbort.current = ac
    if (flowStart.current?.source !== source) {
      const at = nowIso()
      flowStart.current = { source, at }
      postStage({ type: 'flow_started', at })
    }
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
      candidates: [],
      jobs: {},
      startedAt: Date.now(),
      explainId: null,
      explain: null,
      meta: null,
      clipUrl: null,
    })
    setStep('working')
    try {
      let clipId: string | null = null
      if (source.type === 'clip') {
        const up = await api.uploadClip(
          source.file,
          (p) => setRun((r) => (r && r.source === source ? { ...r, upload: p } : r)),
          ac.signal,
        )
        clipId = isObj(up) && typeof up.clip_id === 'string' && up.clip_id ? up.clip_id : null
        if (!clipId) throw new ApiError(200, 'Serverul nu a confirmat clipul încărcat. Încearcă din nou.', up)
        setRun((r) => (r && r.source === source ? { ...r, phase: 'matching' } : r))
      }
      // No category is sent: the engine works it out from the clip and the words. A scene sends its own body.
      const body: MatchAndRenderRequest =
        source.type === 'preloaded' && source.request
          ? source.request
          : {
              brief: briefOf(source) || null,
              clip_id: clipId,
              preloaded: source.type === 'preloaded' ? source.clipId : null,
              customer_kind: asCustomerKind(who.customer_kind),
              category: null,
            }
      const res: unknown = await api.matchAndRender(body, ac.signal)
      if (ac.signal.aborted) return
      const meta = readMatchMeta(res)
      const candidates = readCandidates(res)
      const rawClip = isObj(res) && typeof res.clip_url === 'string' && res.clip_url ? res.clip_url : null
      const clipUrl = rawClip ? mediaUrl(rawClip) : null
      setCategory(meta.categoryUsed ?? 'other')
      if (!candidates.length) {
        setRun((r) =>
          r && r.source === source
            ? { ...r, meta, clipUrl, phase: 'failed', error: 'Nu am găsit nicio piesă potrivită în catalog pentru acest clip.' }
            : r,
        )
        return
      }
      const explainId = isObj(res) && typeof res.explain_id === 'string' && res.explain_id ? res.explain_id : null
      setRun((r) =>
        r && r.source === source
          ? {
              ...r,
              meta,
              clipUrl,
              phase: 'rendering',
              candidates,
              explainId,
              explain: explainId ? { explain_id: explainId, status: 'running' } : null,
            }
          : r,
      )
    } catch (e) {
      if (isAbort(e) || ac.signal.aborted) return
      setRun((r) => (r && r.source === source ? { ...r, phase: 'failed', error: messageOf(e) } : r))
    }
  }, [])

  // ---- first load: the account, and a rehearsed scene when the address asks for one ----

  useEffect(() => {
    if (booted.current) return // StrictMode runs mount effects twice in development; a scene must start once
    booted.current = true
    const sceneId = sceneIdFromUrl()
    void (async () => {
      const { list, defaultId, ok } = await loadAccounts()
      const stored = readStoredAccountId()
      // The accounts file may have changed between rehearsals: drop an id the server no longer has.
      if (ok && stored && !list.some((a) => a.account_id === stored)) storeAccountId(null)
      const usual = pickAccount(list, defaultId, stored)
      if (!sceneId) {
        chooseAccount(usual, false)
        return
      }
      const stop = (text: string) => {
        chooseAccount(usual, false)
        setNotice(text)
        setSceneLoading(false)
      }
      let scene: Scene | undefined
      try {
        scene = (await fetchScenes()).find((s) => s.scene_id === sceneId)
      } catch (e) {
        stop(`Nu am putut încărca scena „${sceneId}”. ${messageOf(e)}`)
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
      // A scene's account is for that run only: the next start goes back to the account the presenter chose.
      chooseAccount(who, false)
      // A scene may set part of the use (a paid, worldwide campaign): the price screen opens with it.
      if (sc.use) setUse((u) => ({ ...u, ...(sc.use as Partial<SaleUse>) }))
      setSceneLoading(false)
      void start(sceneSource(sc, who), who)
      // The scene runs once: drop ?scene from the address so a reload opens the start screen.
      try {
        const u = new URL(window.location.href)
        u.searchParams.delete('scene')
        window.history.replaceState(window.history.state, '', u.pathname + u.search + u.hash)
      } catch {
        // The address stays as it is.
      }
    })()
  }, [loadAccounts, chooseAccount, start])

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
      setRun((r) => (r && r.explainId === explainId ? { ...r, explain: e } : r))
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
        tier: text(cat?.tier),
        duration: isNum(catDuration) && catDuration > 0 ? catDuration : null,
      }
    })
  }, [run, catalogue])

  // First finished render: select it and leave the working screen.
  const firstDone = songs.find((s) => s.job?.status === 'done' && !refused[s.candidate.song_id])
  const allFinished = songs.length > 0 && songs.every((s) => isFinished(s.job))
  useEffect(() => {
    if (step !== 'working' || run?.phase !== 'rendering') return
    if (firstDone || allFinished) {
      if (!userPicked) setSelected((firstDone ?? songs[0])?.candidate.song_id ?? null)
      setStep('results')
    }
  }, [step, run?.phase, firstDone, allFinished, songs, userPicked])

  // While the user has not picked, follow the first finished render.
  useEffect(() => {
    if (step === 'results' && !userPicked && firstDone && selected !== firstDone.candidate.song_id) {
      const current = songs.find((s) => s.candidate.song_id === selected)
      if (!current || current.job?.status !== 'done') setSelected(firstDone.candidate.song_id)
    }
  }, [step, userPicked, firstDone, selected, songs])

  // The stage page hears when the results first appear for a run.
  const runSource = run?.source ?? null
  useEffect(() => {
    if (step !== 'results' || !runSource || resultsShownFor.current === runSource) return
    resultsShownFor.current = runSource
    postStage({ type: 'results_shown', at: nowIso() })
  }, [step, runSource])

  // The customer's own clip with its own sound: a local URL for a filmed clip, released when the run goes.
  const ownFile = run?.source.type === 'clip' ? run.source.file : null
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
    if (run.source.type === 'clip') return ownClipUrl
    const name = stem(run.source.clipId)
    const listed = name ? preloaded.clips.find((c) => stem(c.clip_id) === name)?.video_url : undefined
    return run.clipUrl ?? listed ?? null
  }, [run, ownClipUrl, preloaded.clips])

  const reset = useCallback(() => {
    runAbort.current?.abort()
    flowStart.current = null
    resultsShownFor.current = null
    setRun(null)
    setSale(null)
    setSelected(null)
    setUserPicked(false)
    setRefused({})
    setCategory(null)
    setWords('')
    setNotice(null)
    setBriefFallback(false)
    setStep('start')
    postStage({ type: 'reset', at: nowIso() })
  }, [])

  // ---- the sale ----

  const selectedSong = songs.find((s) => s.candidate.song_id === selected) ?? null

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
    async (signal: AbortSignal): Promise<void> => {
      if (!selectedSong) return
      const created = await api.createSale(
        {
          customer_kind: asCustomerKind(activeAccount.customer_kind),
          customer_name: customerName.trim() || activeAccount.name,
          category: category ?? 'other',
          song_id: selectedSong.candidate.song_id,
          use,
          video_path: selectedSong.job?.video_path ?? null,
          job_id: selectedSong.candidate.job_id,
          flow_started_at: flowStart.current?.at ?? (run ? new Date(run.startedAt).toISOString() : null),
        },
        signal,
      )
      if (!isObj(created) || typeof created.sale_id !== 'string') {
        throw new ApiError(200, 'Serverul nu a confirmat cererea. Încearcă din nou.', created)
      }
      setSale(created)
      postStage({ type: 'sale_created', at: nowIso(), sale_id: created.sale_id, status: String(created.status ?? '') })
      noteSale(created)
      setStep('outcome')
    },
    [selectedSong, activeAccount, customerName, category, use, run, noteSale],
  )

  // The outcome screen polls a waiting sale and hands over the newer copy.
  const onSaleUpdate = useCallback(
    (s: Sale) => {
      if (!isObj(s) || typeof s.sale_id !== 'string') return
      if (sale && s.sale_id !== sale.sale_id) return
      setSale(s)
      noteSale(s)
    },
    [sale, noteSale],
  )

  const pickAnother = useCallback(() => {
    const next = songs.find(
      (s) => s.candidate.song_id !== sale?.song_id && !refused[s.candidate.song_id] && s.job?.status === 'done',
    )
    setSelected(next?.candidate.song_id ?? null)
    setUserPicked(true)
    setSale(null)
    setStep('results')
  }, [songs, sale, refused])

  const meta = run?.meta ?? null
  const categoryLabel = useMemo(() => {
    if (!category) return ''
    const detected = meta?.detected ?? null
    return (
      options.categories.find((c) => c.value === category)?.label ??
      (detected && detected.id === category ? detected.label : null) ??
      DEFAULT_OPTIONS.categories.find((c) => c.value === category)?.label ??
      category
    )
  }, [category, options.categories, meta])

  const kind = asCustomerKind(activeAccount.customer_kind)

  return (
    <div className="flow">
      <AppBar current={STEP_INDEX[step]} onHome={reset} />
      {step === 'start' && sceneLoading && (
        <main className="screen" aria-busy="true">
          <header className="intro">
            <h1>Pregătim scena</h1>
            <p className="lead" role="status">
              Încărcăm scena din repetiție: contul și clipul ei.
            </p>
          </header>
        </main>
      )}
      {step === 'start' && !sceneLoading && (
        <StartScreen
          account={account}
          accounts={accounts}
          onAccount={(a) => chooseAccount(a, true)}
          onRetryAccounts={retryAccounts}
          words={words}
          onWords={setWords}
          notice={notice}
          onFile={(file) => void start({ type: 'clip', file, brief: words.trim() || undefined }, activeAccount)}
          onPreloaded={() => {
            setBriefFallback(false)
            setStep('brief')
          }}
        />
      )}
      {step === 'brief' && (
        <BriefScreen
          fallback={briefFallback}
          preloaded={preloaded}
          initialBrief={words}
          onRetryClips={loadPreloaded}
          onBack={() => setStep(briefFallback && run && run.candidates.length > 0 ? 'results' : 'start')}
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
            setStep('brief')
          }}
          onCancel={reset}
        />
      )}
      {step === 'results' && run && (
        <ResultsScreen
          songs={songs}
          explain={run.explain}
          hasBrief={briefOf(run.source) !== ''}
          selected={selected}
          refused={refused}
          userPicked={userPicked}
          onSelect={(id) => {
            setSelected(id)
            setUserPicked(true)
          }}
          onChoose={() => setStep('use')}
          onPreloaded={() => {
            setBriefFallback(true)
            setStep('brief')
          }}
          onRestart={reset}
          meta={meta}
          category={category}
          categories={options.categories}
          onCategory={(id: string) => setCategory(id)}
          clipUrl={clipUrl}
        />
      )}
      {step === 'use' && selectedSong && category && (
        <UseScreen
          song={selectedSong}
          kind={kind}
          category={category}
          categoryLabel={categoryLabel}
          options={options}
          use={use}
          onUse={setUse}
          customerName={customerName}
          onCustomerName={setCustomerName}
          onBack={() => setStep('results')}
          onSubmit={submitSale}
        />
      )}
      {step === 'outcome' && sale && (
        <OutcomeScreen
          sale={sale}
          song={songs.find((s) => s.candidate.song_id === sale.song_id) ?? null}
          categoryLabel={categoryLabel}
          hasOther={songs.some((s) => s.candidate.song_id !== sale.song_id && !refused[s.candidate.song_id])}
          onPickAnother={pickAnother}
          onRestart={reset}
          onSale={onSaleUpdate}
        />
      )}
    </div>
  )
}
