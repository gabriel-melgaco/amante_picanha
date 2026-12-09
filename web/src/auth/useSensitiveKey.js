import { useCallback, useEffect, useRef } from 'react'
import { useParams } from 'react-router-dom'

/**
 * React Router decodes a path param exactly once. Decoding it again here would
 * corrupt a key that legitimately contains a percent sequence.
 */
export function useSensitiveKey(cleanPath) {
  const { key } = useParams()
  const keyRef = useRef(key)

  useEffect(() => {
    if (keyRef.current) {
      window.history.replaceState(window.history.state, '', cleanPath)
    }
  }, [cleanPath])

  const clear = useCallback(() => { keyRef.current = '' }, [])
  return [keyRef.current, clear]
}
