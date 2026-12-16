import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  ENDPOINTS,
  createListing,
  deleteListing,
  fetchListing,
  fetchListingOperation,
  fetchListings,
  runListingAction,
  updateListing,
} from './managementListings.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const variant = {
  id: 11,
  variant_id: 3,
  sku: 'HEI-9',
  label: '9 polegadas',
  attributes: { aco: 'carbono' },
  base_price: '329.90',
  is_active: true,
  stock_quantity: 0,
  offer_price: '299.90',
  commercial_limit: 2,
  sort_order: 0,
  effective_price: '299.90',
  discount_percent: '9.09',
  available: false,
}

const listing = {
  id: 1,
  slug: 'faca-heineken',
  state: 'draft',
  featured: false,
  sort_order: 0,
  starts_at: null,
  ends_at: null,
  published_at: null,
  product: {
    id: 1,
    name: 'Faca Heineken',
    description: 'Cabo de madeira',
    is_active: true,
    category: {
      id: 1,
      name: 'Facas',
      path: 'Facas',
      effective_active: true,
      blocked_by: null,
    },
  },
  variant_count: 1,
  sold_out: true,
  price_from: '299.90',
  discount_percent: '9.09',
  version: 0,
  created_at: '2026-12-15T12:00:00+00:00',
  updated_at: '2026-12-15T12:00:00+00:00',
  variants: [variant],
  options: [],
  editable: true,
}

let fetchMock

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  resetAuthApiForTests()
})

function queueCsrf() {
  fetchMock.mockResolvedValueOnce(jsonResponse({ csrfToken: 'tok-1' }))
}

describe('management listings API', () => {
  it('fetches a paginated list', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [listing],
    }))
    const result = await fetchListings({ q: 'faca', state: 'draft', page: 1 })
    expect(result.kind).toBe('ok')
    expect(result.listings[0].slug).toBe('faca-heineken')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/management/listings/?q=faca&state=draft&page=1&page_size=20',
      expect.objectContaining({ method: 'GET' }),
    )
  })

  it('filters listing groups and deletes an ended listing', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 0,
      page: 1,
      page_size: 20,
      pages: 0,
      results: [],
    }))
    const grouped = await fetchListings({ group: 'ended', page: 1 })
    expect(grouped.kind).toBe('ok')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/management/listings/?group=ended&page=1&page_size=20',
      expect.objectContaining({ method: 'GET' }),
    )

    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ deleted: true, id: 1 }))
    const deleted = await deleteListing(1)
    expect(deleted).toEqual({ kind: 'ok', status: 200 })
    const [path, options] = fetchMock.mock.calls[2]
    expect(path).toBe('/api/management/listings/1/')
    expect(options.method).toBe('DELETE')
    expect(options.headers['X-CSRFToken']).toBe('tok-1')
  })

  it('rejects an invalid list payload', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ results: [{ id: 'x' }] }))
    const result = await fetchListings()
    expect(result.kind).toBe('invalid_response')
  })

  it('maps authorization failures', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(
      { code: 'admin_access_denied', detail: 'Acesso negado.' }, 403,
    ))
    const result = await fetchListings()
    expect(result.kind).toBe('denied')
  })

  it('creates a draft with CSRF and per-variant price and limit', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ listing }, 201))
    const payload = {
      product: 1,
      variants: [
        { variant: 3, offer_price: '299.90', commercial_limit: 2, sort_order: 0 },
      ],
      options: [],
      starts_at: null,
      ends_at: null,
      featured: false,
      sort_order: 0,
    }
    const result = await createListing(payload)
    expect(result.kind).toBe('ok')
    expect(result.listing.variants[0].offer_price).toBe('299.90')
    const [path, options] = fetchMock.mock.calls[1]
    expect(path).toBe(ENDPOINTS.listings)
    expect(options.method).toBe('POST')
    expect(JSON.parse(options.body)).toEqual(payload)
    expect(options.headers['X-CSRFToken']).toBe('tok-1')
  })

  it('maps validation fields without losing them', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: { offer_price: ['A oferta deve ser menor que o preço-base.'] },
    }, 400))
    const result = await createListing({ product: 1, variants: [] })
    expect(result.kind).toBe('validation')
    expect(result.fields.offer_price).toEqual([
      'A oferta deve ser menor que o preço-base.',
    ])
  })

  it('fetches and updates one listing', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ listing }))
    const detail = await fetchListing(1)
    expect(detail.kind).toBe('ok')
    expect(detail.listing.id).toBe(1)

    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ listing: { ...listing, featured: true } }))
    const updated = await updateListing(1, { featured: true })
    expect(updated.kind).toBe('ok')
    expect(updated.listing.featured).toBe(true)
    const [path, options] = fetchMock.mock.calls[2]
    expect(path).toBe(ENDPOINTS.listing(1))
    expect(options.method).toBe('PATCH')
  })

  it('reads an exact operation receipt and maps absence', async () => {
    const operation = {
      operation_id: '99999999-9999-4999-8999-999999999999',
      kind: 'action',
      action: 'pause',
      listing_id: 1,
      resulting_version: 2,
    }
    fetchMock.mockResolvedValueOnce(jsonResponse({ operation }))
    const found = await fetchListingOperation(operation.operation_id)
    expect(found).toEqual({ kind: 'ok', status: 200, operation })
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/management/listings/operations/${operation.operation_id}/`,
      expect.objectContaining({ method: 'GET' }),
    )

    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'operation_not_found',
      detail: 'Operação não encontrada.',
    }, 404))
    const missing = await fetchListingOperation(operation.operation_id)
    expect(missing.kind).toBe('not_found')

    fetchMock.mockResolvedValueOnce(jsonResponse({
      operation: { ...operation, kind: 'weird' },
    }))
    const invalid = await fetchListingOperation(operation.operation_id)
    expect(invalid.kind).toBe('invalid_response')
  })

  it('runs lifecycle actions and maps conflicts', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ listing: { ...listing, state: 'published' } }))
    const published = await runListingAction(1, 'publish', {
      operationId: '99999999-9999-4999-8999-999999999999',
    })
    expect(published.kind).toBe('ok')
    expect(published.listing.state).toBe('published')
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.action(1, 'publish'))
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      operation_id: '99999999-9999-4999-8999-999999999999',
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'listing_overlap',
      detail: 'Já existe uma campanha deste produto neste período.',
    }, 409))
    const overlap = await runListingAction(1, 'publish')
    expect(overlap.kind).toBe('listing_overlap')

    await expect(runListingAction(1, 'delete')).rejects.toThrow()
  })

  it('reports aborted requests', async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 0,
      headers: new Headers(),
      json: async () => null,
    })
    const controller = new AbortController()
    controller.abort()
    const result = await fetchListing(1, { signal: controller.signal })
    expect(result.kind).toBe('aborted')
  })
})
