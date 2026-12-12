import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'
import { UF_CODES } from '../lib/clientValidation.js'

export const ENDPOINTS = {
  me: '/api/clients/me/',
  confirm: '/api/clients/me/confirm/',
  addresses: '/api/clients/addresses/',
  address: id => `/api/clients/addresses/${id}/`,
  postalCode: postalCode => `/api/clients/postal-codes/${postalCode}/`,
  readiness: '/api/clients/readiness/',
  review: '/api/clients/pre-checkout/review/',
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
    if (Array.isArray(messages)) {
      const texts = messages.filter(message => typeof message === 'string')
      if (texts.length > 0) safe[name] = texts
    } else if (typeof messages === 'string') {
      safe[name] = [messages]
    }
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
    if (code === 'csrf_failed') {
      clearCsrfToken()
      return { kind: 'csrf', status: 403, code, detail }
    }
    return { kind: 'forbidden', status: 403, code, detail }
  }
  if (result.status === 404) {
    return { kind: 'not_found', status: 404, code, detail }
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
  if (result.status === 409) {
    const kinds = {
      identity_locked: 'identity_locked',
      document_unavailable: 'document_unavailable',
      profile_required: 'profile_required',
      profile_incomplete: 'profile_incomplete',
      address_incomplete: 'address_incomplete',
      profile_conflict: 'conflict',
      request_conflict: 'conflict',
    }
    return {
      kind: kinds[code] ?? 'conflict',
      status: 409,
      code,
      detail,
      fields,
    }
  }
  if (result.status === 413) {
    return { kind: 'too_large', status: 413, code, detail }
  }
  if (result.status === 415) {
    return { kind: 'invalid', status: 415, code, detail }
  }
  if (result.status === 503) {
    return { kind: 'disabled', status: 503, code, detail }
  }
  if (result.status >= 500) {
    return { kind: 'server', status: result.status, code, detail }
  }
  return { kind: 'http', status: result.status, code, detail }
}

async function mutate(path, method, body, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) return csrf
  return requestJson(path, {
    method,
    body,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
}

function writeFailure(result) {
  return result.kind ? result : failure(result)
}

function canonicalPostalCode(value) {
  if (typeof value !== 'string') return ''
  const digits = value.replace(/-/g, '')
  return /^[0-9]{8}$/.test(digits) ? digits : ''
}

function validPostalCode(data, postalCode) {
  return Boolean(
    data
    && typeof data === 'object'
    && !Array.isArray(data)
    && data.postal_code === postalCode
    && typeof data.street === 'string'
    && typeof data.district === 'string'
    && typeof data.city === 'string'
    && typeof data.state === 'string'
    && UF_CODES.includes(data.state),
  )
}

function lookupFailure(result) {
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
    if (code === 'csrf_failed') {
      clearCsrfToken()
      return { kind: 'csrf', status: 403, code, detail }
    }
    return { kind: 'forbidden', status: 403, code, detail }
  }
  if (result.status === 400) {
    return { kind: 'validation', status: 400, code, detail, fields }
  }
  if (result.status === 404) {
    return { kind: 'not_found', status: 404, code, detail }
  }
  if (result.status === 429) {
    return { kind: 'rate_limited', status: 429, code, detail }
  }
  if (result.status === 503) {
    return { kind: 'unavailable', status: 503, code, detail }
  }
  if (result.status >= 500) {
    return { kind: 'server', status: result.status, code, detail }
  }
  return { kind: 'http', status: result.status, code, detail }
}

function validProfile(profile) {
  if (profile === null) return true
  if (typeof profile !== 'object' || Array.isArray(profile)) return false
  if (
    !Number.isInteger(profile.id)
    || !['PF', 'PJ'].includes(profile.person_type)
    || typeof profile.document_masked !== 'string'
    || typeof profile.identity_locked !== 'boolean'
    || typeof profile.phone !== 'string'
    || typeof profile.created_at !== 'string'
    || typeof profile.updated_at !== 'string'
  ) {
    return false
  }
  const names = profile.person_type === 'PF'
    ? ['full_name']
    : ['legal_name', 'trade_name', 'responsible_name']
  return names.every(name => typeof profile[name] === 'string')
}

