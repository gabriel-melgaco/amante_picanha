const PREFIX = 'amante:admin-recovery'

function storage() {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function stockRecoveryKey(userId, productId, variantId) {
  if (!userId) return null
  return `${PREFIX}:stock:${userId}:${productId}:${variantId}`
}

export function imageRecoveryKey(userId, productId, variantId = null) {
  if (!userId) return null
  return `${PREFIX}:image:${userId}:${productId}:${variantId ?? 'product'}`
}

export function readRecovery(key) {
  if (!key) return null
  const area = storage()
  if (!area) return null
  try {
    const raw = area.getItem(key)
    if (!raw) return null
    const value = JSON.parse(raw)
    return value && typeof value === 'object' ? value : null
  } catch {
    return null
  }
}

function failure(reason) {
  return { ok: false, reason }
}

export function writeRecovery(key, value) {
  if (!key) return failure('missing_key')
  const area = storage()
  if (!area) return failure('unavailable')
  let raw
  try {
    raw = JSON.stringify(value)
  } catch {
    return failure('serialize')
  }
  try {
    area.setItem(key, raw)
    if (area.getItem(key) !== raw) return failure('verify')
    return { ok: true }
  } catch {
    return failure('storage')
  }
}

export function clearRecovery(key) {
  if (!key) return failure('missing_key')
  const area = storage()
  if (!area) return failure('unavailable')
  try {
    area.removeItem(key)
    if (area.getItem(key) !== null) return failure('verify')
    return { ok: true }
  } catch {
    return failure('storage')
  }
}
