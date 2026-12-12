import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  confirmClientProfile,
  createAddress,
  fetchAddress,
  fetchAddresses,
  fetchClientProfile,
  fetchReadiness,
  lookupPostalCode,
  reviewCheckout,
  updateAddress,
  updateClientProfile,
} from './clients.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

function csrfResponse(token = 'csrf-token') {
  return jsonResponse({ csrfToken: token })
}

const PROFILE = {
  id: 7,
  person_type: 'PF',
  document_masked: '***.***.***-25',
  identity_locked: true,
  full_name: 'Ana Exemplo',
  phone: '11912345678',
  created_at: '2026-12-11T12:00:00+00:00',
  updated_at: '2026-12-11T12:00:00+00:00',
}

const ADDRESS = {
  id: 3,
  label: 'Casa',
  postal_code: '01310100',
  street: 'Avenida Exemplo',
  number: '1000',
  no_number: false,
  complement: '',
  district: 'Centro',
  city: 'São Paulo',
  state: 'SP',
  created_at: '2026-12-11T12:00:00+00:00',
  updated_at: '2026-12-11T12:00:00+00:00',
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.stubGlobal('fetch', vi.fn())
  resetAuthApiForTests()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('clients API reads', () => {
  it('returns the profile, including the empty state', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ profile: null }))

    expect(await fetchClientProfile()).toEqual({
      kind: 'ok',
      status: 200,
      profile: null,
    })
  })

  it('maps session, verification, inactive and unavailable states separately', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ code: 'authentication_required' }, 401))
    expect(await fetchClientProfile()).toMatchObject({ kind: 'anonymous' })

    fetch.mockResolvedValueOnce(jsonResponse({ code: 'email_verification_required' }, 403))
    expect(await fetchClientProfile()).toMatchObject({ kind: 'verification_required' })

    fetch.mockResolvedValueOnce(jsonResponse({ code: 'account_inactive' }, 403))
    expect(await fetchClientProfile()).toMatchObject({ kind: 'inactive' })

    fetch.mockResolvedValueOnce(jsonResponse({ code: 'authentication_api_disabled' }, 503))
    expect(await fetchClientProfile()).toMatchObject({ kind: 'disabled' })
  })

  it('rejects a successful response with the wrong shape', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ user: {} }))

    expect(await fetchClientProfile()).toEqual({
      kind: 'invalid_response',
      status: 200,
    })
  })

  it('rejects a partial profile instead of rendering undefined fields', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({
      profile: { person_type: 'PF', document_masked: '***.***.***-25' },
    }))

    expect(await fetchClientProfile()).toMatchObject({ kind: 'invalid_response' })
  })

  it('rejects a partial address in the list', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({
      results: [{ id: 3, postal_code: '01310100', city: 'São Paulo', state: 'SP' }],
      page: 1,
      page_size: 20,
      has_more: false,
    }))

    expect(await fetchAddresses()).toMatchObject({ kind: 'invalid_response' })
  })

  it('sends real pagination and maps the list envelope', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({
      results: [ADDRESS],
      page: 2,
      page_size: 10,
      has_more: true,
    }))

    const result = await fetchAddresses({ page: 2, pageSize: 10 })

    expect(fetch).toHaveBeenCalledWith(
      '/api/clients/addresses/?page=2&page_size=10',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    )
    expect(result).toEqual({
      kind: 'ok',
      status: 200,
      results: [ADDRESS],
      page: 2,
      pageSize: 10,
      hasMore: true,
    })
  })

  it('maps readiness without exposing personal data', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ ready: false, missing: ['profile', 'address'] }))

    expect(await fetchReadiness()).toEqual({
      kind: 'ok',
      status: 200,
      ready: false,
      missing: ['profile', 'address'],
    })
  })

  it('reads a single address by id without falling back to the list', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ address: ADDRESS }))

    expect(await fetchAddress(3)).toEqual({
      kind: 'ok',
      status: 200,
      address: ADDRESS,
    })
    expect(fetch).toHaveBeenCalledWith(
      '/api/clients/addresses/3/',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    )
  })

  it('maps a missing single address distinctly', async () => {
    fetch.mockResolvedValueOnce(jsonResponse({ code: 'not_found' }, 404))

    expect(await fetchAddress(3)).toMatchObject({ kind: 'not_found', status: 404 })
  })
})

