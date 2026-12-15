/**
 * Featured listings drive only the home highlights section, ordered by the
 * editorial sort_order (then name for a stable tie-break).
 */
export function featuredProducts(products) {
  return products
    .filter(product => product.featured)
    .sort((left, right) => (
      (left.sortOrder ?? 0) - (right.sortOrder ?? 0)
      || left.name.localeCompare(right.name)
    ))
}
