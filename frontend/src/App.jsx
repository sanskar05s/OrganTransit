import { lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider, useAuth } from './context/AuthContext'
import { DoctorRoute, ProtectedRoute } from './components/ProtectedRoute'
import Login from './pages/Login'
import Signup from './pages/Signup'

const Dashboard = lazy(() => import('./pages/Dashboard'))
const Home = lazy(() => import('./pages/Home'))
const AmbulanceOverview = lazy(() => import('./pages/AmbulanceOverview'))
const AmbulanceTrip = lazy(() => import('./pages/AmbulanceTrip'))
const AmbulanceDemo = lazy(() => import('./pages/AmbulanceDemo'))
const AmbulanceFamily = lazy(() => import('./pages/AmbulanceFamily'))
const AmbulanceFamilyTrip = lazy(() => import('./pages/AmbulanceFamilyTrip'))

function Landing() {
  const { session, role, loading, profileLoading } = useAuth()
  if (loading || (session && profileLoading)) return null
  if (!session) return <Navigate to="/login" replace />
  return <Navigate to="/home" replace />
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Suspense fallback={<p className="page-loading">Loading…</p>}><Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/signup" element={<Signup />} />
          <Route path="/" element={<Landing />} />
          <Route path="/home" element={<ProtectedRoute><Home /></ProtectedRoute>} />
          <Route path="/ambulance/demo" element={<AmbulanceDemo />} />
          <Route path="/ambulance/family" element={<ProtectedRoute><AmbulanceFamily /></ProtectedRoute>} />
          <Route path="/ambulance/family/:tripId" element={<ProtectedRoute><AmbulanceFamilyTrip /></ProtectedRoute>} />
          <Route path="/ambulance" element={<DoctorRoute><AmbulanceOverview /></DoctorRoute>} />
          <Route path="/ambulance/:tripId" element={<DoctorRoute><AmbulanceTrip /></DoctorRoute>} />
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <Dashboard />
              </ProtectedRoute>
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes></Suspense>
      </BrowserRouter>
    </AuthProvider>
  )
}
