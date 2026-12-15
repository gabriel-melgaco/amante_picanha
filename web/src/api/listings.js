export const ENDPOINTS = {
  listings: '/api/listings/',
  listing: slug => `/api/listings/${encodeURIComponent(slug)}/`,
}

function validPrice(value) {
  return value === null || typeof value === 'string'
}

function validImage(image) {
  return (
    image === null
    || (
      image
      && typeof image === 'object'
      && typeof image.url === 'string'
      && Number.isInteger(image.width)
      && Number.isInteger(image.height)
    )
  )
}

function validProduct(product) {
  return Boolean(
    product
    && typeof product === 'object'
    && Number.isInteger(product.id)
    && typeof product.name === 'string'
    && typeof product.description === 'string'
    && validImage(product.image)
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
    && validImage(item.image)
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
    && (
      option.max_length === null
      || (Number.isInteger(option.max_length) && option.max_length >= 1)
    )
    && Array.isArray(option.choices)
    && option.choices.every(choice => (
      choice && typeof choice.label === 'string'
    )),
  )
}

export function validPublicDetail(listing) {
  if (!validPublicSummary(listing)) return false
  if (
    listing.notice !== null
    && !['paused', 'ended', 'unavailable'].includes(listing.notice)
  ) {
    return false
  }
  if (
    !Array.isArray(listing.variants)
    || !listing.variants.every(validVariant)
    || !Array.isArray(listing.options)
    || !listing.options.every(validOption)
  ) {
    return false
  }
  if (['ended', 'unavailable'].includes(listing.notice)) {
    return (
      listing.variants.length === 0
      && listing.options.length === 0
      && listing.price_from === null
      && listing.base_price_from === null
      && listing.discount_percent === null
      && listing.product.description === ''
      && listing.product.image === null
    )
  }
  return true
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

export async function fetchPublicListings({ page = 1, pageSize = 20, signal } = {}) {
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  const result = await request(`${ENDPOINTS.listings}?${query}`, { signal })
  if (result.error) return { kind: result.error, status: 0 }
  const { response, data } = result
  if (!response.ok) {
    return { kind: response.status >= 500 ? 'unavailable' : 'invalid_response', status: response.status }
  }
  if (
    !Array.isArray(data?.results)
    || !data.results.every(validPublicSummary)
    || !Number.isInteger(data.count)
    || !Number.isInteger(data.page)
    || !Number.isInteger(data.pages)
  ) {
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

/**
 * Load every page, with a hard page budget. A failure on any later page is
 * returned as an error: the catalog never silently drops the rest.
 */
export async function fetchAllPublicListings({ signal, maxPages = 50 } = {}) {
  const listings = []
  let current = 1
  let pages = 1
  while (current <= pages) {
    if (current > maxPages) return { kind: 'too_many_pages', status: 0 }
    const result = await fetchPublicListings({
      page: current,
      pageSize: 20,
      signal,
    })
    if (result.kind !== 'ok') return result
    if (result.page !== current) {
      return { kind: 'invalid_response', status: result.status }
    }
    listings.push(...result.listings)
    pages = result.pages
    current += 1
  }
  return { kind: 'ok', listings }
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
