import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ManagementOrders from './ManagementOrders.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({ useAuth: () => auth }))
vi.mock('../api/orders.js', () => ({
  fetchManagedOrders: vi.fn(),
  fetchManagedOrder: vi.fn(),
  cancelManagedOrder: vi.fn(),
  fetchOrders: vi.fn(),
  fetchOrder: vi.fn(),
  createOrder: vi.fn(),
  cancelOrder: vi.fn(),
}))

import {
  cancelManagedOrder,
  fetchManagedOrder,
  fetchManagedOrders,
} from '../api/orders.js'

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
    item_count: 1,
    created_at: '2026-12-21T22:00:00+00:00',
    reservation_expires_at: '2026-12-21T22:30:00+00:00',
    ...overrides,
  }
}

function detail(overrides = {}) {
  return {
    ...summary(),
    updated_at: '2026-12-21T22:00:00+00:00',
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
    items: [{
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
      options: [],
      physical: {
        weight_kg: '1.250',
        length_cm: '25.00',
        width_cm: '10.00',
        height_cm: '5.00',
      },
      components: [],
    }],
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
    timeline: [{ type: 'created', at: '2026-12-21T22:00:00+00:00' }],
    ...overrides,
  }
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'admin@example.invalid', display_name: 'Admin' },
    capabilities: { can_access_admin: true },
    refresh: vi.fn(),
  }
  fetchManagedOrders.mockResolvedValue({
    kind: 'ok',
    status: 200,
    count: 1,
    page: 1,
    pageSize: 20,
    pages: 1,
    results: [summary()],
  })
  fetchManagedOrder.mockResolvedValue({
    kind: 'ok',
    status: 200,
    order: detail(),
  })
  cancelManagedOrder.mockResolvedValue({
    kind: 'ok',
    status: 200,
    order: detail({
      status: 'cancelled',
      status_label: 'Cancelado',
      cancelled_at: '2026-12-21T22:05:00+00:00',
      timeline: [
        { type: 'created', at: '2026-12-21T22:00:00+00:00' },
        { type: 'cancelled', at: '2026-12-21T22:05:00+00:00' },
      ],
    }),
  })
})

describe('ManagementOrders', () => {
  it('filters by status and period without showing document or address in the list', async () => {
    const user = userEvent.setup()
    render(<ManagementOrders />)
    expect(await screen.findByText('Aguardando pagamento')).toBeInTheDocument()
    expect(screen.queryByText('52998224725')).not.toBeInTheDocument()
    expect(screen.queryByText(/Avenida Paulista/)).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Status'), 'expired')
    await user.type(screen.getByLabelText('Criados a partir de'), '2026-12-01')
    await user.type(screen.getByLabelText('Criados até'), '2026-12-21')
    await user.click(screen.getByRole('button', { name: 'Filtrar' }))
    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(expect.objectContaining({
        page: 1,
        status: 'expired',
        createdFrom: '2026-12-01',
        createdTo: '2026-12-21',
      }))
    })
  })

  it('opens an authorized detail with snapshots and history and cancels with explicit grant', async () => {
    const user = userEvent.setup()
    render(<ManagementOrders />)
    await screen.findByText('Aguardando pagamento')
    await user.click(screen.getByRole('button', {
      name: `Ver detalhe do pedido ${ORDER_ID}`,
    }))

    expect(await screen.findByText('Ana Silva')).toBeInTheDocument()
    expect(screen.getByText(/52998224725/)).toBeInTheDocument()
    expect(screen.getByText(/Avenida Paulista/)).toBeInTheDocument()
    expect(screen.getByText('Faca do Chef')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Histórico' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /pagar|editar/i })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Cancelar pedido' }))
    await waitFor(() => expect(cancelManagedOrder).toHaveBeenCalledWith(ORDER_ID))
    expect(await screen.findByText('Cancelado')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancelar pedido' })).not.toBeInTheDocument()
  })

  it('shows safe errors and retries without losing filters', async () => {
    fetchManagedOrders
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        count: 0,
        page: 1,
        pageSize: 20,
        pages: 0,
        results: [],
      })
    render(<ManagementOrders />)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar os pedidos.',
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('Nenhum pedido encontrado.')).toBeInTheDocument()
  })
})