function validAddress(address) {
  return (
    address !== null
    && typeof address === 'object'
    && !Array.isArray(address)
    && Number.isInteger(address.id)
    && typeof address.no_number === 'boolean'
    && typeof address.created_at === 'string'
    && typeof address.updated_at === 'string'
    && [
      'label',
      'postal_code',
      'street',
      'number',
      'complement',
      'district',
      'city',
      'state',
    ].every(field => typeof address[field] === 'string')
  )
}

export async function fetchClientProfile({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.me, { signal })
  if (result.ok) {
    if (
      result.data
      && 'profile' in result.data
      && validProfile(result.data.profile)
    ) {
      return { kind: 'ok', status: result.status, profile: result.data.profile }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function confirmClientProfile(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.confirm, 'POST', payload, { signal })
  if (result.ok) {
    if (result.data?.profile && validProfile(result.data.profile)) {
      return { kind: 'ok', status: result.status, profile: result.data.profile }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return writeFailure(result)
}

export async function updateClientProfile(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.me, 'PATCH', payload, { signal })
  if (result.ok) {
    if (result.data?.profile && validProfile(result.data.profile)) {
      return { kind: 'ok', status: result.status, profile: result.data.profile }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return writeFailure(result)
}

export async function fetchAddresses({ page = 1, pageSize = 20, signal } = {}) {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  const result = await requestJson(`${ENDPOINTS.addresses}?${query}`, { signal })
  const data = result.data
  if (
    result.ok
    && data
    && Array.isArray(data.results)
    && Number.isInteger(data.page)
    && Number.isInteger(data.page_size)
    && typeof data.has_more === 'boolean'
    && data.results.every(validAddress)
  ) {
    return {
      kind: 'ok',
      status: result.status,
      results: data.results,
      page: data.page,
      pageSize: data.page_size,
      hasMore: data.has_more,
    }
  }
  if (result.ok) return { kind: 'invalid_response', status: result.status }
  return failure(result)
}

export async function fetchAddress(id, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.address(id), { signal })
  if (result.ok) {
    if (validAddress(result.data?.address)) {
      return { kind: 'ok', status: result.status, address: result.data.address }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function createAddress(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.addresses, 'POST', payload, { signal })
  if (result.ok) {
    if (validAddress(result.data?.address)) {
      return { kind: 'ok', status: result.status, address: result.data.address }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return writeFailure(result)
}

export async function updateAddress(id, payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.address(id), 'PATCH', payload, { signal })
  if (result.ok) {
    if (validAddress(result.data?.address)) {
      return { kind: 'ok', status: result.status, address: result.data.address }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return writeFailure(result)
}

export async function lookupPostalCode(postalCode, { signal } = {}) {
  const digits = canonicalPostalCode(postalCode)
  if (!digits) {
    return {
      kind: 'validation',
      status: 0,
      fields: { postal_code: ['CEP deve ter 8 dígitos.'] },
    }
  }

  const result = await requestJson(ENDPOINTS.postalCode(digits), { signal })
  if (result.ok) {
    if (validPostalCode(result.data, digits)) {
      return {
        kind: 'ok',
        status: result.status,
        postalCode: digits,
        street: result.data.street,
        district: result.data.district,
        city: result.data.city,
        state: result.data.state,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return lookupFailure(result)
}

function validCheckoutReview(data, addressId) {
  return Boolean(
    data
    && typeof data === 'object'
    && !Array.isArray(data)
    && data.ready === true
    && data.profile !== null
    && validProfile(data.profile)
    && validAddress(data.address)
    && data.address.id === addressId,
  )
}

export async function reviewCheckout(addressId, { signal } = {}) {
  const result = await mutate(
    ENDPOINTS.review,
    'POST',
    { address_id: addressId },
    { signal },
  )
  if (result.ok) {
    if (validCheckoutReview(result.data, addressId)) {
      return {
        kind: 'ok',
        status: result.status,
        ready: true,
        profile: result.data.profile,
        address: result.data.address,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return writeFailure(result)
}

export async function fetchReadiness({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.readiness, { signal })
  const data = result.data
  if (
    result.ok
    && data
    && typeof data.ready === 'boolean'
    && Array.isArray(data.missing)
    && data.missing.every(item => typeof item === 'string')
  ) {
    return {
      kind: 'ok',
      status: result.status,
      ready: data.ready,
      missing: data.missing,
    }
  }
  if (result.ok) return { kind: 'invalid_response', status: result.status }
  return failure(result)
}
