import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  AUDIENCE_ENDPOINTS,
  fetchAudienceConfig,
  trackAudienceVisit,
} from './audience.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('audience API', () => {
  it('reads the enabled flag from public config', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ enabled: true }))
    await expect(fetchAudienceConfig()).resolves.toEqual({
      kind: 'ok',
      enabled: true,
    })
    fetch.mockResolvedValueOnce(jsonResponse({ enabled: false }))
    await expect(fetchAudienceConfig()).resolves.toEqual({
      kind: 'ok',
      enabled: false,
    })
    fetch.mockResolvedValueOnce(jsonResponse({ enabled: 'yes' }))
    await expect(fetchAudienceConfig()).resolves.toEqual({ kind: 'error' })
    fetch.mockResolvedValueOnce(jsonResponse({}, 500))
    await expect(fetchAudienceConfig()).resolves.toEqual({ kind: 'error' })
  })

  it('sends a bodyless best-effort visit beacon', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({}, 204))
    trackAudienceVisit()
    expect(fetch).toHaveBeenCalledWith(AUDIENCE_ENDPOINTS.visit, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      keepalive: true,
    })
    const options = fetch.mock.calls[0][1]
    expect(options).not.toHaveProperty('body')
    expect(options).not.toHaveProperty('count')
  })

  it('swallows network errors from the beacon', async () => {
    fetch.mockRejectedValueOnce(new Error('offline'))
    expect(() => trackAudienceVisit()).not.toThrow()
    await Promise.resolve()
  })
})
