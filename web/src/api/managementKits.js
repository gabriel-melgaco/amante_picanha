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
  kits: '/api/management/listings/kits/',
  kit: id => `/api/management/listings/kits/${id}/`,
  kitImage: id => `/api/management/listings/kits/${id}/image/`,
  kitGallery: id => `/api/management/listings/kits/${id}/images/`,
  kitGalleryImage: (id, assetId) => (
    `/api/management/listings/kits/${id}/images/${assetId}/`
  ),
  action: (id, action) => `/api/management/listings/kits/${id}/${action}/`,
  confirmCreate: operationId => (
    `/api/management/listings/kits/operations/${operationId}/confirm/`
  ),
  confirmUpdate: (id, operationId) => (
    `/api/management/listings/kits/${id}/operations/${operationId}/confirm/`
  ),
  confirmAction: (id, action, operationId) => (
    `/api/management/listings/kits/${id}/actions/${action}/operations/${operationId}/confirm/`
  ),
}

export const KIT_ACTIONS = ['publish', 'pause', 'resume', 'republish', 'end']
export const KIT_STATES = ['draft', 'scheduled', 'published', 'paused', 'ended']

const PRICE_MAX = '9999999999.99'

export function validKitPrice(value) {
  if (value === null) return true
  if (typeof value !== 'string') return false
  if (!/^(?:0|[1-9]\d*)\.\d{2}$/.test(value)) return false
  if (value === '0.00') return false
  if (value.length > PRICE_MAX.length) return false
  return value.length < PRICE_MAX.length || value <= PRICE_MAX
}

