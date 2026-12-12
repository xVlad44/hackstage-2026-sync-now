// "Cerere pe categorii": requests at our table per category, each bar split by what happened to them.
// Horizontal stacked bars, largest first, one shared length scale; the total is written at each bar's tip.
// All time, seed rows left out (the endpoint's default): the sub-line says so, because the list and the band above
// count on other bases. Colours by meaning, as on the other screens: issued --ok, waiting --muted (neutral), refused
// --b (the artist console's "Niciodată"), the rest --line. Cobalt is not used: it is "master" and the action colour.
// Fuchsia next to green is close for deutan eyes, so refused segments are also striped and waiting sits between them;
// every series is named in the legend, the tooltip and the table.
// The bars are a picture for the eye (aria-hidden); the table below carries every number for screen readers
// and print, and a button shows it on screen.
// With category groups (GET /api/options -> category_groups) the bars follow the engine's order, group by group,
// with the group's name as quiet text above its first bar, and one line says how many categories had no request.
// Without groups (an older server) the bars stay largest first, as before. ?mock=1 shows example rows.

import { useMemo, useRef, useState } from 'react'
import type { CSSProperties, PointerEvent as ReactPointerEvent } from 'react'
import { isMock } from '../../api'
import type { SectionProps } from './types'
import { fetchDemand, readDemand } from './insightsApi'
import type { DemandCounts, DemandRow } from './insightsApi'
import { InState, RetryButton, StaleLine, WholeLabelNote, usePoll } from './insightsShared'
import { useCategoryGroups } from './rulesApi'
import { fmtInt, plural } from '../words'
import './insights.css'

const POLL_MS = 5000
const NOTE = 'Cereri la masa noastră, nu cererea din piață.'
const TIP_W = 260
const TIP_H = 132

type PartKey = 'issued' | 'waiting' | 'refused' | 'other'

const LEGEND: { key: PartKey; name: string }[] = [
  { key: 'issued', name: 'Draft emis' },
  { key: 'waiting', name: 'Așteaptă acord' },
  { key: 'refused', name: 'Refuzat' },
  { key: 'other', name: 'Altele: campanii mari sau draft retras' },
]

// Example rows for ?mock=1 (the mock's categories, fictional counts).
const MOCK_DEMAND = {
  categories: [
    { id: 'coffee', label: 'Cafea', issued: 5, lead: 1, total: 6 },
    { id: 'soft_drinks', label: 'Băuturi răcoritoare', issued: 3, total: 3 },
    { id: 'snacks', label: 'Dulciuri și snacks', issued: 1, waiting: 1, total: 2 },
    { id: 'fashion', label: 'Modă', issued: 2, revoked: 1, total: 3 },
    { id: 'tech', label: 'Tehnologie', lead: 1, total: 1 },
    { id: 'events', label: 'Evenimente și festivaluri', issued: 2, waiting: 1, total: 3 },
    { id: 'betting', label: 'Pariuri și jocuri de noroc', issued: 2, waiting: 2, refused: 2, total: 6 },
    { id: 'politics', label: 'Politică', refused: 2, total: 2 },
    { id: 'alcohol', label: 'Alcool', waiting: 1, total: 1 },
    { id: 'crypto', label: 'Criptomonede și investiții', refused: 1, total: 1 },
    { id: 'other', label: 'Altele', issued: 1, total: 1 },
  ],
  note: 'Cereri la masa noastră, nu cererea din piață. Date de exemplu.',
}

const cereri = (n: number) => `${fmtInt(n)} ${plural(n, 'cerere', 'cereri', 'de cereri')}`

/** Whatever is not issued, waiting or refused: leads, withdrawn drafts and any status this screen does not know. */
function otherOf(c: DemandCounts): number {
  return Math.max(0, c.total - c.issued - c.waiting - c.refused)
}

function unknownOf(c: DemandCounts): number {
  return Math.max(0, otherOf(c) - c.lead - c.revoked)
}

function partsOf(c: DemandCounts): { key: PartKey; n: number }[] {
  return [
    { key: 'issued', n: c.issued },
    { key: 'waiting', n: c.waiting },
    { key: 'refused', n: c.refused },
    { key: 'other', n: otherOf(c) },
  ]
}

