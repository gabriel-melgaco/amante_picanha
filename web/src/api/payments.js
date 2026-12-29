import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'

export const PAYMENT_ENDPOINTS = {
  config: '/api/payments/config/',
  options: orderId => `/api/orders/${encodeURIComponent(orderId)}/payment-options/`,
  attempts: orderId => `/api/orders/${encodeURIComponent(orderId)}/payments/`,
  attempt: (orderId, attemptId) => (
    `/api/orders/${encodeURIComponent(orderId)}/payments/${encodeURIComponent(attemptId)}/`
  ),
  operationRecovery: (orderId, operationId) => (
    `/api/orders/${encodeURIComponent(orderId)}/payments/operations/${encodeURIComponent(operationId)}/`
  ),
  managementSettings: '/api/management/payments/settings/',
  managementAttempts: '/api/management/payments/attempts/',
  managementIncidents: '/api/management/payments/incidents/',
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const MONEY_PATTERN = /^(?:0|[1-9][0-9]{0,9})\.[0-9]{2}$/
const RATE_PATTERN = /^(?:0|[1-9][0-9]{0,2})\.[0-9]{4}$/
const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/
const CONTROL_PATTERN = /[\u0000-\u001f\u007f]/
const ATTEMPT_STATUS_LABELS = {
  preparing: 'Preparando',
  pending: 'Pendente',
  action_required: 'Ação necessária',
  approved: 'Aprovado',
  declined: 'Recusado',
  cancelled: 'Cancelado',
  expired: 'Expirado',
  uncertain: 'Inconclusivo',
}
const OPERATION_RECOVERY_STATES = new Set([
  'attempt_found',
  'in_flight',
  'inconclusive',
  'pending_observation',
  'absence_confirmed',
  'order_not_payable',
])
const OPERATION_RECOVERY_ATTEMPT_STATES = new Set([
  'attempt_found',
  'in_flight',
  'inconclusive',
])
const ATTEMPT_KEYS = [
  'attempt_id',
  'order_id',
  'method',
  'status',
  'status_label',
  'installments',
  'base_amount',
  'rate_percent',
  'surcharge_amount',
  'total_amount',
  'installment_amount',
  'environment',
  'settings_version',
  'provider_order_id',
  'provider_transaction_id',
  'failure_code',
  'created_at',
  'updated_at',
  'approved_at',
  'hold_expires_at',
  'remote_expires_at',
  'action_required_at',
]
const DETAIL_KEYS = [...ATTEMPT_KEYS, 'sync_error', 'pix', 'three_ds']
const SETTINGS_KEYS = [
  'id',
  'card_enabled',
  'pix_enabled',
  'pix_discount_percent',
  'max_installments',
  'seller_absorbs_installments',
  'store_surcharge_enabled',
  'rates',
  'version',
  'created_at',
  'updated_at',
]
const RATE_KEYS = ['installments', 'rate_percent']
const ADMIN_ATTEMPT_KEYS = [
  'attempt_id',
  'order_id',
  'method',
  'status',
  'status_label',
  'installments',
  'base_amount',
  'rate_percent',
  'surcharge_amount',
  'total_amount',
  'installment_amount',
  'environment',
  'failure_code',
  'provider_order_id',
  'reconcile_attempts',
  'created_at',
  'updated_at',
  'approved_at',
  'hold_expires_at',
]
const INCIDENT_KEYS = [
  'incident_id',
  'order_id',
  'attempt_id',
  'kind',
  'detail_code',
  'status',
  'status_label',
  'evidence',
  'created_at',
  'resolved_at',
]
const ERROR_KINDS = {
  authentication_required: 'anonymous',
  email_verification_required: 'verification_required',
  account_inactive: 'inactive',
  admin_access_denied: 'denied',
  payment_not_found: 'not_found',
  payment_options_changed: 'options_changed',
  payment_in_progress: 'in_progress',
  payment_review_required: 'review_required',
  order_expired: 'order_expired',
  order_already_paid: 'order_paid',
  order_not_payable: 'order_not_payable',
  order_reservation_unavailable: 'reservation_unavailable',
  payment_method_unavailable: 'method_unavailable',
  installment_unavailable: 'installment_unavailable',
  installment_interest_unverified: 'installment_interest_unverified',
  store_surcharge_disabled: 'store_surcharge_disabled',
  payment_operation_conflict: 'operation_conflict',
  payment_operation_closed: 'operation_closed',
  payment_rate_limited: 'rate_limited',
  payment_provider_disabled: 'provider_unavailable',
  payment_provider_not_configured: 'provider_unavailable',
  payment_provider_unavailable: 'provider_unavailable',
  payment_amount_unavailable: 'amount_unavailable',
  payment_settings_conflict: 'settings_conflict',
  payment_webhook_unavailable: 'provider_unavailable',
  request_conflict: 'conflict',
}

function hasExactKeys(value, keys) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const actual = Object.keys(value)
  return actual.length === keys.length && keys.every(key => Object.hasOwn(value, key))
}

