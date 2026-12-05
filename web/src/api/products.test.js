import { afterEach, expect, it, vi } from 'vitest'
import { listProducts } from './products.js'

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals() })

it('returns mocks by default', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'true')
  await expect(listProducts()).resolves.toHaveLength(13)
})

it('unwraps a DRF page when mocks are off', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubEnv('VITE_API_URL', '/api/produtos/')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({ results: [{ slug: 'x' }] }),
  }))
  await expect(listProducts()).resolves.toEqual([{ slug: 'x' }])
  expect(fetch).toHaveBeenCalledWith('/api/produtos/')
})

it('throws on a failed response', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 500 }))
  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})
