import { afterEach, expect, it, vi } from 'vitest'
import { listProducts, listingToProduct, mocksEnabled } from './products.js'

const listing = {
  id: 1,
  slug: 'faca-heineken',
  featured: true,
  sort_order: 2,
  sold_out: false,
  available: true,
  unavailable_reason: null,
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
    image: {
      url: '/api/listings/faca-heineken/image/?v=7',
      width: 10,
      height: 10,
    },
  },
}

function listingWith(index) {
  return {
    ...listing,
    id: index + 1,
    slug: `${listing.slug}-${index}`,
    product: { ...listing.product, id: index, name: `Faca ${index}` },
  }
}

function page(results, { page = 1, pages = 1, count = results.length } = {}) {
  return { count, page, pages, results }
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

const kitListing = {
  id: 20,
  kind: 'kit',
  slug: 'kit-churrasco',
  featured: false,
  sort_order: 1,
  starts_at: null,
  ends_at: null,
  title: 'Kit Churrasco',
  description: 'Faca e tábua',
  category: { id: 2, name: 'Kits', slug: 'kits', path: 'Kits' },
  image: { url: '/api/listings/kit-churrasco/image/?v=3', width: 10, height: 10 },
  product: null,
  price_from: '199.90',
  base_price_from: null,
  discount_percent: null,
  sold_out: true,
  available: false,
  unavailable_reason: 'out_of_stock',
  items: [
    {
      product: { id: 1, name: 'Faca' },
      variant: { id: 10, label: '9 polegadas', attributes: {} },
      quantity: 2,
    },
  ],
}

it('maps public kit listings without product and keeps items', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(page([kitListing]))))

  const products = await listProducts()

  expect(products).toEqual([listingToProduct(kitListing)])
  expect(products[0]).toMatchObject({
    listing: true,
    kind: 'kit',
    name: 'Kit Churrasco',
    detail: '1 item',
    price: '199.90',
    basePrice: null,
    discountPercent: null,
    category: 'kits',
    image: '/api/listings/kit-churrasco/image/?v=3',
    soldOut: true,
    items: kitListing.items,
  })
})

it('uses the real catalog by default', async () => {
  expect(mocksEnabled()).toBe(false)
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(page([listing]))))
  await expect(listProducts()).resolves.toEqual([listingToProduct(listing)])
  expect(fetch).toHaveBeenCalledWith(
    '/api/listings/?page=1&page_size=20',
    expect.objectContaining({ credentials: 'same-origin' }),
  )
})

it('returns mocks only in explicitly enabled demo mode', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'true')
  expect(mocksEnabled()).toBe(true)
  await expect(listProducts()).resolves.toHaveLength(13)
})

it('treats any other env value as the real catalog', () => {
  for (const value of ['false', '', 'TRUE', '1', 'true ']) {
    vi.stubEnv('VITE_USE_MOCKS', value)
    expect(mocksEnabled()).toBe(false)
  }
})

it('maps public listings onto the catalog shape', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(page([listing]))))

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
    image: '/api/listings/faca-heineken/image/?v=7',
  })
})

it('loads every page instead of silently dropping listings after 20', async () => {
  const first = Array.from({ length: 20 }, (_, index) => listingWith(index + 1))
  const second = [listingWith(21)]
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(jsonResponse(
      page(first, { page: 1, pages: 2, count: 21 }),
    ))
    .mockResolvedValueOnce(jsonResponse(
      page(second, { page: 2, pages: 2, count: 21 }),
    ))
  vi.stubGlobal('fetch', fetchMock)

  const products = await listProducts()

  expect(products).toHaveLength(21)
  expect(products[20].slug).toBe('faca-heineken-21')
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
    '/api/listings/?page=1&page_size=20',
    '/api/listings/?page=2&page_size=20',
  ])
})

it('fails instead of returning a partial catalog when a later page fails', async () => {
  const first = Array.from({ length: 20 }, (_, index) => listingWith(index + 1))
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(jsonResponse(
      page(first, { page: 1, pages: 2, count: 21 }),
    ))
    .mockResolvedValueOnce(jsonResponse({ detail: 'erro' }, 500)))

  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})

it('fails when a later page times out at the network layer', async () => {
  const first = Array.from({ length: 20 }, (_, index) => listingWith(index + 1))
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(jsonResponse(
      page(first, { page: 1, pages: 2, count: 21 }),
    ))
    .mockRejectedValueOnce(new TypeError('Failed to fetch')))

  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})

it('refreshes the catalog with the newest response', async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(jsonResponse(page([listingWith(1)])))
    .mockResolvedValueOnce(jsonResponse(page([listingWith(2)])))
  vi.stubGlobal('fetch', fetchMock)

  const first = await listProducts()
  const second = await listProducts()

  expect(first[0].slug).toBe('faca-heineken-1')
  expect(second[0].slug).toBe('faca-heineken-2')
})

it('throws on a failed response', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({}, 500)))
  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})

it('throws on an invalid payload', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
    jsonResponse(page([{ slug: 'x' }])),
  ))
  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})

it('maps kit normal items sum and kit discount from the public contract', () => {
  const product = listingToProduct({
    ...kitListing,
    price_from: '199.90',
    base_price_from: '280.00',
    discount_percent: '28.61',
  })
  expect(product.basePrice).toBe('280.00')
  expect(product.discountPercent).toBe('28.61')
  expect(product.price).toBe('199.90')
})