function validCode(value, maximum = 64) {
  return (
    typeof value === 'string'
    && value.length <= maximum
    && !CONTROL_PATTERN.test(value)
  )
}

function validTimestamp(value) {
  return (
    typeof value === 'string'
    && value.length <= 64
    && ISO_DATE_PATTERN.test(value)
    && Number.isFinite(Date.parse(value))
  )
}

function validNullableTimestamp(value) {
  return value === null || validTimestamp(value)
}

function moneyCents(value) {
  if (typeof value !== 'string' || !MONEY_PATTERN.test(value)) return null
  const [whole, fraction] = value.split('.')
  const cents = Number(whole) * 100 + Number(fraction)
  return Number.isSafeInteger(cents) ? cents : null
}

function validMoney(value) {
  return moneyCents(value) !== null
}

function signedMoneyCents(value) {
  if (typeof value !== 'string' || !value.startsWith('-')) return moneyCents(value)
  const cents = moneyCents(value.slice(1))
  return cents === null ? null : -cents
}

function validRate(value) {
  return typeof value === 'string' && RATE_PATTERN.test(value)
}

const MERCADO_PAGO_HOST_ROOTS = [
  'mercadopago.com.br',
  'mercadopago.com',
  'mercadopago.com.ar',
]

export function validMercadoPagoUrl(value) {
  if (typeof value !== 'string' || value.length > 2000) return false
  if (/[\s\u0000-\u001f\u007f]/.test(value)) return false
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.username || url.password) return false
    const host = url.hostname.toLowerCase()
    return MERCADO_PAGO_HOST_ROOTS.some(root => (
      host === root || host.endsWith(`.${root}`)
    ))
  } catch {
    return false
  }
}

function validAttemptCore(attempt) {
  if (
    typeof attempt.attempt_id !== 'string'
    || !UUID_PATTERN.test(attempt.attempt_id)
    || typeof attempt.order_id !== 'string'
    || !UUID_PATTERN.test(attempt.order_id)
    || !['pix', 'card'].includes(attempt.method)
    || !Object.hasOwn(ATTEMPT_STATUS_LABELS, attempt.status)
    || attempt.status_label !== ATTEMPT_STATUS_LABELS[attempt.status]
    || !Number.isInteger(attempt.installments)
    || attempt.installments < 1
    || attempt.installments > 36
    || !validMoney(attempt.base_amount)
    || !validRate(attempt.rate_percent)
    || signedMoneyCents(attempt.surcharge_amount) === null
    || !validMoney(attempt.total_amount)
    || !validMoney(attempt.installment_amount)
    || !['sandbox', 'production'].includes(attempt.environment)
    || !Number.isInteger(attempt.settings_version)
    || attempt.settings_version < 0
    || !validCode(attempt.provider_order_id, 128)
    || !validCode(attempt.provider_transaction_id, 128)
    || !validCode(attempt.failure_code, 64)
    || !validTimestamp(attempt.created_at)
    || !validTimestamp(attempt.updated_at)
    || !validNullableTimestamp(attempt.approved_at)
    || !validNullableTimestamp(attempt.hold_expires_at)
    || !validNullableTimestamp(attempt.remote_expires_at)
    || !validNullableTimestamp(attempt.action_required_at)
  ) {
    return false
  }
  const base = moneyCents(attempt.base_amount)
  const surcharge = signedMoneyCents(attempt.surcharge_amount)
  const total = moneyCents(attempt.total_amount)
  return Boolean(
    base !== null
    && surcharge !== null
    && total !== null
    && total === base + surcharge
    && (attempt.method === 'pix' || surcharge >= 0)
    && (attempt.method !== 'pix' || attempt.installments === 1),
  )
}

export function validPaymentAttemptSummary(attempt) {
  return Boolean(
    hasExactKeys(attempt, ATTEMPT_KEYS) && validAttemptCore(attempt),
  )
}

