import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ManagementProducts from './ManagementProducts.jsx'
import { imageRecoveryKey, stockRecoveryKey } from '../lib/adminRecovery.js'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/categories.js', () => ({
  fetchManagedCategories: vi.fn(),
}))

vi.mock('../api/managementProducts.js', () => ({
  fetchProducts: vi.fn(),
  fetchProduct: vi.fn(),
  createProduct: vi.fn(),
  updateProduct: vi.fn(),
  createVariant: vi.fn(),
  updateVariant: vi.fn(),
  fetchMovements: vi.fn(),
  recordMovement: vi.fn(),
  uploadProductImage: vi.fn(),
  uploadVariantImage: vi.fn(),
  addProductImage: vi.fn(),
  removeProductImage: vi.fn(),
  setProductImageCover: vi.fn(),
  newOperationId: vi.fn(),
}))

import { fetchManagedCategories } from '../api/categories.js'
import {
  addProductImage,
  createProduct,
  createVariant,
  fetchMovements,
  fetchProduct,
  fetchProducts,
  newOperationId,
  recordMovement,
  removeProductImage,
  setProductImageCover,
  updateProduct,
  updateVariant,
  uploadProductImage,
  uploadVariantImage,
} from '../api/managementProducts.js'

const CREATED_AT = '2026-12-13T12:00:00+00:00'

const category = {
  id: 1,
  name: 'Facas',
  description: '',
  slug: 'facas',
  parent_id: null,
  sort_order: 0,
  is_active: true,
  effective_active: true,
  blocked_by: null,
  path: 'Facas',
  depth: 0,
  created_at: CREATED_AT,
  updated_at: CREATED_AT,
}

const variant9 = {
  id: 11,
  product_id: 1,
  sku: 'HEI-9',
  label: '9 polegadas',
  attributes: { aco: 'carbono' },
  base_price: null,
  shipping_weight_kg: null,
  shipping_length_cm: null,
  shipping_width_cm: null,
  shipping_height_cm: null,
  is_active: true,
  stock_quantity: 5,
  image: null,
  created_at: CREATED_AT,
  updated_at: CREATED_AT,
}

const variant10 = {
  ...variant9,
  id: 12,
  sku: 'HEI-10',
  label: '10 polegadas',
  base_price: '189.90',
  stock_quantity: 2,
}

const product = {
  id: 1,
  name: 'Faca Heineken',
  description: 'Cabo de madeira',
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
  created_at: CREATED_AT,
  updated_at: CREATED_AT,
}

const detail = { ...product, variants: [variant9, variant10] }

const productB = {
  ...product,
  id: 2,
  name: 'Produto B',
  description: '',
  variant_count: 0,
}

const detailB = { ...productB, variants: [] }

const movement = {
  id: 30,
  variant_id: 11,
  type: 'in',
  quantity: 5,
  delta: 5,
  previous_balance: 0,
  resulting_balance: 5,
  reason: 'Compra',
  operator: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
  operation_id: '11111111-1111-4111-8111-111111111111',
  created_at: CREATED_AT,
}

const uploadedImage = {
  id: 50,
  operation_id: '11111111-1111-4111-8111-111111111111',
  url: '/api/management/products/1/image/?v=50',
  width: 10,
  height: 10,
  content_type: 'image/png',
  byte_size: 100,
  created_at: CREATED_AT,
}

function deferred() {
  let resolve
  let reject
  const promise = new Promise((resolveFn, rejectFn) => {
    resolve = resolveFn
    reject = rejectFn
  })
  return { promise, resolve, reject }
}

function renderPage() {
  return render(
    <MemoryRouter>
      <ManagementProducts />
    </MemoryRouter>,
  )
}

async function openDetail(user) {
  await screen.findByText('Faca Heineken')
  await user.click(screen.getAllByRole('button', { name: 'Variantes' })[0])
  await screen.findByText('HEI-9')
}

async function openProductImageTab(user) {
  await openDetail(user)
  const dialog = screen.getByRole('dialog', { name: 'Faca Heineken' })
  await user.click(within(dialog).getByRole('tab', { name: 'Produto' }))
  await within(dialog).findByLabelText('Escolher arquivo')
  return dialog
}

function findStockDialog() {
  return screen.findByRole('dialog', { name: /HEI-9 · 9 polegadas/ })
}

function queryStockDialog() {
  return screen.queryByRole('dialog', { name: /HEI-9 · 9 polegadas/ })
}

