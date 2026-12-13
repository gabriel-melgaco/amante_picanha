import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ENDPOINTS,
  clearCsrfToken,
  confirmEmail,
  ensureCsrfToken,
  fetchAdminAccess,
  fetchConfig,
  fetchGoogleLink,
  fetchMe,
  login,
  logout,
  markGooglePromptSeen,
  reauthenticate,
  requestJson,
  resetAuthApiForTests,
  resetPassword,
  signup,
  validateConfirmationKey,
} from './accounts.js'

const pendingBody = {
  status: 401,
  data: {
    flows: [
      { id: 'login' },
      { id: 'signup' },
      { id: 'verify_email', is_pending: true },
    ],
  },
  meta: { is_authenticated: false },
}

const anonymousBody = {
  status: 401,
  data: { flows: [{ id: 'login' }, { id: 'signup' }] },
  meta: { is_authenticated: false },
}

const authenticatedBody = {
  status: 200,
  data: {
    user: { id: 1, email: 'user@example.com', display: 'user@example.com' },
    methods: [{ method: 'password', email: 'user@example.com' }],
  },
  meta: { is_authenticated: true },
}

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

function htmlResponse(status = 403) {
  return {
    ok: false,
    status,
    headers: new Headers({ 'content-type': 'text/html' }),
    text: async () => '<html><body>Forbidden</body></html>',
  }
}

let fetchMock

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
  resetAuthApiForTests()
})

function queueCsrf(token = 'csrf-token') {
  fetchMock.mockResolvedValueOnce(jsonResponse({ csrfToken: token }))
}

describe('requestJson', () => {
  it('does not parse an HTML 403 as JSON', async () => {
    fetchMock.mockResolvedValueOnce(htmlResponse(403))

    const result = await requestJson(ENDPOINTS.login, { method: 'POST', body: {} })

    expect(result).toEqual({ ok: false, status: 403, data: null })
  })

  it('returns timeout when the abort timer fires', async () => {
    vi.useFakeTimers()
    fetchMock.mockImplementationOnce((url, options) => new Promise((resolve, reject) => {
      options.signal.addEventListener('abort', () => {
        reject(new DOMException('Aborted', 'AbortError'))
      })
    }))

    const pending = requestJson('/api/slow', { timeoutMs: 50 })
    await vi.advanceTimersByTimeAsync(50)

    await expect(pending).resolves.toEqual({ ok: false, status: 0, error: 'timeout' })
  })

  it('returns network on a fetch rejection', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('fetch failed'))

    await expect(requestJson('/api/offline')).resolves.toEqual({
      ok: false,
      status: 0,
      error: 'network',
    })
  })

  it('sends credentials same-origin and JSON only when there is a body', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ ok: true }))

    await requestJson('/api/example', { method: 'POST', body: { a: 1 } })

    const [, options] = fetchMock.mock.calls[0]
    expect(options.credentials).toBe('same-origin')
    expect(options.headers['Content-Type']).toBe('application/json')
    expect(options.body).toBe('{"a":1}')
  })

  it('sends FormData as-is without a JSON content type', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ ok: true }))
    const form = new FormData()
    form.append('image', new Blob(['x'], { type: 'image/png' }), 'x.png')

    await requestJson('/api/upload', { method: 'POST', body: form })

    const [, options] = fetchMock.mock.calls[0]
    expect(options.headers['Content-Type']).toBeUndefined()
    expect(options.body).toBe(form)
  })
})

describe('CSRF', () => {
  it('fetches a CSRF token once for concurrent mutations and sends X-CSRFToken', async () => {
    fetchMock.mockImplementation((url) => {
      if (url === ENDPOINTS.csrf) return Promise.resolve(jsonResponse({ csrfToken: 'tok-1' }))
      return Promise.resolve(jsonResponse(authenticatedBody))
    })

    const results = await Promise.all([
      login({ email: 'a@example.com', password: 'pw' }),
      login({ email: 'b@example.com', password: 'pw' }),
    ])

    expect(results.map(result => result.kind)).toEqual(['authenticated', 'authenticated'])
    expect(fetchMock.mock.calls.filter(([url]) => url === ENDPOINTS.csrf)).toHaveLength(1)
    const logins = fetchMock.mock.calls.filter(([url]) => url === ENDPOINTS.login)
    expect(logins).toHaveLength(2)
    for (const [, options] of logins) {
      expect(options.headers['X-CSRFToken']).toBe('tok-1')
    }
  })

  it('refreshes the CSRF token after clearCsrfToken', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'tok-1' }))
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'tok-2' }))

    await expect(ensureCsrfToken()).resolves.toEqual({ ok: true, token: 'tok-1' })
    clearCsrfToken()
    await expect(ensureCsrfToken()).resolves.toEqual({ ok: true, token: 'tok-2' })
  })
})

