export const KIT_PENDING_PREFIX = 'amante-da-picanha.kit-operation.v1'

export function kitPendingMatches(pending, kitId) {
  return Boolean(
    pending
    && (pending.kitId ?? null) === (kitId ?? null),
  )
}

export function kitPendingKey(userId) {
  return `${KIT_PENDING_PREFIX}:${userId ?? 'anonymous'}`
}

export function loadKitPending(userId) {
  try {
    const raw = localStorage.getItem(kitPendingKey(userId))
    if (!raw) return null
    const value = JSON.parse(raw)
    if (
      !value
      || typeof value !== 'object'
      || typeof value.operationId !== 'string'
      || !['create', 'update', 'action'].includes(value.mode)
    ) {
      return null
    }
    return value
  } catch {
    return null
  }
}

export function saveKitPending(userId, pending) {
  try {
    const key = kitPendingKey(userId)
    const raw = JSON.stringify(pending)
    localStorage.setItem(key, raw)
    const stored = localStorage.getItem(key)
    if (stored !== raw) return false
    const parsed = JSON.parse(stored)
    return Boolean(
      parsed
      && parsed.operationId === pending.operationId
      && parsed.mode === pending.mode,
    )
  } catch {
    return false
  }
}

export function clearKitPending(userId) {
  try {
    localStorage.removeItem(kitPendingKey(userId))
  } catch { /* Nothing else to clear when storage is unavailable. */ }
}
