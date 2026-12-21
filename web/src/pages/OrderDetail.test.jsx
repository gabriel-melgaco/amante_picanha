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

import { cancelOrder, fetchOrder } from '../api/orders.js'

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'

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
    expired_at: null,
    cancelled_at: null,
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
    expect(screen.getByText(/O pagamento ainda não está disponível/)).toBeInTheDocument()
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

  it('keeps order content on cancel failure and shows a safe retry', async () => {
    fetchOrder.mockResolvedValue({ kind: 'ok', status: 200, order: order() })
    cancelOrder.mockResolvedValueOnce({ kind: 'network', status: 0 })
    renderDetail()
    await screen.findByText('Pedido criado; ainda não pago.')

    await userEvent.setup().click(screen.getByRole('button', { name: 'Cancelar pedido' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Não foi possível cancelar o pedido/,
    )
    expect(screen.getByText('Faca do Chef')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancelar pedido' })).toBeEnabled()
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
