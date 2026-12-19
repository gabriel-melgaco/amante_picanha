import { fetchAllPublicListings } from './listings.js'

/** @typedef {{id:number, slug:string, name:string, detail:string, price:string, image:string|null, category:string, listing?:boolean, featured?:boolean, sortOrder?:number, soldOut?:boolean, variantCount?:number, discountPercent?:string|null, basePrice?:string|null}} Product */

/** Map a public listing onto the catalog shape used by the storefront. */
export function listingToProduct(listing) {
  if (listing.kind === 'kit') {
    const count = listing.items.length
    return {
      id: listing.slug,
      slug: listing.slug,
      name: listing.title,
      detail: `${count} ${count === 1 ? 'item' : 'itens'}`,
      price: listing.price_from ?? '',
      basePrice: listing.base_price_from ?? null,
      discountPercent: listing.discount_percent ?? null,
      image: listing.image?.url ?? null,
      category: listing.category?.slug ?? '',
      categoryPath: listing.category?.path || listing.category?.name || '',
      listing: true,
      kind: 'kit',
      description: listing.description,
      items: listing.items,
      featured: listing.featured,
      sortOrder: listing.sort_order,
      soldOut: listing.sold_out,
      available: listing.available,
      unavailableReason: listing.unavailable_reason,
      variantCount: count,
    }
  }
  return {
    id: listing.product.id,
    slug: listing.slug,
    name: listing.product.name,
    detail: listing.variant_count === 1
      ? '1 opção'
      : `${listing.variant_count} opções`,
    price: listing.price_from ?? '',
    basePrice: listing.base_price_from,
    discountPercent: listing.discount_percent,
    image: listing.product.image?.url ?? null,
    category: listing.product.category?.slug ?? '',
    listing: true,
    kind: 'single',
    featured: listing.featured,
    sortOrder: listing.sort_order,
    soldOut: listing.sold_out,
    available: listing.available,
    unavailableReason: listing.unavailable_reason,
    variantCount: listing.variant_count,
  }
}

/** Mocks are a demo mode, never the default. */
export function mocksEnabled() {
  return import.meta.env.VITE_USE_MOCKS === 'true'
}

/**
 * @returns {Promise<Product[]>}
 */
export async function listProducts() {
  if (import.meta.env.VITE_USE_MOCKS === 'true') {
    await new Promise(r => setTimeout(r, 120))
    const { mockProductsPage } = await import('../data/mock-products.js')
    return mockProductsPage().results
  }

  const result = await fetchAllPublicListings()
  if (result.kind !== 'ok') throw new Error('Falha ao carregar produtos')
  return result.listings.map(listingToProduct)
}
