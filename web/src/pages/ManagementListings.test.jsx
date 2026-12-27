import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ManagementListings from './ManagementListings.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/managementListings.js', () => ({
  fetchListings: vi.fn(),
  fetchListing: vi.fn(),
  fetchListingOperation: vi.fn(),
  createListing: vi.fn(),
  updateListing: vi.fn(),
  deleteListing: vi.fn(),
  runListingAction: vi.fn(),
}))

vi.mock('../api/managementProducts.js', () => ({
  fetchProducts: vi.fn(),
  fetchProduct: vi.fn(),
  newOperationId: vi.fn(),
}))

const OPERATION = '99999999-9999-4999-8999-999999999999'

import {
  createListing,
  deleteListing,
  fetchListing,
  fetchListingOperation,
  fetchListings,
  runListingAction,
  updateListing,
} from '../api/managementListings.js'
import { pendingStorageKey } from '../lib/listingPending.js'
import {
  fetchProduct,
  fetchProducts,
  newOperationId,
} from '../api/managementProducts.js'

function deferred() {
  let resolve
  let reject
  const promise = new Promise((resolveFn, rejectFn) => {
    resolve = resolveFn
    reject = rejectFn
  })
  return { promise, resolve, reject }
}

function summary(overrides = {}) {
  return {
    id: 1,
    slug: 'faca-heineken',
    state: 'draft',
    featured: false,
    sort_order: 0,
    starts_at: null,
    ends_at: null,
    published_at: null,
    product: {
      id: 1,
      name: 'Faca Heineken',
      description: 'Cabo de madeira',
      is_active: true,
      category: {
        id: 1,
        name: 'Facas',
        path: 'Facas',
        effective_active: true,
        blocked_by: null,
      },
    },
    variant_count: 1,
    sold_out: false,
    price_from: '329.90',
    version: 0,
    created_at: '2026-12-15T12:00:00+00:00',
    updated_at: '2026-12-15T12:00:00+00:00',
    ...overrides,
  }
}

function namedSummary(id, name, state = 'draft') {
  return summary({
    id,
    state,
    slug: `listing-${id}`,
    product: { ...summary().product, id, name },
  })
}

function detail(overrides = {}) {
  return {
    ...summary(),
    variants: [
      {
        id: 11,
        variant_id: 3,
        sku: 'HEI-9',
        label: '9 polegadas',
        attributes: {},
        base_price: '329.90',
        is_active: true,
        stock_quantity: 0,
        offer_price: null,
        commercial_limit: null,
        sort_order: 0,
        effective_price: '329.90',
        discount_percent: null,
        available: false,
      },
    ],
    options: [],
    editable: true,
    ...overrides,
  }
}

function page(items = [], overrides = {}) {
  return {
    kind: 'ok',
    status: 200,
    listings: items,
    count: items.length,
    page: 1,
    pageSize: 20,
    pages: items.length ? 1 : 0,
    ...overrides,
  }
}

const productSummary = {
  id: 1,
  name: 'Faca Heineken',
  description: '',
  category: {
    id: 1,
    name: 'Facas',
    path: 'Facas',
    effective_active: true,
    blocked_by: null,
  },
  image: null,
  is_active: true,
  variant_count: 2,
  created_at: '2026-12-15T12:00:00+00:00',
  updated_at: '2026-12-15T12:00:00+00:00',
}

const productDetail = {
  ...productSummary,
  variants: [
    {
      id: 3,
      product_id: 1,
      sku: 'HEI-9',
      label: '9 polegadas',
      attributes: {},
      base_price: '329.90',
      is_active: true,
      stock_quantity: 0,
      image: null,
      created_at: '2026-12-15T12:00:00+00:00',
      updated_at: '2026-12-15T12:00:00+00:00',
    },
    {
      id: 4,
      product_id: 1,
      sku: 'HEI-10',
      label: '10 polegadas',
      attributes: {},
      base_price: '399.90',
      is_active: true,
      stock_quantity: 5,
      image: null,
      created_at: '2026-12-15T12:00:00+00:00',
      updated_at: '2026-12-15T12:00:00+00:00',
    },
  ],
}

beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
    capabilities: { can_access_admin: true },
    verificationRequired: false,
    refresh: vi.fn(),
    logout: vi.fn(),
  }
  fetchListings.mockResolvedValue(page([summary()]))
  fetchListingOperation.mockResolvedValue({ kind: 'not_found', status: 404 })
  newOperationId.mockReturnValue(OPERATION)
  fetchProducts.mockResolvedValue({ kind: 'ok', products: [productSummary] })
  fetchProduct.mockResolvedValue({ kind: 'ok', product: productDetail })
  createListing.mockResolvedValue({ kind: 'ok', listing: detail() })
  updateListing.mockResolvedValue({ kind: 'ok', listing: detail() })
  deleteListing.mockResolvedValue({ kind: 'ok', status: 200 })
  runListingAction.mockResolvedValue({ kind: 'ok', listing: detail({ state: 'published' }) })
})

afterEach(() => {
  vi.restoreAllMocks()
})

async function openEditorForNewListing(user) {
  await user.click(screen.getByRole('button', { name: 'Novo anúncio' }))
  await user.click(await screen.findByRole('button', { name: 'Selecionar' }))
}

async function selectBothVariants(user) {
  await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
  await user.click(screen.getByRole('checkbox', { name: /HEI-10/ }))
}

describe('ManagementListings', () => {
  it('lists, searches and switches between listing tabs', async () => {
    const user = userEvent.setup()
    render(<ManagementListings />)

    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(screen.getByText('faca-heineken')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Publicados' }))
      .toHaveAttribute('aria-selected', 'true')
    expect(fetchListings).toHaveBeenCalledWith(
      expect.objectContaining({ group: 'published', page: 1 }),
    )

    await user.type(screen.getByLabelText('Buscar anúncios'), 'heineken')
    await user.click(screen.getByRole('tab', { name: 'Rascunhos' }))
    await user.click(screen.getByRole('button', { name: 'Buscar' }))

    await waitFor(() => {
      expect(fetchListings).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: 'heineken', group: 'drafts', page: 1 }),
      )
    })
    expect(screen.getByRole('tab', { name: 'Rascunhos' }))
      .toHaveAttribute('aria-selected', 'true')
  })

  it('shows an authorization error', async () => {
    fetchListings.mockResolvedValue({ kind: 'denied', status: 403 })
    render(<ManagementListings />)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Acesso administrativo negado.',
    )
  })

  it('ignores a late list response after switching users', async () => {
    const first = deferred()
    const second = deferred()
    fetchListings.mockReset()
    fetchListings
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)
    auth.user = { id: 1, email: 'a@example.com', display_name: 'A' }

    const { rerender } = render(<ManagementListings />)
    auth.user = { id: 2, email: 'b@example.com', display_name: 'B' }
    rerender(<ManagementListings key="user-b" />)

    expect(fetchListings).toHaveBeenCalledTimes(2)
    await act(async () => {
      second.resolve(page([summary({ id: 2, slug: 'anuncio-b' })]))
    })
    expect(await screen.findByText('anuncio-b')).toBeInTheDocument()

    await act(async () => {
      first.resolve(page([summary({ id: 1, slug: 'anuncio-a' })]))
    })
    expect(screen.queryByText('anuncio-a')).not.toBeInTheDocument()
  })

  it('saves offer and commercial limit per SKU', async () => {
    const user = userEvent.setup()
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await selectBothVariants(user)
    await user.click(screen.getByRole('tab', { name: 'Preço e limite' }))

    await user.type(
      screen.getByLabelText('Preço de oferta (HEI-9)'), '299,90',
    )
    await user.type(
      screen.getByLabelText('Limite comercial de unidades (HEI-9)'), '2',
    )
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    await waitFor(() => expect(createListing).toHaveBeenCalledTimes(1))
    const payload = createListing.mock.calls[0][0]
    expect(payload.product).toBe(1)
    expect(payload.variants).toEqual([
      { variant: 3, offer_price: '299.90', commercial_limit: 2, sort_order: 0 },
      { variant: 4, offer_price: null, commercial_limit: null, sort_order: 1 },
    ])
    expect(await screen.findByText('Rascunho criado.')).toBeInTheDocument()
  })

  it('blocks an offer at or above the base price before calling the API', async () => {
    const user = userEvent.setup()
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('tab', { name: 'Preço e limite' }))
    await user.type(
      screen.getByLabelText('Preço de oferta (HEI-9)'), '400,00',
    )
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByText('A oferta deve ser menor que o preço-base.'),
    ).toBeInTheDocument()
    expect(createListing).not.toHaveBeenCalled()
  })

  it('shows a server validation error without losing the draft', async () => {
    const user = userEvent.setup()
    createListing.mockResolvedValue({
      kind: 'validation',
      status: 400,
      fields: { offer_price: ['A oferta deve ser menor que o preço-base.'] },
    })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('tab', { name: 'Preço e limite' }))
    await user.type(
      screen.getByLabelText('Preço de oferta (HEI-9)'), '299,90',
    )
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A oferta deve ser menor que o preço-base.',
    )
    expect(
      screen.getByLabelText('Preço de oferta (HEI-9)'),
    ).toHaveValue('299,90')
  })

  it('shows price, offer, availability and featured in each row', async () => {
    fetchListings.mockResolvedValue(page([summary({
      price_from: '299.90',
      discount_percent: '9.09',
      sold_out: true,
      featured: true,
    })]))
    render(<ManagementListings />)

    const info = await screen.findByText(/oferta -9\.09%/)
    expect(info).toHaveTextContent('R$ 299,90')
    expect(info).toHaveTextContent('Esgotado')
    expect(info).toHaveTextContent('Destaque')
  })

  it('steps back when the current page becomes empty', async () => {
    const user = userEvent.setup()
    fetchListings
      .mockResolvedValueOnce(page([summary()], { page: 1, pages: 2, count: 2 }))
      .mockResolvedValueOnce(page([], { page: 2, pages: 1, count: 1 }))
      .mockResolvedValueOnce(page([summary()], { page: 1, pages: 1, count: 1 }))
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Próxima' }))

    await waitFor(() => {
      expect(fetchListings).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1 }),
      )
    })
    expect(fetchListings.mock.calls.map(([params]) => params.page)).toEqual([
      1, 2, 1,
    ])
    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
  })

  it('does not crash when an option has no name', async () => {
    const user = userEvent.setup()
    render(<ManagementListings />)

    await user.click(screen.getByRole('button', { name: 'Novo anúncio' }))
    await user.click(screen.getByRole('tab', { name: 'Opções' }))
    await user.click(screen.getByRole('button', { name: 'Adicionar opção' }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByText('Informe o nome de cada opção.'),
    ).toBeInTheDocument()
    expect(createListing).not.toHaveBeenCalled()
  })

  it('reconciles an uncertain create by receipt before allowing a retry', async () => {
    const user = userEvent.setup()
    fetchListingOperation.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      operation: {
        operation_id: OPERATION,
        kind: 'create',
        action: 'create',
        listing_id: 7,
        resulting_version: null,
      },
    })
    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ id: 7, slug: 'rascunho-reconciliado' }),
    })
    createListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Tentar de novo (mesma operação)' }),
    ).not.toBeInTheDocument()
    expect(createListing).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))

    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(fetchListingOperation).toHaveBeenCalledWith(OPERATION)
    expect(fetchListing).toHaveBeenCalledWith(7)
    expect(createListing).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(pendingStorageKey(1))).toBeNull()
  })

  it('keeps the retry blocked when the receipt read is unavailable', async () => {
    const user = userEvent.setup()
    fetchListingOperation
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        operation: {
          operation_id: OPERATION,
          kind: 'create',
          action: 'create',
          listing_id: 8,
          resulting_version: null,
        },
      })
    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ id: 8 }),
    })
    createListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )

    expect(
      await screen.findByText(/Não foi possível verificar o estado agora/),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Tentar de novo (mesma operação)' }),
    ).not.toBeInTheDocument()
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
  })

  it('reuses the same operation after a successful receipt read finds nothing', async () => {
    const user = userEvent.setup()
    fetchListingOperation.mockResolvedValue({ kind: 'not_found', status: 404 })
    createListing
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', listing: detail() })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )

    const retry = await screen.findByRole('button', {
      name: 'Tentar de novo (mesma operação)',
    })
    await user.click(retry)

    await waitFor(() => expect(createListing).toHaveBeenCalledTimes(2))
    expect(createListing.mock.calls[1][0].operation_id).toBe(OPERATION)
    expect(fetchListingOperation).toHaveBeenCalledWith(OPERATION)
    expect(fetchListing).not.toHaveBeenCalled()
    expect(localStorage.getItem(pendingStorageKey(1))).toBeNull()
  })

  it('reconciles an uncertain pause only from the exact receipt', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([summary({ state: 'published' })]))
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'published', editable: false }),
    })
    runListingAction.mockResolvedValue({ kind: 'uncertain', status: 0 })
    fetchListingOperation.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      operation: {
        operation_id: OPERATION,
        kind: 'action',
        action: 'pause',
        listing_id: 1,
        resulting_version: 1,
      },
    })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()
    expect(fetchListing).toHaveBeenCalledTimes(1)

    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'paused', editable: false }),
    })
    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))

    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(fetchListingOperation).toHaveBeenCalledWith(OPERATION)
    expect(fetchListing).toHaveBeenLastCalledWith(1)
  })

  it('does not declare success from another admin version during an uncertain update', async () => {
    const user = userEvent.setup()
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ version: 0 }),
    })
    updateListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    fetchListingOperation.mockResolvedValue({ kind: 'not_found', status: 404 })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('button', { name: 'Salvar rascunho' }))
    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))

    expect(
      await screen.findByRole('button', { name: 'Tentar de novo (mesma operação)' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByText('Operação confirmada no servidor.'),
    ).not.toBeInTheDocument()
    expect(fetchListing).toHaveBeenCalledTimes(1)
  })

  it('does not confirm a delayed pause while the receipt is absent', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([summary({ state: 'published' })]))
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'published', editable: false }),
    })
    runListingAction.mockResolvedValue({ kind: 'uncertain', status: 0 })
    fetchListingOperation
      .mockResolvedValueOnce({ kind: 'not_found', status: 404 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        operation: {
          operation_id: OPERATION,
          kind: 'action',
          action: 'pause',
          listing_id: 1,
          resulting_version: 1,
        },
      })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )

    expect(
      await screen.findByText(/Ainda não encontramos o recibo/),
    ).toBeInTheDocument()
    expect(
      screen.queryByText('Operação confirmada no servidor.'),
    ).not.toBeInTheDocument()
    expect(fetchListing).toHaveBeenCalledTimes(1)

    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'paused', editable: false }),
    })
    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
  })

  it('keeps the operation blocked while the listing read returns 503 after the receipt', async () => {
    const user = userEvent.setup()
    createListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    fetchListingOperation.mockResolvedValue({
      kind: 'ok',
      status: 200,
      operation: {
        operation_id: OPERATION,
        kind: 'create',
        action: 'create',
        listing_id: 20,
        resulting_version: null,
      },
    })
    fetchListing
      .mockResolvedValueOnce({ kind: 'uncertain', status: 503 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        listing: detail({ id: 20 }),
      })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )

    expect(
      await screen.findByText(/A operação foi confirmada no servidor/),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Tentar de novo (mesma operação)' }),
    ).not.toBeInTheDocument()
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(createListing).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(pendingStorageKey(1))).toBeNull()
  })

  it('keeps the pending operation when the component unmounts mid-request', async () => {
    const user = userEvent.setup()
    const pendingCreate = deferred()
    createListing.mockReturnValueOnce(pendingCreate.promise)
    const first = render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()

    first.unmount()
    await act(async () => {
      pendingCreate.resolve({ kind: 'ok', listing: detail({ id: 30 }) })
    })
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()

    fetchListingOperation.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      operation: {
        operation_id: OPERATION,
        kind: 'create',
        action: 'create',
        listing_id: 30,
        resulting_version: null,
      },
    })
    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ id: 30 }),
    })
    render(<ManagementListings />)
    await screen.findByRole('button', { name: 'Retomar operação pendente' })
  })

  it('keeps the pending create and snapshot after closing the modal', async () => {
    const user = userEvent.setup()
    createListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    fetchListingOperation.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      operation: {
        operation_id: OPERATION,
        kind: 'create',
        action: 'create',
        listing_id: 12,
        resulting_version: null,
      },
    })
    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ id: 12 }),
    })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('tab', { name: 'Preço e limite' }))
    await user.type(
      screen.getByLabelText('Preço de oferta (HEI-9)'), '299,90',
    )
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Fechar' }))
    expect(
      await screen.findByRole('button', { name: 'Retomar operação pendente' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(
      /operação pendente de verificação/,
    )

    await user.click(screen.getByRole('button', { name: 'Retomar operação pendente' }))
    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()
    expect(
      screen.getByLabelText('Preço de oferta (HEI-9)'),
    ).toHaveValue('299,90')
    expect(createListing).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(createListing).toHaveBeenCalledTimes(1)
  })

  it('restores a pending operation after a reload and keeps the same key', async () => {
    const user = userEvent.setup()
    createListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    const first = render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    await screen.findByRole('button', { name: 'Verificar estado' })
    first.unmount()

    fetchListingOperation.mockResolvedValueOnce({ kind: 'not_found', status: 404 })
    createListing.mockResolvedValueOnce({ kind: 'ok', listing: detail() })
    render(<ManagementListings />)

    expect(
      await screen.findByRole('button', { name: 'Retomar operação pendente' }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Retomar operação pendente' }))
    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )
    await screen.findByRole('button', { name: 'Tentar de novo (mesma operação)' })
    await user.click(screen.getByRole('button', { name: 'Tentar de novo (mesma operação)' }))

    await waitFor(() => expect(createListing).toHaveBeenCalledTimes(2))
    expect(createListing.mock.calls[1][0].operation_id).toBe(OPERATION)
  })

  it('binds the pending operation to the administrative identity', async () => {
    const user = userEvent.setup()
    createListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    const first = render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    await screen.findByRole('button', { name: 'Verificar estado' })
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()
    first.unmount()

    auth.user = { id: 2, email: 'b@example.com', display_name: 'B' }
    fetchListings.mockResolvedValue(page([summary()]))
    render(<ManagementListings key="user-b" />)

    expect(
      await screen.findByRole('button', { name: 'Novo anúncio' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Retomar operação pendente' }),
    ).not.toBeInTheDocument()
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()
    expect(localStorage.getItem(pendingStorageKey(2))).toBeNull()
  })

  it('keeps the form on a concurrent edit conflict', async () => {
    const user = userEvent.setup()
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ version: 0 }),
    })
    updateListing.mockResolvedValue({
      kind: 'listing_version_conflict',
      status: 409,
    })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('tab', { name: 'Preço e limite' }))
    await user.type(
      await screen.findByLabelText('Preço de oferta (HEI-9)'), '299,90',
    )
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByText(/O anúncio mudou em outra sessão/),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Preço de oferta (HEI-9)')).toHaveValue(
      '299,90',
    )
    expect(updateListing).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        expected_version: 0,
        operation_id: OPERATION,
      }),
    )
    expect(localStorage.getItem(pendingStorageKey(1))).toBeNull()
  })

  it('keeps an invalid 2xx create response pending for reconciliation', async () => {
    const user = userEvent.setup()
    createListing.mockResolvedValue({ kind: 'invalid_response', status: 200 })
    fetchListingOperation.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      operation: {
        operation_id: OPERATION,
        kind: 'create',
        action: 'create',
        listing_id: 7,
        resulting_version: null,
      },
    })
    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ id: 7 }),
    })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()
    expect(
      JSON.parse(localStorage.getItem(pendingStorageKey(1))).operationId,
    ).toBe(OPERATION)
    expect(createListing).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(createListing).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(pendingStorageKey(1))).toBeNull()
  })

  it('keeps an invalid 2xx update response pending for reconciliation', async () => {
    const user = userEvent.setup()
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ version: 0 }),
    })
    updateListing.mockResolvedValue({ kind: 'invalid_response', status: 200 })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('tab', { name: 'Preço e limite' }))
    await user.type(
      await screen.findByLabelText('Preço de oferta (HEI-9)'), '299,90',
    )
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()
    expect(localStorage.getItem(pendingStorageKey(1))).not.toBeNull()
    expect(updateListing).toHaveBeenCalledTimes(1)
    expect(
      JSON.parse(localStorage.getItem(pendingStorageKey(1))).mode,
    ).toBe('update')
  })

  it('keeps an invalid 2xx action response pending with the same key', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([summary({ state: 'published' })]))
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'published', editable: false }),
    })
    runListingAction
      .mockResolvedValueOnce({ kind: 'invalid_response', status: 200 })
      .mockResolvedValueOnce({
        kind: 'ok',
        listing: detail({ state: 'paused', editable: false }),
      })
    fetchListingOperation.mockResolvedValue({
      kind: 'not_found',
      status: 404,
    })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    await user.click(
      await screen.findByRole('button', {
        name: 'Tentar de novo (mesma operação)',
      }),
    )
    await waitFor(() => expect(runListingAction).toHaveBeenCalledTimes(2))
    expect(runListingAction.mock.calls[1][2]).toEqual({
      operationId: OPERATION,
    })
    expect(
      await screen.findByText('Anúncio pausado.'),
    ).toBeInTheDocument()
  })

  it('fails closed before sending when local storage cannot persist', async () => {
    const user = userEvent.setup()
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {})
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByText(/Nada foi enviado; o rascunho foi preservado/),
    ).toBeInTheDocument()
    expect(createListing).not.toHaveBeenCalled()
    expect(screen.getByRole('checkbox', { name: /HEI-9/ })).toBeChecked()
  })

  it('fails closed when the pending record cannot be read back', async () => {
    const user = userEvent.setup()
    vi.spyOn(Storage.prototype, 'getItem').mockReturnValue(null)
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(
      await screen.findByText(/Nada foi enviado; o rascunho foi preservado/),
    ).toBeInTheDocument()
    expect(createListing).not.toHaveBeenCalled()
  })

  it('fails closed before sending a transition without storage', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([summary({ state: 'published' })]))
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'published', editable: false }),
    })
    render(<ManagementListings />)
    await user.click(await screen.findByRole('button', { name: 'Editar' }))

    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {})
    await user.click(await screen.findByRole('button', { name: 'Pausar' }))

    expect(
      await screen.findByText(/Nada foi enviado; o rascunho foi preservado/),
    ).toBeInTheDocument()
    expect(runListingAction).not.toHaveBeenCalled()
  })

  it('publishes after create using an action receipt that survives reload', async () => {
    const user = userEvent.setup()
    const CREATE_OP = '11111111-1111-4111-8111-111111111111'
    const ACTION_OP = '22222222-2222-4222-8222-222222222222'
    newOperationId
      .mockReturnValueOnce(CREATE_OP)
      .mockReturnValueOnce(ACTION_OP)
    const created = detail({ id: 7, state: 'draft', editable: true })
    createListing.mockResolvedValue({ kind: 'ok', listing: created })
    runListingAction
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        listing: detail({ id: 7, state: 'published', editable: false }),
      })
    const first = render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Publicar' }))
    await screen.findByRole('button', { name: 'Verificar estado' })

    expect(createListing).toHaveBeenCalledTimes(1)
    expect(createListing.mock.calls[0][0].operation_id).toBe(CREATE_OP)
    expect(runListingAction).toHaveBeenCalledWith(
      7, 'publish', expect.objectContaining({ operationId: ACTION_OP }),
    )
    const stored = JSON.parse(localStorage.getItem(pendingStorageKey(1)))
    expect(stored).toMatchObject({
      mode: 'action',
      action: 'publish',
      listingId: 7,
      operationId: ACTION_OP,
    })
    expect(stored.listing.id).toBe(7)
    first.unmount()

    fetchListingOperation.mockResolvedValueOnce({
      kind: 'not_found',
      status: 404,
    })
    render(<ManagementListings />)
    await user.click(
      await screen.findByRole('button', {
        name: 'Retomar operação pendente',
      }),
    )
    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )
    await user.click(
      await screen.findByRole('button', {
        name: 'Tentar de novo (mesma operação)',
      }),
    )

    await waitFor(() => expect(runListingAction).toHaveBeenCalledTimes(2))
    expect(runListingAction.mock.calls[1]).toEqual([
      7,
      'publish',
      expect.objectContaining({ operationId: ACTION_OP }),
    ])
    expect(createListing).toHaveBeenCalledTimes(1)
    expect(updateListing).not.toHaveBeenCalled()
    expect(
      await screen.findByText('Anúncio publicado.'),
    ).toBeInTheDocument()
    expect(localStorage.getItem(pendingStorageKey(1))).toBeNull()
  })

  it('does not transition while the create receipt is still unconfirmed', async () => {
    const user = userEvent.setup()
    createListing.mockResolvedValue({ kind: 'uncertain', status: 0 })
    fetchListingOperation.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      operation: {
        operation_id: OPERATION,
        kind: 'create',
        action: 'create',
        listing_id: 8,
        resulting_version: null,
      },
    })
    fetchListing.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: detail({ id: 8, state: 'draft', editable: true }),
    })
    render(<ManagementListings />)

    await openEditorForNewListing(user)
    await user.click(await screen.findByRole('checkbox', { name: /HEI-9/ }))
    await user.click(screen.getByRole('button', { name: 'Publicar' }))

    expect(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    ).toBeInTheDocument()
    expect(createListing).toHaveBeenCalledTimes(1)
    expect(runListingAction).not.toHaveBeenCalled()
    expect(
      JSON.parse(localStorage.getItem(pendingStorageKey(1))).mode,
    ).toBe('create')

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(createListing).toHaveBeenCalledTimes(1)
    expect(runListingAction).not.toHaveBeenCalled()
  })

  it('offers to republish an ended listing', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([summary({ state: 'published' })]))
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'published', editable: false }),
    })
    runListingAction
      .mockResolvedValueOnce({
        kind: 'ok',
        listing: detail({ state: 'ended', editable: false }),
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        listing: detail({ state: 'published', editable: false }),
      })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('button', { name: 'Encerrar' }))
    expect(await screen.findByRole('button', { name: 'Publicar novamente' }))
      .toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Excluir' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Publicar novamente' }))
    await waitFor(() => {
      expect(runListingAction).toHaveBeenLastCalledWith(
        1, 'republish', expect.objectContaining({ operationId: OPERATION }),
      )
    })
    expect(await screen.findByText('Anúncio publicado novamente.'))
      .toBeInTheDocument()
  })

  it('confirms deletion of an ended listing and closes the editor', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([summary({ state: 'ended' })]))
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({ state: 'ended', editable: false }),
    })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('button', { name: 'Excluir' }))
    const confirmation = screen.getByRole('group', {
      name: 'Confirmar exclusão do anúncio',
    })
    expect(confirmation).toHaveTextContent(
      'Excluir “Faca Heineken”? Esta ação não pode ser desfeita.',
    )
    await user.click(within(confirmation).getByRole('button', { name: 'Cancelar' }))
    expect(deleteListing).not.toHaveBeenCalled()
    expect(screen.queryByRole('group', {
      name: 'Confirmar exclusão do anúncio',
    })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Excluir' }))
    const confirmAgain = screen.getByRole('group', {
      name: 'Confirmar exclusão do anúncio',
    })
    await user.click(within(confirmAgain).getByRole('button', {
      name: 'Confirmar exclusão',
    }))
    await waitFor(() => expect(deleteListing).toHaveBeenCalledWith(1))
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    expect(fetchListings).toHaveBeenCalledTimes(2)
  })

  it('pauses and resumes an existing campaign', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([summary({ state: 'published' })]))
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail({
        state: 'published',
        editable: false,
        published_at: '2026-12-15T13:00:00+00:00',
      }),
    })
    runListingAction
      .mockResolvedValueOnce({ kind: 'ok', listing: detail({ state: 'paused', editable: false }) })
      .mockResolvedValueOnce({ kind: 'ok', listing: detail({ state: 'published', editable: false }) })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    await waitFor(() => {
      expect(runListingAction).toHaveBeenCalledWith(
        1, 'pause', expect.objectContaining({ operationId: OPERATION }),
      )
    })
    expect(await screen.findByText('Anúncio pausado.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Retomar' }))
    await waitFor(() => {
      expect(runListingAction).toHaveBeenLastCalledWith(
        1, 'resume', expect.objectContaining({ operationId: OPERATION }),
      )
    })
  })

  it('selects listings and publishes only eligible drafts with fresh operation ids', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([
      namedSummary(11, 'Faca A', 'draft'),
      namedSummary(12, 'Faca B', 'published'),
      namedSummary(13, 'Faca C', 'draft'),
    ]))
    newOperationId.mockReturnValueOnce('op-1').mockReturnValueOnce('op-2')
    render(<ManagementListings />)

    await user.click(
      await screen.findByRole('checkbox', { name: 'Selecionar Faca A' }),
    )
    await user.click(
      screen.getByRole('checkbox', { name: 'Selecionar Faca B' }),
    )
    await user.click(
      screen.getByRole('checkbox', { name: 'Selecionar Faca C' }),
    )
    expect(screen.getByText('3 selecionado(s)')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Publicar' }))
    await waitFor(() => expect(runListingAction).toHaveBeenCalledTimes(2))
    expect(runListingAction.mock.calls).toEqual([
      [11, 'publish', { operationId: 'op-1' }],
      [13, 'publish', { operationId: 'op-2' }],
    ])
    expect(await screen.findByText(
      '2 anúncio(s) publicado(s); 1 ignorado(s) por situação incompatível.',
    )).toBeInTheDocument()
    expect(fetchListings).toHaveBeenCalledTimes(2)
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Selecionar Faca A' }))
      .not.toBeChecked()
  })

  it('disables actions without eligible rows and supports select all / clear', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([
      namedSummary(11, 'Faca A', 'draft'),
      namedSummary(12, 'Faca B', 'published'),
    ]))
    render(<ManagementListings />)

    await user.click(
      await screen.findByRole('checkbox', { name: 'Selecionar Faca B' }),
    )
    expect(screen.getByRole('button', { name: 'Publicar' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Retomar' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Publicar novamente' }))
      .toBeDisabled()
    expect(screen.getByRole('button', { name: 'Pausar' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Encerrar' })).toBeEnabled()

    await user.click(screen.getByRole('checkbox', {
      name: 'Selecionar todos desta página',
    }))
    expect(screen.getByText('2 selecionado(s)')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Publicar' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: 'Limpar seleção' }))
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Selecionar Faca B' }))
      .not.toBeChecked()
  })

  it('reports partial failure without retrying uncertain items', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue(page([
      namedSummary(11, 'Faca A', 'draft'),
      namedSummary(12, 'Faca B', 'draft'),
      namedSummary(13, 'Faca C', 'draft'),
    ]))
    newOperationId
      .mockReturnValueOnce('op-1')
      .mockReturnValueOnce('op-2')
      .mockReturnValueOnce('op-3')
    runListingAction
      .mockResolvedValueOnce({
        kind: 'ok',
        listing: detail({ state: 'published' }),
      })
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        listing: detail({ state: 'published' }),
      })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('checkbox', {
      name: 'Selecionar todos desta página',
    }))
    await user.click(screen.getByRole('button', { name: 'Publicar' }))

    const alert = await screen.findByText(
      '2 anúncio(s) publicado(s); 1 falharam. '
      + 'Confira a lista antes de tentar de novo.',
    )
    expect(alert).toHaveAttribute('role', 'alert')
    expect(runListingAction).toHaveBeenCalledTimes(3)
    expect(runListingAction.mock.calls).toEqual([
      [11, 'publish', { operationId: 'op-1' }],
      [12, 'publish', { operationId: 'op-2' }],
      [13, 'publish', { operationId: 'op-3' }],
    ])
    expect(fetchListings).toHaveBeenCalledTimes(2)
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
  })

  it('clears selection on page, search and situation tab changes', async () => {
    const user = userEvent.setup()
    const listingA = namedSummary(11, 'Faca A', 'draft')
    const listingB = namedSummary(12, 'Faca B', 'draft')
    fetchListings
      .mockResolvedValueOnce(page([listingA], { page: 1, pages: 2, count: 2 }))
      .mockResolvedValueOnce(page([listingB], { page: 2, pages: 2, count: 2 }))
      .mockResolvedValueOnce(page([listingA, listingB], { page: 1, pages: 1, count: 2 }))
      .mockResolvedValueOnce(page([listingA, listingB], { page: 1, pages: 1, count: 2 }))
    render(<ManagementListings />)

    await user.click(
      await screen.findByRole('checkbox', { name: 'Selecionar Faca A' }),
    )
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    expect(await screen.findByRole('checkbox', { name: 'Selecionar Faca B' }))
      .not.toBeChecked()
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()

    await user.click(
      screen.getByRole('checkbox', { name: 'Selecionar Faca B' }),
    )
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Buscar anúncios'), 'faca')
    await user.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => expect(fetchListings).toHaveBeenCalledTimes(3))
    await user.click(
      await screen.findByRole('checkbox', { name: 'Selecionar Faca A' }),
    )
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Rascunhos' }))
    await waitFor(() => expect(fetchListings).toHaveBeenCalledTimes(4))
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Selecionar Faca A' }))
      .not.toBeChecked()
  })

  it('blocks bulk selection with a pending operation', async () => {
    localStorage.setItem(pendingStorageKey(1), JSON.stringify({
      operationId: OPERATION,
      mode: 'action',
      action: 'publish',
      listingId: 1,
      form: { product: 1 },
    }))
    render(<ManagementListings />)

    expect(await screen.findByRole('checkbox', {
      name: 'Selecionar Faca Heineken',
    })).toBeDisabled()
    expect(screen.getByRole('checkbox', {
      name: 'Selecionar todos desta página',
    })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Editar' })).toBeEnabled()
  })

  it('blocks bulk selection while the editor is open', async () => {
    const user = userEvent.setup()
    fetchListing.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: detail(),
    })
    render(<ManagementListings />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await screen.findByRole('dialog')
    expect(screen.getByRole('checkbox', {
      name: 'Selecionar Faca Heineken',
    })).toBeDisabled()
  })
})
