export const ENDPOINTS = {
  config: '/api/accounts/config/',
  me: '/api/accounts/me/',
  adminAccess: '/api/accounts/admin/access/',
  googleLink: '/api/accounts/google/',
  csrf: '/api/accounts/csrf/',
  signup: '/api/auth/browser/v1/auth/signup',
  login: '/api/auth/browser/v1/auth/login',
  session: '/api/auth/browser/v1/auth/session',
  reauthenticate: '/api/auth/browser/v1/auth/reauthenticate',
  providerRedirect: '/api/auth/browser/v1/auth/provider/redirect',
  verifyEmail: '/api/auth/browser/v1/auth/email/verify',
  passwordRequest: '/api/auth/browser/v1/auth/password/request',
  passwordReset: '/api/auth/browser/v1/auth/password/reset',
}

const DEFAULT_TIMEOUT_MS = 10000

let csrfToken = null
let csrfInflight = null
let csrfGeneration = 0

export async function requestJson(path, {
  method = 'GET',
  body,
  headers = {},
  signal,
  timeoutMs = DEFAULT_TIMEOUT_MS,
} = {}) {
  if (signal?.aborted) return { ok: false, status: 0, error: 'aborted' }

  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData
  const controller = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)
  const abortFromCaller = () => controller.abort()

  if (signal) signal.addEventListener('abort', abortFromCaller, { once: true })

  try {
    const response = await fetch(path, {
      method,
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        ...(body !== undefined && !isFormData
          ? { 'Content-Type': 'application/json' }
          : {}),
        ...headers,
      },
      body: body === undefined
        ? undefined
        : isFormData
          ? body
          : JSON.stringify(body),
      signal: controller.signal,
    })

    let data = null
    const contentType = response.headers?.get?.('content-type') ?? ''
    if (contentType.includes('application/json')) {
      try {
        data = await response.json()
      } catch {
        data = null
      }
    }

    return { ok: response.ok, status: response.status, data }
  } catch (error) {
    if (error?.name === 'AbortError') {
      return { ok: false, status: 0, error: timedOut ? 'timeout' : 'aborted' }
    }
    return { ok: false, status: 0, error: 'network' }
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', abortFromCaller)
  }
}

export function errorCode(data) {
  return data?.errors?.[0]?.code ?? data?.code ?? null
}

export function fieldErrors(data) {
  const fields = {}
  for (const error of data?.errors ?? []) {
    const param = error?.param
    const message = error?.message
    if (!message) continue
    if (param === 'email' || param === 'password' || param === 'key') {
      if (!fields[param]) fields[param] = message
    } else if (!fields.general) {
      fields.general = message
    }
  }
  return fields
}

export function isVerifyEmailPending(data) {
  return Boolean(
    data?.data?.flows?.some(
      flow => flow?.id === 'verify_email' && flow?.is_pending === true,
    ),
  )
}

function failure(result) {
  if (result.error) return { kind: result.error, status: 0 }
  if (result.status === 403) {
    clearCsrfToken()
    return { kind: 'csrf', status: 403 }
  }
  if (result.status === 429) {
    return { kind: 'rate_limited', status: 429, code: errorCode(result.data) }
  }
  if (result.status === 503) {
    return {
      kind: 'disabled',
      status: 503,
      code: errorCode(result.data) ?? 'authentication_api_disabled',
    }
  }
  if (result.status === 409) {
    return { kind: 'conflict', status: 409, data: result.data }
  }
  if (result.status >= 500) return { kind: 'server', status: result.status }
  if (result.status === 400 || result.status === 401) {
    const code = errorCode(result.data)
    if (code === 'too_many_login_attempts') {
      return { kind: 'rate_limited', status: result.status, code }
    }
    return {
      kind: 'invalid',
      status: result.status,
      data: result.data,
      code,
      fields: fieldErrors(result.data),
    }
  }
  return { kind: 'http', status: result.status, data: result.data }
}

export async function ensureCsrfToken({ force = false } = {}) {
  if (force) {
    csrfToken = null
    csrfGeneration += 1
    csrfInflight = null
  }
  if (csrfToken) return { ok: true, token: csrfToken }

  if (!csrfInflight) {
    const generation = csrfGeneration
    const inflight = (async () => {
      const result = await requestJson(ENDPOINTS.csrf)
      if (!result.ok || typeof result.data?.csrfToken !== 'string') {
        return failure(result)
      }
      const token = result.data.csrfToken
      if (generation === csrfGeneration) csrfToken = token
      return { ok: true, token }
    })()
    csrfInflight = inflight
    inflight.finally(() => {
      if (csrfInflight === inflight) csrfInflight = null
    })
  }
  return csrfInflight
}

export function clearCsrfToken() {
  csrfToken = null
  csrfGeneration += 1
  csrfInflight = null
}

export function resetAuthApiForTests() {
  csrfToken = null
  csrfGeneration += 1
  csrfInflight = null
}

