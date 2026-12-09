import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import { CART_STORAGE_KEY, parseStoredCart, subtotalCents as calculateSubtotal } from './cart.js'

/** @typedef {import('../data/mock-products.js').Product} Product */

const CartContext = createContext(null)

function readStoredCart() {
  try {
    return parseStoredCart(localStorage.getItem(CART_STORAGE_KEY))
  } catch {
    return {}
  }
}

function persistCart(quantities) {
  try {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  } catch { /* The cart still works in memory when storage is unavailable. */ }
}

/**
 * @param {{ products: Product[], productsLoaded: boolean, children: React.ReactNode }} props
 */
export function CartProvider({ products, productsLoaded, children }) {
  const [quantities, setQuantities] = useState(readStoredCart)

  const productBySlug = useMemo(() => new Map(products.map(product => [product.slug, product])), [products])

  useEffect(() => { persistCart(quantities) }, [quantities])

  // Only prune after a successful, non-empty load so a failed or temporarily empty catalog never clears storage.
  useEffect(() => {
    if (!productsLoaded || productBySlug.size === 0) return
    setQuantities(current => {
      const entries = Object.entries(current).filter(([slug]) => productBySlug.has(slug))
      return entries.length === Object.keys(current).length ? current : Object.fromEntries(entries)
    })
  }, [productsLoaded, productBySlug])

  const value = useMemo(() => ({
    productBySlug,
    quantities,
    units: Object.values(quantities).reduce((sum, count) => sum + count, 0),
    subtotalCents: calculateSubtotal(products, quantities),
    add(product) {
      setQuantities(current => ({ ...current, [product.slug]: (current[product.slug] ?? 0) + 1 }))
    },
    change(slug, delta) {
      setQuantities(current => {
        const next = { ...current }
        const count = (next[slug] ?? 0) + delta
        if (count > 0) next[slug] = count
        else delete next[slug]
        return next
      })
    },
    remove(slug) {
      setQuantities(current => {
        if (!(slug in current)) return current
        const next = { ...current }
        delete next[slug]
        return next
      })
    },
  }), [productBySlug, quantities, products])

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>
}

/** @returns {{ productBySlug: Map<string, Product>, quantities: Record<string, number>, units: number, subtotalCents: number, add: (product: Product) => void, change: (slug: string, delta: number) => void, remove: (slug: string) => void }} */
export function useCart() {
  const context = useContext(CartContext)
  if (!context) throw new Error('useCart must be used within CartProvider')
  return context
}