beforeEach(() => {
  vi.resetAllMocks()
  sessionStorage.clear()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
    capabilities: { can_access_admin: true },
    refresh: vi.fn(),
  }
  fetchManagedCategories.mockResolvedValue({ kind: 'ok', categories: [category] })
  fetchProducts.mockResolvedValue({
    kind: 'ok',
    products: [product],
    count: 1,
    page: 1,
    pages: 1,
  })
  fetchProduct.mockImplementation(async id => ({
    kind: 'ok',
    product: { ...detail, id },
  }))
  createProduct.mockResolvedValue({
    kind: 'ok',
    product: { ...detail, id: 2, name: 'Novo produto', variants: [] },
  })
  updateProduct.mockResolvedValue({ kind: 'ok', product: detail })
  createVariant.mockResolvedValue({
    kind: 'ok',
    variant: { ...variant10, id: 13, sku: 'HEI-12' },
  })
  updateVariant.mockImplementation(async (productId, variantId, payload) => ({
    kind: 'ok',
    variant: {
      ...(variantId === 12 ? variant10 : variant9),
      ...payload,
      id: variantId,
      product_id: productId,
    },
  }))
  updateProduct.mockResolvedValue({ kind: 'ok', product: detail })
  fetchMovements.mockResolvedValue({
    kind: 'ok',
    movements: [movement],
    count: 1,
    page: 1,
    pages: 1,
  })
  recordMovement.mockResolvedValue({
    kind: 'ok',
    movement,
    replayed: false,
  })
  uploadProductImage.mockResolvedValue({ kind: 'ok', image: uploadedImage })
  newOperationId
    .mockReturnValueOnce('11111111-1111-4111-8111-111111111111')
    .mockReturnValue('22222222-2222-4222-8222-222222222222')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('ManagementProducts', () => {
  it('lists products, searches and paginates', async () => {
    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(screen.getByText('Cabo de madeira')).toBeInTheDocument()

    await user.type(screen.getByLabelText('Buscar produtos'), 'heineken')
    await user.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => {
      expect(fetchProducts).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: 'heineken', page: 1 }),
      )
    })
  })

  it('shows the main photo on the left of each product row with a fallback', async () => {
    const productWithImage = { ...product, image: uploadedImage }
    fetchProducts.mockResolvedValueOnce({
      kind: 'ok',
      products: [productWithImage, productB],
      count: 2,
      page: 1,
      pages: 1,
    })
    renderPage()

    const name = await screen.findByText('Faca Heineken')
    const row = name.closest('.product-row')
    const thumb = row.querySelector('.product-thumb')
    expect(thumb).toBeInTheDocument()
    expect(row.firstElementChild).toContainElement(thumb)
    expect(thumb.querySelector('img')).toHaveAttribute('src', uploadedImage.url)

    const otherRow = screen.getByText('Produto B').closest('.product-row')
    expect(within(otherRow).getByText('Sem foto')).toBeInTheDocument()
    expect(otherRow.querySelector('img')).not.toBeInTheDocument()
  })

  it('shows a loading animation on the product thumbnail until the image loads', async () => {
    fetchProducts.mockResolvedValueOnce({
      kind: 'ok',
      products: [{ ...product, image: uploadedImage }],
      count: 1,
      page: 1,
      pages: 1,
    })
    renderPage()

    const row = (await screen.findByText('Faca Heineken')).closest('.product-row')
    const thumb = row.querySelector('.product-thumb')
    const img = thumb.querySelector('img')
    expect(img).toHaveAttribute('src', uploadedImage.url)
    expect(thumb.querySelector('.product-thumb__loading')).toBeInTheDocument()

    fireEvent.load(img)
    expect(thumb.querySelector('.product-thumb__loading')).not.toBeInTheDocument()
  })

  it('stops the thumbnail loading state and shows the fallback when the image fails', async () => {
    fetchProducts.mockResolvedValueOnce({
      kind: 'ok',
      products: [{ ...product, image: uploadedImage }],
      count: 1,
      page: 1,
      pages: 1,
    })
    renderPage()

    const row = (await screen.findByText('Faca Heineken')).closest('.product-row')
    const thumb = row.querySelector('.product-thumb')
    fireEvent.error(thumb.querySelector('img'))

    expect(thumb.querySelector('.product-thumb__loading')).not.toBeInTheDocument()
    expect(within(thumb).getByText('Sem foto')).toBeInTheDocument()
    expect(thumb.querySelector('img')).not.toBeInTheDocument()
  })

  it('opens product create and edit in a tabbed modal and preserves drafts across tabs', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getByRole('button', { name: 'Novo produto' }))
    let dialog = await screen.findByRole('dialog', { name: 'Novo produto' })
    expect(within(dialog).getByLabelText('Nome')).toHaveValue('')
    expect(within(dialog).queryByRole('tab', { name: 'Variantes' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Nome')).toBe(within(dialog).getByLabelText('Nome'))
    await user.click(within(dialog).getByRole('button', { name: 'Fechar' }))
    expect(screen.queryByRole('dialog', { name: 'Novo produto' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Editar' }))
    dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    expect(within(dialog).getByRole('tab', { name: 'Produto' })).toHaveAttribute('aria-selected', 'true')
    const nameInput = within(dialog).getByLabelText('Nome')
    await user.clear(nameInput)
    await user.type(nameInput, 'Faca em rascunho')
    await user.click(within(dialog).getByRole('tab', { name: 'Variantes' }))
    expect(await within(dialog).findByText('HEI-9')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('tab', { name: 'Produto' }))
    expect(within(dialog).getByLabelText('Nome')).toHaveValue('Faca em rascunho')
  })

  it('opens the variants tab from the table and closes with Escape or backdrop', async () => {
    const user = userEvent.setup()
    const view = renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getByRole('button', { name: 'Variantes' }))
    let dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    expect(within(dialog).getByRole('tab', { name: 'Variantes' })).toHaveAttribute('aria-selected', 'true')
    expect(await within(dialog).findByText('HEI-9')).toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'Faca Heineken' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Editar' }))
    dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    await user.click(dialog.parentElement)
    expect(screen.queryByRole('dialog', { name: 'Faca Heineken' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Editar' }))
    dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    expect(dialog).toBeInTheDocument()
    expect(view.container.querySelectorAll('.product-form')).toHaveLength(1)
    expect(dialog).toContainElement(view.container.querySelector('.product-form'))
  })

  it('focuses the modal and returns focus to the opener when it closes', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    const editButton = screen.getByRole('button', { name: 'Editar' })
    await user.click(editButton)
    const dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    expect(within(dialog).getByRole('heading', { name: 'Faca Heineken' })).toHaveFocus()

    await user.click(within(dialog).getByRole('button', { name: 'Fechar' }))
    expect(editButton).toHaveFocus()
  })

  it('does not close the product modal while saving', async () => {
    const pendingSave = deferred()
    updateProduct.mockReturnValueOnce(pendingSave.promise)
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getByRole('button', { name: 'Editar' }))
    const dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    await user.click(within(dialog).getByRole('button', { name: 'Salvar produto' }))
    await user.click(within(dialog).getByRole('button', { name: 'Fechar' }))
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog', { name: 'Faca Heineken' })).toBeInTheDocument()

    await act(async () => {
      pendingSave.resolve({ kind: 'ok', product: detail })
    })
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Faca Heineken' })).not.toBeInTheDocument()
    })
  })

  it('shows a detail load error inside the modal and retries', async () => {
    fetchProduct
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getByRole('button', { name: 'Variantes' }))
    const dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    expect(
      await within(dialog).findByRole('alert'),
    ).toHaveTextContent(/Não foi possível conectar/)

    await user.click(within(dialog).getByRole('button', { name: 'Tentar de novo' }))
    expect(await within(dialog).findByText('HEI-9')).toBeInTheDocument()
  })

  it('creates a product and shows validation errors first', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getByRole('button', { name: 'Novo produto' }))
    await user.click(screen.getByRole('button', { name: 'Criar produto' }))
    expect(screen.getByText('Informe o nome do produto.')).toBeInTheDocument()
    expect(screen.getByText('Escolha uma categoria.')).toBeInTheDocument()
    expect(createProduct).not.toHaveBeenCalled()

    await user.type(screen.getByLabelText('Nome'), 'Faca Nova')
    await user.selectOptions(screen.getByLabelText('Categoria'), '1')
    await user.click(screen.getByRole('button', { name: 'Criar produto' }))

    await waitFor(() => {
      expect(createProduct).toHaveBeenCalledWith({
        name: 'Faca Nova',
        description: '',
        category: 1,
        is_active: true,
      })
    })
    expect(await screen.findByText('Produto criado.')).toBeInTheDocument()
  })

  it('edits a product', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getAllByRole('button', { name: 'Editar' })[0])
    expect(screen.getByLabelText('Nome')).toHaveValue('Faca Heineken')
    await user.clear(screen.getByLabelText('Nome'))
    await user.type(screen.getByLabelText('Nome'), 'Faca Editada')
    await user.click(screen.getByRole('button', { name: 'Salvar produto' }))

    await waitFor(() => {
      expect(updateProduct).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ name: 'Faca Editada' }),
      )
    })
    expect(await screen.findByText('Produto atualizado.')).toBeInTheDocument()
  })

  it('keeps the draft and blocks other editors while a save is pending', async () => {
    const pending = deferred()
    createProduct.mockReturnValueOnce(pending.promise)
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getByRole('button', { name: 'Novo produto' }))
    await user.type(screen.getByLabelText('Nome'), 'Faca em espera')
    await user.selectOptions(screen.getByLabelText('Categoria'), '1')
    await user.click(screen.getByRole('button', { name: 'Criar produto' }))

    expect(
      await screen.findByRole('button', { name: 'Salvando…' }),
    ).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Novo produto' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Editar' })).toBeDisabled()
    expect(screen.getByLabelText('Nome')).toHaveValue('Faca em espera')

    pending.resolve({
      kind: 'ok',
      product: { ...detail, id: 2, variants: [] },
    })
    expect(await screen.findByText('Produto criado.')).toBeInTheDocument()
  })

  it('applies category, status and name ordering filters and clears them', async () => {
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [product],
      count: 3,
      page: 1,
      pages: 3,
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.selectOptions(screen.getByLabelText('Filtrar por categoria'), '1')
    await user.selectOptions(screen.getByLabelText('Situação'), 'false')
    await user.selectOptions(screen.getByLabelText('Ordenar por'), '-name')
    expect(fetchProducts).not.toHaveBeenCalledWith(
      expect.objectContaining({ category: '1' }),
    )

    await user.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => {
      expect(fetchProducts).toHaveBeenLastCalledWith(
        expect.objectContaining({
          q: '',
          category: '1',
          isActive: 'false',
          ordering: '-name',
          page: 1,
        }),
      )
    })

    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    await waitFor(() => {
      expect(fetchProducts).toHaveBeenLastCalledWith(
        expect.objectContaining({
          category: '1',
          isActive: 'false',
          ordering: '-name',
          page: 2,
        }),
      )
    })

    await user.click(screen.getByRole('button', { name: 'Limpar' }))
    await waitFor(() => {
      expect(fetchProducts).toHaveBeenLastCalledWith(
        expect.objectContaining({
          q: '',
          category: '',
          isActive: '',
          ordering: 'name',
          page: 1,
        }),
      )
    })
    expect(screen.getByLabelText('Filtrar por categoria')).toHaveValue('')
    expect(screen.getByLabelText('Situação')).toHaveValue('')
    expect(screen.getByLabelText('Ordenar por')).toHaveValue('name')
  })

  it('deactivates every selected product and clears the selection', async () => {
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [product, productB],
      count: 2,
      page: 1,
      pages: 1,
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Produto B')

    await user.click(screen.getByLabelText('Selecionar Faca Heineken'))
    await user.click(screen.getByLabelText('Selecionar Produto B'))
    expect(screen.getByText('2 selecionado(s)')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Desativar' }))

    await waitFor(() => expect(updateProduct).toHaveBeenCalledTimes(2))
    expect(updateProduct).toHaveBeenNthCalledWith(1, 1, { is_active: false })
    expect(updateProduct).toHaveBeenNthCalledWith(2, 2, { is_active: false })
    expect(
      await screen.findByText(/2 produto\(s\) desativado\(s\)/),
    ).toBeInTheDocument()
    expect(screen.queryByText('2 selecionado(s)')).not.toBeInTheDocument()
  })

  it('selects the whole page and reports a partial bulk failure', async () => {
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [product, productB],
      count: 2,
      page: 1,
      pages: 1,
    })
    updateProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Produto B')

    await user.click(screen.getByLabelText('Selecionar todos desta página'))
    expect(screen.getByLabelText('Selecionar Faca Heineken')).toBeChecked()
    expect(screen.getByLabelText('Selecionar Produto B')).toBeChecked()
    await user.click(screen.getByRole('button', { name: 'Ativar' }))

    expect(
      await screen.findByText(/1 produto\(s\) ativado\(s\)/),
    ).toBeInTheDocument()
    expect(screen.getByText(/1 falharam/)).toBeInTheDocument()
    expect(updateProduct).toHaveBeenNthCalledWith(1, 1, { is_active: true })
    expect(updateProduct).toHaveBeenNthCalledWith(2, 2, { is_active: true })
  })

  it('duplicates a product with a copy suffix within the name limit', async () => {
    const longName = 'F'.repeat(120)
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [{ ...product, name: longName }],
      count: 1,
      page: 1,
      pages: 1,
    })
    createProduct.mockResolvedValueOnce({
      kind: 'ok',
      product: { ...detail, id: 2, name: 'F'.repeat(112) + ' (cópia)' },
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText(longName)

    await user.click(screen.getByRole('button', { name: `Duplicar ${longName}` }))

    await waitFor(() => expect(createProduct).toHaveBeenCalledTimes(1))
    const payload = createProduct.mock.calls[0][0]
    expect(payload.name).toHaveLength(120)
    expect(payload.name.endsWith(' (cópia)')).toBe(true)
    expect(payload).toEqual({
      name: payload.name,
      description: 'Cabo de madeira',
      category: 1,
      is_active: true,
    })
    expect(await screen.findByText(/Cópia criada/)).toBeInTheDocument()
  })

  it('duplicates the selected products and reports partial failures', async () => {
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [product, productB],
      count: 2,
      page: 1,
      pages: 1,
    })
    createProduct
      .mockResolvedValueOnce({
        kind: 'ok',
        product: { ...detail, id: 2, name: 'Faca Heineken (cópia)' },
      })
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Produto B')

    await user.click(screen.getByLabelText('Selecionar Faca Heineken'))
    await user.click(screen.getByLabelText('Selecionar Produto B'))
    await user.click(screen.getByRole('button', { name: 'Duplicar selecionados' }))

    await waitFor(() => expect(createProduct).toHaveBeenCalledTimes(2))
    expect(createProduct.mock.calls[0][0]).toMatchObject({
      name: 'Faca Heineken (cópia)',
      category: 1,
      is_active: true,
    })
    expect(createProduct.mock.calls[1][0]).toMatchObject({
      name: 'Produto B (cópia)',
      category: 1,
      is_active: true,
    })
    expect(
      await screen.findByText(/1 cópia\(s\) criada\(s\)/),
    ).toBeInTheDocument()
    expect(screen.getByText(/1 falharam/)).toBeInTheDocument()
  })

  it('drops the selection when the page changes', async () => {
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [product],
      count: 2,
      page: 1,
      pages: 2,
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')

    await user.click(screen.getByLabelText('Selecionar Faca Heineken'))
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Próxima' }))

    await waitFor(() => {
      expect(screen.queryByText('1 selecionado(s)')).not.toBeInTheDocument()
    })
  })

  it('shows a blocked category without hiding the historical product', async () => {
    fetchProducts.mockResolvedValueOnce({
      kind: 'ok',
      products: [{
        ...product,
        category: {
          ...product.category,
          effective_active: false,
          blocked_by: { id: 9, name: 'Raiz' },
        },
      }],
      count: 1,
      page: 1,
      pages: 1,
    })
    renderPage()

    expect(await screen.findByText('Bloqueada por Raiz')).toBeInTheDocument()
  })

  it('lists two independent variants and creates another one', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    expect(screen.getByText('HEI-9')).toBeInTheDocument()
    expect(screen.getByText('HEI-10')).toBeInTheDocument()
    expect(screen.getByText('9 polegadas')).toBeInTheDocument()
    expect(screen.getByText('10 polegadas')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Adicionar variante' }))
    await user.type(screen.getByLabelText('SKU'), 'HEI-12')
    await user.type(screen.getByLabelText('Rótulo'), '12 polegadas')
    await user.click(screen.getByRole('button', { name: 'Criar variante' }))

    await waitFor(() => {
      expect(createVariant).toHaveBeenCalledWith(1, {
        sku: 'HEI-12',
        label: '12 polegadas',
        attributes: {},
        is_active: true,
      })
    })
    expect(await screen.findByText('Variante criada.')).toBeInTheDocument()
    expect(
      within(screen.getByRole('dialog', { name: 'Faca Heineken' }))
        .getByText('Variante criada.'),
    ).toBeInTheDocument()
  })

  it('edits a variant', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    expect(screen.getByLabelText('SKU')).toHaveValue('HEI-9')
    await user.clear(screen.getByLabelText('SKU'))
    await user.type(screen.getByLabelText('SKU'), 'HEI-9X')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    await waitFor(() => {
      expect(updateVariant).toHaveBeenCalledWith(
        1,
        11,
        expect.objectContaining({ sku: 'HEI-9X', label: '9 polegadas' }),
      )
    })
    expect(await screen.findByText('Variante atualizada.')).toBeInTheDocument()
  })

  it('shows each variant base price in BRL and drafts as not defined', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    const variants = screen.getByRole('region', { name: 'Variantes' })
    expect(within(variants).getByText('Não definido')).toBeInTheDocument()
    expect(within(variants).getByText('R$ 189,90')).toBeInTheDocument()
  })

  it('creates a variant with a Brazilian base price normalized without floats', async () => {
    createVariant.mockResolvedValueOnce({
      kind: 'ok',
      variant: {
        ...variant10,
        id: 13,
        sku: 'HEI-12',
        base_price: '1234.56',
      },
    })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getByRole('button', { name: 'Adicionar variante' }))
    await user.type(screen.getByLabelText('SKU'), 'HEI-12')
    await user.type(screen.getByLabelText('Rótulo'), '12 polegadas')
    await user.type(screen.getByLabelText('Preço-base (BRL)'), '1.234,56')
    await user.click(screen.getByRole('button', { name: 'Criar variante' }))

    await waitFor(() => {
      expect(createVariant).toHaveBeenCalledWith(1, {
        sku: 'HEI-12',
        label: '12 polegadas',
        attributes: {},
        is_active: true,
        base_price: '1234.56',
      })
    })
    expect(await screen.findByText('Variante criada.')).toBeInTheDocument()
  })

  it('edits only a changed base price and leaves drafts untouched', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    const input = screen.getByLabelText('Preço-base (BRL)')
    expect(input).toHaveValue('189,90')
    await user.clear(input)
    await user.type(input, '199,90')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    await waitFor(() => {
      expect(updateVariant).toHaveBeenCalledWith(
        1,
        12,
        expect.objectContaining({ base_price: '199.90' }),
      )
    })
    const payload = updateVariant.mock.calls[0][2]
    expect(payload).not.toHaveProperty('stock_quantity')
    expect(payload).not.toHaveProperty('image')
    expect(payload).not.toHaveProperty('foo')

    updateVariant.mockClear()
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    await user.clear(screen.getByLabelText('SKU'))
    await user.type(screen.getByLabelText('SKU'), 'HEI-10X')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    await waitFor(() => expect(updateVariant).toHaveBeenCalledTimes(1))
    expect(updateVariant.mock.calls[0][2]).not.toHaveProperty('base_price')
  })

  it('edits shipping fields in pt-BR and sends canonical partial profile', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    expect(screen.getByText('Expedição')).toBeInTheDocument()
    expect(
      screen.getByText(/não são medidas da faca nua/i),
    ).toBeInTheDocument()
    await user.type(screen.getByLabelText('Peso protegido (kg)'), '1,25')
    await user.type(screen.getByLabelText('Comprimento protegido (cm)'), '32,5')
    await user.type(screen.getByLabelText('Largura protegida (cm)'), '12,40')
    await user.type(screen.getByLabelText('Altura protegida (cm)'), '5,3')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    await waitFor(() => {
      expect(updateVariant).toHaveBeenCalledWith(
        1,
        12,
        expect.objectContaining({
          shipping_weight_kg: '1.250',
          shipping_length_cm: '32.50',
          shipping_width_cm: '12.40',
          shipping_height_cm: '5.30',
        }),
      )
    })
    const payload = updateVariant.mock.calls[0][2]
    expect(payload).not.toHaveProperty('stock_quantity')
    expect(payload).not.toHaveProperty('image')
  })

  it('clears shipping fields and rejects malformed decimals before saving', async () => {
    updateVariant.mockClear()
    fetchProduct.mockResolvedValue({
      kind: 'ok',
      product: {
        ...detail,
        variants: [{
          ...variant9,
          shipping_weight_kg: '1.250',
          shipping_length_cm: '32.50',
        }, variant10],
      },
    })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])

    const weight = screen.getByLabelText('Peso protegido (kg)')
    expect(weight).toHaveValue('1,250')
    await user.clear(weight)
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))
    await waitFor(() => {
      expect(updateVariant).toHaveBeenCalledWith(
        1,
        11,
        expect.objectContaining({ shipping_weight_kg: null }),
      )
    })

    updateVariant.mockClear()
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    const invalid = screen.getByLabelText('Peso protegido (kg)')
    await user.clear(invalid)
    await user.type(invalid, '1,2345')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))
    expect(await screen.findByText(/3 casas decimais/)).toBeInTheDocument()
    expect(updateVariant).not.toHaveBeenCalled()
  })

  it('clears a base price explicitly to return to draft', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    await user.click(screen.getByRole('button', { name: 'Limpar preço' }))
    expect(screen.getByLabelText('Preço-base (BRL)')).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    await waitFor(() => {
      expect(updateVariant).toHaveBeenCalledWith(
        1,
        12,
        expect.objectContaining({ base_price: null }),
      )
    })
  })

  it('rejects malformed, excessive or zero base prices before saving', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    const input = screen.getByLabelText('Preço-base (BRL)')

    await user.clear(input)
    await user.type(input, '12,345')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))
    expect(await screen.findByText(/duas casas decimais/)).toBeInTheDocument()
    expect(updateVariant).not.toHaveBeenCalled()

    await user.clear(input)
    await user.type(input, '0,00')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))
    expect(await screen.findByText(/maior que zero/)).toBeInTheDocument()
    expect(updateVariant).not.toHaveBeenCalled()

    await user.clear(input)
    await user.type(input, '10000000000,00')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))
    expect(await screen.findByText(/limite/)).toBeInTheDocument()
    expect(updateVariant).not.toHaveBeenCalled()
  })

  it('shows a server base-price field error inside the same form', async () => {
    updateVariant.mockResolvedValueOnce({
      kind: 'validation',
      status: 400,
      fields: { base_price: ['O preço-base excede o limite permitido.'] },
    })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    const input = screen.getByLabelText('Preço-base (BRL)')
    await user.clear(input)
    await user.type(input, '199,90')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    expect(
      await screen.findByText('O preço-base excede o limite permitido.'),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Preço-base (BRL)')).toHaveValue('199,90')
    expect(screen.getByLabelText('SKU')).toHaveValue('HEI-10')
  })

  it('confirms an uncertain price edit by reading the persisted variant', async () => {
    updateVariant.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockResolvedValueOnce({
        kind: 'ok',
        product: {
          ...detail,
          variants: [
            variant9,
            { ...variant10, base_price: '199.90' },
          ],
        },
      })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    const input = screen.getByLabelText('Preço-base (BRL)')
    await user.clear(input)
    await user.type(input, '199,90')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    expect(await screen.findByText('Variante atualizada.')).toBeInTheDocument()
    expect(updateVariant).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Salvar variante' })).not.toBeInTheDocument()
    expect(within(variants).getByText('R$ 199,90')).toBeInTheDocument()
  })

  it('does not release an uncertain price edit until a successful read confirms it', async () => {
    updateVariant.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    const input = screen.getByLabelText('Preço-base (BRL)')
    await user.clear(input)
    await user.type(input, '199,90')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    expect(
      await screen.findByRole('button', { name: 'Verificar variante' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Salvar variante' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))
    expect(updateVariant).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Verificar variante' }))
    expect(
      await screen.findByRole('button', { name: 'Voltar a editar' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/não confirmou os dados enviados/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Salvar variante' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Voltar a editar' }))
    expect(screen.getByRole('button', { name: 'Salvar variante' })).not.toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))
    await waitFor(() => expect(updateVariant).toHaveBeenCalledTimes(2))
  })

  it('does not duplicate an uncertain variant creation without a successful read', async () => {
    createVariant.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getByRole('button', { name: 'Adicionar variante' }))
    await user.type(screen.getByLabelText('SKU'), 'HEI-12')
    await user.type(screen.getByLabelText('Rótulo'), '12 polegadas')
    await user.type(screen.getByLabelText('Preço-base (BRL)'), '1234,56')
    await user.click(screen.getByRole('button', { name: 'Criar variante' }))

    expect(
      await screen.findByRole('button', { name: 'Verificar variante' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Criar variante' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Criar variante' }))
    expect(createVariant).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Verificar variante' }))
    expect(
      await screen.findByRole('button', { name: 'Voltar a editar' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/não confirmou os dados enviados/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Criar variante' })).toBeDisabled()
    expect(createVariant).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Voltar a editar' }))
    expect(screen.getByRole('button', { name: 'Criar variante' })).not.toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Criar variante' }))
    await waitFor(() => expect(createVariant).toHaveBeenCalledTimes(2))
  })

  it('confirms an uncertain variant creation by reading the saved SKU', async () => {
    createVariant.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockResolvedValueOnce({
        kind: 'ok',
        product: {
          ...detail,
          variants: [
            variant9,
            variant10,
            {
              ...variant10,
              id: 13,
              sku: 'HEI-12',
              label: '12 polegadas',
              attributes: {},
              base_price: '1234.56',
            },
          ],
        },
      })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getByRole('button', { name: 'Adicionar variante' }))
    await user.type(screen.getByLabelText('SKU'), 'HEI-12')
    await user.type(screen.getByLabelText('Rótulo'), '12 polegadas')
    await user.type(screen.getByLabelText('Preço-base (BRL)'), '1234,56')
    await user.click(screen.getByRole('button', { name: 'Criar variante' }))

    expect(await screen.findByText('Variante criada.')).toBeInTheDocument()
    expect(createVariant).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Criar variante' })).not.toBeInTheDocument()
  })

  it('does not report success for a delayed result from another variant', async () => {
    updateVariant.mockResolvedValueOnce({
      kind: 'ok',
      variant: { ...variant10, id: 99, base_price: '199.90' },
    })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    const variants = screen.getByRole('region', { name: 'Variantes' })

    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    const input = screen.getByLabelText('Preço-base (BRL)')
    await user.clear(input)
    await user.type(input, '199,90')
    await user.click(screen.getByRole('button', { name: 'Salvar variante' }))

    await waitFor(() => expect(updateVariant).toHaveBeenCalledTimes(1))
    expect(screen.queryByText('Variante atualizada.')).not.toBeInTheDocument()
    expect(await screen.findByText(/não confirmou os dados enviados/i)).toBeInTheDocument()
    expect(screen.getByLabelText('Preço-base (BRL)')).toHaveValue('199,90')
  })

  it('previews and records a stock exit', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    expect(within(dialog).getByText(/Saldo atual:/)).toBeInTheDocument()

    await user.selectOptions(within(dialog).getByLabelText('Tipo'), 'out')
    await user.clear(within(dialog).getByLabelText('Quantidade'))
    await user.type(within(dialog).getByLabelText('Quantidade'), '2')
    expect(within(dialog).getByText('-2')).toBeInTheDocument()
    expect(within(dialog).getByText('3')).toBeInTheDocument()

    await user.type(within(dialog).getByLabelText('Motivo'), 'Venda')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    await waitFor(() => {
      expect(recordMovement).toHaveBeenCalledWith(
        1,
        11,
        expect.objectContaining({
          type: 'out',
          quantity: 2,
          reason: 'Venda',
          operation_id: '11111111-1111-4111-8111-111111111111',
        }),
      )
    })
    expect(
      await screen.findByText('Movimento de estoque registrado.'),
    ).toBeInTheDocument()
    expect(queryStockDialog()).not.toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Faca Heineken' })).toBeInTheDocument()
  })

  it('shows insufficient stock returned by the server', async () => {
    recordMovement.mockResolvedValueOnce({
      kind: 'insufficient_stock',
      status: 409,
      available: 2,
      detail: 'Saldo insuficiente para esta saída.',
    })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.selectOptions(within(dialog).getByLabelText('Tipo'), 'out')
    await user.clear(within(dialog).getByLabelText('Quantidade'))
    await user.type(within(dialog).getByLabelText('Quantidade'), '2')
    await user.type(within(dialog).getByLabelText('Motivo'), 'Venda')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText('Saldo insuficiente (disponível: 2).'),
    ).toBeInTheDocument()
    expect(await findStockDialog()).toBeInTheDocument()
  })

  it('retries an uncertain movement with the same operation id', async () => {
    recordMovement
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', movement, replayed: true })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText(/Não foi possível confirmar o movimento/),
    ).toBeInTheDocument()
    const firstOperation = recordMovement.mock.calls[0][2].operation_id
    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )

    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2].operation_id).toBe(firstOperation)
    expect(
      await screen.findByText(/Movimento confirmado/),
    ).toBeInTheDocument()
  })

  it('does not post a stock movement when the recovery receipt cannot be stored', async () => {
    vi.stubGlobal('sessionStorage', {
      getItem: vi.fn(() => null),
      setItem: vi.fn(() => { throw new Error('quota exceeded') }),
      removeItem: vi.fn(),
    })
    recordMovement.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText(/Não foi possível salvar o recibo de recuperação/),
    ).toBeInTheDocument()
    expect(recordMovement).not.toHaveBeenCalled()
    expect(within(dialog).getByLabelText('Motivo')).toHaveValue('Carga')

    vi.unstubAllGlobals()
    sessionStorage.clear()
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(1))
    const payload = recordMovement.mock.calls[0][2]
    expect(
      await within(dialog).findByText(/Não foi possível confirmar o movimento/),
    ).toBeInTheDocument()
    const stored = JSON.parse(
      sessionStorage.getItem(stockRecoveryKey(1, 1, 11)),
    )
    expect(stored.payload).toEqual(payload)
  })

  it('does not post stock without a recovery identity', async () => {
    auth = { ...auth, user: null }
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText(/Não foi possível salvar o recibo de recuperação/),
    ).toBeInTheDocument()
    expect(recordMovement).not.toHaveBeenCalled()
  })

  it('keeps the same stock operation when storage fails on verification', async () => {
    recordMovement
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', movement, replayed: true })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await within(dialog).findByText(/Não foi possível confirmar o movimento/)
    const original = recordMovement.mock.calls[0][2]

    vi.stubGlobal('sessionStorage', {
      getItem: vi.fn(() => null),
      setItem: vi.fn(() => { throw new Error('quota exceeded') }),
      removeItem: vi.fn(),
    })
    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )

    expect(
      await within(dialog).findByText(/Não foi possível salvar o recibo de recuperação/),
    ).toBeInTheDocument()
    expect(recordMovement).toHaveBeenCalledTimes(1)
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()

    vi.unstubAllGlobals()
    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2]).toEqual(original)
    expect(
      await screen.findByText(/Movimento confirmado: a operação já havia/),
    ).toBeInTheDocument()
    expect(queryStockDialog()).not.toBeInTheDocument()
  })

  it('keeps the stock receipt when cleanup fails after a confirmed movement', async () => {
    const data = new Map()
    vi.stubGlobal('sessionStorage', {
      getItem: vi.fn(key => (data.has(key) ? data.get(key) : null)),
      setItem: vi.fn((key, value) => { data.set(key, String(value)) }),
      removeItem: vi.fn(() => { throw new Error('denied') }),
    })
    recordMovement
      .mockResolvedValueOnce({ kind: 'ok', movement, replayed: false })
      .mockResolvedValueOnce({ kind: 'ok', movement, replayed: true })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText(/Movimento confirmado, mas o recibo local/),
    ).toBeInTheDocument()
    expect(await findStockDialog()).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    expect(recordMovement).toHaveBeenCalledTimes(1)
    const original = recordMovement.mock.calls[0][2]
    expect(data.has(stockRecoveryKey(1, 1, 11))).toBe(true)

    vi.unstubAllGlobals()
    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2]).toEqual(original)
    await waitFor(() => {
      expect(queryStockDialog()).not.toBeInTheDocument()
    })
  })

  it('opens the ledger history', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Histórico' })[0])
    const dialog = await findStockDialog()
    expect(await within(dialog).findByText('Compra')).toBeInTheDocument()
    expect(within(dialog).getByText('1 movimento(s) · página 1 de 1')).toBeInTheDocument()
  })

  it('does not upload a product image when the receipt cannot be stored', async () => {
    vi.stubGlobal('sessionStorage', {
      getItem: vi.fn(() => null),
      setItem: vi.fn(() => { throw new Error('quota exceeded') }),
      removeItem: vi.fn(),
    })
    uploadProductImage.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    const user = userEvent.setup()
    renderPage()
    await openProductImageTab(user)

    await user.upload(
      screen.getByLabelText('Escolher arquivo'),
      new File(['x'], 'x.png', { type: 'image/png' }),
    )
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

    expect(
      await screen.findByText(/Não foi possível salvar o recibo de recuperação/),
    ).toBeInTheDocument()
    expect(uploadProductImage).not.toHaveBeenCalled()
    expect(screen.getByText('x.png')).toBeInTheDocument()

    vi.unstubAllGlobals()
    sessionStorage.clear()
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

    await waitFor(() => expect(uploadProductImage).toHaveBeenCalledTimes(1))
    expect(
      await screen.findByText(/Não foi possível confirmar o envio/),
    ).toBeInTheDocument()
    expect(
      JSON.parse(sessionStorage.getItem(imageRecoveryKey(1, 1))),
    ).toMatchObject({
      operationId: '11111111-1111-4111-8111-111111111111',
      fileName: 'x.png',
    })
  })

  it('does not upload a variant image when the receipt cannot be stored', async () => {
    vi.stubGlobal('sessionStorage', {
      getItem: vi.fn(() => null),
      setItem: vi.fn(() => { throw new Error('quota exceeded') }),
      removeItem: vi.fn(),
    })
    uploadVariantImage.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    const variants = screen.getByRole('region', { name: 'Variantes' })
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    const form = screen
      .getByRole('button', { name: 'Salvar variante' })
      .closest('form')
    await user.upload(
      within(form).getByLabelText('Escolher arquivo'),
      new File(['x'], 'x.png', { type: 'image/png' }),
    )
    await user.click(within(form).getByRole('button', { name: 'Enviar imagem' }))

    expect(
      await within(form).findByText(/Não foi possível salvar o recibo de recuperação/),
    ).toBeInTheDocument()
    expect(uploadVariantImage).not.toHaveBeenCalled()
    expect(within(form).getByText('x.png')).toBeInTheDocument()

    vi.unstubAllGlobals()
    sessionStorage.clear()
    await user.click(within(form).getByRole('button', { name: 'Enviar imagem' }))

    await waitFor(() => expect(uploadVariantImage).toHaveBeenCalledTimes(1))
    expect(
      await within(form).findByText(/Não foi possível confirmar o envio/),
    ).toBeInTheDocument()
    expect(
      JSON.parse(sessionStorage.getItem(imageRecoveryKey(1, 1, 11))),
    ).toMatchObject({
      operationId: '11111111-1111-4111-8111-111111111111',
      fileName: 'x.png',
    })
  })

  it('uploads a product image and reports a storage failure', async () => {
    const user = userEvent.setup()
    renderPage()
    await openProductImageTab(user)

    const input = screen.getByLabelText('Escolher arquivo')
    const file = new File(['x'], 'photo.png', { type: 'image/png' })
    await user.upload(input, file)
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

    await waitFor(() => {
      expect(uploadProductImage).toHaveBeenCalledWith(
        1,
        file,
        '11111111-1111-4111-8111-111111111111',
      )
    })
    expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()

    uploadProductImage.mockResolvedValueOnce({
      kind: 'storage_unavailable',
      status: 503,
    })
    await user.upload(screen.getByLabelText('Escolher arquivo'), file)
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
    expect(
      await screen.findByText(/armazenamento de imagens está indisponível/),
    ).toBeInTheDocument()
  })

  it('reuses the upload operation id after an uncertain image write', async () => {
    uploadProductImage
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
    const user = userEvent.setup()
    renderPage()
    await openProductImageTab(user)

    const file = new File(['x'], 'photo.png', { type: 'image/png' })
    await user.upload(screen.getByLabelText('Escolher arquivo'), file)
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

    expect(
      await screen.findByText(/Não foi possível confirmar o envio/),
    ).toBeInTheDocument()
    const firstOperation = uploadProductImage.mock.calls[0][2]
    await user.click(screen.getByRole('button', { name: 'Verificar envio' }))

    await waitFor(() => expect(uploadProductImage).toHaveBeenCalledTimes(2))
    expect(uploadProductImage.mock.calls[1][2]).toBe(firstOperation)
    expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()
  })

  it('freezes the movement while an uncertain recovery is pending', async () => {
    recordMovement
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', movement, replayed: true })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.selectOptions(within(dialog).getByLabelText('Tipo'), 'out')
    await user.clear(within(dialog).getByLabelText('Quantidade'))
    await user.type(within(dialog).getByLabelText('Quantidade'), '2')
    await user.type(within(dialog).getByLabelText('Motivo'), 'Venda')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText(/Não foi possível confirmar o movimento/),
    ).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    expect(within(dialog).getByLabelText('Quantidade')).toBeDisabled()
    expect(within(dialog).getByLabelText('Motivo')).toBeDisabled()

    const original = recordMovement.mock.calls[0][2]
    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2]).toEqual(original)
  })

  it('does not rotate the operation id after a conflict without a decision', async () => {
    const refresh = deferred()
    recordMovement
      .mockResolvedValueOnce({ kind: 'operation_conflict', status: 409 })
      .mockResolvedValueOnce({ kind: 'operation_conflict', status: 409 })
      .mockResolvedValueOnce({ kind: 'ok', movement, replayed: false })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockReturnValueOnce(refresh.promise)
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText(/pode existir um movimento registrado/i),
    ).toBeInTheDocument()
    expect(await findStockDialog()).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    const firstOperation = recordMovement.mock.calls[0][2].operation_id

    refresh.resolve({
      kind: 'ok',
      product: {
        ...detail,
        variants: [{ ...variant9, stock_quantity: 1 }, variant10],
      },
    })
    await waitFor(() => {
      expect(within(dialog).getByText(/Saldo atual:/)).toHaveTextContent('1')
    })

    await user.click(within(dialog).getByRole('button', { name: 'Ver histórico' }))
    await waitFor(() => expect(fetchMovements).toHaveBeenCalled())
    await user.click(within(dialog).getByRole('tab', { name: 'Novo movimento' }))
    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2].operation_id).toBe(firstOperation)

    await user.click(
      within(dialog).getByRole('button', { name: 'Iniciar novo movimento' }),
    )
    expect(
      within(dialog).getByText(/Confirme que você consultou/),
    ).toBeInTheDocument()
    await user.click(
      within(dialog).getByRole('button', { name: 'Confirmar novo movimento' }),
    )
    await user.type(within(dialog).getByLabelText('Motivo'), 'Novo movimento')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(3))
    expect(recordMovement.mock.calls[2][2].operation_id).not.toBe(firstOperation)
  })

  it('keeps a conflict recovery when the retry is rejected before writing', async () => {
    recordMovement
      .mockResolvedValueOnce({ kind: 'operation_conflict', status: 409 })
      .mockResolvedValueOnce({ kind: 'denied', status: 403 })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    let dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await within(dialog).findByText(/pode existir um movimento registrado/)
    const original = recordMovement.mock.calls[0][2]

    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    await within(dialog).findByText(/Acesso administrativo negado/)
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    expect(recordMovement.mock.calls[1][2]).toEqual(original)

    await user.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    dialog = await findStockDialog()
    expect(
      await within(dialog).findByText(/recuperação pendente restaurada/i),
    ).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    expect(recordMovement).toHaveBeenCalledTimes(2)
  })

  it('applies a pending image when the same product is reselected', async () => {
    const pending = deferred()
    uploadProductImage.mockReturnValueOnce(pending.promise)
    const image = {
      ...uploadedImage,
      id: 72,
      operation_id: 'operation-same-product',
      url: '/api/management/products/1/image/?v=72',
    }
    const user = userEvent.setup()
    renderPage()
    const dialog = await openProductImageTab(user)

    await user.upload(
      screen.getByLabelText('Escolher arquivo'),
      new File(['x'], 'x.png', { type: 'image/png' }),
    )
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
    await screen.findByRole('button', { name: 'Enviando…' })

    await user.click(within(dialog).getByRole('tab', { name: 'Variantes' }))
    pending.resolve({ kind: 'ok', image })
    await within(dialog).findByText('HEI-9')
    await user.click(within(dialog).getByRole('tab', { name: 'Produto' }))
    expect(
      await screen.findByAltText('Imagem de Faca Heineken'),
    ).toHaveAttribute('src', image.url)
  })

  it('does not apply a delayed product image to another selection', async () => {
    const pending = deferred()
    uploadProductImage.mockReturnValueOnce(pending.promise)
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [product, productB],
      count: 2,
      page: 1,
      pages: 1,
    })
    fetchProduct.mockImplementation(async id => ({
      kind: 'ok',
      product: id === 2 ? detailB : detail,
    }))
    const user = userEvent.setup()
    renderPage()

    await screen.findByText('Produto B')
    await openProductImageTab(user)
    const file = new File(['x'], 'photo.png', { type: 'image/png' })
    await user.upload(screen.getByLabelText('Escolher arquivo'), file)
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
    expect(
      await screen.findByRole('button', { name: 'Enviando…' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Fechar' }))
    await user.click(screen.getAllByRole('button', { name: 'Variantes' })[1])
    const dialog = await screen.findByRole('dialog', { name: 'Produto B' })
    await user.click(within(dialog).getByRole('tab', { name: 'Produto' }))
    expect(within(dialog).getByText('Sem imagem')).toBeInTheDocument()

    pending.resolve({
      kind: 'ok',
      image: {
        ...uploadedImage,
        id: 60,
        url: '/api/management/products/1/image/?v=60',
      },
    })
    await waitFor(() => {
      expect(within(dialog).queryByAltText('Imagem de Produto B')).not.toBeInTheDocument()
    })
    expect(within(dialog).getByText('Sem imagem')).toBeInTheDocument()
  })

  it('does not apply a delayed variant image to another editor', async () => {
    const pending = deferred()
    const refresh = deferred()
    uploadVariantImage.mockReturnValueOnce(pending.promise)
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockReturnValueOnce(refresh.promise)
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    const variants = screen.getByRole('region', { name: 'Variantes' })
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    const firstForm = screen.getByRole('button', { name: 'Salvar variante' }).closest('form')
    const file = new File(['x'], 'photo.png', { type: 'image/png' })
    await user.upload(within(firstForm).getByLabelText('Escolher arquivo'), file)
    await user.click(within(firstForm).getByRole('button', { name: 'Enviar imagem' }))
    expect(
      await within(firstForm).findByRole('button', { name: 'Enviando…' }),
    ).toBeInTheDocument()

    await user.click(within(firstForm).getByRole('button', { name: 'Cancelar' }))
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[1])
    expect(screen.getByLabelText('SKU')).toHaveValue('HEI-10')

    pending.resolve({
      kind: 'ok',
      image: {
        ...uploadedImage,
        id: 61,
        url: '/api/management/products/1/variants/11/image/?v=61',
      },
    })
    await waitFor(() => {
      expect(
        screen.queryByAltText('Imagem da variante HEI-10'),
      ).not.toBeInTheDocument()
    })
    refresh.resolve({ kind: 'ok', product: detail })
    await waitFor(() => {
      expect(screen.getByLabelText('SKU')).toHaveValue('HEI-10')
    })
  })

  it('restores an uncertain stock operation after closing and reopening', async () => {
    recordMovement.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    let dialog = await findStockDialog()
    await user.selectOptions(within(dialog).getByLabelText('Tipo'), 'out')
    await user.clear(within(dialog).getByLabelText('Quantidade'))
    await user.type(within(dialog).getByLabelText('Quantidade'), '2')
    await user.type(within(dialog).getByLabelText('Motivo'), 'Venda')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await within(dialog).findByText(/Não foi possível confirmar o movimento/)
    const original = recordMovement.mock.calls[0][2]

    await user.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    expect(queryStockDialog()).not.toBeInTheDocument()

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    dialog = await findStockDialog()
    expect(within(dialog).getByLabelText('Tipo')).toHaveValue('out')
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    expect(within(dialog).getByLabelText('Quantidade')).toHaveValue(2)
    expect(within(dialog).getByLabelText('Motivo')).toHaveValue('Venda')
    expect(recordMovement).toHaveBeenCalledTimes(1)

    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2]).toEqual(original)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const fresh = await findStockDialog()
    expect(within(fresh).getByLabelText('Tipo')).not.toBeDisabled()
    expect(within(fresh).getByLabelText('Motivo')).toHaveValue('')
  })

  it('restores an uncertain stock operation after a reload', async () => {
    recordMovement.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    const user = userEvent.setup()
    const view = renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await within(dialog).findByText(/Não foi possível confirmar o movimento/)
    const original = recordMovement.mock.calls[0][2]
    view.unmount()

    renderPage()
    await openDetail(user)
    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const reopened = await findStockDialog()

    expect(within(reopened).getByLabelText('Tipo')).toBeDisabled()
    expect(within(reopened).getByLabelText('Motivo')).toHaveValue('Carga')
    expect(recordMovement).toHaveBeenCalledTimes(1)
    await user.click(
      within(reopened).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2]).toEqual(original)
  })

  it('does not restore a stock recovery for another account', async () => {
    recordMovement.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    const user = userEvent.setup()
    const view = renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await within(dialog).findByText(/Não foi possível confirmar o movimento/)
    view.unmount()

    auth = {
      ...auth,
      user: { id: 2, email: 'b@example.com', display_name: 'B' },
    }
    renderPage()
    await openDetail(user)
    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    const reopened = await findStockDialog()

    expect(within(reopened).getByLabelText('Tipo')).not.toBeDisabled()
    expect(within(reopened).getByLabelText('Motivo')).toHaveValue('')
    expect(
      within(reopened).queryByText(/recuperação pendente/i),
    ).not.toBeInTheDocument()
  })

  it('treats an unconfirmable positive stock response as uncertain', async () => {
    recordMovement.mockResolvedValueOnce({ kind: 'invalid_response', status: 200 })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    let dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )

    expect(
      await within(dialog).findByText(/Não foi possível confirmar o movimento/),
    ).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    const original = recordMovement.mock.calls[0][2]

    await user.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    dialog = await findStockDialog()
    expect(within(dialog).getByLabelText('Motivo')).toHaveValue('Carga')
    expect(within(dialog).getByLabelText('Tipo')).toBeDisabled()
    expect(recordMovement).toHaveBeenCalledTimes(1)

    await user.click(
      within(dialog).getByRole('button', { name: 'Verificar novamente' }),
    )
    await waitFor(() => expect(recordMovement).toHaveBeenCalledTimes(2))
    expect(recordMovement.mock.calls[1][2]).toEqual(original)
  })

  it('does not keep uncertainty after a deterministic stock rejection', async () => {
    recordMovement.mockResolvedValueOnce({ kind: 'denied', status: 403 })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    let dialog = await findStockDialog()
    await user.type(within(dialog).getByLabelText('Motivo'), 'Carga')
    await user.click(
      within(dialog).getByRole('button', { name: 'Registrar movimento' }),
    )
    await within(dialog).findByText(/Acesso administrativo negado/)

    await user.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    dialog = await findStockDialog()
    expect(within(dialog).getByLabelText('Tipo')).not.toBeDisabled()
    expect(within(dialog).getByLabelText('Motivo')).toHaveValue('')
    expect(recordMovement).toHaveBeenCalledTimes(1)
  })

  it('keeps the newest product image when A → B → A responses arrive out of order', async () => {
    const first = deferred()
    const second = deferred()
    uploadProductImage
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)
    fetchProducts.mockResolvedValue({
      kind: 'ok',
      products: [product, productB],
      count: 2,
      page: 1,
      pages: 1,
    })
    fetchProduct.mockImplementation(async id => ({
      kind: 'ok',
      product: id === 2 ? detailB : detail,
    }))
    const imageOne = {
      ...uploadedImage,
      id: 70,
      operation_id: 'operation-one',
      url: '/api/management/products/1/image/?v=70',
    }
    const imageTwo = {
      ...uploadedImage,
      id: 71,
      operation_id: 'operation-two',
      url: '/api/management/products/1/image/?v=71',
    }
    const user = userEvent.setup()
    renderPage()

    await screen.findByText('Produto B')
    let dialog = await openProductImageTab(user)
    await user.upload(
      screen.getByLabelText('Escolher arquivo'),
      new File(['one'], 'one.png', { type: 'image/png' }),
    )
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
    await screen.findByRole('button', { name: 'Enviando…' })

    await user.click(within(dialog).getByRole('button', { name: 'Fechar' }))
    await user.click(screen.getAllByRole('button', { name: 'Variantes' })[1])
    dialog = await screen.findByRole('dialog', { name: 'Produto B' })
    await user.click(within(dialog).getByRole('button', { name: 'Fechar' }))
    await user.click(screen.getAllByRole('button', { name: 'Variantes' })[0])
    dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    await user.click(within(dialog).getByRole('tab', { name: 'Produto' }))

    expect(
      await within(dialog).findByText(/envio anterior não confirmado/i),
    ).toBeInTheDocument()
    const startNew = within(dialog).getByRole('button', { name: 'Iniciar novo envio' })
    expect(startNew).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: 'Consultar estado' }))
    await waitFor(() => expect(startNew).not.toBeDisabled())
    await user.click(startNew)
    await user.click(
      within(dialog).getByRole('button', { name: 'Confirmar novo envio' }),
    )

    await user.upload(
      within(dialog).getByLabelText('Escolher arquivo'),
      new File(['two'], 'two.png', { type: 'image/png' }),
    )
    await user.click(within(dialog).getByRole('button', { name: 'Enviar imagem' }))
    expect(uploadProductImage).toHaveBeenCalledTimes(2)

    second.resolve({ kind: 'ok', image: imageTwo })
    await waitFor(() => {
      expect(within(dialog).getByAltText('Imagem de Faca Heineken')).toHaveAttribute(
        'src',
        imageTwo.url,
      )
    })

    first.resolve({ kind: 'ok', image: imageOne })
    await act(async () => {})
    expect(within(dialog).getByAltText('Imagem de Faca Heineken')).toHaveAttribute(
      'src',
      imageTwo.url,
    )
  })

  it('keeps the newest variant image when old responses arrive out of order', async () => {
    const first = deferred()
    const second = deferred()
    let currentVariantImage = null
    uploadVariantImage
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)
    fetchProduct.mockImplementation(async () => ({
      kind: 'ok',
      product: {
        ...detail,
        variants: [
          { ...variant9, image: currentVariantImage },
          variant10,
        ],
      },
    }))
    const imageOne = {
      ...uploadedImage,
      id: 70,
      operation_id: 'operation-one',
      url: '/api/management/products/1/variants/11/image/?v=70',
    }
    const imageTwo = {
      ...uploadedImage,
      id: 71,
      operation_id: 'operation-two',
      url: '/api/management/products/1/variants/11/image/?v=71',
    }
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    const variants = screen.getByRole('region', { name: 'Variantes' })
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    let form = screen.getByRole('button', { name: 'Salvar variante' }).closest('form')
    await user.upload(
      within(form).getByLabelText('Escolher arquivo'),
      new File(['one'], 'one.png', { type: 'image/png' }),
    )
    await user.click(within(form).getByRole('button', { name: 'Enviar imagem' }))
    await within(form).findByRole('button', { name: 'Enviando…' })

    await user.click(within(form).getByRole('button', { name: 'Cancelar' }))
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    form = screen.getByRole('button', { name: 'Salvar variante' }).closest('form')
    expect(
      await within(form).findByText(/envio anterior não confirmado/i),
    ).toBeInTheDocument()
    const startNew = within(form).getByRole('button', { name: 'Iniciar novo envio' })
    expect(startNew).toBeDisabled()
    await user.click(within(form).getByRole('button', { name: 'Consultar estado' }))
    await waitFor(() => expect(startNew).not.toBeDisabled())
    await user.click(startNew)
    await user.click(
      within(form).getByRole('button', { name: 'Confirmar novo envio' }),
    )

    await user.upload(
      within(form).getByLabelText('Escolher arquivo'),
      new File(['two'], 'two.png', { type: 'image/png' }),
    )
    await user.click(within(form).getByRole('button', { name: 'Enviar imagem' }))
    expect(uploadVariantImage).toHaveBeenCalledTimes(2)

    currentVariantImage = imageTwo
    second.resolve({ kind: 'ok', image: imageTwo })
    await act(async () => {})
    expect(
      await screen.findByAltText('Imagem da variante HEI-9'),
    ).toHaveAttribute('src', imageTwo.url)

    first.resolve({ kind: 'ok', image: imageOne })
    await act(async () => {})
    expect(screen.getByAltText('Imagem da variante HEI-9')).toHaveAttribute(
      'src',
      imageTwo.url,
    )
  })

  it('does not confirm an image state while the detail refresh is pending or failed', async () => {
    const refresh = deferred()
    uploadProductImage.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockReturnValueOnce(refresh.promise)
    const user = userEvent.setup()
    renderPage()
    await openProductImageTab(user)

    await user.upload(
      screen.getByLabelText('Escolher arquivo'),
      new File(['x'], 'x.png', { type: 'image/png' }),
    )
    await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
    await screen.findByText(/Não foi possível confirmar o envio/)

    await user.click(screen.getByRole('button', { name: 'Consultar estado' }))
    expect(
      screen.getByRole('button', { name: 'Consultando…' }),
    ).toBeDisabled()
    expect(
      screen.getByRole('button', { name: 'Iniciar novo envio' }),
    ).toBeDisabled()
    expect(screen.queryByText(/Envio confirmado/)).not.toBeInTheDocument()

    refresh.resolve({ kind: 'network', status: 0 })
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Consultar estado' }),
      ).toBeInTheDocument()
    })
    expect(
      screen.getByRole('button', { name: 'Iniciar novo envio' }),
    ).toBeDisabled()
    expect(screen.queryByText(/Envio confirmado/)).not.toBeInTheDocument()
  })

  it('does not confirm a variant image while the detail refresh is pending or failed', async () => {
    const refresh = deferred()
    uploadVariantImage.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockReturnValueOnce(refresh.promise)
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    const variants = screen.getByRole('region', { name: 'Variantes' })
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    const form = screen
      .getByRole('button', { name: 'Salvar variante' })
      .closest('form')
    await user.upload(
      within(form).getByLabelText('Escolher arquivo'),
      new File(['x'], 'x.png', { type: 'image/png' }),
    )
    await user.click(within(form).getByRole('button', { name: 'Enviar imagem' }))
    await within(form).findByText(/Não foi possível confirmar o envio/)

    await user.click(
      within(form).getByRole('button', { name: 'Consultar estado' }),
    )
    expect(
      within(form).getByRole('button', { name: 'Consultando…' }),
    ).toBeDisabled()
    expect(
      within(form).getByRole('button', { name: 'Iniciar novo envio' }),
    ).toBeDisabled()
    expect(within(form).queryByText(/Envio confirmado/)).not.toBeInTheDocument()

    refresh.resolve({ kind: 'network', status: 0 })
    await waitFor(() => {
      expect(
        within(form).getByRole('button', { name: 'Consultar estado' }),
      ).toBeInTheDocument()
    })
    expect(
      within(form).getByRole('button', { name: 'Iniciar novo envio' }),
    ).toBeDisabled()
    expect(within(form).queryByText(/Envio confirmado/)).not.toBeInTheDocument()
  })

  it('does not release a variant upload when the refreshed product lost the variant', async () => {
    uploadVariantImage.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    fetchProduct
      .mockResolvedValueOnce({ kind: 'ok', product: detail })
      .mockResolvedValueOnce({
        kind: 'ok',
        product: { ...detail, variants: [variant10] },
      })
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)

    const variants = screen.getByRole('region', { name: 'Variantes' })
    await user.click(within(variants).getAllByRole('button', { name: 'Editar' })[0])
    const form = screen
      .getByRole('button', { name: 'Salvar variante' })
      .closest('form')
    await user.upload(
      within(form).getByLabelText('Escolher arquivo'),
      new File(['x'], 'x.png', { type: 'image/png' }),
    )
    await user.click(within(form).getByRole('button', { name: 'Enviar imagem' }))
    await within(form).findByText(/Não foi possível confirmar o envio/)

    await user.click(
      within(form).getByRole('button', { name: 'Consultar estado' }),
    )
    await waitFor(() => {
      expect(
        within(form).getByRole('button', { name: 'Consultar estado' }),
      ).toBeInTheDocument()
    })
    expect(
      within(form).getByRole('button', { name: 'Iniciar novo envio' }),
    ).toBeDisabled()
    expect(within(form).queryByText(/Envio confirmado/)).not.toBeInTheDocument()
  })

  it('closes only the stock dialog with Escape and preserves the product modal', async () => {
    const user = userEvent.setup()
    renderPage()
    await openDetail(user)
    await user.click(screen.getAllByRole('button', { name: 'Movimentar' })[0])
    expect(await findStockDialog()).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(queryStockDialog()).not.toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Faca Heineken' })).toBeInTheDocument()
    expect(document.body).toHaveClass('dialog-open')
  })
})

