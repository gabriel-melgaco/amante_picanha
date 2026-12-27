import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import KitManagement from './KitManagement.jsx'
import KitEditor from '../components/KitEditor.jsx'
import { kitPendingKey } from '../lib/kitPending.js'

vi.mock('../api/managementKits.js', async importOriginal => {
  const actual = await importOriginal()
  return {
    ...actual,
    fetchKits: vi.fn(),
    fetchKit: vi.fn(),
    createKit: vi.fn(),
    updateKit: vi.fn(),
    runKitAction: vi.fn(),
    removeKitImage: vi.fn(),
    setKitImageCover: vi.fn(),
    uploadKitImage: vi.fn(),
    confirmKitCreate: vi.fn(),
    confirmKitUpdate: vi.fn(),
    confirmKitAction: vi.fn(),
  }
})

vi.mock('../api/categories.js', () => ({
  fetchManagedCategories: vi.fn(),
}))

vi.mock('../api/managementProducts.js', () => ({
  fetchProducts: vi.fn(),
  fetchProduct: vi.fn(),
  newOperationId: vi.fn(),
}))

import {
  confirmKitAction,
  confirmKitCreate,
  createKit,
  fetchKit,
  fetchKits,
  removeKitImage,
  runKitAction,
  setKitImageCover,
  updateKit,
  uploadKitImage,
} from '../api/managementKits.js'
import { fetchManagedCategories } from '../api/categories.js'
import {
  fetchProduct,
  fetchProducts,
  newOperationId,
} from '../api/managementProducts.js'

const OPERATION = '99999999-9999-4999-8999-999999999999'

const kit = {
  id: 5,
  kind: 'kit',
  slug: 'kit-churrasco',
  state: 'draft',
  version: 0,
  title: 'Kit Churrasco',
  description: 'Faca e tábua',
  category: {
    id: 2,
    name: 'Kits',
    path: 'Kits',
    effective_active: true,
    blocked_by: null,
  },
  price: '199.90',
  shipping_weight_kg: null,
  shipping_length_cm: null,
  shipping_width_cm: null,
  shipping_height_cm: null,
  starts_at: null,
  ends_at: null,
  featured: false,
  sort_order: 0,
  published_at: null,
  editable: true,
  operation_id: OPERATION,
  product: null,
  image: null,
  items: [
    {
      id: 8,
      variant_id: 10,
      sku: 'FACA-1',
      label: '9 polegadas',
      attributes: {},
      product_id: 1,
      product_name: 'Faca',
      product: { id: 1, name: 'Faca' },
      quantity: 2,
      sort_order: 0,
    },
  ],
  created_at: '2026-12-17T12:00:00+00:00',
  updated_at: '2026-12-17T12:00:00+00:00',
}

const createdKit = {
  ...kit,
  id: 7,
  slug: 'kit-novo',
  title: 'Kit Novo',
  items: [
    {
      ...kit.items[0],
      quantity: 2,
    },
  ],
}

const operation = {
  operation_id: OPERATION,
  kind: 'create',
  action: 'create',
  listing_id: 5,
  listing_kind: 'kit',
  resulting_version: null,
  intent_signature: 'a'.repeat(64),
  current_version: 0,
}

const categories = [
  {
    id: 2,
    name: 'Kits',
    path: 'Kits',
    effective_active: true,
  },
]

const products = [
  { id: 1, name: 'Faca' },
]

const productDetail = {
  id: 1,
  name: 'Faca',
  variants: [
    { id: 10, sku: 'FACA-1', label: '9 polegadas' },
    { id: 11, sku: 'FACA-2', label: '10 polegadas' },
  ],
}

function page(items = [], overrides = {}) {
  return {
    kind: 'ok',
    status: 200,
    kits: items,
    count: items.length,
    page: 1,
    pages: items.length ? 1 : 0,
    ...overrides,
  }
}

beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  fetchKits.mockResolvedValue(page([kit]))
  fetchKit.mockResolvedValue({ kind: 'ok', status: 200, listing: kit })
  fetchManagedCategories.mockResolvedValue({
    kind: 'ok',
    status: 200,
    categories,
  })
  fetchProducts.mockResolvedValue({
    kind: 'ok',
    status: 200,
    products,
    count: products.length,
    page: 1,
    pageSize: 20,
    pages: 1,
  })
  fetchProduct.mockResolvedValue({
    kind: 'ok',
    status: 200,
    product: productDetail,
  })
  newOperationId.mockReturnValue(OPERATION)
  createKit.mockResolvedValue({
    kind: 'ok',
    status: 201,
    listing: createdKit,
    operation: { ...operation, listing_id: createdKit.id },
  })
  runKitAction.mockResolvedValue({
    kind: 'ok',
    status: 200,
    listing: { ...kit, state: 'published', version: 1 },
    operation: {
      ...operation,
      kind: 'action',
      action: 'publish',
      resulting_version: 1,
      current_version: 1,
    },
  })
  uploadKitImage.mockResolvedValue({
    kind: 'ok',
    status: 200,
    image: {
      id: 21,
      operation_id: OPERATION,
      url: '/api/management/listings/kits/5/image/?v=21',
      width: 10,
      height: 10,
      content_type: 'image/png',
      byte_size: 100,
      created_at: '2026-12-17T12:00:00+00:00',
    },
  })
  confirmKitCreate.mockResolvedValue({
    kind: 'ok',
    status: 200,
    verified: true,
    operation: { ...operation, listing_id: createdKit.id },
  })
  confirmKitAction.mockResolvedValue({
    kind: 'ok',
    status: 200,
    verified: true,
    operation: {
      ...operation,
      kind: 'action',
      action: 'publish',
      resulting_version: 1,
      current_version: 1,
    },
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

async function fillNewKitBasics(user) {
  await user.type(screen.getByLabelText('Título'), 'Kit Novo')
  await user.type(screen.getByLabelText('Descrição'), 'Faca e tábua')
  await user.selectOptions(screen.getByLabelText('Categoria'), '2')
  await user.type(screen.getByLabelText('Preço'), '199,90')
}

async function addFirstComponent(user, quantity = '2') {
  await user.selectOptions(screen.getByLabelText('Produto'), '1')
  await screen.findByRole('option', { name: /10 polegadas/ })
  await user.selectOptions(screen.getByLabelText('Variante'), '10')
  const qty = screen.getByLabelText('Quantidade')
  await user.clear(qty)
  await user.type(qty, quantity)
  await user.click(screen.getByRole('button', { name: 'Adicionar componente' }))
}

describe('KitManagement', () => {
  it('lists kits, filters and searches via API', async () => {
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)

    expect(await screen.findByText('Kit Churrasco')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Rascunhos' }))
    await waitFor(() => {
      expect(fetchKits).toHaveBeenLastCalledWith(
        expect.objectContaining({ group: 'drafts', page: 1 }),
      )
    })
    await user.type(screen.getByLabelText('Buscar kits'), 'churrasco')
    await user.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => {
      expect(fetchKits).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: 'churrasco', group: 'drafts' }),
      )
    })
  })

  it('saves partial kit shipping profile in canonical decimal format', async () => {
    const user = userEvent.setup()
    updateKit.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: {
        ...kit,
        version: 1,
        shipping_weight_kg: '2.500',
        shipping_length_cm: '40.00',
      },
    })
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')

    expect(screen.getByText('Expedição')).toBeInTheDocument()
    expect(screen.getByText(/não são medidas da faca nua/i)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Peso protegido (kg)'), '2,5')
    await user.type(screen.getByLabelText('Comprimento protegido (cm)'), '40')
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    await waitFor(() => expect(updateKit).toHaveBeenCalledWith(
      5,
      expect.objectContaining({
        shipping_weight_kg: '2.500',
        shipping_length_cm: '40.00',
        shipping_width_cm: null,
        shipping_height_cm: null,
      }),
    ))
  })

  it('rejects malformed kit shipping decimal before saving', async () => {
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')

    await user.type(screen.getByLabelText('Peso protegido (kg)'), '2,5000')
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    expect(await screen.findByText(/3 casas decimais/)).toBeInTheDocument()
    expect(updateKit).not.toHaveBeenCalled()
  })

  it('creates a draft with composition and recovers uncertain result by intent', async () => {
    const user = userEvent.setup()
    createKit.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')

    await user.click(screen.getByRole('button', { name: 'Novo kit' }))
    await fillNewKitBasics(user)
    await addFirstComponent(user)
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    await waitFor(() => expect(createKit).toHaveBeenCalledTimes(1))
    const payload = createKit.mock.calls[0][0]
    expect(payload).toMatchObject({
      kind: 'kit',
      title: 'Kit Novo',
      description: 'Faca e tábua',
      category: 2,
      price: '199.90',
      items: [{ variant: 10, quantity: 2, sort_order: 0 }],
      operation_id: OPERATION,
    })
    expect(screen.queryByRole('button', { name: /carrinho/i })).not.toBeInTheDocument()
    expect(localStorage.getItem(kitPendingKey(1))).not.toBeNull()

    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )

    const { operation_id: ignored, ...sentIntent } = payload
    expect(confirmKitCreate).toHaveBeenCalledWith(
      OPERATION,
      expect.objectContaining({
        kind: 'kit',
        title: 'Kit Novo',
        category: 2,
        price: '199.90',
        items: [{ variant: 10, quantity: 2, sort_order: 0 }],
      }),
    )
    expect(ignored).toBe(OPERATION)
    expect(Object.keys(sentIntent).length).toBeGreaterThan(0)
    expect(fetchKit).toHaveBeenCalledWith(createdKit.id)
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(localStorage.getItem(kitPendingKey(1))).toBeNull()
  })

  it('uploads photo and runs kit lifecycle action', async () => {
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')

    const file = new File(['photo'], 'kit.png', { type: 'image/png' })
    await user.upload(screen.getByLabelText('Foto do kit'), file)
    await user.click(screen.getByRole('button', { name: 'Enviar foto' }))
    await waitFor(() => expect(uploadKitImage).toHaveBeenCalledWith(
      5, file, OPERATION,
    ))
    expect(
      await screen.findByRole('img', { name: 'Foto do kit' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Publicar' }))
    await waitFor(() => expect(runKitAction).toHaveBeenCalledWith(
      5, 'publish', { operationId: OPERATION },
    ))
    expect(await screen.findByText('Kit publicado.')).toBeInTheDocument()
  })

  it('keeps the same operation to retry an uncertain photo upload', async () => {
    const user = userEvent.setup()
    uploadKitImage
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        image: {
          id: 21,
          operation_id: OPERATION,
          url: '/api/management/listings/kits/5/image/?v=21',
          width: 10,
          height: 10,
          content_type: 'image/png',
          byte_size: 100,
          created_at: '2026-12-17T12:00:00+00:00',
        },
      })
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')
    const file = new File(['photo'], 'kit.png', { type: 'image/png' })
    await user.upload(screen.getByLabelText('Foto do kit'), file)
    await user.click(screen.getByRole('button', { name: 'Enviar foto' }))
    expect(
      await screen.findByRole('button', { name: 'Tentar enviar mesma foto' }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: 'Tentar enviar mesma foto' }),
    )
    await waitFor(() => expect(uploadKitImage).toHaveBeenCalledTimes(2))
    expect(uploadKitImage.mock.calls[0][2]).toBe(
      uploadKitImage.mock.calls[1][2],
    )
  })

  it('recovers an uncertain action through the action confirmation route', async () => {
    const user = userEvent.setup()
    runKitAction.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')
    await user.click(screen.getByRole('button', { name: 'Publicar' }))

    await user.click(
      await screen.findByRole('button', { name: 'Verificar estado' }),
    )
    await waitFor(() => expect(confirmKitAction).toHaveBeenCalledWith(
      5, 'publish', OPERATION,
    ))
    fetchKit.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      listing: { ...kit, state: 'published', version: 1 },
    })
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
  })

  it('keeps pending drafts isolated by administrator', async () => {
    localStorage.setItem(kitPendingKey(1), JSON.stringify({
      operationId: OPERATION,
      mode: 'create',
      kitId: null,
      payload: { kind: 'kit', title: 'Segredo A' },
      form: {
        title: 'Segredo A',
        description: '',
        category: '2',
        price: '10.00',
        starts_at: '',
        ends_at: '',
        featured: false,
        sort_order: '0',
        items: [],
      },
    }))
    const { rerender } = render(<KitManagement userId={1} />)
    expect(
      await screen.findByRole('button', { name: 'Retomar operação pendente' }),
    ).toBeInTheDocument()
    rerender(<KitManagement userId={2} key="user-2" />)
    expect(
      await screen.findByRole('button', { name: 'Novo kit' }),
    ).toBeInTheDocument()
    expect(screen.queryByText(/operação de kit pendente/i)).not.toBeInTheDocument()
  })

  it('blocks another kit while a pending update belongs to kit A', async () => {
    const user = userEvent.setup()
    const kitB = {
      ...kit,
      id: 6,
      slug: 'kit-b',
      title: 'Kit B',
    }
    fetchKits.mockResolvedValue(page([kit, kitB]))
    localStorage.setItem(kitPendingKey(1), JSON.stringify({
      operationId: OPERATION,
      mode: 'update',
      kitId: 5,
      baseVersion: 0,
      payload: { title: 'Rascunho A', expected_version: 0 },
      form: { title: 'Rascunho A', description: 'Faca e tábua' },
      listing: kit,
    }))
    render(<KitManagement userId={1} />)

    expect(await screen.findByText('Kit Churrasco')).toBeInTheDocument()
    expect(screen.getByText(/operação de kit pendente/i)).toBeInTheDocument()
    const editButtons = screen.getAllByRole('button', { name: 'Editar' })
    expect(editButtons[0]).toBeEnabled()
    expect(editButtons[1]).toBeDisabled()

    await user.click(
      screen.getByRole('button', { name: 'Retomar operação pendente' }),
    )
    expect(await screen.findByLabelText('Título')).toHaveValue('Rascunho A')
    expect(screen.getByRole('heading', { name: 'Editar kit' })).toBeInTheDocument()
    expect(fetchKit).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Fechar' }))
    expect(
      await screen.findByRole('button', { name: 'Retomar operação pendente' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/operação de kit pendente/i)).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Editar' })[0]).toBeEnabled()
    expect(screen.getAllByRole('button', { name: 'Editar' })[1]).toBeDisabled()
  })

  it('does not show a pending form from kit A as if it were kit B', async () => {
    const kitB = { ...kit, id: 6, slug: 'kit-b', title: 'Kit B' }
    localStorage.setItem(kitPendingKey(1), JSON.stringify({
      operationId: OPERATION,
      mode: 'update',
      kitId: 5,
      baseVersion: 0,
      payload: { title: 'Rascunho A', expected_version: 0 },
      form: { title: 'Rascunho A', description: 'Faca e tábua' },
      listing: kit,
    }))
    fetchKit.mockResolvedValue({ kind: 'ok', status: 200, listing: kitB })

    render(<KitEditor kitId={6} userId={1} />)

    expect(await screen.findByLabelText('Título')).toHaveValue('Kit B')
    expect(fetchKit).toHaveBeenCalledWith(6, expect.anything())
    expect(screen.queryByDisplayValue('Rascunho A')).not.toBeInTheDocument()
    expect(
      screen.queryByText(/operação de kit não confirmada/i),
    ).not.toBeInTheDocument()
  })

  it('restores an uncertain draft after reload and confirms it', async () => {
    const user = userEvent.setup()
    createKit.mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    const first = render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Novo kit' }))
    await fillNewKitBasics(user)
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    await waitFor(() => expect(createKit).toHaveBeenCalledTimes(1))
    expect(localStorage.getItem(kitPendingKey(1))).not.toBeNull()
    first.unmount()

    render(<KitManagement userId={1} />)
    expect(
      await screen.findByRole('button', { name: 'Retomar operação pendente' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/operação de kit pendente/i)).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: 'Retomar operação pendente' }),
    )
    expect(await screen.findByLabelText('Título')).toHaveValue('Kit Novo')
    expect(screen.getByLabelText('Descrição')).toHaveValue('Faca e tábua')

    await user.click(
      screen.getByRole('button', { name: 'Verificar estado' }),
    )
    expect(
      await screen.findByText('Operação confirmada no servidor.'),
    ).toBeInTheDocument()
    expect(localStorage.getItem(kitPendingKey(1))).toBeNull()
  })

  it('ignores a delayed response after switching administrator', async () => {
    const user = userEvent.setup()
    let resolveCreate
    createKit.mockReturnValueOnce(new Promise(resolve => {
      resolveCreate = resolve
    }))
    const { rerender } = render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Novo kit' }))
    await fillNewKitBasics(user)
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))
    await waitFor(() => expect(createKit).toHaveBeenCalledTimes(1))
    expect(localStorage.getItem(kitPendingKey(1))).not.toBeNull()

    rerender(<KitManagement userId={2} />)
    expect(
      await screen.findByRole('button', { name: 'Novo kit' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByText(/operação de kit pendente/i)).not.toBeInTheDocument()

    resolveCreate({ kind: 'uncertain', status: 0 })
    await waitFor(() => {
      expect(localStorage.getItem(kitPendingKey(1))).not.toBeNull()
    })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByText(/operação de kit pendente/i)).not.toBeInTheDocument()
    expect(localStorage.getItem(kitPendingKey(2))).toBeNull()

    rerender(<KitManagement userId={1} />)
    expect(
      await screen.findByRole('button', { name: 'Retomar operação pendente' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/operação de kit pendente/i)).toBeInTheDocument()
  })

  it('searches and paginates products while keeping the selection and components', async () => {
    const user = userEvent.setup()
    fetchProducts
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        products: [{ id: 1, name: 'Faca' }],
        count: 3,
        page: 1,
        pageSize: 20,
        pages: 2,
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        products: [{ id: 2, name: 'Tábua' }],
        count: 3,
        page: 2,
        pageSize: 20,
        pages: 2,
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        products: [{ id: 3, name: 'Faca Heineken' }],
        count: 1,
        page: 1,
        pageSize: 20,
        pages: 1,
      })
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Novo kit' }))
    const dialog = await screen.findByRole('dialog')
    const picker = within(dialog)

    expect(
      await screen.findByRole('option', { name: 'Faca' }),
    ).toBeInTheDocument()
    expect(fetchProducts).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: '', page: 1, pageSize: 20 }),
    )
    await user.selectOptions(screen.getByLabelText('Produto'), '1')
    await screen.findByRole('option', { name: /10 polegadas/ })
    await user.selectOptions(screen.getByLabelText('Variante'), '10')
    await user.click(screen.getByRole('button', { name: 'Adicionar componente' }))
    expect(
      screen.getByText('Faca — 9 polegadas (FACA-1)'),
    ).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Variante'), '10')

    await user.click(picker.getByRole('button', { name: 'Próxima' }))
    await waitFor(() => {
      expect(fetchProducts).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 2 }),
      )
    })
    expect(
      await screen.findByRole('option', { name: 'Tábua' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Produto')).toHaveValue('1')
    expect(screen.getByLabelText('Variante')).toHaveValue('10')
    expect(
      screen.getByText('Faca — 9 polegadas (FACA-1)'),
    ).toBeInTheDocument()

    await user.type(picker.getByLabelText('Buscar produtos'), 'heineken')
    await user.click(picker.getByRole('button', { name: 'Buscar produtos' }))
    await waitFor(() => {
      expect(fetchProducts).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: 'heineken', page: 1 }),
      )
    })
    expect(
      await screen.findByRole('option', { name: 'Faca Heineken' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Faca — 9 polegadas (FACA-1)'),
    ).toBeInTheDocument()
  })

  it('keeps selection and components when the product search fails', async () => {
    const user = userEvent.setup()
    fetchProducts
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        products: [{ id: 1, name: 'Faca' }],
        count: 1,
        page: 1,
        pageSize: 20,
        pages: 1,
      })
      .mockRejectedValueOnce(new Error('network'))
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        products: [{ id: 2, name: 'Tábua' }],
        count: 1,
        page: 1,
        pageSize: 20,
        pages: 1,
      })
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Novo kit' }))
    expect(
      await screen.findByRole('option', { name: 'Faca' }),
    ).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Produto'), '1')
    await screen.findByRole('option', { name: /10 polegadas/ })
    await user.selectOptions(screen.getByLabelText('Variante'), '10')
    await user.click(screen.getByRole('button', { name: 'Adicionar componente' }))
    await user.selectOptions(screen.getByLabelText('Variante'), '10')

    await user.type(screen.getByLabelText('Buscar produtos'), 'tabua')
    await user.click(screen.getByRole('button', { name: 'Buscar produtos' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /conectar ao serviço de produtos/i,
    )
    expect(screen.getByLabelText('Produto')).toHaveValue('1')
    expect(screen.getByLabelText('Variante')).toHaveValue('10')
    expect(
      screen.getByText('Faca — 9 polegadas (FACA-1)'),
    ).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: 'Tentar carregar produtos novamente' }),
    )
    expect(
      await screen.findByRole('option', { name: 'Tábua' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Produto')).toHaveValue('1')
    expect(screen.getByLabelText('Variante')).toHaveValue('10')
    expect(
      screen.getByText('Faca — 9 polegadas (FACA-1)'),
    ).toBeInTheDocument()
  })
})

