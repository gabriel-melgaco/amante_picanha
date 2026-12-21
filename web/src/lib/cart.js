export const CART_STORAGE_KEY = 'amante-da-picanha.cart.v1'
export const CART_LISTINGS_KEY = 'amante-da-picanha.cart.listings.v1'
export const CART_V2_KEY = 'amante-da-picanha.cart.listings.v2'
export const MAX_LINE_QUANTITY = 999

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


/** @param {unknown} value */
export function normalizeOptionText(value) {
  if (typeof value !== 'string') return null
  let normalized
  try {
    normalized = value.normalize('NFC')
  } catch {
    return null
  }
  normalized = normalized.replace(/\s+/g, ' ').trim()
  if (/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/.test(normalized)) {
    return null
  }
  return normalized
}

/** @param {unknown} raw */
export function normalizeCartOptions(raw) {
  if (raw === undefined || raw === null) return []
  if (!Array.isArray(raw)) return null
  const seen = new Set()
  const options = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null
    const optionId = entry.optionId
    if (!Number.isSafeInteger(optionId) || optionId < 1) return null
    if (seen.has(optionId)) return null
    seen.add(optionId)
    const keys = Object.keys(entry)
    if (keys.length === 2 && Object.hasOwn(entry, 'choiceId')) {
      const choiceId = entry.choiceId
      if (!Number.isSafeInteger(choiceId) || choiceId < 1) return null
      options.push({ optionId, choiceId })
    } else if (keys.length === 2 && Object.hasOwn(entry, 'text')) {
      const text = normalizeOptionText(entry.text)
      if (text === null || text.length > 500) return null
      if (text.length > 0) options.push({ optionId, text })
    } else {
      return null
    }
  }
  options.sort((a, b) => a.optionId - b.optionId)
  return options
}

/** @param {{listingId: number, kind: 'single'|'kit', variantId?: number|null, options?: unknown}} item */
export function cartItemKey(item) {
  if (!item || typeof item !== 'object' || Array.isArray(item)) return null
  if (!Number.isSafeInteger(item.listingId) || item.listingId < 1) return null
  if (item.kind !== 'single' && item.kind !== 'kit') return null
  const options = normalizeCartOptions(item.options ?? [])
  if (options === null) return null
  if (item.kind === 'kit') {
    if (options.length > 0) return null
    if (item.variantId !== undefined && item.variantId !== null) return null
    return `kit:${item.listingId}:${JSON.stringify(options)}`
  }
  if (!Number.isSafeInteger(item.variantId) || item.variantId < 1) return null
  return `single:${item.listingId}:${item.variantId}:${JSON.stringify(options)}`
}

function normalizeV2Entry(entry) {
  if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null
  const { listingId, kind, variantId, quantity } = entry
  if (!Number.isSafeInteger(listingId) || listingId < 1) return null
  if (kind !== 'single' && kind !== 'kit') return null
  if (!Number.isSafeInteger(quantity) || quantity < 1 || quantity > MAX_LINE_QUANTITY) return null
  const options = normalizeCartOptions(entry.options ?? [])
  if (options === null) return null
  let normalized
  if (kind === 'kit') {
    if (options.length > 0) return null
    if (variantId !== undefined && variantId !== null) return null
    normalized = { listingId, kind, variantId: null, quantity, options: [] }
  } else {
    if (!Number.isSafeInteger(variantId) || variantId < 1) return null
    normalized = { listingId, kind, variantId, quantity, options }
  }
  const key = cartItemKey(normalized)
  return key ? { key, ...normalized } : null
}

/** @param {string|null} raw */
export function parseCartV2(raw) {
  let parsed
  try {
    parsed = JSON.parse(raw)
  } catch {
    return []
  }
  if (
    !parsed
    || typeof parsed !== 'object'
    || Array.isArray(parsed)
    || parsed.version !== 2
    || !Array.isArray(parsed.items)
  ) {
    return []
  }
  const byKey = new Map()
  for (const rawItem of parsed.items) {
    const item = normalizeV2Entry(rawItem)
    if (!item) continue
    const existing = byKey.get(item.key)
    if (!existing) {
      byKey.set(item.key, item)
      continue
    }
    const quantity = existing.quantity + item.quantity
    if (quantity <= MAX_LINE_QUANTITY) existing.quantity = quantity
  }
  return [...byKey.values()]
}

/** @param {{listingId: number, kind: 'single'|'kit', variantId?: number|null, quantity: number, options?: unknown}[]} items */
export function serializeCartV2(items) {
  const serialized = []
  for (const rawItem of Array.isArray(items) ? items : []) {
    const item = normalizeV2Entry(rawItem)
    if (!item) continue
    if (item.kind === 'kit') {
      serialized.push({
        listingId: item.listingId,
        kind: 'kit',
        quantity: item.quantity,
        options: [],
      })
    } else {
      serialized.push({
        listingId: item.listingId,
        kind: 'single',
        variantId: item.variantId,
        quantity: item.quantity,
        options: item.options,
      })
    }
  }
  return JSON.stringify({ version: 2, items: serialized })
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
    case 'option_required':
      return 'Preencha as opções obrigatórias do anúncio.'
    case 'option_invalid':
      return 'Opções do anúncio inválidas ou desatualizadas. Revise o item.'
    default:
      return ''
  }
}
