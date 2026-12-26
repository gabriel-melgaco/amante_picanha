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
  melhorEnvioConnection: '/api/management/shipping/melhor-envio/connection/',
  melhorEnvioAuthorize: '/api/management/shipping/melhor-envio/authorize/',
  melhorEnvioDisconnect: '/api/management/shipping/melhor-envio/disconnect/',
  melhorEnvioSync: '/api/management/shipping/melhor-envio/sync/',
  melhorEnvioServices: '/api/management/shipping/melhor-envio/services/',
  melhorEnvioService: id => `/api/management/shipping/melhor-envio/services/${id}/`,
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
  'document',
  'state_register',
  'economic_activity_code',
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
const DOCUMENT_PATTERN = /^(?:\d{11}|\d{14})$/
const STATE_REGISTER_PATTERN = /^[A-Za-z0-9-]{1,30}$/
const ECONOMIC_ACTIVITY_CODE_PATTERN = /^\d{1,16}$/
const MAX_SORT_ORDER = 2147483647
const MAX_VERSION = 2147483647
const SCOPE_PATTERN = /^[A-Za-z0-9._-]{1,64}$/
const ENVIRONMENTS = new Set(['sandbox', 'production'])
const CONNECTION_STATUSES = new Set([
  'disconnected',
  'connected',
  'reauthorization_required',
  'error',
])
const CONNECTION_KEYS = [
  'enabled',
  'configured',
  'environment',
  'status',
  'account',
  'granted_scopes',
  'access_token_expires_at',
  'refresh_token_expires_at',
  'connected_at',
  'disconnected_at',
  'last_refresh_at',
  'last_sync_at',
  'last_error_code',
  'last_error_at',
  'version',
]
const ACCOUNT_KEYS = ['id', 'name', 'email']
const SERVICE_KEYS = [
  'id',
  'external_id',
  'name',
  'type',
  'range',
  'is_available',
  'is_enabled',
  'version',
  'company',
  'first_seen_at',
  'last_seen_at',
  'updated_at',
]
const COMPANY_KEYS = [
  'id',
  'external_id',
  'name',
  'picture',
  'is_available',
]
const MELHOR_ENVIO_ERROR_KINDS = {
  melhor_envio_disabled: 'disabled',
  melhor_envio_not_configured: 'not_configured',
  melhor_envio_not_connected: 'not_connected',
  melhor_envio_already_connected: 'already_connected',
  melhor_envio_oauth_state_invalid: 'oauth_state_invalid',
  melhor_envio_oauth_denied: 'oauth_denied',
  melhor_envio_reauthorization_required: 'reauthorization_required',
  melhor_envio_provider_timeout: 'provider_timeout',
  melhor_envio_provider_unavailable: 'provider_unavailable',
  melhor_envio_provider_server_error: 'provider_unavailable',
  melhor_envio_rate_limited: 'rate_limited',
  melhor_envio_invalid_response: 'invalid_response',
  melhor_envio_version_conflict: 'version_conflict',
  melhor_envio_service_not_found: 'not_found',
  melhor_envio_service_unavailable: 'service_unavailable',
}
const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/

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
    && typeof origin.document === 'string'
    && (origin.document === '' || DOCUMENT_PATTERN.test(origin.document))
    && typeof origin.state_register === 'string'
    && (
      origin.state_register === ''
      || STATE_REGISTER_PATTERN.test(origin.state_register)
    )
    && typeof origin.economic_activity_code === 'string'
    && (
      origin.economic_activity_code === ''
      || ECONOMIC_ACTIVITY_CODE_PATTERN.test(origin.economic_activity_code)
    )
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

function validIsoDate(value) {
  return Boolean(
    typeof value === 'string'
    && value.length <= 64
    && ISO_DATE_PATTERN.test(value)
    && !Number.isNaN(Date.parse(value)),
  )
}

function validNullableDate(value) {
  return value === null || validIsoDate(value)
}

function validNullableShortText(value, maximum, pattern) {
  if (value === null) return true
  return Boolean(
    typeof value === 'string'
    && value.length > 0
    && value.length <= maximum
    && (!pattern || pattern.test(value)),
  )
}

function validHttpUrl(value) {
  if (typeof value !== 'string' || value.length > 500) return false
  if (/[\s\u0000-\u001f\u007f]/.test(value)) return false
  try {
    const parsed = new URL(value)
    return Boolean(
      (parsed.protocol === 'http:' || parsed.protocol === 'https:')
      && parsed.hostname
      && !parsed.username
      && !parsed.password,
    )
  } catch {
    return false
  }
}

function validAccount(account) {
  if (account === null) return true
  if (!hasExactKeys(account, ACCOUNT_KEYS)) return false
  return Boolean(
    validNullableShortText(account.id, 128, /^[A-Za-z0-9._:-]+$/)
    && validNullableShortText(account.name, 255)
    && validNullableShortText(account.email, 254)
    && (account.id !== null || account.name !== null || account.email !== null),
  )
}

function validScopes(scopes) {
  return Boolean(
    Array.isArray(scopes)
    && scopes.length <= 64
    && scopes.every(scope => (
      typeof scope === 'string' && SCOPE_PATTERN.test(scope)
    )),
  )
}

