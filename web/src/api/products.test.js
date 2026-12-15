import { afterEach, expect, it, vi } from 'vitest'
import { listProducts, listingToProduct } from './products.js'

const listing = {
  slug: 'faca-heineken',
  featured: true,
  sort_order: 2,
  sold_out: false,
  variant_count: 2,
  price_from: '299.90',
  base_price_from: '329.90',
  discount_percent: '9.09',
  starts_at: null,
  ends_at: null,
  product: {
    id: 1,
    name: 'Faca Heineken',
    description: 'Cabo de madeira',
    category: { id: 1, name: 'Facas', slug: 'facas', path: 'Facas' },
  },
}

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

it('returns mocks by default', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'true')
  await expect(listProducts()).resolves.toHaveLength(13)
})

it('maps public listings onto the catalog shape when mocks are off', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    count: 1,
    page: 1,
    pages: 1,
    results: [listing],
  })))

  const products = await listProducts()

  expect(products).toEqual([listingToProduct(listing)])
  expect(products[0]).toMatchObject({
    listing: true,
    featured: true,
    sortOrder: 2,
    price: '299.90',
    basePrice: '329.90',
    discountPercent: '9.09',
    category: 'facas',
    detail: '2 opções',
    image: null,
  })
  expect(fetch).toHaveBeenCalledWith(
    '/api/listings/',
    expect.objectContaining({ credentials: 'same-origin' }),
  )
})

it('throws on a failed response', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({}, 500)))
  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})

it('throws on an invalid payload', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
    jsonResponse({ count: 1, results: [{ slug: 'x' }] }),
  ))
  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})
