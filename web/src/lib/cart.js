export const CART_STORAGE_KEY = 'amante-da-picanha.cart.v1'
export const CART_LISTINGS_KEY = 'amante-da-picanha.cart.listings.v1'

const MAX_SLUG_LENGTH = 160

const currency = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })

/** @param {string} price */
export function priceCents(price) {
  const [reais, fraction = ''] = String(price).split('.')
  return Number(reais) * 100 + Number(fraction.padEnd(2, '0').slice(0, 2))
}

/** @param {string} price */
export function formatBRL(price) {
  return currency.format(priceCents(price) / 100)
}

/** @param {number} cents */
export function formatCents(cents) {
  return currency.format(cents / 100)
}

/**
 * @param {{ slug: string, price: string }[]} products
 * @param {Record<string, number>} quantities
 */
export function subtotalCents(products, quantities) {
  let total = 0
  for (const product of products) {
    total += priceCents(product.price) * (quantities[product.slug] ?? 0)
  }
  return total
}

/** @param {string|null} raw @returns {Record<string, number>} */
export function parseStoredCart(raw) {
  let parsed
  try {
    parsed = JSON.parse(raw)
  } catch {
    return {}
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {}

  const quantities = {}
  for (const [slug, count] of Object.entries(parsed)) {
    if (Number.isSafeInteger(count) && count > 0) quantities[slug] = count
  }
  return quantities
}

function validSlug(slug) {
  return (
    typeof slug === 'string'
    && slug.length > 0
    && slug.length <= MAX_SLUG_LENGTH
  )
}

/** @param {{kind: 'single'|'kit', slug: string, variantId?: number|null}} item */
export function listingItemKey(item) {
  return item.kind === 'kit'
    ? `kit:${item.slug}`
    : `single:${item.slug}:${item.variantId}`
}

/**
 * @param {string|null} raw
 * @returns {{key: string, kind: 'single'|'kit', slug: string, variantId: number|null, quantity: number}[]}
 */
export function parseListingCart(raw) {
  let parsed
  try {
    parsed = JSON.parse(raw)
  } catch {
    return []
  }
  if (!Array.isArray(parsed)) return []

  const items = new Map()
  for (const entry of parsed) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue
    const { kind, slug, variantId, quantity } = entry
    if (kind !== 'single' && kind !== 'kit') continue
    if (!validSlug(slug)) continue
    if (!Number.isSafeInteger(quantity) || quantity <= 0) continue
    if (kind === 'single') {
      if (!Number.isSafeInteger(variantId) || variantId <= 0) continue
    } else if (variantId !== undefined && variantId !== null) {
      continue
    }
    const normalized = {
      kind,
      slug,
      variantId: kind === 'single' ? variantId : null,
      quantity,
    }
    const key = listingItemKey(normalized)
    items.set(key, { key, ...normalized })
  }
  return [...items.values()]
}

/** @param {{kind: 'single'|'kit', slug: string, variantId: number|null, quantity: number}[]} items */
export function serializeListingCart(items) {
  return JSON.stringify(items.map(item => (
    item.kind === 'kit'
      ? { kind: 'kit', slug: item.slug, quantity: item.quantity }
      : {
          kind: 'single',
          slug: item.slug,
          variantId: item.variantId,
          quantity: item.quantity,
        }
  )))
}

/** @param {{reason?: string|null, notice?: string|null, purchaseLimit?: number|null}} line */
export function cartLineUnavailableMessage(line) {
  switch (line?.reason) {
    case 'not_found':
      return 'Anúncio não encontrado.'
    case 'notice':
      if (line.notice === 'paused') return 'Anúncio pausado.'
      if (line.notice === 'ended') return 'Anúncio encerrado.'
      return 'Anúncio indisponível.'
    case 'sold_out':
      return 'Esgotado.'
    case 'variant_missing':
      return 'Variante indisponível.'
    case 'price_unavailable':
      return 'Preço indisponível.'
    case 'limit_exceeded':
      return `Quantidade acima do limite de ${line.purchaseLimit} unidade(s).`
    default:
      return ''
  }
}
