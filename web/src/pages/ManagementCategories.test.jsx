import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ManagementCategories from './ManagementCategories.jsx'

const { refreshMock } = vi.hoisted(() => ({ refreshMock: vi.fn() }))

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => ({ refresh: refreshMock }),
}))

vi.mock('../api/categories.js', () => ({
  createCategory: vi.fn(),
  fetchManagedCategories: vi.fn(),
  updateCategory: vi.fn(),
}))

import {
  createCategory,
  fetchManagedCategories,
  updateCategory,
} from '../api/categories.js'

function category(overrides) {
  return {
    id: 1,
    name: 'Raiz',
    description: '',
    slug: 'raiz',
    parent_id: null,
    sort_order: 0,
    is_active: true,
    effective_active: true,
    blocked_by: null,
    path: 'Raiz',
    depth: 0,
    created_at: '2026-12-13T12:00:00+00:00',
    updated_at: '2026-12-13T12:00:00+00:00',
    ...overrides,
  }
}

const root = category({
  id: 1,
  name: 'Mãe',
  slug: 'mae',
  is_active: false,
  effective_active: false,
  path: 'Mãe',
})
const child = category({
  id: 2,
  name: 'Filha',
  slug: 'filha',
  parent_id: 1,
  path: 'Mãe / Filha',
  depth: 1,
  effective_active: false,
  blocked_by: { id: 1, name: 'Mãe' },
})
const other = category({ id: 3, name: 'Outra', slug: 'outra' })

function renderPanel() {
  return render(<ManagementCategories />)
}

function rowFor(path) {
  const pathNode = screen
    .getAllByText(path)
    .find(node => node.classList.contains('category-path'))
  return pathNode.closest('li')
}

beforeEach(() => {
  vi.clearAllMocks()
  fetchManagedCategories.mockResolvedValue({
    kind: 'ok',
    status: 200,
    categories: [root, child, other],
  })
  createCategory.mockResolvedValue({ kind: 'ok', status: 201, category: other })
  updateCategory.mockResolvedValue({ kind: 'ok', status: 200, category: other })
})

