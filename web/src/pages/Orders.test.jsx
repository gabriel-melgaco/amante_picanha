import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Orders from './Orders.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({ useAuth: () => auth }))
vi.mock('../api/orders.js', () => ({
  fetchOrders: vi.fn(),
  fetchOrder: vi.fn(),
  createOrder: vi.fn(),
  cancelOrder: vi.fn(),
  fetchManagedOrders: vi.fn(),
  fetchManagedOrder: vi.fn(),
  cancelManagedOrder: vi.fn(),
}))

import { fetchOrders } from '../api/orders.js'

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'

function summary(overrides = {}) {
  return {
    order_id: ORDER_ID,
    status: 'awaiting_payment',
    status_label: 'Aguardando pagamento',
    fulfillment_method: 'carrier_delivery',
    subtotal: '100.00',
    shipping_amount: '20.00',
    total: '120.00',
    item_count: 2,
    created_at: '2026-12-21T22:00:00+00:00',
    reservation_expires_at: '2026-12-21T22:30:00+00:00',
    payment: null,
    ...overrides,
  }
}

function renderOrders(entry = '/account/orders') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/account/orders" element={<Orders />} />
        <Route path="/account/login" element={<p>Tela de login</p>} />
        <Route path="/account/orders/:orderId" element={<p>Detalhe do pedido</p>} />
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

describe('Meus pedidos', () => {
  it('lists only owned order summaries with status, total and detail links', async () => {
    fetchOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 2,
      page: 1,
      pageSize: 10,
      pages: 2,
      results: [
        summary(),
        summary({
          order_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
          status: 'cancelled',
          status_label: 'Cancelado',
          total: '50.00',
        }),
      ],
    })
    renderOrders()

    expect(await screen.findByRole('heading', { name: 'Meus pedidos' })).toBeInTheDocument()
    expect(await screen.findByText('Aguardando pagamento')).toBeInTheDocument()
    expect(screen.getByText('Cancelado')).toBeInTheDocument()
    expect(screen.getByText(/R\$\s*120,00/)).toBeInTheDocument()
    const link = screen.getByRole('link', {
      name: `Ver detalhe do pedido ${ORDER_ID}`,
    })
    expect(link).toHaveAttribute('href', `/account/orders/${ORDER_ID}`)
    expect(screen.getByText('Página 1 de 2')).toBeInTheDocument()
    expect(fetchOrders).toHaveBeenCalledWith(expect.objectContaining({ page: 1 }))

    await userEvent.setup().click(screen.getByRole('button', { name: 'Próxima' }))
    await waitFor(() => {
      expect(fetchOrders).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 }))
    })
  })

  it('shows empty state and safe retry without inventing orders', async () => {
    fetchOrders.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      count: 0,
      page: 1,
      pageSize: 10,
      pages: 0,
      results: [],
    })
    const view = renderOrders()
    expect(await screen.findByText('Você ainda não tem pedidos.')).toBeInTheDocument()
    expect(screen.queryByText(/R\$/)).not.toBeInTheDocument()
    view.unmount()

    fetchOrders
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        count: 1,
        page: 1,
        pageSize: 10,
        pages: 1,
        results: [summary()],
      })
    renderOrders()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar seus pedidos.',
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('Aguardando pagamento')).toBeInTheDocument()
  })

  it('asks anonymous visitors to sign in and handles verification', async () => {
    auth.status = 'anonymous'
    const view = renderOrders()
    expect(screen.getByRole('heading', { name: 'Meus pedidos' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute(
      'href',
      '/account/login',
    )
    expect(fetchOrders).not.toHaveBeenCalled()
    view.unmount()

    auth.status = 'authenticated'
    fetchOrders.mockResolvedValue({
      kind: 'verification_required',
      status: 403,
      code: 'email_verification_required',
    })
    renderOrders()
    expect(await screen.findByText(/Confirme seu e-mail para ver seus pedidos/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ver instruções de confirmação' }))
      .toHaveAttribute('href', '/account/verify-email')
  })

  it('shows payment method and installment terms in the order list', async () => {
    fetchOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 2,
      page: 1,
      pageSize: 10,
      pages: 1,
      results: [
        summary({
          status: 'paid',
          status_label: 'Pago',
          payment: {
            method: 'card',
            installments: 3,
            status_label: 'Aprovado',
          },
        }),
        summary({
          order_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
          status: 'paid',
          status_label: 'Pago',
          payment: {
            method: 'pix',
            installments: 1,
            status_label: 'Aprovado',
          },
        }),
      ],
    })
    renderOrders()

    expect(await screen.findByText('Cartão de crédito parcelado em 3x')).toBeInTheDocument()
    expect(screen.getByText('Pix à vista')).toBeInTheDocument()
    expect(screen.getAllByText(/Aprovado/)).toHaveLength(2)
  })

  it('shows a safe payment placeholder when the order has no attempt yet', async () => {
    fetchOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 10,
      pages: 1,
      results: [summary()],
    })
    renderOrders()

    expect(await screen.findByText('Aguardando pagamento')).toBeInTheDocument()
    expect(screen.getByText(/Pagamento:\s*ainda não iniciado/)).toBeInTheDocument()
  })

  it('never offers payment or mutation controls in the list', async () => {
    fetchOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 10,
      pages: 1,
      results: [summary()],
    })
    renderOrders()
    expect(await screen.findByText('Aguardando pagamento')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /pagar|pagamento/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /pagar|pagamento/i })).not.toBeInTheDocument()
  })
})
