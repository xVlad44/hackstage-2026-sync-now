import { useEffect, useRef, useState } from 'react'
import { licencePageUrl, licenceQrUrl, mediaUrl, videoUrlOf, type CaptionRequest, type Sale } from '../api'
import { money } from './format'
import { liteUrlOf } from './contracts'
import type { Origin, SongView } from './model'
import { Notice, focusHeading } from './ui'
import VideoPlayer from './VideoPlayer'
import {
  capitalise,
  duration,
  readClearance,
  readDecision,
  refusalLine,
  saleExtras,
  type DecisionView,
} from './commerce/commerceApi'
import Clearance from './commerce/Clearance'
import { CreditLine } from './commerce/parts'
import PostText from './commerce/PostText'
import { useSaleWatch, type SaleWatch } from './commerce/useSaleWatch'
import './commerce/commerce.css'

const FREE_WITH_CREDIT = 'Gratuit, cu credit pentru artist'

function revokedText(sale: Sale): string {
  return saleExtras(sale).revokedBy === 'artist' ? 'Artistul a retras acest draft.' : 'Casa de discuri a retras acest draft.'
}

/** Who said yes or no in a console, only as the record says it. */
function decidedText(d: DecisionView, approved: boolean): string {
  if (d.byLabel && (d.by === 'label' || d.by === 'artist')) {
    return `${capitalise(d.byLabel)} a ${approved ? 'aprobat' : 'refuzat'} cererea`
  }
  return approved ? 'Cererea a fost aprobată în consolă' : 'Cererea a fost refuzată în consolă'
}

/** What the live region says when a check brings a new outcome. */
function announce(sale: Sale): string {
  const d = readDecision(sale)
  switch (sale.status) {
    case 'draft_issued':
      return 'A venit răspunsul: draftul de licență e gata.'
    case 'refused':
      return d.byPerson ? `A venit răspunsul. ${decidedText(d, false)}.` : `A venit răspunsul. ${refusalLine(sale.refusal_reason)}.`
    case 'revoked':
      return revokedText(sale)
    case 'lead':
      return 'Echipa de parteneriate a casei de discuri vede cererea în consolă.'
    default:
      return sale.status_label ?? 'Starea cererii s-a schimbat.'
  }
}

interface ViewProps {
  sale: Sale
  title: string
  artist: string | null
  /** Lower case, for a sentence: "băuturi răcoritoare". */
  category: string
  brand: string
  hasOther: boolean
  onPickAnother: () => void
  onRestart: () => void
}

