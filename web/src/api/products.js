import { mockProductsPage } from '../data/mock-products.js'

/** @typedef {import('../data/mock-products.js').Product} Product */

/**
 * @returns {Promise<Product[]>}
 */
export async function listProducts() {
  const useMocks = (import.meta.env.VITE_USE_MOCKS ?? 'true') !== 'false'

  if (useMocks) {
    await new Promise(r => setTimeout(r, 120))
    return mockProductsPage().results
  }

  const response = await fetch(import.meta.env.VITE_API_URL ?? '/api/produtos/')
  if (!response.ok) throw new Error('Falha ao carregar produtos')

  const data = await response.json()
  const products = Array.isArray(data) ? data : data?.results
  if (!Array.isArray(products)) throw new Error('Falha ao carregar produtos')
  return products
}
