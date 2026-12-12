// "Ce piesă e în acest clip?" The label drops a video or audio file in; the laptop says which of its songs is under
// it, which seconds of the song, and whether a draft licence exists for that song. Only the dropped file is checked.
// Calls: findSongApi.ts. Styles: findsong.css (fs-), on top of console.css (cn-) and glass.css.

import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import type { ChangeEvent, DragEvent, ReactNode, RefObject } from 'react'
import { isMock, licencePageUrl } from '../../api'
import type { SectionProps } from './types'
import { MAX_BYTES, asFailure, detectFile, getDetectStatus, isAbort, isUnavailable, rebuildIndex } from './findSongApi'
import type { DetectDraft, DetectMatch, DetectOffer, DetectResult, DetectStatus } from './findSongApi'
import './findsong.css'

const POLL_MS = 2000
const SHOWN_DRAFTS = 5
const DASH = '—'

// ---------- words and numbers ----------

const intFmt = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 0 })
const mbFmt = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 1 })
const moneyFmt = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 2 })

/** "1 piesă" / "3 piese" / "51 de piese", Romanian plural rules. */
function plural(n: number, one: string, few: string, many: string): string {
  if (n === 1) return one
  const r = n % 100
  return n === 0 || (r >= 1 && r <= 19) ? few : many
}

const count = (n: number, one: string, few: string, many: string) => `${intFmt.format(n)} ${plural(n, one, few, many)}`
const songsLabel = (n: number) => count(n, 'piesă', 'piese', 'de piese')
const secondsLabel = (n: number) => count(n, 'secundă', 'secunde', 'de secunde')
const draftsLabel = (n: number) => count(n, 'licență draft', 'licențe draft', 'de licențe draft')
const mb = (bytes: number) => `${mbFmt.format(bytes / (1024 * 1024))} MB`

function lengthLabel(s: number): string {
  const t = Math.max(0, Math.round(s))
  if (t < 120) return secondsLabel(t)
  return count(Math.round(t / 60), 'minut', 'minute', 'de minute')
}

