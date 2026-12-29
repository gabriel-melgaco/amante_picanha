import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import OrderDetail from './OrderDetail.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({ useAuth: () => auth }))
vi.mock('../api/orders.js', () => ({
  fetchOrder: vi.fn(),
  cancelOrder: vi.fn(),
  fetchOrders: vi.fn(),
  createOrder: vi.fn(),
  fetchManagedOrders: vi.fn(),
  fetchManagedOrder: vi.fn(),
  cancelManagedOrder: vi.fn(),
}))

vi.mock('../api/payments.js', () => ({
  fetchPaymentOptions: vi.fn(),
  fetchPaymentConfig: vi.fn(),
  fetchPaymentAttempt: vi.fn(),
  recoverPaymentOperation: vi.fn(),
  createPaymentAttempt: vi.fn(),
  newPaymentOperationId: vi.fn(() => '11111111-1111-4111-8111-111111111111'),
}))

import { cancelOrder, fetchOrder } from '../api/orders.js'
import {
  createPaymentAttempt,
  fetchPaymentAttempt,
  fetchPaymentConfig,
  fetchPaymentOptions,
  newPaymentOperationId,
} from '../api/payments.js'

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'

function disabledOptions(overrides = {}) {
  return {
    order_id: ORDER_ID,
    settings_version: 0,
    base_amount: '120.00',
    provider_ready: false,
    pix: {
      enabled: false,
      amount: '120.00',
      discount_percent: '0.0000',
      expires_minutes: 30,
      reason: 'payment_provider_disabled',
    },
    card: {
      enabled: false,
      max_installments: 0,
      seller_absorbs_installments: false,
      store_surcharge_enabled: false,
      installments: [],
      blocked_installments: [],
      reason: 'payment_provider_disabled',
    },
    ...overrides,
  }
}

function order(overrides = {}) {
  return {
    order_id: ORDER_ID,
    status: 'awaiting_payment',
    status_label: 'Aguardando pagamento',
    fulfillment_method: 'carrier_delivery',
    subtotal: '100.00',
    shipping_amount: '20.00',
    total: '120.00',
    created_at: '2026-12-21T22:00:00+00:00',
    updated_at: '2026-12-21T22:00:00+00:00',
    reservation_expires_at: '2026-12-21T22:30:00+00:00',
    effective_expires_at: '2026-12-21T22:30:00+00:00',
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
    items: [
      {
        id: 1,
        kind: 'single',
        listing_id: 10,
        variant_id: 3,
        name: 'Faca do Chef',
        sku: 'FACA-1',
        variant_label: '9 polegadas',
        quantity: 1,
        unit_price: '100.00',
        total_price: '100.00',
        options: [{
          option_id: 1,
          name: 'Tamanho',
          kind: 'single_choice',
          required: true,
          choice_id: 2,
          choice_label: 'P',
        }],
        physical: {
          weight_kg: '1.250',
          length_cm: '25.00',
          width_cm: '10.00',
          height_cm: '5.00',
        },
        components: [],
      },
    ],
    local_boxes: [],
    provider_packages: [],
    packages_link: {
      local_box_ids: [],
      local_box_count: 0,
      provider_package_count: 0,
      insured_total: '100.00',
      provider_insured_total: '100.00',
      relation: 'total_insurance_matches_quoted_volumes',
    },
    packing_algorithm_version: 'v1',
    packing_settings_version: 0,
    timeline: [
      { type: 'created', at: '2026-12-21T22:00:00+00:00' },
    ],
    ...overrides,
  }
}

function enabledOptions(overrides = {}) {
  return {
    order_id: ORDER_ID,
    settings_version: 2,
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
    ...overrides,
  }
}

function attemptSummary(overrides = {}) {
  return {
    attempt_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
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
    settings_version: 2,
    provider_order_id: 'ORD01TEST',
    provider_transaction_id: 'PAY01TEST',
    failure_code: '',
    created_at: '2026-12-23T12:00:00+00:00',
    updated_at: '2026-12-23T12:00:00+00:00',
    approved_at: null,
    hold_expires_at: '2026-12-23T12:30:00+00:00',
    remote_expires_at: '2026-12-23T12:30:00+00:00',
    action_required_at: null,
    ...overrides,
  }
}

