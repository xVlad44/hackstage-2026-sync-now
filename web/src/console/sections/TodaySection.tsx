// "Azi, măsurat": today's requests at our table, what is waiting, what the artists' rules turned away, and the
// measured time from filming to the draft. The figures use the console's tile type (label, value, unit) without
// the tile's glass: the section is the one glass surface here.

import type { SectionProps } from './types'
import { fetchToday } from './insightsApi'
import { InState, RetryButton, StaleLine, WholeLabelNote, fmtDay, fmtSeconds, usePoll } from './insightsShared'
import { fmtInt, fmtTime, plural } from '../words'
import './insights.css'

const POLL_MS = 5000

const cereriWord = (n: number) => plural(n, 'cerere', 'cereri', 'de cereri')
const drafturi = (n: number) => `${fmtInt(n)} ${plural(n, 'draft', 'drafturi', 'de drafturi')}`

function Figure({ label, value, unit }: { label: string; value: string; unit: string }) {
  return (
    <div className="in-fig">
      <p className="cn-tile__label">{label}</p>
      <p className="cn-tile__value">{value}</p>
      <p className="cn-tile__unit">{unit}</p>
    </div>
  )
}

export default function TodaySection({ artist }: SectionProps) {
  const poll = usePoll(fetchToday, POLL_MS)
  const t = poll.data
  const day = fmtDay(t?.date ?? null)
  const requests = t?.requests ?? null
  const ofToday = requests !== null ? `, din ${fmtInt(requests)} azi` : ' azi'
  const measured = t && t.medianSecondsToDraft !== null && t.measuredDrafts ? t.measuredDrafts : 0
  const extra = t
    ? [
        t.revoked ? plural(t.revoked, 'un draft retras', `${fmtInt(t.revoked)} drafturi retrase`, `${fmtInt(t.revoked)} de drafturi retrase`) : null,
        t.leads ? `${fmtInt(t.leads)} ${cereriWord(t.leads)} pentru echipa de parteneriate` : null,
      ].filter((x): x is string => x !== null)
    : []

  return (
    <section className="cn-section in-sec" aria-labelledby="in-today-h">
      <div className="cn-section__head">
        <div>
          <h2 id="in-today-h">Azi, măsurat</h2>
          <p className="cn-sub">
            {day ? `${day}, de la miezul nopții.` : 'De la miezul nopții.'}
            {t?.lastRequestAt ? ` Ultima cerere la ${fmtTime(t.lastRequestAt)}.` : ''} Se reîmprospătează la fiecare 5 secunde.
          </p>
          <WholeLabelNote artist={artist} />
        </div>
      </div>

      {poll.status === 'loading' && (
        <InState>
          <p>Încărcăm cifrele de azi.</p>
        </InState>
      )}

      {poll.status === 'unavailable' && (
        <InState>
          <p className="in-state__main">Cifrele de azi nu sunt disponibile încă.</p>
          <p>Serverul nu are încă această vedere; apar aici după ce este repornit. Verificăm din nou la fiecare 5 secunde.</p>
        </InState>
      )}

      {poll.status === 'error' && (
        <InState action={<RetryButton onRetry={poll.retry} retrying={poll.retrying} />}>
          <p className="in-state__main">Cifrele de azi nu au putut fi citite de la server.</p>
          <p>Încercăm singuri din nou la fiecare 5 secunde.</p>
        </InState>
      )}

      {poll.status === 'mock' && (
        <InState>
          <p className="in-state__main">Nicio cerere azi încă.</p>
        </InState>
      )}

      {t && (
        <>
          {poll.stale && <StaleLine lastOk={poll.lastOk} what="Cifrele" />}

          <div className="in-figs">
            <Figure
              label="Cereri azi"
              value={fmtInt(requests)}
              unit={
                requests === null
                  ? 'cereri, serverul nu a trimis numărul'
                  : requests === 0
                    ? 'cereri de la miezul nopții; prima apare aici în câteva secunde'
                    : `${cereriWord(requests)} de la miezul nopții${t.issued !== null ? `, ${fmtInt(t.issued)} cu draft emis` : ''}`
              }
            />
            <Figure
              label="Așteaptă acord"
              value={fmtInt(t.waiting)}
              unit={`${t.waiting === null ? 'cereri' : cereriWord(t.waiting)}${ofToday}`}
            />
            <Figure
              label="Refuzate de regulile artiștilor"
              value={fmtInt(t.refusedByRules)}
              unit={`${t.refusedByRules === null ? 'cereri' : cereriWord(t.refusedByRules)} oprite pe loc${ofToday}`}
            />
            {measured > 0 && t.medianSecondsToDraft !== null ? (
              <Figure
                label="De la filmare la draft"
                value={fmtSeconds(t.medianSecondsToDraft)}
                unit={`median din ${drafturi(measured)}`}
              />
            ) : (
              <div className="in-fig">
                <p className="cn-tile__label">De la filmare la draft</p>
                <p className="in-fig__none">Nemăsurat încă</p>
                <p className="cn-tile__unit">Niciun draft de azi nu are timpul măsurat.</p>
              </div>
            )}
          </div>

          {extra.length > 0 && <p className="in-extra">Tot azi: {extra.join(', ')}.</p>}

          {t.launchOffers.length > 0 && (
            <div className="in-offers">
              <p className="cn-label" id="in-offers-h">
                Ofertă de lansare
              </p>
              <ul className="cn-chips" aria-labelledby="in-offers-h">
                {t.launchOffers.map((o) => (
                  <li key={o.songId} className="cn-chip">
                    {o.title}, <span className="cn-num">{drafturi(o.count)}</span>
                  </li>
                ))}
              </ul>
              <p className="cn-small">Drafturi emise azi cu oferta de lansare, pe piesă.</p>
            </div>
          )}
        </>
      )}
    </section>
  )
}
