// "Branduri validate și blocate": one table of the brands each artist validated or blocked. A row is a signed-in
// account and one artist, and covers all of that artist's songs; the label may change the list on the artist's
// behalf, and every row says who did it. Rows normally arrive from a request card; here the label can also add one
// by hand (a closed disclosure under the table). Reads GET /api/rules every 5 s through brandsApi.ts, writes
// PUT /api/brands (status "none" removes a row). A row in today's engine shape ({brand, status, scope}) still shows,
// with "toate piesele" or the song in the Artistul column, and can still be removed with the old body.

import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { FocusEvent, FormEvent, KeyboardEvent } from 'react'
import { isMock } from '../../api'
import { artistKey, catalogueArtists, creditsInclude } from '../data'
import { fmtInt, plural } from '../words'
import type { SectionProps } from './types'
import { BY_WORD, SCOPE_ALL, STATUS_WORD, createMockBackend, errorText, liveBackend, useBrandsData } from './brandsApi'
import type { Account, BrandRow, BrandStatus, SaveBody } from './brandsApi'
import { Shape, ShapeRadios } from './rulesParts'
import type { RadioOption } from './rulesParts'
import './rules.css'
import './brands.css'

const FIRST = 12
const DASH = '—'
const MONTHS = ['ian', 'feb', 'mar', 'apr', 'mai', 'iun', 'iul', 'aug', 'sept', 'oct', 'nov', 'dec']

const STATUS_OPTIONS: RadioOption<BrandStatus>[] = [
  { id: 'approved', label: STATUS_WORD.approved, shape: 'auto' },
  { id: 'blocked', label: STATUS_WORD.blocked, shape: 'refused' },
]

const word = (s: BrandStatus) => STATUS_WORD[s].toLowerCase()

/** "12 dec, 15:22" ("12 dec 2025, 15:22" another year). */
function fmtAt(iso: string | null, now = new Date()): string {
  if (!iso) return DASH
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return DASH
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  const year = d.getFullYear() === now.getFullYear() ? '' : ` ${d.getFullYear()}`
  return `${d.getDate()} ${MONTHS[d.getMonth()] ?? ''}${year}, ${hm}`
}

function stamp(iso: string | null): number {
  const t = iso ? new Date(iso).getTime() : NaN
  return Number.isNaN(t) ? -Infinity : t
}

function readFlag(name: string): boolean {
  try {
    return new URLSearchParams(window.location.search).get(name) === '1'
  } catch {
    return false
  }
}

interface View {
  row: BrandRow
  name: string | null
  kind: string | null
  unknown: boolean
  /** The Artistul cell: the artist, or for today's shape "toate piesele" / "piesa …". */
  forText: string
  who: string
  ask: string
  gone: string
}

