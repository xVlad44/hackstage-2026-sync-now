// "Catalog etichetat automat": every song with the tags the engine read for it, a filter row above, the first dozen
// and a button for the rest. Two sources, labelled apart so they never read as one claim: "Sunet" (mood words, tempo
// and energy from the audio analysis) and "Versuri" (the mood of the words, from the text notes). A happy-sounding
// song with bitter lyrics is a real song, not a contradiction, and nothing in the data says which tag is wrong, so no
// tag is dropped: the labels are the fix. Language and genre come from the notes and sit under the title. The tags
// are made automatically and nobody has checked them, so the note says so and the lyric notes stay neutral: one plain
// chip, the words behind it only on request.

import { creditsInclude } from '../data'
import { useId, useMemo, useState } from 'react'
import type { SectionProps } from './types'
import { fetchTaggedCatalogue } from './insightsApi'
import type { SongTags, TaggedSong } from './insightsApi'
import { InState, RetryButton, StaleLine, fold, usePoll } from './insightsShared'
import { fmtInt, plural, tierLabel } from '../words'
import './insights.css'

const POLL_MS = 30000
const FIRST = 12
const NOTE = 'Etichete automate, neverificate.'

const MOOD: Record<string, string> = {
  warm: 'cald',
  bright: 'luminos',
  energetic: 'energic',
  calm: 'calm',
  dark: 'întunecat',
  happy: 'vesel',
  joyful: 'vesel',
  sad: 'trist',
  melancholic: 'melancolic',
  melancholy: 'melancolic',
  uplifting: 'optimist',
  moody: 'atmosferic',
  easy: 'lejer',
  punchy: 'percutant',
  romantic: 'romantic',
  chill: 'relaxat',
  relaxed: 'relaxat',
  aggressive: 'agresiv',
  dreamy: 'visător',
  playful: 'jucăuș',
  epic: 'epic',
  tense: 'tensionat',
  groovy: 'cu groove',
  nostalgic: 'nostalgic',
  intense: 'intens',
  mellow: 'domol',
  upbeat: 'antrenant',
  festive: 'festiv',
  emotional: 'emoționant',
  powerful: 'puternic',
  soft: 'blând',
  gentle: 'blând',
  danceable: 'dansant',
  dance: 'dansant',
  confident: 'sigur pe el',
  hopeful: 'plin de speranță',
  peaceful: 'liniștit',
  dramatic: 'dramatic',
  fun: 'amuzant',
}

const LANGUAGE: Record<string, string> = {
  ro: 'română',
  en: 'engleză',
  es: 'spaniolă',
  fr: 'franceză',
  it: 'italiană',
  de: 'germană',
  hu: 'maghiară',
  pt: 'portugheză',
  ru: 'rusă',
  instrumental: 'fără versuri',
}

const FLAG: Record<string, string> = {
  explicit_language: 'limbaj explicit',
  sexual: 'referințe sexuale',
  alcohol: 'alcool',
  drugs: 'droguri',
  violence: 'violență',
}

const BASIS: Record<string, string> = {
  lyrics: 'din versuri',
  captions: 'din subtitrări',
  title: 'doar din titlu',
}

const TEMPOS = ['lent', 'mediu', 'rapid']
const ENERGIES = ['calmă', 'medie', 'ridicată']

