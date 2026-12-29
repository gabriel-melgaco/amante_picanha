import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const paymentMocks = vi.hoisted(() => ({
  newPaymentOperationId: vi.fn(),
}))

vi.mock('../api/payments.js', () => ({
  createPaymentAttempt: vi.fn(),
  fetchPaymentAttempt: vi.fn(),
  fetchPaymentConfig: vi.fn(),
  fetchPaymentOptions: vi.fn(),
  recoverPaymentOperation: vi.fn(),
  newPaymentOperationId: paymentMocks.newPaymentOperationId,
}))

import OrderPayment from './OrderPayment.jsx'
import {
  createPaymentAttempt,
  fetchPaymentAttempt,
  fetchPaymentConfig,
  fetchPaymentOptions,
  recoverPaymentOperation,
} from '../api/payments.js'

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const ATTEMPT_ID = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
const ATTEMPT_B = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc'
const OP_1 = '11111111-1111-4111-8111-111111111111'
const OP_2 = '22222222-2222-4222-8222-222222222222'
const CHALLENGE_1 = 'https://www.mercadopago.com.br/auth/challenge/one'
const CHALLENGE_2 = 'https://www.mercadopago.com.br/auth/challenge/two'

function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function summary(overrides = {}) {
  return {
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

function detail(overrides = {}, extra = {}) {
  return {
    ...summary(),
    sync_error: '',
    pix: null,
    three_ds: null,
    ...overrides,
    ...extra,
  }
}

function enabledOptions() {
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
  }
}

function baseOrder(overrides = {}) {
  return {
    order_id: ORDER_ID,
    status: 'awaiting_payment',
    payment_review_required: false,
    payment: null,
    buyer: { person_type: 'PF', document: '52998224725' },
    ...overrides,
  }
}

function recoveryResult(overrides = {}) {
  return {
    kind: 'ok',
    status: 200,
    recovery: {
      order_id: ORDER_ID,
      operation_id: OP_1,
      state: 'pending_observation',
      attempt: null,
      retry_after_seconds: 120,
      ...overrides,
    },
  }
}

function intentPayload(operationId, overrides = {}) {
  return {
    version: 1,
    order_id: ORDER_ID,
    operation_id: operationId,
    method: 'pix',
    installments: 1,
    settings_version: 2,
    base_attempt_id: '',
    created_at: Date.now(),
    ...overrides,
  }
}

const USER = { id: 1, email: 'ana@example.invalid' }

function storageKey() {
  return `amante:payment-intent:${USER.id}:${ORDER_ID}`
}

function renderPayment(props = {}) {
  return render(
    <OrderPayment
      order={props.order ?? baseOrder()}
      user={props.user ?? USER}
      onOrderRefresh={props.onOrderRefresh ?? vi.fn()}
      onAvailabilityChange={props.onAvailabilityChange ?? vi.fn()}
    />,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  window.localStorage.clear()
  paymentMocks.newPaymentOperationId.mockReturnValue(OP_1)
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
  fetchPaymentAttempt.mockResolvedValue({ kind: 'not_found', status: 404 })
  recoverPaymentOperation.mockResolvedValue({ kind: 'network', status: 0 })
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  delete window.MercadoPago
})

describe('OrderPayment idempotency and recovery', () => {
  it('shows only the accepted card total and explains suspended installments', async () => {
    const options = enabledOptions()
    options.card.installments = [{
      ...options.card.installments[0],
      rate_percent: '2.0000',
      surcharge_amount: '2.40',
      total_amount: '122.40',
      installment_amount: '122.40',
    }]
    options.card.blocked_installments = [{
      installments: 2,
      rate_percent: '5.0000',
      reason: 'seller_installment_interest_unverified',
    }]
    fetchPaymentOptions.mockResolvedValueOnce({ kind: 'ok', status: 200, options })
    renderPayment()
    await userEvent.setup().click(await screen.findByRole('tab', { name: 'Cartão de crédito' }))
    expect(screen.getByRole('radio', { name: /1x de R\$\s*122,40/ }).closest('label'))
      .toHaveTextContent(/Total R\$\s*122,40.*Acréscimo da loja R\$\s*2,40/)
    expect(screen.getByRole('checkbox', { name: /Confirmo o total de R\$\s*122,40 em 1x de R\$\s*122,40, com acréscimo da loja de R\$\s*2,40/ })).toBeInTheDocument()
    expect(screen.getByText(/2x: Parcelas acima de 1x estão suspensas/)).toBeInTheDocument()
    expect(screen.queryByText(/2x de/)).not.toBeInTheDocument()
    expect(screen.queryByText(/sem juros/i)).not.toBeInTheDocument()
  })

  it('explains that installments are disabled by store configuration without asking for absorption', async () => {
    const options = enabledOptions()
    options.card.store_surcharge_enabled = false
    options.card.installments = [{
      ...options.card.installments[0],
      rate_percent: '0.0000',
      surcharge_amount: '0.00',
      total_amount: '120.00',
      installment_amount: '120.00',
    }]
    options.card.blocked_installments = [{
      installments: 2,
      rate_percent: '0.0000',
      reason: 'store_surcharge_disabled',
    }]
    fetchPaymentOptions.mockResolvedValueOnce({ kind: 'ok', status: 200, options })
    renderPayment()

    await userEvent.setup().click(await screen.findByRole('tab', { name: 'Cartão de crédito' }))
    const blocked = screen.getByText(/2x: Parcelas acima de 1x estão desabilitadas pela configuração da loja/)
    expect(blocked).toBeInTheDocument()
    expect(blocked.textContent).not.toMatch(/absorv|juros do parcelamento/i)
    expect(screen.queryByText(/2x de/)).not.toBeInTheDocument()
  })

  it('shows the store-disabled reason when card creation is refused after preview', async () => {
    let brickSettings = null
    class FakeMercadoPago {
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
    createPaymentAttempt.mockResolvedValueOnce({
      kind: 'store_surcharge_disabled',
      status: 409,
      code: 'store_surcharge_disabled',
      detail: 'disabled',
    })
    const user = userEvent.setup()
    renderPayment()

    await user.click(await screen.findByRole('tab', { name: 'Cartão de crédito' }))
    await user.click(screen.getByRole('checkbox', { name: /Confirmo o total/ }))
    await waitFor(() => expect(brickSettings).not.toBeNull())
    await act(async () => {
      await brickSettings.callbacks.onSubmit({
        token: 'a'.repeat(32),
        payment_method_id: 'visa',
        installments: 1,
      })
    })
    expect(
      await screen.findByText(/Parcelas acima de 1x estão desabilitadas pela configuração da loja/),
    ).toBeInTheDocument()
  })

  it('shows the item thumbnail and a processing screen until the payment request finishes', async () => {
    const pending = deferred()
    createPaymentAttempt.mockReturnValue(pending.promise)
    renderPayment({
      order: baseOrder({
        total: '120.00',
        items: [{ id: 1, name: 'Faca Teste', quantity: 1, total_price: '120.00', image: { url: '/api/listings/faca/image/' } }],
      }),
    })

    const button = await screen.findByRole('button', { name: 'Gerar QR Code Pix' })
    expect(screen.getByText('Faca Teste')).toBeInTheDocument()
    expect(document.querySelector('.payment-item-thumb img')).toHaveAttribute('src', '/api/listings/faca/image/')
    await userEvent.click(button)
    expect(await screen.findByText('Processando pagamento…')).toBeInTheDocument()

    pending.resolve({ kind: 'not_sent', status: 0 })
    await waitFor(() => expect(screen.queryByText('Processando pagamento…')).not.toBeInTheDocument())
  })

  it('shows the Pix discount and final amount on the payment button', async () => {
    fetchPaymentOptions.mockResolvedValue({
      kind: 'ok', status: 200,
      options: { ...enabledOptions(), pix: { ...enabledOptions().pix, amount: '108.00', discount_percent: '10.0000' } },
    })
    renderPayment()
    const pix = await screen.findByRole('tab', { name: 'Pix' })
    expect(pix).toHaveTextContent('10% de desconto')
    expect(pix).toHaveTextContent('R$ 108,00')
    expect(screen.getByText(/Valor via Pix:/)).toHaveTextContent('10% de desconto no total do pedido')
  })

  it('shows a success transition only as identified while the order is still awaiting payment', async () => {
    createPaymentAttempt.mockResolvedValue({
      kind: 'ok', status: 201, attempt: summary({ status: 'approved' }),
    })
    fetchPaymentAttempt.mockResolvedValue({
      kind: 'ok', status: 200, attempt: detail({ status: 'approved' }),
    })
    renderPayment()

    await userEvent.click(await screen.findByRole('button', { name: 'Gerar QR Code Pix' }))
    expect(await screen.findByRole('heading', { name: 'Pagamento identificado.' })).toBeInTheDocument()
    expect(screen.getByText(/aguarda revisão financeira/)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Pagamento confirmado.' })).not.toBeInTheDocument()
  })

  it('blocks double click, keeps one stable operation after a lost response and recovers on reload', async () => {
    const pending = deferred()
    createPaymentAttempt.mockImplementationOnce(() => pending.promise)
    const onOrderRefresh = vi.fn()
    const view = renderPayment({ onOrderRefresh })

    const button = await screen.findByRole('button', { name: 'Gerar QR Code Pix' })
    fireEvent.click(button)
    fireEvent.click(button)
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(1))
    expect(createPaymentAttempt.mock.calls[0][1].operation_id).toBe(OP_1)
    const stored = JSON.parse(window.localStorage.getItem(storageKey()))
    expect(stored.operation_id).toBe(OP_1)
    expect(stored).not.toHaveProperty('card_token')

    await act(async () => {
      pending.resolve({ kind: 'network', status: 0 })
    })
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
    const blockedButton = screen.getByRole('button', { name: 'Gerar QR Code Pix' })
    expect(blockedButton).toBeDisabled()
    fireEvent.click(blockedButton)
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
    expect(onOrderRefresh).toHaveBeenCalled()
    expect(window.localStorage.getItem(storageKey())).toContain(OP_1)

    view.unmount()
    createPaymentAttempt.mockClear()
    onOrderRefresh.mockClear()
    fetchPaymentAttempt.mockResolvedValue({
      kind: 'ok',
      status: 200,
      attempt: detail(
        { status: 'pending', status_label: 'Pendente' },
        {
          pix: {
            qr_code: '000201recovered-pix',
            qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
            ticket_url: 'https://www.mercadopago.com.br/ticket',
          },
        },
      ),
    })
    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        operation_id: OP_1,
        state: 'attempt_found',
        attempt: summary(),
        retry_after_seconds: 0,
      }),
    )
    paymentMocks.newPaymentOperationId.mockReturnValue(OP_2)
    renderPayment({
      order: baseOrder({ payment: summary({ status: 'pending', status_label: 'Pendente' }) }),
      onOrderRefresh,
    })

    expect(
      await screen.findByText(/Cobrança em confirmação/),
    ).toBeInTheDocument()
    expect(
      JSON.parse(window.localStorage.getItem(storageKey())).operation_id,
    ).toBe(OP_1)
    expect(
      window.localStorage.getItem(`${storageKey()}:${OP_1}`),
    ).not.toBeNull()
    expect(
      screen.queryByRole('button', { name: 'Gerar QR Code Pix' }),
    ).not.toBeInTheDocument()
    expect(createPaymentAttempt).not.toHaveBeenCalled()

    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_1)
    })
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
    expect(screen.getByDisplayValue('000201recovered-pix')).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(window.localStorage.getItem(`${storageKey()}:${OP_1}`)).toBeNull()
    expect(onOrderRefresh).toHaveBeenCalled()
    expect(createPaymentAttempt).not.toHaveBeenCalled()
  })

  it('shares the pending operation lock with a second tab', async () => {
    const pending = deferred()
    createPaymentAttempt.mockImplementationOnce(() => pending.promise)
    const first = renderPayment()
    const second = renderPayment()
    const firstButton = await within(first.container).findByRole(
      'button',
      { name: 'Gerar QR Code Pix' },
    )
    fireEvent.click(firstButton)
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(1))

    const secondButton = within(second.container).getByRole(
      'button',
      { name: 'Gerar QR Code Pix' },
    )
    fireEvent.click(secondButton)
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
    expect(paymentMocks.newPaymentOperationId).toHaveBeenCalledTimes(1)
    expect(
      await within(second.container).findByText(/Já existe uma cobrança aguardando confirmação/),
    ).toBeInTheDocument()

    await act(async () => {
      pending.resolve({ kind: 'timeout', status: 0 })
    })
  })

  it('releases only a proven local pre-POST rejection and never stores the card token', async () => {
    let brickSettings = null
    class FakeMercadoPago {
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
    const pending = deferred()
    createPaymentAttempt.mockImplementationOnce(() => pending.promise)
    const user = userEvent.setup()
    renderPayment()

    await user.click(await screen.findByRole('tab', { name: 'Cartão de crédito' }))
    await user.click(screen.getByRole('checkbox', { name: /Confirmo o total/ }))
    await waitFor(() => expect(brickSettings).not.toBeNull())

    await act(async () => {
      await brickSettings.callbacks.onSubmit({
        token: 'short',
        payment_method_id: 'visa',
        installments: 1,
      })
    })
    expect(createPaymentAttempt).not.toHaveBeenCalled()
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(screen.getByRole('checkbox', { name: /Confirmo o total/ })).toBeInTheDocument()

    const token = 'a'.repeat(32)
    await act(async () => {
      brickSettings.callbacks.onSubmit({
        token,
        payment_method_id: 'visa',
        installments: 1,
      })
      await Promise.resolve()
    })
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(1))
    expect(createPaymentAttempt.mock.calls[0][1]).toMatchObject({
      operation_id: OP_1,
      method: 'card',
      card_token: token,
      payment_method_id: 'visa',
      installments: 1,
    })
    const storedText = window.localStorage.getItem(storageKey())
    expect(storedText).toContain(OP_1)
    expect(storedText).not.toContain(token)
    expect(storedText).not.toContain('visa')

    await act(async () => {
      pending.resolve({ kind: 'network', status: 0 })
    })
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
  })

  it('clears a terminal refusal and starts a new attempt with a new operation id', async () => {
    paymentMocks.newPaymentOperationId
      .mockReturnValueOnce(OP_1)
      .mockReturnValueOnce(OP_2)
    const declinedSummary = summary({
      status: 'declined',
      status_label: 'Recusado',
    })
    createPaymentAttempt
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        attempt: declinedSummary,
        replayed: false,
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        attempt: summary(),
        replayed: false,
      })
    fetchPaymentAttempt
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: detail(
          { status: 'declined', status_label: 'Recusado' },
          { sync_error: '' },
        ),
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: detail({}, {
          pix: {
            qr_code: '000201second',
            qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
            ticket_url: null,
          },
        }),
      })
    renderPayment()

    await userEvent.click(
      await screen.findByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    expect(await screen.findByText('Pagamento recusado.')).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(createPaymentAttempt.mock.calls[0][1].operation_id).toBe(OP_1)

    await userEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    await userEvent.click(screen.getByRole('button', { name: 'Gerar QR Code Pix' }))
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(2))
    expect(createPaymentAttempt.mock.calls[1][1].operation_id).toBe(OP_2)
  })

  it('keeps checkout blocked during observation and releases only after confirmed absence', async () => {
    paymentMocks.newPaymentOperationId
      .mockReturnValueOnce(OP_1)
      .mockReturnValueOnce(OP_2)
    createPaymentAttempt
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        attempt: summary(),
        replayed: false,
      })
    fetchPaymentAttempt.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      attempt: detail({}, {
        pix: {
          qr_code: '000201after-absence',
          qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
          ticket_url: null,
        },
      }),
    })
    renderPayment()

    await userEvent.click(
      await screen.findByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey())).toContain(OP_1)

    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        state: 'pending_observation',
        attempt: null,
        retry_after_seconds: 120,
      }),
    )
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_1)
    })
    expect(
      await screen.findByText(/Não foi possível confirmar se a operação anterior/),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Gerar QR Code Pix' }),
    ).toBeDisabled()
    expect(window.localStorage.getItem(storageKey())).toContain(OP_1)
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)

    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        state: 'absence_confirmed',
        attempt: null,
        retry_after_seconds: 0,
      }),
    )
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledTimes(2)
    })
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(
      await screen.findByText(/sem cobrança registrada/),
    ).toBeInTheDocument()
    const generate = screen.getByRole('button', { name: 'Gerar QR Code Pix' })
    expect(generate).toBeEnabled()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)

    await userEvent.click(generate)
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(2))
    expect(createPaymentAttempt.mock.calls[1][1].operation_id).toBe(OP_2)
  })

  it('recovers the same server attempt when the create response was lost', async () => {
    createPaymentAttempt.mockResolvedValueOnce({ kind: 'timeout', status: 0 })
    const pendingSummary = summary()
    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        state: 'in_flight',
        attempt: pendingSummary,
        retry_after_seconds: 5,
      }),
    )
    fetchPaymentAttempt.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      attempt: detail({}, {
        pix: {
          qr_code: '000201recovered-same-attempt',
          qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
          ticket_url: null,
        },
      }),
    })
    renderPayment()

    await userEvent.click(
      await screen.findByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_1)
    })
    await waitFor(() => {
      expect(fetchPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        ATTEMPT_ID,
        expect.anything(),
      )
    })
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
    expect(
      screen.getByDisplayValue('000201recovered-same-attempt'),
    ).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(
      screen.queryByText(/Cobrança em confirmação/),
    ).not.toBeInTheDocument()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
    expect(paymentMocks.newPaymentOperationId).toHaveBeenCalledTimes(1)
  })

  it('keeps the stable operation after an early empty recovery and applies the late original response', async () => {
    const pendingCreate = deferred()
    createPaymentAttempt.mockImplementationOnce(() => pendingCreate.promise)
    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        state: 'pending_observation',
        attempt: null,
        retry_after_seconds: 120,
      }),
    )
    fetchPaymentAttempt.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      attempt: detail({}, {
        pix: {
          qr_code: '000201late-original-response',
          qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
          ticket_url: null,
        },
      }),
    })
    renderPayment()

    const generate = await screen.findByRole('button', {
      name: 'Gerar QR Code Pix',
    })
    fireEvent.click(generate)
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(1))
    expect(
      JSON.parse(window.localStorage.getItem(storageKey())).operation_id,
    ).toBe(OP_1)

    await userEvent.click(
      await screen.findByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_1)
    })
    expect(window.localStorage.getItem(storageKey())).toContain(OP_1)
    expect(
      screen.getByRole('button', { name: /Gerando Pix|Gerar QR Code Pix/ }),
    ).toBeDisabled()

    await act(async () => {
      pendingCreate.resolve({
        kind: 'ok',
        status: 201,
        attempt: summary(),
        replayed: false,
      })
    })
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
    expect(paymentMocks.newPaymentOperationId).toHaveBeenCalledTimes(1)
  })

  it('clears a recovered declined attempt and only then allows a new operation id', async () => {
    paymentMocks.newPaymentOperationId
      .mockReturnValueOnce(OP_1)
      .mockReturnValueOnce(OP_2)
    createPaymentAttempt
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        attempt: summary(),
        replayed: false,
      })
    const declinedSummary = summary({
      status: 'declined',
      status_label: 'Recusado',
    })
    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        state: 'attempt_found',
        attempt: declinedSummary,
        retry_after_seconds: 0,
      }),
    )
    fetchPaymentAttempt
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: detail({
          status: 'declined',
          status_label: 'Recusado',
        }),
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: detail({}, {
          pix: {
            qr_code: '000201after-decline',
            qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
            ticket_url: null,
          },
        }),
      })
    renderPayment()

    await userEvent.click(
      await screen.findByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    expect(await screen.findByText('Pagamento recusado.')).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)

    await userEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    await userEvent.click(
      screen.getByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(2))
    expect(createPaymentAttempt.mock.calls[1][1].operation_id).toBe(OP_2)
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
  })

  it('clears a proven pre-POST not_sent failure without trapping the form', async () => {
    createPaymentAttempt.mockResolvedValueOnce({
      kind: 'not_sent',
      status: 0,
      reason: 'csrf',
    })
    renderPayment()

    await userEvent.click(
      await screen.findByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    expect(
      await screen.findByText(/Nenhuma cobrança foi enviada/),
    ).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey())).toBeNull()
    expect(
      screen.queryByText(/Cobrança em confirmação/),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Gerar QR Code Pix' }),
    ).toBeEnabled()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
    expect(recoverPaymentOperation).not.toHaveBeenCalled()
  })

  it('serializes simultaneous tab claims through the shared browser lock', async () => {
    const waiters = []
    let held = false
    const lockManager = {
      request: vi.fn((_name, callback) => new Promise((resolve, reject) => {
        const run = async () => {
          try {
            resolve(await callback())
          } catch (error) {
            reject(error)
          } finally {
            held = false
            if (waiters.length) {
              held = true
              waiters.shift()()
            }
          }
        }
        if (held) {
          waiters.push(run)
        } else {
          held = true
          Promise.resolve().then(run)
        }
      })),
    }
    Object.defineProperty(navigator, 'locks', {
      value: lockManager,
      configurable: true,
    })
    try {
      const pending = deferred()
      createPaymentAttempt.mockImplementationOnce(() => pending.promise)
      const first = renderPayment()
      const second = renderPayment()
      const firstButton = await within(first.container).findByRole(
        'button',
        { name: 'Gerar QR Code Pix' },
      )
      const secondButton = await within(second.container).findByRole(
        'button',
        { name: 'Gerar QR Code Pix' },
      )
      fireEvent.click(firstButton)
      fireEvent.click(secondButton)
      await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(1))
      expect(paymentMocks.newPaymentOperationId).toHaveBeenCalledTimes(1)
      expect(lockManager.request).toHaveBeenCalledTimes(2)
      expect(
        JSON.parse(window.localStorage.getItem(storageKey())).operation_id,
      ).toBe(OP_1)
      expect(
        within(second.container).getByRole('button', { name: /Gerar QR Code Pix|Gerando Pix/ }),
      ).toBeDisabled()
      expect(
        await within(second.container).findByText(
          /Já existe uma cobrança aguardando confirmação/,
        ),
      ).toBeInTheDocument()
      await act(async () => {
        pending.resolve({ kind: 'timeout', status: 0 })
      })
    } finally {
      delete navigator.locks
    }
  })

  it('keeps a lost operation recoverable when another tab clears its own concurrent intent and reloads', async () => {
    paymentMocks.newPaymentOperationId
      .mockReturnValueOnce(OP_1)
      .mockReturnValueOnce(OP_2)
    const lostA = deferred()
    const conflictB = deferred()
    createPaymentAttempt
      .mockImplementationOnce(() => lostA.promise)
      .mockImplementationOnce(() => conflictB.promise)
    const first = renderPayment()
    fireEvent.click(
      await within(first.container).findByRole(
        'button',
        { name: 'Gerar QR Code Pix' },
      ),
    )
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(1))
    const mainKey = storageKey()
    const aJournalRaw = window.localStorage.getItem(`${mainKey}:${OP_1}`)
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_1)
    expect(JSON.parse(aJournalRaw).operation_id).toBe(OP_1)
    expect(createPaymentAttempt.mock.calls[0][1].operation_id).toBe(OP_1)
    first.unmount()

    // Tab B had read empty storage before A's write became visible to it.
    window.localStorage.clear()
    const second = renderPayment()
    fireEvent.click(
      await within(second.container).findByRole(
        'button',
        { name: 'Gerar QR Code Pix' },
      ),
    )
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(2))
    expect(createPaymentAttempt.mock.calls[1][1].operation_id).toBe(OP_2)
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)

    window.localStorage.setItem(`${mainKey}:${OP_1}`, aJournalRaw)
    await act(async () => {
      conflictB.resolve({
        kind: 'in_progress',
        status: 409,
        code: 'payment_in_progress',
        detail: 'active',
      })
    })
    await waitFor(() => {
      expect(
        JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
      ).toBe(OP_1)
    })
    expect(window.localStorage.getItem(`${mainKey}:${OP_1}`)).toBe(aJournalRaw)
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).toBeNull()
    expect(
      within(second.container).getByRole('button', { name: 'Gerar QR Code Pix' }),
    ).toBeDisabled()
    second.unmount()

    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        operation_id: OP_1,
        state: 'in_flight',
        attempt: summary(),
        retry_after_seconds: 5,
      }),
    )
    fetchPaymentAttempt.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      attempt: detail({}, {
        pix: {
          qr_code: '000201reloaded-a',
          qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
          ticket_url: null,
        },
      }),
    })
    renderPayment()
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Gerar QR Code Pix' }),
    ).toBeDisabled()
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_1)
    })
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
    expect(window.localStorage.getItem(mainKey)).toBeNull()
    expect(window.localStorage.getItem(`${mainKey}:${OP_1}`)).toBeNull()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(2)
  })

  it('discards a late absence response for A after another tab stores B', async () => {
    createPaymentAttempt.mockResolvedValueOnce({ kind: 'timeout', status: 0 })
    renderPayment()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
    const lateRecovery = deferred()
    recoverPaymentOperation.mockImplementationOnce(() => lateRecovery.promise)
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_1)
    })
    const mainKey = storageKey()
    const intentB = {
      version: 1,
      order_id: ORDER_ID,
      operation_id: OP_2,
      method: 'pix',
      installments: 1,
      settings_version: 2,
      base_attempt_id: '',
      created_at: Date.now() + 1000,
    }
    window.localStorage.setItem(`${mainKey}:${OP_2}`, JSON.stringify(intentB))
    window.localStorage.setItem(mainKey, JSON.stringify(intentB))
    await act(async () => {
      window.dispatchEvent(new StorageEvent('storage', {
        key: mainKey,
        newValue: JSON.stringify(intentB),
      }))
    })
    await act(async () => {
      lateRecovery.resolve(
        recoveryResult({
          state: 'absence_confirmed',
          attempt: null,
          retry_after_seconds: 0,
        }),
      )
    })
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Verificar situação' }),
      ).toBeEnabled()
    })
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).not.toBeNull()
    expect(
      screen.getByRole('button', { name: 'Gerar QR Code Pix' }),
    ).toBeDisabled()
    expect(
      screen.queryByText(/sem cobrança registrada/),
    ).not.toBeInTheDocument()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
  })

  it('discards a late recovered attempt when storage switches back to the other tab', async () => {
    const mainKey = storageKey()
    const intentB = intentPayload(OP_2)
    window.localStorage.setItem(`${mainKey}:${OP_2}`, JSON.stringify(intentB))
    window.localStorage.setItem(mainKey, JSON.stringify(intentB))
    const lateB = deferred()
    recoverPaymentOperation.mockImplementationOnce(() => lateB.promise)
    renderPayment()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_2)
    })
    const intentA = intentPayload(OP_1, { created_at: Date.now() + 1000 })
    window.localStorage.setItem(`${mainKey}:${OP_1}`, JSON.stringify(intentA))
    window.localStorage.setItem(mainKey, JSON.stringify(intentA))
    await act(async () => {
      window.dispatchEvent(new StorageEvent('storage', {
        key: mainKey,
        newValue: JSON.stringify(intentA),
      }))
    })
    await act(async () => {
      lateB.resolve(
        recoveryResult({
          operation_id: OP_2,
          state: 'attempt_found',
          attempt: summary(),
          retry_after_seconds: 0,
        }),
      )
    })
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Verificar situação' }),
      ).toBeEnabled()
    })
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_1)
    expect(screen.queryByAltText('QR Code Pix')).not.toBeInTheDocument()
    expect(fetchPaymentAttempt).not.toHaveBeenCalled()
    expect(recoverPaymentOperation).toHaveBeenCalledTimes(1)
    expect(
      screen.getByRole('button', { name: 'Gerar QR Code Pix' }),
    ).toBeDisabled()
  })

  it('keeps concurrent unresolved journal entries when an order refresh shows another attempt', async () => {
    createPaymentAttempt.mockResolvedValueOnce({ kind: 'timeout', status: 0 })
    const view = renderPayment()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Gerar QR Code Pix' }),
    )
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()

    const mainKey = storageKey()
    const intentA = JSON.parse(window.localStorage.getItem(`${mainKey}:${OP_1}`))
    expect(intentA.operation_id).toBe(OP_1)
    const intentB = intentPayload(OP_2, { created_at: Date.now() + 1000 })
    window.localStorage.setItem(`${mainKey}:${OP_2}`, JSON.stringify(intentB))
    window.localStorage.setItem(mainKey, JSON.stringify(intentB))

    view.rerender(
      <OrderPayment
        order={baseOrder({
          payment: summary({ status: 'pending', status_label: 'Pendente' }),
        })}
        user={USER}
        onOrderRefresh={vi.fn()}
        onAvailabilityChange={vi.fn()}
      />,
    )
    await waitFor(() => {
      expect(fetchPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        ATTEMPT_ID,
        expect.anything(),
      )
    })
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)
    expect(window.localStorage.getItem(`${mainKey}:${OP_1}`)).not.toBeNull()
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).not.toBeNull()
    expect(
      screen.queryByRole('button', { name: 'Gerar QR Code Pix' }),
    ).not.toBeInTheDocument()
    expect(await screen.findByText(/Cobrança em confirmação/)).toBeInTheDocument()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(1)
  })

  it('without Web Locks keeps both tab identities across a lost response and refresh of the other tab', async () => {
    delete navigator.locks
    paymentMocks.newPaymentOperationId
      .mockReturnValueOnce(OP_1)
      .mockReturnValueOnce(OP_2)
    const pendingA = deferred()
    const pendingB = deferred()
    createPaymentAttempt
      .mockImplementationOnce(() => pendingA.promise)
      .mockImplementationOnce(() => pendingB.promise)
    const onOrderRefreshA = vi.fn()

    const first = renderPayment({ onOrderRefresh: onOrderRefreshA })
    const second = renderPayment()
    const firstButton = await within(first.container).findByRole(
      'button',
      { name: 'Gerar QR Code Pix' },
    )
    fireEvent.click(firstButton)
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(1))
    const mainKey = storageKey()
    const aJournalRaw = window.localStorage.getItem(`${mainKey}:${OP_1}`)
    expect(JSON.parse(aJournalRaw).operation_id).toBe(OP_1)

    // Tab B acted before it observed tab A's main-key write.
    window.localStorage.clear()
    const secondButton = within(second.container).getByRole(
      'button',
      { name: 'Gerar QR Code Pix' },
    )
    fireEvent.click(secondButton)
    await waitFor(() => expect(createPaymentAttempt).toHaveBeenCalledTimes(2))
    expect(createPaymentAttempt.mock.calls[0][1].operation_id).toBe(OP_1)
    expect(createPaymentAttempt.mock.calls[1][1].operation_id).toBe(OP_2)
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)
    window.localStorage.setItem(`${mainKey}:${OP_1}`, aJournalRaw)
    expect(window.localStorage.getItem(`${mainKey}:${OP_1}`)).not.toBeNull()
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).not.toBeNull()

    // B lost its response; its journal must survive an order refresh of A.
    await act(async () => {
      pendingB.resolve({ kind: 'network', status: 0 })
    })
    expect(
      within(second.container).getByText(/Cobrança em confirmação/),
    ).toBeInTheDocument()
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)

    fetchPaymentAttempt.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      attempt: detail({}, {
        pix: {
          qr_code: '000201tab-a-attempt',
          qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
          ticket_url: null,
        },
      }),
    })
    await act(async () => {
      pendingA.resolve({
        kind: 'ok',
        status: 201,
        attempt: summary(),
        replayed: false,
      })
    })
    await waitFor(() => {
      expect(fetchPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        ATTEMPT_ID,
        expect.anything(),
      )
    })
    expect(window.localStorage.getItem(`${mainKey}:${OP_1}`)).toBeNull()
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).not.toBeNull()
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)

    fetchPaymentAttempt.mockResolvedValueOnce({
      kind: 'not_found',
      status: 404,
    })
    first.rerender(
      <OrderPayment
        order={baseOrder({
          payment: summary({ status: 'pending', status_label: 'Pendente' }),
        })}
        user={USER}
        onOrderRefresh={onOrderRefreshA}
        onAvailabilityChange={vi.fn()}
      />,
    )
    await waitFor(() => {
      expect(fetchPaymentAttempt.mock.calls.length).toBeGreaterThanOrEqual(2)
    })
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).not.toBeNull()
    expect(
      within(second.container).getByRole('button', {
        name: 'Gerar QR Code Pix',
      }),
    ).toBeDisabled()

    first.unmount()
    second.unmount()
    recoverPaymentOperation
      .mockResolvedValueOnce(
        recoveryResult({
          operation_id: OP_2,
          state: 'pending_observation',
          retry_after_seconds: 120,
        }),
      )
      .mockResolvedValueOnce(
        recoveryResult({
          operation_id: OP_2,
          state: 'absence_confirmed',
          retry_after_seconds: 0,
        }),
      )
    renderPayment({
      order: baseOrder({
        payment: summary({ status: 'pending', status_label: 'Pendente' }),
      }),
    })
    expect(
      await screen.findByText(/Cobrança em confirmação/),
    ).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledWith(ORDER_ID, OP_2)
    })
    expect(
      await screen.findByText(/Não foi possível confirmar se a operação anterior/),
    ).toBeInTheDocument()
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)
    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(recoverPaymentOperation).toHaveBeenCalledTimes(2)
    })
    expect(window.localStorage.getItem(mainKey)).toBeNull()
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).toBeNull()
    expect(await screen.findByText(/sem cobrança registrada/)).toBeInTheDocument()
    expect(createPaymentAttempt).toHaveBeenCalledTimes(2)
    expect(
      JSON.parse(aJournalRaw).operation_id,
    ).toBe(OP_1)
  })

  it('discards recovery detail for A when another tab stores B while the detail GET is pending', async () => {
    const mainKey = storageKey()
    const intentA = intentPayload(OP_1)
    window.localStorage.setItem(`${mainKey}:${OP_1}`, JSON.stringify(intentA))
    window.localStorage.setItem(mainKey, JSON.stringify(intentA))
    const detailA = deferred()
    const onOrderRefresh = vi.fn()
    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        operation_id: OP_1,
        state: 'attempt_found',
        attempt: summary(),
        retry_after_seconds: 0,
      }),
    )
    fetchPaymentAttempt.mockImplementationOnce(() => detailA.promise)
    renderPayment({ onOrderRefresh })
    await userEvent.click(
      await screen.findByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(fetchPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        ATTEMPT_ID,
        expect.anything(),
      )
    })

    const intentB = intentPayload(OP_2, { created_at: Date.now() + 1000 })
    window.localStorage.setItem(`${mainKey}:${OP_2}`, JSON.stringify(intentB))
    window.localStorage.setItem(mainKey, JSON.stringify(intentB))
    await act(async () => {
      window.dispatchEvent(new StorageEvent('storage', {
        key: mainKey,
        newValue: JSON.stringify(intentB),
      }))
    })
    await act(async () => {
      detailA.resolve({
        kind: 'ok',
        status: 200,
        attempt: detail({}, {
          pix: {
            qr_code: '000201stale-a-detail',
            qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
            ticket_url: null,
          },
        }),
      })
    })
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Verificar situação' }),
      ).toBeEnabled()
    })
    expect(
      JSON.parse(window.localStorage.getItem(mainKey)).operation_id,
    ).toBe(OP_2)
    expect(window.localStorage.getItem(`${mainKey}:${OP_2}`)).not.toBeNull()
    expect(window.localStorage.getItem(`${mainKey}:${OP_1}`)).not.toBeNull()
    expect(screen.queryByAltText('QR Code Pix')).not.toBeInTheDocument()
    expect(
      screen.getByText(/Cobrança em confirmação/),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Gerar QR Code Pix' }),
    ).toBeDisabled()
    expect(onOrderRefresh).not.toHaveBeenCalled()
    expect(recoverPaymentOperation).toHaveBeenCalledTimes(1)
  })

  it('keeps the recovered Pix QR when a stale order snapshot detail resolves last', async () => {
    const mainKey = storageKey()
    const intentB = intentPayload(OP_2)
    window.localStorage.setItem(`${mainKey}:${OP_2}`, JSON.stringify(intentB))
    window.localStorage.setItem(mainKey, JSON.stringify(intentB))
    const lateA = deferred()
    fetchPaymentAttempt
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: detail(
          {
            attempt_id: ATTEMPT_B,
            status: 'pending',
            status_label: 'Pendente',
          },
          {
            pix: {
              qr_code: '000201recovered-b',
              qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
              ticket_url: null,
            },
          },
        ),
      })
      .mockImplementationOnce(() => lateA.promise)
    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        operation_id: OP_2,
        state: 'attempt_found',
        attempt: summary({
          attempt_id: ATTEMPT_B,
          status: 'pending',
          status_label: 'Pendente',
        }),
        retry_after_seconds: 0,
      }),
    )
    const onOrderRefresh = vi.fn()
    const view = renderPayment({ onOrderRefresh })
    await userEvent.click(
      await screen.findByRole('button', { name: 'Verificar situação' }),
    )
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
    expect(screen.getByDisplayValue('000201recovered-b')).toBeInTheDocument()

    view.rerender(
      <OrderPayment
        order={baseOrder({
          payment: summary({
            attempt_id: ATTEMPT_ID,
            status: 'declined',
            status_label: 'Recusado',
          }),
        })}
        user={USER}
        onOrderRefresh={onOrderRefresh}
        onAvailabilityChange={vi.fn()}
      />,
    )
    await waitFor(() => {
      expect(fetchPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        ATTEMPT_ID,
        expect.anything(),
      )
    })
    expect(screen.getByAltText('QR Code Pix')).toBeInTheDocument()
    expect(screen.getByDisplayValue('000201recovered-b')).toBeInTheDocument()

    await act(async () => {
      lateA.resolve({
        kind: 'ok',
        status: 200,
        attempt: detail({
          attempt_id: ATTEMPT_ID,
          status: 'declined',
          status_label: 'Recusado',
        }),
      })
    })
    await waitFor(() => {
      expect(screen.getByAltText('QR Code Pix')).toBeInTheDocument()
    })
    expect(screen.getByDisplayValue('000201recovered-b')).toBeInTheDocument()
    expect(screen.queryByText('Pagamento recusado.')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Gerar QR Code Pix' }),
    ).not.toBeInTheDocument()
    expect(window.localStorage.getItem(mainKey)).toBeNull()
  })

  it('keeps the recovered operation when a stale order detail resolves while recovery detail is pending', async () => {
    const mainKey = storageKey()
    const intentB = intentPayload(OP_2)
    window.localStorage.setItem(`${mainKey}:${OP_2}`, JSON.stringify(intentB))
    window.localStorage.setItem(mainKey, JSON.stringify(intentB))
    const detailB = deferred()
    const detailA = deferred()
    fetchPaymentAttempt.mockImplementationOnce(() => detailB.promise)
    recoverPaymentOperation.mockResolvedValueOnce(
      recoveryResult({
        operation_id: OP_2,
        state: 'attempt_found',
        attempt: summary({
          attempt_id: ATTEMPT_B,
          status: 'pending',
          status_label: 'Pendente',
        }),
        retry_after_seconds: 0,
      }),
    )
    const onOrderRefresh = vi.fn()
    const view = renderPayment({ onOrderRefresh })
    await userEvent.click(
      await screen.findByRole('button', { name: 'Verificar situação' }),
    )
    await waitFor(() => {
      expect(fetchPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        ATTEMPT_B,
        expect.anything(),
      )
    })

    fetchPaymentAttempt.mockImplementationOnce(() => detailA.promise)
    view.rerender(
      <OrderPayment
        order={baseOrder({
          payment: summary({
            attempt_id: ATTEMPT_ID,
            status: 'declined',
            status_label: 'Recusado',
          }),
        })}
        user={USER}
        onOrderRefresh={onOrderRefresh}
        onAvailabilityChange={vi.fn()}
      />,
    )
    await waitFor(() => {
      expect(fetchPaymentAttempt).toHaveBeenCalledWith(
        ORDER_ID,
        ATTEMPT_ID,
        expect.anything(),
      )
    })
    await act(async () => {
      detailA.resolve({
        kind: 'ok',
        status: 200,
        attempt: detail({
          attempt_id: ATTEMPT_ID,
          status: 'declined',
          status_label: 'Recusado',
        }),
      })
    })
    expect(screen.queryByText('Pagamento recusado.')).not.toBeInTheDocument()

    await act(async () => {
      detailB.resolve({
        kind: 'ok',
        status: 200,
        attempt: detail(
          {
            attempt_id: ATTEMPT_B,
            status: 'pending',
            status_label: 'Pendente',
          },
          {
            pix: {
              qr_code: '000201recovered-during-get',
              qr_code_base64: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB',
              ticket_url: null,
            },
          },
        ),
      })
    })
    expect(await screen.findByAltText('QR Code Pix')).toBeInTheDocument()
    expect(
      screen.getByDisplayValue('000201recovered-during-get'),
    ).toBeInTheDocument()
    expect(screen.queryByText('Pagamento recusado.')).not.toBeInTheDocument()
    expect(window.localStorage.getItem(mainKey)).toBeNull()
    expect(recoverPaymentOperation).toHaveBeenCalledTimes(1)
  })
})

