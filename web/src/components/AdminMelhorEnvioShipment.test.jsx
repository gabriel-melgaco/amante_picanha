import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminMelhorEnvioShipment from './AdminMelhorEnvioShipment.jsx'

vi.mock('../api/orders.js', () => ({
  addManagedOrderToMelhorEnvioCart: vi.fn(),
  discardManagedOrderMelhorEnvioUncertain: vi.fn(),
  purchaseManagedOrderMelhorEnvio: vi.fn(),
  generateManagedOrderMelhorEnvioLabel: vi.fn(),
  printManagedOrderMelhorEnvioLabel: vi.fn(),
  syncManagedOrderMelhorEnvio: vi.fn(),
}))

import {
  addManagedOrderToMelhorEnvioCart,
  discardManagedOrderMelhorEnvioUncertain,
  generateManagedOrderMelhorEnvioLabel,
  printManagedOrderMelhorEnvioLabel,
  purchaseManagedOrderMelhorEnvio,
  syncManagedOrderMelhorEnvio,
} from '../api/orders.js'

const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const CREATED_AT = '2026-12-21T22:00:00+00:00'

function shipment(overrides = {}) {
  return {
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
    created_at: CREATED_AT,
    updated_at: CREATED_AT,
    ...overrides,
  }
}

function order(overrides = {}, envOverrides = {}) {
  return {
    order_id: ORDER_ID,
    status: 'paid',
    status_label: 'Pago',
    melhor_envio: {
      version: 1,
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
      shipments: [shipment()],
      ...envOverrides,
    },
    ...overrides,
  }
}

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

let onOrderChange
let onError

function renderShipment(value) {
  return render(
    <AdminMelhorEnvioShipment
      order={value}
      onOrderChange={onOrderChange}
      onError={onError}
    />,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  onOrderChange = vi.fn()
  onError = vi.fn()
})

