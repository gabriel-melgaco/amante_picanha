import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  createPaymentAttempt,
  fetchManagedPaymentAttempts,
  fetchManagedPaymentIncidents,
  fetchManagedPaymentSettings,
  fetchPaymentAttempt,
  fetchPaymentConfig,
  fetchPaymentOptions,
  recoverPaymentOperation,
  updateManagedPaymentSettings,
  validAdminPaymentAttempt,
  validPaymentAttemptDetail,
  validPaymentAttemptSummary,
  validPaymentConfig,
  validPaymentIncident,
  validPaymentOperationRecovery,
  validPaymentOptions,
  validPaymentSettings,
  validMercadoPagoUrl,
} from './payments.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const ATTEMPT_ID = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'

const SUMMARY = {
  attempt_id: ATTEMPT_ID,
  order_id: ORDER_ID,
  method: 'card',
  status: 'approved',
  status_label: 'Aprovado',
  installments: 2,
  base_amount: '120.00',
  rate_percent: '5.0000',
  surcharge_amount: '6.00',
  total_amount: '126.00',
  installment_amount: '63.00',
  environment: 'sandbox',
  settings_version: 1,
  provider_order_id: 'ORD01TEST',
  provider_transaction_id: 'PAY01TEST',
  failure_code: '',
  created_at: '2026-12-23T12:00:00+00:00',
  updated_at: '2026-12-23T12:00:01+00:00',
  approved_at: '2026-12-23T12:00:01+00:00',
  hold_expires_at: null,
  remote_expires_at: null,
  action_required_at: null,
}

const DETAIL = {
  ...SUMMARY,
  sync_error: '',
  pix: null,
  three_ds: null,
}