describe('login and signup contracts', () => {
  it('treats signup 401 with verify_email flow as pending', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(pendingBody, 401))

    await expect(
      signup({ email: 'new@example.com', password: 'StrongPass-123' }),
    ).resolves.toMatchObject({ kind: 'pending' })
  })

  it('does not treat a plain login 401 as pending', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(anonymousBody, 401))

    await expect(
      login({ email: 'inactive@example.com', password: 'StrongPass-123' }),
    ).resolves.toMatchObject({ kind: 'invalid', status: 401 })
  })

  it('returns authenticated on login 200', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(authenticatedBody))

    await expect(
      login({ email: 'user@example.com', password: 'StrongPass-123' }),
    ).resolves.toMatchObject({ kind: 'authenticated', status: 200 })
  })

  it('maps 400 validation errors by param and sends only email/password to signup', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      status: 400,
      errors: [{ code: 'password_too_short', param: 'password', message: 'Senha curta.' }],
    }, 400))

    const result = await signup({ email: 'new@example.com', password: '123' })

    expect(result.kind).toBe('invalid')
    expect(result.fields.password).toBe('Senha curta.')
    const signupCall = fetchMock.mock.calls.find(([url]) => url === ENDPOINTS.signup)
    expect(JSON.parse(signupCall[1].body)).toEqual({
      email: 'new@example.com',
      password: '123',
    })
  })

  it('returns rate_limited for 429 and too_many_login_attempts', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ status: 429 }, 429))

    await expect(
      login({ email: 'user@example.com', password: 'pw' }),
    ).resolves.toMatchObject({ kind: 'rate_limited', status: 429 })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      status: 400,
      errors: [{ code: 'too_many_login_attempts', param: 'password', message: 'Muitas tentativas.' }],
    }, 400))

    await expect(
      login({ email: 'user@example.com', password: 'pw' }),
    ).resolves.toMatchObject({ kind: 'rate_limited', code: 'too_many_login_attempts' })
  })
})

describe('native success envelopes', () => {
  it('treats logout 401 with meta.is_authenticated=false as logged_out', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(anonymousBody, 401))

    await expect(logout()).resolves.toMatchObject({ kind: 'logged_out' })
  })

  it('does not treat logout 401 without meta as logged_out', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ status: 401 }, 401))

    await expect(logout()).resolves.toMatchObject({ kind: 'ambiguous' })
  })

  it('treats confirmation 401 without pending verify flow as confirmed', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(anonymousBody, 401))

    await expect(confirmEmail('key')).resolves.toMatchObject({ kind: 'confirmed' })
  })

  it('treats reset 401 with meta.is_authenticated=false as reset', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(anonymousBody, 401))

    await expect(
      resetPassword({ key: 'key', password: 'NewStrongPass-456' }),
    ).resolves.toMatchObject({ kind: 'reset' })
  })
})

describe('errors and ambiguity', () => {
  it('returns disabled for 503 authentication_api_disabled', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      detail: 'API de autenticação desativada.',
      code: 'authentication_api_disabled',
    }, 503))

    await expect(fetchMe()).resolves.toMatchObject({
      kind: 'disabled',
      code: 'authentication_api_disabled',
    })
  })

  it('returns csrf for a 403 HTML response', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(htmlResponse(403))

    await expect(
      login({ email: 'user@example.com', password: 'pw' }),
    ).resolves.toMatchObject({ kind: 'csrf', status: 403 })
  })

  it('clears the CSRF token after a 403 so the next attempt gets a new one', async () => {
    queueCsrf('tok-1')
    fetchMock.mockResolvedValueOnce(htmlResponse(403))
    await expect(
      login({ email: 'user@example.com', password: 'pw' }),
    ).resolves.toMatchObject({ kind: 'csrf' })

    queueCsrf('tok-2')
    fetchMock.mockResolvedValueOnce(jsonResponse(authenticatedBody))
    await expect(
      login({ email: 'user@example.com', password: 'pw' }),
    ).resolves.toMatchObject({ kind: 'authenticated' })

    const logins = fetchMock.mock.calls.filter(([url]) => url === ENDPOINTS.login)
    expect(logins).toHaveLength(2)
    expect(logins[1][1].headers['X-CSRFToken']).toBe('tok-2')
    expect(fetchMock.mock.calls.filter(([url]) => url === ENDPOINTS.csrf)).toHaveLength(2)
  })

  it('returns ambiguous on network failure without retrying the mutation', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ csrfToken: 'tok' }))
    await ensureCsrfToken()
    fetchMock.mockClear()
    fetchMock.mockRejectedValueOnce(new TypeError('offline'))

    await expect(logout()).resolves.toMatchObject({ kind: 'ambiguous' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('returns invalid for an invalid confirmation key', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      status: 400,
      errors: [{
        code: 'invalid_or_expired_key',
        param: 'key',
        message: 'Chave inválida ou expirada.',
      }],
    }, 400))

    await expect(validateConfirmationKey('bad')).resolves.toMatchObject({
      kind: 'invalid',
      code: 'invalid_or_expired_key',
    })
  })
})

