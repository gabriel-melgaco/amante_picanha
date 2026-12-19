import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  ENDPOINTS,
  addKitImage,
  confirmKitAction,
  confirmKitCreate,
  confirmKitUpdate,
  createKit,
  fetchKits,
  removeKitImage,
  runKitAction,
  setKitImageCover,
  updateKit,
  uploadKitImage,
} from './managementKits.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const kit = {
  id: 5,
  kind: 'kit',
  slug: 'kit-churrasco',
  state: 'draft',
  version: 0,
  title: 'Kit Churrasco',
  description: 'Faca e tábua',
  category: {
    id: 2,
    name: 'Kits',
    path: 'Kits',
    effective_active: true,
    blocked_by: null,
  },
  price: '199.90',
  shipping_weight_kg: null,
  shipping_length_cm: null,
  shipping_width_cm: null,
  shipping_height_cm: null,
  starts_at: null,
  ends_at: null,
  featured: false,
  sort_order: 0,
  published_at: null,
  editable: true,
  operation_id: null,
  product: null,
  image: null,
  items: [
    {
      id: 8,
      variant_id: 10,
      sku: 'FACA-1',
      label: '9 polegadas',
      attributes: {},
      product_id: 1,
      product_name: 'Faca',
      product: { id: 1, name: 'Faca' },
      quantity: 2,
      sort_order: 0,
    },
  ],
  created_at: '2026-12-17T12:00:00+00:00',
  updated_at: '2026-12-17T12:00:00+00:00',
}

const operation = {
  operation_id: '99999999-9999-4999-8999-999999999999',
  kind: 'create',
  action: 'create',
  listing_id: 5,
  listing_kind: 'kit',
  resulting_version: null,
  intent_signature: 'a'.repeat(64),
  current_version: 0,
}

const image = {
  id: 21,
  operation_id: '88888888-8888-4888-8888-888888888888',
  url: '/api/management/listings/kits/5/image/?v=21',
  width: 10,
  height: 10,
  content_type: 'image/png',
  byte_size: 100,
  created_at: '2026-12-17T12:00:00+00:00',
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

describe('kit management API', () => {
  it('lists kits with search and pagination', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [kit],
    }))
    const result = await fetchKits({ q: 'kit', group: 'drafts', page: 2 })
    expect(result.kind).toBe('ok')
    expect(result.kits[0].id).toBe(5)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/management/listings/kits/?q=kit&group=drafts&page=2&page_size=20',
      expect.objectContaining({ method: 'GET' }),
    )
  })

  it('creates and updates a kit with CSRF and returns operation receipt', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      listing: kit,
      operation,
    }, 201))
    const created = await createKit({
      kind: 'kit',
      title: 'Kit Churrasco',
      description: 'Faca e tábua',
      category: 2,
      price: '199.90',
      items: [{ variant: 10, quantity: 2 }],
      operation_id: operation.operation_id,
    })
    expect(created.kind).toBe('ok')
    expect(created.operation.operation_id).toBe(operation.operation_id)
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.kits)
    expect(fetchMock.mock.calls[1][1].method).toBe('POST')
    expect(fetchMock.mock.calls[1][1].headers['X-CSRFToken']).toBe('tok-1')

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      listing: { ...kit, version: 1, title: 'Novo' },
      operation: {
        ...operation,
        kind: 'action',
        action: 'update',
        resulting_version: 1,
        current_version: 1,
      },
    }))
    const updated = await updateKit(5, {
      title: 'Novo',
      expected_version: 0,
      operation_id: operation.operation_id,
    })
    expect(updated.kind).toBe('ok')
    expect(updated.listing.version).toBe(1)
    expect(fetchMock.mock.calls[3][0]).toBe(ENDPOINTS.kit(5))
    expect(fetchMock.mock.calls[3][1].method).toBe('PATCH')
  })

  it('runs actions with operation id and maps validation fields', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      listing: { ...kit, state: 'published', version: 1 },
      operation: {
        ...operation,
        kind: 'action',
        action: 'publish',
        resulting_version: 1,
        current_version: 1,
      },
    }))
    const published = await runKitAction(5, 'publish', {
      operationId: operation.operation_id,
    })
    expect(published.kind).toBe('ok')
    expect(published.listing.state).toBe('published')
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.action(5, 'publish'))
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      operation_id: operation.operation_id,
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: { image: ['Envie uma foto do kit antes de publicar.'] },
    }, 400))
    const invalid = await runKitAction(5, 'publish')
    expect(invalid.kind).toBe('validation')
    expect(invalid.fields.image).toEqual([
      'Envie uma foto do kit antes de publicar.',
    ])
  })

  it('uploads kit image and maps replacement conflicts', async () => {
    const file = new File(['png'], 'kit.png', { type: 'image/png' })
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ image }))
    const uploaded = await uploadKitImage(
      5, file, image.operation_id,
    )
    expect(uploaded.kind).toBe('ok')
    expect(uploaded.image.id).toBe(21)
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.kitImage(5))
    expect(fetchMock.mock.calls[1][1].method).toBe('POST')

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'image_operation_replaced',
      detail: 'Substituída.',
      current_image: { ...image, id: 22 },
    }, 409))
    const replaced = await uploadKitImage(5, file, image.operation_id)
    expect(replaced.kind).toBe('image_replaced')
    expect(replaced.currentImage.id).toBe(22)

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'storage_unavailable',
      detail: 'Indisponível.',
    }, 503))
    const failed = await uploadKitImage(5, file, image.operation_id)
    expect(failed.kind).toBe('uncertain')
  })

  it('confirms original intent instead of trusting only UUID', async () => {
    const payload = {
      kind: 'kit',
      title: 'Kit Churrasco',
      description: 'Faca e tábua',
      category: 2,
      price: '199.90',
      items: [{ variant: 10, quantity: 2 }],
    }
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      operation,
      verified: true,
    }))
    const confirmed = await confirmKitCreate(
      operation.operation_id, payload,
    )
    expect(confirmed.kind).toBe('ok')
    expect(confirmed.verified).toBe(true)
    expect(fetchMock.mock.calls[1][0]).toBe(
      ENDPOINTS.confirmCreate(operation.operation_id),
    )
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      ...payload,
      operation_id: operation.operation_id,
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      operation: {
        ...operation,
        kind: 'action',
        action: 'update',
        resulting_version: 1,
        current_version: 2,
      },
      verified: true,
    }))
    const updated = await confirmKitUpdate(5, operation.operation_id, {
      expected_version: 0,
      featured: true,
    })
    expect(updated.kind).toBe('ok')
    expect(updated.operation.current_version).toBe(2)
    expect(fetchMock.mock.calls[3][0]).toBe(
      ENDPOINTS.confirmUpdate(5, operation.operation_id),
    )

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      operation: {
        ...operation,
        kind: 'action',
        action: 'publish',
        resulting_version: 1,
        current_version: 1,
      },
      verified: true,
    }))
    const action = await confirmKitAction(
      5, 'publish', operation.operation_id,
    )
    expect(action.kind).toBe('ok')
    expect(fetchMock.mock.calls[5][0]).toBe(
      ENDPOINTS.confirmAction(5, 'publish', operation.operation_id),
    )

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      operation,
      verified: false,
    }))
    const unverified = await confirmKitCreate(
      operation.operation_id, payload,
    )
    expect(unverified.kind).toBe('invalid_response')
  })
})

