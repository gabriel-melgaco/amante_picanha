import { requestJson } from './accounts.js'

export const AUDIENCE_ENDPOINTS = {
  config: '/api/audience/config/',
  visit: '/api/audience/visit/',
}

export async function fetchAudienceConfig({ signal } = {}) {
  const result = await requestJson(AUDIENCE_ENDPOINTS.config, { signal })
  if (result.ok && typeof result.data?.enabled === 'boolean') {
    return { kind: 'ok', enabled: result.data.enabled }
  }
  return { kind: 'error' }
}

export function trackAudienceVisit() {
  if (typeof fetch !== 'function') return
  try {
    const pending = fetch(AUDIENCE_ENDPOINTS.visit, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      keepalive: true,
    })
    pending?.catch?.(() => {})
  } catch {
    // Tracking is best-effort and must never disturb storefront navigation.
  }
}
