import { useState } from 'react'
import { licencePageUrl, licenceQrUrl, mediaUrl, videoUrlOf, type Sale } from '../api'
import { money } from './format'
import type { SongView } from './model'
import { Notice } from './ui'
import { HANDOFF_TEAM, duration, saleExtras } from './commerce/commerceApi'
import { CreditLine } from './commerce/parts'
import { useSaleWatch, type SaleWatch } from './commerce/useSaleWatch'
import './commerce/commerce.css'

const FREE_WITH_CREDIT = 'Gratuit, cu credit pentru artist'

function refusalText(reason: string | null): string {
  const r = (reason ?? 'regula artistului').trim()
  return /^refuzat/i.test(r) ? r : `Refuzat: ${r}`
}

function revokedText(sale: Sale): string {
  return saleExtras(sale).revokedBy === 'artist' ? 'Draft retras de artist' : 'Draft retras de casa de discuri'
}

/** What the live region says when a check brings a new outcome. */
function announce(sale: Sale): string {
  switch (sale.status) {
    case 'draft_issued':
      return 'A venit răspunsul: licența draft e gata.'
    case 'refused':
      return `A venit răspunsul. ${refusalText(sale.refusal_reason).replace(/[.\s]+$/, '')}.`
    case 'revoked':
      return `${revokedText(sale)}.`
    case 'lead':
      return 'Cererea e pregătită pentru echipa de parteneriate a casei de discuri.'
    default:
      return sale.status_label ?? 'Starea cererii s-a schimbat.'
  }
}

interface ViewProps {
  sale: Sale
  title: string
  categoryLabel: string
  hasOther: boolean
  onPickAnother: () => void
  onRestart: () => void
}

export default function OutcomeScreen({
  sale,
  song,
  categoryLabel,
  hasOther,
  onPickAnother,
  onRestart,
  onSale,
}: {
  sale: Sale
  song: SongView | null
  categoryLabel: string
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

  const watch = useSaleWatch(live, (next) => {
    // A field the check left out keeps its last value (a field sent as null still clears it).
    const merged: Sale = { ...live, ...next }
    setLive(merged)
    setSaid(announce(merged))
    onSale?.(merged)
  })

  const title = song?.title ?? live.song_id
  const video = videoUrlOf(song?.job) ?? (live.video_path ? mediaUrl(live.video_path) : null)
  const common: ViewProps = { sale: live, title, categoryLabel, hasOther, onPickAnother, onRestart }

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
      view = <DraftView key="revoked" {...common} video={null} revoked />
      break
    default:
      view = <DraftView key="draft" {...common} video={video} revoked={false} />
  }

  return (
    <main className="screen">
      {view}
      <p className="visually-hidden" role="status" aria-live="polite">
        {said}
      </p>
    </main>
  )
}

function RefusedView({ sale, title, categoryLabel, hasOther, onPickAnother, onRestart }: ViewProps) {
  const byLabel = sale.decision?.by === 'label'
  return (
    <>
      <header className="intro">
        <h1>Piesa nu se poate folosi aici</h1>
        <p className="lead">
          {title} nu poate fi licențiată pentru {categoryLabel.toLowerCase() || 'această categorie'}.
        </p>
      </header>

      <div className="pane">
        <Notice tone="accent" title={refusalText(sale.refusal_reason)}>
          <p className="label">
            {byLabel
              ? 'Casa de discuri a refuzat cererea în consola ei. În acest demo, regulile sunt exemple.'
              : 'Regula vine de la artist și se aplică oricărui client din această categorie. În acest demo, regulile sunt exemple.'}
          </p>
        </Notice>
        <div className="actions">
          {hasOther ? (
            <button type="button" className="btn btn-primary" onClick={onPickAnother}>
              Alege altă piesă
            </button>
          ) : (
            <button type="button" className="btn btn-primary" onClick={onRestart}>
              Începe din nou
            </button>
          )}
          {hasOther && (
            <button type="button" className="btn btn-secondary" onClick={onRestart}>
              Începe din nou
            </button>
          )}
        </div>
      </div>
    </>
  )
}

