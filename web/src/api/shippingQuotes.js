import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'

export const ENDPOINTS = {
  quotes: '/api/shipping/quotes/',
  estimate: '/api/shipping/quotes/estimate/',
  quote: id => `/api/shipping/quotes/${encodeURIComponent(id)}/`,
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const POSTAL_CODE_PATTERN = /^[0-9]{8}$/
const MONEY_PATTERN = /^(?:0|[1-9][0-9]{0,9})\.[0-9]{2}$/
const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/
const CONTROL_PATTERN = /[\u0000-\u001f\u007f]/
const QUOTE_KEYS = ['quote_id', 'expires_at', 'subtotal', 'options']
const ESTIMATE_KEYS = ['postal_code', 'subtotal', 'options']
const OPTION_KEYS = [
  'service_id',
  'company_name',
  'service_name',
  'custom_price',
  'custom_delivery_time',
  'total_estimated',
]
const ERROR_KINDS = {
  shipping_quote_item_unavailable: 'quote_item_unavailable',
  shipping_quote_packing_unavailable: 'quote_packing_unavailable',
  shipping_quote_no_options: 'quote_no_options',
  shipping_quote_origin_unavailable: 'quote_origin_unavailable',
  shipping_quote_rate_limited: 'rate_limited',
  shipping_quote_not_found: 'quote_not_found',
  shipping_quote_expired: 'quote_expired',
  melhor_envio_disabled: 'disabled',
  melhor_envio_not_configured: 'not_configured',
  melhor_envio_not_connected: 'not_connected',
  melhor_envio_reauthorization_required: 'reauthorization_required',
  melhor_envio_provider_timeout: 'provider_timeout',
  melhor_envio_provider_unavailable: 'provider_unavailable',
  melhor_envio_provider_server_error: 'provider_unavailable',
  melhor_envio_invalid_response: 'invalid_response',
  melhor_envio_rate_limited: 'rate_limited',
  profile_required: 'profile_required',
  profile_incomplete: 'profile_incomplete',
  address_incomplete: 'address_incomplete',
  request_conflict: 'conflict',
  authentication_api_disabled: 'disabled',
  validation_error: 'validation',
  payload_too_large: 'too_large',
  invalid_json: 'invalid',
  invalid_payload: 'invalid',
  unsupported_media_type: 'invalid',
}

function hasExactKeys(value, keys) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const actual = Object.keys(value)
  return actual.length === keys.length && keys.every(key => Object.hasOwn(value, key))
}

function moneyCents(value) {
  if (typeof value !== 'string' || !MONEY_PATTERN.test(value)) return null
  const [whole, fraction] = value.split('.')
  const cents = Number(whole) * 100 + Number(fraction)
  return Number.isSafeInteger(cents) ? cents : null
}

function validName(value) {
  return (
    typeof value === 'string'
    && value.length > 0
    && value.length <= 255
    && !CONTROL_PATTERN.test(value)
  )
}

function validOption(option, subtotalCents) {
  if (!hasExactKeys(option, OPTION_KEYS)) return false
  const customCents = moneyCents(option.custom_price)
  const totalCents = moneyCents(option.total_estimated)
  return Boolean(
    Number.isSafeInteger(option.service_id)
    && option.service_id >= 1
    && validName(option.company_name)
    && validName(option.service_name)
    && customCents !== null
    && totalCents !== null
    && Number.isInteger(option.custom_delivery_time)
    && option.custom_delivery_time >= 0
    && option.custom_delivery_time <= 3650
    && totalCents === subtotalCents + customCents,
  )
}

export function validShippingQuote(quote) {
  if (!hasExactKeys(quote, QUOTE_KEYS)) return false
  if (
    typeof quote.quote_id !== 'string'
    || !UUID_PATTERN.test(quote.quote_id)
    || typeof quote.expires_at !== 'string'
    || quote.expires_at.length > 64
    || !ISO_DATE_PATTERN.test(quote.expires_at)
    || !Number.isFinite(Date.parse(quote.expires_at))
  ) {
    return false
  }
  const subtotalCents = moneyCents(quote.subtotal)
  if (subtotalCents === null || subtotalCents <= 0) return false
  if (
    !Array.isArray(quote.options)
    || quote.options.length === 0
    || quote.options.length > 100
  ) {
    return false
  }
  const seen = new Set()
  for (const option of quote.options) {
    if (!validOption(option, subtotalCents)) return false
    if (seen.has(option.service_id)) return false
    seen.add(option.service_id)
  }
  return true
}

