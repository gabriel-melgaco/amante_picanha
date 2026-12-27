import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  addManagedOrderToMelhorEnvioCart,
  cancelManagedOrder,
  cancelOrder,
  createOrder,
  discardManagedOrderMelhorEnvioUncertain,
  fetchManagedOrder,
  fetchManagedOrders,
  fetchOrder,
  fetchOrders,
  generateManagedOrderMelhorEnvioLabel,
  printManagedOrderMelhorEnvioLabel,
  purchaseManagedOrderMelhorEnvio,
  syncManagedOrderMelhorEnvio,
  validManagedOrderDetail,
  validManagedOrderSummary,
  validOrderDetail,
  validOrderMelhorEnvio,
  validOrderSummary,
} from './orders.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const QUOTE_ID = '123e4567-e89b-12d3-a456-426614174000'

const SUMMARY = {
  order_id: ORDER_ID,
  status: 'awaiting_payment',
  status_label: 'Aguardando pagamento',
  fulfillment_method: 'carrier_delivery',
  subtotal: '100.00',
  shipping_amount: '20.00',
  total: '120.00',
  item_count: 1,
  created_at: '2026-12-21T22:00:00+00:00',
  reservation_expires_at: '2026-12-21T22:30:00+00:00',
  payment: null,
}

const SHIPPING_PROGRESS = {
  stage: 'label_generated',
  label: 'Etiqueta gerada — ainda não enviado',
  alert: '',
}

const MANAGEMENT_SUMMARY = {
  ...SUMMARY,
  status: 'paid',
  status_label: 'Pago',
  shipping_progress: SHIPPING_PROGRESS,
}

const PAYMENT = {
  attempt_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
  order_id: ORDER_ID,
  method: 'card',
  status: 'approved',
  status_label: 'Aprovado',
  installments: 3,
  base_amount: '100.00',
  rate_percent: '8.0000',
  surcharge_amount: '8.00',
  total_amount: '108.00',
  installment_amount: '36.00',
  environment: 'sandbox',
  settings_version: 2,
  provider_order_id: 'ORD01TEST',
  provider_transaction_id: 'PAY01TEST',
  failure_code: '',
  created_at: '2026-12-21T22:00:00+00:00',
  updated_at: '2026-12-21T22:00:00+00:00',
  approved_at: '2026-12-21T22:10:00+00:00',
  hold_expires_at: null,
  remote_expires_at: null,
  action_required_at: null,
}

const { item_count: orderItemCount, ...DETAIL_BASE } = SUMMARY
void orderItemCount
const DETAIL = {
  ...DETAIL_BASE,
  updated_at: '2026-12-21T22:00:00+00:00',
  effective_expires_at: DETAIL_BASE.reservation_expires_at,
  payment_review_required: false,
  paid_at: null,
  expired_at: null,
  cancelled_at: null,
  payment: null,
  buyer: {
    person_type: 'PF',
    document: '52998224725',
    full_name: 'Ana Silva',
    legal_name: '',
    trade_name: '',
    responsible_name: '',
    phone: '11912345678',
  },
  delivery_address: {
    label: 'Casa',
    postal_code: '01310100',
    street: 'Avenida Paulista',
    number: '1000',
    no_number: false,
    complement: '',
    district: 'Bela Vista',
    city: 'São Paulo',
    state: 'SP',
  },
  service: {
    service_external_id: 10,
    company_external_id: 1,
    service_name: 'PAC',
    company_name: 'Correios',
    custom_price: '20.00',
    original_price: '25.00',
    custom_delivery_time: 3,
    original_delivery_time: 5,
  },
  items: [{
    id: 1,
    kind: 'single',
    listing_id: 10,
    variant_id: 3,
    name: 'Faca',
    image: null,
    sku: 'FACA-1',
    variant_label: '9 polegadas',
    quantity: 1,
    unit_price: '100.00',
    total_price: '100.00',
    options: [],
    physical: {
      weight_kg: '1.250',
      length_cm: '25.00',
      width_cm: '10.00',
      height_cm: '5.00',
    },
    components: [],
  }],
  local_boxes: [{
    index: 0,
    box_id: 1,
    name: 'Caixa',
    inner_length_cm: '30.00',
    inner_width_cm: '20.00',
    inner_height_cm: '10.00',
    tare_weight_kg: '0.200',
    max_gross_weight_kg: '5.000',
    gross_weight_kg: '1.450',
    used_volume_cm3: '1250.00',
    units: [],
    insurance: '100.00',
  }],
  provider_packages: [],
  packages_link: {
    local_box_ids: [1],
    local_box_count: 1,
    provider_package_count: 0,
    insured_total: '100.00',
    provider_insured_total: '100.00',
    relation: 'total_insurance_matches_quoted_volumes',
  },
  packing_algorithm_version: 'v1',
  packing_settings_version: 0,
  timeline: [{ type: 'created', at: '2026-12-21T22:00:00+00:00' }],
}