export default function OutcomeScreen({
  sale,
  song,
  categoryLabel,
  origin,
  brand,
  hasOther,
  onPickAnother,
  onRestart,
  onSale,
  postText = null,
  pinned = false,
}: {
  /** The run replayed a saved pick: the draft's timer counts the cut, the montage and the draft only. */
  pinned?: boolean
  /** What "Scrie textul postării" sends besides the song: the account, the category in force, what the model saw in
   *  the clip and the customer's words; null when the text is not offered. */
  postText?: Omit<CaptionRequest, 'song_id'> | null
  sale: Sale
  song: SongView | null
  categoryLabel: string
  /** Where the run's clip came from; null after a reload (then the neutral wording). */
  origin: Origin | null
  /** The account's name: the brand is the account. */
  brand: string
  /** Another shown song is not refused for the category in force. */
  hasOther: boolean
  onPickAnother: () => void
  onRestart: () => void
  /** Called with the sale when a check finds a new status (the flow keeps it). */
  onSale?: (s: Sale) => void
}) {
  // The flow's sale wins whenever it changes; between two, the checks below keep the newest one here.
  const [live, setLive] = useState(sale)
  const [given, setGiven] = useState(sale)
  if (sale !== given) {
    setGiven(sale)
    setLive(sale)
  }
  const [said, setSaid] = useState('')
  const mainRef = useRef<HTMLElement>(null)

  const watch = useSaleWatch(live, (next) => {
    // A field the check left out keeps its last value (a field sent as null still clears it).
    const merged: Sale = { ...live, ...next }
    setLive(merged)
    if (merged.status !== live.status) setSaid(announce(merged))
    else {
      // Same status: the label marked a step of the clearance; say which one.
      const before = readClearance(live)?.items ?? []
      const step = readClearance(merged)?.items.find((i) => {
        const was = before.find((b) => b.key === i.key)
        return !was || was.status !== i.status || was.statusLabel !== i.statusLabel
      })
      if (step && step.statusLabel) setSaid(`${step.platformLabel ?? 'Pas'}: ${step.statusLabel}`)
    }
    onSale?.(merged)
  })

  // When the outcome flips by itself (an answer came), the keyboard goes to the new heading.
  const firstStatus = useRef(live.status)
  useEffect(() => {
    if (live.status !== firstStatus.current) focusHeading(mainRef.current)
  }, [live.status])

  const extras = saleExtras(live)
  const title = song?.title ?? extras.songTitle ?? live.song_id
  const artist = song?.artist ?? extras.artist
  const category = (categoryLabel || extras.categoryLabel || '').toLowerCase()
  const video = videoUrlOf(song?.job) ?? (live.video_path ? mediaUrl(live.video_path) : null)
  // The light copy plays on slow links; "Salvează montajul de probă" keeps the full file.
  const videoLite = (videoUrlOf(song?.job) ? liteUrlOf(song?.job) : null) ?? liteUrlOf(live)
  const common: ViewProps = { sale: live, title, artist, category, brand, hasOther, onPickAnother, onRestart }

  let view
  switch (live.status) {
    case 'refused':
      view = <RefusedView key="refused" {...common} />
      break
    case 'pending_approval':
      view = <PendingView key="pending" {...common} watch={watch} />
      break
    case 'lead':
      view = <LeadView key="lead" {...common} />
      break
    case 'revoked':
      view = <DraftView key="revoked" {...common} video={null} revoked origin={origin} pinned={pinned} />
      break
    default:
      view = (
        <DraftView
          key="draft"
          {...common}
          video={video}
          videoLite={videoLite}
          revoked={false}
          origin={origin}
          postText={postText}
          pinned={pinned}
        />
      )
  }

  return (
    <main className="screen" ref={mainRef}>
      {view}
      <p className="visually-hidden" role="status" aria-live="polite">
        {said}
      </p>
    </main>
  )
}

function RestartActions({ hasOther, onPickAnother, onRestart }: Pick<ViewProps, 'hasOther' | 'onPickAnother' | 'onRestart'>) {
  return (
    <div className="actions">
      {hasOther && (
        <button type="button" className="btn btn-primary" onClick={onPickAnother}>
          Alege altă piesă
        </button>
      )}
      <button type="button" className={hasOther ? 'btn btn-secondary' : 'btn btn-primary'} onClick={onRestart}>
        Începe din nou
      </button>
    </div>
  )
}

/**
 * A refusal says one thing, from the sale's decision: a blocked brand (the engine's line, nothing about the
 * category), a person's no (who, once, as the record says), or the artist's rule for the category (named).
 */
function RefusedView({ sale, title, artist, category, brand, hasOther, onPickAnother, onRestart }: ViewProps) {
  const d = readDecision(sale)
  const actions = <RestartActions hasOther={hasOther} onPickAnother={onPickAnother} onRestart={onRestart} />

  if (d.byPerson) {
    return (
      <>
        <header className="intro">
          <h1>{decidedText(d, false)}</h1>
          <p className="lead">{title} nu primește un draft de licență pentru această cerere.</p>
          {d.customerLine ? (
            <p className="cm-line-calm">{d.customerLine}</p>
          ) : (
            d.brandBlocked && <p className="cm-line-calm">Brandul este blocat pentru această piesă.</p>
          )}
        </header>
        <div className="pane">{actions}</div>
      </>
    )
  }

  if (d.brandBlocked) {
    return (
      <>
        <header className="intro">
          <h1>Brandul este blocat pentru această piesă</h1>
          <p className="lead">{d.customerLine ?? `${brand} nu poate folosi ${title}.`}</p>
        </header>
        <div className="pane">{actions}</div>
      </>
    )
  }

  if (d.rule === 'rights') {
    return (
      <>
        <header className="intro">
          <h1>Piesa nu e disponibilă</h1>
          <p className="lead">{title} nu este în oferta casei de discuri acum.</p>
        </header>
        <div className="pane">
          <Notice tone="accent" title={refusalLine(sale.refusal_reason)} />
          {actions}
        </div>
      </>
    )
  }

  return (
    <>
      <header className="intro">
        <h1>{category ? `Piesa nu e disponibilă pentru ${category}` : 'Piesa nu e disponibilă pentru această categorie'}</h1>
        <p className="lead">
          {title}
          {artist ? `, ${artist}` : ''}
        </p>
        {d.customerLine && <p className="cm-line-calm">{d.customerLine}</p>}
      </header>

      <div className="pane">
        <Notice tone="accent" title={refusalLine(sale.refusal_reason)}>
          <p className="label">
            Regula vine de la {artist ?? 'artist'} și se aplică oricărui client din această categorie.
          </p>
        </Notice>
        {actions}
      </div>
    </>
  )
}

