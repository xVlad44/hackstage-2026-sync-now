// The projector page: the customer's phone flow on the left, the label's console on the right, and one strip
// above them with the stopwatch, today's counters and the rehearsed scenes. Built for 1920 x 1080, holds at
// 1440 x 900, stacks (and scrolls) on anything smaller.
//
// The stopwatch listens to the flow in the left frame (stageChannel). A visitor who films on a real phone posts
// nothing here, so the page also reads the newest sale from the API and shows the server's measurement.

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { isMock } from '../api'
import { listenStage, type StageEvent } from '../stageChannel'
import { fetchScenes, type Scene } from '../customer/contracts'
import {
  StageHttpError,
  countOf,
  fetchNewestSale,
  fetchToday,
  formatDuration,
  sceneFlowUrl,
  withMock,
  type NewestSale,
  type Today,
} from './stageApi'
import './stage.css'

const SALE_POLL_MS = 2000
const TODAY_POLL_MS = 5000
const FLIGHT_MS = 4600
/** The frame's own sale can reach the API a moment before its event: an unknown sale must be seen this long. */
const RACE_GRACE_MS = 1500
/** A reset this soon after a scene was launched is the frame loading the scene, not someone starting over. */
const RESET_KEEPS_SCENE_MS = 8000

// ---------- the stopwatch ----------

type Step = 'filming' | 'choosing' | 'waiting'

type Watch =
  | { kind: 'idle' }
  | { kind: 'running'; startedAt: number; step: Step; waitingSaleId: string | null }
  | { kind: 'done'; seconds: number | null; decimals: 0 | 1; by: 'server' | 'here'; origin: 'frame' | 'other' }
  | { kind: 'nodraft'; reason: 'refused' | 'lead'; afterSeconds: number | null }

function startOf(at: unknown, now: number): number {
  const t = typeof at === 'string' ? Date.parse(at) : NaN
  if (!Number.isFinite(t) || t > now + 5000 || t < now - 6 * 3600_000) return now
  return t
}

function elapsed(w: Watch, now: number): number | null {
  return w.kind === 'running' ? Math.max(0, (now - w.startedAt) / 1000) : null
}

function serverSeconds(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : null
}

function decimalsOf(seconds: number): 0 | 1 {
  return Number.isInteger(seconds) ? 0 : 1
}

function onEvent(prev: Watch, e: StageEvent, now: number): Watch {
  switch (e.type) {
    case 'reset':
      return { kind: 'idle' }
    case 'flow_started':
      return { kind: 'running', startedAt: startOf(e.at, now), step: 'filming', waitingSaleId: null }
    case 'results_shown':
      return prev.kind === 'running' ? { ...prev, step: 'choosing' } : prev
    case 'sale_created': {
      const secs = elapsed(prev, now)
      if (e.status === 'refused') return { kind: 'nodraft', reason: 'refused', afterSeconds: secs }
      if (e.status === 'lead') return { kind: 'nodraft', reason: 'lead', afterSeconds: secs }
      if (e.status === 'pending_approval') {
        return prev.kind === 'running' ? { ...prev, step: 'waiting', waitingSaleId: e.sale_id } : prev
      }
      // An instant draft: stop now; the draft_issued event that follows brings the server's own number.
      if (e.status === 'draft_issued' && secs !== null) return { kind: 'done', seconds: secs, decimals: 1, by: 'here', origin: 'frame' }
      return prev
    }
    case 'draft_issued': {
      const server = serverSeconds(e.seconds)
      if (server !== null) return { kind: 'done', seconds: server, decimals: decimalsOf(server), by: 'server', origin: 'frame' }
      const secs = elapsed(prev, now)
      if (secs !== null) return { kind: 'done', seconds: secs, decimals: 1, by: 'here', origin: 'frame' }
      if (prev.kind === 'done' && prev.origin === 'frame') return prev
      return { kind: 'done', seconds: null, decimals: 0, by: 'here', origin: 'frame' }
    }
    default:
      return prev
  }
}