function validCategory(category) {
  return Boolean(
    category
    && typeof category === 'object'
    && (category.id === null || Number.isInteger(category.id))
    && typeof category.name === 'string'
    && typeof category.path === 'string'
    && typeof category.effective_active === 'boolean',
  )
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

function validItem(item) {
  return Boolean(
    item
    && typeof item === 'object'
    && Number.isInteger(item.id)
    && Number.isInteger(item.variant_id)
    && typeof item.sku === 'string'
    && typeof item.label === 'string'
    && item.attributes
    && typeof item.attributes === 'object'
    && Number.isInteger(item.product_id)
    && typeof item.product_name === 'string'
    && item.product
    && Number.isInteger(item.product.id)
    && typeof item.product.name === 'string'
    && Number.isInteger(item.quantity)
    && item.quantity >= 1
    && Number.isInteger(item.sort_order)
    && item.sort_order >= 0,
  )
}

export function validKitListing(listing) {
  return Boolean(
    listing
    && typeof listing === 'object'
    && Number.isInteger(listing.id)
    && listing.kind === 'kit'
    && typeof listing.slug === 'string'
    && listing.slug.length > 0
    && KIT_STATES.includes(listing.state)
    && Number.isInteger(listing.version)
    && listing.version >= 0
    && typeof listing.title === 'string'
    && typeof listing.description === 'string'
    && validCategory(listing.category)
    && validKitPrice(listing.price)
    && SHIPPING_FIELD_NAMES.every(field => (
      Object.hasOwn(listing, field)
      && validShippingValue(field, listing[field])
    ))
    && (listing.starts_at === null || typeof listing.starts_at === 'string')
    && (listing.ends_at === null || typeof listing.ends_at === 'string')
    && typeof listing.featured === 'boolean'
    && Number.isInteger(listing.sort_order)
    && listing.sort_order >= 0
    && (listing.published_at === null || typeof listing.published_at === 'string')
    && typeof listing.editable === 'boolean'
    && validImage(listing.image)
    && (
      listing.images === undefined
      || (Array.isArray(listing.images) && listing.images.every(validImage))
    )
    && (listing.product === null || listing.product === undefined)
    && Array.isArray(listing.items)
    && listing.items.every(validItem)
    && typeof listing.created_at === 'string'
    && typeof listing.updated_at === 'string',
  )
}

function validOperation(operation) {
  return Boolean(
    operation
    && typeof operation === 'object'
    && typeof operation.operation_id === 'string'
    && ['create', 'action'].includes(operation.kind)
    && typeof operation.action === 'string'
    && Number.isInteger(operation.listing_id)
    && ['single', 'kit'].includes(operation.listing_kind)
    && (
      operation.resulting_version === null
      || (
        Number.isInteger(operation.resulting_version)
        && operation.resulting_version >= 0
      )
    )
    && (
      operation.intent_signature === null
      || typeof operation.intent_signature === 'string'
    )
    && Number.isInteger(operation.current_version)
    && operation.current_version >= 0,
  )
}

function codeOf(data) {
  return typeof data?.code === 'string' ? data.code : null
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
  const detail = typeof result.data?.detail === 'string'
    ? result.data.detail
    : null
  const fields = fieldsOf(result.data)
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
    const known = [
      'operation_conflict',
      'listing_state_conflict',
      'listing_version_conflict',
      'listing_not_editable',
      'listing_window_ended',
      'listing_kind_conflict',
    ]
    return {
      kind: known.includes(code) ? code : 'conflict',
      status: 409,
      code,
      detail,
      fields,
    }
  }
  if (result.status === 413) {
    return { kind: 'payload_too_large', status: 413, code, detail }
  }
  if (result.status === 415) {
    return { kind: 'unsupported_media_type', status: 415, code, detail }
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
    return { kind: 'uncertain', status: 0, error: result.error ?? result.kind }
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

export async function fetchKits({
  q = '',
  state = '',
  group = '',
  page = 1,
  pageSize = 20,
  signal,
} = {}) {
  const query = new URLSearchParams()
  if (q) query.set('q', q)
  if (state) query.set('state', state)
  if (group) query.set('group', group)
  query.set('page', String(page))
  query.set('page_size', String(pageSize))
  const result = await requestJson(`${ENDPOINTS.kits}?${query}`, { signal })
  if (result.ok) {
    const data = result.data
    if (
      data
      && Array.isArray(data.results)
      && data.results.every(validKitListing)
      && Number.isInteger(data.count)
      && Number.isInteger(data.page)
      && Number.isInteger(data.pages)
    ) {
      return {
        kind: 'ok',
        status: result.status,
        kits: data.results,
        count: data.count,
        page: data.page,
        pages: data.pages,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

export async function fetchKit(id, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.kit(id), { signal })
  if (result.ok) {
    if (validKitListing(result.data?.listing)) {
      return { kind: 'ok', status: result.status, listing: result.data.listing }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  return failure(result)
}

function mutationReply(result, requireListing = true) {
  if (result.kind) return result
  const listing = result.data?.listing
  const operation = result.data?.operation
  if (requireListing && !validKitListing(listing)) {
    return { kind: 'invalid_response', status: result.status }
  }
  if (operation !== undefined && !validOperation(operation)) {
    return { kind: 'invalid_response', status: result.status }
  }
  return {
    kind: 'ok',
    status: result.status,
    listing,
    ...(operation !== undefined ? { operation } : {}),
  }
}

export async function createKit(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.kits, 'POST', payload, { signal })
  return mutationReply(result)
}

export async function updateKit(id, payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.kit(id), 'PATCH', payload, { signal })
  return mutationReply(result)
}

export async function runKitAction(
  id, action, { operationId = null, signal } = {},
) {
  if (!KIT_ACTIONS.includes(action)) {
    throw new Error(`Unknown kit action: ${action}`)
  }
  const result = await mutate(
    ENDPOINTS.action(id, action),
    'POST',
    { operation_id: operationId },
    { signal },
  )
  return mutationReply(result)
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
      && typeof result.data.image?.operation_id === 'string'
      && result.data.image.operation_id === operationId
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

export async function addKitImage(
  id, file, operationId, { signal } = {},
) {
  return uploadGalleryImage(
    ENDPOINTS.kitGallery(id), file, operationId, { signal },
  )
}

export async function setKitImageCover(id, assetId, { signal } = {}) {
  return galleryMutation(
    ENDPOINTS.kitGalleryImage(id, assetId),
    'PATCH',
    { cover: true },
    { signal },
  )
}

export async function removeKitImage(id, assetId, { signal } = {}) {
  return galleryMutation(
    ENDPOINTS.kitGalleryImage(id, assetId),
    'DELETE',
    undefined,
    { signal },
  )
}

export async function uploadKitImage(
  id, file, operationId, { signal } = {},
) {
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
  const result = await requestJson(ENDPOINTS.kitImage(id), {
    method: 'POST',
    body: form,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
  if (result.ok) {
    const image = result.data?.image
    if (
      validImage(image)
      && image.operation_id === operationId
    ) {
      return { kind: 'ok', status: result.status, image }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  const code = codeOf(result.data)
  if (result.status === 409 && code === 'image_operation_replaced') {
    return {
      kind: 'image_replaced',
      status: 409,
      code,
      detail: result.data?.detail ?? null,
      currentImage: result.data?.current_image ?? null,
    }
  }
  return writeFailure(result)
}

function confirmationReply(result) {
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  if (result.error === 'timeout') return { kind: 'timeout', status: 0 }
  if (result.error === 'network') return { kind: 'network', status: 0 }
  if (!result.ok) return failure(result)
  if (
    result.data?.verified !== true
    || !validOperation(result.data?.operation)
  ) {
    return { kind: 'invalid_response', status: result.status }
  }
  return {
    kind: 'ok',
    status: result.status,
    verified: true,
    operation: result.data.operation,
  }
}

async function confirmRequest(path, payload, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    if (csrf.kind === 'network' || csrf.kind === 'timeout') {
      return { kind: 'network', status: 0 }
    }
    return csrf
  }
  const result = await requestJson(path, {
    method: 'POST',
    body: payload,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
  return confirmationReply(result)
}

export async function confirmKitCreate(operationId, payload, { signal } = {}) {
  return confirmRequest(
    ENDPOINTS.confirmCreate(operationId),
    { ...payload, operation_id: operationId },
    { signal },
  )
}

export async function confirmKitUpdate(
  id, operationId, payload, { signal } = {},
) {
  return confirmRequest(
    ENDPOINTS.confirmUpdate(id, operationId),
    { ...payload, operation_id: operationId },
    { signal },
  )
}

export async function confirmKitAction(
  id, action, operationId, { signal } = {},
) {
  return confirmRequest(
    ENDPOINTS.confirmAction(id, action, operationId),
    { operation_id: operationId },
    { signal },
  )
}
