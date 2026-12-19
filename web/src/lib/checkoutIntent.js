export const CHECKOUT_PATH = '/checkout'
export const CHECKOUT_INTENT_KEY = 'amante-da-picanha.checkout-intent.v1'

const INTENT_VALUE = 'checkout'
let memoryIntent = false

function storage() {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function markCheckoutIntent() {
  memoryIntent = true
  try {
    storage()?.setItem(CHECKOUT_INTENT_KEY, INTENT_VALUE)
  } catch {
    // The in-memory marker still covers the current SPA navigation.
  }
}

export function hasCheckoutIntent(location) {
  if (location?.state?.checkout === true) return true
  if (memoryIntent) return true
  try {
    return storage()?.getItem(CHECKOUT_INTENT_KEY) === INTENT_VALUE
  } catch {
    return false
  }
}

export function checkoutDestination(location) {
  return hasCheckoutIntent(location) ? CHECKOUT_PATH : '/account'
}

export function checkoutState(location) {
  return hasCheckoutIntent(location) ? { checkout: true } : undefined
}

export function clearCheckoutIntent() {
  memoryIntent = false
  try {
    storage()?.removeItem(CHECKOUT_INTENT_KEY)
  } catch {
    // Clearing memory is enough when storage is unavailable.
  }
}
