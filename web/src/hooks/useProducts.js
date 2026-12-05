import { useCallback, useEffect, useState } from 'react'
import { listProducts } from '../api/products.js'

/** @typedef {import('../data/mock-products.js').Product} Product */

/**
 * @returns {{ products: Product[], status: 'loading'|'success'|'error', error: Error|null, retry: () => void }}
 */
export function useProducts() {
  const [products, setProducts] = useState([])
  const [status, setStatus] = useState('loading')
  const [error, setError] = useState(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    setStatus('loading')
    setError(null)

    listProducts().then(
      result => {
        if (cancelled) return
        setProducts(result)
        setStatus('success')
      },
      err => {
        if (cancelled) return
        setError(err instanceof Error ? err : new Error(String(err)))
        setStatus('error')
      },
    )

    return () => { cancelled = true }
  }, [attempt])

  const retry = useCallback(() => setAttempt(n => n + 1), [])

  return { products, status, error, retry }
}
