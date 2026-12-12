import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Route, Routes } from 'react-router-dom'
import './theme.css'
import CustomerFlow from './customer/CustomerFlow'
import './glass.css'
import './interact.css'
import { installPointer } from './pointer'

const Console = lazy(() => import('./console/Console'))
const ArtistConsole = lazy(() => import('./console/ArtistConsole'))
const StagePage = lazy(() => import('./stage/StagePage'))
const LauncherPage = lazy(() => import('./stage/LauncherPage'))

function Loading({ what }: { what: string }) {
  return (
    <p className="label" role="status" style={{ padding: 'var(--gutter)' }}>
      {what}
    </p>
  )
}

function NotFound() {
  return (
    <main style={{ padding: 'var(--gutter)', display: 'grid', gap: 'var(--gap)' }}>
      <h1>Pagina nu există</h1>
      <p>
        <Link to="/">Înapoi la început</Link>
      </p>
    </main>
  )
}

installPointer()

const root = document.getElementById('root')
if (!root) throw new Error('#root missing in index.html')

createRoot(root).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<CustomerFlow />} />
        <Route
          path="/console/artist"
          element={
            <Suspense fallback={<Loading what="Deschidem consola artistului" />}>
              <ArtistConsole />
            </Suspense>
          }
        />
        <Route
          path="/console/*"
          element={
            <Suspense fallback={<Loading what="Deschidem consola" />}>
              <Console />
            </Suspense>
          }
        />
        <Route
          path="/stage"
          element={
            <Suspense fallback={<Loading what="Deschidem ecranul de scenă" />}>
              <StagePage />
            </Suspense>
          }
        />
        <Route
          path="/launcher"
          element={
            <Suspense fallback={<Loading what="Deschidem lista de scene" />}>
              <LauncherPage />
            </Suspense>
          }
        />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
)
