export const LISTING_PENDING_PREFIX = 'amante-da-picanha.listing-operation.v1'

export function pendingStorageKey(userId) {
  return `${LISTING_PENDING_PREFIX}:${userId ?? 'anonymous'}`
}

export function loadPending(userId) {
  try {
    const raw = localStorage.getItem(pendingStorageKey(userId))
    if (!raw) return null
    const value = JSON.parse(raw)
    if (
      !value
      || typeof value !== 'object'
      || typeof value.operationId !== 'string'
      || !['create', 'update', 'action'].includes(value.mode)
      || !value.form
      || typeof value.form !== 'object'
    ) {
      return null
    }
    return value
  } catch {
    return null
  }
}

/**
 * Persist and read the record back before any mutation is sent. A failed
 * write/read-back must fail closed so a lost response can still be recovered.
 */
export function savePending(userId, pending) {
  try {
    const key = pendingStorageKey(userId)
    const raw = JSON.stringify(pending)
    localStorage.setItem(key, raw)
    const stored = localStorage.getItem(key)
    if (stored !== raw) return false
    const parsed = JSON.parse(stored)
    return Boolean(
      parsed
      && parsed.operationId === pending.operationId
      && parsed.mode === pending.mode
      && typeof parsed.form === 'object',
    )
  } catch {
    return false
  }
}

export function clearPending(userId) {
  try {
    localStorage.removeItem(pendingStorageKey(userId))
  } catch { /* Nothing else to clear when storage is unavailable. */ }
}
