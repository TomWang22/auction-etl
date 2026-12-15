import { useEffect, useState } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import AppShell from './layout/AppShell'
import { ApiError, fetchJson, UNAUTHORIZED_EVENT } from './lib/api'
import { AuthContext } from './lib/auth'
import type { AuthUser } from './lib/auth'
import ArtistsPage from './pages/ArtistsPage'
import CollectionPage from './pages/CollectionPage'
import CompletenessHistoryPage from './pages/CompletenessHistoryPage'
import CompletenessPage from './pages/CompletenessPage'
import DataQualityPage from './pages/DataQualityPage'
import EvidenceBulkPage from './pages/EvidenceBulkPage'
import EvidencePage from './pages/EvidencePage'
import GuidedWorkflowPage from './pages/GuidedWorkflowPage'
import HomePage from './pages/HomePage'
import LoginPage from './pages/LoginPage'
import MatchPage from './pages/MatchPage'
import MediaRulesPage from './pages/MediaRulesPage'
import NormalizePage from './pages/NormalizePage'
import PressingContentsPage from './pages/PressingContentsPage'
import PressingsPage from './pages/PressingsPage'
import RecordMaintenancePage from './pages/RecordMaintenancePage'
import RefreshHistoryPage from './pages/RefreshHistoryPage'
import RefreshPage from './pages/RefreshPage'
import ReviewPage from './pages/ReviewPage'
import SalesByPressingPage from './pages/SalesByPressingPage'
import ScoringRulesPage from './pages/ScoringRulesPage'

type AuthState = { status: 'loading' } | { status: 'in'; user: AuthUser } | { status: 'out' }

function AuthGate() {
  const [auth, setAuth] = useState<AuthState>({ status: 'loading' })
  const location = useLocation()
  const navigate = useNavigate()
  const onLogin = location.pathname === '/login'

  useEffect(() => {
    if (onLogin) return
    let cancelled = false
    fetchJson<AuthUser>('/api/auth/me')
      .then((user) => !cancelled && setAuth({ status: 'in', user }))
      .catch((e: unknown) => {
        if (cancelled) return
        if (e instanceof ApiError && e.status === 401) {
          setAuth({ status: 'out' })
          navigate('/login', { replace: true })
        } else {
          setAuth({ status: 'in', user: {} })
        }
      })
    return () => {
      cancelled = true
    }
  }, [onLogin, navigate])

  useEffect(() => {
    const handler = () => {
      setAuth({ status: 'out' })
      navigate('/login', { replace: true })
    }
    window.addEventListener(UNAUTHORIZED_EVENT, handler)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, handler)
  }, [navigate])

  if (onLogin) return <LoginPage />
  if (auth.status === 'loading') return <div className="boot muted">Loading…</div>
  if (auth.status === 'out') return <Navigate to="/login" replace />

  return (
    <AuthContext.Provider value={auth.status === 'in' ? auth.user : null}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<ReviewPage />} />
          <Route path="/home" element={<HomePage />} />
          <Route path="/collection" element={<CollectionPage />} />
          <Route path="/refresh" element={<RefreshPage />} />
          <Route path="/refresh-history" element={<RefreshHistoryPage />} />
          <Route path="/artists" element={<ArtistsPage />} />
          <Route path="/match" element={<MatchPage />} />
          <Route path="/completeness" element={<CompletenessPage />} />
          <Route path="/completeness-history" element={<CompletenessHistoryPage />} />
          <Route path="/sales-by-pressing" element={<SalesByPressingPage />} />
          <Route path="/data-quality" element={<DataQualityPage />} />
          <Route path="/pressings" element={<PressingsPage />} />
          <Route path="/pressing-contents" element={<PressingContentsPage />} />
          <Route path="/evidence" element={<EvidencePage />} />
          <Route path="/evidence-bulk" element={<EvidenceBulkPage />} />
          <Route path="/guided-workflow" element={<GuidedWorkflowPage />} />
          <Route path="/normalize" element={<NormalizePage />} />
          <Route path="/scoring-rules" element={<ScoringRulesPage />} />
          <Route path="/media-rules" element={<MediaRulesPage />} />
          <Route path="/record-maintenance" element={<RecordMaintenancePage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthContext.Provider>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="*" element={<AuthGate />} />
      </Routes>
    </BrowserRouter>
  )
}
