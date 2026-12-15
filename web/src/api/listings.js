export const ENDPOINTS = {
  listings: '/api/listings/',
  listing: slug => `/api/listings/${encodeURIComponent(slug)}/`,
}

function validPrice(value) {
  return value === null || typeof value === 'string'
}

function validProduct(product) {
  return Boolean(
    product
    && typeof product === 'object'
    && Number.isInteger(product.id)
    && typeof product.name === 'string'
    && typeof product.description === 'string'
    && product.category
    && typeof product.category === 'object'
    && (product.category.id === null || Number.isInteger(product.category.id))
    && typeof product.category.name === 'string'
    && typeof product.category.slug === 'string'
    && typeof product.category.path === 'string',
  )
}

export function validPublicSummary(listing) {
  return Boolean(
    listing
    && typeof listing === 'object'
    && typeof listing.slug === 'string'
    && listing.slug.length > 0
    && typeof listing.featured === 'boolean'
    && Number.isInteger(listing.sort_order)
    && listing.sort_order >= 0
    && typeof listing.sold_out === 'boolean'
    && Number.isInteger(listing.variant_count)
    && listing.variant_count >= 0
    && validPrice(listing.price_from)
    && validPrice(listing.base_price_from)
    && validPrice(listing.discount_percent)
    && (listing.starts_at === null || typeof listing.starts_at === 'string')
    && (listing.ends_at === null || typeof listing.ends_at === 'string')
    && validProduct(listing.product),
  )
}

function validVariant(item) {
  return Boolean(
    item
    && typeof item === 'object'
    && Number.isInteger(item.id)
    && typeof item.label === 'string'
    && item.attributes
    && typeof item.attributes === 'object'
    && validPrice(item.base_price)
    && validPrice(item.offer_price)
    && validPrice(item.effective_price)
    && validPrice(item.discount_percent)
    && typeof item.available === 'boolean'
    && typeof item.sold_out === 'boolean'
    && (
      item.purchase_limit === null
      || (Number.isInteger(item.purchase_limit) && item.purchase_limit >= 1)
    ),
  )
}

function validOption(option) {
  return Boolean(
    option
    && typeof option === 'object'
    && typeof option.name === 'string'
    && ['single_choice', 'free_text'].includes(option.kind)
    && typeof option.required === 'boolean'
    && Array.isArray(option.choices)
    && option.choices.every(choice => (
      choice && typeof choice.label === 'string'
    )),
  )
}

export function validPublicDetail(listing) {
  return Boolean(
    validPublicSummary(listing)
    && (listing.notice === null || ['paused', 'ended'].includes(listing.notice))
    && Array.isArray(listing.variants)
    && listing.variants.every(validVariant)
    && Array.isArray(listing.options)
    && listing.options.every(validOption),
  )
}

async function request(path, { signal } = {}) {
  try {
    const response = await fetch(path, {
      signal,
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
    let data = null
    if ((response.headers?.get?.('content-type') ?? '').includes('application/json')) {
      try {
        data = await response.json()
      } catch {
        data = null
      }
    }
    return { response, data }
  } catch (error) {
    if (error?.name === 'AbortError') return { error: 'aborted' }
    return { error: 'network' }
  }
}

export async function fetchPublicListings({ signal } = {}) {
  const result = await request(ENDPOINTS.listings, { signal })
  if (result.error) return { kind: result.error, status: 0 }
  const { response, data } = result
  if (!response.ok) {
    return { kind: response.status >= 500 ? 'unavailable' : 'invalid_response', status: response.status }
  }
  if (!Array.isArray(data?.results) || !data.results.every(validPublicSummary)) {
    return { kind: 'invalid_response', status: response.status }
  }
  return {
    kind: 'ok',
    status: response.status,
    listings: data.results,
    count: data.count,
    page: data.page,
    pages: data.pages,
  }
}

export async function fetchPublicListing(slug, { signal } = {}) {
  const result = await request(ENDPOINTS.listing(slug), { signal })
  if (result.error) return { kind: result.error, status: 0 }
  const { response, data } = result
  if (response.status === 404) return { kind: 'not_found', status: 404 }
  if (!response.ok) {
    return { kind: response.status >= 500 ? 'unavailable' : 'invalid_response', status: response.status }
  }
  if (!validPublicDetail(data?.listing)) {
    return { kind: 'invalid_response', status: response.status }
  }
  return { kind: 'ok', status: response.status, listing: data.listing }
}