describe('clients API writes', () => {
  it('obtains CSRF and posts the confirmation snapshot', async () => {
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ profile: PROFILE }))
    const payload = {
      person_type: 'PF',
      document: '52998224725',
      full_name: 'Ana Exemplo',
      phone: '11912345678',
    }

    const result = await confirmClientProfile(payload)

    expect(result).toEqual({ kind: 'ok', status: 200, profile: PROFILE })
    expect(fetch).toHaveBeenNthCalledWith(1, '/api/accounts/csrf/', expect.any(Object))
    expect(fetch).toHaveBeenNthCalledWith(
      2,
      '/api/clients/me/confirm/',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify(payload),
        headers: expect.objectContaining({ 'X-CSRFToken': 'csrf-token' }),
      }),
    )
  })

  it('patches only the body the caller built', async () => {
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ profile: PROFILE }))

    await updateClientProfile({ phone: '1132345678' })

    expect(fetch).toHaveBeenNthCalledWith(
      2,
      '/api/clients/me/',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ phone: '1132345678' }),
      }),
    )
  })

  it('maps validation fields without interpreting accounts payloads', async () => {
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({
        code: 'validation_error',
        detail: 'Dados inválidos.',
        fields: {
          document: ['Documento inválido.'],
          non_field_errors: ['Campo desconhecido.'],
        },
      }, 400))

    const result = await confirmClientProfile({ person_type: 'PF' })

    expect(result).toEqual({
      kind: 'validation',
      status: 400,
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: {
        document: ['Documento inválido.'],
        non_field_errors: ['Campo desconhecido.'],
      },
    })
  })

  it('distinguishes CSRF failure from other 403 responses and refreshes the token', async () => {
    fetch
      .mockResolvedValueOnce(csrfResponse('first'))
      .mockResolvedValueOnce(jsonResponse({ code: 'csrf_failed', detail: 'Falha de verificação CSRF.' }, 403))
      .mockResolvedValueOnce(csrfResponse('second'))
      .mockResolvedValueOnce(jsonResponse({ profile: PROFILE }))

    expect(await updateClientProfile({ phone: '1132345678' })).toMatchObject({ kind: 'csrf' })
    expect(await updateClientProfile({ phone: '1132345678' })).toMatchObject({ kind: 'ok' })

    expect(fetch).toHaveBeenNthCalledWith(3, '/api/accounts/csrf/', expect.any(Object))
    expect(fetch).toHaveBeenNthCalledWith(
      4,
      '/api/clients/me/',
      expect.objectContaining({
        headers: expect.objectContaining({ 'X-CSRFToken': 'second' }),
      }),
    )
  })

  it('maps profile conflicts by code', async () => {
    const cases = [
      [{ code: 'identity_locked' }, 'identity_locked'],
      [{ code: 'document_unavailable' }, 'document_unavailable'],
      [{ code: 'profile_conflict' }, 'conflict'],
      [{ code: 'request_conflict' }, 'conflict'],
    ]

    for (const [body, kind] of cases) {
      resetAuthApiForTests()
      fetch
        .mockResolvedValueOnce(csrfResponse())
        .mockResolvedValueOnce(jsonResponse(body, 409))

      expect(await updateClientProfile({ phone: '1132345678' })).toMatchObject({ kind })
    }
  })

  it('maps disabled, network and malformed success responses', async () => {
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ code: 'authentication_api_disabled' }, 503))
    expect(await updateClientProfile({ phone: '1132345678' })).toMatchObject({ kind: 'disabled' })

    resetAuthApiForTests()
    fetch.mockRejectedValueOnce(new TypeError('offline'))
    expect(await updateClientProfile({ phone: '1132345678' })).toEqual({
      kind: 'network',
      status: 0,
    })

    resetAuthApiForTests()
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ saved: true }))
    expect(await updateClientProfile({ phone: '1132345678' })).toEqual({
      kind: 'invalid_response',
      status: 200,
    })
  })

  it('creates and updates addresses at the documented endpoints', async () => {
    const payload = {
      label: 'Casa',
      postal_code: '01310100',
      street: 'Avenida Exemplo',
      number: '',
      no_number: true,
      complement: '',
      district: 'Centro',
      city: 'São Paulo',
      state: 'SP',
    }

    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ address: ADDRESS }, 201))
    expect(await createAddress(payload)).toEqual({
      kind: 'ok',
      status: 201,
      address: ADDRESS,
    })
    expect(fetch).toHaveBeenNthCalledWith(
      2,
      '/api/clients/addresses/',
      expect.objectContaining({ method: 'POST', body: JSON.stringify(payload) }),
    )

    resetAuthApiForTests()
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ address: ADDRESS }))
    expect(await updateAddress(3, { city: 'Campinas' })).toMatchObject({ kind: 'ok' })
    expect(fetch).toHaveBeenNthCalledWith(3, '/api/accounts/csrf/', expect.any(Object))
    expect(fetch).toHaveBeenNthCalledWith(
      4,
      '/api/clients/addresses/3/',
      expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ city: 'Campinas' }) }),
    )
  })

  it('maps missing profile on address creation', async () => {
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ code: 'profile_required' }, 409))

    expect(await createAddress({})).toMatchObject({ kind: 'profile_required' })
  })
})

