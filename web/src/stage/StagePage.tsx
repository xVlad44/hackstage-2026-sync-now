// The projector page: the customer's phone flow on the left, the label's console on the right, and one strip
// above them with the stopwatch, the counters and the rehearsed scenes. Built for 1920 x 1080; below 960 px of
// window height the strip folds into one compact row so the frames keep a whole phone screen and the queue's
// buttons; stacks (and scrolls) on anything small.
//
// The stopwatch listens to the flow in the left frame (stageChannel) and follows the one request that flow made
// in this run (its sale_id): an event or the fallback poll of that sale moves it, nothing else may stop it. A
// visitor who films on a real phone posts nothing here, so while no run is going the page also reads the newest
// sale from the API and shows the server's measurement.

import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { isMock } from '../api'
import { listenStage, type StageEvent } from '../stageChannel'
import { fetchScenes, type Scene } from '../customer/contracts'
import {
  SAVED_RUN,
  StageHttpError,
  countOf,
  dropParam,
  fetchNewestSale,
  fetchSale,
  fetchToday,
  formatDuration,
  phoneUrl,
  readParam,
  sceneFlowUrl,
  sinceWords,
  withMock,
  type NewestSale,
  type SaleState,
  type Today,
} from './stageApi'
import './stage.css'

const SALE_POLL_MS = 2000
const FOLLOW_POLL_MS = 2000
const TODAY_POLL_MS = 5000
const FLIGHT_MS = 4600
/** A second press of the same scene this soon is ignored: the first run's renders still hold the workers. */
const REPEAT_PRESS_MS = 4000
/** A reset this soon after a scene was launched is the frame loading the scene, not someone starting over. */
const RESET_KEEPS_SCENE_MS = 8000

// ---------- the stopwatch ----------

type Source = 'filmed' | 'prepared' | 'words'
type Step = 'working' | 'choosing' | 'waiting'
type Ending = 'refused_rules' | 'refused' | 'lead' | 'revoked'

/** One run of the flow in the frame: from flow_started on. */
type Run = {
  startedAt: number
  source: Source | null
  /** The machine's own part: flow_started to results_shown. */
  machineSeconds: number | null
  /** From results_shown: the songs come from a saved rehearsal pick. */
  pinned: boolean | null
}

type Watch =
  | { kind: 'idle' }
  | { kind: 'running'; run: Run; step: Step; saleId: string | null }
  | { kind: 'done'; run: Run | null; saleId: string | null; seconds: number | null; decimals: 0 | 1; origin: 'frame' | 'other' }
  | { kind: 'ended'; run: Run | null; saleId: string | null; ending: Ending; afterSeconds: number | null }

/** What the launched scene says when an event leaves a field out (an older phone build). */
type Fallback = { source: Source | null; pinned: boolean | null }

function startOf(at: unknown, now: number): number {
  const t = typeof at === 'string' ? Date.parse(at) : NaN
  if (!Number.isFinite(t) || t > now + 5000 || t < now - 6 * 3600_000) return now
  return t
}

function elapsedOf(run: Run, now: number): number {
  return Math.max(0, (now - run.startedAt) / 1000)
}

function serverSeconds(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : null
}

function decimalsOf(seconds: number): 0 | 1 {
  return Number.isInteger(seconds) ? 0 : 1
}

function readSource(v: unknown): Source | null {
  return v === 'filmed' || v === 'prepared' || v === 'words' ? v : null
}

function idOf(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v : null
}

function runOf(w: Watch): Run | null {
  return w.kind === 'idle' ? null : w.run
}

function saleOf(w: Watch): string | null {
  return w.kind === 'idle' ? null : w.saleId
}

