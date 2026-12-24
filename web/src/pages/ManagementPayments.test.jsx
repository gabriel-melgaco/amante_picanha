import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ManagementPayments from './ManagementPayments.jsx'

vi.mock('../auth/useAuth.js', () => {
  const refresh = vi.fn()
  return { useAuth: () => ({ refresh }) }
})

vi.mock('../api/payments.js', () => ({
  fetchManagedPaymentSettings: vi.fn(),
  updateManagedPaymentSettings: vi.fn(),
  fetchManagedPaymentAttempts: vi.fn(),
  fetchManagedPaymentIncidents: vi.fn(),
}))

import {
  fetchManagedPaymentAttempts,
  fetchManagedPaymentIncidents,
  fetchManagedPaymentSettings,
  updateManagedPaymentSettings,
} from '../api/payments.js'

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'

function settings(overrides = {}) {
  return {
    id: 1,
    card_enabled: true,
    pix_enabled: true,
    max_installments: 2,
    seller_absorbs_installments: false,
    rates: [
      { installments: 1, rate_percent: '0.0000' },
      { installments: 2, rate_percent: '3.5000' },
    ],
    version: 4,
    created_at: '2026-12-23T12:00:00+00:00',
    updated_at: '2026-12-23T12:00:00+00:00',
    ...overrides,
  }
}

function attempt() {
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
    failure_code: '',
    provider_order_id: 'ORD01ADMIN',
    reconcile_attempts: 0,
    created_at: '2026-12-23T12:00:00+00:00',
    updated_at: '2026-12-23T12:00:00+00:00',
    approved_at: null,
    hold_expires_at: null,
  }
}

function incident() {
  return {
    incident_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
    order_id: ORDER_ID,
    attempt_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
    kind: 'late_approval',
    detail_code: 'order_expired',
    status: 'open',
    status_label: 'Aberto',
    evidence: { provider_status: 'processed' },
    created_at: '2026-12-23T12:00:00+00:00',
    resolved_at: null,
  }
}

beforeEach(() => {
  vi.resetAllMocks()
  fetchManagedPaymentSettings.mockResolvedValue({
    kind: 'ok',
    status: 200,
    settings: settings(),
  })
  updateManagedPaymentSettings.mockResolvedValue({
    kind: 'ok',
    status: 200,
    settings: settings({ version: 5, max_installments: 1, rates: [{ installments: 1, rate_percent: '1.0000' }] }),
  })
  fetchManagedPaymentAttempts.mockResolvedValue({
    kind: 'ok',
    status: 200,
    count: 1,
    page: 1,
    pageSize: 20,
    pages: 1,
    results: [attempt()],
  })
  fetchManagedPaymentIncidents.mockResolvedValue({
    kind: 'ok',
    status: 200,
    count: 1,
    page: 1,
    pageSize: 20,
    pages: 1,
    results: [incident()],
  })
})

describe('ManagementPayments', () => {
  it('renders settings, sanitized attempts and incidents, and saves versioned rates', async () => {
    const user = userEvent.setup()
    render(<ManagementPayments />)

    expect(await screen.findByRole('heading', { name: 'Pagamentos' })).toBeInTheDocument()
    expect(await screen.findByLabelText('Máximo de parcelas (0 a 36)')).toHaveValue('2')
    expect(screen.getByLabelText('Taxa da parcela 1x')).toHaveValue('0.0000')
    expect(screen.getByLabelText('Taxa da parcela 2x')).toHaveValue('3.5000')
    expect(await screen.findByText(/Pix · Pedido/)).toBeInTheDocument()
    expect(screen.getByText(/Total/)).toHaveTextContent(/R\$\s*120,00/)
    expect(await screen.findByText(/late_approval · Pedido/)).toBeInTheDocument()

    await user.clear(screen.getByLabelText('Máximo de parcelas (0 a 36)'))
    await user.type(screen.getByLabelText('Máximo de parcelas (0 a 36)'), '1')
    await user.clear(screen.getByLabelText('Taxa da parcela 1x'))
    await user.type(screen.getByLabelText('Taxa da parcela 1x'), '1.0000')
    await user.click(screen.getByRole('button', { name: 'Salvar configurações' }))

    await waitFor(() => {
      expect(updateManagedPaymentSettings).toHaveBeenCalledWith({
        expected_version: 4,
        card_enabled: true,
        pix_enabled: true,
        max_installments: 1,
        seller_absorbs_installments: false,
        rates: [{ installments: 1, rate_percent: '1.0000' }],
      })
    })
    expect(await screen.findByText('Configurações de pagamento salvas.')).toBeInTheDocument()
    expect(screen.getByText('Versão 5')).toBeInTheDocument()
  })

  it('blocks saving incomplete/unsafe table and reloads on conflict', async () => {
    const user = userEvent.setup()
    updateManagedPaymentSettings.mockResolvedValueOnce({
      kind: 'settings_conflict',
      status: 409,
      code: 'payment_settings_conflict',
    })
    render(<ManagementPayments />)
    const maxInput = await screen.findByLabelText('Máximo de parcelas (0 a 36)')
    await user.clear(maxInput)
    await user.type(maxInput, '2')
    await user.clear(screen.getByLabelText('Taxa da parcela 2x'))
    await user.click(screen.getByRole('button', { name: 'Salvar configurações' }))
    expect(await screen.findByText(/Informe a taxa da parcela 2x/)).toBeInTheDocument()
    expect(updateManagedPaymentSettings).not.toHaveBeenCalled()

    await user.type(screen.getByLabelText('Taxa da parcela 2x'), '3.5000')
    await user.click(screen.getByRole('button', { name: 'Salvar configurações' }))
    await waitFor(() => expect(updateManagedPaymentSettings).toHaveBeenCalled())
    expect(await screen.findByText(/As configurações mudaram em outra sessão/)).toBeInTheDocument()
  })
})
