import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  CHECKOUT_INTENT_KEY,
  CHECKOUT_PATH,
  clearCheckoutIntent,
  checkoutDestination,
  checkoutState,
  hasCheckoutIntent,
  markCheckoutIntent,
} from './checkoutIntent.js'

beforeEach(() => {
  vi.restoreAllMocks()
  clearCheckoutIntent()
  sessionStorage.clear()
})

describe('checkout intent', () => {
  it('marks, reads and clears the fixed session marker', () => {
    expect(CHECKOUT_PATH).toBe('/checkout')
    expect(CHECKOUT_INTENT_KEY).toBe('amante-da-picanha.checkout-intent.v1')

    markCheckoutIntent()

    expect(sessionStorage.getItem(CHECKOUT_INTENT_KEY)).toBe('checkout')
    expect(hasCheckoutIntent({})).toBe(true)
    expect(checkoutDestination({})).toBe('/checkout')
    expect(checkoutState({})).toEqual({ checkout: true })

    clearCheckoutIntent()

    expect(sessionStorage.getItem(CHECKOUT_INTENT_KEY)).toBeNull()
    expect(hasCheckoutIntent({})).toBe(false)
    expect(checkoutDestination({})).toBe('/account')
    expect(checkoutState({})).toBeUndefined()
  })

  it('keeps working in memory when storage throws', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage disabled')
    })
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage disabled')
    })

    markCheckoutIntent()

    expect(hasCheckoutIntent({})).toBe(true)
    expect(checkoutDestination({})).toBe('/checkout')
  })

  it('accepts only the exact internal state marker', () => {
    expect(hasCheckoutIntent({ state: { checkout: true } })).toBe(true)
    expect(hasCheckoutIntent({ state: { precheckout: true } })).toBe(false)
    expect(hasCheckoutIntent({ state: { checkout: 'true' } })).toBe(false)
    expect(hasCheckoutIntent({ state: { checkout: 1 } })).toBe(false)
    expect(hasCheckoutIntent({ state: { next: '/checkout' } })).toBe(false)
  })

  it('never derives a destination from query or arbitrary state values', () => {
    const hostile = {
      pathname: '/account/login',
      search: '?next=https%3A%2F%2Fevil.example',
      state: { from: '//evil.example', checkout: true },
    }

    expect(checkoutDestination(hostile)).toBe('/checkout')
    expect(checkoutState(hostile)).toEqual({ checkout: true })
    expect(checkoutDestination({
      pathname: '/account/login',
      search: '?next=javascript%3Aalert(1)',
      state: { from: 'javascript:alert(1)' },
    })).toBe('/account')
  })
})
