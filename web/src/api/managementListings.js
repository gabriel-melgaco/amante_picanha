import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'

export const ENDPOINTS = {
  listings: '/api/management/listings/',
  listing: id => `/api/management/listings/${id}/`,
  action: (id, action) => `/api/management/listings/${id}/${action}/`,
  operation: operationId => (
    `/api/management/listings/operations/${operationId}/`
  ),
}

export const STATES = ['draft', 'scheduled', 'published', 'paused', 'ended']
export const ACTIONS = ['publish', 'pause', 'resume', 'republish', 'end']

const PRICE_MAX = '9999999999.99'

export function validPrice(value) {
  if (value === null) return true
  if (typeof value !== 'string') return false
  if (!/^(?:0|[1-9]\d*)\.\d{2}$/.test(value)) return false
  if (value === '0.00') return false
  if (value.length > PRICE_MAX.length) return false
  return value.length < PRICE_MAX.length || value <= PRICE_MAX
}

function validProduct(product) {
  return Boolean(
    product
    && typeof product === 'object'
    && Number.isInteger(product.id)
    && typeof product.name === 'string'
    && typeof product.description === 'string'
    && typeof product.is_active === 'boolean'
    && product.category
    && typeof product.category === 'object'
    && (product.category.id === null || Number.isInteger(product.category.id))
    && typeof product.category.name === 'string'
    && typeof product.category.path === 'string'
    && typeof product.category.effective_active === 'boolean',
  )
}

function validVariant(item) {
  return Boolean(
    item
    && typeof item === 'object'
    && Number.isInteger(item.id)
    && Number.isInteger(item.variant_id)
    && typeof item.sku === 'string'
    && typeof item.label === 'string'
    && item.attributes
    && typeof item.attributes === 'object'
    && validPrice(item.base_price)
    && validPrice(item.offer_price)
    && (item.commercial_limit === null || (
      Number.isInteger(item.commercial_limit) && item.commercial_limit >= 1
    ))
    && typeof item.is_active === 'boolean'
    && Number.isInteger(item.stock_quantity)
    && item.stock_quantity >= 0
    && Number.isInteger(item.sort_order)
    && item.sort_order >= 0
    && validPrice(item.effective_price)
    && typeof item.available === 'boolean',
  )
}

function validOption(option) {
  return Boolean(
    option
    && typeof option === 'object'
    && Number.isInteger(option.id)
    && typeof option.name === 'string'
    && ['single_choice', 'free_text'].includes(option.kind)
    && typeof option.required === 'boolean'
    && Number.isInteger(option.sort_order)
    && Array.isArray(option.choices)
    && option.choices.every(choice => (
      choice
      && Number.isInteger(choice.id)
      && typeof choice.label === 'string'
      && Number.isInteger(choice.sort_order)
    )),
  )
}

export function validListing(listing) {
  return Boolean(
    listing
    && typeof listing === 'object'
    && Number.isInteger(listing.id)
    && typeof listing.slug === 'string'
    && listing.slug.length > 0
    && STATES.includes(listing.state)
    && typeof listing.featured === 'boolean'
    && Number.isInteger(listing.sort_order)
    && listing.sort_order >= 0
    && (listing.starts_at === null || typeof listing.starts_at === 'string')
    && (listing.ends_at === null || typeof listing.ends_at === 'string')
    && (listing.published_at === null || typeof listing.published_at === 'string')
    && validProduct(listing.product)
    && Number.isInteger(listing.variant_count)
    && listing.variant_count >= 0
    && typeof listing.sold_out === 'boolean'
    && validPrice(listing.price_from)
    && Number.isInteger(listing.version)
    && listing.version >= 0
    && Array.isArray(listing.variants)
    && listing.variants.every(validVariant)
    && Array.isArray(listing.options)
    && listing.options.every(validOption)
    && typeof listing.editable === 'boolean'
    && typeof listing.created_at === 'string'
    && typeof listing.updated_at === 'string',
  )
}