function flightText(status: string): string {
  switch (status) {
    case 'draft_issued':
      return 'Cerere nouă · draft emis'
    case 'pending_approval':
      return 'Cerere nouă · așteaptă acord'
    case 'refused':
      return 'Cerere nouă · refuzată de reguli'
    case 'lead':
      return 'Cerere nouă · pentru echipa de parteneriate'
    default:
      return 'Cerere nouă'
  }
}

/** A time in the display font. Digits sit in fixed cells, so a ticking value never shifts sideways. */
function BigTime({ text, className }: { text: string; className: string }) {
  const parts = text.split(/(\d+(?:,\d+)?)/).filter((p) => p !== '')
  return (
    <span className={className}>
      <span className="visually-hidden">{text}</span>
      <span aria-hidden="true">
        {parts.map((p, i) =>
          /^\d/.test(p) ? (
            <span key={i}>
              {[...p].map((c, j) => (
                <span key={j} className={c === ',' ? 'st-time__sep' : 'st-time__d'}>
                  {c}
                </span>
              ))}
            </span>
          ) : (
            <span key={i} className="st-time__u">
              {p}
            </span>
          ),
        )}
      </span>
    </span>
  )
}

function Ticking({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 100)
    return () => window.clearInterval(id)
  }, [])
  return <BigTime className="st-time" text={formatDuration((now - startedAt) / 1000, 1)} />
}

function statusOf(w: Watch): { tone: string; text: string } {
  switch (w.kind) {
    case 'idle':
      return { tone: 'tone-idle', text: 'Așteaptă filmarea' }
    case 'running':
      if (w.step === 'waiting') return { tone: 'tone-busy', text: 'Așteaptă acordul casei de discuri' }
      if (w.step === 'choosing') return { tone: 'tone-busy', text: 'În curs: clientul alege piesa' }
      return { tone: 'tone-busy', text: 'În curs: filmare și potrivire' }
    case 'done':
      return { tone: 'tone-ok', text: 'Draft emis' }
    case 'nodraft':
      return w.reason === 'refused'
        ? { tone: 'tone-accent', text: 'Fără draft: refuzată de regulile artistului' }
        : { tone: 'tone-accent', text: 'Fără draft: pregătită pentru echipa de parteneriate' }
  }
}

function sourceOf(w: Watch): string | null {
  if (w.kind === 'done') {
    if (w.seconds === null) return 'timp nemăsurat'
    if (w.by === 'here') return 'cronometrat pe acest ecran'
    return w.origin === 'other' ? 'măsurat de server, cerere de pe alt dispozitiv' : 'măsurat de server'
  }
  if (w.kind === 'nodraft' && w.afterSeconds !== null) return `răspuns după ${formatDuration(w.afterSeconds, 1)}`
  return null
}

function finalWords(w: Watch, pinned: boolean): string {
  if (w.kind === 'done') {
    const saved = pinned ? ', rulare salvată din repetiție' : ''
    if (w.seconds === null) return `Draft emis, timp nemăsurat${saved}.`
    return `Draft emis după ${formatDuration(w.seconds, w.decimals)}, ${sourceOf(w) ?? ''}${saved}.`
  }
  if (w.kind === 'nodraft') return `${statusOf(w).text}.`
  return ''
}

function WatchBlock({ watch, pinned }: { watch: Watch; pinned: boolean }) {
  const st = statusOf(watch)
  const source = sourceOf(watch)
  let value: ReactNode
  if (watch.kind === 'running') value = <Ticking key={watch.startedAt} startedAt={watch.startedAt} />
  else if (watch.kind === 'idle') value = <BigTime className="st-time is-muted" text={formatDuration(0, 1)} />
  else if (watch.kind === 'nodraft') value = <span className="st-time st-time--word">Fără draft</span>
  else if (watch.seconds === null) value = <span className="st-time is-muted">—</span>
  else value = <BigTime className="st-time" text={formatDuration(watch.seconds, watch.decimals)} />

  return (
    <div className="st-watch">
      <h2 className="st-zone-label">De la filmare la draft</h2>
      <div className="st-watch__row">
        {value}
        {pinned && (
          <span className="status tone-accent st-pin">
            <span className="dot" aria-hidden="true" />
            rulare salvată din repetiție
          </span>
        )}
      </div>
      <div className="st-watch__meta">
        <span className={`status ${st.tone}`}>
          <span className="dot" aria-hidden="true" />
          {st.text}
        </span>
        {source && <span className="st-source">{source}</span>}
      </div>
      <p className="visually-hidden" aria-live="polite">
        {finalWords(watch, pinned)}
      </p>
    </div>
  )
}

