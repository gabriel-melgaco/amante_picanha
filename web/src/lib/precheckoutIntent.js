export const PRECHECKOUT_PATH = '/pre-checkout'
export const PRECHECKOUT_INTENT_KEY = 'amante-da-picanha.precheckout-intent.v1'

const INTENT_VALUE = 'precheckout'
let memoryIntent = false

function storage() {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function markPrecheckoutIntent() {
  memoryIntent = true
  try {
    storage()?.setItem(PRECHECKOUT_INTENT_KEY, INTENT_VALUE)
  } catch {
    // The in-memory marker still covers the current SPA navigation.
  }
}

export function hasPrecheckoutIntent(location) {
  if (location?.state?.precheckout === true) return true
  if (memoryIntent) return true
  try {
    return storage()?.getItem(PRECHECKOUT_INTENT_KEY) === INTENT_VALUE
  } catch {
    return false
  }
}

export function precheckoutDestination(location) {
  return hasPrecheckoutIntent(location) ? PRECHECKOUT_PATH : '/account'
}

export function precheckoutState(location) {
  return hasPrecheckoutIntent(location) ? { precheckout: true } : undefined
}

export function clearPrecheckoutIntent() {
  memoryIntent = false
  try {
    storage()?.removeItem(PRECHECKOUT_INTENT_KEY)
  } catch {
    // Clearing memory is enough when storage is unavailable.
  }
}
