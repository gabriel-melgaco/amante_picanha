import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ListingShippingQuote from './ListingShippingQuote.jsx'
import { useAuth } from '../auth/useAuth.js'
import { fetchAddresses } from '../api/clients.js'
import { estimateShippingQuote } from '../api/shippingQuotes.js'

vi.mock('../auth/useAuth.js', () => ({ useAuth: vi.fn() }))
vi.mock('../api/clients.js', () => ({ fetchAddresses: vi.fn() }))
vi.mock('../api/shippingQuotes.js', () => ({ estimateShippingQuote: vi.fn() }))

const ITEM = {
  listing_id: 2,
  kind: 'single',
  variant_id: 1,
  quantity: 1,
  options: [{ option_id: 2, choice_id: 3 }],
}

const ESTIMATE = {
  postal_code: '01310100',
  subtotal: '189.90',
  options: [{
    service_id: 1,
    company_name: 'Correios',
    service_name: 'PAC',
    custom_price: '20.03',
    custom_delivery_time: 6,
    total_estimated: '209.93',
  }],
}

const ADDRESS = {
  id: 10,
  label: 'Casa',
  postal_code: '01310100',
}

function anonymous() {
  useAuth.mockReturnValue({
    status: 'anonymous',
    user: null,
    verificationRequired: false,
  })
}

function authenticated(userId = 7) {
  useAuth.mockReturnValue({
    status: 'authenticated',
    user: { id: userId },
    verificationRequired: false,
  })
}

function renderQuote(props = {}) {
  return render(
    <ListingShippingQuote
      buildQuoteItem={() => ITEM}
      itemKey="item-1"
      canCalculate
      {...props}
    />,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  anonymous()
  fetchAddresses.mockResolvedValue({
    kind: 'ok',
    status: 200,
    results: [],
    page: 1,
    pageSize: 100,
    hasMore: false,
  })
  estimateShippingQuote.mockResolvedValue({
    kind: 'ok',
    status: 200,
    estimate: ESTIMATE,
  })
})

