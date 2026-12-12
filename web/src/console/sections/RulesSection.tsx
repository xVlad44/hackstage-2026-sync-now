// "Regulile artiștilor": per song and industry, a licence is issued at once (Automat), waits for the artist (Doar
// cu acord) or is refused (Niciodată); plus the artist's own example price per song. Reads and writes /api/rules
// (docs/artist-controls-api.md) through the shared feed in rulesApi.ts, which refreshes every 5 seconds. A cell
// or price field that is being used or saved keeps what the person sees until they leave it.

import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { FocusEvent, KeyboardEvent } from 'react'
import { isMock } from '../../api'
import { plural } from '../words'
import type { SectionProps } from './types'
import {
  MODES,
  MODE_LABEL,
  PRICE_MAX,
  PRICE_MIN,
  currentRules,
  errorText,
  retryRules,
  saveAllRules,
  saveSongRules,
  textKey,
  useRulesFeed,
} from './rulesApi'
import type { Category, Mode, SongRules } from './rulesApi'
import { Busy, Note, Shape, ShapeRadios, omit, useFlash } from './rulesParts'
import type { RadioOption } from './rulesParts'
import './rules.css'

// The industries a label looks at first: betting, alcohol, tobacco, politics (ids from GET /api/rules).
const SENSITIVE = ['betting', 'alcohol', 'tobacco', 'politics']
const FIRST_SONGS = 12

const nf = new Intl.NumberFormat('ro-RO')
const songsWord = (n: number) => `${nf.format(n)} ${plural(n, 'piesă', 'piese', 'de piese')}`
const industriesWord = (n: number) => `${nf.format(n)} ${plural(n, 'industrie', 'industrii', 'de industrii')}`
const cellKey = (songId: string, cat: string) => `${songId}|${cat}`

const RIGHTS_LINE: Record<string, string> = {
  to_check: 'Drepturi de verificat',
  excluded: 'Exclusă din ofertă',
}

const MEANING: Record<Mode, string> = {
  auto: 'draftul de licență se emite pe loc',
  approval: 'cererea așteaptă acordul în consolă',
  refused: 'cererea e refuzată pe loc, cu regula numită',
}

function priceText(s: SongRules): string {
  return s.price.source === 'artist' && s.price.base !== null ? String(s.price.base) : ''
}

function parsePrice(t: string): number | null | 'bad' {
  const v = t.replace(/\s+/g, '')
  if (!v) return null
  if (!/^\d+$/.test(v)) return 'bad'
  const n = Number(v)
  return n >= PRICE_MIN && n <= PRICE_MAX ? n : 'bad'
}

