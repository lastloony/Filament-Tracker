import { useEffect, useState } from 'react'
import { BrowserRouter, Routes, Route, Navigate, Link } from 'react-router-dom'
import { Login } from './pages/Login'
import { Overview } from './pages/Overview'
import { FilamentList } from './pages/FilamentList'
import { FilamentForm } from './pages/FilamentForm'
import { ConsumptionHistory } from './pages/ConsumptionHistory'
import { Stats } from './pages/Stats'
import { Settings } from './pages/Settings'
import { DesktopUpdateNotice } from './components/DesktopUpdates'
import { useDesktopUpdates } from './useDesktopUpdates'
import { logout as apiLogout, me } from './api/auth'

type AuthState = 'checking' | 'authenticated' | 'anonymous'

function App() {
  const [authState, setAuthState] = useState<AuthState>('checking')
  const [desktop, setDesktop] = useState(false)
  const updates = useDesktopUpdates(desktop && authState === 'authenticated')

  useEffect(() => {
    me()
      .then((session) => {
        setDesktop(session.desktop)
        setAuthState('authenticated')
      })
      .catch(() => setAuthState('anonymous'))
  }, [])

  return (
    <BrowserRouter>
      {authState === 'checking' && (
        <div className="center-screen">
          <p>Загрузка...</p>
        </div>
      )}

      {authState === 'anonymous' && (
        <div className="center-screen">
          <Login onSuccess={() => setAuthState('authenticated')} />
        </div>
      )}

      {authState === 'authenticated' && (
        <div className="app">
          <nav>
            <div className="nav-links">
              <Link to="/overview">Остатки</Link>
              <Link to="/filaments">Филамент</Link>
              <Link to="/consumption">История расхода</Link>
              <Link to="/stats">Статистика</Link>
              <Link to="/settings">Настройки</Link>
            </div>
            {!desktop && <button
              type="button"
              onClick={async () => {
                await apiLogout()
                setAuthState('anonymous')
              }}
            >
              Выйти
            </button>}
          </nav>
          <main>
            {desktop && <DesktopUpdateNotice updates={updates} />}
            <Routes>
              <Route path="/" element={<Navigate to="/overview" replace />} />
              <Route path="/overview" element={<Overview />} />
              <Route path="/filaments" element={<FilamentList />} />
              <Route path="/filaments/new" element={<FilamentForm />} />
              <Route path="/filaments/:id/edit" element={<FilamentForm />} />
              <Route path="/consumption" element={<ConsumptionHistory />} />
              <Route path="/stats" element={<Stats />} />
              <Route path="/settings" element={<Settings desktop={desktop} updates={updates} />} />
            </Routes>
          </main>
        </div>
      )}
    </BrowserRouter>
  )
}

export default App
