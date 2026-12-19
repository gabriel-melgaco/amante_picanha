import { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { fetchPublicListing } from '../api/listings.js'
import {
  CART_LISTINGS_KEY,
  CART_STORAGE_KEY,
  listingItemKey,
  parseListingCart,
  parseStoredCart,
  priceCents,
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

function readStoredListingCart() {
  try {
    return parseListingCart(localStorage.getItem(CART_LISTINGS_KEY))
  } catch {
    return []
  }
}

function persistCart(quantities) {
  try {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  } catch { /* The cart still works in memory when storage is unavailable. */ }
}

function persistListingCart(items) {
  try {
    localStorage.setItem(CART_LISTINGS_KEY, serializeListingCart(items))
  } catch { /* The cart still works in memory when storage is unavailable. */ }
}

function normalizeListingRef(entry) {
  if (!entry || typeof entry !== 'object') return null
  const { kind, slug, variantId } = entry
  if (kind !== 'single' && kind !== 'kit') return null
  if (typeof slug !== 'string' || slug.length === 0 || slug.length > 160) return null
  if (kind === 'single') {
    if (!Number.isSafeInteger(variantId) || variantId <= 0) return null
    return { kind, slug, variantId, key: listingItemKey({ kind, slug, variantId }) }
  }
  return { kind: 'kit', slug, variantId: null, key: listingItemKey({ kind, slug }) }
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

function unavailableLine(item, overrides) {
  return {
    key: item.key,
    kind: item.kind,
    slug: item.slug,
    variantId: item.variantId,
    quantity: item.quantity,
    status: 'unavailable',
    reason: null,
    notice: null,
    name: item.slug,
    detail: '',
    unitPrice: null,
    unitTotalCents: null,
    purchaseLimit: null,
    image: null,
    ...overrides,
  }
}

function resolveListingLine(item, detail) {
  if (detail.phase === 'not_found') {
    return unavailableLine(item, { reason: 'not_found' })
  }
  const listing = detail.listing
  const notice = listing.notice ?? null
  const detailKind = listing.kind === 'kit' ? 'kit' : 'single'
  const sameKind = detailKind === item.kind

  let name = item.slug
  let lineDetail = ''
  let unitPrice = null
  let purchaseLimit = null
  let image = null
  let variant = null
  let soldOut = Boolean(listing.sold_out)

  if (item.kind === 'single' && sameKind) {
    variant = (listing.variants ?? []).find(entry => entry.id === item.variantId) ?? null
    name = listing.product?.name || item.slug
    lineDetail = variant?.label || ''
    unitPrice = variant?.effective_price ?? null
    purchaseLimit = variant?.purchase_limit ?? null
    image = imageUrl(variant?.image)
      ?? imageUrl(listing.product?.image)
      ?? galleryImageUrl(listing.images)
  } else if (item.kind === 'kit' && sameKind) {
    name = listing.title || item.slug
    const items = Array.isArray(listing.items) ? listing.items : []
    lineDetail = items.length
      ? `${items.length} ${items.length === 1 ? 'item' : 'itens'}`
      : ''
    unitPrice = listing.price_from ?? null
    image = imageUrl(listing.image) ?? galleryImageUrl(listing.images)
  }

  let reason = null
  if (notice !== null) {
    reason = 'notice'
  } else if (
    soldOut
    || (item.kind === 'single' && sameKind && variant && (!variant.available || variant.sold_out))
  ) {
    reason = 'sold_out'
  } else if (!sameKind) {
    reason = 'variant_missing'
  } else if (item.kind === 'single' && !variant) {
    reason = 'variant_missing'
  } else if (unitPrice === null) {
    reason = 'price_unavailable'
  } else if (purchaseLimit !== null && item.quantity > purchaseLimit) {
    reason = 'limit_exceeded'
  }

  const unitTotalCents = unitPrice === null ? null : priceCents(unitPrice) * item.quantity
  return {
    key: item.key,
    kind: item.kind,
    slug: item.slug,
    variantId: item.variantId,
    quantity: item.quantity,
    status: reason === null ? 'ok' : 'unavailable',
    reason,
    notice,
    name,
    detail: lineDetail,
    unitPrice,
    unitTotalCents,
    purchaseLimit,
    image,
  }
}

/**
 * @param {{ products: Product[], productsLoaded: boolean, children: React.ReactNode }} props
 *
 * The stored cart is keyed by slug only. A listing with the same slug is
 * never treated as the old item: anything that is not a purchasable mock
 * product stays in ``legacy`` untouched until an explicit migration.
 * Real catalog lines live under CART_LISTINGS_KEY with references only.
 */
export function CartProvider({ products, productsLoaded, children }) {
  const [quantities, setQuantities] = useState(readStoredCart)
  const [listingItems, setListingItems] = useState(readStoredListingCart)
  const [listingDetails, setListingDetails] = useState({})
  const [retryVersion, setRetryVersion] = useState(0)
  const detailsRef = useRef({})

  const productBySlug = useMemo(() => new Map(products.map(product => [product.slug, product])), [products])

  useEffect(() => { persistCart(quantities) }, [quantities])
  useEffect(() => { persistListingCart(listingItems) }, [listingItems])

  // Only prune after a successful, non-empty load so a failed or temporarily empty catalog never clears storage.
  useEffect(() => {
    if (!productsLoaded || productBySlug.size === 0) return
    setQuantities(current => {
      const entries = Object.entries(current).filter(([slug]) => productBySlug.has(slug))
      return entries.length === Object.keys(current).length ? current : Object.fromEntries(entries)
    })
  }, [productsLoaded, productBySlug])

  const listingSlugs = useMemo(
    () => [...new Set(listingItems.map(item => item.slug))],
    [listingItems],
  )
  const listingSlugsKey = JSON.stringify(listingSlugs)

  useEffect(() => {
    const slugs = JSON.parse(listingSlugsKey)
    const missing = slugs.filter(slug => !detailsRef.current[slug])
    if (missing.length === 0) return undefined

    const controller = new AbortController()
    for (const slug of missing) {
      fetchPublicListing(slug, { signal: controller.signal }).then(
        result => {
          if (controller.signal.aborted || result?.kind === 'aborted') return
          if (detailsRef.current[slug]) return
          let entry
          if (result?.kind === 'ok') entry = { phase: 'ok', listing: result.listing }
          else if (result?.kind === 'not_found') entry = { phase: 'not_found' }
          else entry = { phase: 'error' }
          detailsRef.current = { ...detailsRef.current, [slug]: entry }
          setListingDetails(detailsRef.current)
        },
        () => {
          if (controller.signal.aborted || detailsRef.current[slug]) return
          detailsRef.current = { ...detailsRef.current, [slug]: { phase: 'error' } }
          setListingDetails(detailsRef.current)
        },
      )
    }
    return () => controller.abort()
  }, [listingSlugsKey, retryVersion])

  function retryListingItems() {
    const next = Object.fromEntries(
      Object.entries(detailsRef.current).filter(([, entry]) => entry.phase !== 'error'),
    )
    detailsRef.current = next
    setListingDetails(next)
    setRetryVersion(value => value + 1)
  }

  const entries = useMemo(() => Object.entries(quantities), [quantities])
  const purchasable = useMemo(
    () => entries
      .map(([slug, count]) => ({ slug, count, product: productBySlug.get(slug) }))
      .filter(item => item.product && !item.product.listing),
    [entries, productBySlug],
  )
  const legacy = useMemo(
    () => entries
      .map(([slug, count]) => ({ slug, count, product: productBySlug.get(slug) ?? null }))
      .filter(item => !item.product || item.product.listing)
      .map(item => ({ ...item, collision: Boolean(item.product) })),
    [entries, productBySlug],
  )

  const listingStatus = useMemo(() => {
    if (listingItems.length === 0) return 'idle'
    let loading = false
    for (const item of listingItems) {
      const entry = listingDetails[item.slug]
      if (!entry) loading = true
      else if (entry.phase === 'error') return 'error'
    }
    return loading ? 'loading' : 'ready'
  }, [listingItems, listingDetails])

  const listingLines = useMemo(() => {
    const lines = []
    for (const item of listingItems) {
      const entry = listingDetails[item.slug]
      if (!entry || entry.phase === 'error') continue
      lines.push(resolveListingLine(item, entry))
    }
    return lines
  }, [listingItems, listingDetails])

  const mockSubtotalCents = useMemo(
    () => purchasable.reduce(
      (sum, item) => sum + priceCents(item.product.price) * item.count,
      0,
    ),
    [purchasable],
  )
  const subtotalCents = useMemo(
    () => mockSubtotalCents + listingLines.reduce(
      (sum, line) => (
        line.status === 'ok' && line.unitTotalCents !== null
          ? sum + line.unitTotalCents
          : sum
      ),
      0,
    ),
    [mockSubtotalCents, listingLines],
  )
  const totalUnits = useMemo(
    () => entries.reduce((sum, [, count]) => sum + count, 0)
      + listingItems.reduce((sum, item) => sum + item.quantity, 0),
    [entries, listingItems],
  )

  const value = useMemo(() => ({
    productBySlug,
    quantities,
    purchasable,
    legacy,
    blocked: legacy.length > 0,
    units: totalUnits,
    subtotalCents,
    listingItems,
    listingLines,
    listingStatus,
    add(product) {
      setQuantities(current => ({ ...current, [product.slug]: (current[product.slug] ?? 0) + 1 }))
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
      const ref = normalizeListingRef(entry)
      if (!ref || !Number.isSafeInteger(amount) || amount <= 0) return
      setListingItems(current => {
        const index = current.findIndex(item => item.key === ref.key)
        if (index === -1) {
          return [...current, { ...ref, quantity: amount }]
        }
        const quantity = current[index].quantity + amount
        if (!Number.isSafeInteger(quantity)) return current
        return current.map((item, itemIndex) => (
          itemIndex === index ? { ...item, quantity } : item
        ))
      })
    },
    changeListing(key, delta) {
      if (typeof key !== 'string' || !Number.isSafeInteger(delta) || delta === 0) return
      setListingItems(current => {
        const index = current.findIndex(item => item.key === key)
        if (index === -1) return current
        const quantity = current[index].quantity + delta
        if (!Number.isSafeInteger(quantity)) return current
        if (quantity <= 0) return current.filter((_, itemIndex) => itemIndex !== index)
        return current.map((item, itemIndex) => (
          itemIndex === index ? { ...item, quantity } : item
        ))
      })
    },
    removeListing(key) {
      setListingItems(current => {
        if (!current.some(item => item.key === key)) return current
        return current.filter(item => item.key !== key)
      })
    },
    retryListingItems,
  }), [productBySlug, quantities, entries, purchasable, legacy, totalUnits, subtotalCents, listingItems, listingLines, listingStatus])

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>
}

/** @returns {{ productBySlug: Map<string, Product>, quantities: Record<string, number>, purchasable: Array<{slug: string, count: number, product: Product}>, legacy: Array<{slug: string, count: number, product: Product|null, collision: boolean}>, blocked: boolean, units: number, subtotalCents: number, listingItems: Array<{key: string, kind: 'single'|'kit', slug: string, variantId: number|null, quantity: number}>, listingLines: Array<Record<string, unknown>>, listingStatus: 'idle'|'loading'|'error'|'ready', add: (product: Product) => void, change: (slug: string, delta: number) => void, remove: (slug: string) => void, addListing: (item: {kind: 'single'|'kit', slug: string, variantId?: number}, amount?: number) => void, changeListing: (key: string, delta: number) => void, removeListing: (key: string) => void, retryListingItems: () => void }} */
export function useCart() {
  const context = useContext(CartContext)
  if (!context) throw new Error('useCart must be used within CartProvider')
  return context
}