function validSummary(listing) {
  return Boolean(
    listing
    && typeof listing === 'object'
    && Number.isInteger(listing.id)
    && typeof listing.slug === 'string'
    && STATES.includes(listing.state)
    && typeof listing.featured === 'boolean'
    && Number.isInteger(listing.sort_order)
    && (listing.starts_at === null || typeof listing.starts_at === 'string')
    && (listing.ends_at === null || typeof listing.ends_at === 'string')
    && validProduct(listing.product)
    && Number.isInteger(listing.variant_count)
    && listing.variant_count >= 0
    && typeof listing.sold_out === 'boolean'
    && validPrice(listing.price_from)
    && Number.isInteger(listing.version)
    && listing.version >= 0
    && typeof listing.created_at === 'string'
    && typeof listing.updated_at === 'string',
  )
}

function validPage(data, validateItem) {
  return Boolean(
    data
    && typeof data === 'object'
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
      'listing_overlap',
      'listing_window_ended',
      'listing_state_conflict',
      'listing_not_editable',
      'listing_version_conflict',
      'operation_conflict',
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

export async function fetchListings({
  q = '',
  state = '',
  group = '',
  featured = '',
  operationId = '',
  page = 1,
  pageSize = 20,
  signal,
} = {}) {
  const query = new URLSearchParams()
  if (q) query.set('q', q)
  if (state) query.set('state', state)
  if (group) query.set('group', group)
  if (featured !== '') query.set('featured', String(featured))
  if (operationId) query.set('operation_id', operationId)
  if (page) query.set('page', String(page))
  if (pageSize) query.set('page_size', String(pageSize))
  const suffix = query.toString() ? `?${query}` : ''
  const result = await requestJson(`${ENDPOINTS.listings}${suffix}`, { signal })
  if (result.ok) {
    if (validPage(result.data, validSummary)) {
      return {
        kind: 'ok',
        status: result.status,
        listings: result.data.results,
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

function validOperation(operation) {
  return Boolean(
    operation
    && typeof operation === 'object'
    && typeof operation.operation_id === 'string'
    && ['create', 'action'].includes(operation.kind)
    && typeof operation.action === 'string'
    && Number.isInteger(operation.listing_id)
    && (
      operation.resulting_version === null
      || (
        Number.isInteger(operation.resulting_version)
        && operation.resulting_version >= 0
      )
    ),
  )
}

export async function fetchListingOperation(operationId, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.operation(operationId), { signal })
  if (result.ok) {
    if (validOperation(result.data?.operation)) {
      return {
        kind: 'ok',
        status: result.status,
        operation: result.data.operation,
      }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function fetchListing(id, { signal } = {}) {
  const result = await requestJson(ENDPOINTS.listing(id), { signal })
  if (result.ok) {
    if (validListing(result.data?.listing)) {
      return { kind: 'ok', status: result.status, listing: result.data.listing }
    }
    return { kind: 'invalid_response', status: result.status }
  }
  if (result.error === 'aborted') return { kind: 'aborted', status: 0 }
  return failure(result)
}

export async function createListing(payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.listings, 'POST', payload, { signal })
  if (result.kind) return result
  if (validListing(result.data?.listing)) {
    return { kind: 'ok', status: result.status, listing: result.data.listing }
  }
  return { kind: 'invalid_response', status: result.status }
}

export async function updateListing(id, payload, { signal } = {}) {
  const result = await mutate(ENDPOINTS.listing(id), 'PATCH', payload, { signal })
  if (result.kind) return result
  if (validListing(result.data?.listing)) {
    return { kind: 'ok', status: result.status, listing: result.data.listing }
  }
  return { kind: 'invalid_response', status: result.status }
}

export async function deleteListing(id, { signal } = {}) {
  const result = await mutate(ENDPOINTS.listing(id), 'DELETE', undefined, { signal })
  if (result.kind) return result
  if (
    result.ok
    && result.data?.deleted === true
    && result.data?.id === id
  ) {
    return { kind: 'ok', status: result.status }
  }
  return { kind: 'invalid_response', status: result.status }
}

export async function runListingAction(
  id, action, { signal, operationId = null } = {},
) {
  if (!ACTIONS.includes(action)) {
    throw new Error(`Unknown listing action: ${action}`)
  }
  const result = await mutate(
    ENDPOINTS.action(id, action),
    'POST',
    { operation_id: operationId },
    { signal },
  )
  if (result.kind) return result
  if (validListing(result.data?.listing)) {
    return { kind: 'ok', status: result.status, listing: result.data.listing }
  }
  return { kind: 'invalid_response', status: result.status }
}
