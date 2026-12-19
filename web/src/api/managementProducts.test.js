import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  ENDPOINTS,
  addProductImage,
  createProduct,
  createVariant,
  fetchMovements,
  fetchProducts,
  newOperationId,
  recordMovement,
  removeProductImage,
  setProductImageCover,
  updateVariant,
  uploadProductImage,
  uploadVariantImage,
} from './managementProducts.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const category = {
  id: 1,
  name: 'Facas',
  path: 'Facas',
  effective_active: true,
  blocked_by: null,
}

const image = {
  id: 7,
  operation_id: 'operation-1',
  url: '/api/management/products/1/image/?v=7',
  width: 10,
  height: 10,
  content_type: 'image/png',
  byte_size: 100,
  created_at: '2026-12-13T12:00:00+00:00',
}

const variant = {
  id: 3,
  product_id: 1,
  sku: 'HEI-9',
  label: '9 polegadas',
  attributes: { aco: 'carbono' },
  base_price: null,
  shipping_weight_kg: null,
  shipping_length_cm: null,
  shipping_width_cm: null,
  shipping_height_cm: null,
  is_active: true,
  stock_quantity: 5,
  image: null,
  created_at: '2026-12-13T12:00:00+00:00',
  updated_at: '2026-12-13T12:00:00+00:00',
}

const product = {
  id: 1,
  name: 'Faca Heineken',
  description: 'Cabo de madeira',
  category,
  image,
  is_active: true,
  variant_count: 1,
  variants: [variant],
  created_at: '2026-12-13T12:00:00+00:00',
  updated_at: '2026-12-13T12:00:00+00:00',
}

