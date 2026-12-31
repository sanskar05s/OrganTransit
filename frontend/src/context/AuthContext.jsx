import { createContext, useContext, useEffect, useState } from 'react'
import { supabase } from '../supabaseClient'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [profile, setProfile] = useState(null)
  const [loading, setLoading] = useState(true)
  const [profileLoading, setProfileLoading] = useState(true)

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      if (data.session) setProfileLoading(true)
      setSession(data.session)
      setLoading(false)
    })

    const { data: listener } = supabase.auth.onAuthStateChange((_event, newSession) => {
      if (newSession) setProfileLoading(true)
      setSession(newSession)
    })

    return () => listener.subscription.unsubscribe()
  }, [])

  useEffect(() => {
    let current = true
    if (!session) {
      setProfile(null)
      setProfileLoading(false)
      return () => { current = false }
    }
    setProfile(null)
    setProfileLoading(true)
    supabase
      .from('profiles')
      .select('role, full_name')
      .eq('id', session.user.id)
      .single()
      .then(({ data, error }) => {
        if (!current) return
        if (error) {
          console.error('failed to load profile', error)
          return
        }
        setProfile(data)
      })
      .finally(() => { if (current) setProfileLoading(false) })
    return () => { current = false }
  }, [session])

  const value = {
    session,
    user: session?.user ?? null,
    role: profile?.role ?? null,
    fullName: profile?.full_name ?? '',
    loading,
    profileLoading,
    signOut: () => supabase.auth.signOut(),
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
