import { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { fetchPublicListingById } from '../api/listings.js'
import {
  CART_LISTINGS_KEY,
  CART_STORAGE_KEY,
  CART_V2_KEY,
  MAX_LINE_QUANTITY,
  cartItemKey,
  normalizeCartOptions,
  normalizeOptionText,
  parseCartV2,
  parseListingCart,
  parseStoredCart,
  priceCents,
  serializeCartV2,
  serializeListingCart,
} from './cart.js'

/** @typedef {import('../data/mock-products.js').Product} Product */

const CartContext = createContext(null)

function readStoredCart() {
  try {
    return parseStoredCart(localStorage.getItem(CART_STORAGE_KEY))
  } catch {
    return {}
  }
}

function readStoredListingCartV1() {
  try {
    return parseListingCart(localStorage.getItem(CART_LISTINGS_KEY))
  } catch {
    return []
  }
}

function readStoredCartV2() {
  try {
    return parseCartV2(localStorage.getItem(CART_V2_KEY))
  } catch {
    return []
  }
}

function persistCart(quantities) {
  try {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  } catch { /* The cart still works in memory when storage is unavailable. */ }
}

function persistCartV2(items) {
  try {
    localStorage.setItem(CART_V2_KEY, serializeCartV2(items))
  } catch { /* The cart still works in memory when storage is unavailable. */ }
}

function imageUrl(image) {
  return image
    && typeof image === 'object'
    && typeof image.url === 'string'
    && image.url.length > 0
    ? image.url
    : null
}

function galleryImageUrl(images) {
  if (!Array.isArray(images)) return null
  for (const image of images) {
    const url = imageUrl(image)
    if (url) return url
  }
  return null
}

function unavailableV2Line(item, overrides) {
  return {
    key: item.key,
    listingId: item.listingId,
    kind: item.kind,
    slug: null,
    variantId: item.variantId,
    quantity: item.quantity,
    options: item.options,
    optionLabels: [],
    status: 'unavailable',
    reason: null,
    notice: null,
    name: `Anúncio ${item.listingId}`,
    detail: '',
    unitPrice: null,
    unitTotalCents: null,
    purchaseLimit: null,
    image: null,
    ...overrides,
  }
}

function resolveV2Options(item, listing) {
  const labels = []
  if (item.kind === 'kit') {
    if (item.options.length > 0) {
      return { ok: false, reason: 'option_invalid', labels }
    }
    return { ok: true, labels }
  }
  const listingOptions = Array.isArray(listing.options) ? listing.options : []
  const byId = new Map(listingOptions.map(option => [option.id, option]))
  for (const answer of item.options) {
    if (!byId.has(answer.optionId)) {
      return { ok: false, reason: 'option_invalid', labels }
    }
  }
  const answers = new Map(item.options.map(answer => [answer.optionId, answer]))
  for (const option of listingOptions) {
    const answer = answers.get(option.id)
    if (option.kind === 'single_choice') {
      if (!answer) {
        if (option.required) {
          return { ok: false, reason: 'option_required', labels }
        }
        continue
      }
      if (!Number.isSafeInteger(answer.choiceId)) {
        return { ok: false, reason: 'option_invalid', labels }
      }
      const choice = (option.choices ?? []).find(
        candidate => candidate.id === answer.choiceId,
      )
      if (!choice) {
        return { ok: false, reason: 'option_invalid', labels }
      }
      labels.push(`${option.name}: ${choice.label}`)
    } else if (option.kind === 'free_text') {
      if (!answer) {
        if (option.required) {
          return { ok: false, reason: 'option_required', labels }
        }
        continue
      }
      if (typeof answer.text !== 'string') {
        return { ok: false, reason: 'option_invalid', labels }
      }
      const normalized = normalizeOptionText(answer.text)
      const limit = Number.isInteger(option.max_length) ? option.max_length : 500
      if (
        normalized === null
        || normalized.length === 0
        || normalized !== answer.text
        || normalized.length > limit
      ) {
        return { ok: false, reason: 'option_invalid', labels }
      }
      labels.push(`${option.name}: ${normalized}`)
    } else {
      return { ok: false, reason: 'option_invalid', labels }
    }
  }
  return { ok: true, labels }
}

function resolveV2Line(item, entry) {
  if (entry.phase === 'not_found') {
    return unavailableV2Line(item, { reason: 'not_found' })
  }
  const listing = entry.listing
  if (!listing || listing.id !== item.listingId || listing.kind !== item.kind) {
    return unavailableV2Line(item, { reason: 'variant_missing' })
  }
  const notice = listing.notice ?? null
  let name = item.kind === 'kit'
    ? (listing.title || `Anúncio ${item.listingId}`)
    : (listing.product?.name || `Anúncio ${item.listingId}`)
  let detail = ''
  let unitPrice = null
  let purchaseLimit = null
  let image = null
  let variant = null
  let soldOut = Boolean(listing.sold_out)

  if (item.kind === 'single') {
    variant = (listing.variants ?? []).find(
      candidate => candidate.id === item.variantId,
    ) ?? null
    detail = variant?.label || ''
    unitPrice = variant?.effective_price ?? null
    purchaseLimit = variant?.purchase_limit ?? null
    image = imageUrl(variant?.image)
      ?? imageUrl(listing.product?.image)
      ?? galleryImageUrl(listing.images)
  } else {
    const kitItems = Array.isArray(listing.items) ? listing.items : []
    detail = kitItems.length
      ? `${kitItems.length} ${kitItems.length === 1 ? 'item' : 'itens'}`
      : ''
    unitPrice = listing.price_from ?? null
    image = imageUrl(listing.image) ?? galleryImageUrl(listing.images)
  }

  const optionsResult = resolveV2Options(item, listing)
  let reason = null
  if (notice !== null) {
    reason = 'notice'
  } else if (
    soldOut
    || (item.kind === 'single' && variant && (!variant.available || variant.sold_out))
  ) {
    reason = 'sold_out'
  } else if (item.kind === 'single' && !variant) {
    reason = 'variant_missing'
  } else if (!optionsResult.ok) {
    reason = optionsResult.reason
  } else if (unitPrice === null) {
    reason = 'price_unavailable'
  } else if (purchaseLimit !== null && item.quantity > purchaseLimit) {
    reason = 'limit_exceeded'
  }

  const unitTotalCents = unitPrice === null
    ? null
    : priceCents(unitPrice) * item.quantity
  return {
    key: item.key,
    listingId: item.listingId,
    kind: item.kind,
    slug: listing.slug,
    variantId: item.variantId,
    quantity: item.quantity,
    options: item.options,
    optionLabels: optionsResult.labels,
    status: reason === null ? 'ok' : 'unavailable',
    reason,
    notice,
    name,
    detail,
    unitPrice,
    unitTotalCents,
    purchaseLimit,
    image,
  }
}

function normalizeNewItem(entry) {
  if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null
  if (entry.kind !== 'single' && entry.kind !== 'kit') return null
  if (!Number.isSafeInteger(entry.listingId) || entry.listingId < 1) return null
  const options = normalizeCartOptions(entry.options ?? [])
  if (options === null) return null
  if (entry.kind === 'kit') {
    if (options.length > 0) return null
    if (entry.variantId !== undefined && entry.variantId !== null) return null
    const item = {
      listingId: entry.listingId,
      kind: 'kit',
      variantId: null,
      options: [],
    }
    const key = cartItemKey(item)
    return key ? { ...item, key } : null
  }
  if (!Number.isSafeInteger(entry.variantId) || entry.variantId < 1) return null
  const item = {
    listingId: entry.listingId,
    kind: 'single',
    variantId: entry.variantId,
    options,
  }
  const key = cartItemKey(item)
  return key ? { ...item, key } : null
}

/**
 * Store mock products (v1), listing references (v1) and canonical real cart
 * items (v2) separately. Legacy keys are preserved untouched and blocked from
 * quotes/purchase until the user explicitly removes or recreates those items.
 */
export function CartProvider({ products, productsLoaded, children }) {
  const [quantities, setQuantities] = useState(readStoredCart)
  const [legacyListingItems, setLegacyListingItems] = useState(readStoredListingCartV1)
  const [items, setItems] = useState(readStoredCartV2)
  const [details, setDetails] = useState({})
  const [retryVersion, setRetryVersion] = useState(0)
  const detailsRef = useRef({})

  const productBySlug = useMemo(
    () => new Map(products.map(product => [product.slug, product])),
    [products],
  )

  useEffect(() => { persistCart(quantities) }, [quantities])
  useEffect(() => { persistCartV2(items) }, [items])

  // Only prune mock quantities after a successful, non-empty load.
  useEffect(() => {
    if (!productsLoaded || productBySlug.size === 0) return
    setQuantities(current => {
      const entries = Object.entries(current).filter(([slug]) => productBySlug.has(slug))
      return entries.length === Object.keys(current).length
        ? current
        : Object.fromEntries(entries)
    })
  }, [productsLoaded, productBySlug])

  const listingIds = useMemo(
    () => [...new Set(items.map(item => item.listingId))],
    [items],
  )
  const listingIdsKey = JSON.stringify(listingIds)

  useEffect(() => {
    const ids = JSON.parse(listingIdsKey)
    const missing = ids.filter(id => !detailsRef.current[id])
    if (missing.length === 0) return undefined

    const controller = new AbortController()
    for (const id of missing) {
      fetchPublicListingById(id, { signal: controller.signal }).then(
        result => {
          if (controller.signal.aborted || result?.kind === 'aborted') return
          if (detailsRef.current[id]) return
          let entry
          if (result?.kind === 'ok') entry = { phase: 'ok', listing: result.listing }
          else if (result?.kind === 'not_found') entry = { phase: 'not_found' }
          else entry = { phase: 'error' }
          detailsRef.current = { ...detailsRef.current, [id]: entry }
          setDetails(detailsRef.current)
        },
        () => {
          if (controller.signal.aborted || detailsRef.current[id]) return
          detailsRef.current = { ...detailsRef.current, [id]: { phase: 'error' } }
          setDetails(detailsRef.current)
        },
      )
    }
    return () => controller.abort()
  }, [listingIdsKey, retryVersion])

  function retryListingItems() {
    const next = Object.fromEntries(
      Object.entries(detailsRef.current).filter(([, entry]) => entry.phase !== 'error'),
    )
    detailsRef.current = next
    setDetails(next)
    setRetryVersion(value => value + 1)
  }

  const mockLegacyItems = useMemo(
    () => Object.entries(quantities).map(([slug, count]) => ({
      key: `mock:${slug}`,
      slug,
      count,
      quantity: count,
      product: productBySlug.get(slug) ?? null,
    })),
    [quantities, productBySlug],
  )

  const legacy = useMemo(() => [
    ...mockLegacyItems.map(item => ({ ...item, source: 'mock' })),
    ...legacyListingItems.map(item => ({ ...item, source: 'listing_v1' })),
  ], [mockLegacyItems, legacyListingItems])

  const blocked = legacy.length > 0

  const listingStatus = useMemo(() => {
    if (items.length === 0) return 'idle'
    let loading = false
    for (const item of items) {
      const entry = details[item.listingId]
      if (!entry) loading = true
      else if (entry.phase === 'error') return 'error'
    }
    return loading ? 'loading' : 'ready'
  }, [items, details])

  const listingLines = useMemo(() => {
    const lines = []
    for (const item of items) {
      const entry = details[item.listingId]
      if (!entry || entry.phase === 'error') continue
      lines.push(resolveV2Line(item, entry))
    }
    return lines
  }, [items, details])

  const subtotalCents = useMemo(
    () => listingLines.reduce(
      (sum, line) => (
        line.status === 'ok' && line.unitTotalCents !== null
          ? sum + line.unitTotalCents
          : sum
      ),
      0,
    ),
    [listingLines],
  )

  const totalUnits = useMemo(
    () => Object.values(quantities).reduce((sum, count) => sum + count, 0)
      + legacyListingItems.reduce((sum, item) => sum + item.quantity, 0)
      + items.reduce((sum, item) => sum + item.quantity, 0),
    [quantities, legacyListingItems, items],
  )

  const value = useMemo(() => ({
    productBySlug,
    quantities,
    purchasable: [],
    legacy,
    legacyMockItems: mockLegacyItems,
    legacyListingItems,
    blocked,
    units: totalUnits,
    subtotalCents,
    items,
    listingItems: items,
    listingLines,
    listingStatus,
    add(product) {
      setQuantities(current => ({
        ...current,
        [product.slug]: (current[product.slug] ?? 0) + 1,
      }))
    },
    change(slug, delta) {
      setQuantities(current => {
        const next = { ...current }
        const count = (next[slug] ?? 0) + delta
        if (count > 0) next[slug] = count
        else delete next[slug]
        return next
      })
    },
    remove(slug) {
      setQuantities(current => {
        if (!(slug in current)) return current
        const next = { ...current }
        delete next[slug]
        return next
      })
    },
    addListing(entry, amount = 1) {
      if (!Number.isSafeInteger(amount) || amount < 1) return
      const normalized = normalizeNewItem(entry)
      if (!normalized) return
      setItems(current => {
        const index = current.findIndex(item => item.key === normalized.key)
        if (index === -1) {
          if (amount > MAX_LINE_QUANTITY) return current
          return [...current, { ...normalized, quantity: amount }]
        }
        const quantity = current[index].quantity + amount
        if (!Number.isSafeInteger(quantity) || quantity > MAX_LINE_QUANTITY) return current
        return current.map((item, itemIndex) => (
          itemIndex === index ? { ...item, quantity } : item
        ))
      })
    },
    changeListing(key, delta) {
      if (typeof key !== 'string' || !Number.isSafeInteger(delta) || delta === 0) return
      setItems(current => {
        const index = current.findIndex(item => item.key === key)
        if (index === -1) return current
        const quantity = current[index].quantity + delta
        if (!Number.isSafeInteger(quantity) || quantity > MAX_LINE_QUANTITY) return current
        if (quantity <= 0) return current.filter((_, itemIndex) => itemIndex !== index)
        return current.map((item, itemIndex) => (
          itemIndex === index ? { ...item, quantity } : item
        ))
      })
    },
    removeListing(key) {
      setItems(current => {
        if (!current.some(item => item.key === key)) return current
        return current.filter(item => item.key !== key)
      })
    },
    clearListingCart() {
      setItems(current => (current.length === 0 ? current : []))
    },
    removeLegacyMock(slug) {
      setQuantities(current => {
        if (!(slug in current)) return current
        const next = { ...current }
        delete next[slug]
        return next
      })
    },
    removeLegacyListing(key) {
      setLegacyListingItems(current => {
        if (!current.some(item => item.key === key)) return current
        const next = current.filter(item => item.key !== key)
        try {
          localStorage.setItem(CART_LISTINGS_KEY, serializeListingCart(next))
        } catch { /* The remaining legacy entries stay in memory. */ }
        return next
      })
    },
    retryListingItems,
  }), [
    productBySlug,
    quantities,
    legacy,
    mockLegacyItems,
    legacyListingItems,
    blocked,
    totalUnits,
    subtotalCents,
    items,
    listingLines,
    listingStatus,
  ])

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>
}

export function useCart() {
  const context = useContext(CartContext)
  if (!context) throw new Error('useCart must be used within CartProvider')
  return context
}
