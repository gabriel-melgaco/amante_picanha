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

export function writeRecovery(key, value) {
  if (!key) return
  const area = storage()
  if (!area) return
  try {
    area.setItem(key, JSON.stringify(value))
  } catch {
    // A full or disabled sessionStorage must not break the operation.
  }
}

export function clearRecovery(key) {
  if (!key) return
  const area = storage()
  if (!area) return
  try {
    area.removeItem(key)
  } catch {
    // Ignore storage failures; the in-memory state still guards this view.
  }
}
