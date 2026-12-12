import { act, render, waitFor } from '@testing-library/react'
import { StrictMode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider } from './AuthContext.jsx'
import { useAuth } from './useAuth.js'
import {
  PRECHECKOUT_INTENT_KEY,
  clearPrecheckoutIntent,
  markPrecheckoutIntent,
} from '../lib/precheckoutIntent.js'

vi.mock('../api/accounts.js', () => ({
  clearCsrfToken: vi.fn(),
  ensureCsrfToken: vi.fn(),
  fetchConfig: vi.fn(),
  fetchMe: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  reauthenticate: vi.fn(),
  signup: vi.fn(),
}))

import {
  clearCsrfToken,
  ensureCsrfToken,
  fetchConfig,
  fetchMe,
  login,
  logout,
  reauthenticate,
  signup,
} from '../api/accounts.js'

const user = { id: 1, email: 'user@example.com', display_name: 'User' }
const capabilities = { can_access_admin: false }

let auth

function Capture() {
  auth = useAuth()
  return null
}

function renderProvider({ strict = false } = {}) {
  const tree = (
    <AuthProvider>
      <Capture />
    </AuthProvider>
  )
  return render(strict ? <StrictMode>{tree}</StrictMode> : tree)
}

beforeEach(() => {
  vi.clearAllMocks()
  clearPrecheckoutIntent()
  sessionStorage.clear()
  auth = undefined
  ensureCsrfToken.mockResolvedValue({ ok: true, token: 'csrf' })
  fetchConfig.mockResolvedValue({ kind: 'ok', googleEnabled: false })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('bootstrap', () => {
  it('starts loading and becomes authenticated after me', async () => {
    fetchMe.mockResolvedValue({
      kind: 'authenticated',
      user,
      capabilities,
    })

    renderProvider()

    expect(auth.status).toBe('loading')
    await waitFor(() => expect(auth.status).toBe('authenticated'))
    expect(auth.user).toEqual(user)
    expect(auth.capabilities).toEqual(capabilities)
    expect(auth.verificationRequired).toBe(false)
  })

  it('becomes anonymous after me 401', async () => {
    fetchMe.mockResolvedValue({ kind: 'anonymous', status: 401 })

    renderProvider()

    await waitFor(() => expect(auth.status).toBe('anonymous'))
    expect(auth.user).toBeNull()
  })

  it('becomes unavailable after me 503 or network', async () => {
    fetchMe.mockResolvedValue({ kind: 'disabled', status: 503 })

    renderProvider()
    await waitFor(() => expect(auth.status).toBe('unavailable'))

    fetchMe.mockResolvedValue({ kind: 'network', status: 0 })
    const second = await act(async () => auth.refresh())
    expect(second.status).toBe('unavailable')
  })
})

describe('login and signup', () => {
  it('turns login pending into a pending result, not authenticated', async () => {
    fetchMe.mockResolvedValue({ kind: 'anonymous', status: 401 })
    login.mockResolvedValue({ kind: 'pending', status: 401 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('anonymous'))

    let result
    await act(async () => {
      result = await auth.login({ email: 'pending@example.com', password: 'pw' })
    })

    expect(result.kind).toBe('pending')
    expect(auth.status).toBe('anonymous')
    expect(auth.pendingEmail).toBe('pending@example.com')
  })

  it('after login 200 refreshes CSRF and loads me', async () => {
    fetchMe.mockResolvedValueOnce({ kind: 'anonymous', status: 401 })
    login.mockResolvedValue({ kind: 'authenticated', status: 200 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('anonymous'))

    fetchMe.mockResolvedValueOnce({ kind: 'authenticated', user, capabilities })
    let result
    await act(async () => {
      result = await auth.login({ email: 'user@example.com', password: 'pw' })
    })

    expect(result.kind).toBe('authenticated')
    expect(clearCsrfToken).toHaveBeenCalled()
    expect(ensureCsrfToken).toHaveBeenCalledWith({ force: true })
    expect(auth.status).toBe('authenticated')
  })

  it('keeps the login result when the session exists but me is unavailable', async () => {
    fetchMe.mockResolvedValueOnce({ kind: 'anonymous', status: 401 })
    login.mockResolvedValue({ kind: 'authenticated', status: 200 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('anonymous'))

    fetchMe.mockResolvedValueOnce({ kind: 'network', status: 0 })
    let result
    await act(async () => {
      result = await auth.login({ email: 'user@example.com', password: 'pw' })
    })

    expect(result.kind).toBe('authenticated')
    expect(auth.status).toBe('unavailable')
  })

  it('keeps the pending email after signup', async () => {
    fetchMe.mockResolvedValue({ kind: 'anonymous', status: 401 })
    signup.mockResolvedValue({ kind: 'pending', status: 401 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('anonymous'))

    await act(async () => {
      await auth.signup({ email: 'new@example.com', password: 'pw' })
    })

    expect(auth.pendingEmail).toBe('new@example.com')
    expect(auth.status).toBe('anonymous')
  })
})

describe('logout and revalidation', () => {
  it('logout 401 meta false becomes anonymous, clears intent and refreshes CSRF', async () => {
    markPrecheckoutIntent()
    fetchMe.mockResolvedValue({ kind: 'authenticated', user, capabilities })
    logout.mockResolvedValue({ kind: 'logged_out', status: 401 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('authenticated'))

    let result
    await act(async () => {
      result = await auth.logout()
    })

    expect(result.kind).toBe('logged_out')
    expect(auth.status).toBe('anonymous')
    expect(sessionStorage.getItem(PRECHECKOUT_INTENT_KEY)).toBeNull()
    expect(clearCsrfToken).toHaveBeenCalled()
    expect(ensureCsrfToken).toHaveBeenCalledWith({ force: true })
  })

  it('does not claim logout on ambiguous failure and revalidates', async () => {
    fetchMe.mockResolvedValue({ kind: 'authenticated', user, capabilities })
    logout.mockResolvedValue({ kind: 'ambiguous', status: 0 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('authenticated'))

    fetchMe.mockResolvedValueOnce({ kind: 'authenticated', user, capabilities })
    let result
    await act(async () => {
      result = await auth.logout()
    })

    expect(result.kind).toBe('ambiguous')
    expect(auth.status).toBe('authenticated')
  })

  it('turns ambiguous logout into logged_out when revalidation is anonymous', async () => {
    fetchMe.mockResolvedValue({ kind: 'authenticated', user, capabilities })
    logout.mockResolvedValue({ kind: 'ambiguous', status: 0 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('authenticated'))

    fetchMe.mockResolvedValueOnce({ kind: 'anonymous', status: 401 })
    let result
    await act(async () => {
      result = await auth.logout()
    })

    expect(result.kind).toBe('logged_out')
    expect(auth.status).toBe('anonymous')
  })

  it('ignores a stale me response that resolves after logout', async () => {
    fetchMe.mockResolvedValue({ kind: 'authenticated', user, capabilities })
    logout.mockResolvedValue({ kind: 'logged_out', status: 401 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('authenticated'))

    let resolveStale
    fetchMe.mockReturnValueOnce(new Promise((resolve) => { resolveStale = resolve }))
    act(() => { auth.refresh({ quiet: true }) })
    await act(async () => { await auth.logout() })

    await act(async () => {
      resolveStale({ kind: 'authenticated', user, capabilities })
      await Promise.resolve()
    })

    expect(auth.status).toBe('anonymous')
  })

  it('revalidates on visibilitychange only while authenticated', async () => {
    fetchMe.mockResolvedValue({ kind: 'anonymous', status: 401 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('anonymous'))

    document.dispatchEvent(new Event('visibilitychange'))
    expect(fetchMe).toHaveBeenCalledTimes(1)

    fetchMe.mockResolvedValue({ kind: 'authenticated', user, capabilities })
    await act(async () => { await auth.refresh() })
    await waitFor(() => expect(auth.status).toBe('authenticated'))

    fetchMe.mockResolvedValue({ kind: 'authenticated', user, capabilities })
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await waitFor(() => expect(fetchMe).toHaveBeenCalledTimes(3))
  })
})

describe('google configuration and reauthentication', () => {
  it('loads the public Google flag without blocking the auth bootstrap', async () => {
    fetchMe.mockResolvedValue({ kind: 'anonymous', status: 401 })
    fetchConfig.mockResolvedValue({ kind: 'ok', googleEnabled: true })
    renderProvider()

    await waitFor(() => expect(auth.status).toBe('anonymous'))
    expect(auth.googleEnabled).toBe(true)
  })

  it('keeps Google disabled when the public config is unavailable', async () => {
    fetchMe.mockResolvedValue({ kind: 'anonymous', status: 401 })
    fetchConfig.mockResolvedValue({ kind: 'disabled', status: 503 })
    renderProvider()

    await waitFor(() => expect(auth.status).toBe('anonymous'))
    expect(auth.googleEnabled).toBe(false)
  })

  it('exposes the allauth reauthentication result', async () => {
    fetchMe.mockResolvedValue({ kind: 'anonymous', status: 401 })
    reauthenticate.mockResolvedValue({ kind: 'reauthenticated', status: 200 })
    renderProvider()
    await waitFor(() => expect(auth.status).toBe('anonymous'))

    let result
    await act(async () => {
      result = await auth.reauthenticate({ password: 'pw' })
    })

    expect(reauthenticate).toHaveBeenCalledWith({ password: 'pw' }, expect.anything())
    expect(result.kind).toBe('reauthenticated')
  })
})