export function validShippingEstimate(estimate) {
  if (!hasExactKeys(estimate, ESTIMATE_KEYS)) return false
  if (
    typeof estimate.postal_code !== 'string'
    || !POSTAL_CODE_PATTERN.test(estimate.postal_code)
  ) {
    return false
  }
  const subtotalCents = moneyCents(estimate.subtotal)
  if (subtotalCents === null || subtotalCents <= 0) return false
  if (
    !Array.isArray(estimate.options)
    || estimate.options.length === 0
    || estimate.options.length > 100
  ) {
    return false
  }
  const seen = new Set()
  for (const option of estimate.options) {
    if (!validOption(option, subtotalCents)) return false
    if (seen.has(option.service_id)) return false
    seen.add(option.service_id)
  }
  return true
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
  const status = result.status
  const code = typeof result.data?.code === 'string' ? result.data.code : null
  const detail = typeof result.data?.detail === 'string' ? result.data.detail : null
  const fields = fieldsOf(result.data)
  if (status === 401) return { kind: 'anonymous', status, code, detail }
  if (status === 403) {
    if (code === 'csrf_failed') {
      clearCsrfToken()
      return { kind: 'csrf', status, code, detail }
    }
    if (code === 'email_verification_required') {
      return { kind: 'verification_required', status, code, detail }
    }
    if (code === 'account_inactive') {
      return { kind: 'inactive', status, code, detail }
    }
    return { kind: 'forbidden', status, code, detail }
  }
  if (status === 429) {
    return { kind: 'rate_limited', status, code, detail }
  }
  if (code && Object.hasOwn(ERROR_KINDS, code)) {
    return { kind: ERROR_KINDS[code], status, code, detail, fields }
  }
  if (status === 400) {
    return {
      kind: fields ? 'validation' : 'invalid',
      status,
      code,
      detail,
      fields,
    }
  }
  if (status === 404) return { kind: 'not_found', status, code, detail }
  if (status === 410) return { kind: 'quote_expired', status, code, detail }
  if (status === 409) return { kind: 'conflict', status, code, detail, fields }
  if (status === 413) return { kind: 'too_large', status, code, detail }
  if (status === 415) return { kind: 'invalid', status, code, detail }
  if (status >= 500) return { kind: 'server', status, code, detail }
  return { kind: 'http', status, code, detail }
}

export async function calculateShippingQuote(payload, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (csrf.kind === 'network' || csrf.kind === 'timeout') {
      return { kind: csrf.kind, status: 0 }
    }
    if (csrf.kind === 'disabled') {
      return { kind: 'disabled', status: 503, code: csrf.code ?? null }
    }
    if (csrf.kind === 'csrf' || csrf.status === 403) {
      clearCsrfToken()
      return { kind: 'csrf', status: 403, code: csrf.code ?? null }
    }
    return { kind: 'http', status: csrf.status ?? 0, code: csrf.code ?? null }
  }
  const result = await requestJson(ENDPOINTS.quotes, {
    method: 'POST',
    body: payload,
    signal,
    timeoutMs: 60000,
    headers: { 'X-CSRFToken': csrf.token },
  })
  if (result.ok) {
    if (
      hasExactKeys(result.data, ['quote'])
      && validShippingQuote(result.data.quote)
    ) {
      return { kind: 'ok', status: result.status, quote: result.data.quote }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function estimateShippingQuote(payload, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (csrf.kind === 'network' || csrf.kind === 'timeout') {
      return { kind: csrf.kind, status: 0 }
    }
    if (csrf.kind === 'disabled') {
      return { kind: 'disabled', status: 503, code: csrf.code ?? null }
    }
    if (csrf.kind === 'csrf' || csrf.status === 403) {
      clearCsrfToken()
      return { kind: 'csrf', status: 403, code: csrf.code ?? null }
    }
    return { kind: 'http', status: csrf.status ?? 0, code: csrf.code ?? null }
  }
  const result = await requestJson(ENDPOINTS.estimate, {
    method: 'POST',
    body: payload,
    signal,
    timeoutMs: 60000,
    headers: { 'X-CSRFToken': csrf.token },
  })
  if (result.ok) {
    if (
      hasExactKeys(result.data, ['estimate'])
      && validShippingEstimate(result.data.estimate)
    ) {
      return { kind: 'ok', status: result.status, estimate: result.data.estimate }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function fetchShippingQuote(quoteId, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.quote(quoteId), { signal })
  if (result.ok) {
    if (
      hasExactKeys(result.data, ['quote'])
      && validShippingQuote(result.data.quote)
    ) {
      return { kind: 'ok', status: result.status, quote: result.data.quote }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}