export function validPaymentAttemptDetail(attempt) {
  if (!hasExactKeys(attempt, DETAIL_KEYS) || !validAttemptCore(attempt)) {
    return false
  }
  if (!validCode(attempt.sync_error, 64)) return false
  if (attempt.pix !== null) {
    if (
      !hasExactKeys(attempt.pix, ['qr_code', 'qr_code_base64', 'ticket_url'])
      || typeof attempt.pix.qr_code !== 'string'
      || attempt.pix.qr_code.length < 1
      || attempt.pix.qr_code.length > 8192
      || CONTROL_PATTERN.test(attempt.pix.qr_code)
      || typeof attempt.pix.qr_code_base64 !== 'string'
      || attempt.pix.qr_code_base64.length < 1
      || attempt.pix.qr_code_base64.length > 1000000
      || !(attempt.pix.ticket_url === null || validMercadoPagoUrl(attempt.pix.ticket_url))
    ) {
      return false
    }
  }
  if (attempt.three_ds !== null) {
    if (
      !hasExactKeys(attempt.three_ds, ['challenge_url'])
      || !validMercadoPagoUrl(attempt.three_ds.challenge_url)
    ) {
      return false
    }
  }
  if (attempt.method === 'pix' && attempt.three_ds !== null) return false
  if (attempt.method === 'card' && attempt.pix !== null) return false
  return true
}

export function validPaymentOperationRecovery(recovery) {
  if (
    !hasExactKeys(recovery, [
      'order_id',
      'operation_id',
      'state',
      'attempt',
      'retry_after_seconds',
    ])
    || typeof recovery.order_id !== 'string'
    || !UUID_PATTERN.test(recovery.order_id)
    || typeof recovery.operation_id !== 'string'
    || !UUID_PATTERN.test(recovery.operation_id)
    || !OPERATION_RECOVERY_STATES.has(recovery.state)
    || !Number.isInteger(recovery.retry_after_seconds)
    || recovery.retry_after_seconds < 0
    || recovery.retry_after_seconds > 86400
  ) {
    return false
  }
  if (OPERATION_RECOVERY_ATTEMPT_STATES.has(recovery.state)) {
    return Boolean(
      validPaymentAttemptSummary(recovery.attempt)
      && recovery.attempt.order_id === recovery.order_id,
    )
  }
  return recovery.attempt === null
}

function validInstallment(installment) {
  if (
    !hasExactKeys(installment, [
      'installments',
      'rate_percent',
      'base_amount',
      'surcharge_amount',
      'total_amount',
      'installment_amount',
    ])
    || !Number.isInteger(installment.installments)
    || installment.installments < 1
    || installment.installments > 36
    || !validRate(installment.rate_percent)
    || !validMoney(installment.base_amount)
    || !validMoney(installment.surcharge_amount)
    || !validMoney(installment.total_amount)
    || !validMoney(installment.installment_amount)
  ) {
    return false
  }
  const base = moneyCents(installment.base_amount)
  const surcharge = moneyCents(installment.surcharge_amount)
  const total = moneyCents(installment.total_amount)
  return Boolean(
    base !== null
    && surcharge !== null
    && total !== null
    && total === base + surcharge,
  )
}

function validBlockedInstallment(installment) {
  return Boolean(
    hasExactKeys(installment, ['installments', 'rate_percent', 'reason'])
    && Number.isInteger(installment.installments)
    && installment.installments >= 1
    && installment.installments <= 36
    && validRate(installment.rate_percent)
    && validCode(installment.reason, 64),
  )
}

