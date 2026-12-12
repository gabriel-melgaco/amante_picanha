import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchClientProfile } from '../api/clients.js'
import { useAuth } from '../auth/useAuth.js'

const EMPTY = { phase: 'idle', ownerId: null, profile: null, error: null }

const PASS_THROUGH = new Set([
  'anonymous',
  'verification_required',
  'inactive',
  'disabled',
  'csrf',
])

const TRANSIENT = new Set([
  'disabled',
  'timeout',
  'network',
  'server',
  'invalid_response',
  'http',
  'too_large',
])

export default function useClientPage() {
  const { status, user, verificationRequired, refresh } = useAuth()
  const [state, setState] = useState(EMPTY)
  const epoch = useRef(0)
  const request = useRef(null)
  const userID = user?.id ?? null

  const load = useCallback(async ({ quiet = false } = {}) => {
    const version = ++epoch.current
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    if (!quiet) {
      setState({ phase: 'loading', ownerId: userID, profile: null, error: null })
    }

    const result = await fetchClientProfile({ signal: controller.signal })
    if (version !== epoch.current) return { kind: 'stale', status: 0 }
    if (result.kind === 'aborted') return result

    if (result.kind === 'ok') {
      setState({
        phase: 'ready',
        ownerId: userID,
        profile: result.profile,
        error: null,
      })
    } else if (PASS_THROUGH.has(result.kind) && !(quiet && result.kind === 'disabled')) {
      setState({
        phase: result.kind,
        ownerId: userID,
        profile: null,
        error: result,
      })
      if (result.kind === 'anonymous' || result.kind === 'verification_required') {
        refresh({ quiet: true })
      }
    } else if (quiet && TRANSIENT.has(result.kind)) {
      // A failed background read must not unmount an open form. Keep the last
      // confirmed state; the caller reports the failure and blocks progress.
      setState(current => (
        current.ownerId === userID && current.phase === 'ready'
          ? current
          : { phase: 'error', ownerId: userID, profile: null, error: result }
      ))
    } else {
      setState({
        phase: 'error',
        ownerId: userID,
        profile: null,
        error: result,
      })
    }
    return result
  }, [userID, refresh])

  useEffect(() => {
    if (status !== 'authenticated' || userID === null) {
      epoch.current += 1
      request.current?.abort()
      setState(EMPTY)
      return undefined
    }
    load()
    return () => { request.current?.abort() }
  }, [status, userID, load])

  const retry = useCallback(async () => {
    if (status === 'unavailable') {
      await refresh()
      return
    }
    await load()
  }, [status, refresh, load])

  const setProfile = useCallback(profile => {
    setState({
      phase: 'ready',
      ownerId: userID,
      profile,
      error: null,
    })
  }, [userID])

  let view = state.phase
  if (status === 'loading') {
    view = 'auth-loading'
  } else if (status === 'unavailable') {
    view = 'auth-unavailable'
  } else if (status === 'anonymous') {
    view = verificationRequired ? 'verification' : 'anonymous'
  } else if (status === 'authenticated') {
    if (state.ownerId !== userID || state.phase === 'idle') {
      view = 'loading'
    }
  } else {
    view = 'auth-loading'
  }
  if (view === 'verification_required') view = 'verification'

  return {
    view,
    error: state.error,
    profile: state.ownerId === userID ? state.profile : null,
    retry,
    reload: load,
    setProfile,
    user,
  }
}
