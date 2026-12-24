import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'
import {
  SHIPPING_FIELD_NAMES,
  validShippingValue,
} from '../lib/shippingProfile.js'

export const ENDPOINTS = {
  products: '/api/management/products/',
  product: id => `/api/management/products/${id}/`,
  variants: id => `/api/management/products/${id}/variants/`,
  variant: (productId, variantId) => (
    `/api/management/products/${productId}/variants/${variantId}/`
  ),
  movements: (productId, variantId) => (
    `/api/management/products/${productId}/variants/${variantId}/movements/`
  ),
  productImage: id => `/api/management/products/${id}/image/`,
  productGallery: id => `/api/management/products/${id}/images/`,
  productGalleryImage: (productId, assetId) => (
    `/api/management/products/${productId}/images/${assetId}/`
  ),
  variantImage: (productId, variantId) => (
    `/api/management/products/${productId}/variants/${variantId}/image/`
  ),
}

function codeOf(data) {
  return typeof data?.code === 'string' ? data.code : null
}

function detailOf(data) {
  return typeof data?.detail === 'string' ? data.detail : null
}

function fieldsOf(data) {
  const fields = data?.fields
  if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return null
  const safe = {}
  for (const [name, messages] of Object.entries(fields)) {
    if (!Array.isArray(messages)) continue
    const texts = messages.filter(message => typeof message === 'string')
    if (texts.length > 0) safe[name] = texts
  }
  return Object.keys(safe).length > 0 ? safe : null
}

function failure(result) {
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  if (result.error === 'timeout') return { kind: 'timeout', status: 0 }
  if (result.error === 'network') return { kind: 'network', status: 0 }

  const code = codeOf(result.data)
  const detail = detailOf(result.data)
  const fields = fieldsOf(result.data)
  const available = Number.isInteger(result.data?.available_balance)
    ? result.data.available_balance
    : null

  if (result.status === 401) {
    return { kind: 'anonymous', status: 401, code, detail }
  }
  if (result.status === 403) {
    if (code === 'email_verification_required') {
      return { kind: 'verification_required', status: 403, code, detail }
    }
    if (code === 'account_inactive') {
      return { kind: 'inactive', status: 403, code, detail }
    }
    if (code === 'admin_access_denied') {
      return { kind: 'denied', status: 403, code, detail }
    }
    if (code === 'csrf_failed') {
      clearCsrfToken()
      return { kind: 'csrf', status: 403, code, detail }
    }
    return { kind: 'forbidden', status: 403, code, detail }
  }
  if (result.status === 400) {
    return {
      kind: fields ? 'validation' : 'invalid',
      status: 400,
      code,
      detail,
      fields,
    }
  }
  if (result.status === 404) {
    return { kind: 'not_found', status: 404, code, detail }
  }
  if (result.status === 405) {
    return { kind: 'method', status: 405, code, detail }
  }
  if (result.status === 409) {
    if (code === 'sku_conflict') {
      return { kind: 'sku_conflict', status: 409, code, detail, fields }
    }
    if (code === 'insufficient_stock') {
      return {
        kind: 'insufficient_stock',
        status: 409,
        code,
        detail,
        available,
      }
    }
    if (code === 'operation_conflict') {
      return { kind: 'operation_conflict', status: 409, code, detail }
    }
    if (code === 'image_operation_replaced') {
      return { kind: 'image_replaced', status: 409, code, detail }
    }
    return { kind: 'conflict', status: 409, code, detail, fields }
  }
  if (result.status === 413) {
    return { kind: 'payload_too_large', status: 413, code, detail }
  }
  if (result.status === 415) {
    return { kind: 'unsupported_media_type', status: 415, code, detail }
  }
  if (result.status === 503) {
    return { kind: 'storage_unavailable', status: 503, code, detail }
  }
  if (result.status >= 500) {
    return { kind: 'uncertain', status: result.status, code, detail }
  }
  return { kind: 'http', status: result.status, code, detail }
}

