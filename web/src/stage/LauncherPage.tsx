// The team's list of rehearsed scenes (a laptop or a phone, 390 first). Each scene opens the customer's flow, or
// the projector page with that scene ready to start; the phone can also open without a scene, as one demo
// account. Every projector link reuses one named tab, so pressing twice never opens a second stage. Not linked
// from the customer's flow.

import { useEffect, useState, type ReactNode } from 'react'
import { isMock } from '../api'
import { fetchAccounts, fetchScenes, type Account, type Scene } from '../customer/contracts'
import {
  PHONE_TAB,
  SAVED_RUN,
  STAGE_TAB,
  clockOf,
  countOf,
  dateOf,
  fetchPendingCount,
  fetchScenesMeta,
  phoneUrl,
  sceneFlowUrl,
  stageUrl,
  type ScenesMeta,
} from './stageApi'
import './stage.css'

const PENDING_POLL_MS = 5000

type State =
  | { kind: 'mock' }
  | { kind: 'loading' }
  | { kind: 'ok'; scenes: Scene[]; meta: ScenesMeta | null }
  | { kind: 'error'; message: string }

type Accounts = { kind: 'loading' } | { kind: 'ok'; accounts: Account[] } | { kind: 'error'; message: string }

function messageOf(e: unknown): string {
  if (e instanceof Error && e.message) return e.message
  return 'Eroare necunoscută.'
}

function SameTab({ what }: { what: string }) {
  return <span className="visually-hidden"> ({what})</span>
}