/** A later status of the followed request, from a sale_status event or from the poll of that sale. */
function applyStatus(prev: Watch, id: string, status: string, secondsToDraft: number | null, now: number): Watch {
  if (saleOf(prev) !== id) return prev
  const run = runOf(prev)
  const after = prev.kind === 'running' ? elapsedOf(prev.run, now) : null
  switch (status) {
    case 'refused':
      if (prev.kind === 'ended') return prev
      return { kind: 'ended', run, saleId: id, ending: 'refused', afterSeconds: after }
    case 'lead':
      if (prev.kind === 'ended') return prev
      return { kind: 'ended', run, saleId: id, ending: 'lead', afterSeconds: after }
    case 'revoked':
      if (prev.kind === 'ended' && prev.ending === 'revoked') return prev
      return { kind: 'ended', run, saleId: id, ending: 'revoked', afterSeconds: prev.kind === 'done' ? prev.seconds : null }
    case 'draft_issued': {
      if (prev.kind === 'ended') return prev
      if (prev.kind === 'done') {
        if (secondsToDraft === null || secondsToDraft === prev.seconds) return prev
        return { ...prev, seconds: secondsToDraft, decimals: decimalsOf(secondsToDraft) }
      }
      if (secondsToDraft !== null) {
        return { kind: 'done', run, saleId: id, seconds: secondsToDraft, decimals: decimalsOf(secondsToDraft), origin: 'frame' }
      }
      return { kind: 'done', run, saleId: id, seconds: after, decimals: after === null ? 0 : 1, origin: 'frame' }
    }
    case 'pending_approval':
      return prev.kind === 'running' && prev.step !== 'waiting' ? { ...prev, step: 'waiting' } : prev
    default:
      return prev
  }
}