function attemptDetail(overrides = {}) {
  return {
    ...attemptSummary(),
    sync_error: '',
    pix: null,
    three_ds: null,
    ...overrides,
  }
}

function paidOrder() {
  return order({
    status: 'paid',
    status_label: 'Pago',
    paid_at: '2026-12-21T22:10:00+00:00',
    payment: attemptSummary({
      status: 'approved',
      status_label: 'Aprovado',
      approved_at: '2026-12-21T22:10:00+00:00',
    }),
    timeline: [
      { type: 'created', at: '2026-12-21T22:00:00+00:00' },
      { type: 'paid', at: '2026-12-21T22:10:00+00:00' },
    ],
  })
}

function cancelledOrder() {
  return order({
    status: 'cancelled',
    status_label: 'Cancelado',
    cancelled_at: '2026-12-21T22:05:00+00:00',
    timeline: [
      { type: 'created', at: '2026-12-21T22:00:00+00:00' },
      { type: 'cancelled', at: '2026-12-21T22:05:00+00:00' },
    ],
  })
}

function renderDetail() {
  return render(
    <MemoryRouter initialEntries={[`/account/orders/${ORDER_ID}`]}>
      <Routes>
        <Route path="/account/orders/:orderId" element={<OrderDetail />} />
        <Route path="/account/orders" element={<p>Lista de pedidos</p>} />
        <Route path="/account/login" element={<p>Tela de login</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'ana@example.invalid', display_name: 'Ana' },
    verificationRequired: false,
    refresh: vi.fn(),
  }
  fetchPaymentOptions.mockResolvedValue({
    kind: 'ok',
    status: 200,
    options: disabledOptions(),
  })
  fetchPaymentConfig.mockResolvedValue({
    kind: 'ok',
    status: 200,
    config: {
      provider: 'mercado_pago',
      enabled: false,
      environment: 'sandbox',
      public_key: null,
      settings_version: 0,
    },
  })
  fetchPaymentAttempt.mockResolvedValue({ kind: 'not_found', status: 404 })
})

