import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'

export const ENDPOINTS = {
  public: '/api/categories/',
  management: '/api/management/categories/',
  category: id => `/api/management/categories/${id}/`,
}

function codeOf(data) {
  return typeof data?.code === 'string' ? data.code : null
}

function detailOf(data) {
  return typeof data?.detail === 'string' ? data.detail : null
}

function fieldsOf(data) {
  const fields = data?.fields
  if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return null
  const safe = {}
  for (const [name, messages] of Object.entries(fields)) {
    if (!Array.isArray(messages)) continue
    const texts = messages.filter(message => typeof message === 'string')
    if (texts.length > 0) safe[name] = texts
  }
  return Object.keys(safe).length > 0 ? safe : null
}

function failure(result) {
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  if (result.error === 'timeout') return { kind: 'timeout', status: 0 }
  if (result.error === 'network') return { kind: 'network', status: 0 }

  const code = codeOf(result.data)
  const detail = detailOf(result.data)
  const fields = fieldsOf(result.data)

  if (result.status === 401) {
    return { kind: 'anonymous', status: 401, code, detail }
  }
  if (result.status === 403) {
    if (code === 'email_verification_required') {
      return { kind: 'verification_required', status: 403, code, detail }
    }
    if (code === 'account_inactive') {
      return { kind: 'inactive', status: 403, code, detail }
    }
    if (code === 'admin_access_denied') {
      return { kind: 'denied', status: 403, code, detail }
    }
    if (code === 'csrf_failed') {
      clearCsrfToken()
      return { kind: 'csrf', status: 403, code, detail }
    }
    return { kind: 'forbidden', status: 403, code, detail }
  }
  if (result.status === 400) {
    return {
      kind: fields ? 'validation' : 'invalid',
      status: 400,
      code,
      detail,
      fields,
    }
  }
  if (result.status === 404) {
    return { kind: 'not_found', status: 404, code, detail }
  }
  if (result.status === 405) {
    return { kind: 'method', status: 405, code, detail }
  }
  if (result.status === 409) {
    return {
      kind: code === 'slug_conflict' ? 'slug_conflict' : 'conflict',
      status: 409,
      code,
      detail,
      fields,
    }
  }
  if (result.status >= 500) {
    return { kind: 'server', status: result.status, code, detail }
  }
  return { kind: 'http', status: result.status, code, detail }
}

function validPublicCategory(category) {
  return Boolean(
    category
    && typeof category === 'object'
    && !Array.isArray(category)
    && Number.isInteger(category.id)
    && typeof category.name === 'string'
    && typeof category.slug === 'string'
    && (category.parent_id === null || Number.isInteger(category.parent_id))
    && typeof category.path === 'string'
    && Number.isInteger(category.depth)
    && category.depth >= 0,
  )
}

function validBlockedBy(blockedBy) {
  return Boolean(
    blockedBy === null
    || (
      blockedBy
      && typeof blockedBy === 'object'
      && Number.isInteger(blockedBy.id)
      && typeof blockedBy.name === 'string'
    ),
  )
}

function validManagedCategory(category) {
  return Boolean(
    category
    && typeof category === 'object'
    && !Array.isArray(category)
    && Number.isInteger(category.id)
    && typeof category.name === 'string'
    && typeof category.description === 'string'
    && typeof category.slug === 'string'
    && (category.parent_id === null || Number.isInteger(category.parent_id))
    && Number.isInteger(category.sort_order)
    && category.sort_order >= 0
    && typeof category.is_active === 'boolean'
    && typeof category.effective_active === 'boolean'
    && validBlockedBy(category.blocked_by)
    && typeof category.path === 'string'
    && Number.isInteger(category.depth)
    && category.depth >= 0
    && typeof category.created_at === 'string'
    && typeof category.updated_at === 'string',
  )
}

function validList(data, validateItem) {
  return Boolean(
    data
    && typeof data === 'object'
    && !Array.isArray(data)
    && Array.isArray(data.results)
    && Number.isInteger(data.count)
    && data.count >= 0
    && data.results.every(validateItem),
  )
}

function writeFailure(result) {
  if (result.status === 0) {
    if (result.error === 'aborted') {
      return { kind: 'aborted', status: 0, error: 'aborted' }
    }
    return {
      kind: 'uncertain',
      status: 0,
      error: result.error ?? result.kind,
    }
  }
  if (result.status >= 500) {
    return { kind: 'uncertain', status: result.status, code: codeOf(result.data) }
  }
  return result
}

async function mutate(path, method, payload, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (csrf.kind === 'network' || csrf.kind === 'timeout') {
      return { kind: 'network', status: 0 }
    }
    return csrf
  }
  const result = await requestJson(path, {
    method,
    body: payload,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
  return writeFailure(result)
}

export async function fetchPublicCategories({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.public, { signal })
  if (result.ok) {
    if (validList(result.data, validPublicCategory)) {
      return {
        kind: 'ok',
        status: result.status,
        categories: result.data.results,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return { kind: 'error', status: result.status }
}

export async function fetchManagedCategories({ q = '', signal } = {}) {
  const query = new URLSearchParams()
  if (q) query.set('q', q)
  const suffix = query.toString() ? `?${query}` : ''
  const result = await requestJson(`${ENDPOINTS.management}${suffix}`, {
    signal,
  })
  if (result.ok) {
    if (validList(result.data, validManagedCategory)) {
      return {
        kind: 'ok',
        status: result.status,
        categories: result.data.results,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function fetchManagedCategory(id, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.category(id), { signal })
  if (result.ok) {
    if (validManagedCategory(result.data?.category)) {
      return {
        kind: 'ok',
        status: result.status,
        category: result.data.category,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function createCategory(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.management, 'POST', payload, { signal })
  if (result.kind) return result
  if (result.ok) {
    if (validManagedCategory(result.data?.category)) {
      return {
        kind: 'ok',
        status: result.status,
        category: result.data.category,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function updateCategory(id, payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.category(id), 'PATCH', payload, {
    signal,
  })
  if (result.kind) return result
  if (result.ok) {
    if (validManagedCategory(result.data?.category)) {
      return {
        kind: 'ok',
        status: result.status,
        category: result.data.category,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}