const movement = {
  id: 9,
  variant_id: 3,
  type: 'in',
  quantity: 5,
  delta: 5,
  previous_balance: 0,
  resulting_balance: 5,
  reason: 'Compra',
  operator: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
  operation_id: '11111111-1111-4111-8111-111111111111',
  created_at: '2026-12-13T12:00:00+00:00',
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

describe('managementProducts API', () => {
  it('parses a paginated product list', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [product],
    }))

    const result = await fetchProducts({ q: 'heineken', page: 1 })

    expect(result.kind).toBe('ok')
    expect(result.products).toHaveLength(1)
    expect(result.products[0].variants[0].sku).toBe('HEI-9')
    expect(fetchMock.mock.calls[0][0]).toBe(
      `${ENDPOINTS.products}?q=heineken&page=1&page_size=20`,
    )
  })

  it('sends category, status and ordering filters', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 0,
      page: 1,
      page_size: 20,
      pages: 0,
      results: [],
    }))

    await fetchProducts({ category: 2, isActive: 'false', ordering: '-name' })

    expect(fetchMock.mock.calls[0][0]).toBe(
      `${ENDPOINTS.products}?page=1&page_size=20&category=2&is_active=false&ordering=-name`,
    )
  })

  it('rejects an invalid product payload', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [{ id: 1 }],
    }))

    await expect(fetchProducts()).resolves.toEqual({
      kind: 'invalid_response',
      status: 200,
    })
  })

  it('accepts only canonical nullable variant base prices', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [{
        ...product,
        variants: [{ ...variant, base_price: '189.90' }],
      }],
    }))

    const result = await fetchProducts()

    expect(result.kind).toBe('ok')
    expect(result.products[0].variants[0].base_price).toBe('189.90')

    for (const base_price of [0, '0.00', '189.9', 'NaN', undefined]) {
      fetchMock.mockResolvedValueOnce(jsonResponse({
        count: 1,
        page: 1,
        page_size: 20,
        pages: 1,
        results: [{
          ...product,
          variants: [{ ...variant, base_price }],
        }],
      }))
      await expect(fetchProducts()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })

  it('creates and updates a variant with a canonical base price', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      variant: { ...variant, id: 4, base_price: '189.90' },
    }, 201))
    const created = await createVariant(1, {
      sku: 'HEI-9',
      label: '9 polegadas',
      attributes: {},
      is_active: true,
      base_price: '189.90',
    })
    expect(created.kind).toBe('ok')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      sku: 'HEI-9',
      label: '9 polegadas',
      attributes: {},
      is_active: true,
      base_price: '189.90',
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      variant: { ...variant, id: 3, base_price: null },
    }))
    const cleared = await updateVariant(1, 3, { base_price: null })
    expect(cleared.kind).toBe('ok')
    expect(cleared.variant.base_price).toBeNull()
    expect(fetchMock.mock.calls[3][0]).toBe(ENDPOINTS.variant(1, 3))
    expect(fetchMock.mock.calls[3][1].method).toBe('PATCH')
    expect(JSON.parse(fetchMock.mock.calls[3][1].body)).toEqual({
      base_price: null,
    })
  })

  it('rejects a variant response for another id or product', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      variant: { ...variant, id: 99, base_price: '189.90' },
    }))
    await expect(
      updateVariant(1, 3, { base_price: '189.90' }),
    ).resolves.toEqual({ kind: 'invalid_response', status: 200 })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      variant: { ...variant, product_id: 2, base_price: '189.90' },
    }))
    await expect(
      updateVariant(1, 3, { base_price: '189.90' }),
    ).resolves.toEqual({ kind: 'invalid_response', status: 200 })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      variant: { ...variant, id: 4, product_id: 2, base_price: '189.90' },
    }, 201))
    await expect(
      createVariant(1, {
        sku: 'HEI-9',
        label: '9 polegadas',
        attributes: {},
        is_active: true,
        base_price: '189.90',
      }),
    ).resolves.toEqual({ kind: 'invalid_response', status: 201 })
  })

  it('creates a product with CSRF and parses the detail', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ product }, 201))

    const result = await createProduct({ name: 'Faca', category: 1 })

    expect(result.kind).toBe('ok')
    expect(result.product.id).toBe(1)
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe(ENDPOINTS.products)
    expect(options.method).toBe('POST')
    expect(options.headers['X-CSRFToken']).toBe('tok-1')
  })

  it('maps validation fields', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: { name: ['Este campo é obrigatório.'] },
    }, 400))

    const result = await createProduct({ name: '', category: 1 })

    expect(result.kind).toBe('validation')
    expect(result.fields.name).toEqual(['Este campo é obrigatório.'])
  })

  it('maps insufficient stock and keeps the available balance', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'insufficient_stock',
      detail: 'Saldo insuficiente.',
      available_balance: 2,
    }, 409))

    const result = await recordMovement(1, 3, {
      type: 'out',
      quantity: 4,
      reason: 'Venda',
      operation_id: '11111111-1111-4111-8111-111111111111',
    })

    expect(result.kind).toBe('insufficient_stock')
    expect(result.available).toBe(2)
  })

  it('reports a network failure on a write as uncertain', async () => {
    queueCsrf()
    fetchMock.mockRejectedValueOnce(new TypeError('fetch failed'))

    const result = await createProduct({ name: 'Faca', category: 1 })

    expect(result).toEqual({
      kind: 'uncertain',
      status: 0,
      error: 'network',
    })
  })

  it('confirms a movement only when it echoes the submitted operation', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ movement, replayed: true }))

    const result = await recordMovement(1, 3, {
      type: 'in',
      quantity: 5,
      reason: 'Compra',
      operation_id: movement.operation_id,
    })

    expect(result).toMatchObject({ kind: 'ok', replayed: true })
    expect(result.movement.id).toBe(9)
  })

  it('rejects a 2xx movement for another operation', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      movement: {
        ...movement,
        operation_id: '22222222-2222-4222-8222-222222222222',
      },
    }))

    await expect(recordMovement(1, 3, {
      type: 'in',
      quantity: 5,
      reason: 'Compra',
      operation_id: movement.operation_id,
    })).resolves.toEqual({ kind: 'invalid_response', status: 200 })
  })

  it('rejects a 2xx movement for another variant', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      movement: { ...movement, variant_id: 999 },
    }))

    await expect(recordMovement(1, 3, {
      type: 'in',
      quantity: 5,
      reason: 'Compra',
      operation_id: movement.operation_id,
    })).resolves.toEqual({ kind: 'invalid_response', status: 200 })
  })

  it('rejects a successful image response without an image', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ image: null }))
    const file = new File(['x'], 'x.png', { type: 'image/png' })

    await expect(
      uploadProductImage(1, file, 'operation-1'),
    ).resolves.toEqual({ kind: 'invalid_response', status: 200 })
  })

  it('rejects a 2xx image for another operation', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      image: { ...image, operation_id: 'operation-2' },
    }))
    const file = new File(['x'], 'x.png', { type: 'image/png' })

    await expect(
      uploadVariantImage(1, 3, file, 'operation-1'),
    ).resolves.toEqual({ kind: 'invalid_response', status: 200 })
  })

  it('sends the image and operation id as multipart', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      image: {
        ...image,
        operation_id: '11111111-1111-4111-8111-111111111111',
      },
    }))
    const file = new File(['x'], 'x.png', { type: 'image/png' })

    const result = await uploadProductImage(
      1, file, '11111111-1111-4111-8111-111111111111',
    )

    expect(result.kind).toBe('ok')
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe(ENDPOINTS.productImage(1))
    expect(options.headers['Content-Type']).toBeUndefined()
    expect(options.body).toBeInstanceOf(FormData)
    expect(options.body.get('operation_id')).toBe(
      '11111111-1111-4111-8111-111111111111',
    )
  })

  it('maps a replaced image operation distinctly', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'image_operation_replaced',
      detail: 'A operação foi substituída.',
    }, 409))
    const file = new File(['x'], 'x.png', { type: 'image/png' })

    const result = await uploadProductImage(1, file, 'operation-1')

    expect(result.kind).toBe('image_replaced')
  })

  it('maps a storage failure to a known error', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'storage_unavailable',
      detail: 'Indisponível.',
    }, 503))
    const file = new File(['x'], 'x.png', { type: 'image/png' })

    const result = await uploadProductImage(
      1, file, '11111111-1111-4111-8111-111111111111',
    )

    expect(result.kind).toBe('storage_unavailable')
  })

  it('parses a movement page and generates an operation id', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 10,
      pages: 1,
      results: [movement],
    }))

    const result = await fetchMovements(1, 3)
    expect(result.kind).toBe('ok')
    expect(result.movements[0].delta).toBe(5)

    expect(newOperationId()).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    )
  })
})