describe('Detalhe do pedido', () => {
  it('shows awaiting payment notice, snapshots, items, options and totals without payment action', async () => {
    fetchOrder.mockResolvedValue({ kind: 'ok', status: 200, order: order() })
    renderDetail()

    expect(await screen.findByText('Pedido criado; ainda não pago.')).toBeInTheDocument()
    expect(screen.getAllByText('Aguardando pagamento').length).toBeGreaterThan(0)
    expect(screen.getByText('Faca do Chef')).toBeInTheDocument()
    expect(screen.getByText(/Tamanho: P/)).toBeInTheDocument()
    expect(screen.getByText(/Avenida Paulista, 1000/)).toBeInTheDocument()
    expect(screen.getByText(/Correios — PAC/)).toBeInTheDocument()
    expect(screen.getAllByText(/R\$\s*120,00/).length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: 'Voltar a Meus pedidos' })).toHaveAttribute(
      'href',
      '/account/orders',
    )
    expect(screen.queryByRole('button', { name: /pagar|pagamento/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /pagar|pagamento/i })).not.toBeInTheDocument()
    expect(await screen.findByText(/O pagamento ainda não está disponível/)).toBeInTheDocument()
  })

  it('cancels an awaiting order and updates the visible status', async () => {
    fetchOrder.mockResolvedValue({ kind: 'ok', status: 200, order: order() })
    cancelOrder.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: cancelledOrder(),
    })
    const user = userEvent.setup()
    renderDetail()
    await screen.findByText('Pedido criado; ainda não pago.')

    await user.click(screen.getByRole('button', { name: 'Cancelar pedido' }))
    await waitFor(() => expect(cancelOrder).toHaveBeenCalledWith(ORDER_ID, expect.anything()))
    expect(await screen.findByText('Cancelado')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancelar pedido' })).not.toBeInTheDocument()
    expect(screen.queryByText('Pedido criado; ainda não pago.')).not.toBeInTheDocument()
  })

  it('does not claim no charge when payment availability cannot be read and an attempt exists', async () => {
    const pending = attemptSummary()
    fetchOrder.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: order({ payment: pending }),
    })
    fetchPaymentOptions.mockResolvedValue({ kind: 'network', status: 0 })
    renderDetail()

    expect(
      await screen.findByText(/Não foi possível confirmar a disponibilidade do pagamento agora/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Nenhum valor foi cobrado/)).not.toBeInTheDocument()
    expect(screen.queryByText(/O pagamento ainda não está disponível/)).not.toBeInTheDocument()
  })

  it('keeps order content on cancel failure and shows a safe retry', async () => {
    fetchOrder.mockResolvedValue({ kind: 'ok', status: 200, order: order() })
    cancelOrder.mockResolvedValueOnce({ kind: 'network', status: 0 })
    renderDetail()
    await screen.findByText('Pedido criado; ainda não pago.')

    await userEvent.setup().click(screen.getByRole('button', { name: 'Cancelar pedido' }))
    expect(
      await screen.findByText(/Não foi possível cancelar o pedido/),
    ).toBeInTheDocument()
    expect(screen.getByText('Faca do Chef')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancelar pedido' })).toBeEnabled()
  })

  it('shows payment method and installment terms for a paid order', async () => {
    const paid = paidOrder()
    paid.payment = {
      ...paid.payment,
      method: 'card',
      installments: 3,
      rate_percent: '8.0000',
      surcharge_amount: '8.00',
      total_amount: '128.00',
      installment_amount: '42.67',
    }
    fetchOrder.mockResolvedValue({ kind: 'ok', status: 200, order: paid })
    renderDetail()

    expect(await screen.findByRole('heading', { name: 'Pagamento' })).toBeInTheDocument()
    expect(screen.getByText('Cartão de crédito parcelado em 3x')).toBeInTheDocument()
    expect(screen.getByText('Parcelas').parentElement).toHaveTextContent('3x de R$ 42,67')
    expect(screen.getByText('Status').parentElement).toHaveTextContent('Aprovado')
    expect(screen.getByText('Total cobrado').parentElement).toHaveTextContent('R$ 128,00')
  })

  it('creates Pix, shows QR only after persistence, and waits for verified approval', async () => {
    const user = userEvent.setup()
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const pendingSummary = attemptSummary()
    const pendingDetail = attemptDetail({
      pix: {
        qr_code: '000201pix-code',
        qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
        ticket_url: 'https://www.mercadopago.com.br/ticket',
      },
    })
    const approvedDetail = attemptDetail({
      status: 'approved',
      status_label: 'Aprovado',
      approved_at: '2026-12-21T22:10:00+00:00',
    })
    fetchOrder
      .mockResolvedValueOnce({ kind: 'ok', status: 200, order: order() })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, order: paidOrder() })
    fetchPaymentOptions.mockResolvedValue({
      kind: 'ok',
      status: 200,
      options: enabledOptions(),
    })
    createPaymentAttempt.mockResolvedValue({
      kind: 'ok',
      status: 201,
      attempt: pendingSummary,
      replayed: false,
    })
    fetchPaymentAttempt
      .mockResolvedValueOnce({ kind: 'ok', status: 200, attempt: pendingDetail })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, attempt: approvedDetail })
    renderDetail()

    expect(await screen.findByRole('tab', { name: 'Pix' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Cartão de crédito' })).toBeInTheDocument()
    expect(screen.queryByText(/O pagamento ainda não está disponível/)).not.toBeInTheDocument()
    expect(await screen.findByText(/Escolha o meio de pagamento/)).toBeInTheDocument()
    expect(newPaymentOperationId).toBeDefined()

    await user.click(screen.getByRole('button', { name: 'Gerar QR Code Pix' }))
    await waitFor(() => {
      expect(createPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        {
          operation_id: '11111111-1111-4111-8111-111111111111',
          method: 'pix',
          settings_version: 2,
        },
      )
    })
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
    expect(screen.getByDisplayValue('000201pix-code')).toBeInTheDocument()
    expect(screen.getByText(/Aguardando pagamento\./)).toBeInTheDocument()
    expect(screen.queryByText('Pagamento confirmado.')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Verificar pagamento' }))
    await waitFor(() => expect(fetchOrder).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('Pago')).toBeInTheDocument()
    expect(screen.getAllByText(/Pagamento confirmado/).length).toBeGreaterThan(0)
    expect(scrollTo).toHaveBeenCalledWith({ top: 0 })
    scrollTo.mockRestore()
  })

  it('shows server installment totals, requires acknowledgment, and submits only tokenized fields', async () => {
    const user = userEvent.setup()
    const created = []
    let brickSettings = null
    class FakeMercadoPago {
      constructor(publicKey) {
        created.push({ publicKey })
      }

      bricks() {
        return {
          create: vi.fn(async (brick, container, settings) => {
            brickSettings = settings
            settings.callbacks.onReady()
            return { unmount: vi.fn() }
          }),
        }
      }
    }
    window.MercadoPago = FakeMercadoPago
    const approvedSummary = attemptSummary({
      method: 'card',
      status: 'approved',
      status_label: 'Aprovado',
      installments: 2,
      rate_percent: '5.0000',
      surcharge_amount: '6.00',
      total_amount: '126.00',
      installment_amount: '63.00',
      approved_at: '2026-12-21T22:10:00+00:00',
    })
    fetchOrder
      .mockResolvedValueOnce({ kind: 'ok', status: 200, order: order() })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, order: paidOrder() })
    fetchPaymentOptions.mockResolvedValue({
      kind: 'ok',
      status: 200,
      options: enabledOptions(),
    })
    fetchPaymentConfig.mockResolvedValue({
      kind: 'ok',
      status: 200,
      config: {
        provider: 'mercado_pago',
        enabled: true,
        environment: 'sandbox',
        public_key: 'TEST-public',
        settings_version: 2,
      },
    })
    createPaymentAttempt.mockResolvedValue({
      kind: 'ok',
      status: 201,
      attempt: approvedSummary,
      replayed: false,
    })
    fetchPaymentAttempt.mockResolvedValue({
      kind: 'ok',
      status: 200,
      attempt: attemptDetail({
        ...approvedSummary,
        sync_error: '',
        pix: null,
        three_ds: null,
      }),
    })
    renderDetail()

    await user.click(await screen.findByRole('tab', { name: 'Cartão de crédito' }))
    expect(screen.getAllByText(/1x de R\$\s*120,00/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/2x de R\$\s*63,00/).length).toBeGreaterThan(0)
    expect(screen.getByText(/Acréscimo da loja R\$\s*6,00/)).toBeInTheDocument()
    expect(screen.queryByText(/sem juros/i)).not.toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: /2x de/ }))
    expect(screen.getByText(/Confirmo o total de/)).toHaveTextContent(/R\$\s*126,00/)
    expect(screen.getByText(/acréscimo da loja de R\$\s*6,00/)).toBeInTheDocument()
    expect(brickSettings).toBeNull()
    await user.click(screen.getByRole('checkbox', { name: /Confirmo o total/ }))
    await waitFor(() => expect(brickSettings).not.toBeNull())
    expect(created[0].publicKey).toBe('TEST-public')
    expect(brickSettings.initialization.amount).toBe(126)
    expect(brickSettings.initialization.payer).toEqual({
      email: 'ana@example.invalid',
      identification: { type: 'CPF', number: '52998224725' },
    })
    expect(brickSettings.customization.paymentMethods).toEqual({
      types: { excluded: ['debit_card', 'prepaid_card'] },
      minInstallments: 2,
      maxInstallments: 2,
    })

    await brickSettings.callbacks.onSubmit({
      token: 'a'.repeat(32),
      payment_method_id: 'visa',
      installments: 2,
      transaction_amount: 1,
      payer: { email: 'evil@example.com' },
    })
    await waitFor(() => {
      expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
    })
    const [orderId, payload] = createPaymentAttempt.mock.calls[0]
    expect(orderId).toBe(ORDER_ID)
    expect(payload).toEqual({
      operation_id: '11111111-1111-4111-8111-111111111111',
      method: 'card',
      installments: 2,
      card_token: 'a'.repeat(32),
      payment_method_id: 'visa',
      settings_version: 2,
    })
    expect(payload).not.toHaveProperty('transaction_amount')
    expect(payload).not.toHaveProperty('payer')
    delete window.MercadoPago
  })

  it('renders a verified 3DS challenge and never treats the iframe event as approval', async () => {
    const challengeUrl = 'https://www.mercadopago.com.br/auth/challenge'
    const challengeSummary = attemptSummary({
      method: 'card',
      status: 'action_required',
      status_label: 'Ação necessária',
      installments: 1,
      action_required_at: '2026-12-23T12:00:00+00:00',
    })
    fetchOrder.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: order({ payment: challengeSummary }),
    })
    fetchPaymentOptions.mockResolvedValue({
      kind: 'ok',
      status: 200,
      options: enabledOptions(),
    })
    fetchPaymentAttempt
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: attemptDetail({
          ...challengeSummary,
          three_ds: { challenge_url: challengeUrl },
        }),
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: attemptDetail({
          ...challengeSummary,
          status: 'pending',
          status_label: 'Pendente',
        }),
      })
    renderDetail()

    const frame = await screen.findByTitle('Autenticação 3DS Mercado Pago')
    expect(frame).toHaveAttribute('src', challengeUrl)
    expect(screen.queryByText('Pagamento confirmado.')).not.toBeInTheDocument()
    window.dispatchEvent(new MessageEvent('message', {
      data: { status: 'COMPLETE' },
      origin: 'https://www.mercadopago.com.br',
    }))
    await waitFor(() => expect(fetchPaymentAttempt).toHaveBeenCalledTimes(2))
    expect(screen.queryByText('Pagamento confirmado.')).not.toBeInTheDocument()
    expect(fetchOrder).toHaveBeenCalledTimes(1)
  })

  it('shows clear review guidance for a total paid mismatch without approving', async () => {
    const reviewAttempt = attemptSummary({
      method: 'card',
      status: 'uncertain',
      status_label: 'Inconclusivo',
      installments: 3,
      base_amount: '213.50',
      rate_percent: '8.0000',
      surcharge_amount: '17.08',
      total_amount: '230.58',
      installment_amount: '76.86',
      failure_code: 'total_paid_amount_mismatch',
    })
    fetchOrder.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: order({
        payment_review_required: true,
        payment: reviewAttempt,
      }),
    })
    renderDetail()
    expect(
      (await screen.findAllByText(/total pago no Mercado Pago difere do valor aceito no checkout/)).length,
    ).toBeGreaterThan(0)
    expect(screen.getAllByText(/A loja vai conferir o pagamento manualmente/).length).toBeGreaterThan(0)
    expect(screen.queryByText('Pagamento confirmado.')).not.toBeInTheDocument()
  })

  it('shows not found and retry for transient errors', async () => {
    fetchOrder.mockResolvedValueOnce({
      kind: 'not_found',
      status: 404,
      code: 'order_not_found',
    })
    const view = renderDetail()
    expect(await screen.findByText('Pedido não encontrado.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancelar pedido' })).not.toBeInTheDocument()
    view.unmount()

    fetchOrder
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, order: order() })
    renderDetail()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar este pedido.',
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('Pedido criado; ainda não pago.')).toBeInTheDocument()
  })
})