describe('ManagementProducts gallery', () => {
  const cover = {
    id: 50,
    operation_id: '11111111-1111-4111-8111-111111111111',
    url: '/api/management/products/1/image/?v=50',
    width: 10,
    height: 10,
    content_type: 'image/png',
    byte_size: 100,
    created_at: '2026-12-13T12:00:00+00:00',
  }
  const firstExtra = {
    ...cover,
    id: 60,
    operation_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    url: '/api/management/products/1/image/?v=60',
  }
  const secondExtra = {
    ...cover,
    id: 61,
    operation_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
    url: '/api/management/products/1/image/?v=61',
  }

  it('adds multiple product photos, sets cover and removes one', async () => {
    const withCover = { ...detail, image: cover, images: [cover] }
    fetchProduct.mockResolvedValue({ kind: 'ok', product: withCover })
    addProductImage
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        image: firstExtra,
        cover,
        images: [cover, firstExtra],
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        image: secondExtra,
        cover,
        images: [cover, firstExtra, secondExtra],
      })
    setProductImageCover.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      image: firstExtra,
      cover: firstExtra,
      images: [firstExtra, cover, secondExtra],
    })
    removeProductImage.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      image: firstExtra,
      cover: firstExtra,
      images: [firstExtra, cover],
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')
    await user.click(screen.getAllByRole('button', { name: 'Editar' })[0])
    const dialog = await screen.findByRole('dialog', { name: 'Faca Heineken' })
    await within(dialog).findByLabelText('Adicionar fotos')

    const files = [
      new File(['a'], 'a.png', { type: 'image/png' }),
      new File(['b'], 'b.png', { type: 'image/png' }),
    ]
    await user.upload(within(dialog).getByLabelText('Adicionar fotos'), files)
    expect(within(dialog).getByText('a.png')).toBeInTheDocument()
    expect(within(dialog).getByText('b.png')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Enviar fotos' }))

    await waitFor(() => expect(addProductImage).toHaveBeenCalledTimes(2))
    expect(addProductImage.mock.calls[0][0]).toBe(1)
    expect(addProductImage.mock.calls[0][1].name).toBe('a.png')
    expect(addProductImage.mock.calls[1][1].name).toBe('b.png')
    await waitFor(() => {
      expect(dialog.querySelectorAll('.image-gallery-item')).toHaveLength(3)
    })

    await user.click(within(dialog).getAllByRole('button', { name: 'Definir capa' })[0])
    await waitFor(() => expect(setProductImageCover).toHaveBeenCalledWith(1, 60))
    expect(
      await within(dialog).findByAltText('Imagem de Faca Heineken'),
    ).toHaveAttribute('src', firstExtra.url)

    const removeButtons = within(dialog).getAllByRole('button', { name: 'Remover foto' })
    await user.click(removeButtons[removeButtons.length - 1])
    await waitFor(() => expect(removeProductImage).toHaveBeenCalledWith(1, 61))
    await waitFor(() => {
      expect(dialog.querySelectorAll('.image-gallery-item')).toHaveLength(2)
    })
  })

  it('selects photos before creating a product and uploads them after save', async () => {
    createProduct.mockResolvedValueOnce({
      kind: 'ok',
      product: {
        ...detail,
        id: 2,
        name: 'Faca Nova',
        image: null,
        images: [],
        variants: [],
      },
    })
    addProductImage.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      image: { ...firstExtra, url: '/api/management/products/2/image/?v=60' },
      cover: { ...firstExtra, url: '/api/management/products/2/image/?v=60' },
      images: [{ ...firstExtra, url: '/api/management/products/2/image/?v=60' }],
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('Faca Heineken')
    await user.click(screen.getByRole('button', { name: 'Novo produto' }))
    const dialog = await screen.findByRole('dialog', { name: 'Novo produto' })
    await user.type(within(dialog).getByLabelText('Nome'), 'Faca Nova')
    await user.selectOptions(within(dialog).getByLabelText('Categoria'), '1')
    const file = new File(['a'], 'a.png', { type: 'image/png' })
    await user.upload(within(dialog).getByLabelText('Adicionar fotos'), file)
    expect(within(dialog).getByText('a.png')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Criar produto' }))

    await waitFor(() => expect(createProduct).toHaveBeenCalled())
    await waitFor(() => expect(addProductImage).toHaveBeenCalledWith(
      2, file, '11111111-1111-4111-8111-111111111111',
    ))
    expect(await screen.findByText('Produto criado.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
