import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  PRECHECKOUT_INTENT_KEY,
  clearPrecheckoutIntent,
  hasPrecheckoutIntent,
  markPrecheckoutIntent,
  precheckoutDestination,
  precheckoutState,
} from './precheckoutIntent.js'

beforeEach(() => {
  vi.restoreAllMocks()
  clearPrecheckoutIntent()
  sessionStorage.clear()
})

describe('precheckout intent', () => {
  it('marks, reads and clears the fixed session marker', () => {
    markPrecheckoutIntent()

    expect(sessionStorage.getItem(PRECHECKOUT_INTENT_KEY)).toBe('precheckout')
    expect(hasPrecheckoutIntent({})).toBe(true)
    expect(precheckoutDestination({})).toBe('/pre-checkout')
    expect(precheckoutState({})).toEqual({ precheckout: true })

    clearPrecheckoutIntent()

    expect(sessionStorage.getItem(PRECHECKOUT_INTENT_KEY)).toBeNull()
    expect(hasPrecheckoutIntent({})).toBe(false)
    expect(precheckoutDestination({})).toBe('/account')
    expect(precheckoutState({})).toBeUndefined()
  })

  it('keeps working in memory when storage throws', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage disabled')
    })
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage disabled')
    })

    markPrecheckoutIntent()

    expect(hasPrecheckoutIntent({})).toBe(true)
    expect(precheckoutDestination({})).toBe('/pre-checkout')
  })

  it('accepts only the exact internal state marker', () => {
    expect(hasPrecheckoutIntent({ state: { precheckout: true } })).toBe(true)
    expect(hasPrecheckoutIntent({ state: { precheckout: 'true' } })).toBe(false)
    expect(hasPrecheckoutIntent({ state: { precheckout: 1 } })).toBe(false)
    expect(hasPrecheckoutIntent({ state: { next: '/pre-checkout' } })).toBe(false)
  })

  it('never derives a destination from query or arbitrary state values', () => {
    const hostile = {
      pathname: '/account/login',
      search: '?next=https%3A%2F%2Fevil.example',
      state: { from: '//evil.example', precheckout: true },
    }

    expect(precheckoutDestination(hostile)).toBe('/pre-checkout')
    expect(precheckoutState(hostile)).toEqual({ precheckout: true })
    expect(precheckoutDestination({
      pathname: '/account/login',
      search: '?next=javascript%3Aalert(1)',
      state: { from: 'javascript:alert(1)' },
    })).toBe('/account')
  })
})
