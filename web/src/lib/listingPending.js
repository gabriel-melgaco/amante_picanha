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

export function savePending(userId, pending) {
  try {
    localStorage.setItem(
      pendingStorageKey(userId),
      JSON.stringify(pending),
    )
  } catch { /* The editor is still locked in memory when storage fails. */ }
}

export function clearPending(userId) {
  try {
    localStorage.removeItem(pendingStorageKey(userId))
  } catch { /* Nothing else to clear when storage is unavailable. */ }
}