/** Each part in words, value first; used by the tooltip. */
function partLines(c: DemandCounts): { key: PartKey; n: number; text: string }[] {
  const lines: { key: PartKey; n: number; text: string }[] = [
    { key: 'issued', n: c.issued, text: plural(c.issued, 'draft emis', 'drafturi emise', 'de drafturi emise') },
    { key: 'waiting', n: c.waiting, text: `${plural(c.waiting, 'cerere așteaptă', 'cereri așteaptă', 'de cereri așteaptă')} acord` },
    { key: 'refused', n: c.refused, text: plural(c.refused, 'cerere refuzată', 'cereri refuzate', 'de cereri refuzate') },
  ]
  if (c.lead) lines.push({ key: 'other', n: c.lead, text: plural(c.lead, 'campanie mare', 'campanii mari', 'de campanii mari') })
  if (c.revoked) lines.push({ key: 'other', n: c.revoked, text: plural(c.revoked, 'draft retras', 'drafturi retrase', 'de drafturi retrase') })
  const unknown = unknownOf(c)
  if (unknown) lines.push({ key: 'other', n: unknown, text: `${plural(unknown, 'cerere', 'cereri', 'de cereri')} în altă stare` })
  return lines
}

interface Tip {
  id: string
  x: number
  y: number
}

