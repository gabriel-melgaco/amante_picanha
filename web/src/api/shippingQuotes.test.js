import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  calculateShippingQuote,
  ENDPOINTS,
  estimateShippingQuote,
  fetchShippingQuote,
  validShippingEstimate,
  validShippingQuote,
} from './shippingQuotes.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const QUOTE = {
  quote_id: '123e4567-e89b-12d3-a456-426614174000',
  expires_at: '2026-12-21T22:00:00+00:00',
  subtotal: '100.00',
  options: [
    {
      service_id: 10,
      company_name: 'Correios',
      service_name: 'PAC',
      custom_price: '23.45',
      custom_delivery_time: 4,
      total_estimated: '123.45',
    },
  ],
}

const PAYLOAD = {
  address_id: 7,
  items: [
    {
      listing_id: 10,
      kind: 'single',
      variant_id: 3,
      quantity: 1,
      options: [{ option_id: 1, choice_id: 2 }],
    },
  ],
}

beforeEach(() => {
  resetAuthApiForTests()
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function mockFetch(...responses) {
  const fetchMock = vi.fn(async (url) => {
    if (url === '/api/accounts/csrf/') {
      return jsonResponse({ csrfToken: 'csrf-token' })
    }
    const next = responses.shift()
    if (next instanceof Error) throw next
    return next
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

describe('shipping quote API contract', () => {
  it('validates the strict public quote schema', () => {
    expect(validShippingQuote(QUOTE)).toBe(true)
    expect(validShippingQuote({ ...QUOTE, original_price: '25.00' })).toBe(false)
    expect(validShippingQuote({ ...QUOTE, options: [] })).toBe(false)
    expect(validShippingQuote({ ...QUOTE, subtotal: '100' })).toBe(false)
    expect(validShippingQuote({ ...QUOTE, quote_id: 'not-uuid' })).toBe(false)
    expect(validShippingQuote({ ...QUOTE, expires_at: 'tomorrow' })).toBe(false)
    expect(validShippingQuote({
      ...QUOTE,
      options: [{ ...QUOTE.options[0], original_price: '25.00' }],
    })).toBe(false)
    expect(validShippingQuote({
      ...QUOTE,
      options: [{ ...QUOTE.options[0], total_estimated: '123.44' }],
    })).toBe(false)
    expect(validShippingQuote({
      ...QUOTE,
      options: [
        QUOTE.options[0],
        { ...QUOTE.options[0] },
      ],
    })).toBe(false)
    expect(validShippingQuote({
      ...QUOTE,
      options: [{ ...QUOTE.options[0], custom_price: '-1.00', total_estimated: '99.00' }],
    })).toBe(false)
  })

  it('posts with CSRF and returns the validated quote', async () => {
    const fetchMock = mockFetch(jsonResponse({ quote: QUOTE }, 201))
    const result = await calculateShippingQuote(PAYLOAD)
    expect(result).toEqual({ kind: 'ok', status: 201, quote: QUOTE })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe('/api/shipping/quotes/')
    expect(options.method).toBe('POST')
    expect(options.headers['X-CSRFToken']).toBe('csrf-token')
    expect(options.headers['Content-Type']).toBe('application/json')
    expect(options.headers.Accept).toBe('application/json')
    expect(JSON.parse(options.body)).toEqual(PAYLOAD)
  })

  it('rejects invalid quote responses and maps documented errors', async () => {
    mockFetch(jsonResponse({ quote: { ...QUOTE, extra: true } }, 201))
    expect((await calculateShippingQuote(PAYLOAD)).kind).toBe('invalid_response')

    resetAuthApiForTests()
    mockFetch(jsonResponse({ quote: QUOTE }, 201))
    await calculateShippingQuote(PAYLOAD)
  })

  it('maps auth, csrf, rate, provider, conflict and network failures', async () => {
    const cases = [
      [jsonResponse({ code: 'authentication_required' }, 401), 'anonymous'],
      [jsonResponse({ code: 'email_verification_required' }, 403), 'verification_required'],
      [jsonResponse({ code: 'account_inactive' }, 403), 'inactive'],
      [jsonResponse({ code: 'csrf_failed' }, 403), 'csrf'],
      [jsonResponse({ code: 'melhor_envio_reauthorization_required' }, 409), 'reauthorization_required'],
      [jsonResponse({ code: 'shipping_quote_no_options' }, 409), 'quote_no_options'],
      [jsonResponse({ code: 'shipping_quote_packing_unavailable' }, 409), 'quote_packing_unavailable'],
      [jsonResponse({ code: 'shipping_quote_item_unavailable' }, 409), 'quote_item_unavailable'],
      [jsonResponse({ code: 'shipping_quote_rate_limited' }, 429), 'rate_limited'],
      [jsonResponse({ code: 'melhor_envio_rate_limited' }, 503), 'rate_limited'],
      [jsonResponse({ code: 'melhor_envio_provider_timeout' }, 504), 'provider_timeout'],
      [jsonResponse({ code: 'melhor_envio_provider_unavailable' }, 502), 'provider_unavailable'],
      [jsonResponse({ code: 'melhor_envio_provider_server_error' }, 502), 'provider_unavailable'],
      [jsonResponse({ code: 'melhor_envio_invalid_response' }, 502), 'invalid_response'],
      [jsonResponse({ code: 'melhor_envio_disabled' }, 503), 'disabled'],
      [jsonResponse({ code: 'melhor_envio_not_configured' }, 503), 'not_configured'],
      [jsonResponse({ code: 'profile_required' }, 409), 'profile_required'],
      [new Error('offline'), 'network'],
    ]
    for (const [response, kind] of cases) {
      resetAuthApiForTests()
      mockFetch(response)
      const result = await calculateShippingQuote(PAYLOAD)
      expect(result.kind).toBe(kind)
    }
  })

  it('fetches an owned quote by id and maps expiry', async () => {
    resetAuthApiForTests()
    const fetchMock = mockFetch(jsonResponse({ quote: QUOTE }))
    const result = await fetchShippingQuote(QUOTE.quote_id)
    expect(result).toEqual({ kind: 'ok', status: 200, quote: QUOTE })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(fetchMock.mock.calls[0][0]).toBe(
      `/api/shipping/quotes/${QUOTE.quote_id}/`,
    )
    expect(fetchMock.mock.calls[0][1].method).toBe('GET')

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'shipping_quote_expired' }, 410))
    const expired = await fetchShippingQuote(QUOTE.quote_id)
    expect(expired.kind).toBe('quote_expired')
    expect(expired.status).toBe(410)
  })
})

const ESTIMATE = {
  postal_code: '01310100',
  subtotal: '100.00',
  options: QUOTE.options,
}

const ESTIMATE_PAYLOAD = {
  postal_code: '01310100',
  items: PAYLOAD.items,
}

describe('shipping estimate API contract', () => {
  it('validates the strict public estimate schema', () => {
    expect(validShippingEstimate(ESTIMATE)).toBe(true)
    expect(validShippingEstimate({ ...ESTIMATE, extra: true })).toBe(false)
    expect(validShippingEstimate({ ...ESTIMATE, postal_code: '01310-100' })).toBe(false)
    expect(validShippingEstimate({ ...ESTIMATE, postal_code: '123' })).toBe(false)
    expect(validShippingEstimate({ ...ESTIMATE, subtotal: '100' })).toBe(false)
    expect(validShippingEstimate({ ...ESTIMATE, subtotal: '0.00' })).toBe(false)
    expect(validShippingEstimate({ ...ESTIMATE, options: [] })).toBe(false)
    expect(validShippingEstimate({
      ...ESTIMATE,
      options: [{ ...ESTIMATE.options[0], extra: true }],
    })).toBe(false)
    expect(validShippingEstimate({
      ...ESTIMATE,
      options: [{ ...ESTIMATE.options[0], total_estimated: '123.44' }],
    })).toBe(false)
    expect(validShippingEstimate({
      ...ESTIMATE,
      options: [ESTIMATE.options[0], { ...ESTIMATE.options[0] }],
    })).toBe(false)
  })

  it('posts with CSRF and returns the validated estimate', async () => {
    const fetchMock = mockFetch(jsonResponse({ estimate: ESTIMATE }))
    const result = await estimateShippingQuote(ESTIMATE_PAYLOAD)
    expect(result).toEqual({ kind: 'ok', status: 200, estimate: ESTIMATE })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe(ENDPOINTS.estimate)
    expect(url).toBe('/api/shipping/quotes/estimate/')
    expect(options.method).toBe('POST')
    expect(options.headers['X-CSRFToken']).toBe('csrf-token')
    expect(options.headers['Content-Type']).toBe('application/json')
    expect(options.headers.Accept).toBe('application/json')
    expect(JSON.parse(options.body)).toEqual(ESTIMATE_PAYLOAD)
  })

  it('rejects malformed estimate responses', async () => {
    const invalidBodies = [
      { estimate: { ...ESTIMATE, extra: true } },
      { estimate: { ...ESTIMATE, postal_code: null } },
      { estimate: { ...ESTIMATE, subtotal: '100' } },
      { estimate: { ...ESTIMATE, options: [] } },
      { estimate: { ...ESTIMATE, options: [{ ...ESTIMATE.options[0], total_estimated: '1.00' }] } },
      { estimate: { ...ESTIMATE, options: [ESTIMATE.options[0], { ...ESTIMATE.options[0] }] } },
      { estimate: ESTIMATE, extra: true },
    ]
    for (const body of invalidBodies) {
      resetAuthApiForTests()
      mockFetch(jsonResponse(body))
      const result = await estimateShippingQuote(ESTIMATE_PAYLOAD)
      expect(result).toEqual({ kind: 'invalid_response', status: 200 })
    }
  })

  it('maps estimate errors with the same kinds as quote errors', async () => {
    const cases = [
      [jsonResponse({ code: 'csrf_failed' }, 403), 'csrf'],
      [jsonResponse({ code: 'shipping_quote_rate_limited' }, 429), 'rate_limited'],
      [jsonResponse({ code: 'shipping_quote_item_unavailable' }, 409), 'quote_item_unavailable'],
      [jsonResponse({ code: 'shipping_quote_packing_unavailable' }, 409), 'quote_packing_unavailable'],
      [jsonResponse({ code: 'shipping_quote_no_options' }, 409), 'quote_no_options'],
      [jsonResponse({ code: 'shipping_quote_origin_unavailable' }, 409), 'quote_origin_unavailable'],
      [jsonResponse({ code: 'melhor_envio_invalid_response' }, 502), 'invalid_response'],
      [jsonResponse({ code: 'melhor_envio_provider_timeout' }, 504), 'provider_timeout'],
      [jsonResponse({
        code: 'validation_error',
        fields: { postal_code: ['Informe um CEP com 8 dígitos.'] },
      }, 400), 'validation'],
      [new Error('offline'), 'network'],
    ]
    for (const [response, kind] of cases) {
      resetAuthApiForTests()
      mockFetch(response)
      const result = await estimateShippingQuote(ESTIMATE_PAYLOAD)
      expect(result.kind).toBe(kind)
      if (kind === 'validation') {
        expect(result.fields).toEqual({
          postal_code: ['Informe um CEP com 8 dígitos.'],
        })
      }
    }
  })

  it('maps an estimate timeout', async () => {
    vi.useFakeTimers()
    try {
      resetAuthApiForTests()
      const fetchMock = vi.fn((url, options) => {
        if (url === '/api/accounts/csrf/') {
          return Promise.resolve(jsonResponse({ csrfToken: 'csrf-token' }))
        }
        return new Promise((_resolve, reject) => {
          options.signal.addEventListener('abort', () => {
            reject(Object.assign(new Error('aborted'), { name: 'AbortError' }))
          }, { once: true })
        })
      })
      vi.stubGlobal('fetch', fetchMock)
      const pending = estimateShippingQuote(ESTIMATE_PAYLOAD)
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(60000)
      expect(await pending).toEqual({ kind: 'timeout', status: 0 })
    } finally {
      vi.useRealTimers()
    }
  })
})