export function validPaymentOptions(options) {
  if (
    !hasExactKeys(options, [
      'order_id',
      'settings_version',
      'base_amount',
      'provider_ready',
      'pix',
      'card',
    ])
    || typeof options.order_id !== 'string'
    || !UUID_PATTERN.test(options.order_id)
    || !Number.isInteger(options.settings_version)
    || options.settings_version < 0
    || !validMoney(options.base_amount)
    || typeof options.provider_ready !== 'boolean'
  ) {
    return false
  }
  const pix = options.pix
  const pixKeys = ['enabled', 'amount', 'discount_percent', 'expires_minutes']
  if (pix && pix.enabled === false) pixKeys.push('reason')
  if (
    !hasExactKeys(pix, pixKeys)
    || typeof pix.enabled !== 'boolean'
    || !validMoney(pix.amount)
    || !validRate(pix.discount_percent)
    || Number(pix.discount_percent) >= 100
    || moneyCents(pix.amount) > moneyCents(options.base_amount)
    || (Number(pix.discount_percent) === 0 && pix.amount !== options.base_amount)
    || !Number.isInteger(pix.expires_minutes)
    || pix.expires_minutes < 1
    || pix.expires_minutes > 60
    || (pix.enabled === false && !validCode(pix.reason, 64))
  ) {
    return false
  }
  const card = options.card
  const cardKeys = [
    'enabled',
    'max_installments',
    'seller_absorbs_installments',
    'store_surcharge_enabled',
    'installments',
    'blocked_installments',
  ]
  if (card && card.enabled === false) cardKeys.push('reason')
  if (
    !hasExactKeys(card, cardKeys)
    || typeof card.enabled !== 'boolean'
    || !Number.isInteger(card.max_installments)
    || card.max_installments < 0
    || card.max_installments > 36
    || typeof card.seller_absorbs_installments !== 'boolean'
    || typeof card.store_surcharge_enabled !== 'boolean'
    || !Array.isArray(card.installments)
    || !Array.isArray(card.blocked_installments)
    || !card.installments.every(validInstallment)
    || !card.blocked_installments.every(validBlockedInstallment)
    || (card.enabled === false && (
      card.max_installments !== 0
      || !validCode(card.reason, 64)
    ))
    || (card.enabled === true && (
      card.max_installments < 1
      || card.installments.length < 1
    ))
  ) {
    return false
  }
  return true
}

export function validPaymentConfig(config) {
  return Boolean(
    hasExactKeys(config, [
      'provider',
      'enabled',
      'environment',
      'public_key',
      'settings_version',
    ])
    && config.provider === 'mercado_pago'
    && typeof config.enabled === 'boolean'
    && ['sandbox', 'production'].includes(config.environment)
    && (
      config.public_key === null
      || (
        typeof config.public_key === 'string'
        && config.public_key.length > 0
        && config.public_key.length <= 256
        && !CONTROL_PATTERN.test(config.public_key)
      )
    )
    && (!config.enabled || config.public_key !== null)
    && Number.isInteger(config.settings_version)
    && config.settings_version >= 0,
  )
}

export function validPaymentSettings(settings) {
  if (
    !hasExactKeys(settings, SETTINGS_KEYS)
    || !Number.isInteger(settings.id)
    || typeof settings.card_enabled !== 'boolean'
    || typeof settings.pix_enabled !== 'boolean'
    || !validRate(settings.pix_discount_percent)
    || Number(settings.pix_discount_percent) >= 100
    || !Number.isInteger(settings.max_installments)
    || settings.max_installments < 0
    || settings.max_installments > 36
    || typeof settings.seller_absorbs_installments !== 'boolean'
    || typeof settings.store_surcharge_enabled !== 'boolean'
    || !Array.isArray(settings.rates)
    || !Number.isInteger(settings.version)
    || settings.version < 0
    || !validTimestamp(settings.created_at)
    || !validTimestamp(settings.updated_at)
  ) {
    return false
  }
  return settings.rates.every(rate => (
    hasExactKeys(rate, RATE_KEYS)
    && Number.isInteger(rate.installments)
    && rate.installments >= 1
    && rate.installments <= 36
    && validRate(rate.rate_percent)
  ))
}

export function validAdminPaymentAttempt(attempt) {
  return Boolean(
    hasExactKeys(attempt, ADMIN_ATTEMPT_KEYS)
    && typeof attempt.attempt_id === 'string'
    && UUID_PATTERN.test(attempt.attempt_id)
    && typeof attempt.order_id === 'string'
    && UUID_PATTERN.test(attempt.order_id)
    && ['pix', 'card'].includes(attempt.method)
    && Object.hasOwn(ATTEMPT_STATUS_LABELS, attempt.status)
    && attempt.status_label === ATTEMPT_STATUS_LABELS[attempt.status]
    && Number.isInteger(attempt.installments)
    && validMoney(attempt.base_amount)
    && validRate(attempt.rate_percent)
    && signedMoneyCents(attempt.surcharge_amount) !== null
    && validMoney(attempt.total_amount)
    && validMoney(attempt.installment_amount)
    && ['sandbox', 'production'].includes(attempt.environment)
    && validCode(attempt.failure_code, 64)
    && validCode(attempt.provider_order_id, 128)
    && Number.isInteger(attempt.reconcile_attempts)
    && attempt.reconcile_attempts >= 0
    && validTimestamp(attempt.created_at)
    && validTimestamp(attempt.updated_at)
    && validNullableTimestamp(attempt.approved_at)
    && validNullableTimestamp(attempt.hold_expires_at),
  )
}

