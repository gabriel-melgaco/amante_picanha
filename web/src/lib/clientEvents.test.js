import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  CLIENTS_CHANGED_EVENT,
  notifyClientsChanged,
} from './clientEvents.js'

const listeners = []

afterEach(() => {
  for (const listener of listeners.splice(0)) {
    window.removeEventListener(CLIENTS_CHANGED_EVENT, listener)
  }
})

describe('clients change event', () => {
  it('carries only the kind, id and uncertainty flag', () => {
    const details = []
    const listener = event => details.push(event.detail)
    listeners.push(listener)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)

    notifyClientsChanged('profile')
    notifyClientsChanged('address', 12, { uncertain: true })

    expect(details).toEqual([
      { kind: 'profile', id: null, uncertain: false },
      { kind: 'address', id: 12, uncertain: true },
    ])
    for (const detail of details) {
      expect(Object.keys(detail).sort()).toEqual(['id', 'kind', 'uncertain'])
    }
  })

  it('never publishes personal fields in the event', () => {
    const listener = vi.fn()
    listeners.push(listener)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)

    notifyClientsChanged('address', 12, { uncertain: false })

    const detail = listener.mock.calls[0][0].detail
    expect(detail).not.toHaveProperty('profile')
    expect(detail).not.toHaveProperty('document')
    expect(detail).not.toHaveProperty('phone')
    expect(detail).not.toHaveProperty('address')
  })
})