describe('OrderPayment polling order and 3DS challenge', () => {
  it('discards an older pending response after a manual refresh confirms 3DS', async () => {
    const challenge = summary({
      method: 'card',
      status: 'action_required',
      status_label: 'Ação necessária',
      action_required_at: '2026-12-23T12:00:00+00:00',
    })
    const order = baseOrder({ payment: challenge })
    fetchPaymentAttempt.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      attempt: detail(
        { ...challenge },
        { three_ds: { challenge_url: CHALLENGE_1 } },
      ),
    })
    renderPayment({ order })

    const frame = await screen.findByTitle('Autenticação 3DS Mercado Pago')
    expect(frame).toHaveAttribute('src', CHALLENGE_1)

    const oldPoll = deferred()
    fetchPaymentAttempt.mockImplementationOnce(() => oldPoll.promise)
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await waitFor(() => expect(fetchPaymentAttempt).toHaveBeenCalledTimes(2))

    const manual = deferred()
    fetchPaymentAttempt.mockImplementationOnce(() => manual.promise)
    const refreshButtons = screen.getAllByRole('button', {
      name: 'Verificar pagamento',
    })
    fireEvent.click(refreshButtons[0])
    await waitFor(() => expect(fetchPaymentAttempt).toHaveBeenCalledTimes(3))

    await act(async () => {
      manual.resolve({
        kind: 'ok',
        status: 200,
        attempt: detail(
          { ...challenge, updated_at: '2026-12-23T12:00:05+00:00' },
          { three_ds: { challenge_url: CHALLENGE_2 } },
        ),
      })
      await Promise.resolve()
      await Promise.resolve()
    })
    await waitFor(() => {
      expect(screen.getByTitle('Autenticação 3DS Mercado Pago')).toHaveAttribute(
        'src',
        CHALLENGE_2,
      )
    })

    await act(async () => {
      oldPoll.resolve({
        kind: 'ok',
        status: 200,
        attempt: detail({ status: 'pending', status_label: 'Pendente' }),
      })
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(screen.getByTitle('Autenticação 3DS Mercado Pago')).toHaveAttribute(
      'src',
      CHALLENGE_2,
    )
    expect(screen.queryByText(/Aguardando pagamento\./)).not.toBeInTheDocument()
  })

  it('keeps the challenge while hidden and refreshes it when visible again', async () => {
    const challenge = summary({
      method: 'card',
      status: 'action_required',
      status_label: 'Ação necessária',
      action_required_at: '2026-12-23T12:00:00+00:00',
    })
    const order = baseOrder({ payment: challenge })
    const originalDescriptor = Object.getOwnPropertyDescriptor(
      document,
      'visibilityState',
    )
    let visibility = 'visible'
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => visibility,
    })
    try {
      fetchPaymentAttempt.mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: detail(
          { ...challenge },
          { three_ds: { challenge_url: CHALLENGE_1 } },
        ),
      })
      renderPayment({ order })
      const frame = await screen.findByTitle('Autenticação 3DS Mercado Pago')
      expect(frame).toHaveAttribute('src', CHALLENGE_1)

      visibility = 'hidden'
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'))
      })
      expect(fetchPaymentAttempt).toHaveBeenCalledTimes(1)
      expect(screen.getByTitle('Autenticação 3DS Mercado Pago')).toHaveAttribute(
        'src',
        CHALLENGE_1,
      )

      fetchPaymentAttempt.mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        attempt: detail(
          { ...challenge },
          { three_ds: { challenge_url: CHALLENGE_2 } },
        ),
      })
      visibility = 'visible'
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'))
      })
      await waitFor(() => expect(fetchPaymentAttempt).toHaveBeenCalledTimes(2))
      await waitFor(() => {
        expect(screen.getByTitle('Autenticação 3DS Mercado Pago')).toHaveAttribute(
          'src',
          CHALLENGE_2,
        )
      })
    } finally {
      if (originalDescriptor) {
        Object.defineProperty(document, 'visibilityState', originalDescriptor)
      } else {
        delete document.visibilityState
      }
    }
  })
})