export function validPaymentIncident(incident) {
  return Boolean(
    hasExactKeys(incident, INCIDENT_KEYS)
    && typeof incident.incident_id === 'string'
    && UUID_PATTERN.test(incident.incident_id)
    && typeof incident.order_id === 'string'
    && UUID_PATTERN.test(incident.order_id)
    && (
      incident.attempt_id === null
      || (typeof incident.attempt_id === 'string' && UUID_PATTERN.test(incident.attempt_id))
    )
    && validCode(incident.kind, 48)
    && validCode(incident.detail_code, 64)
    && ['open', 'resolved'].includes(incident.status)
    && incident.status_label === (incident.status === 'open' ? 'Aberto' : 'Resolvido')
    && incident.evidence
    && typeof incident.evidence === 'object'
    && !Array.isArray(incident.evidence)
    && validTimestamp(incident.created_at)
    && validNullableTimestamp(incident.resolved_at),
  )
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
  const status = result.status
  const code = codeOf(result.data)
  const detail = detailOf(result.data)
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
    if (code === 'account_inactive') return { kind: 'inactive', status, code, detail }
    if (code === 'admin_access_denied') return { kind: 'denied', status, code, detail }
    return { kind: 'forbidden', status, code, detail }
  }
  if (code && Object.hasOwn(ERROR_KINDS, code)) {
    const retryAfter = Number(result.data?.retry_after)
    return {
      kind: ERROR_KINDS[code],
      status,
      code,
      detail,
      ...(fields ? { fields } : {}),
      ...(Number.isFinite(retryAfter) && retryAfter > 0
        ? { retryAfter }
        : {}),
    }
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
  if (status === 409) return { kind: 'conflict', status, code, detail, fields }
  if (status === 413) return { kind: 'too_large', status, code, detail }
  if (status === 415) return { kind: 'invalid', status, code, detail }
  if (status === 429) return { kind: 'rate_limited', status, code, detail }
  if (status >= 500) return { kind: 'server', status, code, detail }
  return { kind: 'http', status, code, detail }
}

async function mutate(
  path,
  method,
  body,
  { signal, timeoutMs, notSent = false } = {},
) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (notSent) {
      return {
        kind: 'not_sent',
        status: 0,
        reason: csrf.kind ?? 'csrf',
        ...(typeof csrf.code === 'string' ? { code: csrf.code } : {}),
      }
    }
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
  return requestJson(path, {
    method,
    body,
    signal,
    timeoutMs,
    headers: { 'X-CSRFToken': csrf.token },
  })
}

function writeFailure(result) {
  return result.kind ? result : failure(result)
}

export async function fetchPaymentConfig({ signal } = {}) {
  const result = await requestJson(PAYMENT_ENDPOINTS.config, { signal })
  if (!result.ok) return failure(result)
  if (!validPaymentConfig(result.data)) {
    return { kind: 'invalid_response', status: result.status }
  }
  return { kind: 'ok', status: result.status, config: result.data }
}

export async function fetchPaymentOptions(orderId, { signal } = {}) {
  const result = await requestJson(PAYMENT_ENDPOINTS.options(orderId), { signal })
  if (!result.ok) return failure(result)
  if (
    !hasExactKeys(result.data, ['options'])
    || !validPaymentOptions(result.data.options)
  ) {
    return { kind: 'invalid_response', status: result.status }
  }
  return { kind: 'ok', status: result.status, options: result.data.options }
}

