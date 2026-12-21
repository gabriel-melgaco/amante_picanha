export const ORDER_INTENT_KEY = 'amante-da-picanha.checkout.order.v1'

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const INTENT_KEYS = [
  'version',
  'userId',
  'quote_id',
  'service_id',
  'operation_id',
]

function storage() {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

function validIntent(value, ownerId) {
  if (
    !value
    || typeof value !== 'object'
    || Array.isArray(value)
    || Object.keys(value).length !== INTENT_KEYS.length
    || !INTENT_KEYS.every(key => Object.hasOwn(value, key))
  ) {
    return false
  }
  return Boolean(
    value.version === 1
    && Number.isSafeInteger(value.userId)
    && value.userId >= 1
    && value.userId === ownerId
    && typeof value.quote_id === 'string'
    && UUID_PATTERN.test(value.quote_id)
    && Number.isSafeInteger(value.service_id)
    && value.service_id >= 1
    && typeof value.operation_id === 'string'
    && UUID_PATTERN.test(value.operation_id),
  )
}

export function readOrderIntent(ownerId) {
  if (!Number.isSafeInteger(ownerId) || ownerId < 1) return null
  let parsed
  try {
    const raw = storage()?.getItem(ORDER_INTENT_KEY)
    if (!raw) return null
    parsed = JSON.parse(raw)
  } catch {
    return null
  }
  return validIntent(parsed, ownerId) ? parsed : null
}

export function saveOrderIntent({
  userId,
  quoteId,
  serviceId,
  operationId,
}) {
  const intent = {
    version: 1,
    userId,
    quote_id: quoteId,
    service_id: serviceId,
    operation_id: operationId,
  }
  if (!validIntent(intent, userId)) return null
  try {
    storage()?.setItem(ORDER_INTENT_KEY, JSON.stringify(intent))
  } catch {
    // The in-memory Checkout state still blocks a second operation id.
  }
  return intent
}

export function clearOrderIntent() {
  try {
    storage()?.removeItem(ORDER_INTENT_KEY)
  } catch {
    // Storage may be unavailable; the UI state still drops the intent.
  }
}

export function newOrderOperationId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  const bytes = new Uint8Array(16)
  if (globalThis.crypto?.getRandomValues) {
    globalThis.crypto.getRandomValues(bytes)
  } else {
    for (let index = 0; index < bytes.length; index += 1) {
      bytes[index] = Math.floor(Math.random() * 256)
    }
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = [...bytes].map(byte => byte.toString(16).padStart(2, '0'))
  return [
    hex.slice(0, 4).join(''),
    hex.slice(4, 6).join(''),
    hex.slice(6, 8).join(''),
    hex.slice(8, 10).join(''),
    hex.slice(10, 16).join(''),
  ].join('-')
}