function onEvent(prev: Watch, e: StageEvent, now: number, fb: Fallback): Watch {
  switch (e.type) {
    case 'reset':
      return { kind: 'idle' }
    case 'flow_started':
      return {
        kind: 'running',
        step: 'working',
        saleId: null,
        run: { startedAt: startOf(e.at, now), source: readSource(e.source) ?? fb.source, machineSeconds: null, pinned: null },
      }
    case 'results_shown': {
      if (prev.kind !== 'running') return prev
      const secs = (startOf(e.at, now) - prev.run.startedAt) / 1000
      const machineSeconds = prev.run.machineSeconds ?? (secs >= 0 && secs < 3600 ? secs : null)
      const pinned = typeof e.pinned === 'boolean' ? e.pinned : (prev.run.pinned ?? fb.pinned)
      return { ...prev, step: prev.step === 'waiting' ? 'waiting' : 'choosing', run: { ...prev.run, machineSeconds, pinned } }
    }
    case 'sale_created': {
      // A finished run keeps its result; only a run in progress (or none at all) takes a new request.
      if (prev.kind !== 'running' && prev.kind !== 'idle') return prev
      const id = idOf(e.sale_id)
      const run = prev.kind === 'running' ? prev.run : null
      const after = run ? elapsedOf(run, now) : null
      switch (e.status) {
        case 'refused':
          return { kind: 'ended', run, saleId: id, ending: 'refused_rules', afterSeconds: after }
        case 'lead':
          return { kind: 'ended', run, saleId: id, ending: 'lead', afterSeconds: after }
        case 'pending_approval':
          return prev.kind === 'running' ? { ...prev, step: 'waiting', saleId: id } : prev
        case 'draft_issued':
          // An instant draft: stop now; the draft_issued event that follows brings the server's own number.
          return { kind: 'done', run, saleId: id, seconds: after, decimals: after === null ? 0 : 1, origin: 'frame' }
        default:
          return prev.kind === 'running' ? { ...prev, saleId: id } : prev
      }
    }
    case 'draft_issued': {
      const id = idOf(e.sale_id)
      const mine = saleOf(prev)
      if (mine && id && mine !== id) return prev
      if (prev.kind === 'ended') return prev
      const run = runOf(prev)
      const saleId = id ?? mine
      const server = serverSeconds(e.seconds)
      if (server !== null) return { kind: 'done', run, saleId, seconds: server, decimals: decimalsOf(server), origin: 'frame' }
      if (prev.kind === 'running') return { kind: 'done', run, saleId, seconds: elapsedOf(prev.run, now), decimals: 1, origin: 'frame' }
      if (prev.kind === 'done') return prev
      return { kind: 'done', run, saleId, seconds: null, decimals: 0, origin: 'frame' }
    }
    case 'sale_status': {
      const id = idOf(e.sale_id)
      return id ? applyStatus(prev, id, typeof e.status === 'string' ? e.status : '', null, now) : prev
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
      return 'Cerere nouă · așteaptă acordul artistului'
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

function labelOf(w: Watch): string {
  return runOf(w)?.source === 'filmed' ? 'De la filmare la draft' : 'De la clip la draft'
}

function statusOf(w: Watch): { tone: string; text: string } | null {
  switch (w.kind) {
    case 'idle':
      return null
    case 'running':
      if (w.step === 'waiting') return { tone: 'tone-busy', text: 'Așteaptă acordul artistului' }
      if (w.step === 'choosing') return { tone: 'tone-busy', text: 'În curs: clientul alege piesa' }
      return w.run.source === 'filmed'
        ? { tone: 'tone-busy', text: 'În curs: filmare și montaj' }
        : { tone: 'tone-busy', text: 'În curs: tăiem piesele pe clip' }
    case 'done':
      return { tone: 'tone-ok', text: 'Draft emis' }
    case 'ended':
      switch (w.ending) {
        case 'refused_rules':
          return { tone: 'tone-accent', text: 'Fără draft: refuzată de regulile artistului' }
        case 'refused':
          return { tone: 'tone-accent', text: 'Fără draft: cererea a fost refuzată' }
        case 'lead':
          return { tone: 'tone-accent', text: 'Fără preț pe loc: pentru echipa de parteneriate' }
        case 'revoked':
          return { tone: 'tone-accent', text: 'Draft retras de casa de discuri' }
      }
  }
}

/** The one line of facts under the status: the machine's own time, or where a number came from. */
function factsOf(w: Watch): string | null {
  if (w.kind === 'done' && w.origin === 'other') return 'Cerere de pe alt telefon, măsurată de server'
  const parts: string[] = []
  const m = runOf(w)?.machineSeconds
  if (m !== null && m !== undefined) parts.push(`Piesele gata în ${formatDuration(m, 1)}`)
  if (w.kind === 'done' && w.seconds === null) parts.push('timp nemăsurat')
  return parts.length ? parts.join(' · ') : null
}

function finalWords(w: Watch): string {
  const facts = factsOf(w)
  const tail = facts ? ` ${facts}.` : ''
  if (w.kind === 'done') {
    if (w.seconds === null) return `Draft emis.${tail}`
    return `Draft emis după ${formatDuration(w.seconds, w.decimals)}.${tail}`
  }
  if (w.kind === 'ended') {
    const st = statusOf(w)
    const after = w.ending === 'revoked' && w.afterSeconds !== null ? ` Emis după ${formatDuration(w.afterSeconds, decimalsOf(w.afterSeconds))}.` : ''
    return `${st ? st.text : 'Fără draft'}.${after}${tail}`
  }
  return ''
}

function WatchBlock({ watch }: { watch: Watch }) {
  const st = statusOf(watch)
  const facts = factsOf(watch)
  const pinned = runOf(watch)?.pinned === true

  let value: ReactNode
  if (watch.kind === 'running') value = <Ticking key={watch.run.startedAt} startedAt={watch.run.startedAt} />
  else if (watch.kind === 'idle') value = <span className="st-time st-time--word">Gata de start</span>
  else if (watch.kind === 'ended') {
    value = <span className="st-time st-time--word">{watch.ending === 'revoked' ? 'Draft retras' : 'Fără draft'}</span>
  } else if (watch.seconds === null) value = <span className="st-time st-time--word">Draft emis</span>
  else value = <BigTime className="st-time" text={formatDuration(watch.seconds, watch.decimals)} />

  return (
    <div className="st-watch">
      <h2 className="st-zone-label st-watch__label">{labelOf(watch)}</h2>
      <div className="st-watch__value">{value}</div>
      <div className="st-watch__meta">
        {st && (
          <span className={`status ${st.tone}`}>
            <span className="dot" aria-hidden="true" />
            {st.text}
          </span>
        )}
        {facts && <span className="st-facts">{facts}</span>}
        {pinned && (
          <span className="status tone-idle st-pin">
            <span className="dot" aria-hidden="true" />
            {SAVED_RUN}
          </span>
        )}
      </div>
      <p className="visually-hidden" aria-live="polite">
        {finalWords(watch)}
      </p>
    </div>
  )
}

// ---------- the counters ----------

type TodayState = {
  data: Today | null
  status: 'mock' | 'loading' | 'ok' | 'missing' | 'error'
  message: string | null
}

/** A count or a time: the numbers in the display font, the words that carry the unit smaller. */
function Figure({ text, className }: { text: string | null; className: string }) {
  if (text === null) return <span className={`${className} is-empty`}>—</span>
  const parts = text.split(/(\d+(?:,\d+)?)/).filter((p) => p !== '')
  return (
    <span className={className}>
      {parts.map((p, i) =>
        /^\d/.test(p) ? (
          <span key={i}>{p}</span>
        ) : (
          <span key={i} className="st-unit">
            {p}
          </span>
        ),
      )}
    </span>
  )
}

function Counter({ label, text, sub }: { label: string; text: string | null; sub: string }) {
  return (
    <div className="st-counter">
      <h3 className="st-counter__label">{label}</h3>
      <p className="st-counter__value">
        <Figure className="st-counter__fig" text={text} />
      </p>
      {sub && <p className="st-counter__sub">{sub}</p>}
    </div>
  )
}

function Counters({ state, coverage, onRetry }: { state: TodayState; coverage: string; onRetry: () => void }) {
  const t = state.data
  const why =
    state.status === 'mock'
      ? 'fără server în modul de probă'
      : state.status === 'missing'
        ? 'indisponibil încă'
        : state.status === 'loading'
          ? 'citim cifrele'
          : state.status === 'error' && !t
            ? 'nu se pot citi acum'
            : ''
  const shown = t && (state.status === 'ok' || state.status === 'error') ? t : null

  const r = shown ? shown.requests : null
  const w = shown ? shown.waiting : null
  const m = shown ? shown.medianSecondsToDraft : null
  const n = shown ? shown.measuredDrafts : null
  const f = shown ? shown.refusedByRules : null

  const requests = r === null ? null : countOf(r, 'cerere', 'cereri')
  const median = m === null ? null : formatDuration(m, decimalsOf(m))
  const refused = f === null ? null : countOf(f, 'cerere', 'cereri')

  const requestsSub = !shown
    ? why
    : w === null
      ? ''
      : w === 0
        ? 'niciuna nu așteaptă acordul artistului'
        : `${countOf(w, 'cerere așteaptă', 'cereri așteaptă')} acordul artistului`
  const medianSub = !shown
    ? why
    : m === null
      ? 'niciun draft măsurat'
      : n === null
        ? 'măsurat de server'
        : `din ${countOf(n, 'draft măsurat', 'drafturi măsurate')}`
  const refusedSub = !shown ? why : 'pe loc, de regulile artiștilor'
  const medianLine =
    m === null ? 'până la draft, niciunul măsurat' : n === null ? 'median până la draft' : `median până la draft, din ${countOf(n, 'draft', 'drafturi')}`

  return (
    <section className="st-counters" aria-labelledby="st-counters-label">
      <h2 className="st-zone-label st-counters__head" id="st-counters-label">
        Numărăm {coverage}
      </h2>

      {/* the full strip: three columns */}
      <div className="st-counter-grid">
        <Counter label="Cereri la masa noastră" text={requests} sub={requestsSub} />
        <Counter label="Timp median până la draft" text={median} sub={medianSub} />
        <Counter label="Refuzate de reguli" text={refused} sub={refusedSub} />
      </div>

      {/* the compact strip: three lines */}
      <ul className="st-counter-lines">
        <li>
          <Figure className="st-line__fig" text={requests} />
          <span className="st-line__text">la masa noastră, {coverage}</span>
        </li>
        <li>
          <Figure className="st-line__fig" text={median} />
          <span className="st-line__text">{medianLine}</span>
        </li>
        <li>
          <Figure className="st-line__fig" text={refused} />
          <span className="st-line__text">refuzate de reguli</span>
        </li>
      </ul>

      {state.status === 'error' && (
        <div className={`st-counters__note${t ? '' : ' is-blank'}`}>
          <span>{t ? 'Cifrele nu s-au putut reîmprospăta.' : (state.message ?? 'Cifrele nu se pot citi.')}</span>
          <button type="button" className="chip st-small-btn" onClick={onRetry}>
            Încearcă din nou
          </button>
        </div>
      )}
    </section>
  )
}

// ---------- the scenes ----------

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

function CaretIcon() {
  return (
    <svg className="st-icon st-caret" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
      <path d="M6 9.5l6 6 6-6" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function ScenesBlock({
  state,
  active,
  menuOpen,
  onMenu,
  onLaunch,
  onRestart,
  onRetry,
}: {
  state: ScenesState
  active: Scene | null
  menuOpen: boolean
  onMenu: (open: boolean) => void
  onLaunch: (s: Scene) => void
  onRestart: () => void
  onRetry: () => void
}) {
  const zoneRef = useRef<HTMLElement | null>(null)
  const toggleRef = useRef<HTMLButtonElement | null>(null)

  // The compact strip folds the scene buttons into a menu: a click elsewhere, or into a frame, closes it.
  useEffect(() => {
    if (!menuOpen) return
    const away = (e: PointerEvent) => {
      const zone = zoneRef.current
      if (zone && e.target instanceof Node && !zone.contains(e.target)) onMenu(false)
    }
    const blur = () => onMenu(false)
    document.addEventListener('pointerdown', away)
    window.addEventListener('blur', blur)
    return () => {
      document.removeEventListener('pointerdown', away)
      window.removeEventListener('blur', blur)
    }
  }, [menuOpen, onMenu])

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key === 'Escape' && menuOpen) {
      e.preventDefault()
      onMenu(false)
      toggleRef.current?.focus()
    }
  }

  const restart = (
    <button type="button" className="chip st-restart" onClick={onRestart}>
      <RestartIcon />
      De la capăt
    </button>
  )

  let body: ReactNode
  if (state.kind === 'mock') {
    body = <p className="st-note">Fără scene în modul de probă.</p>
  } else if (state.kind === 'loading') {
    body = (
      <p className="st-note" role="status">
        Citim scenele repetate
      </p>
    )
  } else if (state.kind === 'error') {
    body = (
      <>
        <p className="st-note">Scenele nu se pot citi. {state.message}</p>
        <button type="button" className="chip st-small-btn" onClick={onRetry}>
          Încearcă din nou
        </button>
      </>
    )
  } else if (!state.scenes.length) {
    body = <p className="st-note">Nicio scenă repetată pe server.</p>
  } else {
    body = (
      <>
        <button
          ref={toggleRef}
          type="button"
          className="chip st-menu-btn"
          aria-expanded={menuOpen}
          aria-controls="st-scene-list"
          onClick={() => onMenu(!menuOpen)}
        >
          Scene repetate
          <CaretIcon />
        </button>
        <div id="st-scene-list" className="st-scene-list" role="group" aria-labelledby="st-scenes-label">
          {state.scenes.map((s, i) => {
            const on = !!active && s.scene_id === active.scene_id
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
        </div>
      </>
    )
  }

  return (
    <section
      ref={zoneRef}
      className={`st-scenes${menuOpen ? ' is-open' : ''}`}
      aria-labelledby="st-scenes-label"
      onKeyDown={onKeyDown}
    >
      <h2 className="st-zone-label st-scenes__head" id="st-scenes-label">
        Scene repetate
      </h2>
      <div className="st-scene-row">
        {body}
        {restart}
      </div>
      {active && (
        <p className="st-expect">
          <span className="st-expect__scene">{active.label}: </span>
          {active.expect ?? 'Scena nu spune ce trebuie să se întâmple.'}
        </p>
      )}
    </section>
  )
}

// ---------- the page ----------

function messageOf(e: unknown): string {
  if (e instanceof Error && e.message) return e.message
  return 'Eroare necunoscută.'
}

function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => {
    try {
      return window.matchMedia('(prefers-reduced-motion: reduce)').matches
    } catch {
      return false
    }
  })
  useEffect(() => {
    let mq: MediaQueryList
    try {
      mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    } catch {
      return
    }
    const on = () => setReduced(mq.matches)
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])
  return reduced
}

export default function StagePage() {
  const mock = isMock()
  const reduced = usePrefersReducedMotion()
  // Read once: the address may lose `scene` later (replaceState), the rest stays.
  const [account] = useState(() => readParam('account'))
  const [since] = useState(() => readParam('since'))

  const [watch, setWatch] = useState<Watch>({ kind: 'idle' })
  const [frameSrc, setFrameSrc] = useState(() => phoneUrl(account))
  const [frameKey, setFrameKey] = useState(0)
  const [launched, setLaunched] = useState<{ scene: Scene; at: number } | null>(null)
  const [flight, setFlight] = useState<{ id: number; text: string } | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)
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
  const lastPress = useRef<{ id: string; at: number } | null>(null)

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
      if ((e.type === 'sale_created' || e.type === 'draft_issued' || e.type === 'sale_status') && typeof e.sale_id === 'string') {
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
      const scene = launchedRef.current?.scene ?? null
      const fb: Fallback = { source: scene ? 'prepared' : null, pinned: scene ? scene.pinned : null }
      setWatch((prev) => onEvent(prev, e, now, fb))
    })
    return () => {
      stop()
      timers.forEach((t) => window.clearTimeout(t))
    }
  }, [])

  // The request this run made: poll it too, so a refusal, a withdrawal or an approval in the console moves the
  // clock even when the phone does not post it.
  const followId =
    (watch.kind === 'running' && watch.saleId) || (watch.kind === 'done' && watch.origin === 'frame' && watch.saleId) || null
  useEffect(() => {
    if (mock || !followId) return
    let alive = true
    let timer: number | undefined
    const ctrl = new AbortController()
    const tick = async () => {
      let s: SaleState | null = null
      try {
        s = await fetchSale(followId, ctrl.signal)
      } catch {
        s = null
      }
      if (!alive) return
      if (s && s.status) {
        const status = s.status
        const secs = s.secondsToDraft
        setWatch((prev) => applyStatus(prev, followId, status, secs, Date.now()))
      }
      timer = window.setTimeout(tick, FOLLOW_POLL_MS)
    }
    timer = window.setTimeout(tick, FOLLOW_POLL_MS)
    return () => {
      alive = false
      ctrl.abort()
      window.clearTimeout(timer)
    }
  }, [mock, followId])

  // A visitor on their own phone posts nothing here: read the newest sale and show the server's measurement, but
  // never over a run in progress (only that run's own request may stop its clock).
  useEffect(() => {
    if (mock) return
    let alive = true
    let timer: number | undefined
    const ctrl = new AbortController()
    let baselined = false
    let lastKey: string | null = null

    const handle = (s: NewestSale | null) => {
      const key = s && !s.seed ? `${s.saleId}|${s.secondsToDraft ?? '-'}` : null
      if (!baselined) {
        // Whatever was there when the page opened is history, not this run.
        baselined = true
        lastKey = key
        return
      }
      if (!s || s.seed || key === null || key === lastKey) return
      lastKey = key
      if (localSales.current.has(s.saleId) || s.secondsToDraft === null) return
      const w = watchRef.current
      if (w.kind === 'running' || saleOf(w) === s.saleId) return
      setWatch({ kind: 'done', run: null, saleId: s.saleId, seconds: s.secondsToDraft, decimals: decimalsOf(s.secondsToDraft), origin: 'other' })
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

  // The counters, every 5 seconds, from `since` in the address (local midnight without it).
  useEffect(() => {
    if (mock) return
    let alive = true
    let timer: number | undefined
    const ctrl = new AbortController()
    const tick = async () => {
      try {
        const data = await fetchToday(ctrl.signal, since)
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
  }, [mock, since, todayAttempt])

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
    const last = lastPress.current
    // The same scene pressed again right away is a double press; another scene always goes.
    if (last && last.id === scene.scene_id && now - last.at < REPEAT_PRESS_MS) return
    lastPress.current = { id: scene.scene_id, at: now }
    setFrameSrc(sceneFlowUrl(scene.scene_id, now))
    setLaunched({ scene, at: now })
    setWatch({ kind: 'idle' })
    setMenuOpen(false)
  }, [])

  const restart = useCallback(() => {
    setFrameSrc(phoneUrl(account))
    setFrameKey((k) => k + 1)
    setLaunched(null)
    setWatch({ kind: 'idle' })
    setMenuOpen(false)
    lastPress.current = null
  }, [account])

  // /stage?scene=<id> (from the team launcher) starts that scene once the list is in, then leaves the address,
  // so a reload does not start it again.
  useEffect(() => {
    if (autoLaunched.current || scenes.kind !== 'ok') return
    autoLaunched.current = true
    const wanted = readParam('scene')
    if (!wanted) return
    const scene = scenes.scenes.find((s) => s.scene_id === wanted)
    if (scene && scene.ready) {
      launch(scene)
      dropParam('scene')
    }
  }, [scenes, launch])

  const coverage = sinceWords(today.data?.since ?? null, since)

  return (
    <main className="st-stage">
      <h1 className="visually-hidden">SYNC NOW pe scenă: telefonul clientului și consola casei de discuri</h1>

      <div className="panel st-strip">
        <WatchBlock watch={watch} />
        <Counters state={today} coverage={coverage} onRetry={() => setTodayAttempt((n) => n + 1)} />
        <ScenesBlock
          state={scenes}
          active={launched ? launched.scene : null}
          menuOpen={menuOpen}
          onMenu={setMenuOpen}
          onLaunch={launch}
          onRestart={restart}
          onRetry={() => setScenesAttempt((n) => n + 1)}
        />
      </div>

      <div className="st-body">
        <section className="st-col st-col--phone" aria-label="Clientul, pe telefon">
          <p className="st-caption">
            <span>Clientul, pe telefon</span>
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
          {flight && !reduced && <span key={flight.id} className="st-flight" />}
        </div>

        <section className="st-col st-col--console" aria-label="Casa de discuri, în consolă">
          <p className="st-caption">
            <span>Casa de discuri, în consolă</span>
            {flight && (
              <span key={`park-${flight.id}`} className="st-parked">
                {flight.text}
              </span>
            )}
          </p>
          <div className="st-console">
            <iframe src={withMock('/console?stage=1')} title="Consola casei de discuri" />
            {flight && !reduced && <span key={`land-${flight.id}`} className="st-landed" aria-hidden="true" />}
          </div>
        </section>
      </div>
    </main>
  )
}
