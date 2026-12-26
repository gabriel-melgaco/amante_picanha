import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  ENDPOINTS,
  createDispatchBox,
  fetchDispatchBoxes,
  fetchShippingOrigin,
  fetchShippingSettings,
  saveShippingOrigin,
  updateDispatchBox,
  updateShippingSettings,
} from './managementShipping.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const settings = {
  id: 1,
  reservation_minutes: 30,
  quote_ttl_minutes: 15,
  packing_algorithm_version: 'v1',
  version: 0,
  created_at: '2026-12-19T12:00:00+00:00',
  updated_at: '2026-12-19T12:00:00+00:00',
}

const origin = {
  id: 1,
  sender_name: 'Amante da Picanha',
  postal_code: '01310100',
  street: 'Avenida Paulista',
  number: '1000',
  complement: 'Loja 1',
  district: 'Bela Vista',
  city: 'São Paulo',
  state: 'SP',
  phone: '(11) 99999-9999',
  email: 'expedicao@example.com',
  document: '52998224725',
  state_register: 'ISENTO',
  economic_activity_code: '4687701',
  version: 0,
  created_at: '2026-12-19T12:00:00+00:00',
  updated_at: '2026-12-19T12:00:00+00:00',
}

const box = {
  id: 3,
  name: 'Caixa pequena',
  inner_length_cm: '30.00',
  inner_width_cm: '20.00',
  inner_height_cm: '10.00',
  tare_weight_kg: '0.200',
  max_gross_weight_kg: '5.000',
  is_active: true,
  sort_order: 1,
  version: 0,
  created_at: '2026-12-19T12:00:00+00:00',
  updated_at: '2026-12-19T12:00:00+00:00',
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

describe('shipping management API', () => {
  it('loads settings, origin (including null) and boxes from their endpoints', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ settings }))
      .mockResolvedValueOnce(jsonResponse({ origin }))
      .mockResolvedValueOnce(jsonResponse({ boxes: [box] }))

    await expect(fetchShippingSettings()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      settings,
    })
    await expect(fetchShippingOrigin()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      origin,
    })
    await expect(fetchDispatchBoxes()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      boxes: [box],
    })

    expect(fetchMock.mock.calls.map(call => call[0])).toEqual([
      ENDPOINTS.settings,
      ENDPOINTS.origin,
      ENDPOINTS.boxes,
    ])
    expect(fetchMock.mock.calls[0][1].method).toBe('GET')
    expect(fetchMock.mock.calls[0][1].headers['X-CSRFToken']).toBeUndefined()

    fetchMock.mockResolvedValueOnce(jsonResponse({ origin: null }))
    await expect(fetchShippingOrigin()).resolves.toEqual({
      kind: 'ok',
      status: 200,
      origin: null,
    })
  })

  it('updates settings with CSRF and maps validation and version conflicts', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      settings: { ...settings, reservation_minutes: 45, version: 1 },
    }))
    const updated = await updateShippingSettings({
      expected_version: 0,
      reservation_minutes: 45,
    })
    expect(updated).toMatchObject({ kind: 'ok' })
    expect(updated.settings.version).toBe(1)
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.settings)
    expect(fetchMock.mock.calls[1][1].method).toBe('PATCH')
    expect(fetchMock.mock.calls[1][1].headers['X-CSRFToken']).toBe('tok-1')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      expected_version: 0,
      reservation_minutes: 45,
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'shipping_version_conflict',
      detail: 'As configurações mudaram.',
      fields: { reservation_minutes: ['Inválido.'] },
    }, 409))
    const conflict = await updateShippingSettings({
      expected_version: 0,
      reservation_minutes: 45,
    })
    expect(conflict).toEqual({
      kind: 'version_conflict',
      status: 409,
      code: 'shipping_version_conflict',
      detail: 'As configurações mudaram.',
      fields: { reservation_minutes: ['Inválido.'] },
    })

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: { quote_ttl_minutes: ['Informe um inteiro entre 1 e 10080.'] },
    }, 400))
    await expect(updateShippingSettings({
      expected_version: 1,
      quote_ttl_minutes: 0,
    })).resolves.toEqual({
      kind: 'validation',
      status: 400,
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: { quote_ttl_minutes: ['Informe um inteiro entre 1 e 10080.'] },
    })
  })

  it('saves origin with PUT and returns canonical server origin', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      origin: { ...origin, postal_code: '01310100' },
    }))
    const payload = {
      expected_version: 0,
      sender_name: origin.sender_name,
      postal_code: '01310-100',
      street: origin.street,
      number: origin.number,
      complement: origin.complement,
      district: origin.district,
      city: origin.city,
      state: 'sp',
      phone: origin.phone,
      email: origin.email,
      document: origin.document,
      state_register: origin.state_register,
      economic_activity_code: origin.economic_activity_code,
    }
    const result = await saveShippingOrigin(payload)
    expect(result.kind).toBe('ok')
    expect(result.origin.postal_code).toBe('01310100')
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.origin)
    expect(fetchMock.mock.calls[1][1].method).toBe('PUT')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual(payload)
  })

  it('rejects origin responses without the sender document contract', async () => {
    for (const field of ['document', 'state_register', 'economic_activity_code']) {
      const missing = { ...origin }
      delete missing[field]
      fetchMock.mockResolvedValueOnce(jsonResponse({ origin: missing }))
      await expect(fetchShippingOrigin()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
    for (const overrides of [
      { document: '123' },
      { state_register: 'ISEN TO' },
      { economic_activity_code: 'abc' },
    ]) {
      fetchMock.mockResolvedValueOnce(jsonResponse({
        origin: { ...origin, ...overrides },
      }))
      await expect(fetchShippingOrigin()).resolves.toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })

  it('creates and updates boxes with versioned payloads', async () => {
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      box: { ...box, version: 0 },
    }, 201))
    const created = await createDispatchBox({
      name: box.name,
      inner_length_cm: box.inner_length_cm,
      inner_width_cm: box.inner_width_cm,
      inner_height_cm: box.inner_height_cm,
      tare_weight_kg: box.tare_weight_kg,
      max_gross_weight_kg: box.max_gross_weight_kg,
      sort_order: box.sort_order,
    })
    expect(created.kind).toBe('ok')
    expect(created.box.id).toBe(3)
    expect(fetchMock.mock.calls[1][0]).toBe(ENDPOINTS.boxes)
    expect(fetchMock.mock.calls[1][1].method).toBe('POST')

    resetAuthApiForTests()
    queueCsrf()
    fetchMock.mockResolvedValueOnce(jsonResponse({
      box: { ...box, is_active: false, version: 1 },
    }))
    const updated = await updateDispatchBox(3, {
      expected_version: 0,
      is_active: false,
    })
    expect(updated.kind).toBe('ok')
    expect(updated.box.is_active).toBe(false)
    expect(updated.box.version).toBe(1)
    expect(fetchMock.mock.calls[3][0]).toBe(ENDPOINTS.box(3))
    expect(fetchMock.mock.calls[3][1].method).toBe('PATCH')
  })

  it('maps auth, csrf, not found and server failures', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ code: 'unauthorized', detail: 'x' }, 401))
    await expect(fetchDispatchBoxes()).resolves.toEqual({
      kind: 'anonymous',
      status: 401,
      code: 'unauthorized',
      detail: 'x',
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'admin_access_denied',
      detail: 'negado',
    }, 403))
    await expect(fetchShippingSettings()).resolves.toEqual({
      kind: 'denied',
      status: 403,
      code: 'admin_access_denied',
      detail: 'negado',
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'shipping_box_not_found',
      detail: 'não encontrada',
    }, 404))
    await expect(fetchDispatchBoxes()).resolves.toEqual({
      kind: 'not_found',
      status: 404,
      code: 'shipping_box_not_found',
      detail: 'não encontrada',
    })

    fetchMock.mockResolvedValueOnce(jsonResponse(null, 503))
    await expect(fetchShippingOrigin()).resolves.toEqual({
      kind: 'uncertain',
      status: 503,
      code: null,
      detail: null,
    })

    resetAuthApiForTests()
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'tok-1' }))
      .mockResolvedValueOnce(jsonResponse({
        code: 'csrf_failed',
        detail: 'Falha de verificação CSRF.',
      }, 403))
    await expect(createDispatchBox({ name: 'Caixa' })).resolves.toEqual({
      kind: 'csrf',
      status: 403,
      code: 'csrf_failed',
      detail: 'Falha de verificação CSRF.',
    })
  })

  it('reports GET timeout as timeout and write timeout as uncertain without retry', async () => {
    vi.useFakeTimers()
    fetchMock.mockImplementationOnce((url, { signal }) => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => {
        const error = new Error('aborted')
        error.name = 'AbortError'
        reject(error)
      })
    }))
    const pending = fetchShippingSettings()
    await vi.advanceTimersByTimeAsync(10000)
    await expect(pending).resolves.toEqual({ kind: 'timeout', status: 0 })

    resetAuthApiForTests()
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'tok-1' }))
      .mockImplementationOnce((url, { signal }) => new Promise((resolve, reject) => {
        signal.addEventListener('abort', () => {
          const error = new Error('aborted')
          error.name = 'AbortError'
          reject(error)
        })
      }))
    const writing = updateShippingSettings({
      expected_version: 0,
      reservation_minutes: 60,
    })
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(10000)
    await expect(writing).resolves.toEqual({
      kind: 'uncertain',
      status: 0,
      error: 'timeout',
    })
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('reports a network failure on a write as uncertain without automatic resend', async () => {
    queueCsrf()
    fetchMock.mockRejectedValueOnce(new TypeError('fetch failed'))
    const result = await updateDispatchBox(3, {
      expected_version: 0,
      is_active: false,
    })
    expect(result).toEqual({ kind: 'uncertain', status: 0, error: 'network' })
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('rejects malformed responses and secret-looking extra fields', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      settings: { ...settings, access_token: 'never-expose' },
    }))
    await expect(fetchShippingSettings()).resolves.toEqual({
      kind: 'invalid_response',
      status: 200,
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      boxes: [{ ...box, tare_weight_kg: '0.2' }],
    }))
    const invalidBox = await fetchDispatchBoxes()
    expect(invalidBox).toEqual({ kind: 'invalid_response', status: 200 })
    expect(JSON.stringify(invalidBox)).not.toContain('never-expose')

    fetchMock.mockResolvedValueOnce(jsonResponse({
      origin: { ...origin, client_secret: 'never-expose' },
    }))
    await expect(fetchShippingOrigin()).resolves.toEqual({
      kind: 'invalid_response',
      status: 200,
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({ settings: null }))
    await expect(fetchShippingSettings()).resolves.toEqual({
      kind: 'invalid_response',
      status: 200,
    })
  })
})
