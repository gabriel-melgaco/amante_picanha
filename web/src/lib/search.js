import { CATEGORIES } from '../data/categories.js'

/** @param {string} value */
function normalize(value) {
  return value.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}

/**
 * @param {Array<{ slug: string, name: string, category: string }>} products
 * @param {string} query
 * @returns {{ slug: string, productSlug?: string } | null}
 */
export function searchProducts(products, query) {
  const needle = normalize(query).trim()
  if (!needle) return null

  for (const product of products) {
    if (normalize(product.name).includes(needle)) {
      return { slug: product.category, productSlug: product.slug }
    }
  }

  for (const category of CATEGORIES) {
    if (normalize(category.title).includes(needle) || normalize(category.slug).includes(needle)) {
      return { slug: category.slug }
    }
  }

  return null
}