function writeFailure(result) {
  if (result.status === 0) {
    if (result.error === 'aborted') {
      return { kind: 'aborted', status: 0, error: 'aborted' }
    }
    return {
      kind: 'uncertain',
      status: 0,
      error: result.error ?? result.kind,
    }
  }
  if (result.status === 503) {
    return failure(result)
  }
  if (result.status >= 500) {
    return { kind: 'uncertain', status: result.status, code: codeOf(result.data) }
  }
  if (result.ok) return result
  return failure(result)
}

async function mutate(path, method, payload, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (csrf.kind === 'network' || csrf.kind === 'timeout') {
      return { kind: 'network', status: 0 }
    }
    return csrf
  }
  const result = await requestJson(path, {
    method,
    body: payload,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
  return writeFailure(result)
}

function validImage(image) {
  return Boolean(
    image === null
    || (
      image
      && typeof image === 'object'
      && Number.isInteger(image.id)
      && typeof image.operation_id === 'string'
      && typeof image.url === 'string'
      && Number.isInteger(image.width)
      && Number.isInteger(image.height)
      && typeof image.content_type === 'string'
      && Number.isInteger(image.byte_size)
      && typeof image.created_at === 'string'
    ),
  )
}

function validCategory(category) {
  return Boolean(
    category
    && typeof category === 'object'
    && (category.id === null || Number.isInteger(category.id))
    && typeof category.name === 'string'
    && typeof category.path === 'string'
    && typeof category.effective_active === 'boolean'
    && (
      category.blocked_by === null
      || (
        category.blocked_by
        && Number.isInteger(category.blocked_by.id)
        && typeof category.blocked_by.name === 'string'
      )
    ),
  )
}

const BASE_PRICE_MAX = '9999999999.99'

function validBasePrice(value) {
  if (value === null) return true
  if (typeof value !== 'string') return false
  if (!/^(?:0|[1-9]\d*)\.\d{2}$/.test(value)) return false
  if (value === '0.00') return false
  if (value.length > BASE_PRICE_MAX.length) return false
  return value.length < BASE_PRICE_MAX.length || value <= BASE_PRICE_MAX
}

function validVariant(variant) {
  return Boolean(
    variant
    && typeof variant === 'object'
    && Number.isInteger(variant.id)
    && Number.isInteger(variant.product_id)
    && typeof variant.sku === 'string'
    && typeof variant.label === 'string'
    && variant.attributes
    && typeof variant.attributes === 'object'
    && !Array.isArray(variant.attributes)
    && validBasePrice(variant.base_price)
    && SHIPPING_FIELD_NAMES.every(field => (
      Object.hasOwn(variant, field)
      && validShippingValue(field, variant[field])
    ))
    && typeof variant.is_active === 'boolean'
    && Number.isInteger(variant.stock_quantity)
    && variant.stock_quantity >= 0
    && validImage(variant.image)
    && typeof variant.created_at === 'string'
    && typeof variant.updated_at === 'string',
  )
}

function validProduct(product) {
  return Boolean(
    product
    && typeof product === 'object'
    && Number.isInteger(product.id)
    && typeof product.name === 'string'
    && typeof product.description === 'string'
    && validCategory(product.category)
    && validImage(product.image)
    && (
      product.images === undefined
      || (Array.isArray(product.images) && product.images.every(validImage))
    )
    && typeof product.is_active === 'boolean'
    && Number.isInteger(product.variant_count)
    && product.variant_count >= 0
    && typeof product.created_at === 'string'
    && typeof product.updated_at === 'string'
    && (
      product.variants === undefined
      || (
        Array.isArray(product.variants)
        && product.variants.every(validVariant)
      )
    ),
  )
}

function validMovement(movement) {
  if (
    !movement
    || typeof movement !== 'object'
    || !Number.isInteger(movement.id)
    || !Number.isInteger(movement.variant_id)
    || !['in', 'out', 'adjust'].includes(movement.type)
    || !Number.isInteger(movement.quantity)
    || !Number.isInteger(movement.delta)
    || !Number.isInteger(movement.previous_balance)
    || !Number.isInteger(movement.resulting_balance)
    || typeof movement.reason !== 'string'
    || typeof movement.operation_id !== 'string'
    || typeof movement.created_at !== 'string'
  ) {
    return false
  }
  if (movement.origin !== undefined && !['manual', 'order_payment'].includes(movement.origin)) {
    return false
  }
  const manual = Boolean(
    movement.operator
    && Number.isInteger(movement.operator.id)
    && typeof movement.operator.email === 'string',
  )
  const automatic = Boolean(
    movement.operator === null
    && (movement.origin === undefined || movement.origin === 'order_payment')
    && Number.isInteger(movement.reservation_id),
  )
  return manual || automatic
}

function validPage(data, validateItem) {
  return Boolean(
    data
    && typeof data === 'object'
    && !Array.isArray(data)
    && Array.isArray(data.results)
    && data.results.every(validateItem)
    && Number.isInteger(data.count)
    && data.count >= 0
    && Number.isInteger(data.page)
    && data.page >= 1
    && Number.isInteger(data.page_size)
    && Number.isInteger(data.pages)
    && data.pages >= 0,
  )
}

export async function fetchProducts({
  q = '',
  page = 1,
  pageSize = 20,
  category = '',
  isActive = '',
  ordering = '',
  signal,
} = {}) {
  const query = new URLSearchParams()
  if (q) query.set('q', q)
  if (page) query.set('page', String(page))
  if (pageSize) query.set('page_size', String(pageSize))
  if (category) query.set('category', String(category))
  if (isActive !== '') query.set('is_active', String(isActive))
  if (ordering) query.set('ordering', ordering)
  const suffix = query.toString() ? `?${query}` : ''
  const result = await requestJson(`${ENDPOINTS.products}${suffix}`, { signal })
  if (result.ok) {
    if (validPage(result.data, validProduct)) {
      return {
        kind: 'ok',
        status: result.status,
        products: result.data.results,
        count: result.data.count,
        page: result.data.page,
        pageSize: result.data.page_size,
        pages: result.data.pages,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function fetchProduct(id, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.product(id), { signal })
  if (result.ok) {
    if (validProduct(result.data?.product)) {
      return { kind: 'ok', status: result.status, product: result.data.product }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function createProduct(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.products, 'POST', payload, { signal })
  if (result.kind) return result
  if (result.ok) {
    if (validProduct(result.data?.product)) {
      return { kind: 'ok', status: result.status, product: result.data.product }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function updateProduct(id, payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.product(id), 'PATCH', payload, { signal })
  if (result.kind) return result
  if (result.ok) {
    if (validProduct(result.data?.product)) {
      return { kind: 'ok', status: result.status, product: result.data.product }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function createVariant(productId, payload, { signal } = {}) {
  const result = await mutate(
    ENDPOINTS.variants(productId), 'POST', payload, { signal },
  )
  if (result.kind) return result
  if (result.ok) {
    const variant = result.data?.variant
    if (validVariant(variant) && variant.product_id === productId) {
      return { kind: 'ok', status: result.status, variant }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function updateVariant(
  productId, variantId, payload, { signal } = {},
) {
  const result = await mutate(
    ENDPOINTS.variant(productId, variantId), 'PATCH', payload, { signal },
  )
  if (result.kind) return result
  if (result.ok) {
    const variant = result.data?.variant
    if (
      validVariant(variant)
      && variant.id === variantId
      && variant.product_id === productId
    ) {
      return { kind: 'ok', status: result.status, variant }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function fetchMovements(
  productId, variantId, { page = 1, pageSize = 10, signal } = {},
) {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  const result = await requestJson(
    `${ENDPOINTS.movements(productId, variantId)}?${query}`,
    { signal },
  )
  if (result.ok) {
    if (validPage(result.data, validMovement)) {
      return {
        kind: 'ok',
        status: result.status,
        movements: result.data.results,
        count: result.data.count,
        page: result.data.page,
        pages: result.data.pages,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function recordMovement(
  productId, variantId, payload, { signal } = {},
) {
  const result = await mutate(
    ENDPOINTS.movements(productId, variantId), 'POST', payload, { signal },
  )
  if (result.kind) return result
  if (result.ok) {
    const movement = result.data?.movement
    if (
      validMovement(movement)
      && movement.operation_id === payload.operation_id
      && movement.variant_id === variantId
    ) {
      return {
        kind: 'ok',
        status: result.status,
        movement,
        replayed: result.data.replayed === true,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

async function uploadImage(path, file, operationId, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (csrf.kind === 'network' || csrf.kind === 'timeout') {
      return { kind: 'network', status: 0 }
    }
    return csrf
  }
  const form = new FormData()
  form.append('image', file)
  form.append('operation_id', operationId)
  const result = await requestJson(path, {
    method: 'POST',
    body: form,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
  const mapped = writeFailure(result)
  if (mapped.kind) return mapped
  if (result.ok) {
    const image = result.data?.image
    if (image && validImage(image) && image.operation_id === operationId) {
      return { kind: 'ok', status: result.status, image }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

function validGalleryResponse(data) {
  return Boolean(
    data
    && Array.isArray(data.images)
    && data.images.every(validImage)
    && validImage(data.cover ?? null)
    && validImage(data.image ?? null)
  )
}

async function uploadGalleryImage(path, file, operationId, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (csrf.kind === 'network' || csrf.kind === 'timeout') {
      return { kind: 'network', status: 0 }
    }
    return csrf
  }
  const form = new FormData()
  form.append('image', file)
  form.append('operation_id', operationId)
  const result = await requestJson(path, {
    method: 'POST',
    body: form,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
  const mapped = writeFailure(result)
  if (mapped.kind) return mapped
  if (result.ok) {
    if (
      validGalleryResponse(result.data)
      && result.data.image?.operation_id === operationId
    ) {
      return {
        kind: 'ok',
        status: result.status,
        image: result.data.image,
        cover: result.data.cover,
        images: result.data.images,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

async function galleryMutation(path, method, payload, { signal } = {}) {
  const result = await mutate(path, method, payload, { signal })
  if (result.kind) return result
  if (result.ok) {
    if (validGalleryResponse(result.data)) {
      return {
        kind: 'ok',
        status: result.status,
        image: result.data.image,
        cover: result.data.cover,
        images: result.data.images,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function addProductImage(
  productId, file, operationId, { signal } = {},
) {
  return uploadGalleryImage(
    ENDPOINTS.productGallery(productId), file, operationId, { signal },
  )
}

export async function setProductImageCover(
  productId, assetId, { signal } = {},
) {
  return galleryMutation(
    ENDPOINTS.productGalleryImage(productId, assetId),
    'PATCH',
    { cover: true },
    { signal },
  )
}

export async function removeProductImage(
  productId, assetId, { signal } = {},
) {
  return galleryMutation(
    ENDPOINTS.productGalleryImage(productId, assetId),
    'DELETE',
    undefined,
    { signal },
  )
}

export async function uploadProductImage(
  productId, file, operationId, { signal } = {},
) {
  return uploadImage(
    ENDPOINTS.productImage(productId), file, operationId, { signal },
  )
}

export async function uploadVariantImage(
  productId, variantId, file, operationId, { signal } = {},
) {
  return uploadImage(
    ENDPOINTS.variantImage(productId, variantId), file, operationId, { signal },
  )
}

export function newOperationId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, char => {
    const value = Math.floor(Math.random() * 16)
    const digit = char === 'x' ? value : (value & 0x3) | 0x8
    return digit.toString(16)
  })
}