export async function createPaymentAttempt(orderId, payload, { signal } = {}) {
  const result = await mutate(
    PAYMENT_ENDPOINTS.attempts(orderId),
    'POST',
    payload,
    { signal, timeoutMs: 30000, notSent: true },
  )
  if (result.ok) {
    if (
      !hasExactKeys(result.data, ['attempt', 'replayed'])
      || typeof result.data.replayed !== 'boolean'
      || !validPaymentAttemptSummary(result.data.attempt)
      || ![200, 201].includes(result.status)
    ) {
      return { kind: 'invalid_response', status: result.status }
    }
    return {
      kind: 'ok',
      status: result.status,
      attempt: result.data.attempt,
      replayed: result.data.replayed,
    }
  }
  const mapped = writeFailure(result)
  if (mapped.code === 'payment_options_changed') {
    if (validPaymentOptions(result.data?.options)) {
      return {
        kind: 'options_changed',
        status: result.status,
        code: mapped.code,
        detail: mapped.detail,
        options: result.data.options,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (validPaymentAttemptSummary(result.data?.attempt)) {
    return { ...mapped, attempt: result.data.attempt }
  }
  return mapped
}

export async function fetchPaymentAttempt(orderId, attemptId, { signal } = {}) {
  const result = await requestJson(PAYMENT_ENDPOINTS.attempt(orderId, attemptId), {
    signal,
  })
  if (!result.ok) return failure(result)
  if (
    !hasExactKeys(result.data, ['attempt'])
    || !validPaymentAttemptDetail(result.data.attempt)
  ) {
    return { kind: 'invalid_response', status: result.status }
  }
  return { kind: 'ok', status: result.status, attempt: result.data.attempt }
}

export async function recoverPaymentOperation(
  orderId,
  operationId,
  { signal } = {},
) {
  const result = await requestJson(
    PAYMENT_ENDPOINTS.operationRecovery(orderId, operationId),
    { signal },
  )
  if (!result.ok) return failure(result)
  if (
    !hasExactKeys(result.data, ['recovery'])
    || !validPaymentOperationRecovery(result.data.recovery)
    || result.data.recovery.order_id !== orderId
    || result.data.recovery.operation_id !== operationId
  ) {
    return { kind: 'invalid_response', status: result.status }
  }
  return { kind: 'ok', status: result.status, recovery: result.data.recovery }
}

export async function fetchManagedPaymentSettings({ signal } = {}) {
  const result = await requestJson(PAYMENT_ENDPOINTS.managementSettings, { signal })
  if (!result.ok) return failure(result)
  if (
    !hasExactKeys(result.data, ['settings'])
    || !validPaymentSettings(result.data.settings)
  ) {
    return { kind: 'invalid_response', status: result.status }
  }
  return { kind: 'ok', status: result.status, settings: result.data.settings }
}

export async function updateManagedPaymentSettings(payload, { signal } = {}) {
  const result = await mutate(
    PAYMENT_ENDPOINTS.managementSettings,
    'PATCH',
    payload,
    { signal },
  )
  if (result.ok) {
    if (
      !hasExactKeys(result.data, ['settings'])
      || !validPaymentSettings(result.data.settings)
    ) {
      return { kind: 'invalid_response', status: result.status }
    }
    return { kind: 'ok', status: result.status, settings: result.data.settings }
  }
  return writeFailure(result)
}

function parsePagination(result, validator) {
  const data = result.data
  if (
    !hasExactKeys(data, ['count', 'page', 'page_size', 'pages', 'results'])
    || !Number.isInteger(data.count)
    || data.count < 0
    || !Number.isInteger(data.page)
    || data.page < 1
    || !Number.isInteger(data.page_size)
    || data.page_size < 1
    || !Number.isInteger(data.pages)
    || data.pages < 0
    || !Array.isArray(data.results)
    || !data.results.every(validator)
  ) {
    return null
  }
  return data
}

export async function fetchManagedPaymentAttempts({
  page = 1,
  pageSize = 20,
  status = '',
  signal,
} = {}) {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  if (status) query.set('status', status)
  const result = await requestJson(
    `${PAYMENT_ENDPOINTS.managementAttempts}?${query}`,
    { signal },
  )
  if (!result.ok) return failure(result)
  const data = parsePagination(result, validAdminPaymentAttempt)
  if (!data) return { kind: 'invalid_response', status: result.status }
  return {
    kind: 'ok',
    status: result.status,
    count: data.count,
    page: data.page,
    pageSize: data.page_size,
    pages: data.pages,
    results: data.results,
  }
}

export async function fetchManagedPaymentIncidents({
  page = 1,
  pageSize = 20,
  status = '',
  signal,
} = {}) {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  if (status) query.set('status', status)
  const result = await requestJson(
    `${PAYMENT_ENDPOINTS.managementIncidents}?${query}`,
    { signal },
  )
  if (!result.ok) return failure(result)
  const data = parsePagination(result, validPaymentIncident)
  if (!data) return { kind: 'invalid_response', status: result.status }
  return {
    kind: 'ok',
    status: result.status,
    count: data.count,
    page: data.page,
    pageSize: data.page_size,
    pages: data.pages,
    results: data.results,
  }
}

export function newPaymentOperationId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  const bytes = new Uint8Array(16)
  globalThis.crypto.getRandomValues(bytes)
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = [...bytes].map(byte => byte.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}
