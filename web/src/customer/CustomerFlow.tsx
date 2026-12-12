// The customer's phone flow: start -> (brief) -> working -> results -> use and price -> outcome.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ApiError,
  DEFAULT_OPTIONS,
  api,
  tempoFromBeats,
  type CatalogueSong,
  type CustomerKind,
  type ExplainResult,
  type Options,
  type PreloadedClip,
  type RenderResult,
  type RenderedCandidate,
  type Sale,
  type SaleUse,
} from '../api'
import './flow.css'
import { fromModel, isFinished, type Run, type SongView, type Source } from './model'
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

function messageOf(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof Error) return e.message
  return 'Eroare necunoscută'
}

function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

export default function CustomerFlow() {
  const [step, setStep] = useState<Step>('start')
  const [kind, setKind] = useState<CustomerKind | null>(null)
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

  // Options, catalogue and pre-loaded clips: the screens work with defaults while these load.
  useEffect(() => {
    const ac = new AbortController()
    api.options(ac.signal).then((o) => {
      setOptions(o)
      if (o.defaults) setUse((u) => ({ ...u, ...o.defaults }))
    }, () => undefined)
    api.catalogue(ac.signal).then((c) => setCatalogue(c.songs), () => undefined)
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

  // Start a run: upload (for a filmed clip), then match and render together.
  const start = useCallback(
    async (source: Source) => {
      if (!kind) return
      runAbort.current?.abort()
      const ac = new AbortController()
      runAbort.current = ac
      setSelected(null)
      setUserPicked(false)
      setRefused({})
      setSale(null)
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
          clipId = up.clip_id
          setRun((r) => (r && r.source === source ? { ...r, phase: 'matching' } : r))
        }
        const res = await api.matchAndRender(
          {
            brief: source.type === 'preloaded' && source.brief.trim() ? source.brief.trim() : null,
            clip_id: clipId,
            preloaded: source.type === 'preloaded' ? source.clipId : null,
            customer_kind: kind,
            category,
          },
          ac.signal,
        )
        const candidates = (res.candidates ?? []).slice(0, 3)
        if (!candidates.length) {
          setRun((r) =>
            r && r.source === source
              ? { ...r, phase: 'failed', error: 'Nu am găsit nicio piesă potrivită în catalog pentru acest clip.' }
              : r,
          )
          return
        }
        const explainId = typeof res.explain_id === 'string' && res.explain_id ? res.explain_id : null
        setRun((r) =>
          r && r.source === source
            ? {
                ...r,
                phase: 'rendering',
                candidates,
                explainId,
                explain: explainId ? { explain_id: explainId, status: 'running' } : null,
              }
            : r,
        )
      } catch (e) {
        if (isAbort(e)) return
        setRun((r) => (r && r.source === source ? { ...r, phase: 'failed', error: messageOf(e) } : r))
      }
    },
    [kind, category],
  )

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
      const fresh = results.filter((r): r is RenderResult => r !== null)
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
      if (res && res.status !== 'running') {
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
    const modelSongs = fromModel(run.explain) ? (run.explain.songs ?? []) : []
    return run.candidates.map((c) => {
      const cat = catalogue.find((s) => s.song_id === c.song_id)
      const extra = c as RenderedCandidate & { title?: string; artist?: string; tempo_bpm?: number }
      const said = modelSongs.find((s) => s.song_id === c.song_id)?.reason?.trim()
      return {
        candidate: c,
        title: extra.title ?? cat?.title ?? c.song_id,
        artist: extra.artist ?? cat?.artist ?? null,
        tempo: extra.tempo_bpm ?? cat?.tempo_bpm ?? tempoFromBeats(c.cut.beats),
        job: run.jobs[c.job_id] ?? null,
        modelReason: said || null,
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

  const reset = useCallback(() => {
    runAbort.current?.abort()
    setRun(null)
    setSale(null)
    setSelected(null)
    setRefused({})
    setStep('start')
  }, [])

  const selectedSong = songs.find((s) => s.candidate.song_id === selected) ?? null

  const submitSale = useCallback(
    async (signal: AbortSignal): Promise<void> => {
      if (!selectedSong || !kind || !category) return
      const created = await api.createSale(
        {
          customer_kind: kind,
          customer_name: customerName.trim(),
          category,
          song_id: selectedSong.candidate.song_id,
          use,
          video_path: selectedSong.job?.video_path ?? null,
          job_id: selectedSong.candidate.job_id,
        },
        signal,
      )
      setSale(created)
      if (created.status === 'refused') {
        setRefused((r) => ({ ...r, [created.song_id]: created.refusal_reason ?? 'regula artistului' }))
      }
      setStep('outcome')
    },
    [selectedSong, kind, category, customerName, use],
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

  const categoryLabel = options.categories.find((c) => c.value === category)?.label ?? category ?? ''

  return (
    <div className="flow">
      <AppBar current={STEP_INDEX[step]} onHome={reset} />
      {step === 'start' && (
        <StartScreen
          options={options}
          kind={kind}
          category={category}
          onKind={(k) => setKind(k as CustomerKind)}
          onCategory={setCategory}
          onFile={(file) => void start({ type: 'clip', file })}
          onBrief={() => {
            setBriefFallback(false)
            setStep('brief')
          }}
        />
      )}
      {step === 'brief' && (
        <BriefScreen
          fallback={briefFallback}
          preloaded={preloaded}
          onRetryClips={loadPreloaded}
          onBack={() => setStep(briefFallback && run && run.candidates.length > 0 ? 'results' : 'start')}
          onSubmit={(clipId, brief) => void start({ type: 'preloaded', clipId, brief })}
        />
      )}
      {step === 'working' && run && (
        <WorkingScreen
          run={run}
          songs={songs}
          onRetry={() => void start(run.source)}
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
          hasBrief={run.source.type === 'preloaded' && run.source.brief.trim() !== ''}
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
        />
      )}
      {step === 'use' && selectedSong && kind && category && (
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
        />
      )}
    </div>
  )
}