const CANCELLED = {
  ...DETAIL,
  status: 'cancelled',
  status_label: 'Cancelado',
  cancelled_at: DETAIL.created_at,
  timeline: [
    ...DETAIL.timeline,
    { type: 'cancelled', at: DETAIL.created_at },
  ],
}

const MELHOR_ENVIO_SHIPMENT = {
  id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
  attempt: 1,
  volume_index: 0,
  status: 'pending',
  status_label: 'Pendente',
  remote_order_id: 'ME-API-1',
  protocol: 'PROTO-API-1',
  cart_price: '20.00',
  purchase_price: null,
  tracking_code: '',
  tracking_url: null,
  last_error_code: '',
  status_changed_at: null,
  created_at: DETAIL.created_at,
  updated_at: DETAIL.created_at,
}

const MELHOR_ENVIO = {
  version: 2,
  attempt: 1,
  invoice_key: '',
  price_mismatch: false,
  blocked_code: '',
  can_add_to_cart: false,
  can_purchase: true,
  can_generate: false,
  can_print: false,
  can_sync: true,
  can_discard_uncertain: false,
  shipments: [MELHOR_ENVIO_SHIPMENT],
}

const MANAGED_DETAIL = {
  ...DETAIL,
  melhor_envio: MELHOR_ENVIO,
}

const MANAGED_CANCELLED = {
  ...MANAGED_DETAIL,
  status: 'cancelled',
  status_label: 'Cancelado',
  cancelled_at: MANAGED_DETAIL.created_at,
  timeline: [
    ...MANAGED_DETAIL.timeline,
    { type: 'cancelled', at: MANAGED_DETAIL.created_at },
  ],
}

const QUOTE = {
  quote_id: QUOTE_ID,
  expires_at: '2026-12-21T22:15:00+00:00',
  subtotal: '100.00',
  options: [{
    service_id: 10,
    company_name: 'Correios',
    service_name: 'PAC',
    custom_price: '20.00',
    custom_delivery_time: 3,
    total_estimated: '120.00',
  }],
}