describe('ManagementCategories', () => {
  it('lists path, own state and effective availability without a delete action', async () => {
    renderPanel()

    expect(await screen.findByText('Mãe / Filha')).toBeInTheDocument()
    const childRow = within(rowFor('Mãe / Filha'))
    expect(childRow.getByText('Ativa')).toBeInTheDocument()
    expect(childRow.getByText('Indisponível')).toBeInTheDocument()
    expect(childRow.getByText('Bloqueada por Mãe.')).toBeInTheDocument()
    expect(childRow.queryByRole('button', { name: 'Excluir' })).not.toBeInTheDocument()

    const rootRow = within(rowFor('Mãe'))
    expect(rootRow.getByText('Inativa')).toBeInTheDocument()
    expect(rootRow.getByRole('button', { name: 'Ativar' })).toBeInTheDocument()
  })

  it('shows load failure and retries without losing the panel', async () => {
    fetchManagedCategories
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        categories: [root],
      })
    renderPanel()

    expect(await screen.findByRole('alert')).toHaveTextContent(/conectar/i)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar de novo' }))

    expect(await screen.findByText('Mãe', { selector: '.category-path' })).toBeInTheDocument()
    expect(fetchManagedCategories).toHaveBeenCalledTimes(2)
  })

  it('creates a root category with the expected allowlisted payload', async () => {
    fetchManagedCategories
      .mockResolvedValueOnce({ kind: 'ok', status: 200, categories: [root] })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        categories: [root, other],
      })
    renderPanel()
    const user = userEvent.setup()
    await screen.findByText('Mãe', { selector: '.category-path' })

    await user.click(screen.getByRole('button', { name: 'Nova categoria' }))
    await user.type(screen.getByLabelText('Nome'), 'Nova raiz')
    await user.click(screen.getByRole('button', { name: 'Criar categoria' }))

    await waitFor(() => {
      expect(createCategory).toHaveBeenCalledWith({
        name: 'Nova raiz',
        description: '',
        parent: null,
        sort_order: 0,
        is_active: true,
      })
    })
    expect(await screen.findByText('Categoria criada.')).toBeInTheDocument()
    await waitFor(() => expect(fetchManagedCategories).toHaveBeenCalledTimes(2))
  })

  it('preserves the draft and focuses the field on validation failure', async () => {
    createCategory.mockResolvedValue({
      kind: 'validation',
      status: 400,
      fields: { slug: ['Informe um slug com letras ou números.'] },
    })
    renderPanel()
    const user = userEvent.setup()
    await screen.findByText('Mãe', { selector: '.category-path' })

    await user.click(screen.getByRole('button', { name: 'Nova categoria' }))
    await user.type(screen.getByLabelText('Nome'), 'Categoria nova')
    await user.type(screen.getByLabelText('Slug'), '!!!')
    await user.click(screen.getByRole('button', { name: 'Criar categoria' }))

    expect(await screen.findByText('Informe um slug com letras ou números.')).toBeInTheDocument()
    expect(screen.getByLabelText('Nome')).toHaveValue('Categoria nova')
    expect(screen.getByLabelText('Slug')).toHaveValue('!!!')
    expect(screen.getByLabelText('Slug')).toHaveFocus()
    expect(fetchManagedCategories).toHaveBeenCalledTimes(1)
  })

  it('keeps the draft and does not reload or retry after an uncertain create', async () => {
    createCategory.mockResolvedValue({ kind: 'uncertain', status: 0 })
    renderPanel()
    const user = userEvent.setup()
    await screen.findByText('Mãe', { selector: '.category-path' })

    await user.click(screen.getByRole('button', { name: 'Nova categoria' }))
    await user.type(screen.getByLabelText('Nome'), 'Incerta')
    await user.click(screen.getByRole('button', { name: 'Criar categoria' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/não foi possível confirmar/i)
    expect(screen.getByLabelText('Nome')).toHaveValue('Incerta')
    expect(fetchManagedCategories).toHaveBeenCalledTimes(1)
    expect(createCategory).toHaveBeenCalledTimes(1)
  })

  it('prevents a duplicate submit while the request is pending', async () => {
    createCategory.mockReturnValue(new Promise(() => {}))
    renderPanel()
    const user = userEvent.setup()
    await screen.findByText('Mãe', { selector: '.category-path' })

    await user.click(screen.getByRole('button', { name: 'Nova categoria' }))
    await user.type(screen.getByLabelText('Nome'), 'Pendente')
    const submit = screen.getByRole('button', { name: 'Criar categoria' })
    await user.click(submit)
    await user.click(submit)

    expect(createCategory).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('button', { name: 'Salvando…' })).toBeDisabled()
  })

  it('excludes the category and its descendants from the parent selector', async () => {
    const grandchild = category({
      id: 4,
      name: 'Neta',
      slug: 'neta',
      parent_id: 2,
      path: 'Mãe / Filha / Neta',
      depth: 2,
    })
    fetchManagedCategories.mockResolvedValue({
      kind: 'ok',
      status: 200,
      categories: [root, child, grandchild, other],
    })
    renderPanel()
    const user = userEvent.setup()
    await screen.findByText('Mãe / Filha / Neta')

    const rootRow = within(rowFor('Mãe'))
    await user.click(rootRow.getByRole('button', { name: 'Editar' }))
    let options = within(screen.getByLabelText('Categoria pai')).getAllByRole('option')
    expect(options.map(option => option.value)).toEqual(['', '3'])

    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    const childRow = within(rowFor('Mãe / Filha'))
    await user.click(childRow.getByRole('button', { name: 'Editar' }))
    options = within(screen.getByLabelText('Categoria pai')).getAllByRole('option')
    expect(options.map(option => option.value)).toEqual(['', '1', '3'])
  })

  it('confirms inactivation with the subtree impact before writing', async () => {
    const grandchild = category({
      id: 4,
      name: 'Neta',
      slug: 'neta',
      parent_id: 2,
      path: 'Mãe / Filha / Neta',
      depth: 2,
    })
    updateCategory.mockResolvedValue({ kind: 'ok', status: 200, category: child })
    fetchManagedCategories
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        categories: [root, child, grandchild],
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        categories: [root, child, grandchild],
      })
    renderPanel()
    const user = userEvent.setup()
    await screen.findByText('Mãe / Filha / Neta')

    const childRow = within(rowFor('Mãe / Filha'))
    await user.click(childRow.getByRole('button', { name: 'Inativar' }))

    const confirmation = screen.getByRole('group', { name: 'Confirmar inativação de Filha' })
    expect(confirmation).toHaveTextContent(/todas as subcategorias/i)
    expect(updateCategory).not.toHaveBeenCalled()

    await user.click(within(confirmation).getByRole('button', { name: 'Confirmar inativação' }))

    await waitFor(() => {
      expect(updateCategory).toHaveBeenCalledWith(2, { is_active: false })
    })
  })

  it('activates an inactive category directly', async () => {
    renderPanel()
    const user = userEvent.setup()
    await screen.findByText('Mãe', { selector: '.category-path' })

    await user.click(within(rowFor('Mãe')).getByRole('button', { name: 'Ativar' }))

    await waitFor(() => {
      expect(updateCategory).toHaveBeenCalledWith(1, { is_active: true })
    })
  })

  it('refreshes the session when the list answers anonymously', async () => {
    fetchManagedCategories.mockResolvedValue({ kind: 'anonymous', status: 401 })
    renderPanel()

    expect(await screen.findByRole('alert')).toHaveTextContent(/sessão expirou/i)
    expect(refreshMock).toHaveBeenCalledWith({ quiet: true })
  })
})