const bpmFmt = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 0 })
const energyFmt = new Intl.NumberFormat('ro-RO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

const moodWord = (m: string) => MOOD[m.toLowerCase()] ?? m
const languageName = (code: string) => LANGUAGE[code] ?? code.toUpperCase()
const piese = (n: number) => `${fmtInt(n)} ${plural(n, 'piesă', 'piese', 'de piese')}`

interface Chip {
  key: string
  k?: string
  v: string
  title?: string
}

/** What the audio analysis heard: mood words, tempo, energy. */
function soundChips(t: SongTags): Chip[] {
  const chips: Chip[] = t.moods.map((m, i) => ({ key: `m${i}-${m}`, v: moodWord(m) }))
  if (t.tempoLabel || t.tempoBpm !== null) {
    const bpm = t.tempoBpm !== null ? `${bpmFmt.format(t.tempoBpm)} BPM` : null
    chips.push({ key: 'tempo', k: 'tempo', v: [t.tempoLabel, bpm].filter(Boolean).join(', ') })
  }
  if (t.energyLabel || t.energy !== null) {
    chips.push({
      key: 'energy',
      k: 'energie',
      v: t.energyLabel ?? `${energyFmt.format(t.energy ?? 0)} din 1`,
      title: t.energy !== null ? `Energie ${energyFmt.format(t.energy)} din 1, citită din analiza sunetului` : undefined,
    })
  }
  return chips
}

/** Language and genre, from the notes: one quiet line under the title. */
function aboutLine(t: SongTags | null): string | null {
  if (!t) return null
  const parts = [t.language ? `limba ${languageName(t.language)}` : null, t.genre ? `gen ${t.genre}` : null]
  const line = parts.filter((x): x is string => x !== null).join(' · ')
  return line || null
}

function TagGroup({ name, what, chips, song }: { name: string; what: string; chips: Chip[]; song: string }) {
  return (
    <div className="in-taggroup">
      <span className="in-taggroup__k" title={what}>
        {name}
      </span>
      <ul className="cn-chips" aria-label={`${name}, ${what}, pentru ${song}`}>
        {chips.map((c) => (
          <li key={c.key} className="cn-chip" title={c.title}>
            {c.k && <span className="in-k">{c.k} </span>}
            {c.v}
          </li>
        ))}
      </ul>
    </div>
  )
}

function flagText(t: SongTags): string {
  const what = t.flags.map((f) => FLAG[f] ?? f.replace(/_/g, ' ')).join(', ')
  const basis = t.basis ? BASIS[t.basis] ?? null : null
  return `Notă automată, neverificată${basis ? `, citită ${basis}` : ''}: ${what}.`
}

function haystack(s: TaggedSong): string {
  const t = s.tags
  const parts = [s.title, s.artist ?? '']
  if (t) {
    parts.push(...t.moods, ...t.moods.map(moodWord), ...t.lyricMood, t.genre ?? '', t.theme ?? '')
    if (t.language) parts.push(languageName(t.language))
  }
  return fold(parts.join(' '))
}

function countBy(songs: TaggedSong[], pick: (t: SongTags) => string | null): Map<string, number> {
  const m = new Map<string, number>()
  for (const s of songs) {
    const v = s.tags ? pick(s.tags) : null
    if (v) m.set(v, (m.get(v) ?? 0) + 1)
  }
  return m
}

/** Choices for one filter: the fixed order first, then anything else the data has, the chosen value always kept. */
function choices(counts: Map<string, number>, fixed: string[], chosen: string): { value: string; n: number }[] {
  const values = [...fixed.filter((v) => counts.has(v)), ...[...counts.keys()].filter((v) => !fixed.includes(v)).sort()]
  if (chosen && !values.includes(chosen)) values.push(chosen)
  return values.map((value) => ({ value, n: counts.get(value) ?? 0 }))
}

function Filter({
  label,
  value,
  onChange,
  options,
  name,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: { value: string; n: number }[]
  name: (v: string) => string
}) {
  const id = useId()
  return (
    <div className="in-filter">
      <label className="cn-label" htmlFor={id}>
        {label}
      </label>
      <span className="cn-select">
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Toate</option>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {`${name(o.value)}, ${piese(o.n)}`}
            </option>
          ))}
        </select>
      </span>
    </div>
  )
}

function SongRow({ song }: { song: TaggedSong }) {
  const t = song.tags
  const sound = t ? soundChips(t) : []
  const lyrics: Chip[] = t ? t.lyricMood.map((m, i) => ({ key: `l${i}-${m}`, v: m })) : []
  const meta = [song.artist, song.tierLabel ?? (song.tier ? tierLabel(song.tier) : null)].filter((x): x is string => !!x)
  const about = aboutLine(t)
  return (
    <li className="in-song">
      <div className="in-song__id">
        <span className="cn-strong">{song.title}</span>
        {meta.length > 0 && <span className="cn-small">{meta.join(' · ')}</span>}
        {about && <span className="cn-small">{about}</span>}
      </div>

      <div className="in-song__tags">
        {sound.length > 0 && <TagGroup name="Sunet" what="citit din înregistrare" chips={sound} song={song.title} />}
        {lyrics.length > 0 && <TagGroup name="Versuri" what="citite din text" chips={lyrics} song={song.title} />}
        {sound.length === 0 && lyrics.length === 0 && (
          <p className="cn-muted in-none">
            {t ? 'Fără etichete: nu a fost nimic de citit pentru această piesă.' : 'Fără etichete de la server pentru această piesă.'}
          </p>
        )}
      </div>

      {t && (t.theme || t.flags.length > 0) && (
        <div className="in-song__about">
          {t.theme && (
            <p className="in-theme">
              <span className="cn-label">Despre</span>
              {t.theme}
            </p>
          )}
          {t.flags.length > 0 && (
            <details className="in-flag">
              <summary className="in-flag__sum" title={flagText(t)}>
                <span className="cn-chip in-flag__chip">notă pe versuri</span>
              </summary>
              <p className="in-flag__text">{flagText(t)}</p>
            </details>
          )}
        </div>
      )}
    </li>
  )
}