describe('product gallery API', () => {
  const galleryImage = { ...image, id: 9, url: '/api/management/products/1/image/?v=9' }
  const gallery = {
    images: [image, galleryImage],
    cover: image,
    image: { ...galleryImage, operation_id: '11111111-1111-4111-8111-111111111111' },
  }

  it('adds a product gallery image as multipart', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse(gallery))
    const file = new File(['x'], 'x.png', { type: 'image/png' })
    const result = await addProductImage(
      1, file, '11111111-1111-4111-8111-111111111111',
    )
    expect(result.kind).toBe('ok')
    expect(result.images).toHaveLength(2)
    expect(result.cover.id).toBe(7)
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe(ENDPOINTS.productGallery(1))
    expect(options.method).toBe('POST')
    expect(options.body).toBeInstanceOf(FormData)
    expect(options.body.get('operation_id')).toBe(
      '11111111-1111-4111-8111-111111111111',
    )
  })

  it('sets cover and removes a product gallery image', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ ...gallery, cover: galleryImage, image: galleryImage }))
    const cover = await setProductImageCover(1, 9)
    expect(cover.kind).toBe('ok')
    expect(cover.cover.id).toBe(9)
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.productGalleryImage(1, 9))
    expect(fetchMock.mock.calls[1][1].method).toBe('PATCH')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ cover: true })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      images: [image], cover: image, image,
    }))
    const removed = await removeProductImage(1, 9)
    expect(removed.kind).toBe('ok')
    expect(removed.images).toHaveLength(1)
    expect(fetchMock.mock.calls[3][0]).toBe(ENDPOINTS.productGalleryImage(1, 9))
    expect(fetchMock.mock.calls[3][1].method).toBe('DELETE')
  })

  it('rejects a gallery response with an invalid image list', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ images: null, cover: null, image: null }))
    const file = new File(['x'], 'x.png', { type: 'image/png' })
    await expect(
      addProductImage(1, file, '11111111-1111-4111-8111-111111111111'),
    ).resolves.toEqual({ kind: 'invalid_response', status: 200 })
  })
})

describe('variant shipping profile contract', () => {
  it('accepts canonical nullable shipping fields and serialized values', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [{
        ...product,
        variants: [{
          ...variant,
          shipping_weight_kg: '1.250',
          shipping_length_cm: '32.50',
          shipping_width_cm: '12.40',
          shipping_height_cm: '5.30',
        }],
      }],
    }))

    const result = await fetchProducts()

    expect(result.kind).toBe('ok')
    expect(result.products[0].variants[0].shipping_weight_kg).toBe('1.250')
    expect(result.products[0].variants[0].shipping_length_cm).toBe('32.50')
  })

  it('rejects malformed or missing shipping fields', async () => {
    const invalidValues = [
      '1,250',
      '1.2',
      '0.000',
      '-1.000',
      '100000.000',
      1.25,
      true,
      undefined,
    ]
    for (const shipping_weight_kg of invalidValues) {
      fetchMock.mockResolvedValueOnce(jsonResponse({
        count: 1,
        page: 1,
        page_size: 20,
        pages: 1,
        results: [{
          ...product,
          variants: [{ ...variant, shipping_weight_kg }],
        }],
      }))
      await expect(fetchProducts()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })
})