function PendingView({ sale, title, category, onRestart, watch }: ViewProps & { watch: SaleWatch }) {
  const rights = sale.decision?.rule === 'rights'
  const lead = rights
    ? sale.pending_reason?.trim() || 'Drepturile piesei se verifică. Răspunsul apare aici singur.'
    : `Artistul aprobă fiecare cerere pentru ${category || 'această categorie'}. Răspunsul apare aici singur.`
  return (
    <>
      <header className="intro">
        <h1>{rights ? 'Drepturile piesei se verifică' : 'Așteaptă acordul artistului'}</h1>
        <p className="lead">{lead}</p>
      </header>

      <div className="pane">
        {/* one wrapper that is always there, so a notice that appears later shows at once, without an entrance */}
        <div className="cm-stack">
          {watch.gone ? (
            <Notice tone="accent" title="Serverul nu mai găsește cererea">
              <p className="label">Nu mai putem afla răspunsul aici. Poți începe din nou.</p>
            </Notice>
          ) : (
            <section className="panel" aria-label="Cererea în așteptare">
              <p className="cm-live tone-busy">
                <span className="dot" aria-hidden="true" />
                Așteptăm răspunsul
              </p>
              <p className="row-between">
                <span>{title}</span>
                <span className="num">{sale.price.amount === 0 ? FREE_WITH_CREDIT : money(sale.price.amount, sale.price.currency)}</span>
              </p>
              <p className="label">Draftul de licență se emite după acord.</p>
            </section>
          )}

          {watch.trouble && !watch.gone && (
            <Notice tone="accent" title="Nu am putut verifica răspunsul">
              <p className="label">Încercăm din nou la câteva secunde.</p>
              <button type="button" className="btn btn-secondary cm-inline-btn" onClick={watch.checkNow}>
                Verifică acum
              </button>
            </Notice>
          )}
        </div>

        <div className="actions">
          <button type="button" className={watch.gone ? 'btn btn-primary' : 'btn btn-secondary'} onClick={onRestart}>
            Începe din nou
          </button>
        </div>
      </div>
    </>
  )
}

