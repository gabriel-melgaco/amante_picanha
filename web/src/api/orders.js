import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'
import { validPaymentAttemptSummary } from './payments.js'
import { SHIPPING_PROGRESS_LABELS } from '../lib/shippingProgress.js'
import { validShippingQuote } from './shippingQuotes.js'

export const ENDPOINTS = {
  orders: '/api/orders/',
  order: id => `/api/orders/${encodeURIComponent(id)}/`,
  cancel: id => `/api/orders/${encodeURIComponent(id)}/cancel/`,
  managementOrders: '/api/management/orders/',
  managementOrder: id => (
    `/api/management/orders/${encodeURIComponent(id)}/`
  ),
  managementCancel: id => (
    `/api/management/orders/${encodeURIComponent(id)}/cancel/`
  ),
  managementMelhorEnvioCart: id => (
    `/api/management/orders/${encodeURIComponent(id)}/melhor-envio/cart/`
  ),
  managementMelhorEnvioDiscardUncertain: id => (
    `/api/management/orders/${encodeURIComponent(id)}/melhor-envio/discard-uncertain/`
  ),
  managementMelhorEnvioPurchase: id => (
    `/api/management/orders/${encodeURIComponent(id)}/melhor-envio/purchase/`
  ),
  managementMelhorEnvioGenerate: id => (
    `/api/management/orders/${encodeURIComponent(id)}/melhor-envio/generate/`
  ),
  managementMelhorEnvioPrint: id => (
    `/api/management/orders/${encodeURIComponent(id)}/melhor-envio/print/`
  ),
  managementMelhorEnvioSync: id => (
    `/api/management/orders/${encodeURIComponent(id)}/melhor-envio/sync/`
  ),
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const MONEY_PATTERN = /^(?:0|[1-9][0-9]{0,9})\.[0-9]{2}$/
const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/
const CONTROL_PATTERN = /[\u0000-\u001f\u007f]/
const STATUS_LABELS = {
  awaiting_payment: 'Aguardando pagamento',
  paid: 'Pago',
  expired: 'Expirado',
  cancelled: 'Cancelado',
}
const SHIPMENT_STATUS_LABELS = {
  cart_preparing: 'Preparando carrinho',
  cart_failed: 'Falha no carrinho',
  cart_uncertain: 'Carrinho incerto',
  pending: 'Pendente',
  purchase_uncertain: 'Compra incerta',
  released: 'Liberado',
  generate_uncertain: 'Geração incerta',
  generated: 'Etiqueta gerada',
  received: 'Recebido',
  posted: 'Postado',
  delivered: 'Entregue',
  cancelled: 'Cancelado',
  undelivered: 'Não entregue',
  paused: 'Pausado',
  suspended: 'Suspenso',
  expired: 'Expirado',
}
const SUMMARY_KEYS = [
  'order_id',
  'status',
  'status_label',
  'fulfillment_method',
  'subtotal',
  'shipping_amount',
  'total',
  'item_count',
  'created_at',
  'reservation_expires_at',
  'payment',
]
const MANAGEMENT_SUMMARY_KEYS = [...SUMMARY_KEYS, 'shipping_progress']
const SHIPPING_PROGRESS_KEYS = ['stage', 'label', 'alert']
const DETAIL_KEYS = [
  'order_id',
  'status',
  'status_label',
  'fulfillment_method',
  'subtotal',
  'shipping_amount',
  'total',
  'created_at',
  'updated_at',
  'reservation_expires_at',
  'effective_expires_at',
  'payment_review_required',
  'paid_at',
  'expired_at',
  'cancelled_at',
  'payment',
  'buyer',
  'delivery_address',
  'service',
  'items',
  'local_boxes',
  'provider_packages',
  'packages_link',
  'packing_algorithm_version',
  'packing_settings_version',
  'timeline',
]
export const MANAGEMENT_DETAIL_KEYS = [...DETAIL_KEYS, 'melhor_envio']
const MELHOR_ENVIO_KEYS = [
  'version',
  'attempt',
  'invoice_key',
  'price_mismatch',
  'blocked_code',
  'can_add_to_cart',
  'can_purchase',
  'can_generate',
  'can_print',
  'can_sync',
  'can_discard_uncertain',
  'shipments',
]
const SHIPMENT_KEYS = [
  'id',
  'attempt',
  'volume_index',
  'status',
  'status_label',
  'remote_order_id',
  'protocol',
  'cart_price',
  'purchase_price',
  'tracking_code',
  'tracking_url',
  'last_error_code',
  'status_changed_at',
  'created_at',
  'updated_at',
]
const BUYER_KEYS = [
  'person_type',
  'document',
  'full_name',
  'legal_name',
  'trade_name',
  'responsible_name',
  'phone',
]
const ADDRESS_KEYS = [
  'label',
  'postal_code',
  'street',
  'number',
  'no_number',
  'complement',
  'district',
  'city',
  'state',
]
const SERVICE_KEYS = [
  'service_external_id',
  'company_external_id',
  'service_name',
  'company_name',
  'custom_price',
  'original_price',
  'custom_delivery_time',
  'original_delivery_time',
]
const ITEM_KEYS = [
  'id',
  'kind',
  'listing_id',
  'variant_id',
  'name',
  'image',
  'sku',
  'variant_label',
  'quantity',
  'unit_price',
  'total_price',
  'options',
  'physical',
  'components',
]
const COMPONENT_KEYS = [
  'variant_id',
  'product_id',
  'product_name',
  'sku',
  'variant_label',
  'quantity',
]
const BOX_KEYS = [
  'index',
  'box_id',
  'name',
  'inner_length_cm',
  'inner_width_cm',
  'inner_height_cm',
  'tare_weight_kg',
  'max_gross_weight_kg',
  'gross_weight_kg',
  'used_volume_cm3',
  'units',
  'insurance',
]
const PACKAGE_KEYS = [
  'format',
  'dimensions',
  'weight',
  'insurance_value',
  'products',
]
const LINK_KEYS = [
  'local_box_ids',
  'local_box_count',
  'provider_package_count',
  'insured_total',
  'provider_insured_total',
  'relation',
]
const ERROR_KINDS = {
  shipping_quote_item_unavailable: 'item_unavailable',
  shipping_quote_packing_unavailable: 'packing_unavailable',
  shipping_quote_no_options: 'no_options',
  shipping_quote_origin_unavailable: 'origin_unavailable',
  shipping_quote_option_unavailable: 'option_unavailable',
  shipping_quote_expired: 'quote_expired',
  shipping_quote_not_found: 'quote_not_found',
  order_operation_conflict: 'operation_conflict',
  order_operation_in_progress: 'operation_in_progress',
  payment_review_required: 'review_required',
  order_already_paid: 'order_paid',
  order_amount_unavailable: 'amount_unavailable',
  order_not_found: 'not_found',
  melhor_envio_reauthorization_required: 'reauthorization_required',
  melhor_envio_provider_timeout: 'provider_timeout',
  melhor_envio_provider_unavailable: 'provider_unavailable',
  melhor_envio_provider_server_error: 'provider_unavailable',
  melhor_envio_provider_network: 'provider_network',
  melhor_envio_invalid_response: 'provider_invalid_response',
  melhor_envio_rate_limited: 'rate_limited',
  melhor_envio_disabled: 'disabled',
  melhor_envio_not_configured: 'not_configured',
  melhor_envio_not_connected: 'not_connected',
  melhor_envio_already_connected: 'already_connected',
  melhor_envio_oauth_state_invalid: 'oauth_state_invalid',
  melhor_envio_oauth_denied: 'oauth_denied',
  melhor_envio_version_conflict: 'version_conflict',
  melhor_envio_service_not_found: 'service_not_found',
  melhor_envio_service_unavailable: 'service_unavailable',
  melhor_envio_order_not_paid: 'order_not_paid',
  melhor_envio_origin_incomplete: 'origin_incomplete',
  melhor_envio_state_register_required: 'state_register_required',
  melhor_envio_cart_already_exists: 'cart_already_exists',
  melhor_envio_cart_uncertain: 'cart_uncertain',
  melhor_envio_cart_not_found: 'cart_not_found',
  melhor_envio_volume_mapping_unavailable: 'volume_mapping_unavailable',
  melhor_envio_purchase_not_ready: 'purchase_not_ready',
  melhor_envio_purchase_uncertain: 'purchase_uncertain',
  melhor_envio_generate_not_ready: 'generate_not_ready',
  melhor_envio_generate_uncertain: 'generate_uncertain',
  melhor_envio_generate_failed: 'generate_failed',
  melhor_envio_print_not_ready: 'print_not_ready',
  melhor_envio_status_invalid: 'status_invalid',
  profile_required: 'profile_required',
  profile_incomplete: 'profile_incomplete',
  address_incomplete: 'address_incomplete',
  request_conflict: 'conflict',
  authentication_api_disabled: 'disabled',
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

function validName(value, maximum = 255) {
  return (
    typeof value === 'string'
    && value.length > 0
    && value.length <= maximum
    && !CONTROL_PATTERN.test(value)
  )
}

function validText(value, maximum = 500) {
  return (
    typeof value === 'string'
    && value.length <= maximum
    && !CONTROL_PATTERN.test(value)
  )
}

function validStatus(status, label) {
  return (
    Object.hasOwn(STATUS_LABELS, status)
    && STATUS_LABELS[status] === label
  )
}

function validCommonOrder(order, keys) {
  if (!hasExactKeys(order, keys)) return false
  const subtotal = moneyCents(order.subtotal)
  const shipping = moneyCents(order.shipping_amount)
  const total = moneyCents(order.total)
  if (
    typeof order.order_id !== 'string'
    || !UUID_PATTERN.test(order.order_id)
    || !validStatus(order.status, order.status_label)
    || order.fulfillment_method !== 'carrier_delivery'
    || subtotal === null
    || shipping === null
    || total === null
    || total !== subtotal + shipping
    || !validTimestamp(order.created_at)
    || !validTimestamp(order.reservation_expires_at)
  ) {
    return false
  }
  if (keys === SUMMARY_KEYS) {
    return Number.isInteger(order.item_count) && order.item_count >= 0
  }
  return true
}

function validSummaryFields(order, keys) {
  if (!validCommonOrder(order, keys)) return false
  return (
    order.payment === null
    || (
      validPaymentAttemptSummary(order.payment)
      && order.payment.order_id === order.order_id
    )
  )
}

function validShippingProgress(value) {
  return Boolean(
    hasExactKeys(value, SHIPPING_PROGRESS_KEYS)
    && typeof value.stage === 'string'
    && Object.hasOwn(SHIPPING_PROGRESS_LABELS, value.stage)
    && value.label === SHIPPING_PROGRESS_LABELS[value.stage]
    && validText(value.alert, 120),
  )
}

export function validOrderSummary(order) {
  return validSummaryFields(order, SUMMARY_KEYS)
}

export function validManagedOrderSummary(order) {
  return Boolean(
    validSummaryFields(order, MANAGEMENT_SUMMARY_KEYS)
    && validShippingProgress(order.shipping_progress),
  )
}

function validBuyer(buyer) {
  return Boolean(
    hasExactKeys(buyer, BUYER_KEYS)
    && ['PF', 'PJ'].includes(buyer.person_type)
    && validText(buyer.document, 32)
    && validText(buyer.full_name, 255)
    && validText(buyer.legal_name, 255)
    && validText(buyer.trade_name, 255)
    && validText(buyer.responsible_name, 255)
    && validText(buyer.phone, 32),
  )
}

function validAddress(address) {
  return Boolean(
    hasExactKeys(address, ADDRESS_KEYS)
    && ADDRESS_KEYS.every(key => (
      key === 'no_number'
        ? typeof address[key] === 'boolean'
        : validText(address[key], 255)
    )),
  )
}

function validService(service, subtotalCents) {
  if (
    !hasExactKeys(service, SERVICE_KEYS)
    || !Number.isSafeInteger(service.service_external_id)
    || service.service_external_id < 1
    || !Number.isSafeInteger(service.company_external_id)
    || service.company_external_id < 1
    || !validName(service.service_name)
    || !validName(service.company_name)
    || !Number.isInteger(service.custom_delivery_time)
    || service.custom_delivery_time < 0
    || service.custom_delivery_time > 3650
    || !Number.isInteger(service.original_delivery_time)
    || service.original_delivery_time < 0
    || service.original_delivery_time > 3650
  ) {
    return false
  }
  const custom = moneyCents(service.custom_price)
  const original = moneyCents(service.original_price)
  return Boolean(
    custom !== null
    && original !== null
    && subtotalCents !== null
    && custom + subtotalCents >= 0,
  )
}

function validPhysical(physical) {
  if (!physical || typeof physical !== 'object' || Array.isArray(physical)) return false
  return ['weight_kg', 'length_cm', 'width_cm', 'height_cm'].every(
    key => typeof physical[key] === 'string' && !CONTROL_PATTERN.test(physical[key]),
  )
}

function validOptions(options) {
  if (!Array.isArray(options) || options.length > 50) return false
  return options.every(option => (
    option
    && typeof option === 'object'
    && !Array.isArray(option)
    && Number.isSafeInteger(option.option_id)
    && option.option_id >= 1
    && validText(option.name, 80)
    && typeof option.required === 'boolean'
    && (
      (
        option.kind === 'single_choice'
        && Number.isSafeInteger(option.choice_id)
        && option.choice_id >= 1
        && validText(option.choice_label, 80)
      )
      || (
        option.kind === 'free_text'
        && validText(option.text, 500)
      )
    )
  ))
}

function validComponent(component) {
  return Boolean(
    hasExactKeys(component, COMPONENT_KEYS)
    && Number.isSafeInteger(component.variant_id)
    && component.variant_id >= 1
    && Number.isSafeInteger(component.product_id)
    && component.product_id >= 1
    && validName(component.product_name, 120)
    && typeof component.sku === 'string'
    && component.sku.length <= 64
    && typeof component.variant_label === 'string'
    && component.variant_label.length <= 80
    && Number.isSafeInteger(component.quantity)
    && component.quantity >= 1,
  )
}

function validItem(item) {
  if (!hasExactKeys(item, ITEM_KEYS)) return false
  const unit = moneyCents(item.unit_price)
  const total = moneyCents(item.total_price)
  if (
    !Number.isSafeInteger(item.id)
    || item.id < 1
    || !['single', 'kit'].includes(item.kind)
    || !Number.isSafeInteger(item.listing_id)
    || item.listing_id < 1
    || !validName(item.name)
    || !(
      item.image === null
      || (
        hasExactKeys(item.image, ['url', 'width', 'height'])
        && typeof item.image.url === 'string'
        && item.image.url.startsWith('/api/listings/')
        && Number.isSafeInteger(item.image.width)
        && item.image.width > 0
        && Number.isSafeInteger(item.image.height)
        && item.image.height > 0
      )
    )
    || typeof item.sku !== 'string'
    || item.sku.length > 64
    || typeof item.variant_label !== 'string'
    || item.variant_label.length > 80
    || !Number.isSafeInteger(item.quantity)
    || item.quantity < 1
    || unit === null
    || total === null
    || total !== unit * item.quantity
    || !validOptions(item.options)
    || !validPhysical(item.physical)
    || !Array.isArray(item.components)
  ) {
    return false
  }
  if (item.kind === 'single') {
    if (
      !Number.isSafeInteger(item.variant_id)
      || item.variant_id < 1
      || item.components.length > 0
    ) {
      return false
    }
  } else {
    if (
      item.variant_id !== null
      || item.components.length === 0
      || !item.components.every(validComponent)
    ) {
      return false
    }
  }
  return true
}

function validBox(box) {
  return Boolean(
    hasExactKeys(box, BOX_KEYS)
    && Number.isInteger(box.index)
    && Number.isSafeInteger(box.box_id)
    && box.box_id >= 1
    && validName(box.name, 120)
    && [
      'inner_length_cm',
      'inner_width_cm',
      'inner_height_cm',
      'tare_weight_kg',
      'max_gross_weight_kg',
      'gross_weight_kg',
      'used_volume_cm3',
      'insurance',
    ].every(key => typeof box[key] === 'string' && !CONTROL_PATTERN.test(box[key]))
    && Array.isArray(box.units),
  )
}

function validPackage(pkg) {
  if (
    !hasExactKeys(pkg, PACKAGE_KEYS)
    || !validText(pkg.format, 32)
    || !pkg.dimensions
    || typeof pkg.dimensions !== 'object'
    || Array.isArray(pkg.dimensions)
    || !['height', 'width', 'length'].every(key => (
      Number.isSafeInteger(pkg.dimensions[key]) && pkg.dimensions[key] >= 1
    ))
    || typeof pkg.weight !== 'string'
    || typeof pkg.insurance_value !== 'string'
    || !Array.isArray(pkg.products)
  ) {
    return false
  }
  return pkg.products.every(product => (
    product
    && typeof product === 'object'
    && !Array.isArray(product)
    && typeof product.id === 'string'
    && Number.isSafeInteger(product.quantity)
    && product.quantity >= 1
  ))
}

function validPackagesLink(link) {
  return Boolean(
    hasExactKeys(link, LINK_KEYS)
    && Array.isArray(link.local_box_ids)
    && link.local_box_ids.every(id => Number.isSafeInteger(id) && id >= 1)
    && Number.isInteger(link.local_box_count)
    && link.local_box_count >= 0
    && Number.isInteger(link.provider_package_count)
    && link.provider_package_count >= 0
    && typeof link.insured_total === 'string'
    && typeof link.provider_insured_total === 'string'
    && link.relation === 'total_insurance_matches_quoted_volumes',
  )
}

function validTimeline(timeline, status) {
  if (!Array.isArray(timeline) || timeline.length < 1 || timeline.length > 2) return false
  if (
    !timeline.every(event => (
      hasExactKeys(event, ['type', 'at'])
      && ['created', 'expired', 'cancelled', 'paid'].includes(event.type)
      && validTimestamp(event.at)
    ))
    || timeline[0].type !== 'created'
  ) {
    return false
  }
  if (status === 'awaiting_payment') return timeline.length === 1
  const expected = status === 'cancelled'
    ? 'cancelled'
    : status === 'paid'
      ? 'paid'
      : 'expired'
  return timeline.length === 2 && timeline[1].type === expected
}

function validSafeUrl(value, maximum) {
  if (
    typeof value !== 'string'
    || value.length === 0
    || value.length > maximum
    || /\s/.test(value)
    || CONTROL_PATTERN.test(value)
  ) {
    return false
  }
  try {
    const parsed = new URL(value)
    return Boolean(
      ['http:', 'https:'].includes(parsed.protocol)
      && parsed.hostname
      && !parsed.username
      && !parsed.password,
    )
  } catch {
    return false
  }
}

function validPrintUrl(value) {
  if (!validSafeUrl(value, 2000)) return false
  const hostname = new URL(value).hostname
  return hostname === 'melhorenvio.com.br'
    || hostname === 'sandbox.melhorenvio.com.br'
}

function validMelhorEnvioShipment(shipment) {
  if (!hasExactKeys(shipment, SHIPMENT_KEYS)) return false
  return Boolean(
    typeof shipment.id === 'string'
    && UUID_PATTERN.test(shipment.id)
    && Number.isSafeInteger(shipment.attempt)
    && shipment.attempt >= 1
    && Number.isSafeInteger(shipment.volume_index)
    && shipment.volume_index >= 0
    && Object.hasOwn(SHIPMENT_STATUS_LABELS, shipment.status)
    && SHIPMENT_STATUS_LABELS[shipment.status] === shipment.status_label
    && validText(shipment.remote_order_id, 64)
    && validText(shipment.protocol, 64)
    && (
      shipment.cart_price === null
      || moneyCents(shipment.cart_price) !== null
    )
    && (
      shipment.purchase_price === null
      || moneyCents(shipment.purchase_price) !== null
    )
    && validText(shipment.tracking_code, 128)
    && (
      shipment.tracking_url === null
      || validSafeUrl(shipment.tracking_url, 500)
    )
    && validText(shipment.last_error_code, 64)
    && validNullableTimestamp(shipment.status_changed_at)
    && validTimestamp(shipment.created_at)
    && validTimestamp(shipment.updated_at)
  )
}

export function validOrderMelhorEnvio(value) {
  if (
    !hasExactKeys(value, MELHOR_ENVIO_KEYS)
    || !Number.isSafeInteger(value.version)
    || value.version < 0
    || !Number.isSafeInteger(value.attempt)
    || value.attempt < 1
    || typeof value.invoice_key !== 'string'
    || !(value.invoice_key === '' || /^[0-9]{44}$/.test(value.invoice_key))
    || typeof value.price_mismatch !== 'boolean'
    || !validText(value.blocked_code, 64)
    || ![
      'can_add_to_cart',
      'can_purchase',
      'can_generate',
      'can_print',
      'can_sync',
      'can_discard_uncertain',
    ].every(key => typeof value[key] === 'boolean')
    || !Array.isArray(value.shipments)
  ) {
    return false
  }
  const volumes = new Set()
  return value.shipments.every(shipment => {
    if (
      !validMelhorEnvioShipment(shipment)
      || shipment.attempt !== value.attempt
      || volumes.has(shipment.volume_index)
    ) {
      return false
    }
    volumes.add(shipment.volume_index)
    return true
  })
}

function validOrderDetailFields(order) {
  if (
    !validTimestamp(order.updated_at)
    || !validTimestamp(order.effective_expires_at)
    || typeof order.payment_review_required !== 'boolean'
    || !validNullableTimestamp(order.paid_at)
    || !validNullableTimestamp(order.expired_at)
    || !validNullableTimestamp(order.cancelled_at)
    || !(
      order.payment === null
      || (
        validPaymentAttemptSummary(order.payment)
        && order.payment.order_id === order.order_id
      )
    )
  ) {
    return false
  }
  const subtotal = moneyCents(order.subtotal)
  const shipping = moneyCents(order.shipping_amount)
  if (
    !validBuyer(order.buyer)
    || !validAddress(order.delivery_address)
    || !validService(order.service, subtotal)
    || !Array.isArray(order.items)
    || order.items.length === 0
    || !order.items.every(item => validItem(item))
    || !Array.isArray(order.local_boxes)
    || !order.local_boxes.every(validBox)
    || !Array.isArray(order.provider_packages)
    || !order.provider_packages.every(validPackage)
    || !validPackagesLink(order.packages_link)
    || !validName(order.packing_algorithm_version, 32)
    || !Number.isInteger(order.packing_settings_version)
    || order.packing_settings_version < 0
    || !validTimeline(order.timeline, order.status)
  ) {
    return false
  }
  if (
    order.service.custom_price !== order.shipping_amount
    || order.packages_link.insured_total !== order.subtotal
    || order.packages_link.local_box_count !== order.local_boxes.length
    || order.packages_link.provider_package_count !== order.provider_packages.length
    || order.packages_link.local_box_ids.length !== order.local_boxes.length
  ) {
    return false
  }
  return Boolean(subtotal >= 0 && shipping >= 0)
}

export function validOrderDetail(order) {
  return Boolean(
    validCommonOrder(order, DETAIL_KEYS)
    && validOrderDetailFields(order),
  )
}

export function validManagedOrderDetail(order) {
  return Boolean(
    validCommonOrder(order, MANAGEMENT_DETAIL_KEYS)
    && validOrderMelhorEnvio(order.melhor_envio)
    && validOrderDetailFields(order),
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
    if (code === 'account_inactive') {
      return { kind: 'inactive', status, code, detail }
    }
    if (code === 'admin_access_denied') {
      return { kind: 'denied', status, code, detail }
    }
    return { kind: 'forbidden', status, code, detail }
  }
  if (code && Object.hasOwn(ERROR_KINDS, code)) {
    return {
      kind: ERROR_KINDS[code],
      status,
      code,
      detail,
      ...(fields ? { fields } : {}),
      ...(status === 409 && code === 'order_operation_in_progress'
        ? { retryAfter: Number(result.data?.retry_after) || 1 }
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

async function mutate(path, method, body, { signal, timeoutMs } = {}) {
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

function parseDetailResponse(result, validator = validOrderDetail) {
  if (!hasExactKeys(result.data, ['order']) || !validator(result.data.order)) {
    return null
  }
  return result.data.order
}

function parsePagination(result, validateSummary = validOrderSummary) {
  const data = result.data
  if (
    !data
    || !hasExactKeys(data, ['count', 'page', 'page_size', 'pages', 'results'])
    || !Number.isInteger(data.count)
    || data.count < 0
    || !Number.isInteger(data.page)
    || data.page < 1
    || !Number.isInteger(data.page_size)
    || data.page_size < 1
    || !Number.isInteger(data.pages)
    || data.pages < 0
    || !Array.isArray(data.results)
    || !data.results.every(validateSummary)
  ) {
    return null
  }
  return data
}

export async function createOrder(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.orders, 'POST', payload, {
    signal,
    timeoutMs: 60000,
  })
  if (result.ok) {
    if (
      result.data
      && hasExactKeys(result.data, ['order', 'replayed'])
      && typeof result.data.replayed === 'boolean'
      && validOrderDetail(result.data.order)
      && [200, 201].includes(result.status)
    ) {
      return {
        kind: 'ok',
        status: result.status,
        order: result.data.order,
        replayed: result.data.replayed,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  const mapped = writeFailure(result)
  if (mapped.code === 'shipping_quote_changed') {
    if (validShippingQuote(result.data?.quote)) {
      return {
        kind: 'quote_changed',
        status: result.status,
        code: mapped.code,
        detail: mapped.detail,
        quote: result.data.quote,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return mapped
}

export async function fetchOrders({
  page = 1,
  pageSize = 10,
  signal,
} = {}) {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  const result = await requestJson(`${ENDPOINTS.orders}?${query}`, { signal })
  if (!result.ok) return failure(result)
  const data = parsePagination(result)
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

export async function fetchOrder(id, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.order(id), { signal })
  if (!result.ok) return failure(result)
  const order = parseDetailResponse(result)
  if (!order) return { kind: 'invalid_response', status: result.status }
  return { kind: 'ok', status: result.status, order }
}

export async function cancelOrder(id, { signal } = {}) {
  const result = await mutate(ENDPOINTS.cancel(id), 'POST', {}, { signal })
  if (result.ok) {
    const order = parseDetailResponse(result)
    if (!order) return { kind: 'invalid_response', status: result.status }
    return { kind: 'ok', status: result.status, order }
  }
  return writeFailure(result)
}

function managementQuery({
  page,
  pageSize,
  status,
  shipping,
  createdFrom,
  createdTo,
}) {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  if (status) query.set('status', status)
  if (shipping) query.set('shipping', shipping)
  if (createdFrom) query.set('created_from', createdFrom)
  if (createdTo) query.set('created_to', createdTo)
  return query
}

export async function fetchManagedOrders({
  page = 1,
  pageSize = 20,
  status = '',
  shipping = '',
  createdFrom = '',
  createdTo = '',
  signal,
} = {}) {
  const query = managementQuery({
    page,
    pageSize,
    status,
    shipping,
    createdFrom,
    createdTo,
  })
  const result = await requestJson(
    `${ENDPOINTS.managementOrders}?${query}`,
    { signal },
  )
  if (!result.ok) return failure(result)
  const data = parsePagination(result, validManagedOrderSummary)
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

export async function fetchManagedOrder(id, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.managementOrder(id), { signal })
  if (!result.ok) return failure(result)
  const order = parseDetailResponse(result, validManagedOrderDetail)
  if (!order) return { kind: 'invalid_response', status: result.status }
  return { kind: 'ok', status: result.status, order }
}

export async function cancelManagedOrder(id, { signal } = {}) {
  const result = await mutate(
    ENDPOINTS.managementCancel(id),
    'POST',
    {},
    { signal },
  )
  if (result.ok) {
    const order = parseDetailResponse(result, validManagedOrderDetail)
    if (!order) return { kind: 'invalid_response', status: result.status }
    return { kind: 'ok', status: result.status, order }
  }
  return writeFailure(result)
}

async function managementOrderAction(path, body, { signal } = {}) {
  const result = await mutate(path, 'POST', body, { signal })
  if (result.ok) {
    const order = parseDetailResponse(result, validManagedOrderDetail)
    if (!order) return { kind: 'invalid_response', status: result.status }
    return { kind: 'ok', status: result.status, order }
  }
  return writeFailure(result)
}

export function addManagedOrderToMelhorEnvioCart(
  id,
  { invoiceKey = '', signal } = {},
) {
  return managementOrderAction(
    ENDPOINTS.managementMelhorEnvioCart(id),
    { invoice_key: invoiceKey },
    { signal },
  )
}

export function discardManagedOrderMelhorEnvioUncertain(id, { signal } = {}) {
  return managementOrderAction(
    ENDPOINTS.managementMelhorEnvioDiscardUncertain(id),
    { confirm: true },
    { signal },
  )
}

export function purchaseManagedOrderMelhorEnvio(id, { signal } = {}) {
  return managementOrderAction(
    ENDPOINTS.managementMelhorEnvioPurchase(id),
    { confirm: true },
    { signal },
  )
}

export function generateManagedOrderMelhorEnvioLabel(id, { signal } = {}) {
  return managementOrderAction(
    ENDPOINTS.managementMelhorEnvioGenerate(id),
    {},
    { signal },
  )
}

export async function printManagedOrderMelhorEnvioLabel(id, { signal } = {}) {
  const result = await mutate(
    ENDPOINTS.managementMelhorEnvioPrint(id),
    'POST',
    {},
    { signal },
  )
  if (result.ok) {
    if (
      !hasExactKeys(result.data, ['url'])
      || !validPrintUrl(result.data.url)
    ) {
      return { kind: 'invalid_response', status: result.status }
    }
    return { kind: 'ok', status: result.status, url: result.data.url }
  }
  return writeFailure(result)
}

export function syncManagedOrderMelhorEnvio(id, { signal } = {}) {
  return managementOrderAction(
    ENDPOINTS.managementMelhorEnvioSync(id),
    {},
    { signal },
  )
}