describe('postal code lookup API', () => {
  const LOOKUP = {
    postal_code: '01001000',
    street: 'Praça da Sé',
    district: 'Sé',
    city: 'São Paulo',
    state: 'SP',
  }

  it('requests the same-origin endpoint with the normalized CEP', async () => {
    fetch.mockResolvedValueOnce(jsonResponse(LOOKUP))

    expect(await lookupPostalCode('01001-000')).toEqual({
      kind: 'ok',
      status: 200,
      postalCode: '01001000',
      street: 'Praça da Sé',
      district: 'Sé',
      city: 'São Paulo',
      state: 'SP',
    })
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledWith(
      '/api/clients/postal-codes/01001000/',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    )
  })

  it('never calls the network for an invalid format', async () => {
    for (const value of [
      '',
      '0100100',
      '010010000',
      '0100100a',
      '01001-00',
      '01001000 ',
      '٠١٠٠١٠٠٠',
      '０１００１０００',
      null,
      101001000,
    ]) {
      await expect(lookupPostalCode(value)).resolves.toMatchObject({
        kind: 'validation',
        status: 0,
        fields: { postal_code: ['CEP deve ter 8 dígitos.'] },
      })
    }
    expect(fetch).not.toHaveBeenCalled()
  })

  it('maps not found, rate limit and unavailable separately', async () => {
    fetch.mockResolvedValueOnce(
      jsonResponse({ code: 'postal_code_not_found' }, 404),
    )
    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'not_found',
      code: 'postal_code_not_found',
    })

    fetch.mockResolvedValueOnce(
      jsonResponse({ code: 'postal_lookup_rate_limited' }, 429),
    )
    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'rate_limited',
      code: 'postal_lookup_rate_limited',
    })

    fetch.mockResolvedValueOnce(
      jsonResponse({ code: 'postal_lookup_unavailable' }, 503),
    )
    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'unavailable',
      code: 'postal_lookup_unavailable',
    })
  })

  it('does not confuse a lookup 503 with the authentication API gate', async () => {
    fetch.mockResolvedValueOnce(
      jsonResponse({ code: 'authentication_api_disabled' }, 503),
    )

    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'unavailable',
      code: 'authentication_api_disabled',
    })
    expect(await lookupPostalCode('01001000')).not.toMatchObject({
      kind: 'disabled',
    })
  })

  it('maps timeout, network and server failures', async () => {
    vi.useFakeTimers()
    try {
      fetch.mockImplementationOnce((_path, options) => new Promise((_resolve, reject) => {
        options.signal.addEventListener('abort', () => {
          reject(new DOMException('aborted', 'AbortError'))
        })
      }))
      const pending = lookupPostalCode('01001000')
      await vi.advanceTimersByTimeAsync(10000)
      expect(await pending).toEqual({ kind: 'timeout', status: 0 })
    } finally {
      vi.useRealTimers()
    }

    fetch.mockRejectedValueOnce(new TypeError('offline'))
    expect(await lookupPostalCode('01001000')).toEqual({
      kind: 'network',
      status: 0,
    })

    fetch.mockResolvedValueOnce(jsonResponse({ code: 'boom' }, 500))
    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'server',
      status: 500,
    })
  })

  it('maps authentication failures without treating them as lookup errors', async () => {
    fetch.mockResolvedValueOnce(
      jsonResponse({ code: 'authentication_required' }, 401),
    )
    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'anonymous',
    })

    fetch.mockResolvedValueOnce(
      jsonResponse({ code: 'email_verification_required' }, 403),
    )
    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'verification_required',
    })

    fetch.mockResolvedValueOnce(
      jsonResponse({ code: 'account_inactive' }, 403),
    )
    expect(await lookupPostalCode('01001000')).toMatchObject({
      kind: 'inactive',
    })
  })

  it('rejects an inconsistent success payload', async () => {
    const cases = [
      { ...LOOKUP, postal_code: '02002000' },
      { ...LOOKUP, state: 'XX' },
      { ...LOOKUP, street: null },
      { ...LOOKUP, district: 1 },
      { ...LOOKUP, city: undefined },
      { ...LOOKUP, state: undefined },
    ]
    for (const body of cases) {
      fetch.mockResolvedValueOnce(jsonResponse(body))
      expect(await lookupPostalCode('01001000')).toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })
})