function validConnection(connection) {
  return Boolean(
    hasExactKeys(connection, CONNECTION_KEYS)
    && typeof connection.enabled === 'boolean'
    && typeof connection.configured === 'boolean'
    && ENVIRONMENTS.has(connection.environment)
    && CONNECTION_STATUSES.has(connection.status)
    && validAccount(connection.account)
    && validScopes(connection.granted_scopes)
    && validNullableDate(connection.access_token_expires_at)
    && validNullableDate(connection.refresh_token_expires_at)
    && validNullableDate(connection.connected_at)
    && validNullableDate(connection.disconnected_at)
    && validNullableDate(connection.last_refresh_at)
    && validNullableDate(connection.last_sync_at)
    && (
      connection.last_error_code === null
      || (
        typeof connection.last_error_code === 'string'
        && connection.last_error_code.length <= 64
        && /^melhor_envio_[a-z0-9_]+$/.test(connection.last_error_code)
      )
    )
    && validNullableDate(connection.last_error_at)
    && Number.isInteger(connection.version)
    && connection.version >= 0
    && connection.version <= MAX_VERSION,
  )
}

function validExternalId(value) {
  return Number.isInteger(value) && value >= 0
}

function validServiceCompany(company) {
  return Boolean(
    hasExactKeys(company, COMPANY_KEYS)
    && Number.isInteger(company.id)
    && company.id >= 0
    && validExternalId(company.external_id)
    && typeof company.name === 'string'
    && company.name.length > 0
    && company.name.length <= 255
    && (company.picture === null || validHttpUrl(company.picture))
    && typeof company.is_available === 'boolean',
  )
}

function validService(service) {
  return Boolean(
    hasExactKeys(service, SERVICE_KEYS)
    && Number.isInteger(service.id)
    && service.id >= 0
    && validExternalId(service.external_id)
    && typeof service.name === 'string'
    && service.name.length > 0
    && service.name.length <= 255
    && typeof service.type === 'string'
    && service.type.length <= 64
    && typeof service.range === 'string'
    && service.range.length <= 64
    && typeof service.is_available === 'boolean'
    && typeof service.is_enabled === 'boolean'
    && Number.isInteger(service.version)
    && service.version >= 0
    && service.version <= MAX_VERSION
    && validServiceCompany(service.company)
    && validIsoDate(service.first_seen_at)
    && validIsoDate(service.last_seen_at)
    && validIsoDate(service.updated_at),
  )
}

function validServicesList(services) {
  return Array.isArray(services) && services.every(validService)
}

function validAuthorizationUrl(value) {
  if (typeof value !== 'string' || value.length > 2048) return false
  if (/[\s\u0000-\u001f\u007f]/.test(value)) return false
  try {
    const parsed = new URL(value)
    return Boolean(
      parsed.protocol === 'https:'
      && (parsed.hostname === 'sandbox.melhorenvio.com.br'
        || parsed.hostname === 'melhorenvio.com.br')
      && parsed.port === ''
      && parsed.pathname === '/oauth/authorize'
      && !parsed.username
      && !parsed.password
      && !parsed.hash,
    )
  } catch {
    return false
  }
}

function melhorEnvioFailure(result) {
  const code = codeOf(result.data)
  if (!code || !Object.hasOwn(MELHOR_ENVIO_ERROR_KINDS, code)) return null
  return {
    kind: MELHOR_ENVIO_ERROR_KINDS[code],
    status: result.status,
    code,
    detail: detailOf(result.data),
  }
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
  const domain = melhorEnvioFailure(result)
  if (domain) return domain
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
  const domain = melhorEnvioFailure(result)
  if (domain) return domain
  if (result.status >= 500) {
    return { kind: 'uncertain', status: result.status, code: codeOf(result.data) }
  }
  if (result.ok) return result
  return failure(result)
}

async function mutate(path, method, payload, { signal, timeoutMs } = {}) {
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
    timeoutMs,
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


export async function fetchMelhorEnvioConnection({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.melhorEnvioConnection, { signal })
  if (result.ok) {
    if (
      hasExactKeys(result.data, ['connection'])
      && validConnection(result.data.connection)
    ) {
      return { kind: 'ok', status: result.status, connection: result.data.connection }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function startMelhorEnvioAuthorization({ signal } = {}) {
  const result = await mutate(ENDPOINTS.melhorEnvioAuthorize, 'POST', undefined, {
    signal,
  })
  return mutationReply(result, 'authorization_url', validAuthorizationUrl)
}

export async function disconnectMelhorEnvio(payload, { signal } = {}) {
  const result = await mutate(
    ENDPOINTS.melhorEnvioDisconnect,
    'POST',
    payload,
    { signal },
  )
  return mutationReply(result, 'connection', validConnection)
}

export async function syncMelhorEnvio({ signal } = {}) {
  const result = await mutate(ENDPOINTS.melhorEnvioSync, 'POST', undefined, {
    signal,
    timeoutMs: 90000,
  })
  if (result.kind) return result
  if (result.ok) {
    if (
      hasExactKeys(result.data, ['connection', 'services'])
      && validConnection(result.data.connection)
      && validServicesList(result.data.services)
    ) {
      return {
        kind: 'ok',
        status: result.status,
        connection: result.data.connection,
        services: result.data.services,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function fetchMelhorEnvioServices({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.melhorEnvioServices, { signal })
  if (result.ok) {
    if (
      hasExactKeys(result.data, ['services'])
      && validServicesList(result.data.services)
    ) {
      return { kind: 'ok', status: result.status, services: result.data.services }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function updateMelhorEnvioService(id, payload, { signal } = {}) {
  const result = await mutate(
    ENDPOINTS.melhorEnvioService(id),
    'PATCH',
    payload,
    { signal },
  )
  return mutationReply(result, 'service', validService)
}
