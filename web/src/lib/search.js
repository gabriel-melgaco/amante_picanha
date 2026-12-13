import { groupProducts } from '../data/categories.js'

/** @param {string} value */
function normalize(value) {
  return value.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}

/**
 * @param {Array<{ slug: string, name: string, category: string }>} products
 * @param {Array<{ slug: string, name: string, path: string, parent_id: number|null }>} categories
 * @param {string} query
 * @returns {{ slug: string, productSlug?: string } | null}
 */
export function searchProducts(products, categories, query) {
  const needle = normalize(query).trim()
  if (!needle) return null

  const groups = groupProducts(products, categories)
  const visibleCategories = new Set(groups.map(group => group.slug))

  for (const product of products) {
    if (!visibleCategories.has(product.category)) continue
    if (normalize(product.name).includes(needle)) {
      return { slug: product.category, productSlug: product.slug }
    }
  }

  for (const group of groups) {
    if (
      normalize(group.title).includes(needle)
      || normalize(group.slug).includes(needle)
    ) {
      return { slug: group.slug }
    }
  }

  return null
}
