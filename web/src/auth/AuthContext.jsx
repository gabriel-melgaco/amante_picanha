import { createContext, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  clearCsrfToken,
  ensureCsrfToken,
  fetchConfig,
  fetchMe,
  login as loginRequest,
  logout as logoutRequest,
  reauthenticate as reauthenticateRequest,
  signup as signupRequest,
} from '../api/accounts.js'
import { clearPrecheckoutIntent } from '../lib/precheckoutIntent.js'

export const AuthContext = createContext(null)

const anonymousState = {
  status: 'anonymous',
  user: null,
  capabilities: null,
  verificationRequired: false,
}

export function AuthProvider({ children }) {
  const [state, setState] = useState({
    status: 'loading',
    user: null,
    capabilities: null,
    verificationRequired: false,
  })
  const [pendingEmail, setPendingEmail] = useState('')
  const [googleEnabled, setGoogleEnabled] = useState(false)
  const epoch = useRef(0)
  const mounted = useRef(true)

  const apply = useCallback((version, next) => {
    if (!mounted.current || version !== epoch.current) return false
    setState(next)
    return true
  }, [])

  const refresh = useCallback(async ({ quiet = false, signal } = {}) => {
    const version = ++epoch.current
    if (!quiet) {
      setState(current => (
        current.status === 'authenticated' ? current : { ...current, status: 'loading' }
      ))
    }

    const result = await fetchMe({ signal })
    let next
    if (result.kind === 'authenticated') {
      next = {
        status: 'authenticated',
        user: result.user,
        capabilities: result.capabilities ?? {},
        verificationRequired: false,
      }
    } else if (result.kind === 'anonymous') {
      next = { ...anonymousState }
    } else if (result.kind === 'verification_required') {
      next = { ...anonymousState, verificationRequired: true }
    } else {
      next = {
        status: 'unavailable',
        user: null,
        capabilities: null,
        verificationRequired: false,
      }
    }

    apply(version, next)
    return next
  }, [apply])

  useEffect(() => {
    mounted.current = true
    const controller = new AbortController()
    refresh({ signal: controller.signal })
    return () => {
      mounted.current = false
      controller.abort()
    }
  }, [refresh])

  useEffect(() => {
    let active = true
    fetchConfig().then(result => {
      if (active && result.kind === 'ok') setGoogleEnabled(result.googleEnabled)
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (state.status !== 'authenticated') return undefined
    function handleVisibility() {
      if (document.visibilityState === 'visible') refresh({ quiet: true })
    }
    document.addEventListener('visibilitychange', handleVisibility)
    return () => document.removeEventListener('visibilitychange', handleVisibility)
  }, [state.status, refresh])

  const login = useCallback(async ({ email, password }, { signal } = {}) => {
    const result = await loginRequest({ email, password }, { signal })
    if (result.kind === 'authenticated') {
      clearCsrfToken()
      await ensureCsrfToken({ force: true })
      const next = await refresh({ quiet: true })
      if (next.status === 'authenticated' || next.status === 'unavailable') return result
      return { kind: 'ambiguous', status: next.status }
    }
    if (result.kind === 'pending') setPendingEmail(email)
    return result
  }, [refresh])

  const signup = useCallback(async ({ email, password }, { signal } = {}) => {
    const result = await signupRequest({ email, password }, { signal })
    if (result.kind === 'pending') setPendingEmail(email)
    return result
  }, [])

  const logout = useCallback(async ({ signal } = {}) => {
    const result = await logoutRequest({ signal })
    if (result.kind === 'logged_out') {
      epoch.current += 1
      setState({ ...anonymousState })
      setPendingEmail('')
      clearPrecheckoutIntent()
      clearCsrfToken()
      await ensureCsrfToken({ force: true })
      return result
    }
    if (result.kind === 'ambiguous') {
      const next = await refresh({ quiet: true })
      if (next.status === 'anonymous') {
        clearPrecheckoutIntent()
        clearCsrfToken()
        await ensureCsrfToken({ force: true })
        return { kind: 'logged_out' }
      }
      return { ...result, state: next.status }
    }
    return result
  }, [refresh])

  const rememberPendingEmail = useCallback(email => setPendingEmail(email), [])

  const reauthenticate = useCallback(async ({ password }, { signal } = {}) => (
    reauthenticateRequest({ password }, { signal })
  ), [])

  const value = useMemo(() => ({
    ...state,
    pendingEmail,
    googleEnabled,
    rememberPendingEmail,
    login,
    signup,
    logout,
    refresh,
    reauthenticate,
  }), [
    state,
    pendingEmail,
    googleEnabled,
    rememberPendingEmail,
    login,
    signup,
    logout,
    refresh,
    reauthenticate,
  ])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
