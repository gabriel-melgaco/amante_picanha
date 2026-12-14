import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  clearRecovery,
  imageRecoveryKey,
  readRecovery,
  stockRecoveryKey,
  writeRecovery,
} from './adminRecovery.js'

function fakeStorage(overrides = {}) {
  const data = new Map()
  return {
    getItem: vi.fn(key => (data.has(key) ? data.get(key) : null)),
    setItem: vi.fn((key, value) => { data.set(key, String(value)) }),
    removeItem: vi.fn(key => { data.delete(key) }),
    clear: vi.fn(() => data.clear()),
    ...overrides,
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

describe('adminRecovery', () => {
  it('writes and reads back a scoped receipt', () => {
    const area = fakeStorage()
    vi.stubGlobal('sessionStorage', area)
    const key = stockRecoveryKey(1, 2, 3)

    expect(writeRecovery(key, { operation_id: 'op-1' })).toEqual({ ok: true })
    expect(readRecovery(key)).toEqual({ operation_id: 'op-1' })
    expect(area.setItem).toHaveBeenCalledWith(key, '{"operation_id":"op-1"}')
  })

  it('rejects a missing key without writing', () => {
    const area = fakeStorage()
    vi.stubGlobal('sessionStorage', area)

    expect(writeRecovery(null, { operation_id: 'op-1' })).toMatchObject({
      ok: false,
    })
    expect(area.setItem).not.toHaveBeenCalled()
  })

  it('fails when sessionStorage access is denied', () => {
    const descriptor = Object.getOwnPropertyDescriptor(window, 'sessionStorage')
    Object.defineProperty(window, 'sessionStorage', {
      configurable: true,
      get() {
        throw new Error('denied')
      },
    })

    try {
      expect(writeRecovery('recovery-key', { operation_id: 'op-1' })).toMatchObject({
        ok: false,
      })
    } finally {
      if (descriptor) {
        Object.defineProperty(window, 'sessionStorage', descriptor)
      } else {
        delete window.sessionStorage
      }
    }
  })

  it('fails when setItem throws', () => {
    const area = fakeStorage({
      setItem: vi.fn(() => { throw new Error('quota exceeded') }),
    })
    vi.stubGlobal('sessionStorage', area)

    expect(writeRecovery('recovery-key', { operation_id: 'op-1' })).toMatchObject({
      ok: false,
    })
  })

  it('fails when the read-back does not match', () => {
    const area = fakeStorage({ getItem: vi.fn(() => null) })
    vi.stubGlobal('sessionStorage', area)

    expect(writeRecovery('recovery-key', { operation_id: 'op-1' })).toMatchObject({
      ok: false,
    })
  })

  it('fails when getItem throws during verification', () => {
    const area = fakeStorage({
      getItem: vi.fn(() => { throw new Error('storage unavailable') }),
    })
    vi.stubGlobal('sessionStorage', area)

    expect(writeRecovery('recovery-key', { operation_id: 'op-1' })).toMatchObject({
      ok: false,
    })
  })

  it('clears a receipt only after verifying its removal', () => {
    const area = fakeStorage()
    vi.stubGlobal('sessionStorage', area)
    writeRecovery('recovery-key', { operation_id: 'op-1' })

    expect(clearRecovery('recovery-key')).toEqual({ ok: true })
    expect(readRecovery('recovery-key')).toBeNull()
  })

  it('reports a failed clear when removeItem throws', () => {
    const area = fakeStorage({
      removeItem: vi.fn(() => { throw new Error('denied') }),
    })
    vi.stubGlobal('sessionStorage', area)
    writeRecovery('recovery-key', { operation_id: 'op-1' })

    expect(clearRecovery('recovery-key')).toMatchObject({ ok: false })
  })

  it('reports a failed clear when the receipt is still readable', () => {
    const area = fakeStorage({ removeItem: vi.fn() })
    vi.stubGlobal('sessionStorage', area)
    writeRecovery('recovery-key', { operation_id: 'op-1' })

    expect(clearRecovery('recovery-key')).toMatchObject({ ok: false })
  })

  it('reports a failed clear when getItem throws during verification', () => {
    const area = fakeStorage()
    vi.stubGlobal('sessionStorage', area)
    writeRecovery('recovery-key', { operation_id: 'op-1' })
    area.getItem.mockImplementation(() => { throw new Error('denied') })

    expect(clearRecovery('recovery-key')).toMatchObject({ ok: false })
  })

  it('rejects clearing without a key', () => {
    expect(clearRecovery(null)).toMatchObject({ ok: false })
  })

  it('isolates keys by account, product and variant', () => {
    expect(stockRecoveryKey(1, 2, 3)).not.toBe(stockRecoveryKey(2, 2, 3))
    expect(stockRecoveryKey(1, 2, 3)).not.toBe(stockRecoveryKey(1, 3, 3))
    expect(stockRecoveryKey(1, 2, 3)).not.toBe(stockRecoveryKey(1, 2, 4))
    expect(imageRecoveryKey(1, 2)).not.toBe(imageRecoveryKey(1, 2, 3))
    expect(imageRecoveryKey(1, 2, 3)).toContain(':1:2:3')
    expect(imageRecoveryKey(null, 2, 3)).toBeNull()
  })
})