describe('ListingShippingQuote', () => {
  it('shows the CEP field for anonymous users and displays estimate options', async () => {
    const user = userEvent.setup()
    renderQuote()

    expect(screen.getByRole('heading', { name: 'Calcular frete' })).toBeInTheDocument()
    const input = screen.getByLabelText('CEP')
    expect(input).toHaveAttribute('inputmode', 'numeric')
    expect(input).toHaveAttribute('autocomplete', 'postal-code')

    await user.type(input, '01310-100')
    expect(input).toHaveValue('01310-100')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))

    await waitFor(() => expect(estimateShippingQuote).toHaveBeenCalledTimes(1))
    expect(estimateShippingQuote.mock.calls[0][0]).toEqual({
      postal_code: '01310100',
      items: [ITEM],
    })
    expect(fetchAddresses).not.toHaveBeenCalled()

    expect(await screen.findByText('Correios — PAC')).toBeInTheDocument()
    expect(screen.getByText(/20,03/)).toBeInTheDocument()
    expect(screen.getByText(/Prazo estimado: 6 dia\(s\)/)).toBeInTheDocument()
    expect(screen.getByText('O frete será recalculado no checkout.')).toBeInTheDocument()
    expect(screen.getByText('Frete estimado para CEP 01310-100')).toBeInTheDocument()
  })

  it('uses saved addresses when authenticated and sends the selected address CEP', async () => {
    authenticated(7)
    fetchAddresses.mockResolvedValue({
      kind: 'ok',
      status: 200,
      results: [
        ADDRESS,
        { ...ADDRESS, id: 11, label: 'Trabalho', postal_code: '02002000' },
      ],
      page: 1,
      pageSize: 100,
      hasMore: false,
    })
    const user = userEvent.setup()
    const { rerender } = renderQuote()

    const select = await screen.findByLabelText('Endereço salvo')
    expect(select).toHaveValue('10')
    expect(screen.queryByLabelText('CEP')).not.toBeInTheDocument()
    expect(fetchAddresses).toHaveBeenCalledTimes(1)
    expect(fetchAddresses).toHaveBeenCalledWith(expect.objectContaining({
      page: 1,
      pageSize: 100,
      signal: expect.any(AbortSignal),
    }))

    rerender(
      <ListingShippingQuote
        buildQuoteItem={() => ITEM}
        itemKey="item-1"
        canCalculate
      />,
    )
    expect(fetchAddresses).toHaveBeenCalledTimes(1)

    await user.selectOptions(select, '11')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await waitFor(() => expect(estimateShippingQuote).toHaveBeenCalledTimes(1))
    expect(estimateShippingQuote.mock.calls[0][0]).toEqual({
      postal_code: '02002000',
      items: [ITEM],
    })
  })

  it('falls back to the CEP field when there are no addresses or loading fails', async () => {
    authenticated(7)
    const first = renderQuote()
    expect(await screen.findByLabelText('CEP')).toBeInTheDocument()
    first.unmount()

    authenticated(8)
    fetchAddresses.mockResolvedValue({ kind: 'network', status: 0 })
    renderQuote()
    expect(await screen.findByLabelText('CEP')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Calcular frete' })).toBeDisabled()
    expect(screen.queryByText(/Carregando endereços/)).not.toBeInTheDocument()
  })

  it('shows a local CEP error and disables calculation for invalid CEP', async () => {
    const user = userEvent.setup()
    renderQuote()

    await user.type(screen.getByLabelText('CEP'), '123')

    expect(await screen.findByRole('alert')).toHaveTextContent('CEP deve ter 8 dígitos.')
    expect(screen.getByRole('button', { name: 'Calcular frete' })).toBeDisabled()
    expect(estimateShippingQuote).not.toHaveBeenCalled()
  })

  it('disables the button while loading and maps API failures', async () => {
    let resolveRequest
    estimateShippingQuote.mockReturnValue(new Promise(resolve => {
      resolveRequest = resolve
    }))
    const user = userEvent.setup()
    renderQuote()

    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Calculando frete…')
    expect(screen.getByRole('button', { name: 'Calculando…' })).toBeDisabled()

    resolveRequest({ kind: 'quote_item_unavailable', status: 409 })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Um ou mais itens do carrinho estão indisponíveis para cotação. Revise o carrinho.',
    )
    expect(screen.getByRole('button', { name: 'Calcular frete' })).toBeEnabled()
  })

  it('does not call the API when the item cannot be built', async () => {
    const buildQuoteItem = vi.fn(() => null)
    const user = userEvent.setup()
    renderQuote({ buildQuoteItem })

    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))

    expect(buildQuoteItem).toHaveBeenCalledTimes(1)
    expect(estimateShippingQuote).not.toHaveBeenCalled()
  })

  it('invalidates an in-flight or displayed estimate when itemKey changes', async () => {
    let resolveFirst
    estimateShippingQuote.mockReturnValueOnce(new Promise(resolve => {
      resolveFirst = resolve
    }))
    const user = userEvent.setup()
    const { rerender } = renderQuote({ itemKey: 'item-a' })

    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await waitFor(() => expect(estimateShippingQuote).toHaveBeenCalledTimes(1))
    const firstSignal = estimateShippingQuote.mock.calls[0][1].signal

    rerender(
      <ListingShippingQuote
        buildQuoteItem={() => ITEM}
        itemKey="item-b"
        canCalculate
      />,
    )
    expect(firstSignal.aborted).toBe(true)
    resolveFirst({ kind: 'ok', status: 200, estimate: ESTIMATE })
    await waitFor(() => expect(screen.queryByText('Correios — PAC')).not.toBeInTheDocument())

    estimateShippingQuote.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      estimate: ESTIMATE,
    })
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    expect(await screen.findByText('Correios — PAC')).toBeInTheDocument()

    rerender(
      <ListingShippingQuote
        buildQuoteItem={() => ITEM}
        itemKey="item-c"
        canCalculate
      />,
    )
    expect(screen.queryByText('Correios — PAC')).not.toBeInTheDocument()
  })

  it('disables the action when canCalculate is false and aborts on unmount', async () => {
    const user = userEvent.setup()
    const disabled = renderQuote({ canCalculate: false })
    await user.type(disabled.getByLabelText('CEP'), '01310-100')
    expect(disabled.getByRole('button', { name: 'Calcular frete' })).toBeDisabled()
    disabled.unmount()

    estimateShippingQuote.mockReturnValue(new Promise(() => {}))
    const mounted = renderQuote()
    await user.type(mounted.getByLabelText('CEP'), '01310-100')
    await user.click(mounted.getByRole('button', { name: 'Calcular frete' }))
    await waitFor(() => expect(estimateShippingQuote).toHaveBeenCalledTimes(1))
    const signal = estimateShippingQuote.mock.calls[0][1].signal
    mounted.unmount()
    expect(signal.aborted).toBe(true)
  })
})