// ---------- today's counters ----------

type TodayState = {
  data: Today | null
  status: 'mock' | 'loading' | 'ok' | 'missing' | 'error'
  message: string | null
}

/** A count or a time: the numbers in the display font, the words that carry the unit smaller. */
function Counter({ label, text, sub, empty }: { label: string; text: string | null; sub: string; empty: boolean }) {
  const parts = text === null ? [] : text.split(/(\d+(?:,\d+)?)/).filter((p) => p !== '')
  return (
    <div className="st-counter">
      <h3 className="st-counter__label">{label}</h3>
      <p className={`st-counter__value${empty || text === null ? ' is-empty' : ''}`}>
        {text === null
          ? '—'
          : parts.map((p, i) =>
              /^\d/.test(p) ? (
                <span key={i}>{p}</span>
              ) : (
                <span key={i} className="st-counter__unit">
                  {p}
                </span>
              ),
            )}
      </p>
      <p className="st-counter__sub">{sub}</p>
    </div>
  )
}

function Counters({ state, onRetry }: { state: TodayState; onRetry: () => void }) {
  const t = state.data
  const why =
    state.status === 'mock'
      ? 'fără server în modul de probă'
      : state.status === 'missing'
        ? 'indisponibil încă'
        : state.status === 'loading'
          ? 'citim cifrele zilei'
          : state.status === 'error' && !t
            ? 'nu se poate citi acum'
            : null
  const shown = t && (state.status === 'ok' || state.status === 'error') ? t : null

  let requests = <Counter label="Cereri la masa noastră, azi" text={null} sub={why ?? ''} empty />
  let median = <Counter label="Timp median până la draft" text={null} sub={why ?? ''} empty />
  let refused = <Counter label="Refuzate de reguli" text={null} sub={why ?? ''} empty />

  if (shown) {
    const r = shown.requests
    const w = shown.waiting
    requests = (
      <Counter
        label="Cereri la masa noastră, azi"
        text={r === null ? null : countOf(r, 'cerere', 'cereri')}
        sub={
          r === null
            ? 'lipsește din răspuns'
            : w === null
              ? 'de la miezul nopții'
              : w === 0
                ? 'niciuna nu așteaptă acord'
                : `${countOf(w, 'cerere așteaptă', 'cereri așteaptă')} acord`
        }
        empty={false}
      />
    )
    const m = shown.medianSecondsToDraft
    const n = shown.measuredDrafts
    median = (
      <Counter
        label="Timp median până la draft"
        text={m === null ? null : formatDuration(m, decimalsOf(m))}
        sub={
          m === null
            ? 'niciun draft măsurat azi'
            : n === null
              ? 'măsurat de server'
              : `din ${countOf(n, 'draft măsurat', 'drafturi măsurate')}`
        }
        empty={false}
      />
    )
    const f = shown.refusedByRules
    refused = (
      <Counter
        label="Refuzate de reguli"
        text={f === null ? null : countOf(f, 'cerere', 'cereri')}
        sub={f === null ? 'lipsește din răspuns' : 'pe loc, de regulile artiștilor'}
        empty={false}
      />
    )
  }

  return (
    <section className="st-counters" aria-labelledby="st-counters-label">
      <h2 className="visually-hidden" id="st-counters-label">
        Cifrele zilei
      </h2>
      {requests}
      {median}
      {refused}
      {state.status === 'error' && (
        <div className="st-counters__note">
          <span>{t ? 'Cifrele nu s-au putut reîmprospăta.' : (state.message ?? 'Cifrele nu se pot citi.')}</span>
          <button type="button" className="chip st-small-btn" onClick={onRetry}>
            Încearcă din nou
          </button>
        </div>
      )}
    </section>
  )
}

