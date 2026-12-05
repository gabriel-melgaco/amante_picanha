/** @typedef {import('./mock-products.js').Product} Product */

export const CATEGORIES = [
  { slug: 'facas', title: 'Facas' },
  { slug: 'tabuas', title: 'Tábuas' },
  { slug: 'diversos', title: 'Diversos' },
]

/**
 * @param {Product[]} products
 * @returns {Array<{ slug: string, title: string, products: Product[] }>}
 */
export function groupProducts(products) {
  /** @type {Map<string, Product[]>} */
  const bySlug = new Map()
  for (const product of products) {
    if (!bySlug.has(product.category)) bySlug.set(product.category, [])
    bySlug.get(product.category).push(product)
  }

  const known = CATEGORIES.filter(category => bySlug.has(category.slug))
  const unknown = [...bySlug.keys()]
    .filter(slug => !CATEGORIES.some(category => category.slug === slug))
    .map(slug => ({ slug, title: slug }))

  return [...known, ...unknown].map(({ slug, title }) => ({
    slug,
    title,
    products: bySlug.get(slug),
  }))
}
