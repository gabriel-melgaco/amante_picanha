export const ENDPOINTS = {
  listings: '/api/listings/',
  listing: slug => `/api/listings/${encodeURIComponent(slug)}/`,
  listingById: id => `/api/listings/by-id/${id}/`,
}

function validPrice(value) {
  return value === null || typeof value === 'string'
}

const UNAVAILABLE_REASONS = new Set([
  null,
  'shipping_profile_missing',
  'out_of_stock',
  'notice',
])

function validUnavailableReason(value) {
  return UNAVAILABLE_REASONS.has(value)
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

function validImageList(images) {
  return images === undefined
    || (Array.isArray(images) && images.every(validImage))
}

function validPublicCategory(category) {
  return Boolean(
    category
    && typeof category === 'object'
    && (category.id === null || Number.isInteger(category.id))
    && typeof category.name === 'string'
    && typeof category.slug === 'string'
    && typeof category.path === 'string',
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
    && validPublicCategory(product.category),
  )
}

function listingKind(listing) {
  if (listing?.kind === undefined || listing?.kind === 'single') return 'single'
  if (listing?.kind === 'kit') return 'kit'
  return null
}

function validKitItem(item) {
  return Boolean(
    item
    && typeof item === 'object'
    && item.product
    && typeof item.product === 'object'
    && Number.isInteger(item.product.id)
    && typeof item.product.name === 'string'
    && item.variant
    && typeof item.variant === 'object'
    && Number.isInteger(item.variant.id)
    && typeof item.variant.label === 'string'
    && item.variant.attributes
    && typeof item.variant.attributes === 'object'
    && !Array.isArray(item.variant.attributes)
    && Number.isInteger(item.quantity)
    && item.quantity >= 1,
  )
}

function validKitSummary(listing) {
  return Boolean(
    typeof listing.title === 'string'
    && listing.title.length > 0
    && typeof listing.description === 'string'
    && validPublicCategory(listing.category)
    && validImage(listing.image)
    && (listing.product === null || listing.product === undefined)
    && validPrice(listing.price_from)
    && validPrice(listing.base_price_from)
    && validPrice(listing.discount_percent)
    && typeof listing.sold_out === 'boolean'
    && typeof listing.available === 'boolean'
    && Object.hasOwn(listing, 'unavailable_reason')
    && validUnavailableReason(listing.unavailable_reason)
    && Array.isArray(listing.items)
    && listing.items.every(validKitItem),
  )
}

export function validPublicSummary(listing) {
  const kind = listingKind(listing)
  const common = Boolean(
    listing
    && typeof listing === 'object'
    && kind
    && Number.isInteger(listing.id)
    && listing.id >= 1
    && typeof listing.slug === 'string'
    && listing.slug.length > 0
    && typeof listing.featured === 'boolean'
    && validImageList(listing.images)
    && Number.isInteger(listing.sort_order)
    && listing.sort_order >= 0
    && typeof listing.sold_out === 'boolean'
    && typeof listing.available === 'boolean'
    && Object.hasOwn(listing, 'unavailable_reason')
    && validUnavailableReason(listing.unavailable_reason)
    && validPrice(listing.price_from)
    && validPrice(listing.base_price_from)
    && validPrice(listing.discount_percent)
    && (listing.starts_at === null || typeof listing.starts_at === 'string')
    && (listing.ends_at === null || typeof listing.ends_at === 'string'),
  )
  if (!common) return false
  if (kind === 'kit') return validKitSummary(listing)
  return Boolean(
    Number.isInteger(listing.variant_count)
    && listing.variant_count >= 0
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
    && Object.hasOwn(item, 'unavailable_reason')
    && validUnavailableReason(item.unavailable_reason)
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
    && Number.isInteger(option.id)
    && option.id >= 1
    && typeof option.name === 'string'
    && ['single_choice', 'free_text'].includes(option.kind)
    && typeof option.required === 'boolean'
    && (
      option.max_length === null
      || (Number.isInteger(option.max_length) && option.max_length >= 1)
    )
    && Array.isArray(option.choices)
    && option.choices.every(choice => (
      choice
      && typeof choice === 'object'
      && Number.isInteger(choice.id)
      && choice.id >= 1
      && typeof choice.label === 'string'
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
  if (listingKind(listing) === 'kit') {
    if (['ended', 'unavailable'].includes(listing.notice)) {
      return (
        listing.description === ''
        && listing.image === null
        && (listing.images === undefined || listing.images.length === 0)
        && listing.price_from === null
        && listing.base_price_from === null
        && listing.discount_percent === null
        && listing.items.length === 0
        && listing.sold_out === true
      )
    }
    return true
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

export async function fetchPublicListingById(listingId, { signal } = {}) {
  if (!Number.isSafeInteger(listingId) || listingId < 1) {
    return { kind: 'not_found', status: 404 }
  }
  const result = await request(ENDPOINTS.listingById(listingId), { signal })
  if (result.error) return { kind: result.error, status: 0 }
  const { response, data } = result
  if (response.status === 404) return { kind: 'not_found', status: 404 }
  if (!response.ok) {
    return {
      kind: response.status >= 500 ? 'unavailable' : 'invalid_response',
      status: response.status,
    }
  }
  if (!validPublicDetail(data?.listing)) {
    return { kind: 'invalid_response', status: response.status }
  }
  return { kind: 'ok', status: response.status, listing: data.listing }
}