async function mutate(path, { method = 'POST', body, signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) return csrf
  return requestJson(path, {
    method,
    body,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
}

export async function fetchMe({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.me, { signal })
  if (result.ok && result.data?.user) {
    return {
      kind: 'authenticated',
      status: result.status,
      user: result.data.user,
      capabilities: result.data.capabilities ?? {},
    }
  }
  if (result.status === 401) return { kind: 'anonymous', status: 401 }
  if (result.status === 403 && errorCode(result.data) === 'email_verification_required') {
    return { kind: 'verification_required', status: 403 }
  }
  return failure(result)
}

export async function fetchAdminAccess({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.adminAccess, { signal })
  if (result.ok && result.data?.allowed === true) {
    return { kind: 'allowed', status: result.status }
  }
  if (result.status === 401) return { kind: 'anonymous', status: 401 }

  const code = errorCode(result.data)
  if (result.status === 403 && code === 'admin_access_denied') {
    return { kind: 'denied', status: 403 }
  }
  if (result.status === 403 && code === 'email_verification_required') {
    return { kind: 'verification_required', status: 403 }
  }
  return failure(result)
}

export async function fetchConfig({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.config, { signal })
  if (result.ok && typeof result.data?.google_oauth_enabled === 'boolean') {
    return { kind: 'ok', googleEnabled: result.data.google_oauth_enabled }
  }
  return failure(result)
}

export async function fetchGoogleLink({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.googleLink, { signal })
  if (result.ok && typeof result.data?.linked === 'boolean') {
    return {
      kind: 'ok',
      linked: result.data.linked,
      can_connect: result.data.can_connect === true,
      prompt_required: result.data.prompt_required === true,
      reauthenticated: result.data.reauthenticated === true,
    }
  }
  if (result.status === 401) return { kind: 'anonymous', status: 401 }
  if (result.status === 403 && errorCode(result.data) === 'email_verification_required') {
    return { kind: 'verification_required', status: 403 }
  }
  return failure(result)
}

export async function markGooglePromptSeen({ signal } = {}) {
  const result = await mutate(ENDPOINTS.googleLink, { method: 'POST', signal })
  if (result.ok && typeof result.data?.linked === 'boolean') {
    return {
      kind: 'ok',
      linked: result.data.linked,
      can_connect: result.data.can_connect === true,
      prompt_required: result.data.prompt_required === true,
      reauthenticated: result.data.reauthenticated === true,
    }
  }
  if (result.status === 401) return { kind: 'unauthenticated', status: 401 }
  return failure(result)
}

export async function reauthenticate({ password }, { signal } = {}) {
  const result = await mutate(ENDPOINTS.reauthenticate, {
    body: { password },
    signal,
  })
  if (result.ok) return { kind: 'reauthenticated', status: result.status }
  if (result.status === 401) return { kind: 'unauthenticated', status: 401 }
  return failure(result)
}

export async function signup({ email, password }, { signal } = {}) {
  const result = await mutate(ENDPOINTS.signup, {
    body: { email, password },
    signal,
  })
  if (result.ok) {
    return { kind: 'authenticated', status: result.status, data: result.data }
  }
  if (result.status === 401 && isVerifyEmailPending(result.data)) {
    return { kind: 'pending', status: 401 }
  }
  return failure(result)
}

export async function login({ email, password }, { signal } = {}) {
  const result = await mutate(ENDPOINTS.login, {
    body: { email, password },
    signal,
  })
  if (result.ok) {
    return { kind: 'authenticated', status: result.status, data: result.data }
  }
  if (result.status === 401 && isVerifyEmailPending(result.data)) {
    return { kind: 'pending', status: 401 }
  }
  return failure(result)
}

export async function logout({ signal } = {}) {
  const result = await mutate(ENDPOINTS.session, { method: 'DELETE', signal })
  if (result.status === 401 && result.data?.meta?.is_authenticated === false) {
    return { kind: 'logged_out', status: 401 }
  }
  if (result.error || result.status >= 500 || result.status === 401) {
    return { kind: 'ambiguous', status: result.status, error: result.error }
  }
  return failure(result)
}

export async function validateConfirmationKey(key, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.verifyEmail, {
    signal,
    headers: { 'X-Email-Verification-Key': key },
  })
  if (result.ok) {
    return {
      kind: 'valid',
      status: result.status,
      email: result.data?.data?.email,
      user: result.data?.data?.user,
    }
  }
  return failure(result)
}

export async function confirmEmail(key, { signal } = {}) {
  const result = await mutate(ENDPOINTS.verifyEmail, { body: { key }, signal })
  if (
    result.status === 401
    && result.data?.meta?.is_authenticated === false
    && !isVerifyEmailPending(result.data)
  ) {
    return { kind: 'confirmed', status: 401 }
  }
  if (result.error || result.status >= 500) {
    return { kind: 'ambiguous', status: result.status, error: result.error }
  }
  return failure(result)
}

export async function requestPasswordReset(email, { signal } = {}) {
  const result = await mutate(ENDPOINTS.passwordRequest, {
    body: { email },
    signal,
  })
  if (result.ok) return { kind: 'sent', status: result.status }
  return failure(result)
}

export async function validateResetKey(key, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.passwordReset, {
    signal,
    headers: { 'X-Password-Reset-Key': key },
  })
  if (result.ok) {
    return {
      kind: 'valid',
      status: result.status,
      user: result.data?.data?.user,
    }
  }
  return failure(result)
}

export async function resetPassword({ key, password }, { signal } = {}) {
  const result = await mutate(ENDPOINTS.passwordReset, {
    body: { key, password },
    signal,
  })
  if (result.status === 401 && result.data?.meta?.is_authenticated === false) {
    return { kind: 'reset', status: 401 }
  }
  if (result.error || result.status >= 500) {
    return { kind: 'ambiguous', status: result.status, error: result.error }
  }
  return failure(result)
}
