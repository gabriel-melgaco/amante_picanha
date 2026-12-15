import { mockProductsPage } from '../data/mock-products.js'
import { fetchPublicListings } from './listings.js'

/** @typedef {{id:number, slug:string, name:string, detail:string, price:string, image:string|null, category:string, listing?:boolean, featured?:boolean, sortOrder?:number, soldOut?:boolean, variantCount?:number, discountPercent?:string|null, basePrice?:string|null}} Product */

/** Map a public listing onto the catalog shape used by the storefront. */
export function listingToProduct(listing) {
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
    image: null,
    category: listing.product.category?.slug ?? '',
    listing: true,
    featured: listing.featured,
    sortOrder: listing.sort_order,
    soldOut: listing.sold_out,
    variantCount: listing.variant_count,
  }
}

/**
 * @returns {Promise<Product[]>}
 */
export async function listProducts() {
  const useMocks = (import.meta.env.VITE_USE_MOCKS ?? 'true') !== 'false'

  if (useMocks) {
    await new Promise(r => setTimeout(r, 120))
    return mockProductsPage().results
  }

  const result = await fetchPublicListings()
  if (result.kind !== 'ok') throw new Error('Falha ao carregar produtos')
  return result.listings.map(listingToProduct)
}
