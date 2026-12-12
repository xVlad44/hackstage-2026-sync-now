// "Branduri validate și blocate": brands the artist lets through (Validat) or always refuses (Blocat), for one song
// or for all songs. Reads the brands part of GET /api/rules through the shared feed in rulesApi.ts; adds and
// removes in place through PUT /api/brands (status "none" removes an entry).

import { useId, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { isMock } from '../../api'
import type { SectionProps } from './types'
import { BRAND_LABEL, SCOPE_ALL, errorText, retryRules, saveBrand, textKey, useRulesFeed } from './rulesApi'
import type { BrandEntry, BrandStatus, SongRules } from './rulesApi'
import { Busy, Note, Shape, ShapeRadios, fmtWhen, omit, useFlash } from './rulesParts'
import type { RadioOption } from './rulesParts'
import './rules.css'

const STATUS_OPTIONS: RadioOption<BrandStatus>[] = [
  { id: 'approved', label: BRAND_LABEL.approved, shape: 'auto' },
  { id: 'blocked', label: BRAND_LABEL.blocked, shape: 'refused' },
]

const rowKey = (b: BrandEntry) => `${textKey(b.brand)}|${b.scope}`
const cleanName = (s: string) => s.split(/\s+/).filter(Boolean).join(' ').slice(0, 80)

export default function BrandsSection({ artist }: SectionProps) {
  const mock = useMemo(() => isMock(), [])
  const feed = useRulesFeed(!mock)
  const data = feed.data
  const uid = useId()

  const [name, setName] = useState('')
  const [status, setStatus] = useState<BrandStatus>('approved')
  const [scope, setScope] = useState<string>(SCOPE_ALL)
  const [busy, setBusy] = useState(false)
  const [formMsg, setFormMsg] = useState<{ text: string; bad: boolean } | null>(null)
  const [removing, setRemoving] = useState<Record<string, true>>({})
  const [rowMsgs, showRowMsg] = useFlash()
  const [announce, setAnnounce] = useState('')
  const nameRef = useRef<HTMLInputElement>(null)
  const headRef = useRef<HTMLHeadingElement>(null)

  const songs = data?.songs
  const songById = useMemo(() => new Map((songs ?? []).map((s) => [s.song_id, s] as const)), [songs])
  const artistKey = textKey(artist ?? '')
  const isArtists = (s: SongRules | undefined) => !!s && textKey(s.artist).includes(artistKey)

  const scopeSongs = useMemo(
    () =>
      (songs ?? [])
        .filter((s) => !artistKey || textKey(s.artist).includes(artistKey))
        .slice()
        .sort((a, b) => a.title.localeCompare(b.title, 'ro')),
    [songs, artistKey],
  )
  const scopeValue = scope === SCOPE_ALL || scopeSongs.some((s) => s.song_id === scope) ? scope : SCOPE_ALL

  const brands = (data?.brands ?? []).filter(
    (b) => !artistKey || b.scope === SCOPE_ALL || isArtists(songById.get(b.scope)),
  )

  const scopeText = (sc: string) =>
    sc === SCOPE_ALL ? 'toate piesele' : `piesa ${songById.get(sc)?.title ?? sc}`

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (busy) return
    const brand = cleanName(name)
    if (!brand) {
      setFormMsg({ text: 'Scrie numele brandului.', bad: true })
      setAnnounce('Scrie numele brandului.')
      nameRef.current?.focus()
      return
    }
    const sc = scopeValue
    const existed = (data?.brands ?? []).some((b) => textKey(b.brand) === textKey(brand) && b.scope === sc)
    setBusy(true)
    setFormMsg(null)
    saveBrand({ brand, status, scope: sc })
      .then(() => {
        const text = `${existed ? 'Actualizat' : 'Adăugat'}: ${brand}, ${BRAND_LABEL[status]}, pentru ${scopeText(sc)}.`
        setName('')
        setFormMsg({ text, bad: false })
        setAnnounce(text)
        nameRef.current?.focus()
      })
      .catch((err: unknown) => {
        const text = `Nu s-a salvat: ${errorText(err)}`
        setFormMsg({ text, bad: true })
        setAnnounce(text)
      })
      .finally(() => setBusy(false))
  }

  const remove = (b: BrandEntry) => {
    const k = rowKey(b)
    if (removing[k]) return
    setRemoving((r) => ({ ...r, [k]: true }))
    saveBrand({ brand: b.brand, status: 'none', scope: b.scope })
      .then(() => {
        setAnnounce(`Șters: ${b.brand}, ${BRAND_LABEL[b.status]}, pentru ${scopeText(b.scope)}.`)
        // The button that had focus is gone: put focus back on the section, not on the page.
        headRef.current?.focus()
      })
      .catch((err: unknown) => {
        showRowMsg(k, `Nu s-a șters: ${errorText(err)}`)
        setAnnounce(`${b.brand} nu s-a șters. ${errorText(err)}`)
      })
      .finally(() => setRemoving((r) => omit(r, k)))
  }

  const retry = (
    <button type="button" className="cn-btn" onClick={retryRules} disabled={feed.retrying}>
      {feed.retrying ? 'Încercăm din nou' : 'Încearcă din nou'}
    </button>
  )

  let body
  if (mock) {
    body = (
      <Note>
        <p>Niciun brand validat sau blocat.</p>
        <p className="cn-small">Brandurile se citesc doar de la server, iar consola e acum în modul exemplu.</p>
      </Note>
    )
  } else if (!data) {
    body = feed.error ? (
      <Note action={retry}>
        <p>Brandurile nu au putut fi citite de la server.</p>
        <p className="cn-small">{feed.error}</p>
      </Note>
    ) : (
      <Note>
        <p className="ru-loading">
          <Busy /> Încărcăm brandurile validate și blocate.
        </p>
      </Note>
    )
  } else {
    body = (
      <>
        {feed.error && (
          <Note action={retry}>
            <p>Lista nu s-a actualizat la ultima încercare. Arătăm ultima primită.</p>
            <p className="cn-small">{feed.error}</p>
          </Note>
        )}

        <form className="ru-brand-form" onSubmit={submit} noValidate aria-labelledby={`${uid}-add`}>
          <p id={`${uid}-add`} className="cn-strong ru-form-title">
            Adaugă un brand
          </p>
          <label className="ru-field ru-field--grow">
            <span className="cn-label">Brandul</span>
            <input
              ref={nameRef}
              className="input ru-input"
              value={name}
              maxLength={80}
              autoComplete="off"
              placeholder="Cafeneaua Exemplu"
              aria-invalid={formMsg?.bad && !name.trim() ? true : undefined}
              onChange={(e) => {
                setName(e.target.value)
                if (formMsg) setFormMsg(null)
              }}
            />
          </label>
          <div className="ru-field">
            <span className="cn-label" aria-hidden="true">
              Stare
            </span>
            <ShapeRadios
              words
              name={`${uid}-status`}
              label="Stare"
              options={STATUS_OPTIONS}
              value={status}
              onChange={setStatus}
            />
          </div>
          <label className="ru-field ru-field--grow">
            <span className="cn-label">Pentru</span>
            <span className="ru-select-wrap">
              <select className="input ru-input ru-select" value={scopeValue} onChange={(e) => setScope(e.target.value)}>
                <option value={SCOPE_ALL}>Toate piesele</option>
                {scopeSongs.length > 0 && (
                  <optgroup label={artist ? `O piesă a lui ${artist}` : 'O singură piesă'}>
                    {scopeSongs.map((s) => (
                      <option key={s.song_id} value={s.song_id}>
                        {s.title}
                        {s.artist ? `, ${s.artist}` : ''}
                      </option>
                    ))}
                  </optgroup>
                )}
              </select>
            </span>
          </label>
          <button type="submit" className="cn-btn ru-primary" disabled={busy}>
            {busy ? (
              <>
                <Busy /> Se salvează
              </>
            ) : (
              'Adaugă brandul'
            )}
          </button>
          {formMsg && <p className={formMsg.bad ? 'ru-msg ru-form-msg' : 'ru-form-msg'}>{formMsg.text}</p>}
        </form>

        {brands.length === 0 ? (
          <Note>
            <p>Niciun brand validat sau blocat.</p>
            {artist && <p className="cn-small">Nici pentru piesele lui {artist}, nici pentru toate piesele.</p>}
          </Note>
        ) : (
          <table className="cn-table ru-brands">
            <caption className="cn-sr">Branduri validate și blocate</caption>
            <thead>
              <tr>
                <th scope="col">Brand</th>
                <th scope="col">Stare</th>
                <th scope="col">Pentru</th>
                <th scope="col">Setat</th>
                <th scope="col" className="cn-r">
                  <span className="cn-sr">Acțiuni</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {brands.map((b) => {
                const k = rowKey(b)
                const song = b.scope === SCOPE_ALL ? undefined : songById.get(b.scope)
                const gone = !!removing[k]
                return (
                  <tr key={k} className="cn-row">
                    <td data-label="Brand">
                      <span className="cn-strong">{b.brand}</span>
                    </td>
                    <td data-label="Stare">
                      <span className="ru-status">
                        <Shape kind={b.status === 'approved' ? 'auto' : 'refused'} />
                        {BRAND_LABEL[b.status]}
                      </span>
                    </td>
                    <td data-label="Pentru">
                      {b.scope === SCOPE_ALL ? (
                        'Toate piesele'
                      ) : (
                        <>
                          <span>{song?.title ?? `Piesa ${b.scope}`}</span>
                          {song?.artist && <span className="cn-small">{song.artist}</span>}
                        </>
                      )}
                    </td>
                    <td data-label="Setat">
                      <time className="cn-num" dateTime={b.updated_at ?? undefined}>
                        {fmtWhen(b.updated_at)}
                      </time>
                    </td>
                    <td data-label="" className="cn-r">
                      <button
                        type="button"
                        className="cn-btn"
                        disabled={gone}
                        aria-label={`Șterge ${b.brand}, ${BRAND_LABEL[b.status]}, pentru ${scopeText(b.scope)}`}
                        onClick={() => remove(b)}
                      >
                        {gone ? 'Se șterge' : 'Șterge'}
                      </button>
                      {rowMsgs[k] && <span className="ru-msg ru-row-msg">{rowMsgs[k]}</span>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </>
    )
  }

  return (
    <section className="cn-section ru-section" aria-labelledby={`${uid}-h`}>
      <div className="cn-section__head">
        <div>
          <h2 id={`${uid}-h`} ref={headRef} tabIndex={-1}>
            Branduri validate și blocate
          </h2>
          <p className="cn-sub">
            Un brand validat primește draftul pe loc și unde industria cere acordul artistului, dar nu trece peste
            „Niciodată”. Un brand blocat e refuzat mereu.
            {artist ? ` Aici: brandurile pentru piesele lui ${artist} și cele pentru toate piesele.` : ''}
          </p>
        </div>
      </div>
      {body}
      <p className="cn-sr" aria-live="polite">
        {announce}
      </p>
    </section>
  )
}