describe('KitManagement gallery', () => {
  const keepImage = {
    id: 30,
    operation_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    url: '/api/management/listings/kits/5/image/?v=30',
    width: 10,
    height: 10,
    content_type: 'image/png',
    byte_size: 100,
    created_at: '2026-12-17T12:00:00+00:00',
  }
  const newImage = {
    id: 31,
    operation_id: OPERATION,
    url: '/api/management/listings/kits/5/image/?v=31',
    width: 10,
    height: 10,
    content_type: 'image/png',
    byte_size: 100,
    created_at: '2026-12-17T12:00:00+00:00',
  }

  it('allows changing the photo of a published kit', async () => {
    const published = {
      ...kit,
      state: 'published',
      editable: false,
      image: keepImage,
      images: [keepImage],
    }
    fetchKits.mockResolvedValue(page([published]))
    fetchKit.mockResolvedValue({ kind: 'ok', status: 200, listing: published })
    uploadKitImage.mockResolvedValue({
      kind: 'ok', status: 200, image: newImage,
    })
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')

    const input = screen.getByLabelText('Foto do kit')
    expect(input).not.toBeDisabled()
    const file = new File(['new'], 'new.png', { type: 'image/png' })
    await user.upload(input, file)
    await user.click(screen.getByRole('button', { name: 'Enviar foto' }))
    await waitFor(() => expect(uploadKitImage).toHaveBeenCalledWith(
      5, file, OPERATION,
    ))
    expect(
      await screen.findByRole('img', { name: 'Foto do kit' }),
    ).toHaveAttribute('src', newImage.url)
  })

  it('shows multiple kit photos, sets cover and removes a photo', async () => {
    const withGallery = {
      ...kit,
      image: keepImage,
      images: [keepImage, newImage],
    }
    fetchKits.mockResolvedValue(page([withGallery]))
    fetchKit.mockResolvedValue({ kind: 'ok', status: 200, listing: withGallery })
    setKitImageCover.mockResolvedValue({
      kind: 'ok',
      status: 200,
      cover: newImage,
      image: newImage,
      images: [newImage, keepImage],
    })
    removeKitImage.mockResolvedValue({
      kind: 'ok',
      status: 200,
      cover: newImage,
      image: newImage,
      images: [newImage],
    })
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')

    await user.click(screen.getByRole('button', { name: 'Definir capa' }))
    await waitFor(() => expect(setKitImageCover).toHaveBeenCalledWith(5, 31))
    expect(
      await screen.findByRole('img', { name: 'Foto do kit' }),
    ).toHaveAttribute('src', newImage.url)

    const removeButtons = screen.getAllByRole('button', {
      name: 'Remover foto',
    })
    await user.click(removeButtons[removeButtons.length - 1])
    await waitFor(() => expect(removeKitImage).toHaveBeenCalledWith(5, 30))
    await waitFor(() => {
      expect(screen.getAllByRole('button', {
        name: 'Remover foto',
      })).toHaveLength(1)
    })
  })

  it('selects a photo before saving and uploads it after creating the kit', async () => {
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')

    await user.click(screen.getByRole('button', { name: 'Novo kit' }))
    await fillNewKitBasics(user)
    await addFirstComponent(user)
    const file = new File(['new'], 'new.png', { type: 'image/png' })
    await user.upload(screen.getByLabelText('Foto do kit'), file)
    expect(screen.getByText('new.png')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Salvar rascunho' }))

    await waitFor(() => expect(uploadKitImage).toHaveBeenCalledWith(
      createdKit.id, file, OPERATION,
    ))
    expect(
      await screen.findByRole('img', { name: 'Foto do kit' }),
    ).toHaveAttribute('src', '/api/management/listings/kits/5/image/?v=21')
  })
})

describe('KitManagement republish', () => {
  it('offers to republish an ended kit', async () => {
    const ended = {
      ...kit,
      state: 'ended',
      editable: false,
      image: {
        id: 21,
        operation_id: OPERATION,
        url: '/api/management/listings/kits/5/image/?v=21',
        width: 10,
        height: 10,
        content_type: 'image/png',
        byte_size: 100,
        created_at: '2026-12-17T12:00:00+00:00',
      },
    }
    fetchKits.mockResolvedValue(page([ended]))
    fetchKit.mockResolvedValue({ kind: 'ok', status: 200, listing: ended })
    runKitAction.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: { ...ended, state: 'published', version: 1 },
      operation: {
        ...operation,
        kind: 'action',
        action: 'republish',
        resulting_version: 1,
        current_version: 1,
      },
    })
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')

    const republish = await screen.findByRole('button', {
      name: 'Publicar novamente',
    })
    await user.click(republish)
    await waitFor(() => expect(runKitAction).toHaveBeenCalledWith(
      5, 'republish', { operationId: OPERATION },
    ))
    expect(
      await screen.findByText('Kit publicado novamente.'),
    ).toBeInTheDocument()
  })
})