export default function BrandsSection({ artist }: SectionProps) {
  const mock = useMemo(() => isMock(), [])
  const backend = useMemo(
    () => (mock ? createMockBackend({ failWrites: readFlag('mockfail'), empty: readFlag('mockempty') }) : liveBackend),
    [mock],
  )
  const uid = useId()

  const [confirmKey, setConfirmKey] = useState<string | null>(null)
  const [removingKey, setRemovingKey] = useState<string | null>(null)
  const [rowErr, setRowErr] = useState<{ key: string; text: string } | null>(null)
  const [refocus, setRefocus] = useState<string | null>(null)
  const [all, setAll] = useState(false)

  const [formAccount, setFormAccount] = useState('')
  const [formArtist, setFormArtist] = useState('')
  const [formStatus, setFormStatus] = useState<BrandStatus>('approved')
  const [saving, setSaving] = useState(false)
  const [formErr, setFormErr] = useState<string | null>(null)
  const [missing, setMissing] = useState<'brand' | 'artist' | null>(null)
  const [inForm, setInForm] = useState(false)

  const [announce, setAnnounce] = useState({ text: '', n: 0 })
  const say = (text: string) => setAnnounce((a) => ({ text, n: a.n + 1 }))

  const headRef = useRef<HTMLHeadingElement>(null)
  const brandRef = useRef<HTMLSelectElement>(null)
  const artistRef = useRef<HTMLSelectElement>(null)
  const removeBtns = useRef(new Map<string, HTMLButtonElement>())

  // A poll does not move rows under an open confirmation, a removal on its way or someone working in the form.
  const hold = confirmKey !== null || removingKey !== null || inForm || saving
  const data = useBrandsData(backend, artist, hold)
  const { rows, accounts, songs } = data

  // Back to the row's own button after "Renunță", Escape or a failed removal.
  useEffect(() => {
    if (!refocus) return
    removeBtns.current.get(refocus)?.focus()
    setRefocus(null)
  }, [refocus])

  const accountsById = useMemo(() => new Map((accounts ?? []).map((a) => [a.account_id, a] as const)), [accounts])
  const accountsByName = useMemo(() => new Map((accounts ?? []).map((a) => [artistKey(a.name), a] as const)), [accounts])
  const songsById = useMemo(() => new Map((songs ?? []).map((s) => [s.song_id, s] as const)), [songs])
  const sortedAccounts = useMemo(
    () => (accounts ?? []).slice().sort((a, b) => a.name.localeCompare(b.name, 'ro', { sensitivity: 'base' })),
    [accounts],
  )
  const artistOptions = useMemo(() => {
    const list = catalogueArtists(songs ?? [])
    if (artist && !list.some((a) => artistKey(a) === artistKey(artist))) return [artist, ...list]
    return list
  }, [songs, artist])

  const views = useMemo<View[] | null>(() => {
    if (!rows) return null
    const needle = artist ? artistKey(artist) : ''
    const mine = rows.filter((r) => {
      if (!needle) return true
      if (r.artist) return artistKey(r.artist) === needle
      // Today's shape: a row for every song counts for every artist; a song's row for the artists in its credit.
      if (r.legacyScope === SCOPE_ALL || !songs) return true
      const song = songsById.get(r.legacyScope ?? '')
      return !song || creditsInclude(song.artist, artist)
    })
    return mine
      .slice()
      .sort((a, b) => stamp(b.updated_at) - stamp(a.updated_at))
      .map((row) => {
        const account: Account | undefined = row.account_id
          ? accountsById.get(row.account_id)
          : accountsByName.get(artistKey(row.brand ?? ''))
        const name = account?.name ?? row.brand
        const songTitle = row.legacyScope && row.legacyScope !== SCOPE_ALL
          ? songsById.get(row.legacyScope)?.title ?? row.legacyScope
          : null
        const forText = row.artist ?? (songTitle ? `piesa ${songTitle}` : 'toate piesele')
        const listOf = row.artist ? `lista lui ${row.artist}` : songTitle ? `lista pentru piesa ${songTitle}` : 'lista pentru toate piesele'
        return {
          row,
          name,
          kind: account?.kind_label || null,
          unknown: !account && accounts !== null,
          forText,
          who: row.by ? BY_WORD[row.by] : row.by_label ?? DASH,
          ask: `Scoți brandul din ${listOf}?`,
          gone: `${name ?? 'Brandul'} e scos din ${listOf}.`,
        }
      })
  }, [rows, artist, songs, songsById, accountsById, accountsByName, accounts])

  const shown = views ? (all ? views : views.slice(0, FIRST)) : null
  const total = views?.length ?? 0

  // ---------- removing a row ----------

  const removeBody = (v: View): SaveBody => {
    const r = v.row
    const brand = r.brand ?? v.name ?? ''
    if (!r.artist) return { brand, status: 'none', scope: r.legacyScope ?? SCOPE_ALL }
    if (r.account_id) return { account_id: r.account_id, artist: r.artist, status: 'none', by: 'label' }
    return { brand, artist: r.artist, status: 'none', by: 'label' }
  }

  const remove = (v: View) => {
    const k = v.row.key
    if (removingKey) return
    setRemovingKey(k)
    setRowErr(null)
    data
      .save(removeBody(v))
      .then(() => {
        setConfirmKey(null)
        say(v.gone)
        // The row and its buttons are gone: the focus goes to the section, not to the page.
        headRef.current?.focus()
      })
      .catch((err: unknown) => {
        const text = `Nu s-a scos din listă. ${errorText(err)}`
        setConfirmKey(null)
        setRowErr({ key: k, text })
        say(`${v.name ?? 'Brandul'}: ${text}`)
        setRefocus(k)
      })
      .finally(() => setRemovingKey(null))
  }

  const cancel = (k: string) => {
    if (removingKey) return
    setConfirmKey(null)
    setRefocus(k)
  }

  // ---------- adding by hand ----------

  const artistValue = artist ?? formArtist
  const chosen = formAccount ? accountsById.get(formAccount) ?? null : null
  const existing =
    formAccount && artistValue
      ? (rows ?? []).find(
          (r) => r.artist && r.account_id === formAccount && artistKey(r.artist) === artistKey(artistValue),
        ) ?? null
      : null

  let hint = 'La „De cine” rândul va arăta casa de discuri.'
  if (existing && chosen) {
    const now = `${chosen.name} e deja ${word(existing.status)} pentru ${artistValue}.`
    if (existing.status !== formStatus) hint = `${now} Salvarea îl schimbă în ${word(formStatus)}.`
    else if (existing.by !== 'label') hint = `${now} Salvarea nu schimbă starea; la „De cine” va scrie casa de discuri.`
    else hint = `${now} Salvarea nu schimbă starea.`
  }

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (saving) return
    if (!formAccount || !chosen) {
      const text = 'Alege brandul.'
      setFormErr(text)
      setMissing('brand')
      say(text)
      brandRef.current?.focus()
      return
    }
    if (!artistValue) {
      const text = 'Alege artistul.'
      setFormErr(text)
      setMissing('artist')
      say(text)
      artistRef.current?.focus()
      return
    }
    const status = formStatus
    const name = chosen.name
    const forArtist = artistValue
    setSaving(true)
    setFormErr(null)
    setMissing(null)
    data
      .save({ account_id: chosen.account_id, artist: forArtist, status, by: 'label' })
      .then(() => {
        setFormAccount('')
        say(`${name} e ${word(status)} pentru ${forArtist}.`)
        headRef.current?.focus()
      })
      .catch((err: unknown) => {
        const text = `Nu s-a salvat. ${errorText(err)}`
        setFormErr(text)
        say(text)
      })
      .finally(() => setSaving(false))
  }

  const onFormBlur = (e: FocusEvent<HTMLFormElement>) => {
    const next = e.relatedTarget
    if (!(next instanceof Node && e.currentTarget.contains(next))) setInForm(false)
  }

  const retry = (
    <button type="button" className="cn-btn" onClick={data.retry} disabled={data.retrying}>
      {data.retrying ? 'Încercăm din nou' : 'Încearcă din nou'}
    </button>
  )

  // ---------- the list ----------

  let list
  if (!views) {
    list = data.rowsError ? (
      <div className="cn-note">
        <div className="br-note__text">
          <p>Lista de branduri nu a putut fi citită de la server.</p>
          <p className="cn-small">{data.rowsError}</p>
        </div>
        {retry}
      </div>
    ) : (
      <div className="cn-note">
        <p role="status">Încărcăm lista de branduri.</p>
      </div>
    )
  } else if (views.length === 0) {
    list = (
      <div className="cn-note">
        <p className="br-note__text">
          {artist ? `Niciun brand încă pentru ${artist}.` : 'Niciun brand încă.'} Un brand ajunge aici când o cerere e
          aprobată cu „Aprobă și validează brandul” sau refuzată cu „Refuză și blochează brandul”.
        </p>
      </div>
    )
  } else {
    list = (
      <>
        <table className="cn-table br-table">
          <caption className="cn-sr">Branduri validate și blocate, cele mai noi primele</caption>
          <thead>
            <tr>
              <th scope="col" className="br-c-brand">
                Brand
              </th>
              <th scope="col" className="br-c-status">
                Stare
              </th>
              {!artist && (
                <th scope="col" className="br-c-artist">
                  Artistul
                </th>
              )}
              <th scope="col" className="br-c-who">
                De cine
              </th>
              <th scope="col" className="br-c-when">
                Când
              </th>
              <th scope="col" className="cn-r">
                <span className="cn-sr">Acțiuni</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(shown ?? []).map((v, i) => {
              const r = v.row
              const k = r.key
              const asking = confirmKey === k
              const busy = removingKey === k
              const qid = `${uid}-q${i}`
              const err = rowErr?.key === k ? rowErr.text : null
              return (
                <tr key={k} className="cn-row">
                  <td data-label="Brand">
                    {v.name ? <span className="cn-strong">{v.name}</span> : <span className="cn-muted">cont necunoscut</span>}
                    {v.kind ? (
                      <span className="cn-small">{v.kind}</span>
                    ) : v.unknown && v.name ? (
                      <span className="cn-small">cont necunoscut</span>
                    ) : null}
                    {artist && !r.artist && <span className="cn-small">{v.forText}</span>}
                  </td>
                  <td data-label="Stare">
                    <span className="br-status">
                      <Shape kind={r.status === 'approved' ? 'auto' : 'refused'} />
                      {STATUS_WORD[r.status]}
                    </span>
                  </td>
                  {!artist && <td data-label="Artistul">{v.forText}</td>}
                  <td data-label="De cine">{v.who}</td>
                  <td data-label="Când">
                    <time className="cn-num" dateTime={r.updated_at ?? undefined}>
                      {fmtAt(r.updated_at)}
                    </time>
                  </td>
                  <td data-label="" className="cn-r br-act">
                    {asking ? (
                      <div
                        className="br-confirm"
                        role="group"
                        aria-labelledby={qid}
                        onKeyDown={(e: KeyboardEvent<HTMLDivElement>) => {
                          if (e.key === 'Escape') {
                            e.preventDefault()
                            cancel(k)
                          }
                        }}
                      >
                        <span id={qid} className="br-confirm__q">
                          {v.ask}
                        </span>
                        <span className="br-confirm__btns">
                          <button
                            type="button"
                            className="cn-btn cn-btn--small"
                            aria-disabled={busy || undefined}
                            onClick={() => remove(v)}
                          >
                            {busy ? 'Se scoate' : 'Scoate'}
                          </button>
                          <button
                            type="button"
                            className="cn-btn cn-btn--small"
                            aria-disabled={busy || undefined}
                            autoFocus
                            onClick={() => cancel(k)}
                          >
                            Renunță
                          </button>
                        </span>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="cn-btn cn-btn--small"
                        ref={(el) => {
                          if (el) removeBtns.current.set(k, el)
                          else removeBtns.current.delete(k)
                        }}
                        disabled={removingKey !== null}
                        aria-label={`Scoate din listă: ${v.name ?? 'cont necunoscut'}, ${word(r.status)} pentru ${v.forText}`}
                        onClick={() => {
                          setRowErr(null)
                          setConfirmKey(k)
                        }}
                      >
                        Scoate din listă
                      </button>
                    )}
                    {err && <span className="br-msg br-msg--row">{err}</span>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>

        {total > FIRST && (
          <div className="cn-more">
            <p className="cn-small">
              {all
                ? `Toate cele ${fmtInt(total)} ${plural(total, 'brand', 'branduri', 'de branduri')}.`
                : `Primele ${FIRST} din ${fmtInt(total)} ${plural(total, 'brand', 'branduri', 'de branduri')}.`}
            </p>
            <button type="button" className="cn-btn" aria-expanded={all} onClick={() => setAll((x) => !x)}>
              {all ? `Arată doar primele ${FIRST}` : 'Arată toate'}
            </button>
          </div>
        )}
      </>
    )
  }

  // ---------- the form ----------

  const brandId = `${uid}-brand`
  const artistId = `${uid}-artist`
  const hintId = `${uid}-hint`
  const cantRead = [
    !accounts && data.accountsError ? 'Conturile nu au putut fi citite de la server.' : null,
    !artist && !songs && data.songsError ? 'Artiștii din catalog nu au putut fi citiți de la server.' : null,
  ].filter((x): x is string => x !== null)

  const brandPlaceholder = accounts
    ? accounts.length
      ? 'Alege un cont'
      : 'Niciun cont pe server'
    : data.accountsError
      ? 'Conturile nu s-au citit'
      : 'Încărcăm conturile'
  const artistPlaceholder = songs
    ? artistOptions.length
      ? 'Alege artistul'
      : 'Niciun artist în catalog'
    : data.songsError
      ? 'Artiștii nu s-au citit'
      : 'Încărcăm artiștii'

  return (
    <section className="cn-section br" aria-labelledby={`${uid}-h`}>
      <div className="cn-section__head">
        <div>
          <h2 id={`${uid}-h`} ref={headRef} tabIndex={-1}>
            Branduri validate și blocate
          </h2>
          <p className="cn-sub">
            Un brand validat primește pe loc piesele artistului și în categoriile pe „Doar cu acord”. Nu trece peste
            „Niciodată”, peste verificarea drepturilor sau peste limita pentru campanii mari. Un brand blocat nu
            primește nicio piesă a artistului.
          </p>
        </div>
      </div>

      {views && data.rowsError && (
        <div className="cn-note">
          <div className="br-note__text">
            <p>Lista nu s-a actualizat la ultima încercare. Arătăm ultima primită.</p>
            <p className="cn-small">{data.rowsError}</p>
          </div>
          {retry}
        </div>
      )}

      {list}

      <details className="br-add">
        <summary className="br-add__sum">Adaugă un brand în numele unui artist</summary>
        <div className="br-add__body">
          <p className="cn-small br-add__lead">
            De obicei un brand ajunge aici dintr-o cerere. Aici îl adaugi de mână, în numele artistului, pentru toate
            piesele lui.
          </p>
          {cantRead.length > 0 && (
            <div className="cn-note">
              <div className="br-note__text">
                {cantRead.map((t) => (
                  <p key={t}>{t}</p>
                ))}
              </div>
              {retry}
            </div>
          )}
          <form
            className="br-form"
            onSubmit={submit}
            noValidate
            aria-label="Adaugă un brand în numele unui artist"
            onFocus={() => setInForm(true)}
            onBlur={onFormBlur}
          >
            <div className="br-field br-field--grow">
              <label htmlFor={brandId} className="cn-label">
                Brandul
              </label>
              <span className="cn-select br-select">
                <select
                  id={brandId}
                  ref={brandRef}
                  value={formAccount}
                  disabled={!accounts?.length}
                  aria-invalid={missing === 'brand' || undefined}
                  onChange={(e) => {
                    setFormAccount(e.target.value)
                    setFormErr(null)
                    setMissing(null)
                  }}
                >
                  <option value="">{brandPlaceholder}</option>
                  {sortedAccounts.map((a) => (
                    <option key={a.account_id} value={a.account_id}>
                      {a.kind_label ? `${a.name} · ${a.kind_label}` : a.name}
                    </option>
                  ))}
                </select>
              </span>
            </div>
            <div className="br-field br-field--grow">
              <label htmlFor={artistId} className="cn-label">
                {artist ? 'Artistul, din filtrul consolei' : 'Artistul'}
              </label>
              <span className={`cn-select br-select${artist ? ' br-select--locked' : ''}`}>
                <select
                  id={artistId}
                  ref={artistRef}
                  value={artistValue}
                  disabled={!!artist || !artistOptions.length}
                  aria-invalid={missing === 'artist' || undefined}
                  onChange={(e) => {
                    setFormArtist(e.target.value)
                    setFormErr(null)
                    setMissing(null)
                  }}
                >
                  {!artist && <option value="">{artistPlaceholder}</option>}
                  {artistOptions.map((a) => (
                    <option key={a} value={a}>
                      {a}
                    </option>
                  ))}
                </select>
              </span>
            </div>
            <div className="br-field">
              <span className="cn-label" aria-hidden="true">
                Stare
              </span>
              <ShapeRadios
                words
                name={`${uid}-status`}
                label="Stare"
                options={STATUS_OPTIONS}
                value={formStatus}
                onChange={(s) => {
                  setFormStatus(s)
                  setFormErr(null)
                }}
              />
            </div>
            <button type="submit" className="cn-btn" aria-disabled={saving || undefined} aria-describedby={hintId}>
              {saving ? 'Se salvează' : 'Salvează'}
            </button>
            <p id={hintId} className="cn-small br-hint">
              {hint}
            </p>
            {formErr && <p className="br-msg">{formErr}</p>}
          </form>
        </div>
      </details>

      <p className="cn-sr" aria-live="polite">
        {announce.text}
        {announce.n % 2 ? ' ' : ''}
      </p>
    </section>
  )
}
