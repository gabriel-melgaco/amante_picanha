import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  ENDPOINTS,
  disconnectMelhorEnvio,
  fetchMelhorEnvioConnection,
  fetchMelhorEnvioServices,
  startMelhorEnvioAuthorization,
  syncMelhorEnvio,
  updateMelhorEnvioService,
} from './managementShipping.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const connection = {
  enabled: true,
  configured: true,
  environment: 'sandbox',
  status: 'connected',
  account: {
    id: 'account-1',
    name: 'Conta Teste',
    email: 'conta@example.com',
  },
  granted_scopes: ['users-read', 'shipping-companies'],
  access_token_expires_at: '2027-01-20T12:00:00+00:00',
  refresh_token_expires_at: '2027-02-04T12:00:00+00:00',
  connected_at: '2026-12-20T12:00:00+00:00',
  disconnected_at: null,
  last_refresh_at: null,
  last_sync_at: '2026-12-21T12:00:00+00:00',
  last_error_code: null,
  last_error_at: null,
  version: 2,
}

const company = {
  id: 1,
  external_id: 1,
  name: 'Correios',
  picture: 'https://example.com/correios.png',
  is_available: true,
}

const service = {
  id: 7,
  external_id: 10,
  name: 'PAC',
  type: 'normal',
  range: 'interstate',
  is_available: true,
  is_enabled: false,
  version: 0,
  company,
  first_seen_at: '2026-12-20T12:00:00+00:00',
  last_seen_at: '2026-12-21T12:00:00+00:00',
  updated_at: '2026-12-21T12:00:00+00:00',
}

let fetchMock

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  resetAuthApiForTests()
})

function queueCsrf() {
  fetchMock.mockResolvedValueOnce(jsonResponse({ csrfToken: 'tok-1' }))
}

describe('Melhor Envio management API schemas', () => {
  it('loads and strictly validates the connection payload', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ connection }))
    await expect(fetchMelhorEnvioConnection()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      connection,
    })
    expect(fetchMock.mock.calls[0][0]).toBe(ENDPOINTS.melhorEnvioConnection)
    expect(fetchMock.mock.calls[0][1].method).toBe('GET')

    const invalidPayloads = [
      { connection: { ...connection, access_token: 'secret' } },
      { connection: { ...connection, enabled: 'true' } },
      { connection: { ...connection, environment: 'staging' } },
      { connection: { ...connection, status: 'unknown' } },
      { connection: { ...connection, last_error_code: '<script>' } },
      { connection: { ...connection, granted_scopes: ['users-read', 'bad scope'] } },
      { connection: { ...connection, account: { ...connection.account, extra: 1 } } },
      { connection: { ...connection, access_token_expires_at: 'not-a-date' } },
      { connection: { ...connection } },
      { connection: null },
      { connection, extra: true },
    ]
    delete invalidPayloads[8].connection.configured
    for (const payload of invalidPayloads) {
      fetchMock.mockResolvedValueOnce(jsonResponse(payload))
      await expect(fetchMelhorEnvioConnection()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })

  it('accepts disconnected connection with null account and timestamps', async () => {
    const disconnected = {
      ...connection,
      configured: false,
      enabled: false,
      status: 'disconnected',
      account: null,
      granted_scopes: [],
      access_token_expires_at: null,
      refresh_token_expires_at: null,
      connected_at: null,
      last_sync_at: null,
      last_error_code: null,
      version: 0,
    }
    fetchMock.mockResolvedValueOnce(jsonResponse({ connection: disconnected }))
    await expect(fetchMelhorEnvioConnection()).resolves.toMatchObject({
      kind: 'ok',
      connection: disconnected,
    })
  })

  it('loads and strictly validates services', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ services: [service] }))
    await expect(fetchMelhorEnvioServices()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      services: [service],
    })
    expect(fetchMock.mock.calls[0][0]).toBe(ENDPOINTS.melhorEnvioServices)

    const invalidPayloads = [
      { services: [{ ...service, access_token: 'secret' }] },
      { services: [{ ...service, is_enabled: 'false' }] },
      { services: [{ ...service, is_available: 1 }] },
      { services: [{ ...service, version: -1 }] },
      { services: [{ ...service, company: { ...company, picture: 'javascript:alert(1)' } }] },
      { services: [{ ...service, company: { ...company, extra: 1 } }] },
      { services: [{ ...service, name: '' }] },
      { services: [{ ...service, first_seen_at: null }] },
      { services: 'invalid' },
      { services: [service], extra: 1 },
    ]
    for (const payload of invalidPayloads) {
      fetchMock.mockResolvedValueOnce(jsonResponse(payload))
      await expect(fetchMelhorEnvioServices()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })

  it('rejects secret-bearing or unbounded sync responses', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      connection: { ...connection, refresh_token_ciphertext: 'vault' },
      services: [service],
    }))
    await expect(syncMelhorEnvio()).resolves.toEqual({
      kind: 'invalid_response',
      status: 200,
    })
  })
})