const OPTIONS = {
  order_id: ORDER_ID,
  settings_version: 1,
  base_amount: '120.00',
  provider_ready: true,
  pix: { enabled: true, amount: '120.00', discount_percent: '0.0000', expires_minutes: 30 },
  card: {
    enabled: true,
    max_installments: 2,
    seller_absorbs_installments: true,
    store_surcharge_enabled: true,
    installments: [
      {
        installments: 1,
        rate_percent: '0.0000',
        base_amount: '120.00',
        surcharge_amount: '0.00',
        total_amount: '120.00',
        installment_amount: '120.00',
      },
      {
        installments: 2,
        rate_percent: '5.0000',
        base_amount: '120.00',
        surcharge_amount: '6.00',
        total_amount: '126.00',
        installment_amount: '63.00',
      },
    ],
    blocked_installments: [],
  },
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

describe('payments API contracts', () => {
  it('accepts only exact Mercado Pago HTTPS hosts for 3DS and ticket URLs', () => {
    for (const url of [
      'https://mercadopago.com.br/auth/challenge',
      'https://www.mercadopago.com.br/auth/challenge',
      'https://api.mercadopago.com.br/auth/challenge',
      'https://mercadopago.com/auth/challenge',
      'https://sub.mercadopago.com/auth/challenge',
      'https://mercadopago.com.ar/auth/challenge',
      'https://www.mercadopago.com.ar/auth/challenge',
    ]) {
      expect(validMercadoPagoUrl(url), url).toBe(true)
    }
    for (const url of [
      'http://mercadopago.com.br/auth/challenge',
      'javascript:alert(1)',
      'https://evilmercadopago.com/auth/challenge',
      'https://mercadopago.com.evil.example/auth/challenge',
      'https://mercadopago.com.br.evil.example/auth/challenge',
      'https://mercadopago.com.br@evil.example/auth/challenge',
      'https://user:pass@mercadopago.com.br/auth/challenge',
    ]) {
      expect(validMercadoPagoUrl(url), url).toBe(false)
    }
  })

  it('validates strict payment options, attempts, config and management payloads', () => {
    expect(validPaymentAttemptSummary(SUMMARY)).toBe(true)
    expect(validPaymentAttemptSummary({ ...SUMMARY, total_amount: '125.99' })).toBe(false)
    expect(validPaymentAttemptSummary({ ...SUMMARY, status: 'approved', status_label: 'Pago' })).toBe(false)
    expect(validPaymentAttemptDetail(DETAIL)).toBe(true)
    expect(validPaymentAttemptDetail({ ...DETAIL, extra: true })).toBe(false)
    expect(validPaymentAttemptDetail({
      ...DETAIL,
      method: 'pix',
      installments: 1,
      pix: {
        qr_code: 'pix-code',
        qr_code_base64: 'base64',
        ticket_url: 'https://www.mercadopago.com.br/ticket',
      },
      three_ds: null,
    })).toBe(true)
    expect(validPaymentAttemptDetail({
      ...DETAIL,
      method: 'pix',
      installments: 1,
      pix: {
        qr_code: 'pix-code',
        qr_code_base64: 'base64',
        ticket_url: 'javascript:alert(1)',
      },
    })).toBe(false)
    expect(validPaymentAttemptDetail({
      ...DETAIL,
      method: 'card',
      status: 'action_required',
      status_label: 'Ação necessária',
      three_ds: { challenge_url: 'https://www.mercadopago.com.br/challenge' },
    })).toBe(true)
    expect(validPaymentAttemptDetail({
      ...DETAIL,
      method: 'card',
      status: 'action_required',
      status_label: 'Ação necessária',
      three_ds: { challenge_url: 'http://www.mercadopago.com.br/challenge' },
    })).toBe(false)

    expect(validPaymentOptions(OPTIONS)).toBe(true)
    expect(validPaymentOptions({
      ...OPTIONS,
      pix: { ...OPTIONS.pix, amount: '108.00', discount_percent: '10.0000' },
    })).toBe(true)
    expect(validPaymentOptions({
      ...OPTIONS,
      pix: { ...OPTIONS.pix, amount: '119.00' },
    })).toBe(false)
    expect(validPaymentOptions({
      ...OPTIONS,
      card: {
        ...OPTIONS.card,
        enabled: false,
        max_installments: 0,
        installments: [],
        reason: 'card_disabled',
      },
    })).toBe(true)

    expect(validPaymentConfig({
      provider: 'mercado_pago',
      enabled: true,
      environment: 'sandbox',
      public_key: 'TEST-public',
      settings_version: 1,
    })).toBe(true)
    expect(validPaymentConfig({
      provider: 'mercado_pago',
      enabled: true,
      environment: 'sandbox',
      public_key: null,
      settings_version: 1,
    })).toBe(false)

    const settings = {
      id: 1,
      card_enabled: true,
      pix_enabled: true,
      pix_discount_percent: '0.0000',
      max_installments: 2,
      seller_absorbs_installments: true,
      store_surcharge_enabled: true,
      rates: [
        { installments: 1, rate_percent: '0.0000' },
        { installments: 2, rate_percent: '5.0000' },
      ],
      version: 1,
      created_at: '2026-12-23T12:00:00+00:00',
      updated_at: '2026-12-23T12:00:00+00:00',
    }
    expect(validPaymentSettings(settings)).toBe(true)
    expect(validPaymentSettings({ ...settings, rates: [{ installments: 1, rate_percent: '0' }] })).toBe(false)

    const adminAttempt = {
      attempt_id: ATTEMPT_ID,
      order_id: ORDER_ID,
      method: 'pix',
      status: 'pending',
      status_label: 'Pendente',
      installments: 1,
      base_amount: '120.00',
      rate_percent: '0.0000',
      surcharge_amount: '0.00',
      total_amount: '120.00',
      installment_amount: '120.00',
      environment: 'sandbox',
      failure_code: '',
      provider_order_id: 'ORD01TEST',
      reconcile_attempts: 0,
      created_at: '2026-12-23T12:00:00+00:00',
      updated_at: '2026-12-23T12:00:00+00:00',
      approved_at: null,
      hold_expires_at: null,
    }
    expect(validAdminPaymentAttempt(adminAttempt)).toBe(true)
    expect(validAdminPaymentAttempt({ ...adminAttempt, failure_code: 'x'.repeat(65) })).toBe(false)

    const incident = {
      incident_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
      order_id: ORDER_ID,
      attempt_id: ATTEMPT_ID,
      kind: 'late_approval',
      detail_code: 'order_expired',
      status: 'open',
      status_label: 'Aberto',
      evidence: { provider_status: 'processed' },
      created_at: '2026-12-23T12:00:00+00:00',
      resolved_at: null,
    }
    expect(validPaymentIncident(incident)).toBe(true)
    expect(validPaymentIncident({ ...incident, status_label: 'Resolvido' })).toBe(false)

    const recovery = {
      order_id: ORDER_ID,
      operation_id: '11111111-1111-4111-8111-111111111111',
      state: 'pending_observation',
      attempt: null,
      retry_after_seconds: 120,
    }
    expect(validPaymentOperationRecovery(recovery)).toBe(true)
    expect(validPaymentOperationRecovery({ ...recovery, state: 'absence_confirmed', retry_after_seconds: 0 })).toBe(true)
    expect(validPaymentOperationRecovery({ ...recovery, state: 'attempt_found', attempt: SUMMARY, retry_after_seconds: 0 })).toBe(true)
    expect(validPaymentOperationRecovery({ ...recovery, state: 'attempt_found', attempt: null })).toBe(false)
    expect(validPaymentOperationRecovery({ ...recovery, attempt: SUMMARY })).toBe(false)
    expect(validPaymentOperationRecovery({ ...recovery, state: 'pending_observation', attempt: { ...SUMMARY, order_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc' } })).toBe(false)
    expect(validPaymentOperationRecovery({ ...recovery, state: 'unknown' })).toBe(false)
    expect(validPaymentOperationRecovery({ ...recovery, retry_after_seconds: -1 })).toBe(false)
    expect(validPaymentOperationRecovery({ ...recovery, extra: true })).toBe(false)
  })

  it('fetches options, config and attempt detail, and creates attempts with CSRF', async () => {
    const fetchMock = mockFetch(
      jsonResponse({ options: OPTIONS }),
      jsonResponse({
        provider: 'mercado_pago',
        enabled: true,
        environment: 'sandbox',
        public_key: 'TEST-public',
        settings_version: 1,
      }),
      jsonResponse({ attempt: SUMMARY, replayed: false }, 201),
      jsonResponse({ attempt: DETAIL }),
    )
    const options = await fetchPaymentOptions(ORDER_ID)
    expect(options.kind).toBe('ok')
    expect(options.options).toEqual(OPTIONS)
    const config = await fetchPaymentConfig()
    expect(config.config.public_key).toBe('TEST-public')
    const created = await createPaymentAttempt(ORDER_ID, {
      operation_id: '11111111-1111-4111-8111-111111111111',
      method: 'card',
      installments: 2,
      card_token: 'a'.repeat(32),
      payment_method_id: 'visa',
      settings_version: 1,
    })
    expect(created.kind).toBe('ok')
    expect(created.attempt).toEqual(SUMMARY)
    const detail = await fetchPaymentAttempt(ORDER_ID, ATTEMPT_ID)
    expect(detail.attempt).toEqual(DETAIL)
    const createCall = fetchMock.mock.calls.find(
      ([url]) => url === `/api/orders/${ORDER_ID}/payments/`,
    )
    const [createUrl, createOptions] = createCall
    expect(createUrl).toBe(`/api/orders/${ORDER_ID}/payments/`)
    expect(createOptions.method).toBe('POST')
    expect(createOptions.headers['X-CSRFToken']).toBe('csrf-token')
    expect(fetchMock.mock.calls.at(-1)[0]).toBe(
      `/api/orders/${ORDER_ID}/payments/${ATTEMPT_ID}/`,
    )
  })

  it('maps conflicts, options changes and safe provider failures', async () => {
    resetAuthApiForTests()
    mockFetch(jsonResponse({
      code: 'payment_options_changed',
      detail: 'changed',
      options: OPTIONS,
    }, 409))
    const changed = await createPaymentAttempt(ORDER_ID, {})
    expect(changed.kind).toBe('options_changed')
    expect(changed.options).toEqual(OPTIONS)

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'payment_options_changed', detail: 'changed', options: { bad: true } }, 409))
    expect((await createPaymentAttempt(ORDER_ID, {})).kind).toBe('invalid_response')

    const cases = [
      [jsonResponse({ code: 'payment_in_progress', detail: 'busy' }, 409), 'in_progress'],
      [jsonResponse({ code: 'payment_review_required', detail: 'review' }, 409), 'review_required'],
      [jsonResponse({ code: 'order_expired', detail: 'expired' }, 409), 'order_expired'],
      [jsonResponse({ code: 'order_already_paid', detail: 'paid' }, 409), 'order_paid'],
      [jsonResponse({ code: 'installment_interest_unverified', detail: 'no' }, 409), 'installment_interest_unverified'],
      [jsonResponse({ code: 'store_surcharge_disabled', detail: 'disabled' }, 409), 'store_surcharge_disabled'],
      [jsonResponse({ code: 'payment_rate_limited' }, 429), 'rate_limited'],
      [jsonResponse({ code: 'payment_provider_unavailable' }, 503), 'provider_unavailable'],
      [jsonResponse({ code: 'payment_not_found' }, 404), 'not_found'],
      [new Error('offline'), 'network'],
    ]
    for (const [response, kind] of cases) {
      resetAuthApiForTests()
      mockFetch(response)
      expect((await createPaymentAttempt(ORDER_ID, {})).kind).toBe(kind)
    }
  })

  it('handles management settings, attempts and incidents strictly', async () => {
    const settings = {
      id: 1,
      card_enabled: true,
      pix_enabled: true,
      pix_discount_percent: '0.0000',
      max_installments: 1,
      seller_absorbs_installments: true,
      store_surcharge_enabled: false,
      rates: [{ installments: 1, rate_percent: '0.0000' }],
      version: 2,
      created_at: '2026-12-23T12:00:00+00:00',
      updated_at: '2026-12-23T12:00:00+00:00',
    }
    const incident = {
      incident_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
      order_id: ORDER_ID,
      attempt_id: null,
      kind: 'late_approval',
      detail_code: 'order_expired',
      status: 'open',
      status_label: 'Aberto',
      evidence: {},
      created_at: '2026-12-23T12:00:00+00:00',
      resolved_at: null,
    }
    const fetchMock = mockFetch(
      jsonResponse({ settings }),
      jsonResponse({ settings: { ...settings, version: 3 } }),
      jsonResponse({
        count: 0,
        page: 1,
        page_size: 20,
        pages: 0,
        results: [],
      }),
      jsonResponse({
        count: 1,
        page: 1,
        page_size: 20,
        pages: 1,
        results: [incident],
      }),
    )
    const loaded = await fetchManagedPaymentSettings()
    expect(loaded.settings.version).toBe(2)
    const updated = await updateManagedPaymentSettings({ expected_version: 2, pix_enabled: true })
    expect(updated.settings.version).toBe(3)
    expect(fetchMock.mock.calls.at(-1)[1].method).toBe('PATCH')
    const attempts = await fetchManagedPaymentAttempts({ status: 'pending' })
    expect(attempts.kind).toBe('ok')
    const incidents = await fetchManagedPaymentIncidents({ status: 'open' })
    expect(incidents.results[0].kind).toBe('late_approval')

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'payment_settings_conflict' }, 409))
    expect((await updateManagedPaymentSettings({})).kind).toBe('settings_conflict')
  })

  it('fetches an operation recovery with strict validation and safe error mapping', async () => {
    const operationId = '11111111-1111-4111-8111-111111111111'
    const recovery = {
      order_id: ORDER_ID,
      operation_id: operationId,
      state: 'attempt_found',
      attempt: SUMMARY,
      retry_after_seconds: 0,
    }
    const fetchMock = mockFetch(jsonResponse({ recovery }))
    const result = await recoverPaymentOperation(ORDER_ID, operationId)
    expect(result.kind).toBe('ok')
    expect(result.recovery).toEqual(recovery)
    expect(fetchMock.mock.calls[0][0]).toBe(
      `/api/orders/${ORDER_ID}/payments/operations/${operationId}/`,
    )
    expect(fetchMock.mock.calls[0][1].method).toBe('GET')
    expect(fetchMock).toHaveBeenCalledTimes(1)

    resetAuthApiForTests()
    mockFetch(jsonResponse({ recovery: { ...recovery, extra: true } }))
    expect((await recoverPaymentOperation(ORDER_ID, operationId)).kind).toBe('invalid_response')

    resetAuthApiForTests()
    mockFetch(jsonResponse({ recovery: { ...recovery, state: 'attempt_found', attempt: null, retry_after_seconds: 0 } }))
    expect((await recoverPaymentOperation(ORDER_ID, operationId)).kind).toBe('invalid_response')

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'payment_rate_limited', detail: 'slow' }, 429))
    expect(await recoverPaymentOperation(ORDER_ID, operationId)).toMatchObject({
      kind: 'rate_limited',
      status: 429,
    })

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'payment_not_found' }, 404))
    expect((await recoverPaymentOperation(ORDER_ID, operationId)).kind).toBe('not_found')
  })

  it('returns not_sent when CSRF bootstrap fails before POST, but keeps post-dispatch failures ambiguous', async () => {
    const operationId = '11111111-1111-4111-8111-111111111111'
    const payload = {
      operation_id: operationId,
      method: 'pix',
      settings_version: 1,
    }

    resetAuthApiForTests()
    const offlineFetch = vi.fn().mockRejectedValueOnce(new Error('offline'))
    vi.stubGlobal('fetch', offlineFetch)
    const offline = await createPaymentAttempt(ORDER_ID, payload)
    expect(offline).toMatchObject({ kind: 'not_sent', reason: 'network', status: 0 })
    expect(offlineFetch).toHaveBeenCalledTimes(1)
    expect(offlineFetch.mock.calls[0][0]).toBe('/api/accounts/csrf/')
    expect(offlineFetch.mock.calls.some(([url]) => url === `/api/orders/${ORDER_ID}/payments/`)).toBe(false)

    resetAuthApiForTests()
    const csrfFailedFetch = vi.fn(async () => (
      jsonResponse({ code: 'csrf_failed', detail: 'expired' }, 403)
    ))
    vi.stubGlobal('fetch', csrfFailedFetch)
    const csrfFailed = await createPaymentAttempt(ORDER_ID, payload)
    expect(csrfFailed).toMatchObject({ kind: 'not_sent', reason: 'csrf' })
    expect(csrfFailedFetch).toHaveBeenCalledTimes(1)
    expect(csrfFailedFetch.mock.calls[0][0]).toBe('/api/accounts/csrf/')

    resetAuthApiForTests()
    const disabledFetch = vi.fn(async () => (
      jsonResponse({ code: 'authentication_api_disabled' }, 503)
    ))
    vi.stubGlobal('fetch', disabledFetch)
    const disabled = await createPaymentAttempt(ORDER_ID, payload)
    expect(disabled).toMatchObject({ kind: 'not_sent', reason: 'disabled' })
    expect(disabledFetch).toHaveBeenCalledTimes(1)

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'csrf_failed', detail: 'expired' }, 403))
    const dispatchedCsrf = await createPaymentAttempt(ORDER_ID, payload)
    expect(dispatchedCsrf.kind).toBe('csrf')
    expect(dispatchedCsrf.kind).not.toBe('not_sent')

    resetAuthApiForTests()
    mockFetch(new Error('connection reset'))
    const dispatched = await createPaymentAttempt(ORDER_ID, payload)
    expect(dispatched.kind).toBe('network')
    expect(dispatched.kind).not.toBe('not_sent')
  })
})
