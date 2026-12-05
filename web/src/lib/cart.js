export const CART_STORAGE_KEY = 'amante-da-picanha.cart.v1'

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