export default function DemandSection({ artist }: SectionProps) {
  const poll = usePoll(fetchDemand, POLL_MS)
  const [mock] = useState(isMock)
  const mockData = useMemo(() => (mock ? readDemand(MOCK_DEMAND) : null), [mock])
  const data = mock ? mockData : poll.data
  const groupInfo = useCategoryGroups(mock)
  const byGroup = useMemo(() => {
    if (!groupInfo) return null
    const m = new Map<string, { gi: number; ci: number; gid: string; label: string }>()
    groupInfo.groups.forEach((g, gi) =>
      g.categoryIds.forEach((id, ci) => {
        if (!m.has(id)) m.set(id, { gi, ci, gid: g.id, label: g.label })
      }),
    )
    return m
  }, [groupInfo])
  // With groups: the engine's order, group by group; a category in no group ("Altele") comes last.
  const rows = useMemo(() => {
    const list = data?.rows ?? []
    if (!byGroup) return list
    const at = (r: DemandRow, i: number) => {
      const p = byGroup.get(r.id)
      return p ? p.gi * 1000 + p.ci : 1_000_000 + i
    }
    return list
      .map((r, i) => ({ r, k: at(r, i) }))
      .sort((a, b) => a.k - b.k)
      .map((x) => x.r)
  }, [data, byGroup])
  // The group whose first bar this row is: its name goes above it.
  const groupStart = useMemo(() => {
    const out = new Map<string, { gid: string; label: string }>()
    if (!byGroup) return out
    let last: string | null = null
    for (const r of rows) {
      const g = byGroup.get(r.id)
      const gid = g?.gid ?? null
      if (g && gid !== last) out.set(r.id, { gid: g.gid, label: g.label })
      last = gid
    }
    return out
  }, [rows, byGroup])
  const totalCategories = groupInfo
    ? groupInfo.categories.length || new Set(groupInfo.groups.flatMap((g) => g.categoryIds)).size
    : 0
  const without = Math.max(0, totalCategories - rows.length)
  const [showTable, setShowTable] = useState(false)
  const [tip, setTip] = useState<Tip | null>(null)
  const chartRef = useRef<HTMLDivElement>(null)

  // The bars keep the DOM order they first appeared in and are ranked with CSS `order`, so a change of rank
  // never moves a node (moving one would replay its grow-in).
  const order = useRef<string[]>([])
  const domRows = useMemo(() => {
    const live = new Set(rows.map((r) => r.id))
    const kept = order.current.filter((id) => live.has(id))
    for (const r of rows) if (!kept.includes(r.id)) kept.push(r.id)
    order.current = kept
    const byId = new Map(rows.map((r) => [r.id, r] as const))
    return kept.map((id) => byId.get(id)).filter((r): r is DemandRow => r !== undefined)
  }, [rows])
  const rank = useMemo(() => new Map(rows.map((r, i) => [r.id, i] as const)), [rows])
  const max = rows.reduce((m, r) => Math.max(m, r.total), 0)

  const totals = data?.totals ?? null
  const period = mock ? 'Date de exemplu, nu de la server' : `De la început, ${data?.includeSeed ? 'cu' : 'fără'} cererile de exemplu`
  const showOther = totals ? otherOf(totals) > 0 : false
  const showUnknown = rows.some((r) => unknownOf(r) > 0)
  const legend = LEGEND.filter((p) => p.key !== 'other' || showOther)

  const place = (id: string, e: ReactPointerEvent) => {
    const box = chartRef.current?.getBoundingClientRect()
    if (!box) return
    let x = e.clientX - box.left + 14
    let y = e.clientY - box.top + 14
    if (x + TIP_W > box.width) x = Math.max(0, e.clientX - box.left - TIP_W - 14)
    if (y + TIP_H > box.height) y = Math.max(0, e.clientY - box.top - TIP_H - 8)
    setTip({ id, x, y })
  }

  const tipRow = tip ? rows.find((r) => r.id === tip.id) ?? null : null

  return (
    <section className="cn-section in-sec" aria-labelledby="in-demand-h">
      <div className="cn-section__head">
        <div>
          <h2 id="in-demand-h">Cerere pe categorii</h2>
          <p className="cn-sub">
            {period}
            {totals && totals.total > 0
              ? `: ${cereri(totals.total)} din ${fmtInt(rows.length)} ${plural(rows.length, 'categorie', 'categorii', 'de categorii')}, după ce s-a întâmplat cu ele.`
              : '. Câte cereri vin din fiecare categorie și ce s-a întâmplat cu ele.'}
            {data && poll.updatedAt ? ` Actualizat la ${poll.updatedAt}.` : ''}
          </p>
          <WholeLabelNote artist={artist} />
        </div>
        {rows.length > 0 && (
          <ul className="cn-legend" aria-label="Legendă">
            {legend.map((p) => (
              <li key={p.key}>
                <span className={`cn-swatch in-sw--${p.key}`} aria-hidden="true" />
                {p.name}
              </li>
            ))}
          </ul>
        )}
      </div>

      {poll.status === 'loading' && (
        <InState>
          <p>Încărcăm cererile pe categorii.</p>
        </InState>
      )}

      {poll.status === 'unavailable' && (
        <InState>
          <p className="in-state__main">Graficul nu e disponibil încă.</p>
          <p>Serverul nu are încă această vedere; apare aici după ce este repornit.</p>
        </InState>
      )}

      {poll.status === 'error' && (
        <InState action={<RetryButton onRetry={poll.retry} retrying={poll.retrying} />}>
          <p className="in-state__main">Cererile pe categorii nu au putut fi citite de la server.</p>
          <p>Încercăm din nou singuri.</p>
        </InState>
      )}

      {data && rows.length === 0 && (
        <InState>
          <p className="in-state__main">Nicio cerere încă.</p>
          <p>Fiecare cerere apare aici, pe categoria clientului, în câteva secunde.</p>
        </InState>
      )}

      {data && rows.length > 0 && (
        <>
          {poll.stale && <StaleLine lastOk={poll.lastOk} what="Cifrele" />}

          <div
            className="in-chart"
            ref={chartRef}
            onPointerLeave={(e) => {
              if (e.pointerType !== 'touch') setTip(null)
            }}
          >
            <ul className="in-rows" aria-hidden="true">
              {[...groupStart].map(([rowId, g]) => (
                <li key={`g-${g.gid}`} className="in-group" style={{ order: 2 * (rank.get(rowId) ?? 0) }}>
                  {g.label}
                </li>
              ))}
              {domRows.map((r, i) => {
                const len = Math.max(r.total, r.issued + r.waiting + r.refused + otherOf(r))
                const style = {
                  order: 2 * (rank.get(r.id) ?? i) + 1,
                  '--in-share': max > 0 ? len / max : 0,
                  '--in-delay': `${Math.min(i, 6) * 60}ms`,
                } as CSSProperties
                return (
                  <li
                    key={r.id}
                    className={`in-row${tip?.id === r.id ? ' is-on' : ''}`}
                    style={style}
                    onPointerMove={(e) => {
                      if (e.pointerType !== 'touch') place(r.id, e)
                    }}
                    onPointerDown={(e) => {
                      if (e.pointerType === 'touch') {
                        if (tip?.id === r.id) setTip(null)
                        else place(r.id, e)
                      }
                    }}
                  >
                    <span className="in-row__label">{r.label}</span>
                    <span className="in-row__track">
                      <span className="in-bar">
                        {partsOf(r)
                          .filter((p) => p.n > 0)
                          .map((p) => (
                            <span key={p.key} className={`in-seg in-sw--${p.key}`} style={{ flexGrow: p.n }} />
                          ))}
                      </span>
                      <span className="in-row__total cn-num">{cereri(r.total)}</span>
                    </span>
                  </li>
                )
              })}
            </ul>

            {tip && tipRow && (
              <div className="in-tip" style={{ transform: `translate(${tip.x}px, ${tip.y}px)` }} aria-hidden="true">
                <p className="in-tip__title">{tipRow.label}</p>
                <ul className="in-tip__lines">
                  {partLines(tipRow).map((l, k) => (
                    <li key={`${l.key}-${k}`}>
                      <span className={`in-key in-sw--${l.key}`} />
                      <span>
                        <strong className="cn-num">{fmtInt(l.n)}</strong> {l.text}
                      </span>
                    </li>
                  ))}
                </ul>
                <p className="in-tip__sum">din {cereri(tipRow.total)}</p>
              </div>
            )}
          </div>

          {groupInfo && without > 0 && (
            <p className="in-note">
              {fmtInt(without)} din {fmtInt(totalCategories)} {plural(totalCategories, 'categorie', 'categorii', 'de categorii')}{' '}
              {without === 1 ? 'nu are' : 'nu au'} nicio cerere încă.
            </p>
          )}

          <div className="in-foot">
            <p className="in-note">{data.note ?? NOTE}</p>
            <button
              type="button"
              className="cn-btn in-toggle"
              aria-expanded={showTable}
              aria-controls="in-demand-table"
              onClick={() => setShowTable((v) => !v)}
            >
              {showTable ? 'Ascunde tabelul' : 'Arată cifrele în tabel'}
            </button>
          </div>

          <div id="in-demand-table" className={`in-tablewrap${showTable ? '' : ' cn-sr'}`}>
            <table className="cn-table in-table">
              <caption className="cn-sr">
                Cereri pe categorii, după starea lor. {period}. {data.note ?? NOTE}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Categorie</th>
                  <th scope="col" className="cn-r">Drafturi emise</th>
                  <th scope="col" className="cn-r">Așteaptă acord</th>
                  <th scope="col" className="cn-r">Refuzate</th>
                  <th scope="col" className="cn-r">Campanii mari</th>
                  <th scope="col" className="cn-r">Drafturi retrase</th>
                  {showUnknown && <th scope="col" className="cn-r">Altă stare</th>}
                  <th scope="col" className="cn-r">Total cereri</th>
                </tr>
              </thead>
              <tbody>
                {[...rows.map((r) => ({ key: r.id, label: r.label, c: r as DemandCounts, sum: false })),
                  ...(totals ? [{ key: '__all', label: 'Toate categoriile', c: totals, sum: true }] : []),
                ].flatMap((r) => [
                  ...(groupStart.has(r.key)
                    ? [
                        <tr key={`g-${r.key}`} className="in-table__group">
                          <th scope="colgroup" colSpan={showUnknown ? 8 : 7}>
                            {groupStart.get(r.key)?.label}
                          </th>
                        </tr>,
                      ]
                    : []),
                  <tr key={r.key} className={r.sum ? 'in-table__sum' : undefined}>
                    <td data-label="Categorie">{r.sum ? <span className="cn-strong">{r.label}</span> : r.label}</td>
                    <td data-label="Drafturi emise" className="cn-r"><span className="cn-num">{fmtInt(r.c.issued)}</span></td>
                    <td data-label="Așteaptă acord" className="cn-r"><span className="cn-num">{fmtInt(r.c.waiting)}</span></td>
                    <td data-label="Refuzate" className="cn-r"><span className="cn-num">{fmtInt(r.c.refused)}</span></td>
                    <td data-label="Campanii mari" className="cn-r"><span className="cn-num">{fmtInt(r.c.lead)}</span></td>
                    <td data-label="Drafturi retrase" className="cn-r"><span className="cn-num">{fmtInt(r.c.revoked)}</span></td>
                    {showUnknown && (
                      <td data-label="Altă stare" className="cn-r"><span className="cn-num">{fmtInt(unknownOf(r.c))}</span></td>
                    )}
                    <td data-label="Total cereri" className="cn-r"><span className="cn-num cn-strong">{fmtInt(r.c.total)}</span></td>
                  </tr>,
                ])}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