/** 48.2 -> "0:48", 3725 -> "1:02:05". */
function clock(s: number | null): string {
  if (s === null) return DASH
  const t = Math.max(0, Math.round(s))
  const h = Math.floor(t / 3600)
  const m = Math.floor((t % 3600) / 60)
  const sec = String(t % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

/** "azi, 10:04", "ieri, 18:30", "9 dec., 12:00". */
function when(iso: string | null, joiner = ', '): string {
  if (!iso) return DASH
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return DASH
  const time = d.toLocaleTimeString('ro-RO', { hour: '2-digit', minute: '2-digit' })
  const today = new Date()
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1)
  const same = (a: Date, b: Date) =>
    a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
  const day = same(d, today)
    ? 'azi'
    : same(d, yesterday)
      ? 'ieri'
      : d.toLocaleDateString('ro-RO', { day: 'numeric', month: 'short' })
  return `${day}${joiner}${time}`
}

interface Sure {
  key: 'high' | 'mid' | 'low'
  text: string
}

/** How sure the match is, in words (the engine's confidence: 0.5 at its minimum with a clear lead). */
function sureness(c: number | null): Sure {
  if (c !== null && c >= 0.75) return { key: 'high', text: 'potrivire sigură' }
  if (c === null || c >= 0.45) return { key: 'mid', text: 'potrivire probabilă' }
  return { key: 'low', text: 'potrivire slabă' }
}

const OFFER_FOR: Record<string, string> = {
  local_brand: 'o marcă locală',
  festival_sponsor: 'un sponsor de festival',
  creator_brand_deal: 'o colaborare creator–brand',
  agency: 'o agenție',
}

const fold = (s: string) =>
  s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()

/** True when the console is filtered on an artist and the song found is someone else's. */
function byOtherArtist(filter: string | null, songArtist: string | null): boolean {
  if (!filter || !songArtist) return false
  const f = fold(filter)
  const a = fold(songArtist)
  return !!f && !!a && !a.includes(f) && !f.includes(a)
}

const otherArtistText = (songArtist: string, filter: string) =>
  `Piesa este de ${songArtist}, nu de ${filter}, artistul din filtru.`

function fileProblem(f: File): string | null {
  if (f.size > MAX_BYTES) return `Fișierul are ${mb(f.size)}. Putem verifica fișiere de cel mult 200 MB.`
  if (f.size === 0) return 'Fișierul ales este gol.'
  const t = f.type.toLowerCase()
  if (/^(image|text|font|model)\//.test(t) || /^application\/(pdf|zip|json|msword|vnd\.)/.test(t)) {
    return 'Fișierul ales nu este video sau audio. Alege un video sau un fișier audio.'
  }
  return null
}

// ---------- state ----------

interface FileInfo {
  name: string
  size: number
}

type Phase =
  | { kind: 'idle' }
  | { kind: 'uploading'; file: FileInfo; loaded: number; total: number }
  | { kind: 'comparing'; file: FileInfo }
  | { kind: 'done'; file: FileInfo; result: DetectResult }
  | { kind: 'error'; file: FileInfo | null; message: string; again: 'same' | 'other' }

function summary(r: DetectResult, artist: string | null): string {
  const s = r.song
  if (!r.found || !s) return 'Nu am găsit nicio piesă din catalog în acest fișier.'
  const parts = [`Am găsit ${s.title}${s.artist ? `, de ${s.artist}` : ''}.`]
  if (s.songStart !== null && s.songEnd !== null) {
    parts.push(`În piesă, de la ${clock(s.songStart)} la ${clock(s.songEnd)}.`)
  }
  const sure = sureness(s.confidence).text
  parts.push(`${sure.charAt(0).toUpperCase()}${sure.slice(1)}.`)
  if (artist && s.artist && byOtherArtist(artist, s.artist)) parts.push(otherArtistText(s.artist, artist))
  if (!r.draftsChecked) parts.push('Nu am putut verifica licențele draft.')
  else if (r.hasDraft) parts.push(`${draftsLabel(r.drafts.length)} pentru această piesă.`)
  else parts.push('Nicio licență draft pentru această piesă.')
  return parts.join(' ')
}

function liveText(phase: Phase, artist: string | null): string {
  switch (phase.kind) {
    case 'idle':
      return ''
    case 'uploading':
      return `Încărcăm ${phase.file.name}.`
    case 'comparing':
      return 'Comparăm sunetul cu catalogul.'
    case 'error':
      return `Nu am putut verifica fișierul. ${phase.message}`
    case 'done':
      return summary(phase.result, artist)
  }
}

type IndexState = 'loading' | 'ready' | 'failed'
type RebuildState = 'idle' | 'starting' | 'done' | 'failed'

/** The index status, polled every 2 s while a rebuild runs. Off in mock mode. */
function useDetectIndex(enabled: boolean) {
  const [status, setStatus] = useState<DetectStatus | null>(null)
  const [state, setState] = useState<IndexState>('loading')
  const [unavailable, setUnavailable] = useState(false)
  const [rebuild, setRebuild] = useState<RebuildState>('idle')
  const [round, setRound] = useState(0)
  const watching = useRef(false)
  const autoTried = useRef(false)

  const startRebuild = useCallback(async () => {
    setRebuild('starting')
    try {
      const s = await rebuildIndex()
      setStatus(s)
      setState('ready')
      watching.current = true
      setRebuild('idle')
      setRound((r) => r + 1)
    } catch (e) {
      if (isUnavailable(e)) setUnavailable(true)
      setRebuild('failed')
    }
  }, [])

  useEffect(() => {
    if (!enabled) return
    const ctl = new AbortController()
    let timer: number | undefined
    const load = async () => {
      try {
        const s = await getDetectStatus(ctl.signal)
        setStatus(s)
        setState('ready')
        setUnavailable(false)
        // docs/api-notes/detect.md: build the index when the console opens, so the first check is fast.
        // Only when it is missing or behind the songs on the laptop.
        if (!autoTried.current) {
          autoTried.current = true
          const n = s.songsIndexed ?? 0
          const behind = s.songsAvailable === null ? n === 0 : s.songsAvailable > n
          if (!s.building && behind) {
            void startRebuild()
            return
          }
        }
        if (s.building) {
          timer = window.setTimeout(load, POLL_MS)
        } else if (watching.current) {
          watching.current = false
          setRebuild('done')
        }
      } catch (e) {
        if (isAbort(e)) return
        if (isUnavailable(e)) setUnavailable(true)
        setState('failed')
      }
    }
    void load()
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
  }, [enabled, round, startRebuild])

  /** Read the status again, showing that we do. */
  const refresh = useCallback(() => {
    setState('loading')
    setRound((r) => r + 1)
  }, [])

  /** Read the status again without changing what is shown meanwhile. */
  const reload = useCallback(() => setRound((r) => r + 1), [])

  const markUnavailable = useCallback(() => setUnavailable(true), [])

  return { status, state, unavailable, rebuild, refresh, reload, startRebuild, markUnavailable }
}

type IndexApi = ReturnType<typeof useDetectIndex>

// ---------- the section ----------

export default function FindSongSection({ artist }: SectionProps) {
  const mock = useMemo(() => isMock(), [])
  const live = !mock
  const index = useDetectIndex(live)
  const { markUnavailable, reload } = index

  const [phase, setPhase] = useState<Phase>({ kind: 'idle' })
  const [runId, setRunId] = useState(0)
  const [over, setOver] = useState(false)
  const [offerOpen, setOfferOpen] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const offerHead = useRef<HTMLHeadingElement>(null)
  const lastFile = useRef<File | null>(null)
  const ctl = useRef<AbortController | null>(null)
  const depth = useRef(0)

  const headId = useId()
  const titleId = useId()
  const subId = useId()
  const limitsId = useId()
  const noteId = useId()

  const busy = phase.kind === 'uploading' || phase.kind === 'comparing'
  const canTake = live && !index.unavailable && !busy

  useEffect(() => () => ctl.current?.abort(), [])

  // A file dropped beside the zone must not make the browser open it in place of the console.
  useEffect(() => {
    if (!live) return
    const guard = (e: globalThis.DragEvent) => {
      if (e.defaultPrevented || !e.dataTransfer || !Array.from(e.dataTransfer.types).includes('Files')) return
      e.preventDefault()
      if (e.type === 'dragover') e.dataTransfer.dropEffect = 'none'
    }
    window.addEventListener('dragover', guard)
    window.addEventListener('drop', guard)
    return () => {
      window.removeEventListener('dragover', guard)
      window.removeEventListener('drop', guard)
    }
  }, [live])

  useEffect(() => {
    if (offerOpen) offerHead.current?.focus()
  }, [offerOpen])

  const run = useCallback(
    (file: File) => {
      const info: FileInfo = { name: file.name || 'fișier fără nume', size: file.size }
      lastFile.current = file
      setOfferOpen(false)
      setRunId((n) => n + 1)
      const problem = fileProblem(file)
      if (problem) {
        setPhase({ kind: 'error', file: info, message: problem, again: 'other' })
        return
      }
      ctl.current?.abort()
      const c = new AbortController()
      ctl.current = c
      setPhase({ kind: 'uploading', file: info, loaded: 0, total: file.size })
      const toComparing = () => setPhase((p) => (p.kind === 'uploading' ? { kind: 'comparing', file: info } : p))
      detectFile(
        file,
        {
          onProgress: (loaded, total) => {
            if (total > 0 && loaded >= total) toComparing()
            else setPhase((p) => (p.kind === 'uploading' ? { ...p, loaded, total } : p))
          },
          onUploaded: toComparing,
        },
        c.signal,
      )
        .then((result) => {
          if (ctl.current !== c) return
          ctl.current = null
          setPhase({ kind: 'done', file: info, result })
          reload() // the first comparison can build the index: show the new count
        })
        .catch((e: unknown) => {
          if (isAbort(e) || ctl.current !== c) return
          ctl.current = null
          if (isUnavailable(e)) {
            markUnavailable()
            setPhase({ kind: 'idle' })
            return
          }
          const f = asFailure(e)
          setPhase({
            kind: 'error',
            file: info,
            message: f.message,
            again: f.status === 0 || f.status >= 500 ? 'same' : 'other',
          })
        })
    },
    [markUnavailable, reload],
  )

  const pick = () => inputRef.current?.click()

  const cancel = () => {
    ctl.current?.abort()
    ctl.current = null
    setPhase({ kind: 'idle' })
  }

  const again = () => {
    if (phase.kind === 'error' && phase.again === 'same' && lastFile.current) run(lastFile.current)
    else pick()
  }

  const onPick = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    e.target.value = '' // the same file can be chosen again
    if (f && canTake) run(f)
  }

  const hasFiles = (e: DragEvent<HTMLElement>) => Array.from(e.dataTransfer.types).includes('Files')
  const onDragEnter = (e: DragEvent<HTMLElement>) => {
    if (!live || !hasFiles(e)) return
    e.preventDefault()
    depth.current += 1
    if (canTake) setOver(true)
  }
  const onDragOver = (e: DragEvent<HTMLElement>) => {
    if (!live || !hasFiles(e)) return
    e.preventDefault()
    e.dataTransfer.dropEffect = canTake ? 'copy' : 'none'
  }
  const onDragLeave = (e: DragEvent<HTMLElement>) => {
    if (!live || !hasFiles(e)) return
    depth.current = Math.max(0, depth.current - 1)
    if (depth.current === 0) setOver(false)
  }
  const onDrop = (e: DragEvent<HTMLElement>) => {
    if (!live || !hasFiles(e)) return
    e.preventDefault()
    depth.current = 0
    setOver(false)
    const f = e.dataTransfer.files[0]
    if (f && canTake) run(f)
  }

  const after = phase.kind === 'done' || phase.kind === 'error'
  const dropTitle = busy
    ? `Verificăm ${phase.file.name}`
    : over
      ? 'Lasă fișierul aici'
      : after
        ? 'Trage aici alt fișier'
        : 'Trage aici un video sau un fișier audio'
  const dropSub = mock
    ? 'Are nevoie de server.'
    : busy
      ? 'Poți verifica alt fișier după ce terminăm.'
      : 'sau apasă ca să alegi unul de pe laptop'

  const outKey = `${runId}-${busy ? 'work' : phase.kind}`

  return (
    <section
      className="cn-section fs"
      aria-labelledby={headId}
      onDragEnter={onDragEnter}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      <div className="cn-section__head">
        <div>
          <h2 id={headId}>Ce piesă e în acest clip?</h2>
          <p className="cn-sub">
            Îți spunem ce piesă din catalog se aude în fișier, în ce secunde din piesă și dacă există deja o licență
            draft pentru ea.
          </p>
        </div>
      </div>

      <p className="cn-sr" aria-live="polite">
        {liveText(phase, artist)}
      </p>

      {index.unavailable ? (
        <Unavailable index={index} />
      ) : (
        <div className="fs-wrap">
          <div className="fs-body">
            <div className="fs-in">
              <input ref={inputRef} type="file" accept="video/*,audio/*" hidden onChange={onPick} />
              <button
                type="button"
                className={`fs-drop${over ? ' is-over' : ''}`}
                onClick={pick}
                disabled={!canTake}
                aria-labelledby={`${titleId} ${subId}`}
                aria-describedby={`${limitsId} ${noteId}`}
              >
                <span className="fs-drop__icon" aria-hidden="true">
                  {busy ? <span className="fs-busy" /> : <DropIcon />}
                </span>
                <span className="fs-drop__title" id={titleId}>
                  {dropTitle}
                </span>
                <span className="fs-drop__sub" id={subId}>
                  {dropSub}
                </span>
                <span className="fs-drop__limits" id={limitsId}>
                  Video sau audio: MP4, MOV, MP3, WAV și altele, până la 200 MB
                </span>
              </button>
              <p className="fs-note" id={noteId}>
                Verificăm doar fișierul încărcat. Rămâne pe acest laptop.
              </p>
              {mock ? (
                <p className="fs-mock">
                  Verificarea are nevoie de server. Acum vezi date de exemplu, așa că nu comparăm fișiere.
                </p>
              ) : (
                <IndexLine index={index} />
              )}
            </div>

            <div className="fs-out" key={outKey}>
              {phase.kind === 'idle' && <Expect />}
              {(phase.kind === 'uploading' || phase.kind === 'comparing') && (
                <Working phase={phase} songs={index.status?.songsIndexed ?? null} onCancel={cancel} />
              )}
              {phase.kind === 'done' && phase.result.found && phase.result.song && (
                <Found
                  result={phase.result}
                  song={phase.result.song}
                  file={phase.file}
                  artist={artist}
                  offerOpen={offerOpen}
                  onOffer={() => setOfferOpen(true)}
                  offerHead={offerHead}
                />
              )}
              {phase.kind === 'done' && !(phase.result.found && phase.result.song) && (
                <NotFound result={phase.result} file={phase.file} artist={artist} onOther={pick} />
              )}
              {phase.kind === 'error' && (
                <Failed file={phase.file} message={phase.message} again={phase.again} onAgain={again} />
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  )
}

// ---------- pieces ----------

function DropIcon() {
  return (
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      focusable="false"
    >
      <path d="M12 15V4" />
      <path d="M7.5 8.5 12 4l4.5 4.5" />
      <path d="M4 14v3.5A2.5 2.5 0 0 0 6.5 20h11a2.5 2.5 0 0 0 2.5-2.5V14" />
    </svg>
  )
}

function Unavailable({ index }: { index: IndexApi }) {
  const checking = index.state === 'loading'
  return (
    <div className="fs-na">
      <p className="cn-strong">Verificarea fișierelor nu este disponibilă încă.</p>
      <p className="cn-small">Serverul de pe acest laptop rulează fără această parte. Apare după ce serverul este repornit.</p>
      <button type="button" className="cn-btn" onClick={index.refresh} disabled={checking}>
        {checking ? 'Încercăm din nou' : 'Încearcă din nou'}
      </button>
    </div>
  )
}

function IndexLine({ index }: { index: IndexApi }) {
  const { status, state, rebuild } = index
  const running = rebuild === 'starting' || (state !== 'failed' && status?.building === true)
  const lineId = useId()

  let text: ReactNode
  let small: string | null = null
  if (running) {
    text = 'Reconstruim indexul pieselor din catalog'
    small = 'Durează de obicei sub un minut.'
  } else if (state === 'failed') {
    text = 'Nu am putut citi indexul pieselor.'
  } else if (!status) {
    text = 'Citim indexul pieselor'
  } else {
    const n = status.songsIndexed ?? 0
    const avail = status.songsAvailable
    if (n === 0) {
      text = 'Indexul e gol: nicio piesă încă.'
      small = 'Se construiește la prima verificare, sau acum, cu butonul alăturat.'
    } else {
      text = (
        <>
          {rebuild === 'done' && 'Index reconstruit: '}
          <span className="cn-num">{songsLabel(n)}</span> în index
          {avail !== null && avail > n ? `, din ${intFmt.format(avail)} disponibile` : ''}
        </>
      )
      small = status.builtAt ? `actualizat ${when(status.builtAt, ' la ')}` : null
    }
    if (rebuild === 'failed') small = 'Indexul nu a putut fi reconstruit. Încearcă din nou.'
  }

  const say = running
    ? 'Reconstruim indexul pieselor.'
    : rebuild === 'done'
      ? `Index reconstruit: ${songsLabel(status?.songsIndexed ?? 0)}.`
      : rebuild === 'failed'
        ? 'Indexul nu a putut fi reconstruit.'
        : ''

  return (
    <div className="fs-index">
      <p className="fs-index__text" id={lineId}>
        {text}
        {small && <span className="cn-small">{small}</span>}
      </p>
      {state === 'failed' && !running ? (
        <button type="button" className="cn-btn fs-quiet" onClick={index.refresh}>
          Încearcă din nou
        </button>
      ) : (
        <button
          type="button"
          className="cn-btn fs-quiet"
          onClick={() => void index.startRebuild()}
          disabled={running || !status}
          aria-describedby={lineId}
        >
          {running && <span className="fs-busy" aria-hidden="true" />}
          {running ? 'Reconstruim indexul' : 'Reconstruiește indexul'}
        </button>
      )}
      <span className="cn-sr" aria-live="polite">
        {say}
      </span>
    </div>
  )
}

function Expect() {
  return (
    <div className="fs-empty fs-pop">
      <p className="cn-label">Ce afli</p>
      <dl className="fs-expect">
        <div>
          <dt>Piesa</dt>
          <dd>titlul și artistul, dacă piesa e din catalog</dd>
        </div>
        <div>
          <dt>Secundele</dt>
          <dd>de unde până unde se aude în piesă</dd>
        </div>
        <div>
          <dt>Licența</dt>
          <dd>dacă există deja un draft pentru piesă, sau o ofertă de pregătit</dd>
        </div>
      </dl>
    </div>
  )
}

function Working({
  phase,
  songs,
  onCancel,
}: {
  phase: Extract<Phase, { kind: 'uploading' | 'comparing' }>
  songs: number | null
  onCancel: () => void
}) {
  const uploading = phase.kind === 'uploading'
  const pct = uploading ? (phase.total > 0 ? Math.min(100, Math.round((phase.loaded / phase.total) * 100)) : 0) : 100
  let detail: string
  if (uploading) {
    detail = `${mb(phase.loaded)} din ${mb(phase.total)}, ${pct}%`
  } else if (songs === 0) {
    detail = 'Prima verificare construiește și indexul pieselor, așa că durează mai mult.'
  } else {
    const against = songs === null ? '' : songs === 1 ? 'Cu singura piesă din index. ' : `Cu cele ${songsLabel(songs)} din index. `
    detail = `${against}De obicei câteva secunde, mai mult pentru un video lung.`
  }
  return (
    <div className="fs-work fs-pop">
      <p className="fs-work__title">
        <span className="fs-busy" aria-hidden="true" />
        {uploading ? 'Încărcăm fișierul' : 'Comparăm sunetul cu catalogul'}
      </p>
      <p className="fs-file">{phase.file.name}</p>
      {uploading ? (
        <div
          className="bar fs-bar"
          role="progressbar"
          aria-label="Încărcarea fișierului"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
        >
          <span style={{ width: `${pct}%` }} />
        </div>
      ) : (
        <div className="bar fs-bar fs-bar--busy" role="progressbar" aria-label="Comparăm sunetul cu catalogul">
          <span />
        </div>
      )}
      <p className="cn-small">{detail}</p>
      <button type="button" className="cn-btn" onClick={onCancel}>
        Renunță
      </button>
    </div>
  )
}

function Found({
  result,
  song,
  file,
  artist,
  offerOpen,
  onOffer,
  offerHead,
}: {
  result: DetectResult
  song: DetectMatch
  file: FileInfo
  artist: string | null
  offerOpen: boolean
  onOffer: () => void
  offerHead: RefObject<HTMLHeadingElement | null>
}) {
  const sure = sureness(song.confidence)
  const other = artist && song.artist && byOtherArtist(artist, song.artist) ? otherArtistText(song.artist, artist) : null
  const span = song.songStart !== null && song.songEnd !== null ? Math.max(0, Math.round(song.songEnd - song.songStart)) : null
  return (
    <div className="fs-found fs-pop">
      <div className="fs-found__top">
        <p className="cn-label">Piesa din fișier</p>
        <span className={`cn-tag fs-sure fs-sure--${sure.key}`}>
          <span className="cn-dot" aria-hidden="true" />
          {sure.text}
        </span>
      </div>

      <div className="fs-song">
        <h3 className="fs-title">{song.title}</h3>
        {song.artist && <p className="fs-artist">{song.artist}</p>}
      </div>

      {other && <p className="fs-other">{other}</p>}
      {sure.key === 'low' && <p className="cn-small">Ascultă fișierul ca să confirmi piesa.</p>}

      <dl className="fs-facts">
        <div className="fs-fact fs-fact--main">
          <dt>În piesă</dt>
          <dd className="fs-span">
            <span className="fs-w">de la</span> <span className="fs-t">{clock(song.songStart)}</span>{' '}
            <span className="fs-w">la</span> <span className="fs-t">{clock(song.songEnd)}</span>
          </dd>
          {span !== null && <dd className="cn-small">{secondsLabel(span)} din piesă</dd>}
        </div>
        <div className="fs-fact">
          <dt>În fișier</dt>
          <dd className="fs-span">
            <span className="fs-w">de la</span> <span className="fs-t">{clock(song.clipStart)}</span>{' '}
            <span className="fs-w">la</span> <span className="fs-t">{clock(song.clipEnd)}</span>
          </dd>
          <dd className="cn-small fs-file">
            {file.name}
            {result.clipSeconds !== null ? `, ${lengthLabel(result.clipSeconds)} de sunet` : ''}
          </dd>
        </div>
      </dl>

      {result.hasDraft ? (
        <Drafts drafts={result.drafts} />
      ) : (
        <div className="fs-drafts">
          <p className="fs-nodraft">
            <span className="cn-dot fs-dot--open" aria-hidden="true" />
            {result.draftsChecked
              ? 'Nicio licență draft pentru această piesă'
              : 'Nu am putut verifica dacă există o licență draft pentru această piesă'}
          </p>
          {!result.offerable ? (
            <p className="cn-small">
              Piesa nu e în ofertă acum{result.rightsLabel ? `: ${result.rightsLabel.toLocaleLowerCase('ro')}` : ''}. Nu se pregătește o ofertă.
            </p>
          ) : offerOpen ? (
            <Offer song={song} offer={result.offer} headRef={offerHead} />
          ) : (
            <button type="button" className="btn btn-primary fs-primary" onClick={onOffer}>
              Pregătește oferta
            </button>
          )}
        </div>
      )}
    </div>
  )
}

function Drafts({ drafts }: { drafts: DetectDraft[] }) {
  const shown = drafts.slice(0, SHOWN_DRAFTS)
  const more = drafts.length - shown.length
  return (
    <div className="fs-drafts">
      <h4 className="fs-h4">
        <span className="cn-dot fs-dot--draft" aria-hidden="true" />
        {draftsLabel(drafts.length)} pentru această piesă
      </h4>
      <ul className="fs-draftlist">
        {shown.map((d, i) => (
          <li key={d.saleId ?? d.licenceId ?? i} className="fs-draft">
            <span className="fs-draft__who cn-strong">{d.customerName ?? 'Client fără nume'}</span>
            {d.licenceId ? (
              <a className="fs-draft__id cn-num" href={licencePageUrl(d.licenceId)} target="_blank" rel="noopener noreferrer">
                Draft {d.licenceId}
                <span className="cn-sr"> (se deschide într-o filă nouă)</span>
              </a>
            ) : (
              <span className="fs-draft__id cn-muted">Draft fără număr</span>
            )}
            <span className="fs-draft__when cn-muted cn-num">{when(d.createdAt)}</span>
          </li>
        ))}
      </ul>
      {more > 0 && <p className="cn-small">și încă {count(more, 'draft', 'drafturi', 'de drafturi')}, mai vechi</p>}
    </div>
  )
}

function Offer({
  song,
  offer,
  headRef,
}: {
  song: DetectMatch
  offer: DetectOffer | null
  headRef: RefObject<HTMLHeadingElement | null>
}) {
  const headId = useId()
  const forWhom = offer?.customerKind ? (OFFER_FOR[offer.customerKind] ?? 'acest tip de client') : 'o marcă locală'
  return (
    <div className="fs-offer" role="group" aria-labelledby={headId}>
      <h4 className="fs-h4" id={headId} ref={headRef} tabIndex={-1}>
        Ofertă pregătită
      </h4>
      <p className="fs-offer__song">
        <span className="cn-strong">{song.title}</span>
        {song.artist ? `, ${song.artist}` : ''}
      </p>
      {offer ? (
        <>
          <p className="fs-offer__price">
            <span className="fs-amount cn-num">
              {moneyFmt.format(offer.total)} {offer.currency}
            </span>
            <span className="cn-tag">exemplu</span>
          </p>
          <p className="cn-small">Preț exemplu pentru {forWhom}.</p>
        </>
      ) : (
        <p className="cn-small">Prețul exemplu nu a putut fi calculat acum.</p>
      )}
      <p className="cn-small">Nu am trimis nimic nimănui. Oferta e doar pregătită aici.</p>
      <a className="cn-btn fs-linkbtn" href="/" target="_blank" rel="noopener noreferrer">
        Deschide fluxul clientului
        <span className="cn-sr"> (se deschide într-o filă nouă)</span>
      </a>
    </div>
  )
}

function NotFound({
  result,
  file,
  artist,
  onOther,
}: {
  result: DetectResult
  file: FileInfo
  artist: string | null
  onOther: () => void
}) {
  const what = result.clipSeconds !== null ? `${lengthLabel(result.clipSeconds)} de sunet din ${file.name}` : file.name
  const against = result.songsIndexed !== null ? ` cu ${songsLabel(result.songsIndexed)} din index` : ' cu piesele din index'
  return (
    <div className="fs-none fs-pop">
      <p className="fs-none__title">
        <span className="cn-dot fs-dot--open" aria-hidden="true" />
        Nu am găsit nicio piesă din catalog în acest fișier.
      </p>
      <p className="cn-small fs-file">
        Am comparat {what}
        {against}.
      </p>
      {artist && <p className="cn-small">Am căutat în tot catalogul, nu doar la {artist}.</p>}
      <button type="button" className="cn-btn" onClick={onOther}>
        Încearcă alt fișier
      </button>
    </div>
  )
}

function Failed({
  file,
  message,
  again,
  onAgain,
}: {
  file: FileInfo | null
  message: string
  again: 'same' | 'other'
  onAgain: () => void
}) {
  return (
    <div className="fs-err fs-pop">
      <p className="fs-err__title">
        <span className="cn-dot fs-dot--err" aria-hidden="true" />
        Nu am putut verifica fișierul
      </p>
      <p>{message}</p>
      {file && <p className="cn-small fs-file">{file.name}</p>}
      <button type="button" className="cn-btn" onClick={onAgain}>
        {again === 'same' ? 'Încearcă din nou' : 'Încearcă alt fișier'}
      </button>
    </div>
  )
}