export default function CatalogueTagsSection({ artist }: SectionProps) {
  const poll = usePoll(fetchTaggedCatalogue, POLL_MS)
  const cat = poll.data
  const [lang, setLang] = useState('')
  const [tempo, setTempo] = useState('')
  const [energy, setEnergy] = useState('')
  const [query, setQuery] = useState('')
  const [all, setAll] = useState(false)
  const searchId = useId()

  const mine = useMemo(() => {
    const songs = cat?.songs ?? []
    if (!artist) return songs
    // Same matching as the console's artist view: a credit like "A feat. B" counts for both artists.
    return songs.filter((s) => creditsInclude(s.artist, artist))
  }, [cat, artist])

  const langs = useMemo(() => countBy(mine, (t) => t.language), [mine])
  const tempos = useMemo(() => countBy(mine, (t) => t.tempoLabel), [mine])
  const energies = useMemo(() => countBy(mine, (t) => t.energyLabel), [mine])
  const langOrder = useMemo(() => [...langs.entries()].sort((a, b) => b[1] - a[1]).map(([k]) => k), [langs])

  const filtered = useMemo(() => {
    const words = fold(query).split(' ').filter(Boolean)
    return mine.filter((s) => {
      const t = s.tags
      if (lang && t?.language !== lang) return false
      if (tempo && t?.tempoLabel !== tempo) return false
      if (energy && t?.energyLabel !== energy) return false
      if (words.length) {
        const hay = haystack(s)
        if (!words.every((w) => hay.includes(w))) return false
      }
      return true
    })
  }, [mine, lang, tempo, energy, query])

  const filtering = !!(lang || tempo || energy || query.trim())
  const shown = all ? filtered : filtered.slice(0, FIRST)
  const note = cat?.note ?? NOTE
  const clear = () => {
    setLang('')
    setTempo('')
    setEnergy('')
    setQuery('')
  }

  const ready = cat !== null && cat.hasTags

  return (
    <section className="cn-section in-sec" aria-labelledby="in-tags-h">
      <div className="cn-section__head">
        <div>
          <h2 id="in-tags-h">Catalog etichetat automat</h2>
          <p className="cn-sub">
            Sunetul e citit din înregistrare, versurile din text, așa că pot spune lucruri diferite: o piesă luminoasă
            poate avea versuri amare.{artist ? ` Filtrat pe artist: ${artist}.` : ''}
          </p>
        </div>
        <p className="cn-tag in-autonote">{note}</p>
      </div>

      {poll.status === 'loading' && (
        <InState>
          <p>Încărcăm catalogul și etichetele.</p>
        </InState>
      )}

      {(poll.status === 'unavailable' || (cat && !cat.hasTags && cat.songs.length > 0)) && (
        <InState>
          <p className="in-state__main">Etichetele nu sunt disponibile încă.</p>
          <p>Serverul nu le trimite încă; apar aici după ce este repornit.</p>
        </InState>
      )}

      {poll.status === 'error' && (
        <InState action={<RetryButton onRetry={poll.retry} retrying={poll.retrying} />}>
          <p className="in-state__main">Catalogul nu a putut fi citit de la server.</p>
          <p>Încercăm din nou singuri.</p>
        </InState>
      )}

      {(poll.status === 'mock' || (cat && cat.songs.length === 0)) && (
        <InState>
          <p className="in-state__main">Nicio piesă în catalog încă.</p>
          <p>Piesele apar aici, cu etichetele lor, după ce sunt adăugate în catalog.</p>
        </InState>
      )}

      {ready && poll.stale && <StaleLine lastOk={poll.lastOk} what="Etichetele" />}

      {ready && artist && mine.length === 0 && (
        <InState>
          <p className="in-state__main">Nicio piesă de {artist} în catalog.</p>
        </InState>
      )}

      {ready && mine.length > 0 && (
        <>
          <div className="in-filters" role="search" aria-label="Filtrează piesele">
            <Filter
              label="Limba"
              value={lang}
              onChange={setLang}
              options={choices(langs, langOrder, lang)}
              name={languageName}
            />
            <Filter label="Tempo" value={tempo} onChange={setTempo} options={choices(tempos, TEMPOS, tempo)} name={(v) => v} />
            <Filter
              label="Energie"
              value={energy}
              onChange={setEnergy}
              options={choices(energies, ENERGIES, energy)}
              name={(v) => v}
            />
            <div className="in-filter in-filter--search">
              <label className="cn-label" htmlFor={searchId}>
                Caută
              </label>
              <input
                id={searchId}
                type="search"
                className="input in-input"
                placeholder="titlu, artist, gen sau temă"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                autoComplete="off"
              />
            </div>
          </div>

          <p className="in-count" role="status">
            {filtering
              ? `${plural(filtered.length, 'Se potrivește', 'Se potrivesc', 'Se potrivesc')} ${piese(filtered.length)} din ${fmtInt(mine.length)}.`
              : `${piese(mine.length)} în catalog${artist ? `, de ${artist}` : ''}.`}
            {filtered.length > FIRST && !all ? ` Arătăm primele ${fmtInt(FIRST)}.` : ''}
          </p>

          {filtered.length === 0 ? (
            <InState action={<button type="button" className="cn-btn" onClick={clear}>Șterge filtrele</button>}>
              <p className="in-state__main">Nicio piesă nu se potrivește filtrelor.</p>
            </InState>
          ) : (
            <ul className="in-songs">
              {shown.map((s) => (
                <SongRow key={s.songId} song={s} />
              ))}
            </ul>
          )}

          {filtered.length > FIRST && (
            <div className="in-more">
              <button type="button" className="cn-btn" aria-expanded={all} onClick={() => setAll((v) => !v)}>
                {all ? `Arată doar primele ${fmtInt(FIRST)}` : `Arată toate cele ${piese(filtered.length)}`}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
