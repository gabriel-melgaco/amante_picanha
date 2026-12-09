import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

export default function HashScroller({ ready }) {
  const { hash } = useLocation()

  useEffect(() => {
    if (!ready || !hash) return
    document.getElementById(hash.slice(1))?.scrollIntoView({ behavior: 'smooth' })
  }, [hash, ready])

  return null
}
