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
  addManagedOrderToMelhorEnvioCart: vi.fn(),
  discardManagedOrderMelhorEnvioUncertain: vi.fn(),
  purchaseManagedOrderMelhorEnvio: vi.fn(),
  generateManagedOrderMelhorEnvioLabel: vi.fn(),
  printManagedOrderMelhorEnvioLabel: vi.fn(),
  syncManagedOrderMelhorEnvio: vi.fn(),
  fetchOrders: vi.fn(),
  fetchOrder: vi.fn(),
  createOrder: vi.fn(),
  cancelOrder: vi.fn(),
}))

import {
  addManagedOrderToMelhorEnvioCart,
  cancelManagedOrder,
  fetchManagedOrder,
  fetchManagedOrders,
  syncManagedOrderMelhorEnvio,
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
    payment: null,
    shipping_progress: {
      stage: 'not_paid',
      label: 'Pagamento não confirmado',
      alert: '',
    },
    ...overrides,
  }
}

const SHIPMENT_ID = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'

function melhorEnvio(overrides = {}) {
  return {
    version: 0,
    attempt: 1,
    invoice_key: '',
    price_mismatch: false,
    blocked_code: '',
    can_add_to_cart: false,
    can_purchase: false,
    can_generate: false,
    can_print: false,
    can_sync: false,
    can_discard_uncertain: false,
    shipments: [],
    ...overrides,
  }
}

function shipment(overrides = {}) {
  return {
    id: SHIPMENT_ID,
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
    created_at: '2026-12-21T22:00:00+00:00',
    updated_at: '2026-12-21T22:00:00+00:00',
    ...overrides,
  }
}