function LeadView({ sale, title, brand, onRestart }: ViewProps) {
  const reasons = (sale.lead_reasons ?? []).filter((r) => typeof r === 'string' && r.trim() !== '')
  return (
    <>
      <header className="intro">
        <h1>Cererea a ajuns la casa de discuri</h1>
        <p className="lead">
          Pentru o campanie de această mărime nu calculăm prețul pe loc. Echipa de parteneriate vede cererea și stabilește
          prețul.
        </p>
      </header>

      <div className="pane">
        <section className="panel" aria-label="Cererea ta">
          <p className="row-between">
            <span>{title}</span>
            <span className="label">{brand}</span>
          </p>
          {reasons.length > 0 && (
            <>
              <p className="cm-section-title">De ce</p>
              <ul className="reasons cm-list">
                {reasons.map((r) => (
                  <li key={r} className="reason">
                    {r}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>

        <div className="actions">
          <button type="button" className="btn btn-primary" onClick={onRestart}>
            Începe din nou
          </button>
        </div>
      </div>
    </>
  )
}

function DraftView({
  sale,
  title,
  onRestart,
  video,
  videoLite = null,
  revoked,
  origin,
  postText = null,
  pinned = false,
}: ViewProps & {
  /** The run replayed a saved pick. */
  pinned?: boolean
  video: string | null
  /** The light copy for slow links; the download keeps `video`. */
  videoLite?: string | null
  revoked: boolean
  origin: Origin | null
  postText?: Omit<CaptionRequest, 'song_id'> | null
}) {
  const [qrFailed, setQrFailed] = useState(false)
  const id = sale.licence_id
  const fileName = `sync-now-${id ?? sale.sale_id}-montaj-de-proba.mp4`
  const d = readDecision(sale)
  const seconds = typeof sale.seconds_to_draft === 'number' && Number.isFinite(sale.seconds_to_draft) ? sale.seconds_to_draft : null
  // A draft that waited for a person shows no time: the wait is theirs, not the product's.
  // A saved pick is not timed as if it were picked now: only the cut, the montage and the draft are.
  const timing =
    revoked || d.byPerson || seconds === null
      ? null
      : pinned
        ? 'Tăiere, montaj și draft'
        : origin === 'filmed'
          ? 'De la filmare la draft'
          : 'De la clip la draft'
  const credit = saleExtras(sale).creditText
  const free = sale.price.amount === 0
  const clearance = revoked ? null : readClearance(sale)

  return (
    <>
      <header className="intro">
        <h1>{revoked ? 'Draftul de licență a fost retras' : 'Draftul de licență e gata'}</h1>
        <p className="lead">
          {revoked
            ? revokedText(sale)
            : 'Casa de discuri vede acum cererea ta. Licența semnată vine de la ea; până atunci montajul e doar de probă.'}
        </p>
        {!revoked && d.byPerson && <p className="cm-line-calm">{decidedText(d, true)}</p>}
        {!revoked && d.customerLine && <p className="cm-line-calm">{d.customerLine}</p>}
        {timing && seconds !== null && (
          <p className="cm-timing">
            {timing}: <span className="num">{duration(seconds)}</span>
          </p>
        )}
      </header>

      <div className="pane">
        <section className="panel licence" aria-label="Draftul de licență">
          <p className="label">Număr draft</p>
          <p className="licence-id num">{id ?? 'fără număr'}</p>
          <p className="row-between">
            <span>{title}</span>
            <span className="num">{free ? FREE_WITH_CREDIT : money(sale.price.amount, sale.price.currency)}</span>
          </p>
          <p className="label">Draft de licență.</p>
          {credit && !revoked && <CreditLine text={credit} />}
          {id && !revoked && (
            <div className="qr-wrap">
              {qrFailed ? (
                <p className="label">Codul QR al draftului nu s-a încărcat. Folosește linkul de mai jos.</p>
              ) : (
                <img
                  className="qr"
                  src={licenceQrUrl(id)}
                  width={168}
                  height={168}
                  alt={`Cod QR pentru draftul ${id}`}
                  onError={() => setQrFailed(true)}
                />
              )}
            </div>
          )}
          {revoked ? (
            <p className="cm-revoked tone-accent">
              <span className="dot" aria-hidden="true" />
              Draft retras
            </p>
          ) : (
            id && (
              <a className="link-row" href={licencePageUrl(id)} target="_blank" rel="noopener">
                Vezi pagina draftului
              </a>
            )
          )}
        </section>

        {video && !revoked && (
          <div className="cm-outcome-video">
            <VideoPlayer src={video} liteSrc={videoLite} title={title} autoTry={0} />
          </div>
        )}

        {postText && !revoked && <PostText key={sale.sale_id} request={{ ...postText, song_id: sale.song_id }} />}


        {clearance && <Clearance view={clearance} />}

        <div className="actions">
          {revoked ? null : video ? (
            <a className="btn btn-primary" href={video} download={fileName}>
              Salvează montajul de probă
            </a>
          ) : (
            <p className="label hint">Montajul nu mai este pe server.</p>
          )}
          <button type="button" className={revoked ? 'btn btn-primary' : 'btn btn-secondary'} onClick={onRestart}>
            Începe din nou
          </button>
        </div>
      </div>
    </>
  )
}
