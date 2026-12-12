// "Azi, măsurat": the console's one place for today's numbers. Requests, the value of today's drafts (a sum of
// their prices, never money received), what waits, what was refused and by whom, the big campaigns, and the measured
// time from filming to the draft. The period is said once, in the sub-line. Pre-loaded rows created today count too
// (include_seed=1), as in the sales table. The figures use the console's tile type (label, value, unit) without the
// tile's glass: the section is the one glass surface here.

import type { SectionProps } from './types'
import { fetchToday } from './insightsApi'
import type { Today } from './insightsApi'
import { InState, RetryButton, StaleLine, WholeLabelNote, fmtDay, fmtSeconds, usePoll } from './insightsShared'
import { fmtInt, fmtMoney, plural } from '../words'
import './insights.css'

const POLL_MS = 5000

const cereriWord = (n: number) => plural(n, 'cerere', 'cereri', 'de cereri')
const drafturi = (n: number) => `${fmtInt(n)} ${plural(n, 'draft', 'drafturi', 'de drafturi')}`

function Figure({ label, value, unit, extra }: { label: string; value: string; unit: string; extra?: string | null }) {
  return (
    <div className="in-fig">
      <p className="cn-tile__label">{label}</p>
      <p className="cn-tile__value cn-num">{value}</p>
      <p className="cn-tile__unit">{unit}</p>
      {extra && <p className="in-fig__extra">{extra}</p>}
    </div>
  )
}

/** A figure the server did not send: say so in words instead of a zero. */
function Missing({ label, why }: { label: string; why: string }) {
  return (
    <div className="in-fig">
      <p className="cn-tile__label">{label}</p>
      <p className="in-fig__none">Nu știm încă</p>
      <p className="cn-tile__unit">{why}</p>
    </div>
  )
}

const TOTAL_LABEL = 'Valoarea drafturilor de azi'

function DraftsValue({ t }: { t: Today }) {
  if (!t.issuedTotal) return <Missing label={TOTAL_LABEL} why="Serverul nu trimite încă suma prețurilor de azi." />
  return (
    <div className="in-fig">
      <p className="cn-tile__label">{TOTAL_LABEL}</p>
      <p className="in-fig__money">
        <span className="cn-tile__value cn-num">{fmtMoney(t.issuedTotal.amount, t.issuedTotal.currency)}</span>
      </p>
      <p className="cn-tile__unit">Suma prețurilor din drafturile de azi, nu bani încasați.</p>
    </div>
  )
}

function Refusals({ t }: { t: Today }) {
  const byRules = t.refusedByRules
  const byPerson = t.refusedByDecision
  return (
    <div className="in-fig">
      <p className="cn-tile__label">Refuzate</p>
      <dl className="in-split">
        <div>
          <dt className="cn-tile__unit">de regulile artiștilor</dt>
          <dd className="cn-tile__value cn-num">{fmtInt(byRules)}</dd>
        </div>
        <div>
          <dt className="cn-tile__unit">la acord, de casa de discuri sau de artist</dt>
          <dd className={byPerson === null ? 'in-fig__none' : 'cn-tile__value cn-num'}>
            {byPerson === null ? 'Nu știm încă' : fmtInt(byPerson)}
          </dd>
        </div>
      </dl>
      <p className="cn-tile__unit">
        {byPerson === null
          ? 'Regulile refuză pe loc. Refuzurile date în consolă nu sunt numărate încă de server.'
          : 'Regulile refuză pe loc; casa de discuri sau artistul refuză din coada de acord.'}
      </p>
    </div>
  )
}

function Timing({ t }: { t: Today }) {
  const label = 'De la filmare la draft, median'
  const measured = t.medianSecondsToDraft !== null && t.measuredDrafts ? t.measuredDrafts : 0
  const manual = t.approvedByLabel
  const manualLine =
    manual && manual.measuredDrafts && manual.measuredDrafts > 0 && manual.medianSecondsToDraft !== null
      ? `cu acord dat de casa de discuri sau de artist: ${fmtSeconds(manual.medianSecondsToDraft)} median, din ${drafturi(manual.measuredDrafts)}`
      : null
  if (measured > 0 && t.medianSecondsToDraft !== null) {
    return (
      <Figure
        label={label}
        value={fmtSeconds(t.medianSecondsToDraft)}
        unit={`din ${drafturi(measured)} emise automat, măsurate pe telefon`}
        extra={manualLine}
      />
    )
  }
  return (
    <div className="in-fig">
      <p className="cn-tile__label">{label}</p>
      <p className="in-fig__none">Nemăsurat încă</p>
      <p className="cn-tile__unit">Niciun draft automat de azi nu are timpul măsurat.</p>
      {manualLine && <p className="in-fig__extra">{manualLine}</p>}
    </div>
  )
}

export default function TodaySection({ artist }: SectionProps) {
  const poll = usePoll(fetchToday, POLL_MS)
  const t = poll.data
  const day = fmtDay(t?.date ?? null)
  const period = `${day ? `${day}, de la` : 'De la'} miezul nopții.`

  return (
    <section className="cn-section in-sec" aria-labelledby="in-today-h">
      <div className="cn-section__head">
        <div>
          <h2 id="in-today-h">Azi, măsurat</h2>
          <p className="cn-sub">
            {period}
            {t && poll.updatedAt ? ` Actualizat la ${poll.updatedAt}.` : ''}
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
          <p>Serverul nu are încă această vedere; apar aici după ce este repornit.</p>
        </InState>
      )}

      {poll.status === 'error' && (
        <InState action={<RetryButton onRetry={poll.retry} retrying={poll.retrying} />}>
          <p className="in-state__main">Cifrele de azi nu au putut fi citite de la server.</p>
          <p>Încercăm din nou singuri.</p>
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
              label="Cereri"
              value={fmtInt(t.requests)}
              unit={
                t.requests === null
                  ? 'Serverul nu a trimis numărul.'
                  : t.requests === 0
                    ? 'Nicio cerere încă; prima apare aici în câteva secunde.'
                    : `${cereriWord(t.requests)}${t.issued !== null ? `, ${fmtInt(t.issued)} cu draft emis` : ''}`
              }
            />
            <DraftsValue t={t} />
            <Figure
              label="Așteaptă acord"
              value={fmtInt(t.waiting)}
              unit={`${t.waiting === null ? 'cereri' : cereriWord(t.waiting)} în coada de acord`}
            />
            <Refusals t={t} />
            <Figure
              label="Campanii mari"
              value={fmtInt(t.leads)}
              unit="pregătite pentru echipa de parteneriate, fără draft automat"
            />
            <Timing t={t} />
          </div>

          {t.revoked ? (
            <p className="in-extra">
              Tot azi: {plural(t.revoked, 'un draft retras', `${fmtInt(t.revoked)} drafturi retrase`, `${fmtInt(t.revoked)} de drafturi retrase`)}.
            </p>
          ) : null}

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
