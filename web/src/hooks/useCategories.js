import { useCallback, useEffect, useState } from 'react'
import { fetchPublicCategories } from '../api/categories.js'

export function useCategories() {
  const [categories, setCategories] = useState([])
  const [status, setStatus] = useState('loading')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    setStatus('loading')

    fetchPublicCategories().then(
      result => {
        if (cancelled) return
        if (result.kind === 'ok') {
          setCategories(result.categories)
          setStatus('success')
          return
        }
        setCategories([])
        setStatus('error')
      },
      () => {
        if (cancelled) return
        setCategories([])
        setStatus('error')
      },
    )

    return () => { cancelled = true }
  }, [attempt])

  const retry = useCallback(() => setAttempt(value => value + 1), [])

  return { categories, status, retry }
}
