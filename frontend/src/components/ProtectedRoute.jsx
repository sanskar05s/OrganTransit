import { Navigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'

export function ProtectedRoute({ children }) {
  const { session, loading } = useAuth()
  if (loading) return null
  if (!session) return <Navigate to="/login" replace />
  return children
}

export function DoctorRoute({ children }) {
  const { session, role, loading, profileLoading } = useAuth()
  if (loading || (session && profileLoading)) return null
  if (!session) return <Navigate to="/login" replace />
  if (role !== 'doctor') return <Navigate to="/dashboard" replace />
  return children
}
