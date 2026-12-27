import { requestJson } from './accounts.js'

export async function fetchManagedClients({ page = 1, signal } = {}) {
  const result = await requestJson(`/api/management/clients/?page=${page}`, { signal })
  if (!result.ok) {
    if (result.error) return { kind: result.error }
    if (result.status === 401) return { kind: 'anonymous' }
    if (result.status === 403) return { kind: 'denied' }
    return { kind: 'error' }
  }
  const data = result.data
  if (
    !data || !Array.isArray(data.results)
    || !Number.isInteger(data.count) || !Number.isInteger(data.pages)
    || data.page !== page
    || !data.results.every(client => (
      Number.isInteger(client.id)
      && typeof client.email === 'string'
      && typeof client.is_active === 'boolean'
      && typeof client.date_joined === 'string'
      && (client.profile === null || (
        typeof client.profile === 'object'
        && ['PF', 'PJ'].includes(client.profile.person_type)
        && ['name', 'trade_name', 'responsible_name', 'document_masked', 'phone']
          .every(field => typeof client.profile[field] === 'string')
      ))
    ))
  ) return { kind: 'invalid_response' }
  return { kind: 'ok', ...data }
}