describe('KitManagement republish with pending photo', () => {
  it('uploads a selected photo before republishing the ended kit', async () => {
    const ended = {
      ...kit,
      state: 'ended',
      editable: false,
      image: {
        id: 21,
        operation_id: OPERATION,
        url: '/api/management/listings/kits/5/image/?v=21',
        width: 10,
        height: 10,
        content_type: 'image/png',
        byte_size: 100,
        created_at: '2026-12-17T12:00:00+00:00',
      },
    }
    fetchKits.mockResolvedValue(page([ended]))
    fetchKit.mockResolvedValue({ kind: 'ok', status: 200, listing: ended })
    uploadKitImage.mockResolvedValue({
      kind: 'ok',
      status: 200,
      image: {
        ...ended.image,
        id: 22,
        url: '/api/management/listings/kits/5/image/?v=22',
      },
    })
    runKitAction.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listing: { ...ended, state: 'published', version: 1 },
      operation: {
        ...operation,
        kind: 'action',
        action: 'republish',
        resulting_version: 1,
        current_version: 1,
      },
    })
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)
    await screen.findByText('Kit Churrasco')
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await screen.findByLabelText('Título')

    const file = new File(['new'], 'new.png', { type: 'image/png' })
    await user.upload(screen.getByLabelText('Foto do kit'), file)
    await user.click(screen.getByRole('button', { name: 'Publicar novamente' }))

    await waitFor(() => expect(uploadKitImage).toHaveBeenCalledWith(
      5, file, OPERATION,
    ))
    await waitFor(() => expect(runKitAction).toHaveBeenCalledWith(
      5, 'republish', { operationId: OPERATION },
    ))
  })
})

