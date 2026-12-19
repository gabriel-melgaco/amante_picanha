import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'

export const ENDPOINTS = {
  settings: '/api/management/shipping/settings/',
  origin: '/api/management/shipping/origin/',
  boxes: '/api/management/shipping/boxes/',
  box: id => `/api/management/shipping/boxes/${id}/`,
}

const SETTINGS_KEYS = [
  'id',
  'reservation_minutes',
  'quote_ttl_minutes',
  'packing_algorithm_version',
  'version',
  'created_at',
  'updated_at',
]

const ORIGIN_KEYS = [
  'id',
  'sender_name',
  'postal_code',
  'street',
  'number',
  'complement',
  'district',
  'city',
  'state',
  'phone',
  'email',
  'version',
  'created_at',
  'updated_at',
]

const BOX_KEYS = [
  'id',
  'name',
  'inner_length_cm',
  'inner_width_cm',
  'inner_height_cm',
  'tare_weight_kg',
  'max_gross_weight_kg',
  'is_active',
  'sort_order',
  'version',
  'created_at',
  'updated_at',
]

const CM_PATTERN = /^(?:0|[1-9]\d{0,5})\.\d{2}$/
const KG_PATTERN = /^(?:0|[1-9]\d{0,4})\.\d{3}$/
const POSTAL_PATTERN = /^\d{8}$/
const STATE_PATTERN = /^[A-Z]{2}$/
const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/
const MAX_SORT_ORDER = 2147483647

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

function hasExactKeys(value, keys) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const actual = Object.keys(value)
  return actual.length === keys.length && keys.every(key => Object.hasOwn(value, key))
}

function validSettings(settings) {
  return Boolean(
    hasExactKeys(settings, SETTINGS_KEYS)
    && Number.isInteger(settings.id)
    && Number.isInteger(settings.reservation_minutes)
    && settings.reservation_minutes >= 1
    && settings.reservation_minutes <= 10080
    && Number.isInteger(settings.quote_ttl_minutes)
    && settings.quote_ttl_minutes >= 1
    && settings.quote_ttl_minutes <= 10080
    && typeof settings.packing_algorithm_version === 'string'
    && /^[A-Za-z0-9._-]+$/.test(settings.packing_algorithm_version)
    && Number.isInteger(settings.version)
    && settings.version >= 0
    && typeof settings.created_at === 'string'
    && typeof settings.updated_at === 'string',
  )
}

function validOrigin(origin) {
  return Boolean(
    hasExactKeys(origin, ORIGIN_KEYS)
    && Number.isInteger(origin.id)
    && typeof origin.sender_name === 'string'
    && origin.sender_name.length > 0
    && typeof origin.postal_code === 'string'
    && POSTAL_PATTERN.test(origin.postal_code)
    && typeof origin.street === 'string'
    && typeof origin.number === 'string'
    && typeof origin.complement === 'string'
    && typeof origin.district === 'string'
    && typeof origin.city === 'string'
    && typeof origin.state === 'string'
    && STATE_PATTERN.test(origin.state)
    && typeof origin.phone === 'string'
    && typeof origin.email === 'string'
    && EMAIL_PATTERN.test(origin.email)
    && Number.isInteger(origin.version)
    && origin.version >= 0
    && typeof origin.created_at === 'string'
    && typeof origin.updated_at === 'string',
  )
}

function isPositiveDecimal(value, pattern) {
  return (
    typeof value === 'string'
    && pattern.test(value)
    && !/^0(?:\.0+)?$/.test(value)
  )
}

function validBox(box) {
  return Boolean(
    hasExactKeys(box, BOX_KEYS)
    && Number.isInteger(box.id)
    && typeof box.name === 'string'
    && box.name.length > 0
    && isPositiveDecimal(box.inner_length_cm, CM_PATTERN)
    && isPositiveDecimal(box.inner_width_cm, CM_PATTERN)
    && isPositiveDecimal(box.inner_height_cm, CM_PATTERN)
    && typeof box.tare_weight_kg === 'string'
    && KG_PATTERN.test(box.tare_weight_kg)
    && isPositiveDecimal(box.max_gross_weight_kg, KG_PATTERN)
    && typeof box.is_active === 'boolean'
    && Number.isInteger(box.sort_order)
    && box.sort_order >= 0
    && box.sort_order <= MAX_SORT_ORDER
    && Number.isInteger(box.version)
    && box.version >= 0
    && typeof box.created_at === 'string'
    && typeof box.updated_at === 'string',
  )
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
    const kind = code === 'shipping_version_conflict'
      ? 'version_conflict'
      : 'conflict'
    return { kind, status: 409, code, detail, fields }
  }
  if (result.status === 413) {
    return { kind: 'payload_too_large', status: 413, code, detail }
  }
  if (result.status === 415) {
    return { kind: 'unsupported_media_type', status: 415, code, detail }
  }
  if (result.status >= 500) {
    return { kind: 'uncertain', status: result.status, code, detail }
  }
  return { kind: 'http', status: result.status, code, detail }
}

function writeFailure(result) {
  if (result.status === 0) {
    if (result.error === 'aborted') {
      return { kind: 'aborted', status: 0, error: 'aborted' }
    }
    return { kind: 'uncertain', status: 0, error: result.error ?? result.kind }
  }
  if (result.status >= 500) {
    return { kind: 'uncertain', status: result.status, code: codeOf(result.data) }
  }
  if (result.ok) return result
  return failure(result)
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

function mutationReply(result, key, validator) {
  if (result.kind) return result
  if (result.ok) {
    const value = result.data?.[key]
    if (validator(value)) {
      return { kind: 'ok', status: result.status, [key]: value }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function fetchShippingSettings({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.settings, { signal })
  if (result.ok) {
    if (validSettings(result.data?.settings)) {
      return { kind: 'ok', status: result.status, settings: result.data.settings }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function updateShippingSettings(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.settings, 'PATCH', payload, { signal })
  return mutationReply(result, 'settings', validSettings)
}

export async function fetchShippingOrigin({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.origin, { signal })
  if (result.ok) {
    if (
      Object.hasOwn(result.data ?? {}, 'origin')
      && (result.data.origin === null || validOrigin(result.data.origin))
    ) {
      return { kind: 'ok', status: result.status, origin: result.data.origin }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function saveShippingOrigin(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.origin, 'PUT', payload, { signal })
  return mutationReply(result, 'origin', validOrigin)
}

export async function fetchDispatchBoxes({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.boxes, { signal })
  if (result.ok) {
    const boxes = result.data?.boxes
    if (Array.isArray(boxes) && boxes.every(validBox)) {
      return { kind: 'ok', status: result.status, boxes }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function createDispatchBox(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.boxes, 'POST', payload, { signal })
  return mutationReply(result, 'box', validBox)
}

export async function updateDispatchBox(id, payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.box(id), 'PATCH', payload, { signal })
  return mutationReply(result, 'box', validBox)
}