describe('Melhor Envio management API mutations and errors', () => {
  it('requests authorization URL and validates its fixed provider origin', async () => {
    const authorization_url = (
      'https://sandbox.melhorenvio.com.br/oauth/authorize?'
      + 'client_id=client-id&response_type=code&state=state-123'
    )
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ authorization_url }))
    await expect(startMelhorEnvioAuthorization()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      authorization_url,
    })
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.melhorEnvioAuthorize)
    expect(fetchMock.mock.calls[1][1].method).toBe('POST')
    expect(fetchMock.mock.calls[1][1].headers['X-CSRFToken']).toBe('tok-1')
    expect(fetchMock.mock.calls[1][1].body).toBeUndefined()

    for (const badUrl of [
      'https://evil.example/oauth/authorize?x=1',
      'http://sandbox.melhorenvio.com.br/oauth/authorize?x=1',
      'https://sandbox.melhorenvio.com.br/oauth/token?x=1',
      'https://user:pass@sandbox.melhorenvio.com.br/oauth/authorize?x=1',
      'javascript:alert(1)',
    ]) {
      resetAuthApiForTests()
      queueCsrf()
      fetchMock.mockResolvedValueOnce(jsonResponse({ authorization_url: badUrl }))
      await expect(startMelhorEnvioAuthorization()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })

  it('syncs, disconnects with confirmation payload and patches services with CSRF', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      connection,
      services: [service],
    }))
    await expect(syncMelhorEnvio()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      connection,
      services: [service],
    })
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.melhorEnvioSync)
    expect(fetchMock.mock.calls[1][1].method).toBe('POST')

    resetAuthApiForTests()
    queueCsrf()
    const disconnected = {
      ...connection,
      status: 'disconnected',
      account: null,
      granted_scopes: [],
      version: 3,
    }
    fetchMock.mockResolvedValueOnce(jsonResponse({ connection: disconnected }))
    await expect(disconnectMelhorEnvio({
      confirm: true,
      expected_version: 2,
    })).resolves.toEqual({
      kind: 'ok',
      status: 200,
      connection: disconnected,
    })
    expect(fetchMock.mock.calls[3][0]).toBe(ENDPOINTS.melhorEnvioDisconnect)
    expect(fetchMock.mock.calls[3][1].method).toBe('POST')
    expect(JSON.parse(fetchMock.mock.calls[3][1].body)).toEqual({
      confirm: true,
      expected_version: 2,
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      service: { ...service, is_enabled: true, version: 1 },
    }))
    await expect(updateMelhorEnvioService(7, {
      is_enabled: true,
      expected_version: 0,
    })).resolves.toEqual({
      kind: 'ok',
      status: 200,
      service: { ...service, is_enabled: true, version: 1 },
    })
    expect(fetchMock.mock.calls[5][0]).toBe(ENDPOINTS.melhorEnvioService(7))
    expect(fetchMock.mock.calls[5][1].method).toBe('PATCH')
    expect(fetchMock.mock.calls[5][1].headers['X-CSRFToken']).toBe('tok-1')
  })

  it('maps sanitized provider and authorization errors to distinct kinds', async () => {
    const cases = [
      [503, 'melhor_envio_disabled', 'disabled'],
      [503, 'melhor_envio_not_configured', 'not_configured'],
      [409, 'melhor_envio_not_connected', 'not_connected'],
      [409, 'melhor_envio_already_connected', 'already_connected'],
      [409, 'melhor_envio_reauthorization_required', 'reauthorization_required'],
      [409, 'melhor_envio_version_conflict', 'version_conflict'],
      [404, 'melhor_envio_service_not_found', 'not_found'],
      [409, 'melhor_envio_service_unavailable', 'service_unavailable'],
      [504, 'melhor_envio_provider_timeout', 'provider_timeout'],
      [502, 'melhor_envio_provider_unavailable', 'provider_unavailable'],
      [502, 'melhor_envio_provider_server_error', 'provider_unavailable'],
      [503, 'melhor_envio_rate_limited', 'rate_limited'],
      [502, 'melhor_envio_invalid_response', 'invalid_response'],
    ]
    for (const [status, code, kind] of cases) {
      fetchMock.mockResolvedValueOnce(jsonResponse({
        code,
        detail: 'Mensagem sanitizada.',
      }, status))
      await expect(fetchMelhorEnvioConnection()).resolves.toEqual({
        kind,
        status,
        code,
        detail: 'Mensagem sanitizada.',
      })
    }

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'melhor_envio_version_conflict',
      detail: 'Conflito.',
    }, 409))
    await expect(updateMelhorEnvioService(7, {
      is_enabled: true,
      expected_version: 0,
    })).resolves.toEqual({
      kind: 'version_conflict',
      status: 409,
      code: 'melhor_envio_version_conflict',
      detail: 'Conflito.',
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'melhor_envio_provider_unavailable',
      detail: 'Indisponível.',
    }, 502))
    await expect(syncMelhorEnvio()).resolves.toEqual({
      kind: 'provider_unavailable',
      status: 502,
      code: 'melhor_envio_provider_unavailable',
      detail: 'Indisponível.',
    })
  })

  it('keeps auth, network, timeout and unknown uncertainty mappings', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'admin_access_denied',
      detail: 'Negado.',
    }, 403))
    await expect(fetchMelhorEnvioConnection()).resolves.toMatchObject({
      kind: 'denied',
      status: 403,
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'authentication_required',
    }, 401))
    await expect(fetchMelhorEnvioConnection()).resolves.toMatchObject({
      kind: 'anonymous',
      status: 401,
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockRejectedValueOnce(new Error('network down'))
    await expect(syncMelhorEnvio()).resolves.toEqual({
      kind: 'uncertain',
      status: 0,
      error: 'network',
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: 'oops' }, 500))
    await expect(updateMelhorEnvioService(7, {
      is_enabled: true,
      expected_version: 0,
    })).resolves.toEqual({
      kind: 'uncertain',
      status: 500,
      code: null,
    })
  })
})