describe('admin access contract', () => {
  it('allows only an explicit allowed response', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ allowed: true }))

    await expect(fetchAdminAccess()).resolves.toEqual({
      kind: 'allowed',
      status: 200,
    })
    expect(fetchMock.mock.calls[0][0]).toBe(ENDPOINTS.adminAccess)
  })

  it('separates expired sessions, denial and unverified e-mail', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401))
      .mockResolvedValueOnce(jsonResponse({
        detail: 'Acesso administrativo negado.',
        code: 'admin_access_denied',
      }, 403))
      .mockResolvedValueOnce(jsonResponse({
        detail: 'É necessário confirmar o e-mail.',
        code: 'email_verification_required',
      }, 403))

    await expect(fetchAdminAccess()).resolves.toMatchObject({ kind: 'anonymous' })
    await expect(fetchAdminAccess()).resolves.toMatchObject({ kind: 'denied' })
    await expect(fetchAdminAccess()).resolves.toMatchObject({
      kind: 'verification_required',
    })
  })

  it('does not turn a network failure or disabled gate into access', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('offline'))
    await expect(fetchAdminAccess()).resolves.toMatchObject({
      kind: 'network',
      status: 0,
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      detail: 'API de autenticação desativada.',
      code: 'authentication_api_disabled',
    }, 503))
    await expect(fetchAdminAccess()).resolves.toMatchObject({
      kind: 'disabled',
      status: 503,
    })
  })
})

describe('Google account contracts', () => {
  it('fetches the public Google flag without credentials', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ google_oauth_enabled: true }))

    await expect(fetchConfig()).resolves.toEqual({ kind: 'ok', googleEnabled: true })
    const [url, options] = fetchMock.mock.calls[0]
    expect(url).toBe(ENDPOINTS.config)
    expect(options.credentials).toBe('same-origin')
    expect(options.body).toBeUndefined()
  })

  it('returns disabled when the public config gate is closed', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      detail: 'API de autenticação desativada.',
      code: 'authentication_api_disabled',
    }, 503))

    await expect(fetchConfig()).resolves.toMatchObject({
      kind: 'disabled',
      status: 503,
    })
  })

  it('reads the authorized Google link state', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      linked: false,
      can_connect: true,
      prompt_required: true,
      reauthenticated: false,
    }))

    await expect(fetchGoogleLink()).resolves.toEqual({
      kind: 'ok',
      linked: false,
      can_connect: true,
      prompt_required: true,
      reauthenticated: false,
    })
  })

  it('marks the one-time prompt as seen with CSRF', async () => {
    queueCsrf('prompt-token')
    fetchMock.mockResolvedValueOnce(jsonResponse({
      linked: false,
      can_connect: true,
      prompt_required: false,
      reauthenticated: false,
    }))

    await expect(markGooglePromptSeen()).resolves.toEqual({
      kind: 'ok',
      linked: false,
      can_connect: true,
      prompt_required: false,
      reauthenticated: false,
    })

    const call = fetchMock.mock.calls.find(([url]) => url === ENDPOINTS.googleLink)
    expect(call[1].method).toBe('POST')
    expect(call[1].headers['X-CSRFToken']).toBe('prompt-token')
    expect(call[1].body).toBeUndefined()
  })

  it('reauthenticates with JSON and CSRF, never a GET', async () => {
    queueCsrf('reauth-token')
    fetchMock.mockResolvedValueOnce(jsonResponse({
      status: 200,
      meta: { is_authenticated: true },
    }))

    await expect(reauthenticate({ password: 'StrongPass-123' })).resolves.toMatchObject({
      kind: 'reauthenticated',
      status: 200,
    })

    const call = fetchMock.mock.calls.find(([url]) => url === ENDPOINTS.reauthenticate)
    expect(call[1].method).toBe('POST')
    expect(call[1].headers['X-CSRFToken']).toBe('reauth-token')
    expect(JSON.parse(call[1].body)).toEqual({ password: 'StrongPass-123' })
  })

  it('maps a wrong reauthentication password to invalid', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      status: 400,
      errors: [{ code: 'incorrect_password', param: 'password', message: 'Senha incorreta.' }],
    }, 400))

    await expect(reauthenticate({ password: 'wrong' })).resolves.toMatchObject({
      kind: 'invalid',
      status: 400,
      code: 'incorrect_password',
    })
  })

  it('does not send provider redirect through fetch', async () => {
    expect(ENDPOINTS.providerRedirect).toBe(
      '/api/auth/browser/v1/auth/provider/redirect',
    )
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