describe('KitManagement bulk actions', () => {
  it('selects kits and pauses only eligible ones with fresh operation ids', async () => {
    const user = userEvent.setup()
    const published = {
      ...kit,
      id: 6,
      slug: 'kit-b',
      title: 'Kit Publicado',
      state: 'published',
      editable: false,
    }
    fetchKits.mockResolvedValue(page([kit, published]))
    newOperationId.mockReturnValueOnce('op-1')
    render(<KitManagement userId={1} />)

    await user.click(await screen.findByRole('checkbox', {
      name: 'Selecionar Kit Churrasco',
    }))
    await user.click(screen.getByRole('checkbox', {
      name: 'Selecionar Kit Publicado',
    }))
    await user.click(screen.getByRole('button', { name: 'Pausar' }))

    await waitFor(() => expect(runKitAction).toHaveBeenCalledTimes(1))
    expect(runKitAction).toHaveBeenCalledWith(6, 'pause', { operationId: 'op-1' })
    expect(await screen.findByText(
      '1 kit(s) pausado(s); 1 ignorado(s) por situação incompatível.',
    )).toBeInTheDocument()
    expect(fetchKits).toHaveBeenCalledTimes(2)
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
  })

  it('disables actions without eligible rows and supports select all / clear', async () => {
    const user = userEvent.setup()
    const published = {
      ...kit,
      id: 6,
      slug: 'kit-b',
      title: 'Kit Publicado',
      state: 'published',
      editable: false,
    }
    fetchKits.mockResolvedValue(page([kit, published]))
    render(<KitManagement userId={1} />)

    await user.click(await screen.findByRole('checkbox', {
      name: 'Selecionar Kit Churrasco',
    }))
    expect(screen.getByRole('button', { name: 'Publicar' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Pausar' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Retomar' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Publicar novamente' }))
      .toBeDisabled()
    expect(screen.getByRole('button', { name: 'Encerrar' })).toBeDisabled()

    await user.click(screen.getByRole('checkbox', {
      name: 'Selecionar todos desta página',
    }))
    expect(screen.getByText('2 selecionado(s)')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Pausar' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: 'Limpar seleção' }))
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', {
      name: 'Selecionar Kit Churrasco',
    })).not.toBeChecked()
  })

  it('reports partial failure without retrying uncertain items', async () => {
    const user = userEvent.setup()
    const kitA = {
      ...kit, id: 5, slug: 'kit-a', title: 'Kit A',
      state: 'published', editable: false,
    }
    const kitB = {
      ...kit, id: 6, slug: 'kit-b', title: 'Kit B',
      state: 'published', editable: false,
    }
    const kitC = {
      ...kit, id: 7, slug: 'kit-c', title: 'Kit C',
      state: 'published', editable: false,
    }
    fetchKits.mockResolvedValue(page([kitA, kitB, kitC]))
    newOperationId
      .mockReturnValueOnce('op-1')
      .mockReturnValueOnce('op-2')
      .mockReturnValueOnce('op-3')
    runKitAction
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        listing: { ...kitA, state: 'paused', version: 1 },
      })
      .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        listing: { ...kitC, state: 'paused', version: 1 },
      })
    render(<KitManagement userId={1} />)

    await user.click(await screen.findByRole('checkbox', {
      name: 'Selecionar todos desta página',
    }))
    await user.click(screen.getByRole('button', { name: 'Pausar' }))

    const alert = await screen.findByText(
      '2 kit(s) pausado(s); 1 falharam. '
      + 'Confira a lista antes de tentar de novo.',
    )
    expect(alert).toHaveAttribute('role', 'alert')
    expect(runKitAction.mock.calls).toEqual([
      [5, 'pause', { operationId: 'op-1' }],
      [6, 'pause', { operationId: 'op-2' }],
      [7, 'pause', { operationId: 'op-3' }],
    ])
    expect(runKitAction).toHaveBeenCalledTimes(3)
    expect(fetchKits).toHaveBeenCalledTimes(2)
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
  })

  it('clears kit selection on page, search and situation tab changes', async () => {
    const user = userEvent.setup()
    const kitA = { ...kit, id: 5, slug: 'kit-a', title: 'Kit A' }
    const kitB = { ...kit, id: 6, slug: 'kit-b', title: 'Kit B' }
    fetchKits
      .mockResolvedValueOnce(page([kitA], { page: 1, pages: 2, count: 2 }))
      .mockResolvedValueOnce(page([kitB], { page: 2, pages: 2, count: 2 }))
      .mockResolvedValueOnce(page([kitA, kitB], { page: 1, pages: 1, count: 2 }))
      .mockResolvedValueOnce(page([kitA, kitB], { page: 1, pages: 1, count: 2 }))
    render(<KitManagement userId={1} />)

    await user.click(await screen.findByRole('checkbox', {
      name: 'Selecionar Kit A',
    }))
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    expect(await screen.findByRole('checkbox', { name: 'Selecionar Kit B' }))
      .not.toBeChecked()
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: 'Selecionar Kit B' }))
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Buscar kits'), 'kit')
    await user.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => expect(fetchKits).toHaveBeenCalledTimes(3))
    await user.click(await screen.findByRole('checkbox', {
      name: 'Selecionar Kit A',
    }))
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Rascunhos' }))
    await waitFor(() => expect(fetchKits).toHaveBeenCalledTimes(4))
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Selecionar Kit A' }))
      .not.toBeChecked()
  })

  it('clears kit selection when clearing the search', async () => {
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)

    await screen.findByText('Kit Churrasco')
    await user.type(screen.getByLabelText('Buscar kits'), 'churrasco')
    await user.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => expect(fetchKits).toHaveBeenCalledTimes(2))
    await user.click(await screen.findByRole('checkbox', {
      name: 'Selecionar Kit Churrasco',
    }))
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Limpar' }))
    await waitFor(() => expect(fetchKits).toHaveBeenCalledTimes(3))
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', {
      name: 'Selecionar Kit Churrasco',
    })).not.toBeChecked()
  })

  it('blocks bulk selection with a pending kit operation', async () => {
    localStorage.setItem(kitPendingKey(1), JSON.stringify({
      operationId: OPERATION,
      mode: 'update',
      kitId: 5,
      baseVersion: 0,
      payload: {},
      form: {},
    }))
    render(<KitManagement userId={1} />)

    expect(await screen.findByRole('checkbox', {
      name: 'Selecionar Kit Churrasco',
    })).toBeDisabled()
    expect(screen.getByRole('checkbox', {
      name: 'Selecionar todos desta página',
    })).toBeDisabled()
  })

  it('blocks bulk selection while the kit editor is open', async () => {
    const user = userEvent.setup()
    render(<KitManagement userId={1} />)

    await user.click(await screen.findByRole('button', { name: 'Editar' }))
    await screen.findByRole('dialog')
    expect(screen.getByRole('checkbox', {
      name: 'Selecionar Kit Churrasco',
    })).toBeDisabled()
  })
})
