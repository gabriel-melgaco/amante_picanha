import { useCallback, useEffect, useState } from 'react'
import { fetchPublicCategories } from '../api/categories.js'

export function useCategories(refreshKey = null) {
  const [categories, setCategories] = useState([])
  const [status, setStatus] = useState('loading')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (refreshKey === null) {
      setCategories([])
      setStatus('loading')
      return undefined
    }

    let cancelled = false
    const controller = new AbortController()
    setStatus(current => (current === 'success' ? 'success' : 'loading'))

    fetchPublicCategories({ signal: controller.signal }).then(
      result => {
        if (cancelled || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setCategories(result.categories)
          setStatus('success')
          return
        }
        if (result.kind === 'aborted') return
        setCategories([])
        setStatus('error')
      },
      () => {
        if (cancelled || controller.signal.aborted) return
        setCategories([])
        setStatus('error')
      },
    )

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [attempt, refreshKey])

  const retry = useCallback(() => setAttempt(value => value + 1), [])

  return { categories, status, retry }
}