describe('AdminMelhorEnvioShipment', () => {
  it('shows only the payment warning and no shipping controls for unpaid orders', () => {
    renderShipment(order(
      { status: 'awaiting_payment', status_label: 'Aguardando pagamento' },
      { can_add_to_cart: true, can_purchase: true, can_generate: true },
    ))

    expect(screen.getByRole('heading', { name: 'Envio pelo Melhor Envio' }))
      .toBeInTheDocument()
    expect(screen.getByText('Disponível após a confirmação do pagamento.'))
      .toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })

  it('shows the optional NF-e field and adds an order to the cart', async () => {
    const user = userEvent.setup()
    const updated = order({}, { can_add_to_cart: false, can_purchase: true })
    addManagedOrderToMelhorEnvioCart.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: updated,
    })
    renderShipment(order({}, { can_add_to_cart: true }))

    const input = screen.getByLabelText('Chave da NF-e (opcional, 44 dígitos)')
    expect(input).toHaveAttribute('inputmode', 'numeric')
    expect(input).toHaveAttribute('maxlength', '44')
    expect(screen.getByText('Sem NF-e será usada declaração de conteúdo.'))
      .toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))
    await waitFor(() => {
      expect(addManagedOrderToMelhorEnvioCart).toHaveBeenCalledWith(
        ORDER_ID,
        { invoiceKey: '' },
      )
    })
    expect(onOrderChange).toHaveBeenCalledWith(updated)
  })

  it('sends a 44 digit NF-e key to the cart action', async () => {
    const user = userEvent.setup()
    const key = '1'.repeat(44)
    addManagedOrderToMelhorEnvioCart.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: order(),
    })
    renderShipment(order({}, { can_add_to_cart: true, invoice_key: '' }))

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
  })

  it('validates a short NF-e key locally without calling the API', async () => {
    const user = userEvent.setup()
    renderShipment(order({}, { can_add_to_cart: true }))

    await user.type(
      screen.getByLabelText('Chave da NF-e (opcional, 44 dígitos)'),
      '123',
    )
    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Informe uma chave de NF-e com 44 dígitos/,
    )
    expect(addManagedOrderToMelhorEnvioCart).not.toHaveBeenCalled()
  })

  it('shows a sanitized alert when the cart action fails', async () => {
    const user = userEvent.setup()
    addManagedOrderToMelhorEnvioCart.mockResolvedValue({
      kind: 'provider_unavailable',
      status: 502,
      code: 'melhor_envio_provider_unavailable',
      detail: 'segredo do provedor',
    })
    renderShipment(order({}, { can_add_to_cart: true }))

    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/Melhor Envio está indisponível/)
    expect(alert.textContent).not.toContain('melhor_envio_provider_unavailable')
    expect(alert.textContent).not.toContain('segredo do provedor')
  })

  it('translates a blocked code without exposing the raw code', () => {
    renderShipment(order({}, {
      blocked_code: 'connection_unavailable',
      shipments: [],
    }))

    expect(screen.getByText(/Conecte uma conta do Melhor Envio/))
      .toBeInTheDocument()
    expect(screen.queryByText('connection_unavailable')).not.toBeInTheDocument()
  })

  it('requires inline confirmation to discard an uncertain cart', async () => {
    const user = userEvent.setup()
    const updated = order({}, {
      can_add_to_cart: true,
      can_sync: false,
      shipments: [shipment({
        status: 'cart_failed',
        status_label: 'Falha no carrinho',
        remote_order_id: '',
        cart_price: null,
        protocol: '',
      })],
    })
    discardManagedOrderMelhorEnvioUncertain.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: updated,
    })
    renderShipment(order({}, {
      can_purchase: true,
      can_discard_uncertain: true,
      blocked_code: 'cart_uncertain',
      shipments: [shipment({
        status: 'cart_uncertain',
        status_label: 'Carrinho incerto',
      })],
    }))

    expect(screen.getByText(/Confira o carrinho no Melhor Envio/))
      .toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Comprar frete' }))
      .not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Liberar nova tentativa' }))
    expect(discardManagedOrderMelhorEnvioUncertain).not.toHaveBeenCalled()

    const checkbox = screen.getByRole('checkbox', {
      name: 'Confirmei que não há envio no carrinho',
    })
    const confirm = screen.getByRole('button', { name: 'Confirmar' })
    expect(confirm).toBeDisabled()
    await user.click(confirm)
    expect(discardManagedOrderMelhorEnvioUncertain).not.toHaveBeenCalled()
    await user.click(checkbox)
    expect(confirm).toBeEnabled()
    await user.click(confirm)

    await waitFor(() => {
      expect(discardManagedOrderMelhorEnvioUncertain).toHaveBeenCalledWith(ORDER_ID)
    })
    expect(onOrderChange).toHaveBeenCalledWith(updated)
  })

  it('shows the cart_failed error and allows editing the key to retry', async () => {
    const user = userEvent.setup()
    addManagedOrderToMelhorEnvioCart.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: order(),
    })
    renderShipment(order({}, {
      can_add_to_cart: true,
      shipments: [shipment({
        status: 'cart_failed',
        status_label: 'Falha no carrinho',
        remote_order_id: '',
        cart_price: null,
        protocol: '',
        last_error_code: 'melhor_envio_provider_unavailable',
      })],
    }))

    expect(screen.getByText(/Falha no carrinho/)).toBeInTheDocument()
    expect(screen.getByText(/Melhor Envio está indisponível/)).toBeInTheDocument()
    expect(screen.queryByText('melhor_envio_provider_unavailable'))
      .not.toBeInTheDocument()

    const key = '2'.repeat(44)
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
  })

  it('shows a sanitized error on a pending shipment after purchase rejection', () => {
    renderShipment(order({}, {
      can_purchase: true,
      shipments: [shipment({
        status: 'pending',
        status_label: 'Pendente',
        last_error_code: 'melhor_envio_provider_server_error',
      })],
    }))

    expect(screen.getByText(/erro interno/i)).toBeInTheDocument()
    expect(screen.queryByText('melhor_envio_provider_server_error'))
      .not.toBeInTheDocument()
  })

  it('shows a sanitized error on a released shipment after generate refusal', () => {
    renderShipment(order({}, {
      can_generate: true,
      shipments: [shipment({
        status: 'released',
        status_label: 'Liberado',
        last_error_code: 'melhor_envio_generate_failed',
      })],
    }))

    expect(screen.getByText('O Melhor Envio recusou a geração da etiqueta.'))
      .toBeInTheDocument()
    expect(screen.queryByText('melhor_envio_generate_failed'))
      .not.toBeInTheDocument()
  })

  it('confirms the purchase total inline before calling purchase', async () => {
    const user = userEvent.setup()
    const updated = order({}, {
      can_purchase: false,
      can_generate: true,
      shipments: [shipment({
        status: 'released',
        status_label: 'Liberado',
      })],
    })
    purchaseManagedOrderMelhorEnvio.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: updated,
    })
    renderShipment(order({}, {
      can_purchase: true,
      shipments: [
        shipment({ cart_price: '20.00' }),
        shipment({
          id: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
          volume_index: 1,
          cart_price: '30.50',
        }),
      ],
    }))

    await user.click(screen.getByRole('button', { name: 'Comprar frete' }))
    expect(purchaseManagedOrderMelhorEnvio).not.toHaveBeenCalled()
    expect(screen.getByText('Total: R$ 50,50')).toBeInTheDocument()
    expect(screen.getByText('O valor será debitado da carteira do Melhor Envio.'))
      .toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByText('Total: R$ 50,50')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Comprar frete' })).toBeInTheDocument()
    expect(purchaseManagedOrderMelhorEnvio).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Comprar frete' }))
    await user.click(screen.getByRole('button', { name: 'Confirmar compra' }))
    await waitFor(() => {
      expect(purchaseManagedOrderMelhorEnvio).toHaveBeenCalledWith(ORDER_ID)
    })
    expect(onOrderChange).toHaveBeenCalledWith(updated)
  })

  it('offers only status sync for uncertain purchase and generation', async () => {
    const user = userEvent.setup()
    syncManagedOrderMelhorEnvio.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: order(),
    })
    const { unmount } = renderShipment(order({}, {
      can_purchase: false,
      can_sync: true,
      shipments: [shipment({
        status: 'purchase_uncertain',
        status_label: 'Compra incerta',
      })],
    }))

    expect(screen.getByText('A compra do frete está incerta. Atualize o status antes de tentar novamente.'))
      .toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Comprar frete' }))
      .not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirmar compra' }))
      .not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Atualizar status' }))
    await waitFor(() => expect(syncManagedOrderMelhorEnvio).toHaveBeenCalledWith(ORDER_ID))
    unmount()

    vi.clearAllMocks()
    syncManagedOrderMelhorEnvio.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: order(),
    })
    renderShipment(order({}, {
      can_sync: true,
      shipments: [shipment({
        status: 'generate_uncertain',
        status_label: 'Geração incerta',
      })],
    }))

    const buttons = screen.getAllByRole('button')
    expect(buttons).toHaveLength(1)
    expect(buttons[0]).toHaveTextContent('Atualizar status')
    await user.click(buttons[0])
    await waitFor(() => expect(syncManagedOrderMelhorEnvio).toHaveBeenCalledWith(ORDER_ID))
  })

  it('generates the label from the released state', async () => {
    const user = userEvent.setup()
    const updated = order({}, {
      can_generate: false,
      can_print: true,
      shipments: [shipment({
        status: 'generated',
        status_label: 'Etiqueta gerada',
      })],
    })
    generateManagedOrderMelhorEnvioLabel.mockResolvedValue({
      kind: 'ok',
      status: 200,
      order: updated,
    })
    renderShipment(order({}, {
      can_generate: true,
      shipments: [shipment({ status: 'released', status_label: 'Liberado' })],
    }))

    await user.click(screen.getByRole('button', { name: 'Gerar etiqueta' }))
    await waitFor(() => {
      expect(generateManagedOrderMelhorEnvioLabel).toHaveBeenCalledWith(ORDER_ID)
    })
    expect(onOrderChange).toHaveBeenCalledWith(updated)
  })

  it('prints the label link safely and keeps data when printing fails', async () => {
    const user = userEvent.setup()
    const url = 'https://sandbox.melhorenvio.com.br/etiqueta/abc'
    printManagedOrderMelhorEnvioLabel
      .mockResolvedValueOnce({ kind: 'ok', status: 200, url })
      .mockResolvedValueOnce({ kind: 'invalid_response', status: 200 })
    renderShipment(order({}, {
      can_print: true,
      shipments: [shipment({
        status: 'generated',
        status_label: 'Etiqueta gerada',
        protocol: 'PROTO-IMPRESSAO',
      })],
    }))

    await user.click(screen.getByRole('button', { name: 'Obter link de impressão' }))
    const link = await screen.findByRole('link', { name: 'Abrir etiqueta' })
    expect(link).toHaveAttribute('href', url)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')

    await user.click(screen.getByRole('button', { name: 'Obter link de impressão' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /não foi possível|inválida/i,
    )
    expect(screen.getByRole('link', { name: 'Abrir etiqueta' })).toBeInTheDocument()
    expect(screen.getByText('PROTO-IMPRESSAO')).toBeInTheDocument()
    expect(screen.getByText('Etiqueta gerada')).toBeInTheDocument()
  })

  it('rejects an unsafe print URL returned by a mocked action', async () => {
    const user = userEvent.setup()
    printManagedOrderMelhorEnvioLabel.mockResolvedValue({
      kind: 'ok',
      status: 200,
      url: 'javascript:alert(1)',
    })
    renderShipment(order({}, { can_print: true }))

    await user.click(screen.getByRole('button', { name: 'Obter link de impressão' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Abrir etiqueta' })).not.toBeInTheDocument()
  })

  it('shows price mismatch and safe tracking without blocking label actions', () => {
    renderShipment(order({}, {
      price_mismatch: true,
      can_generate: true,
      can_print: true,
      shipments: [shipment({
        status: 'released',
        status_label: 'Liberado',
        cart_price: '20.00',
        purchase_price: '25.50',
        tracking_code: 'AB123BR',
        tracking_url: 'https://rastreio.example.com/AB123BR',
      })],
    }))

    const mismatch = screen.getByText(
      'O valor cobrado na compra difere do valor do carrinho.',
    )
    expect(mismatch.closest('section')).toHaveTextContent('R$ 20,00')
    expect(mismatch.closest('section')).toHaveTextContent('R$ 25,50')
    expect(screen.getByRole('button', { name: 'Gerar etiqueta' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Obter link de impressão' }))
      .toBeInTheDocument()
    expect(screen.getByText('AB123BR')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: /Rastrear/i })
    expect(link).toHaveAttribute('href', 'https://rastreio.example.com/AB123BR')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('does not render a tracking link for an unsafe URL', () => {
    renderShipment(order({}, {
      shipments: [shipment({
        tracking_code: 'AB123BR',
        tracking_url: 'javascript:alert(1)',
      })],
    }))

    expect(screen.getByText('AB123BR')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Rastrear/i })).not.toBeInTheDocument()
  })

  it('disables controls while an action is pending', async () => {
    const user = userEvent.setup()
    const pending = deferred()
    addManagedOrderToMelhorEnvioCart.mockReturnValue(pending.promise)
    renderShipment(order({}, {
      can_add_to_cart: true,
      can_print: true,
    }))

    const add = screen.getByRole('button', { name: 'Adicionar ao carrinho' })
    const print = screen.getByRole('button', { name: 'Obter link de impressão' })
    await user.click(add)

    expect(add).toBeDisabled()
    expect(print).toBeDisabled()
    expect(screen.getByLabelText('Chave da NF-e (opcional, 44 dígitos)'))
      .toBeDisabled()

    pending.resolve({ kind: 'ok', status: 200, order: order() })
    await waitFor(() => expect(onOrderChange).toHaveBeenCalled())
    await waitFor(() => expect(add).toBeEnabled())
  })
})