// ---------- scenes ----------

type ScenesState = { kind: 'mock' } | { kind: 'loading' } | { kind: 'ok'; scenes: Scene[] } | { kind: 'error'; message: string }

function RestartIcon() {
  return (
    <svg className="st-icon" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
      <path
        d="M4 12a8 8 0 1 0 2.4-5.7M4 4v4.5h4.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function CheckIcon() {
  return (
    <svg className="st-icon" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
      <path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function ScenesBlock({
  state,
  activeId,
  onLaunch,
  onRestart,
  onRetry,
}: {
  state: ScenesState
  activeId: string | null
  onLaunch: (s: Scene) => void
  onRestart: () => void
  onRetry: () => void
}) {
  const restart = (
    <button type="button" className="chip st-restart" onClick={onRestart}>
      <RestartIcon />
      De la capăt
    </button>
  )
  let body: ReactNode
  if (state.kind === 'mock') {
    body = (
      <div className="st-scene-row">
        <p className="st-note">Fără scene în modul de probă.</p>
        {restart}
      </div>
    )
  } else if (state.kind === 'loading') {
    body = (
      <div className="st-scene-row">
        <p className="st-note" role="status">
          Citim scenele repetate
        </p>
        {restart}
      </div>
    )
  } else if (state.kind === 'error') {
    body = (
      <div className="st-scene-row">
        <p className="st-note">Scenele nu se pot citi. {state.message}</p>
        <button type="button" className="chip st-small-btn" onClick={onRetry}>
          Încearcă din nou
        </button>
        {restart}
      </div>
    )
  } else if (!state.scenes.length) {
    body = (
      <div className="st-scene-row">
        <p className="st-note">Nicio scenă repetată pe server.</p>
        {restart}
      </div>
    )
  } else {
    body = (
      <div className="st-scene-row" role="group" aria-labelledby="st-scenes-label">
        {state.scenes.map((s, i) => {
          const on = s.scene_id === activeId
          const whyId = `st-why-${i}`
          return (
            <button
              key={s.scene_id}
              type="button"
              className={`chip st-scene${on ? ' is-on' : ''}`}
              aria-pressed={on}
              disabled={!s.ready}
              aria-describedby={s.ready ? undefined : whyId}
              title={s.ready ? undefined : s.problems.join(' ')}
              onClick={() => onLaunch(s)}
            >
              <span className="st-scene__label">
                {on && <CheckIcon />}
                {s.label}
              </span>
              {!s.ready && (
                <span className="st-scene__why" id={whyId}>
                  Nu e gata: {s.problems[0] ?? 'serverul nu spune de ce'}
                </span>
              )}
            </button>
          )
        })}
        {restart}
      </div>
    )
  }
  return (
    <section className="st-scenes" aria-labelledby="st-scenes-label">
      <h2 className="st-zone-label" id="st-scenes-label">
        Scene repetate
      </h2>
      {body}
    </section>
  )
}

// ---------- the page ----------

function messageOf(e: unknown): string {
  if (e instanceof Error && e.message) return e.message
  return 'Eroare necunoscută.'
}

export default function StagePage() {
  const mock = isMock()
  const [watch, setWatch] = useState<Watch>({ kind: 'idle' })
  const [frameSrc, setFrameSrc] = useState(() => withMock('/'))
  const [frameKey, setFrameKey] = useState(0)
  const [launched, setLaunched] = useState<{ scene: Scene; at: number } | null>(null)
  const [flight, setFlight] = useState<{ id: number; text: string } | null>(null)
  const [today, setToday] = useState<TodayState>(() =>
    mock ? { data: null, status: 'mock', message: null } : { data: null, status: 'loading', message: null },
  )
  const [todayAttempt, setTodayAttempt] = useState(0)
  const [scenes, setScenes] = useState<ScenesState>(() => (mock ? { kind: 'mock' } : { kind: 'loading' }))
  const [scenesAttempt, setScenesAttempt] = useState(0)

  const watchRef = useRef(watch)
  const launchedRef = useRef(launched)
  const localSales = useRef(new Set<string>())
  const flightSeq = useRef(0)
  const autoLaunched = useRef(false)

  useEffect(() => {
    watchRef.current = watch
  }, [watch])
  useEffect(() => {
    launchedRef.current = launched
  }, [launched])

  useEffect(() => {
    const prev = document.title
    document.title = 'SYNC NOW · scenă'
    return () => {
      document.title = prev
    }
  }, [])

  // What the flow in the left frame says.
  useEffect(() => {
    const timers: number[] = []
    const stop = listenStage((e) => {
      const now = Date.now()
      if ((e.type === 'sale_created' || e.type === 'draft_issued') && typeof e.sale_id === 'string') {
        localSales.current.add(e.sale_id)
      }
      if (e.type === 'reset') {
        const l = launchedRef.current
        if (l && now - l.at > RESET_KEEPS_SCENE_MS) setLaunched(null)
      }
      if (e.type === 'sale_created') {
        const id = ++flightSeq.current
        setFlight({ id, text: flightText(typeof e.status === 'string' ? e.status : '') })
        timers.push(window.setTimeout(() => setFlight((f) => (f && f.id === id ? null : f)), FLIGHT_MS))
      }
      setWatch((prev) => onEvent(prev, e, now))
    })
    return () => {
      stop()
      timers.forEach((t) => window.clearTimeout(t))
    }
  }, [])

  // A visitor on their own phone posts nothing here: read the newest sale and show the server's measurement.
  useEffect(() => {
    if (mock) return
    let alive = true
    let timer: number | undefined
    const ctrl = new AbortController()
    let baselined = false
    let lastKey: string | null = null
    let pending: { key: string; since: number } | null = null

    const handle = (s: NewestSale | null) => {
      const key = s && !s.seed ? `${s.saleId}|${s.secondsToDraft ?? '-'}` : null
      if (!baselined) {
        // Whatever was there when the page opened is history, not this run.
        baselined = true
        lastKey = key
        return
      }
      if (!s || s.seed || key === null || key === lastKey) return
      const w = watchRef.current
      if (localSales.current.has(s.saleId)) {
        lastKey = key
        // The frame's request waited for the label and has now been approved in the console.
        if (w.kind === 'running' && w.waitingSaleId === s.saleId && s.secondsToDraft !== null) {
          setWatch({ kind: 'done', seconds: s.secondsToDraft, decimals: decimalsOf(s.secondsToDraft), by: 'server', origin: 'frame' })
        }
        return
      }
      if (s.secondsToDraft === null) {
        lastKey = key
        return
      }
      if (w.kind === 'running') {
        const now = Date.now()
        if (!pending || pending.key !== key) {
          pending = { key, since: now }
          return
        }
        if (now - pending.since < RACE_GRACE_MS) return
      }
      pending = null
      lastKey = key
      setWatch({ kind: 'done', seconds: s.secondsToDraft, decimals: decimalsOf(s.secondsToDraft), by: 'server', origin: 'other' })
    }

    const tick = async () => {
      try {
        const s = await fetchNewestSale(ctrl.signal)
        if (alive) handle(s)
      } catch {
        // Only a fallback: try again on the next look.
      }
      if (alive) timer = window.setTimeout(tick, SALE_POLL_MS)
    }
    void tick()
    return () => {
      alive = false
      ctrl.abort()
      window.clearTimeout(timer)
    }
  }, [mock])

  // Today's counters, every 5 seconds.
  useEffect(() => {
    if (mock) return
    let alive = true
    let timer: number | undefined
    const ctrl = new AbortController()
    const tick = async () => {
      try {
        const data = await fetchToday(ctrl.signal)
        if (alive) setToday({ data, status: 'ok', message: null })
      } catch (e) {
        if (!alive) return
        if (e instanceof StageHttpError && e.status === 404) setToday({ data: null, status: 'missing', message: null })
        else setToday((p) => ({ data: p.data, status: 'error', message: messageOf(e) }))
      }
      if (alive) timer = window.setTimeout(tick, TODAY_POLL_MS)
    }
    void tick()
    return () => {
      alive = false
      ctrl.abort()
      window.clearTimeout(timer)
    }
  }, [mock, todayAttempt])

  // The rehearsed scenes.
  useEffect(() => {
    if (mock) return
    let alive = true
    const ctrl = new AbortController()
    setScenes({ kind: 'loading' })
    fetchScenes(ctrl.signal)
      .then((list) => {
        if (alive) setScenes({ kind: 'ok', scenes: list })
      })
      .catch((e: unknown) => {
        if (alive && !(e instanceof DOMException && e.name === 'AbortError')) setScenes({ kind: 'error', message: messageOf(e) })
      })
    return () => {
      alive = false
      ctrl.abort()
    }
  }, [mock, scenesAttempt])

  const launch = useCallback((scene: Scene) => {
    if (!scene.ready) return
    const now = Date.now()
    setFrameSrc(sceneFlowUrl(scene.scene_id, now))
    setLaunched({ scene, at: now })
    setWatch({ kind: 'idle' })
  }, [])

  const restart = useCallback(() => {
    setFrameSrc(withMock('/'))
    setFrameKey((k) => k + 1)
    setLaunched(null)
    setWatch({ kind: 'idle' })
  }, [])

  // /stage?scene=<id> (from the team launcher) starts that scene once the list is in.
  useEffect(() => {
    if (autoLaunched.current || scenes.kind !== 'ok') return
    autoLaunched.current = true
    let wanted: string | null = null
    try {
      wanted = new URLSearchParams(window.location.search).get('scene')
    } catch {
      wanted = null
    }
    const scene = wanted ? scenes.scenes.find((s) => s.scene_id === wanted) : undefined
    if (scene && scene.ready) launch(scene)
  }, [scenes, launch])

  const fromFrame = watch.kind !== 'done' || watch.origin === 'frame'
  const pinned = !!launched && launched.scene.pinned && fromFrame

  return (
    <main className="st-stage">
      <h1 className="visually-hidden">SYNC NOW pe scenă: telefonul clientului și consola casei de discuri</h1>

      <div className="panel st-strip">
        <WatchBlock watch={watch} pinned={pinned} />
        <Counters state={today} onRetry={() => setTodayAttempt((n) => n + 1)} />
        <ScenesBlock
          state={scenes}
          activeId={launched ? launched.scene.scene_id : null}
          onLaunch={launch}
          onRestart={restart}
          onRetry={() => setScenesAttempt((n) => n + 1)}
        />
      </div>

      <div className="st-body">
        <section className="st-col st-col--phone" aria-label="Clientul, pe telefon">
          <p className="st-caption">
            <span>Clientul, pe telefon</span>
            {launched && (
              <span className="status tone-idle st-caption__scene">
                <span className="dot" aria-hidden="true" />
                Scena: {launched.scene.label}
              </span>
            )}
          </p>
          <div className="st-phone">
            <iframe
              key={frameKey}
              src={frameSrc}
              title="Fluxul clientului, pe telefon"
              allow="camera; microphone; autoplay; fullscreen"
            />
          </div>
        </section>

        <div className="st-gutter" aria-hidden="true">
          <span className="st-wire" />
          {flight && (
            <span key={flight.id} className="st-flight">
              {flight.text}
            </span>
          )}
        </div>

        <section className="st-col st-col--console" aria-label="Casa de discuri, în consolă">
          <p className="st-caption">
            <span>Casa de discuri, în consolă</span>
          </p>
          <div className="st-console">
            <iframe src={withMock('/console')} title="Consola casei de discuri" />
            {flight && <span key={`land-${flight.id}`} className="st-landed" aria-hidden="true" />}
          </div>
        </section>
      </div>
    </main>
  )
}