function SceneCard({ scene, since }: { scene: Scene; since: string | null }) {
  const headId = `st-scene-${scene.scene_id}`
  const warned = scene.ready && scene.problems.length > 0
  return (
    <li className="panel st-card">
      <div className="st-card__head">
        <h2 id={headId} className="st-card__title">
          {scene.label}
        </h2>
        <div className="st-card__tags">
          {!scene.ready ? (
            <span className="status tone-accent">
              <span className="dot" aria-hidden="true" />
              Are probleme
            </span>
          ) : warned ? (
            <span className="status tone-accent">
              <span className="dot" aria-hidden="true" />
              Pregătită, de verificat
            </span>
          ) : (
            <span className="status tone-ok">
              <span className="dot" aria-hidden="true" />
              Pregătită
            </span>
          )}
          {scene.pinned && (
            <span className="status tone-idle">
              <span className="dot" aria-hidden="true" />
              {SAVED_RUN}
            </span>
          )}
        </div>
      </div>

      <p className="st-card__brand">{scene.brand_name ?? 'Contul scenei nu există'}</p>

      <div className="st-card__expect">
        <p className="label">Ce trebuie să se întâmple</p>
        <p>{scene.expect ?? 'Scena nu spune ce trebuie să se întâmple.'}</p>
      </div>

      {(!scene.ready || warned) && (
        <div className="st-card__problems">
          <p className="label">{scene.ready ? 'De verificat înainte de demo' : 'De rezolvat înainte de scenă'}</p>
          <ul>
            {(scene.problems.length ? scene.problems : ['Serverul nu spune ce lipsește.']).map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ul>
        </div>
      )}

      {scene.ready ? (
        <div className="st-card__actions">
          <a className="btn btn-primary" href={sceneFlowUrl(scene.scene_id)} target={PHONE_TAB}>
            Pornește pe telefon
            <SameTab what="în tabul telefonului" />
          </a>
          <a className="btn btn-secondary" href={stageUrl({ scene: scene.scene_id, since })} target={STAGE_TAB}>
            Pornește pe proiector
            <SameTab what="în tabul proiectorului" />
          </a>
        </div>
      ) : (
        <p className="st-card__blocked">Se poate porni după ce problemele de mai sus sunt rezolvate.</p>
      )}
    </li>
  )
}

function AccountsBlock({ state, since, onRetry }: { state: Accounts; since: string | null; onRetry: () => void }) {
  let body: ReactNode
  if (state.kind === 'loading') {
    body = (
      <p className="st-launch__status" role="status">
        Citim conturile de exemplu
      </p>
    )
  } else if (state.kind === 'error') {
    body = (
      <div className="notice st-empty" role="alert">
        <p className="notice-title">Conturile nu se pot citi</p>
        <p>{state.message}</p>
        <button type="button" className="btn btn-secondary" onClick={onRetry}>
          Încearcă din nou
        </button>
      </div>
    )
  } else {
    body = (
      <ul className="st-accounts__list">
        {state.accounts.map((a) => (
          <li key={a.account_id} className="st-account">
            <a className="btn btn-secondary" href={phoneUrl(a.account_id)} target={PHONE_TAB}>
              Deschide ca {a.name}
              <SameTab what="în tabul telefonului" />
            </a>
            <a className="btn btn-quiet" href={stageUrl({ account: a.account_id, since })} target={STAGE_TAB}>
              Pe proiector
              <span className="visually-hidden">, ca {a.name}</span>
            </a>
          </li>
        ))}
      </ul>
    )
  }
  return (
    <section className="st-accounts" aria-labelledby="st-accounts-title">
      <h2 id="st-accounts-title">Telefonul, fără scenă</h2>
      <p className="label">Conturi de exemplu, fără parolă</p>
      {body}
    </section>
  )
}

function readyLine(ready: number, count: number): string {
  if (ready === count) return count === 1 ? 'Scena e pregătită.' : `Toate cele ${countOf(count, 'scenă', 'scene')} sunt pregătite.`
  return `${ready} din ${countOf(count, 'scenă', 'scene')} ${ready === 1 ? 'e pregătită' : 'sunt pregătite'}.`
}

function queueLine(n: number): string {
  if (n === 1) return '1 cerere așteaptă deja în consolă: aprob-o sau refuz-o înainte de demo'
  return `${countOf(n, 'cerere', 'cereri')} așteaptă deja în consolă: aprobă sau refuză-le înainte de demo`
}

export default function LauncherPage() {
  const mock = isMock()
  const [state, setState] = useState<State>(() => (mock ? { kind: 'mock' } : { kind: 'loading' }))
  const [attempt, setAttempt] = useState(0)
  const [accounts, setAccounts] = useState<Accounts>({ kind: 'loading' })
  const [accountsAttempt, setAccountsAttempt] = useState(0)
  const [pending, setPending] = useState<number | null>(null)
  // The projector's counters start here; empty means local midnight.
  const [countFrom, setCountFrom] = useState(() => clockOf(new Date()))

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

  useEffect(() => {
    let alive = true
    const ctrl = new AbortController()
    setAccounts({ kind: 'loading' })
    fetchAccounts(ctrl.signal)
      .then((r) => {
        if (alive) setAccounts({ kind: 'ok', accounts: r.accounts })
      })
      .catch((e: unknown) => {
        if (alive && !(e instanceof DOMException && e.name === 'AbortError')) setAccounts({ kind: 'error', message: messageOf(e) })
      })
    return () => {
      alive = false
      ctrl.abort()
    }
  }, [accountsAttempt])

  // Requests already waiting in the console's queue would sit next to the demo's own: say so until they are gone.
  useEffect(() => {
    if (mock) return
    let alive = true
    let timer: number | undefined
    const ctrl = new AbortController()
    const tick = async () => {
      try {
        const n = await fetchPendingCount(ctrl.signal)
        if (alive) setPending(n)
      } catch {
        if (alive) setPending(null)
      }
      if (alive) timer = window.setTimeout(tick, PENDING_POLL_MS)
    }
    void tick()
    return () => {
      alive = false
      ctrl.abort()
      window.clearTimeout(timer)
    }
  }, [mock])

  const retry = () => setAttempt((n) => n + 1)
  const since = countFrom ? `${dateOf(new Date())}T${countFrom}` : null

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
            <p>Nicio scenă nu redă acum piesele alese la repetiție.</p>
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
              <SceneCard key={s.scene_id} scene={s} since={since} />
            ))}
          </ul>
        )}
      </>
    )
  }

  const count = state.kind === 'ok' ? state.scenes.length : null
  const ready = state.kind === 'ok' ? state.scenes.filter((s) => s.ready).length : null

  return (
    <main className="st-launch">
      <header className="st-launch__head">
        <p className="brand">SYNC NOW · pentru echipă</p>
        <h1>Scene repetate</h1>
        <p className="st-launch__lead">Fiecare scenă deschide telefonul în contul unui brand de exemplu, cu un clip pregătit.</p>
        {count !== null && ready !== null && count > 0 && (
          <p className="label">
            {readyLine(ready, count)}
            {state.kind === 'ok' && state.meta?.fromFile ? ' Din data/scenes.json.' : ''}
          </p>
        )}

        <div className="st-since">
          <label className="st-since__label" htmlFor="st-since-input">
            Numără de la
          </label>
          <div className="st-since__row">
            <input
              id="st-since-input"
              className="input st-since__input"
              type="time"
              value={countFrom}
              onChange={(e) => setCountFrom(e.target.value)}
              aria-describedby="st-since-hint"
            />
            <button type="button" className="chip st-small-btn" onClick={() => setCountFrom(clockOf(new Date()))}>
              Acum
            </button>
          </div>
          <p className="label" id="st-since-hint">
            {countFrom
              ? `Cifrele de pe proiector numără cererile de la ${countFrom}. Golește câmpul ca să numere de azi-noapte.`
              : 'Cifrele de pe proiector numără cererile de azi-noapte.'}
          </p>
        </div>

        <a className="btn btn-secondary st-launch__stage" href={stageUrl({ since })} target={STAGE_TAB}>
          Deschide ecranul de scenă
          <SameTab what="în tabul proiectorului" />
        </a>
      </header>

      {pending !== null && pending > 0 && (
        <div className="notice tone-accent st-empty" role="status">
          <p className="notice-title">{queueLine(pending)}</p>
        </div>
      )}

      {body}

      <AccountsBlock state={accounts} since={since} onRetry={() => setAccountsAttempt((n) => n + 1)} />
    </main>
  )
}
