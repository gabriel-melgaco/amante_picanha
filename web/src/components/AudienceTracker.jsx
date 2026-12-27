import { useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { fetchAudienceConfig, trackAudienceVisit } from '../api/audience.js'

function isPublicStorefrontPath(pathname) {
  const normalized = (pathname || '/').replace(/\/+$/, '') || '/'
  return normalized === '/' || normalized.startsWith('/produto/')
}

export default function AudienceTracker() {
  const { pathname } = useLocation()
  const normalized = (pathname || '/').replace(/\/+$/, '') || '/'
  const publicPage = isPublicStorefrontPath(normalized)
  const [enabled, setEnabled] = useState(false)
  const lastTracked = useRef(null)

  useEffect(() => {
    if (!publicPage) return undefined
    let active = true
    const controller = new AbortController()
    fetchAudienceConfig({ signal: controller.signal }).then(result => {
      if (active && result.kind === 'ok') setEnabled(result.enabled)
    })
    return () => {
      active = false
      controller.abort()
    }
  }, [publicPage])

  useEffect(() => {
    if (!publicPage || !enabled) return
    if (lastTracked.current === normalized) return
    lastTracked.current = normalized
    trackAudienceVisit()
  }, [publicPage, enabled, normalized])

  return null
}
