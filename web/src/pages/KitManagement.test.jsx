import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import KitManagement from './KitManagement.jsx'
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
  runKitAction,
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

function page(items = []) {
  return {
    kind: 'ok',
    status: 200,
    kits: items,
    count: items.length,
    page: 1,
    pages: items.length ? 1 : 0,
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
})