describe('clients API pre-checkout review', () => {
  it('posts only address_id with CSRF and validates the review envelope', async () => {
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({
        ready: true,
        profile: PROFILE,
        address: ADDRESS,
      }))

    const result = await reviewCheckout(3)

    expect(result).toEqual({
      kind: 'ok',
      status: 200,
      ready: true,
      profile: PROFILE,
      address: ADDRESS,
    })
    expect(fetch).toHaveBeenNthCalledWith(
      2,
      '/api/clients/pre-checkout/review/',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ address_id: 3 }),
        headers: expect.objectContaining({ 'X-CSRFToken': 'csrf-token' }),
      }),
    )
  })

  it('rejects a review response for a different address or ready false', async () => {
    const cases = [
      { ready: true, profile: PROFILE, address: { ...ADDRESS, id: 99 } },
      { ready: false, profile: PROFILE, address: ADDRESS },
      { ready: true, profile: null, address: ADDRESS },
      { ready: true, profile: { ...PROFILE, document_masked: null }, address: ADDRESS },
    ]
    for (const body of cases) {
      resetAuthApiForTests()
      fetch
        .mockResolvedValueOnce(csrfResponse())
        .mockResolvedValueOnce(jsonResponse(body))
      expect(await reviewCheckout(3)).toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })

  it('maps profile_required, profile_incomplete, address_incomplete and not_found', async () => {
    const cases = [
      [409, 'profile_required', 'profile_required'],
      [409, 'profile_incomplete', 'profile_incomplete'],
      [409, 'address_incomplete', 'address_incomplete'],
      [404, 'not_found', 'not_found'],
    ]
    for (const [status, code, kind] of cases) {
      resetAuthApiForTests()
      fetch
        .mockResolvedValueOnce(csrfResponse())
        .mockResolvedValueOnce(jsonResponse({ code }, status))
      expect(await reviewCheckout(3)).toMatchObject({ kind, status, code })
    }
  })

  it('maps review 503, server and timeout without treating them as readiness', async () => {
    resetAuthApiForTests()
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ code: 'authentication_api_disabled' }, 503))
    expect(await reviewCheckout(3)).toMatchObject({
      kind: 'disabled',
      status: 503,
    })

    resetAuthApiForTests()
    fetch
      .mockResolvedValueOnce(csrfResponse())
      .mockResolvedValueOnce(jsonResponse({ code: 'boom' }, 500))
    expect(await reviewCheckout(3)).toMatchObject({ kind: 'server', status: 500 })

    resetAuthApiForTests()
    vi.useFakeTimers()
    try {
      fetch
        .mockResolvedValueOnce(csrfResponse())
        .mockImplementationOnce((_url, options) => new Promise((_resolve, reject) => {
          options.signal.addEventListener('abort', () => {
            reject(Object.assign(new Error('aborted'), { name: 'AbortError' }))
          }, { once: true })
        }))
      const pending = reviewCheckout(3)
      await vi.advanceTimersByTimeAsync(10000)
      expect(await pending).toEqual({ kind: 'timeout', status: 0 })
    } finally {
      vi.useRealTimers()
    }
  })
})