const CREATE_PAYLOAD = {
  quote_id: QUOTE_ID,
  service_id: 10,
  operation_id: '11111111-1111-4111-8111-111111111111',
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

describe('orders API contracts', () => {
  it('validates strict order summary and detail schemas', () => {
    expect(validOrderSummary(SUMMARY)).toBe(true)
    expect(validOrderSummary({ ...SUMMARY, buyer: DETAIL.buyer })).toBe(false)
    expect(validOrderSummary({ ...SUMMARY, total: '120.0' })).toBe(false)
    expect(validOrderSummary({ ...SUMMARY, status: 'paid' })).toBe(false)
    expect(validOrderSummary({
      ...SUMMARY,
      status: 'paid',
      status_label: 'Pago',
    })).toBe(true)
    expect(validOrderSummary({ ...SUMMARY, item_count: -1 })).toBe(false)
    expect(validOrderSummary({ ...SUMMARY, payment: PAYMENT })).toBe(true)
    expect(validOrderSummary({
      ...SUMMARY,
      payment: { ...PAYMENT, order_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc' },
    })).toBe(false)
    expect(validOrderSummary({
      ...SUMMARY,
      payment: { ...PAYMENT, total_amount: '109.00' },
    })).toBe(false)
    expect(validOrderSummary({ ...SUMMARY, payment: {} })).toBe(false)
    expect(validOrderSummary({ ...SUMMARY, payment: 'pix' })).toBe(false)

    expect(validOrderDetail(DETAIL)).toBe(true)
    expect(validOrderDetail({
      ...DETAIL,
      items: [{ ...DETAIL.items[0], image: { url: '/api/listings/faca/image/?v=1', width: 80, height: 80 } }],
    })).toBe(true)
    expect(validOrderDetail({
      ...DETAIL,
      items: [{ ...DETAIL.items[0], image: { url: 'https://example.com/image.png', width: 80, height: 80 } }],
    })).toBe(false)
    expect(validOrderDetail({ ...DETAIL, extra: true })).toBe(false)
    expect(validOrderDetail({ ...DETAIL, delivery_address: null })).toBe(false)
    expect(validOrderDetail({ ...DETAIL, buyer: { ...DETAIL.buyer, document: 1 } })).toBe(false)
    expect(validOrderDetail({ ...DETAIL, total: '121.00' })).toBe(false)
    expect(validOrderDetail({
      ...DETAIL,
      items: [{ ...DETAIL.items[0], total_price: '99.00' }],
    })).toBe(false)
    expect(validOrderDetail({
      ...DETAIL,
      status: 'paid',
      status_label: 'Pago',
      paid_at: DETAIL.created_at,
      timeline: [
        { type: 'created', at: DETAIL.created_at },
        { type: 'paid', at: DETAIL.created_at },
      ],
    })).toBe(true)
    expect(validOrderDetail({
      ...DETAIL,
      timeline: [{ type: 'paid', at: DETAIL.created_at }],
    })).toBe(false)
  })

  it('creates an order with CSRF and parses new and replay responses', async () => {
    const fetchMock = mockFetch(
      jsonResponse({ order: DETAIL, replayed: false }, 201),
      jsonResponse({ order: DETAIL, replayed: true }, 200),
    )
    const first = await createOrder(CREATE_PAYLOAD)
    expect(first).toEqual({
      kind: 'ok',
      status: 201,
      order: DETAIL,
      replayed: false,
    })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe('/api/orders/')
    expect(options.method).toBe('POST')
    expect(options.headers['X-CSRFToken']).toBe('csrf-token')
    expect(options.headers['Content-Type']).toBe('application/json')
    expect(JSON.parse(options.body)).toEqual(CREATE_PAYLOAD)

    resetAuthApiForTests()
    const replay = await createOrder(CREATE_PAYLOAD)
    expect(replay.kind).toBe('ok')
    expect(replay.status).toBe(200)
    expect(replay.replayed).toBe(true)
  })

  it('rejects 2xx order responses with invalid detail without treating them as success', async () => {
    for (const [status, body] of [
      [201, { order: { ...DETAIL, total: '121.00' }, replayed: false }],
      [200, { order: DETAIL }],
      [200, { order: DETAIL, replayed: 'true' }],
      [200, { order: DETAIL, replayed: true, extra: true }],
    ]) {
      resetAuthApiForTests()
      mockFetch(jsonResponse(body, status))
      expect(await createOrder(CREATE_PAYLOAD)).toEqual({
        kind: 'invalid_response',
        status,
      })
    }
  })

  it('returns validated replacement quote on shipping_quote_changed', async () => {
    resetAuthApiForTests()
    mockFetch(jsonResponse({
      code: 'shipping_quote_changed',
      detail: 'changed',
      quote: QUOTE,
    }, 409))
    const result = await createOrder(CREATE_PAYLOAD)
    expect(result.kind).toBe('quote_changed')
    expect(result.quote).toEqual(QUOTE)

    resetAuthApiForTests()
    mockFetch(jsonResponse({
      code: 'shipping_quote_changed',
      detail: 'changed',
      quote: { ...QUOTE, extra: true },
    }, 409))
    expect((await createOrder(CREATE_PAYLOAD)).kind).toBe('invalid_response')
  })

  it('maps order creation, provider, auth and uncertain failures', async () => {
    const cases = [
      [jsonResponse({ code: 'authentication_required' }, 401), 'anonymous'],
      [jsonResponse({ code: 'email_verification_required' }, 403), 'verification_required'],
      [jsonResponse({ code: 'account_inactive' }, 403), 'inactive'],
      [jsonResponse({ code: 'csrf_failed' }, 403), 'csrf'],
      [jsonResponse({ code: 'profile_required' }, 409), 'profile_required'],
      [jsonResponse({ code: 'profile_incomplete' }, 409), 'profile_incomplete'],
      [jsonResponse({ code: 'address_incomplete' }, 409), 'address_incomplete'],
      [jsonResponse({ code: 'shipping_quote_item_unavailable' }, 409), 'item_unavailable'],
      [jsonResponse({ code: 'shipping_quote_packing_unavailable' }, 409), 'packing_unavailable'],
      [jsonResponse({ code: 'shipping_quote_no_options' }, 409), 'no_options'],
      [jsonResponse({ code: 'shipping_quote_origin_unavailable' }, 409), 'origin_unavailable'],
      [jsonResponse({ code: 'shipping_quote_option_unavailable' }, 409), 'option_unavailable'],
      [jsonResponse({ code: 'shipping_quote_expired' }, 409), 'quote_expired'],
      [jsonResponse({ code: 'order_operation_conflict' }, 409), 'operation_conflict'],
      [jsonResponse({ code: 'order_operation_in_progress' }, 409), 'operation_in_progress'],
      [jsonResponse({ code: 'order_amount_unavailable' }, 409), 'amount_unavailable'],
      [jsonResponse({ code: 'melhor_envio_reauthorization_required' }, 409), 'reauthorization_required'],
      [jsonResponse({ code: 'melhor_envio_provider_timeout' }, 504), 'provider_timeout'],
      [jsonResponse({ code: 'melhor_envio_provider_unavailable' }, 502), 'provider_unavailable'],
      [jsonResponse({ code: 'melhor_envio_provider_server_error' }, 502), 'provider_unavailable'],
      [jsonResponse({ code: 'melhor_envio_invalid_response' }, 502), 'provider_invalid_response'],
      [jsonResponse({ code: 'melhor_envio_rate_limited' }, 503), 'rate_limited'],
      [jsonResponse({ code: 'melhor_envio_disabled' }, 503), 'disabled'],
      [jsonResponse({ code: 'melhor_envio_not_configured' }, 503), 'not_configured'],
      [jsonResponse({ code: 'validation_error', fields: { quote_id: ['bad'] } }, 400), 'validation'],
      [jsonResponse({ code: 'payload_too_large' }, 413), 'too_large'],
      [jsonResponse({ code: 'invalid_json' }, 400), 'invalid'],
      [jsonResponse({ detail: 'boom' }, 500), 'server'],
      [new Error('offline'), 'network'],
    ]
    for (const [response, kind] of cases) {
      resetAuthApiForTests()
      mockFetch(response)
      const result = await createOrder(CREATE_PAYLOAD)
      expect(result.kind, JSON.stringify(response)).toBe(kind)
    }
  })

  it('lists, reads and cancels owned orders with pagination', async () => {
    const fetchMock = mockFetch(
      jsonResponse({
        count: 1,
        page: 1,
        page_size: 10,
        pages: 1,
        results: [SUMMARY],
      }),
      jsonResponse({ order: DETAIL }),
      jsonResponse({ order: CANCELLED }),
    )
    const list = await fetchOrders({ page: 1, pageSize: 10 })
    expect(list).toEqual({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 10,
      pages: 1,
      results: [SUMMARY],
    })
    expect(fetchMock.mock.calls[0][0]).toBe('/api/orders/?page=1&page_size=10')

    const detail = await fetchOrder(ORDER_ID)
    expect(detail.order).toEqual(DETAIL)
    expect(fetchMock.mock.calls[1][0]).toBe(`/api/orders/${ORDER_ID}/`)

    const cancelled = await cancelOrder(ORDER_ID)
    expect(cancelled.order.status).toBe('cancelled')
    expect(fetchMock.mock.calls.at(-1)[0]).toBe(`/api/orders/${ORDER_ID}/cancel/`)
    expect(fetchMock.mock.calls.at(-1)[1].method).toBe('POST')
    expect(fetchMock.mock.calls.at(-1)[1].headers['X-CSRFToken']).toBe('csrf-token')
  })

  it('rejects malformed list/detail responses and returns safe not_found', async () => {
    mockFetch(
      jsonResponse({ count: 1, page: 1, page_size: 10, pages: 1, results: [{ ...SUMMARY, total: '1' }] }),
      jsonResponse({ order: { ...DETAIL, extra: true } }),
      jsonResponse({ code: 'order_not_found' }, 404),
    )
    expect((await fetchOrders()).kind).toBe('invalid_response')
    expect((await fetchOrder(ORDER_ID)).kind).toBe('invalid_response')
    expect((await fetchOrder(ORDER_ID)).kind).toBe('not_found')
  })

  it('calls admin list with filters and admin detail/cancel', async () => {
    const fetchMock = mockFetch(
      jsonResponse({ count: 0, page: 1, page_size: 20, pages: 0, results: [] }),
      jsonResponse({ order: MANAGED_DETAIL }),
      jsonResponse({ order: MANAGED_CANCELLED }),
    )
    const list = await fetchManagedOrders({
      page: 2,
      pageSize: 20,
      status: 'expired',
      shipping: 'label_generated',
      createdFrom: '2026-12-01',
      createdTo: '2026-12-21',
    })
    expect(list.kind).toBe('ok')
    const url = fetchMock.mock.calls[0][0]
    expect(url).toContain('/api/management/orders/?')
    expect(url).toContain('page=2')
    expect(url).toContain('status=expired')
    expect(url).toContain('shipping=label_generated')
    expect(url).toContain('created_from=2026-12-01')
    expect(url).toContain('created_to=2026-12-21')

    expect((await fetchManagedOrder(ORDER_ID)).order).toEqual(MANAGED_DETAIL)
    expect(fetchMock.mock.calls[1][0]).toBe(
      `/api/management/orders/${ORDER_ID}/`,
    )
    expect((await cancelManagedOrder(ORDER_ID)).order.status).toBe('cancelled')
    expect(fetchMock.mock.calls.at(-1)[0]).toBe(
      `/api/management/orders/${ORDER_ID}/cancel/`,
    )
  })

  it('validates strict management shipping progress summaries', () => {
    expect(validManagedOrderSummary(MANAGEMENT_SUMMARY)).toBe(true)
    expect(validOrderSummary(MANAGEMENT_SUMMARY)).toBe(false)
    expect(validManagedOrderSummary(SUMMARY)).toBe(false)
    expect(validManagedOrderSummary({
      ...MANAGEMENT_SUMMARY,
      shipping_progress: { ...SHIPPING_PROGRESS, extra: true },
    })).toBe(false)
    expect(validManagedOrderSummary({
      ...MANAGEMENT_SUMMARY,
      shipping_progress: { ...SHIPPING_PROGRESS, stage: 'unknown' },
    })).toBe(false)
    expect(validManagedOrderSummary({
      ...MANAGEMENT_SUMMARY,
      shipping_progress: { ...SHIPPING_PROGRESS, label: 'Enviado' },
    })).toBe(false)
    expect(validManagedOrderSummary({
      ...MANAGEMENT_SUMMARY,
      shipping_progress: { ...SHIPPING_PROGRESS, alert: 1 },
    })).toBe(false)
    expect(validManagedOrderSummary({
      ...MANAGEMENT_SUMMARY,
      shipping_progress: {
        stage: 'attention',
        label: 'Atenção no envio',
        alert: 'Falha no carrinho',
      },
    })).toBe(true)
  })

  it('parses strict management summaries and rejects malformed shipping progress', async () => {
    resetAuthApiForTests()
    mockFetch(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [MANAGEMENT_SUMMARY],
    }))
    const list = await fetchManagedOrders()
    expect(list.kind).toBe('ok')
    expect(list.results).toEqual([MANAGEMENT_SUMMARY])

    resetAuthApiForTests()
    mockFetch(jsonResponse({
      count: 1,
      page: 1,
      page_size: 20,
      pages: 1,
      results: [{ ...MANAGEMENT_SUMMARY, shipping_progress: { stage: 'posted' } }],
    }))
    expect(await fetchManagedOrders()).toEqual({
      kind: 'invalid_response',
      status: 200,
    })
  })

  it('validates melhor_envio summary and shipments strictly', () => {
    expect(validOrderMelhorEnvio(MELHOR_ENVIO)).toBe(true)
    expect(validManagedOrderDetail(MANAGED_DETAIL)).toBe(true)
    expect(validManagedOrderDetail(DETAIL)).toBe(false)
    expect(validOrderDetail(DETAIL)).toBe(true)
    expect(validOrderDetail(MANAGED_DETAIL)).toBe(false)

    const withSummary = patch => validOrderMelhorEnvio({
      ...MELHOR_ENVIO,
      ...patch,
    })
    expect(withSummary({ extra: true })).toBe(false)
    const { can_sync: unusedCanSync, ...missingField } = MELHOR_ENVIO
    void unusedCanSync
    expect(validOrderMelhorEnvio(missingField)).toBe(false)
    expect(withSummary({ price_mismatch: 'false' })).toBe(false)
    expect(withSummary({ can_print: 1 })).toBe(false)
    expect(withSummary({ version: -1 })).toBe(false)
    expect(withSummary({ attempt: 0 })).toBe(false)
    expect(withSummary({ invoice_key: 'abc' })).toBe(false)
    expect(withSummary({
      invoice_key: '1'.repeat(44),
    })).toBe(true)
    expect(withSummary({ blocked_code: 'x'.repeat(65) })).toBe(false)
    expect(withSummary({ shipments: 'none' })).toBe(false)

    const withShipment = patch => validOrderMelhorEnvio({
      ...MELHOR_ENVIO,
      shipments: [{ ...MELHOR_ENVIO_SHIPMENT, ...patch }],
    })
    expect(withShipment({ extra: true })).toBe(false)
    const {
      tracking_code: unusedTrackingCode,
      ...missingShipmentField
    } = MELHOR_ENVIO_SHIPMENT
    void unusedTrackingCode
    expect(validOrderMelhorEnvio({
      ...MELHOR_ENVIO,
      shipments: [missingShipmentField],
    })).toBe(false)
    expect(withShipment({ id: 'not-a-uuid' })).toBe(false)
    expect(withShipment({ status: 'unknown' })).toBe(false)
    expect(withShipment({ status_label: 'Outro' })).toBe(false)
    expect(withShipment({ attempt: 2 })).toBe(false)
    expect(withShipment({ volume_index: -1 })).toBe(false)
    expect(withShipment({ cart_price: '20.0' })).toBe(false)
    expect(withShipment({ purchase_price: '-1.00' })).toBe(false)
    expect(withShipment({ purchase_price: '21.50' })).toBe(true)
    expect(withShipment({ tracking_url: 'javascript:alert(1)' })).toBe(false)
    expect(withShipment({
      tracking_url: 'https://user:pass@example.com/x',
    })).toBe(false)
    expect(withShipment({ tracking_url: 'ftp://example.com/x' })).toBe(false)
    expect(withShipment({
      tracking_url: 'https://rastreio.example.com/AB123BR',
    })).toBe(true)
    expect(withShipment({
      status: 'delivered',
      status_label: 'Entregue',
    })).toBe(true)
    expect(withShipment({ created_at: 'not-a-date' })).toBe(false)
    expect(withShipment({ updated_at: '2026-12-21 22:00:00' })).toBe(false)
    expect(withShipment({ status_changed_at: 'invalid' })).toBe(false)
    expect(withShipment({
      status_changed_at: MELHOR_ENVIO_SHIPMENT.created_at,
    })).toBe(true)
    expect(withShipment({ remote_order_id: null })).toBe(false)
    expect(withShipment({ remote_order_id: '' })).toBe(true)
    expect(validOrderMelhorEnvio({
      ...MELHOR_ENVIO,
      shipments: [
        MELHOR_ENVIO_SHIPMENT,
        {
          ...MELHOR_ENVIO_SHIPMENT,
          id: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
          volume_index: 0,
        },
      ],
    })).toBe(false)
  })

  it('posts management shipment actions with CSRF and parses updated order', async () => {
    const invoiceKey = '1'.repeat(44)
    const cases = [
      [
        'cart default',
        () => addManagedOrderToMelhorEnvioCart(ORDER_ID),
        `/api/management/orders/${ORDER_ID}/melhor-envio/cart/`,
        { invoice_key: '' },
        jsonResponse({ order: MANAGED_DETAIL }),
        result => expect(result).toEqual({
          kind: 'ok',
          status: 200,
          order: MANAGED_DETAIL,
        }),
      ],
      [
        'cart invoice',
        () => addManagedOrderToMelhorEnvioCart(ORDER_ID, { invoiceKey }),
        `/api/management/orders/${ORDER_ID}/melhor-envio/cart/`,
        { invoice_key: invoiceKey },
        jsonResponse({ order: MANAGED_DETAIL }),
        result => expect(result.order).toEqual(MANAGED_DETAIL),
      ],
      [
        'discard',
        () => discardManagedOrderMelhorEnvioUncertain(ORDER_ID),
        `/api/management/orders/${ORDER_ID}/melhor-envio/discard-uncertain/`,
        { confirm: true },
        jsonResponse({ order: MANAGED_DETAIL }),
        result => expect(result.kind).toBe('ok'),
      ],
      [
        'purchase',
        () => purchaseManagedOrderMelhorEnvio(ORDER_ID),
        `/api/management/orders/${ORDER_ID}/melhor-envio/purchase/`,
        { confirm: true },
        jsonResponse({ order: MANAGED_DETAIL }),
        result => expect(result.kind).toBe('ok'),
      ],
      [
        'generate',
        () => generateManagedOrderMelhorEnvioLabel(ORDER_ID),
        `/api/management/orders/${ORDER_ID}/melhor-envio/generate/`,
        {},
        jsonResponse({ order: MANAGED_DETAIL }),
        result => expect(result.kind).toBe('ok'),
      ],
      [
        'sync',
        () => syncManagedOrderMelhorEnvio(ORDER_ID),
        `/api/management/orders/${ORDER_ID}/melhor-envio/sync/`,
        {},
        jsonResponse({ order: MANAGED_DETAIL }),
        result => expect(result.kind).toBe('ok'),
      ],
      [
        'print',
        () => printManagedOrderMelhorEnvioLabel(ORDER_ID),
        `/api/management/orders/${ORDER_ID}/melhor-envio/print/`,
        {},
        jsonResponse({
          url: 'https://sandbox.melhorenvio.com.br/etiqueta/abc',
        }),
        result => expect(result).toEqual({
          kind: 'ok',
          status: 200,
          url: 'https://sandbox.melhorenvio.com.br/etiqueta/abc',
        }),
      ],
    ]
    for (const [name, call, expectedUrl, expectedBody, response, check] of cases) {
      resetAuthApiForTests()
      const fetchMock = mockFetch(response)
      const result = await call()
      check(result)
      const [csrfUrl] = fetchMock.mock.calls[0]
      expect(csrfUrl, name).toBe('/api/accounts/csrf/')
      const [url, options] = fetchMock.mock.calls.at(-1)
      expect(url, name).toBe(expectedUrl)
      expect(options.method, name).toBe('POST')
      expect(options.headers['X-CSRFToken'], name).toBe('csrf-token')
      expect(options.headers['Content-Type'], name).toBe('application/json')
      expect(JSON.parse(options.body), name).toEqual(expectedBody)
    }
  })

  it('rejects malformed shipment action responses as invalid_response', async () => {
    const invalidOrders = [
      jsonResponse({ order: DETAIL }),
      jsonResponse({ order: { ...MANAGED_DETAIL, extra: true } }),
      jsonResponse({ order: MANAGED_DETAIL, extra: true }),
      jsonResponse({}),
    ]
    const orderCalls = [
      () => addManagedOrderToMelhorEnvioCart(ORDER_ID),
      () => discardManagedOrderMelhorEnvioUncertain(ORDER_ID),
      () => purchaseManagedOrderMelhorEnvio(ORDER_ID),
      () => generateManagedOrderMelhorEnvioLabel(ORDER_ID),
      () => syncManagedOrderMelhorEnvio(ORDER_ID),
    ]
    for (const call of orderCalls) {
      for (const response of invalidOrders) {
        resetAuthApiForTests()
        mockFetch(jsonResponse(await response.json(), response.status))
        expect(await call()).toEqual({
          kind: 'invalid_response',
          status: 200,
        })
      }
    }

    const invalidPrintBodies = [
      {},
      { url: 'javascript:alert(1)' },
      { url: 'https://evil.example/etiqueta/abc' },
      { url: 'https://user:pass@sandbox.melhorenvio.com.br/etiqueta/abc' },
      { url: 'https://sandbox.melhorenvio.com.br/etiqueta/abc', extra: true },
      { url: 123 },
    ]
    for (const body of invalidPrintBodies) {
      resetAuthApiForTests()
      mockFetch(jsonResponse(body))
      expect(await printManagedOrderMelhorEnvioLabel(ORDER_ID)).toEqual({
        kind: 'invalid_response',
        status: 200,
      })
    }
  })

  it('maps shipment action failures like admin cancel', async () => {
    const cases = [
      [jsonResponse({ code: 'authentication_required' }, 401), 'anonymous'],
      [jsonResponse({ code: 'csrf_failed' }, 403), 'csrf'],
      [jsonResponse({ code: 'admin_access_denied' }, 403), 'denied'],
      [jsonResponse({ code: 'payment_review_required' }, 409), 'review_required'],
      [jsonResponse({ code: 'melhor_envio_reauthorization_required' }, 409), 'reauthorization_required'],
      [jsonResponse({ code: 'melhor_envio_order_not_paid' }, 409), 'order_not_paid'],
      [jsonResponse({ code: 'melhor_envio_origin_incomplete' }, 409), 'origin_incomplete'],
      [jsonResponse({ code: 'melhor_envio_cart_uncertain' }, 409), 'cart_uncertain'],
      [jsonResponse({ code: 'melhor_envio_purchase_uncertain' }, 409), 'purchase_uncertain'],
      [jsonResponse({ code: 'melhor_envio_generate_uncertain' }, 409), 'generate_uncertain'],
      [jsonResponse({ code: 'melhor_envio_print_not_ready' }, 409), 'print_not_ready'],
      [jsonResponse({
        code: 'validation_error',
        detail: 'Dados inválidos.',
        fields: { invoice_key: ['Informe uma chave de NF-e com 44 dígitos.'] },
      }, 400), 'validation'],
      [jsonResponse({ code: 'order_operation_in_progress', retry_after: 3 }, 409), 'operation_in_progress'],
      [jsonResponse({ code: 'melhor_envio_provider_timeout' }, 504), 'provider_timeout'],
    ]
    for (const [response, kind] of cases) {
      resetAuthApiForTests()
      mockFetch(response)
      const result = await addManagedOrderToMelhorEnvioCart(ORDER_ID)
      expect(result.kind, JSON.stringify(response)).toBe(kind)
      expect(result.detail).toBeDefined()
      expect(result.code).toBeTruthy()
    }

    resetAuthApiForTests()
    mockFetch(jsonResponse({
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: { invoice_key: ['bad'] },
    }, 400))
    const validation = await addManagedOrderToMelhorEnvioCart(ORDER_ID)
    expect(validation.fields).toEqual({ invoice_key: ['bad'] })

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'order_operation_in_progress', retry_after: 3 }, 409))
    expect((await syncManagedOrderMelhorEnvio(ORDER_ID)).retryAfter).toBe(3)

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'melhor_envio_cart_uncertain' }, 409))
    const uncertain = await discardManagedOrderMelhorEnvioUncertain(ORDER_ID)
    expect(uncertain).toMatchObject({
      kind: 'cart_uncertain',
      status: 409,
      code: 'melhor_envio_cart_uncertain',
    })

    resetAuthApiForTests()
    mockFetch(jsonResponse({ code: 'melhor_envio_print_not_ready' }, 409))
    const printFailure = await printManagedOrderMelhorEnvioLabel(ORDER_ID)
    expect(printFailure).toMatchObject({
      kind: 'print_not_ready',
      code: 'melhor_envio_print_not_ready',
    })
  })
})