export default function RulesSection({ artist }: SectionProps) {
  const mock = useMemo(() => isMock(), [])
  const feed = useRulesFeed(!mock)
  const data = feed.data
  const uid = useId()

  const [query, setQuery] = useState('')
  const [allCats, setAllCats] = useState(false)
  const [allSongs, setAllSongs] = useState(false)
  // Cells being saved, and the one cell in use (its value is held while it has focus).
  const [pending, setPending] = useState<Record<string, { mode: Mode; token: number }>>({})
  const [held, setHeld] = useState<{ key: string; mode: Mode | null } | null>(null)
  const [cellMsgs, showCellMsg] = useFlash()
  // Price fields being typed in (base: what the field showed when the person started), and being saved.
  const [drafts, setDrafts] = useState<Record<string, { text: string; base: string }>>({})
  const [priceSaving, setPriceSaving] = useState<Record<string, { text: string; token: number }>>({})
  const [priceMsgs, showPriceMsg] = useFlash()
  const [bulkCat, setBulkCat] = useState('')
  const [bulkMode, setBulkMode] = useState<Mode>('approval')
  const [bulkAsk, setBulkAsk] = useState(false)
  const [bulkBusy, setBulkBusy] = useState(false)
  const [bulkMsg, setBulkMsg] = useState('')
  const [announce, setAnnounce] = useState('')
  const tokens = useRef(0)
  const latest = useRef<Record<string, number>>({})
  const confirmRef = useRef<HTMLButtonElement>(null)
  const applyRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (bulkAsk) confirmRef.current?.focus()
  }, [bulkAsk])

  const modeLabel = (m: Mode) => data?.modeLabels[m] ?? MODE_LABEL[m]
  const modeLabels = data?.modeLabels
  const modeOptions = useMemo<RadioOption<Mode>[]>(
    () => MODES.map((id) => ({ id, label: modeLabels?.[id] ?? MODE_LABEL[id], shape: id })),
    [modeLabels],
  )

  const categories = data?.categories
  const { first, rest } = useMemo(() => {
    const cats = categories ?? []
    const sensitive = SENSITIVE.map((id) => cats.find((c) => c.id === id)).filter((c): c is Category => c !== undefined)
    const head = sensitive.length ? sensitive : cats.slice(0, 4)
    return { first: head, rest: cats.filter((c) => !head.includes(c)) }
  }, [categories])
  const allCategories = useMemo(() => [...first, ...rest], [first, rest])
  const columns = allCats ? allCategories : first

  const songs = data?.songs
  const artistKey = textKey(artist ?? '')
  const q = textKey(query)
  const ofArtist = useMemo(
    () => (songs ?? []).filter((s) => !artistKey || textKey(s.artist).includes(artistKey)),
    [songs, artistKey],
  )
  const filtered = useMemo(
    () => (q ? ofArtist.filter((s) => textKey(s.title).includes(q) || textKey(s.artist).includes(q)) : ofArtist),
    [ofArtist, q],
  )
  const visible = allSongs ? filtered : filtered.slice(0, FIRST_SONGS)
  const hidden = filtered.length - visible.length
  const bulkCategory = allCategories.find((c) => c.id === bulkCat) ?? first[0] ?? null

  // ---------- cells ----------

  const pick = (s: SongRules, c: Category, mode: Mode) => {
    const k = cellKey(s.song_id, c.id)
    const token = ++tokens.current
    latest.current[k] = token
    setPending((p) => ({ ...p, [k]: { mode, token } }))
    setHeld((h) => (h && h.key === k ? { key: k, mode } : h))
    saveSongRules(s.song_id, { categories: { [c.id]: mode } })
      .then(() => {
        if (latest.current[k] === token) setAnnounce(`Salvat: ${c.label}, ${modeLabel(mode)}, pentru ${s.title}.`)
      })
      .catch((e: unknown) => {
        if (latest.current[k] !== token) return
        const now = currentRules()?.songs.find((x) => x.song_id === s.song_id)?.categories[c.id] ?? null
        setHeld((h) => (h && h.key === k ? { key: k, mode: now } : h))
        const back = now ? modeLabel(now) : 'regula de dinainte'
        showCellMsg(k, `Nu s-a salvat: ${errorText(e)} A rămas ${back}.`)
        setAnnounce(`${c.label} pentru ${s.title} nu s-a salvat. A rămas ${back}.`)
      })
      .finally(() => setPending((p) => (p[k]?.token === token ? omit(p, k) : p)))
  }

  const cellFocus = (k: string, mode: Mode | null) => setHeld((h) => (h && h.key === k ? h : { key: k, mode }))

  const cellBlur = (k: string, e: FocusEvent<HTMLDivElement>) => {
    const next = e.relatedTarget
    if (next instanceof Node && e.currentTarget.contains(next)) return
    setHeld((h) => (h && h.key === k ? null : h))
  }

  const renderCell = (s: SongRules, c: Category) => {
    const k = cellKey(s.song_id, c.id)
    const p = pending[k]
    const mode = p ? p.mode : held && held.key === k ? held.mode : s.categories[c.id] ?? null
    const msg = cellMsgs[k]
    return (
      <td key={c.id} className="ru-cell">
        <ShapeRadios
          name={`${uid}-${k}`}
          label={`${c.label}, ${s.title}`}
          options={modeOptions}
          value={mode}
          busy={!!p}
          onChange={(m) => pick(s, c, m)}
          onFocus={() => cellFocus(k, mode)}
          onBlur={(e) => cellBlur(k, e)}
        />
        <span className="ru-cell__word">
          {p && <Busy />}
          <span>{mode ? modeLabel(mode) : '—'}</span>
          {p && <span className="ru-cell__note">se salvează</span>}
        </span>
        {msg && <span className="ru-msg">{msg}</span>}
      </td>
    )
  }

  // ---------- the artist's price ----------

  const shownPrice = (s: SongRules) => drafts[s.song_id]?.text ?? priceSaving[s.song_id]?.text ?? priceText(s)

  const priceFocus = (s: SongRules) => {
    const shown = shownPrice(s)
    setDrafts((d) => (d[s.song_id] ? d : { ...d, [s.song_id]: { text: shown, base: shown } }))
  }

  const priceChange = (s: SongRules, text: string) =>
    setDrafts((d) => ({ ...d, [s.song_id]: { text, base: d[s.song_id]?.base ?? priceText(s) } }))

  const commitPrice = (s: SongRules) => {
    const id = s.song_id
    const d = drafts[id]
    if (!d) return
    setDrafts((x) => omit(x, id))
    if (d.text.trim() === d.base.trim()) return
    const song = currentRules()?.songs.find((x) => x.song_id === id) ?? s
    const before = priceText(song)
    const back = before ? `${nf.format(Number(before))} ${song.price.currency} exemplu` : 'prețul grilei'
    const parsed = parsePrice(d.text)
    if (parsed === 'bad') {
      const text = `Scrie un număr întreg între ${PRICE_MIN} și ${nf.format(PRICE_MAX)}, sau lasă gol. A rămas ${back}.`
      showPriceMsg(id, text)
      setAnnounce(`${s.title}: ${text}`)
      return
    }
    if (parsed === (before ? Number(before) : null)) return
    const key = `price|${id}`
    const token = ++tokens.current
    latest.current[key] = token
    setPriceSaving((x) => ({ ...x, [id]: { text: parsed === null ? '' : String(parsed), token } }))
    saveSongRules(id, { price_base: parsed })
      .then((u) => {
        if (latest.current[key] !== token) return
        setAnnounce(
          parsed === null
            ? `${s.title}: prețul grilei${u.price.base !== null ? `, ${nf.format(u.price.base)} ${u.price.currency} exemplu` : ''}.`
            : `${s.title}: prețul artistului, ${nf.format(parsed)} ${u.price.currency} exemplu.`,
        )
      })
      .catch((e: unknown) => {
        if (latest.current[key] !== token) return
        showPriceMsg(id, `Nu s-a salvat: ${errorText(e)} A rămas ${back}.`)
        setAnnounce(`Prețul pentru ${s.title} nu s-a salvat. A rămas ${back}.`)
      })
      .finally(() => setPriceSaving((x) => (x[id]?.token === token ? omit(x, id) : x)))
  }

  const priceKey = (s: SongRules, e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      commitPrice(s)
    } else if (e.key === 'Escape' && drafts[s.song_id]) {
      e.preventDefault()
      setDrafts((d) => omit(d, s.song_id))
    }
  }

  const renderPrice = (s: SongRules) => {
    const id = s.song_id
    const saving = priceSaving[id]
    const msg = priceMsgs[id]
    const inputId = `${uid}-price-${id}`
    const hintId = `${inputId}-hint`
    const { base, currency, source } = s.price
    return (
      <td className="ru-price">
        <label className="cn-sr" htmlFor={inputId}>
          Preț stabilit de artist pentru {s.title}, în {currency}, exemplu
        </label>
        <span className="ru-price__row">
          <input
            id={inputId}
            className="ru-input ru-input--price"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            placeholder="Grila"
            value={shownPrice(s)}
            aria-describedby={hintId}
            onFocus={() => priceFocus(s)}
            onChange={(e) => priceChange(s, e.target.value)}
            onBlur={() => commitPrice(s)}
            onKeyDown={(e) => priceKey(s, e)}
          />
          <span className="ru-unit">{currency}</span>
        </span>
        <span id={hintId} className={msg && !saving ? 'ru-msg' : 'ru-price__hint'}>
          {saving ? (
            <>
              <Busy /> Se salvează
            </>
          ) : msg ? (
            msg
          ) : source === 'artist' ? (
            'Prețul artistului, exemplu'
          ) : base !== null ? (
            `Gol: grila, ${nf.format(base)} ${currency} exemplu`
          ) : (
            'Gol: prețul grilei, exemplu'
          )}
        </span>
      </td>
    )
  }

  // ---------- one industry for every song shown ----------

  const focusApply = () => requestAnimationFrame(() => applyRef.current?.focus())

  const runBulk = async () => {
    const cat = bulkCategory
    if (!cat || !filtered.length || bulkBusy) return
    const mode = bulkMode
    const targets = filtered
    const token = ++tokens.current
    const keys = targets.map((s) => cellKey(s.song_id, cat.id))
    keys.forEach((k) => {
      latest.current[k] = token
    })
    setBulkAsk(false)
    setBulkBusy(true)
    setBulkMsg('')
    setPending((p) => {
      const next = { ...p }
      keys.forEach((k) => {
        next[k] = { mode, token }
      })
      return next
    })
    const label = modeLabel(mode)
    let message: string
    try {
      if (!q) {
        // No search: the engine's bulk call covers exactly these songs (all, or the artist's).
        const changed = await saveAllRules({ [cat.id]: mode }, artist)
        message = `Gata: ${cat.label}, ${label}, pentru ${songsWord(changed ?? targets.length)}.`
      } else {
        // A search narrows the list below what the bulk call can target, so each song is saved on its own.
        const results = await Promise.allSettled(
          targets.map((s) => saveSongRules(s.song_id, { categories: { [cat.id]: mode } })),
        )
        const failed = results.filter((r): r is PromiseRejectedResult => r.status === 'rejected')
        const done = results.length - failed.length
        message = failed[0]
          ? `${cat.label}, ${label}: salvat pentru ${nf.format(done)} din ${songsWord(results.length)}. Celelalte au rămas cum erau. ${errorText(failed[0].reason)}`
          : `Gata: ${cat.label}, ${label}, pentru ${songsWord(done)}.`
      }
    } catch (e) {
      message = `Nu s-a aplicat: ${errorText(e)} Regulile au rămas cum erau.`
    }
    setPending((p) => {
      let next = p
      keys.forEach((k) => {
        if (next[k]?.token === token) next = omit(next, k)
      })
      return next
    })
    setBulkBusy(false)
    setBulkMsg(message)
    setAnnounce(message)
    focusApply()
  }

  const retry = (
    <button type="button" className="cn-btn" onClick={retryRules} disabled={feed.retrying}>
      {feed.retrying ? 'Încercăm din nou' : 'Încearcă din nou'}
    </button>
  )

  // ---------- body ----------

  let body
  if (mock) {
    body = (
      <Note>
        <p>Nicio regulă de afișat.</p>
        <p className="cn-small">Regulile artiștilor se citesc doar de la server, iar consola e acum în modul exemplu.</p>
      </Note>
    )
  } else if (!data) {
    body = feed.error ? (
      <Note action={retry}>
        <p>Regulile artiștilor nu au putut fi citite de la server.</p>
        <p className="cn-small">{feed.error}</p>
      </Note>
    ) : (
      <Note>
        <p className="ru-loading">
          <Busy /> Încărcăm regulile artiștilor.
        </p>
      </Note>
    )
  } else if (!data.songs.length) {
    body = (
      <Note>
        <p>Nicio piesă în catalog. Regulile apar aici odată cu piesele.</p>
      </Note>
    )
  } else if (!ofArtist.length) {
    body = (
      <Note>
        <p>Nicio piesă a lui {artist} în catalog.</p>
      </Note>
    )
  } else {
    const counts = `${nf.format(visible.length)} din ${songsWord(filtered.length)} · ${nf.format(columns.length)} din ${industriesWord(allCategories.length)}`
    body = (
      <>
        {feed.error && (
          <Note action={retry}>
            <p>Regulile nu s-au actualizat la ultima încercare. Arătăm ultimele primite.</p>
            <p className="cn-small">{feed.error}</p>
          </Note>
        )}

        <ul className="ru-legend" aria-label="Ce înseamnă fiecare regulă">
          {modeOptions.map((o) => (
            <li key={o.id}>
              <Shape kind={o.shape} />
              <span>
                <span className="cn-strong">{o.label}:</span> <span className="ru-legend__what">{MEANING[o.id]}</span>
              </span>
            </li>
          ))}
        </ul>

        <div className="ru-tools">
          <label className="ru-field ru-search">
            <span className="cn-label">Caută o piesă</span>
            <input
              type="search"
              className="input ru-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Titlu sau artist"
              autoComplete="off"
            />
          </label>
          {rest.length > 0 && (
            <button
              type="button"
              className="cn-btn"
              aria-controls={`${uid}-grid`}
              onClick={() => setAllCats((v) => !v)}
            >
              {allCats ? 'Doar industriile sensibile' : `Toate industriile (${nf.format(allCategories.length)})`}
            </button>
          )}
          <p className="ru-count">{counts}</p>
        </div>

        {bulkCategory && filtered.length > 0 && (
          <div className="ru-bulk" role="group" aria-labelledby={`${uid}-bulk`}>
            <div className="ru-bulk__intro">
              <p id={`${uid}-bulk`} className="cn-strong">
                O regulă pentru toate piesele afișate
              </p>
              <p className="cn-small">
                Se aplică la {songsWord(filtered.length)}
                {hidden > 0 ? `, inclusiv cele ${nf.format(hidden)} încă ascunse` : ''}. Înlocuiește regula pusă
                piesă cu piesă.
              </p>
            </div>
            <label className="ru-field">
              <span className="cn-label">Industria</span>
              <span className="ru-select-wrap">
                <select
                  className="input ru-input ru-select"
                  value={bulkCategory.id}
                  disabled={bulkBusy}
                  onChange={(e) => {
                    setBulkCat(e.target.value)
                    setBulkAsk(false)
                  }}
                >
                  <optgroup label="Sensibile">
                    {first.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.label}
                      </option>
                    ))}
                  </optgroup>
                  {rest.length > 0 && (
                    <optgroup label="Celelalte">
                      {rest.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.label}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
              </span>
            </label>
            <div className="ru-field">
              <span className="cn-label" aria-hidden="true">
                Regula
              </span>
              <ShapeRadios
                words
                name={`${uid}-bulk-mode`}
                label="Regula pentru industria aleasă"
                options={modeOptions}
                value={bulkMode}
                onChange={(m) => {
                  setBulkMode(m)
                  setBulkAsk(false)
                }}
              />
            </div>
            {bulkAsk ? (
              <div className="ru-confirm">
                <p>
                  {bulkCategory.label} devine {modeLabel(bulkMode)} pentru {songsWord(filtered.length)}.
                </p>
                <div className="ru-confirm__btns">
                  <button ref={confirmRef} type="button" className="cn-btn ru-primary" onClick={() => void runBulk()}>
                    Da, aplică
                  </button>
                  <button
                    type="button"
                    className="cn-btn"
                    onClick={() => {
                      setBulkAsk(false)
                      focusApply()
                    }}
                  >
                    Renunță
                  </button>
                </div>
              </div>
            ) : (
              <button
                ref={applyRef}
                type="button"
                className="cn-btn ru-primary"
                disabled={bulkBusy}
                onClick={() => setBulkAsk(true)}
              >
                {bulkBusy ? (
                  <>
                    <Busy /> Se aplică
                  </>
                ) : (
                  `Aplică la ${songsWord(filtered.length)}`
                )}
              </button>
            )}
            {bulkMsg && <p className="ru-bulk__msg">{bulkMsg}</p>}
          </div>
        )}

        {filtered.length === 0 ? (
          <Note
            action={
              <button type="button" className="cn-btn" onClick={() => setQuery('')}>
                Golește căutarea
              </button>
            }
          >
            <p>Nicio piesă pentru „{query.trim()}”.</p>
          </Note>
        ) : (
          <>
            <div className="ru-scroll" role="region" aria-labelledby={`${uid}-cap`} tabIndex={0}>
              <table id={`${uid}-grid`} className={`ru-grid${allCats ? ' ru-grid--wide' : ''}`}>
                <caption id={`${uid}-cap`} className="cn-sr">
                  Regulile pe piese și industrii, {counts}
                </caption>
                <thead>
                  <tr>
                    <th scope="col" className="ru-song">
                      Piesa
                    </th>
                    <th scope="col" className="ru-price">
                      Preț stabilit de artist, exemplu
                      <span className="ru-th-sub">Gol: prețul grilei</span>
                    </th>
                    {columns.map((c, i) => (
                      <th
                        key={c.id}
                        scope="col"
                        className={`ru-cat${allCats && i === first.length ? ' ru-cat--rest' : ''}`}
                      >
                        {c.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visible.map((s) => {
                    const rights = s.rights ? RIGHTS_LINE[s.rights] : undefined
                    return (
                      <tr key={s.song_id}>
                        <th scope="row" className="ru-song">
                          <span className="ru-song__title">{s.title}</span>
                          <span className="cn-small">{s.artist || 'Artist nenumit'}</span>
                          {rights && <span className="ru-song__rights">{rights}</span>}
                        </th>
                        {renderPrice(s)}
                        {columns.map((c) => renderCell(s, c))}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {filtered.length > FIRST_SONGS && (
              <button type="button" className="cn-btn ru-more" onClick={() => setAllSongs((v) => !v)}>
                {allSongs ? `Arată doar primele ${FIRST_SONGS}` : `Arată toate cele ${songsWord(filtered.length)}`}
              </button>
            )}
          </>
        )}
      </>
    )
  }

  return (
    <section className="cn-section ru-section" aria-labelledby={`${uid}-h`}>
      <div className="cn-section__head">
        <div>
          <h2 id={`${uid}-h`}>Regulile artiștilor</h2>
          <p className="cn-sub">
            Pe fiecare piesă și industrie, artistul alege dacă licența se emite automat, doar cu acordul său sau
            niciodată.{artist ? ` Piesele lui ${artist}.` : ''} Se actualizează la fiecare 5 secunde.
          </p>
        </div>
        <span className="cn-tag">Reguli exemplu</span>
      </div>
      {body}
      <p className="cn-sr" aria-live="polite">
        {announce}
      </p>
    </section>
  )
}