function PendingView({ sale, title, onRestart, watch }: ViewProps & { watch: SaleWatch }) {
  const rights = sale.decision?.rule === 'rights'
  const reason =
    sale.pending_reason?.trim() ||
    'Pentru această industrie, artistul vrea să aprobe fiecare cerere. Casa de discuri răspunde din consola ei.'
  return (
    <>
      <header className="intro">
        <h1>{rights ? 'Drepturile piesei se verifică' : 'Așteaptă acordul artistului'}</h1>
        <p className="lead">{reason}</p>
      </header>

      <div className="pane">
        {/* one wrapper that is always there, so a notice that appears later shows at once, without an entrance */}
        <div className="cm-stack">
          {watch.gone ? (
            <Notice tone="accent" title="Serverul nu mai găsește cererea.">
              <p className="label">Nu mai putem afla răspunsul aici. Poți începe un clip nou.</p>
            </Notice>
          ) : (
            <section className="panel" aria-label="Cererea în așteptare">
              <p className="cm-live tone-busy">
                <span className="dot" aria-hidden="true" />
                Așteptăm răspunsul
              </p>
              <p className="label">Ecranul se schimbă singur când vine răspunsul. Nu trebuie să apeși nimic.</p>
              <p className="row-between">
                <span>{title}</span>
                <span className="num">{sale.price.amount === 0 ? FREE_WITH_CREDIT : money(sale.price.amount, sale.price.currency)}</span>
              </p>
              <p className="label">Preț exemplu. Licența draft se emite după acord.</p>
            </section>
          )}

          {watch.trouble && !watch.gone && (
            <Notice tone="accent" title="Nu am putut verifica răspunsul.">
              <p className="label">Încercăm din nou la câteva secunde.</p>
              <button type="button" className="btn btn-secondary cm-inline-btn" onClick={watch.checkNow}>
                Verifică acum
              </button>
            </Notice>
          )}
        </div>

        <div className="actions">
          <button type="button" className={watch.gone ? 'btn btn-primary' : 'btn btn-secondary'} onClick={onRestart}>
            Începe un clip nou
          </button>
        </div>
      </div>
    </>
  )
}

function LeadView({ sale, title, onRestart }: ViewProps) {
  const reasons = (sale.lead_reasons ?? []).filter((r) => typeof r === 'string' && r.trim() !== '')
  return (
    <>
      <header className="intro">
        <h1>Cererea ta e pregătită pentru echipa de parteneriate a casei de discuri</h1>
        <p className="lead">
          Campania trece de limita pentru o licență directă, așa că nu primești un draft pe loc. Cererea rămâne
          pregătită, iar limita este un exemplu.
        </p>
      </header>

      <div className="pane">
        <section className="panel" aria-label="De ce e pregătită pentru echipă">
          <p className="row-between">
            <span>{title}</span>
            <span className="label">{sale.customer_name}</span>
          </p>
          <p className="cm-section-title">De ce</p>
          {reasons.length > 0 ? (
            <ul className="reasons cm-list">
              {reasons.map((r) => (
                <li key={r} className="reason">
                  {r}
                </li>
              ))}
            </ul>
          ) : (
            <p className="label">Cererea trece de limita pentru o cerere directă.</p>
          )}
          <p className="label">Cererea rămâne pregătită pentru {HANDOFF_TEAM}.</p>
        </section>

        <div className="actions">
          <button type="button" className="btn btn-primary" onClick={onRestart}>
            Începe un clip nou
          </button>
        </div>
      </div>
    </>
  )
}

function DraftView({ sale, title, onRestart, video, revoked }: ViewProps & { video: string | null; revoked: boolean }) {
  const [qrFailed, setQrFailed] = useState(false)
  const id = sale.licence_id
  const fileName = `sync-now-${id ?? sale.sale_id}-draft.mp4`
  const approved = sale.decision?.by === 'label'
  const seconds = typeof sale.seconds_to_draft === 'number' && Number.isFinite(sale.seconds_to_draft) ? sale.seconds_to_draft : null
  const credit = saleExtras(sale).creditText
  const free = sale.price.amount === 0

  return (
    <>
      <header className="intro">
        <h1>{revoked ? 'Licența draft a fost retrasă' : 'Licența draft e gata'}</h1>
        <p className="lead">
          {revoked
            ? 'Draftul nu mai poate fi folosit pentru postare.'
            : approved
              ? 'Casa de discuri a aprobat cererea. Este un draft: nu ține loc de contract semnat.'
              : 'Este un draft: nu ține loc de contract semnat.'}
        </p>
        {!revoked && seconds !== null && (
          <p className="cm-timing">
            De la filmare la draft: <span className="num">{duration(seconds)}</span>
          </p>
        )}
      </header>

      <div className="pane">
        <section className="panel licence" aria-label="Licența draft">
          <p className="label">Număr licență draft</p>
          <p className="licence-id num">{id ?? 'fără număr'}</p>
          <p className="row-between">
            <span>{title}</span>
            <span className="num">{free ? FREE_WITH_CREDIT : money(sale.price.amount, sale.price.currency)}</span>
          </p>
          <p className="label">Preț exemplu. Licență draft.</p>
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
                  alt={`Cod QR pentru licența draft ${id}`}
                  onError={() => setQrFailed(true)}
                />
              )}
            </div>
          )}
          {revoked ? (
            <p className="cm-revoked tone-accent">
              <span className="dot" aria-hidden="true" />
              {revokedText(sale)}
            </p>
          ) : (
            id && (
              <a className="link-row" href={licencePageUrl(id)} target="_blank" rel="noopener">
                Vezi pagina licenței draft
              </a>
            )
          )}
        </section>

        <div className="actions">
          {revoked ? null : video ? (
            <a className="btn btn-primary" href={video} download={fileName}>
              Salvează videoclipul
            </a>
          ) : (
            <p className="label hint">Videoclipul nu mai este pe server.</p>
          )}
          <button type="button" className={revoked ? 'btn btn-primary' : 'btn btn-secondary'} onClick={onRestart}>
            Începe un clip nou
          </button>
        </div>
      </div>
    </>
  )
}
