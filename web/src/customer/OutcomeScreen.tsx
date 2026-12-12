import { useState } from 'react'
import { licencePageUrl, licenceQrUrl, mediaUrl, videoUrlOf, type Sale } from '../api'
import { money } from './format'
import type { SongView } from './model'
import { Notice } from './ui'

function refusalText(reason: string | null): string {
  const r = (reason ?? 'regula artistului').trim()
  return /^refuzat/i.test(r) ? r : `Refuzat: ${r}`
}

export default function OutcomeScreen({
  sale,
  song,
  categoryLabel,
  hasOther,
  onPickAnother,
  onRestart,
}: {
  sale: Sale
  song: SongView | null
  categoryLabel: string
  hasOther: boolean
  onPickAnother: () => void
  onRestart: () => void
}) {
  const [qrFailed, setQrFailed] = useState(false)
  const title = song?.title ?? sale.song_id
  const video = videoUrlOf(song?.job) ?? (sale.video_path ? mediaUrl(sale.video_path) : null)
  const fileName = `sync-now-${sale.licence_id ?? sale.sale_id}-draft.mp4`

  if (sale.status === 'refused') {
    return (
      <main className="screen">
        <header className="intro">
          <h1>Piesa nu se poate folosi aici</h1>
          <p className="lead">
            {title} nu poate fi licențiată pentru {categoryLabel.toLowerCase() || 'această categorie'}.
          </p>
        </header>

        <div className="pane">
          <Notice tone="accent" title={refusalText(sale.refusal_reason)}>
            <p className="label">Regula vine de la artist și se aplică oricărui client din această categorie. În acest demo, regulile sunt exemple.</p>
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
      </main>
    )
  }

  const pending = sale.status === 'pending_approval'
  const id = sale.licence_id

  return (
    <main className="screen">
      <header className="intro">
        <h1>{pending ? 'Licența draft așteaptă aprobarea' : 'Licența draft e gata'}</h1>
        <p className="lead">
          {pending
            ? 'Casa de discuri verifică cererea în consola ei. Până atunci rămâne draft.'
            : 'Este un draft: nu ține loc de contract semnat.'}
        </p>
      </header>

      <div className="pane">
        <section className="panel licence" aria-label="Licența draft">
          <p className="label">Număr licență draft</p>
          <p className="licence-id num">{id ?? 'în așteptare'}</p>
          <p className="row-between">
            <span>{title}</span>
            <span className="num">{money(sale.price.amount, sale.price.currency)}</span>
          </p>
          <p className="label">Preț exemplu. Licență draft.</p>
          {id && (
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
          {id && (
            <a className="link-row" href={licencePageUrl(id)} target="_blank" rel="noopener">
              Vezi pagina licenței draft
            </a>
          )}
        </section>

        <div className="actions">
          {video ? (
            <a className="btn btn-primary" href={video} download={fileName}>
              Salvează videoclipul
            </a>
          ) : (
            <p className="label hint">Videoclipul nu mai este pe server.</p>
          )}
          <button type="button" className="btn btn-secondary" onClick={onRestart}>
            Începe un clip nou
          </button>
        </div>
      </div>
    </main>
  )
}
