// The team's list of rehearsed scenes (a laptop or a phone, 390 first). Each scene opens the customer's flow in a
// new tab, or the projector page with that scene ready to start. Not linked from the customer's flow.

import { useEffect, useState, type ReactNode } from 'react'
import { isMock } from '../api'
import { fetchScenes, type Scene } from '../customer/contracts'
import { countOf, fetchScenesMeta, sceneFlowUrl, withMock, type ScenesMeta } from './stageApi'
import './stage.css'

type State =
  | { kind: 'mock' }
  | { kind: 'loading' }
  | { kind: 'ok'; scenes: Scene[]; meta: ScenesMeta | null }
  | { kind: 'error'; message: string }

function messageOf(e: unknown): string {
  if (e instanceof Error && e.message) return e.message
  return 'Eroare necunoscută.'
}

function NewTab() {
  return <span className="visually-hidden"> (se deschide într-un tab nou)</span>
}

function SceneCard({ scene }: { scene: Scene }) {
  const headId = `st-scene-${scene.scene_id}`
  return (
    <li className="panel st-card">
      <div className="st-card__head">
        <h2 id={headId} className="st-card__title">
          {scene.label}
        </h2>
        <div className="st-card__tags">
          {scene.ready ? (
            <span className="status tone-ok">
              <span className="dot" aria-hidden="true" />
              Pregătită
            </span>
          ) : (
            <span className="status tone-accent">
              <span className="dot" aria-hidden="true" />
              Are probleme
            </span>
          )}
          {scene.pinned && (
            <span className="status tone-idle">
              <span className="dot" aria-hidden="true" />
              Rulare salvată
            </span>
          )}
        </div>
      </div>

      <p className="st-card__brand">{scene.brand_name ?? 'Contul scenei nu există'}</p>

      <div className="st-card__expect">
        <p className="label">Ce trebuie să se întâmple</p>
        <p>{scene.expect ?? 'Scena nu spune ce trebuie să se întâmple.'}</p>
      </div>

      {!scene.ready && (
        <div className="st-card__problems">
          <p className="label">De rezolvat înainte de scenă</p>
          <ul>
            {(scene.problems.length ? scene.problems : ['Serverul nu spune ce lipsește.']).map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ul>
        </div>
      )}

      {scene.ready ? (
        <div className="st-card__actions">
          <a className="btn btn-primary" href={sceneFlowUrl(scene.scene_id)} target="_blank" rel="noopener noreferrer">
            Pornește pe telefon
            <NewTab />
          </a>
          <a
            className="btn btn-secondary"
            href={withMock(`/stage?scene=${encodeURIComponent(scene.scene_id)}`)}
            target="_blank"
            rel="noopener noreferrer"
          >
            Pornește pe proiector
            <NewTab />
          </a>
        </div>
      ) : (
        <p className="st-card__blocked">Se poate porni după ce problemele de mai sus sunt rezolvate.</p>
      )}
    </li>
  )
}

function readyLine(ready: number, count: number): string {
  if (ready === count) return count === 1 ? 'Scena e pregătită.' : `Toate cele ${countOf(count, 'scenă', 'scene')} sunt pregătite.`
  return `${ready} din ${countOf(count, 'scenă', 'scene')} ${ready === 1 ? 'e pregătită' : 'sunt pregătite'}.`
}

export default function LauncherPage() {
  const mock = isMock()
  const [state, setState] = useState<State>(() => (mock ? { kind: 'mock' } : { kind: 'loading' }))
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const prev = document.title
    document.title = 'SYNC NOW · scene repetate'
    return () => {
      document.title = prev
    }
  }, [])

  useEffect(() => {
    if (mock) return
    let alive = true
    const ctrl = new AbortController()
    setState({ kind: 'loading' })
    Promise.allSettled([fetchScenes(ctrl.signal), fetchScenesMeta(ctrl.signal)]).then(([a, b]) => {
      if (!alive) return
      if (a.status === 'rejected') {
        setState({ kind: 'error', message: messageOf(a.reason) })
        return
      }
      setState({ kind: 'ok', scenes: a.value, meta: b.status === 'fulfilled' ? b.value : null })
    })
    return () => {
      alive = false
      ctrl.abort()
    }
  }, [mock, attempt])

  const retry = () => setAttempt((n) => n + 1)

  let body: ReactNode
  if (state.kind === 'mock') {
    body = (
      <div className="notice st-empty">
        <p className="notice-title">Modul de probă nu citește scenele</p>
        <p>Scenele repetate vin de pe server. Deschide pagina fără ?mock=1 ca să le vezi.</p>
      </div>
    )
  } else if (state.kind === 'loading') {
    body = (
      <p className="st-launch__status" role="status">
        Citim scenele repetate de pe server
      </p>
    )
  } else if (state.kind === 'error') {
    body = (
      <div className="notice st-empty" role="alert">
        <p className="notice-title">Scenele nu se pot citi</p>
        <p>{state.message}</p>
        <button type="button" className="btn btn-secondary" onClick={retry}>
          Încearcă din nou
        </button>
      </div>
    )
  } else {
    const meta = state.meta
    body = (
      <>
        {meta && meta.problems.length > 0 && (
          <div className="notice st-empty">
            <p className="notice-title">Fișierele de date au probleme</p>
            <ul className="st-launch__problems">
              {meta.problems.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          </div>
        )}
        {meta && meta.pinsOn === false && (
          <div className="notice st-empty">
            <p className="notice-title">Rulările salvate sunt oprite pe server</p>
            <p>Nicio scenă nu redă acum o rulare salvată din repetiție.</p>
          </div>
        )}
        {state.scenes.length === 0 ? (
          <div className="notice st-empty">
            <p className="notice-title">Nicio scenă repetată</p>
            <p>Serverul nu are scene. Ele vin din data/scenes.json sau din lista implicită a serverului.</p>
            <button type="button" className="btn btn-secondary" onClick={retry}>
              Citește din nou
            </button>
          </div>
        ) : (
          <ul className="list st-cards">
            {state.scenes.map((s) => (
              <SceneCard key={s.scene_id} scene={s} />
            ))}
          </ul>
        )}
      </>
    )
  }

  const note = state.kind === 'ok' && state.meta?.note ? state.meta.note : 'O scenă fixată redă o rulare salvată din repetiție.'
  const count = state.kind === 'ok' ? state.scenes.length : null
  const ready = state.kind === 'ok' ? state.scenes.filter((s) => s.ready).length : null

  return (
    <main className="st-launch">
      <header className="st-launch__head">
        <p className="brand">SYNC NOW · pentru echipă</p>
        <h1>Scene repetate</h1>
        <p className="st-launch__lead">
          Fiecare scenă pornește fluxul clientului cu un cont demonstrativ și un clip pregătit. {note}
        </p>
        {count !== null && ready !== null && count > 0 && (
          <p className="label">
            {readyLine(ready, count)}
            {state.kind === 'ok' && state.meta?.fromFile ? ' Din data/scenes.json.' : ''}
          </p>
        )}
        <a className="btn btn-secondary st-launch__stage" href={withMock('/stage')} target="_blank" rel="noopener noreferrer">
          Deschide ecranul de scenă
          <NewTab />
        </a>
      </header>
      {body}
    </main>
  )
}
