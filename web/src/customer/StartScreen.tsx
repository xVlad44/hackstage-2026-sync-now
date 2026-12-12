import { useState, type ChangeEvent, type MouseEvent } from 'react'
import type { Options } from '../api'
import { MAX_UPLOAD_BYTES } from './model'
import { ChipChoice, Notice } from './ui'

export default function StartScreen({
  options,
  kind,
  category,
  onKind,
  onCategory,
  onFile,
  onBrief,
}: {
  options: Options
  kind: string | null
  category: string | null
  onKind: (v: string) => void
  onCategory: (v: string) => void
  onFile: (file: File) => void
  onBrief: () => void
}) {
  const [error, setError] = useState<string | null>(null)
  const ready = Boolean(kind && category)
  const missing = !kind && !category ? 'cine ești și ce promovezi' : !kind ? 'cine ești' : 'ce promovezi'

  const guard = (e: MouseEvent) => {
    if (!ready) {
      e.preventDefault()
      setError(`Alege mai întâi ${missing}.`)
    }
  }

  const picked = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (file.type && !file.type.startsWith('video/')) {
      setError('Fișierul ales nu este un video. Filmează din nou sau alege un clip video.')
      return
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setError('Clipul are peste 200 MB. Filmează unul mai scurt, de circa 10 secunde.')
      return
    }
    if (file.size === 0) {
      setError('Clipul este gol. Filmează din nou.')
      return
    }
    setError(null)
    onFile(file)
  }

  return (
    <main className="screen">
      <header className="intro">
        <h1>Un hit pe clipul produsului tău</h1>
        <p className="lead">
          Filmezi 10 secunde. Primești o piesă din catalogul casei de discuri, tăiată pe frază și montată pe bătăi, cu
          un preț exemplu și o licență draft.
        </p>
        <ol className="how">
          <li>
            <span className="how-n num">1</span>Filmezi 10 secunde sau scrii un brief
          </li>
          <li>
            <span className="how-n num">2</span>Alegem piesa din catalog și o tăiem pe frază
          </li>
          <li>
            <span className="how-n num">3</span>Primești montajul pe bătăi și licența draft
          </li>
        </ol>
      </header>

      <div className="pane">
        <ChipChoice
          legend="Cine ești"
          name="kind"
          options={options.customer_kinds}
          value={kind}
          onChange={(v) => {
            onKind(v)
            setError(null)
          }}
        />
        <ChipChoice
          legend="Ce promovezi"
          name="category"
          options={options.categories}
          value={category}
          onChange={(v) => {
            onCategory(v)
            setError(null)
          }}
        />

        {error && <Notice tone="accent" title={error} />}

        <div className="actions">
          <label className={ready ? 'btn btn-primary file-btn' : 'btn btn-primary file-btn is-waiting'}>
            <input
              className="visually-hidden"
              type="file"
              accept="video/*"
              capture="environment"
              onClick={guard}
              onChange={picked}
            />
            Filmează 10 secunde
          </label>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              if (!ready) {
                setError(`Alege mai întâi ${missing}.`)
                return
              }
              onBrief()
            }}
          >
            Scrie un brief
          </button>
          {!ready && !error && <p className="label hint">Alege {missing}, apoi filmează.</p>}
        </div>
      </div>
    </main>
  )
}