function paidFixture(envOverrides = {}) {
  return detail({
    status: 'paid',
    status_label: 'Pago',
    paid_at: '2026-12-21T22:01:00+00:00',
    timeline: [
      { type: 'created', at: '2026-12-21T22:00:00+00:00' },
      { type: 'paid', at: '2026-12-21T22:01:00+00:00' },
    ],
    melhor_envio: melhorEnvio(envOverrides),
  })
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
    melhor_envio: melhorEnvio(),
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

  it('shows separate payment and shipping statuses with distinct alerts', async () => {
    fetchManagedOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 20,
      pages: 1,
      results: [summary({
        status: 'paid',
        status_label: 'Pago',
        shipping_progress: {
          stage: 'label_generated',
          label: 'Etiqueta gerada — ainda não enviado',
          alert: '',
        },
      })],
    })
    const { unmount } = render(<ManagementOrders />)
    expect(await screen.findByText('Pago')).toBeInTheDocument()
    const progress = screen.getByText('Etiqueta gerada — ainda não enviado')
    expect(progress).toHaveClass('order-shipping-progress--label_generated')
    expect(screen.getByText('Pagamento')).toBeInTheDocument()
    expect(screen.getByText('Envio')).toBeInTheDocument()
    expect(document.querySelector('.order-shipping-progress--posted')).not.toBeInTheDocument()
    unmount()

    fetchManagedOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 20,
      pages: 1,
      results: [summary({
        status: 'paid',
        status_label: 'Pago',
        shipping_progress: {
          stage: 'attention',
          label: 'Atenção no envio',
          alert: 'Falha no carrinho',
        },
      })],
    })
    render(<ManagementOrders />)
    expect(await screen.findByText('Atenção no envio')).toBeInTheDocument()
    expect(screen.getByText('Falha no carrinho')).toBeInTheDocument()
  })

  it('filters by shipping progress combined with status and applies the shortcut and clear', async () => {
    const user = userEvent.setup()
    render(<ManagementOrders />)
    await screen.findByText('Aguardando pagamento')

    await user.selectOptions(screen.getByLabelText('Status'), 'paid')
    await user.selectOptions(screen.getByLabelText('Andamento do envio'), 'label_generated')
    await user.click(screen.getByRole('button', { name: 'Filtrar' }))
    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(expect.objectContaining({
        page: 1,
        status: 'paid',
        shipping: 'label_generated',
      }))
    })

    await user.click(screen.getByRole('button', { name: 'Pagos e ainda não enviados' }))
    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(expect.objectContaining({
        page: 1,
        status: 'paid',
        shipping: 'not_shipped',
      }))
    })
    expect(screen.getByLabelText('Status')).toHaveValue('paid')
    expect(screen.getByLabelText('Andamento do envio')).toHaveValue('not_shipped')

    await user.click(screen.getByRole('button', { name: 'Limpar filtros' }))
    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(expect.objectContaining({
        page: 1,
        status: '',
        shipping: '',
        createdFrom: '',
        createdTo: '',
      }))
    })
    expect(screen.getByLabelText('Andamento do envio')).toHaveValue('')
  })

  it('preserves the shipping filter when opening and returning from detail', async () => {
    const user = userEvent.setup()
    render(<ManagementOrders />)
    await screen.findByText('Aguardando pagamento')
    await user.selectOptions(screen.getByLabelText('Andamento do envio'), 'posted')
    await user.click(screen.getByRole('button', { name: 'Filtrar' }))
    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(
        expect.objectContaining({ shipping: 'posted' }),
      )
    })
    await user.click(screen.getByRole('button', {
      name: `Ver detalhe do pedido ${ORDER_ID}`,
    }))
    expect(await screen.findByText('Ana Silva')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Voltar à lista' }))
    expect(screen.getByLabelText('Andamento do envio')).toHaveValue('posted')
  })

  it('shows the shipping progress in the detail header above the shipment section', async () => {
    const user = userEvent.setup()
    fetchManagedOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 20,
      pages: 1,
      results: [summary({
        status: 'paid',
        status_label: 'Pago',
        shipping_progress: {
          stage: 'label_generated',
          label: 'Etiqueta gerada — ainda não enviado',
          alert: '',
        },
      })],
    })
    fetchManagedOrder.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: paidFixture({ shipments: [shipment({ status: 'generated', status_label: 'Etiqueta gerada' })] }),
    })
    render(<ManagementOrders />)
    await screen.findByText('Etiqueta gerada — ainda não enviado')
    await user.click(screen.getByRole('button', {
      name: `Ver detalhe do pedido ${ORDER_ID}`,
    }))
    const heading = await screen.findByRole('heading', { name: 'Envio pelo Melhor Envio' })
    const progress = screen.getByText('Etiqueta gerada — ainda não enviado')
    expect(progress).toBeInTheDocument()
    expect(
      progress.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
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

  it('adds a paid order to the Melhor Envio cart, refreshes the detail and preserves filters', async () => {
    const user = userEvent.setup()
    const paid = paidFixture({ can_add_to_cart: true })
    const updated = paidFixture({
      can_add_to_cart: false,
      can_purchase: true,
      can_sync: true,
      shipments: [shipment()],
    })
    const synced = paidFixture({
      can_add_to_cart: false,
      can_generate: true,
      can_sync: true,
      shipments: [shipment({
        status: 'released',
        status_label: 'Liberado',
        purchase_price: '20.00',
      })],
    })
    fetchManagedOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 20,
      pages: 1,
      results: [summary({ status: 'paid', status_label: 'Pago' })],
    })
    fetchManagedOrder.mockResolvedValue({ kind: 'ok', status: 200, order: paid })
    addManagedOrderToMelhorEnvioCart.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: updated,
    })
    syncManagedOrderMelhorEnvio.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: synced,
    })

    render(<ManagementOrders />)
    await screen.findByRole('button', { name: `Ver detalhe do pedido ${ORDER_ID}` })
    await user.selectOptions(screen.getByLabelText('Status'), 'paid')
    await user.click(screen.getByRole('button', { name: 'Filtrar' }))
    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'paid' }),
      )
    })

    await user.click(screen.getByRole('button', {
      name: `Ver detalhe do pedido ${ORDER_ID}`,
    }))
    expect(await screen.findByRole('heading', { name: 'Envio pelo Melhor Envio' }))
      .toBeInTheDocument()
    const key = '1'.repeat(44)
    await user.type(
      screen.getByLabelText('Chave da NF-e (opcional, 44 dígitos)'),
      key,
    )
    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))

    await waitFor(() => {
      expect(addManagedOrderToMelhorEnvioCart).toHaveBeenCalledWith(
        ORDER_ID,
        { invoiceKey: key },
      )
    })
    expect(await screen.findByText('Pendente')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Comprar frete' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Adicionar ao carrinho' }))
      .not.toBeInTheDocument()

    await waitFor(() => {
      expect(fetchManagedOrders.mock.calls.length).toBeGreaterThanOrEqual(3)
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'paid' }),
      )
    })

    await user.click(screen.getByRole('button', { name: 'Atualizar status' }))
    expect(await screen.findByText('Liberado')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Gerar etiqueta' })).toBeInTheDocument()
    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'paid' }),
      )
    })

    await user.click(screen.getByRole('button', { name: 'Voltar à lista' }))
    expect(screen.getByLabelText('Status')).toHaveValue('paid')
  })

  it('shows an accessible safe alert when a shipment action fails and keeps the detail', async () => {
    const user = userEvent.setup()
    const paid = paidFixture({ can_add_to_cart: true })
    fetchManagedOrder.mockResolvedValue({ kind: 'ok', status: 200, order: paid })
    addManagedOrderToMelhorEnvioCart.mockResolvedValue({
      kind: 'provider_unavailable',
      status: 502,
      code: 'melhor_envio_provider_unavailable',
      detail: 'mensagem crua do provedor',
    })

    render(<ManagementOrders />)
    await screen.findByRole('button', { name: `Ver detalhe do pedido ${ORDER_ID}` })
    await user.click(screen.getByRole('button', {
      name: `Ver detalhe do pedido ${ORDER_ID}`,
    }))
    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/Melhor Envio está indisponível/)
    expect(alert.textContent).not.toContain('melhor_envio_provider_unavailable')
    expect(alert.textContent).not.toContain('mensagem crua do provedor')
    expect(screen.getByText('Ana Silva')).toBeInTheDocument()
  })

  it('shows pagination controls with the total even on a single page', async () => {
    render(<ManagementOrders />)

    expect(await screen.findByText('Página 1 de 1 · 1 pedido(s)'))
      .toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled()
  })

  it('navigates between order pages', async () => {
    fetchManagedOrders.mockImplementation(async ({ page }) => ({
      kind: 'ok',
      status: 200,
      count: 25,
      page,
      pageSize: 20,
      pages: 2,
      results: [summary()],
    }))
    const user = userEvent.setup()
    render(<ManagementOrders />)

    expect(await screen.findByText('Página 1 de 2 · 25 pedido(s)'))
      .toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Próxima' }))

    await waitFor(() => {
      expect(fetchManagedOrders).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 2 }),
      )
    })
    expect(await screen.findByText('Página 2 de 2 · 25 pedido(s)'))
      .toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled()
  })
})
