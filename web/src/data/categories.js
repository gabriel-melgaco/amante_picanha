/**
 * Build the public catalog groups from the API categories.
 *
 * Only products whose slug is present in the public projection are shown.
 * Active roots appear even without products; subcategories appear when they
 * have products. There is deliberately no hardcoded fallback for unknown or
 * inactive slugs.
 *
 * @param {import('./mock-products.js').Product[]} products
 * @param {Array<{ id: number, slug: string, name: string, path: string, parent_id: number|null }>} categories
 * @returns {Array<{ slug: string, title: string, products: import('./mock-products.js').Product[] }>}
 */
export function groupProducts(products, categories) {
  const known = new Map(categories.map(category => [category.slug, category]))
  /** @type {Map<string, import('./mock-products.js').Product[]>} */
  const bySlug = new Map()

  for (const product of products) {
    if (!known.has(product.category)) continue
    if (!bySlug.has(product.category)) bySlug.set(product.category, [])
    bySlug.get(product.category).push(product)
  }

  return categories
    .filter(category => category.parent_id === null || bySlug.has(category.slug))
    .map(category => ({
      slug: category.slug,
      title: category.path || category.name,
      products: bySlug.get(category.slug) ?? [],
    }))
}