describe('kit gallery API', () => {
  const galleryImage = { ...image, id: 22, url: '/api/management/listings/kits/5/image/?v=22' }
  const gallery = {
    images: [image, galleryImage],
    cover: image,
    image: { ...galleryImage, operation_id: '77777777-7777-4777-8777-777777777777' },
  }

  it('adds a kit gallery image as multipart', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(gallery))
    const file = new File(['png'], 'kit.png', { type: 'image/png' })
    const result = await addKitImage(
      5, file, '77777777-7777-4777-8777-777777777777',
    )
    expect(result.kind).toBe('ok')
    expect(result.images).toHaveLength(2)
    expect(result.cover.id).toBe(21)
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe(ENDPOINTS.kitGallery(5))
    expect(options.method).toBe('POST')
    expect(options.body).toBeInstanceOf(FormData)
  })

  it('sets cover and removes a kit gallery image', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ ...gallery, cover: galleryImage, image: galleryImage }))
    const cover = await setKitImageCover(5, 22)
    expect(cover.kind).toBe('ok')
    expect(cover.cover.id).toBe(22)
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.kitGalleryImage(5, 22))
    expect(fetchMock.mock.calls[1][1].method).toBe('PATCH')

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ images: [image], cover: image, image }))
    const removed = await removeKitImage(5, 22)
    expect(removed.kind).toBe('ok')
    expect(removed.images).toHaveLength(1)
    expect(fetchMock.mock.calls[3][1].method).toBe('DELETE')
  })
})

describe('kit shipping profile contract', () => {
  it('accepts canonical nullable shipping fields and serialized values', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [{
        ...kit,
        shipping_weight_kg: '2.500',
        shipping_length_cm: '40.00',
        shipping_width_cm: '20.00',
        shipping_height_cm: '10.00',
      }],
    }))

    const result = await fetchKits()

    expect(result.kind).toBe('ok')
    expect(result.kits[0].shipping_weight_kg).toBe('2.500')
    expect(result.kits[0].shipping_width_cm).toBe('20.00')
  })

  it('rejects malformed or missing shipping fields', async () => {
    const invalidValues = [
      '2,500',
      '2.5',
      '0.000',
      '-1.000',
      '100000.000',
      2.5,
      true,
      undefined,
    ]
    for (const shipping_weight_kg of invalidValues) {
      fetchMock.mockResolvedValueOnce(jsonResponse({
        count: 1,
        page: 1,
        page_size: 20,
        pages: 1,
        results: [{ ...kit, shipping_weight_kg }],
      }))
      await expect(fetchKits()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })
})
