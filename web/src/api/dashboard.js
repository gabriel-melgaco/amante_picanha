import { requestJson } from './accounts.js'

export const DASHBOARD_ENDPOINT = '/api/management/dashboard/'
export const DASHBOARD_PERIODS = ['today', '7d', '30d', 'custom']
export const SHIPPING_STAGE_KEYS = [
  'not_started',
  'cart',
  'purchased',
  'label_generated',
  'partially_posted',
  'posted',
  'delivered',
  'attention',
  'review',
]

const MONEY_PATTERN = /^(?:0|[1-9][0-9]{0,9})\.[0-9]{2}$/
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/
const ISO_TIMESTAMP_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/

function hasExactKeys(value, keys) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const actual = Object.keys(value)
  return actual.length === keys.length && keys.every(key => Object.hasOwn(value, key))
}

function count(value) {
  return Number.isSafeInteger(value) && value >= 0
}

function money(value) {
  return typeof value === 'string' && MONEY_PATTERN.test(value)
}

function isoDate(value) {
  return (
    typeof value === 'string'
    && DATE_PATTERN.test(value)
    && Number.isFinite(Date.parse(`${value}T00:00:00Z`))
  )
}

function timestamp(value) {
  return (
    typeof value === 'string'
    && value.length <= 64
    && ISO_TIMESTAMP_PATTERN.test(value)
    && Number.isFinite(Date.parse(value))
  )
}

function validAudienceSeries(series, days) {
  return (
    Array.isArray(series)
    && series.length === days
    && series.every(item => (
      hasExactKeys(item, ['date', 'visits', 'estimated_daily_unique'])
      && isoDate(item.date)
      && count(item.visits)
      && count(item.estimated_daily_unique)
    ))
  )
}

function validSalesSeries(series, days) {
  return (
    Array.isArray(series)
    && series.length === days
    && series.every(item => (
      hasExactKeys(item, ['date', 'paid_orders', 'revenue'])
      && isoDate(item.date)
      && count(item.paid_orders)
      && money(item.revenue)
    ))
  )
}

export function validDashboard(value) {
  if (
    !hasExactKeys(value, [
      'environment',
      'is_sandbox',
      'financial_scope',
      'generated_at',
      'timezone',
      'period',
      'audience',
      'sales',
      'orders',
      'shipping',
      'pending_classification',
      'financial_review',
    ])
  ) return false
  if (!['sandbox', 'production'].includes(value.environment)) return false
  if (value.is_sandbox !== (value.environment === 'sandbox')) return false
  if (value.financial_scope !== 'commercial_revenue') return false
  if (!timestamp(value.generated_at)) return false
  if (value.timezone !== 'America/Sao_Paulo') return false
  if (
    !hasExactKeys(value.period, ['key', 'start', 'end', 'days'])
    || !DASHBOARD_PERIODS.includes(value.period.key)
    || !isoDate(value.period.start)
    || !isoDate(value.period.end)
    || !Number.isSafeInteger(value.period.days)
    || value.period.days < 1
  ) return false
  const { days } = value.period

  if (
    !hasExactKeys(value.audience, [
      'enabled',
      'visits',
      'estimated_daily_unique_sum',
      'series',
    ])
    || typeof value.audience.enabled !== 'boolean'
    || !count(value.audience.visits)
    || !count(value.audience.estimated_daily_unique_sum)
    || !validAudienceSeries(value.audience.series, days)
  ) return false

  if (
    !hasExactKeys(value.sales, [
      'reference',
      'paid_orders',
      'revenue',
      'average_ticket',
      'product_subtotal',
      'contracted_shipping',
      'series',
    ])
    || value.sales.reference !== 'paid_at'
    || !count(value.sales.paid_orders)
    || !money(value.sales.revenue)
    || !money(value.sales.average_ticket)
    || !money(value.sales.product_subtotal)
    || !money(value.sales.contracted_shipping)
    || !validSalesSeries(value.sales.series, days)
  ) return false

  if (
    !hasExactKeys(value.orders, ['reference', 'statuses'])
    || value.orders.reference !== 'created_at'
    || !hasExactKeys(value.orders.statuses, [
      'awaiting_payment',
      'paid',
      'cancelled',
      'expired',
    ])
    || !Object.values(value.orders.statuses).every(count)
  ) return false

  if (
    !hasExactKeys(value.shipping, [
      'reference',
      'stages',
      'posted_or_delivered',
      'awaiting_action_or_shipment',
    ])
    || value.shipping.reference !== 'paid_at'
    || !hasExactKeys(value.shipping.stages, SHIPPING_STAGE_KEYS)
    || !Object.values(value.shipping.stages).every(count)
    || !count(value.shipping.posted_or_delivered)
    || !count(value.shipping.awaiting_action_or_shipment)
  ) return false

  for (const section of ['pending_classification', 'financial_review']) {
    if (
      !hasExactKeys(value[section], ['paid_orders', 'total'])
      || !count(value[section].paid_orders)
      || !money(value[section].total)
    ) return false
  }
  return true
}

function codeOf(data) {
  return typeof data?.code === 'string' ? data.code : null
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
  if (result.status === 401) return { kind: 'anonymous', status: 401, code }
  if (result.status === 403) {
    if (code === 'email_verification_required') {
      return { kind: 'verification_required', status: 403, code }
    }
    if (code === 'account_inactive') return { kind: 'inactive', status: 403, code }
    if (code === 'admin_access_denied') return { kind: 'denied', status: 403, code }
    return { kind: 'forbidden', status: 403, code }
  }
  if (result.status === 400) {
    const fields = fieldsOf(result.data)
    return { kind: fields ? 'validation' : 'invalid', status: 400, code, fields }
  }
  if (result.status >= 500) return { kind: 'server', status: result.status, code }
  return { kind: 'http', status: result.status, code }
}

export async function fetchManagementDashboard({
  period = '7d',
  from = '',
  to = '',
  signal,
} = {}) {
  const query = new URLSearchParams({ period })
  if (period === 'custom') {
    query.set('from', from)
    query.set('to', to)
  }
  const result = await requestJson(
    `${DASHBOARD_ENDPOINT}?${query.toString()}`,
    { signal },
  )
  if (result.ok) {
    if (validDashboard(result.data)) {
      return { kind: 'ok', status: result.status, dashboard: result.data }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}
