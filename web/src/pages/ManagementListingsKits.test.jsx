import { render, screen, waitFor } from '@testing-library/react'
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

vi.mock('../api/managementProducts.js', () => ({
  fetchProducts: vi.fn(),
  fetchProduct: vi.fn(),
  newOperationId: vi.fn(),
}))

vi.mock('../api/categories.js', () => ({
  fetchManagedCategories: vi.fn(),
}))

import { fetchListings } from '../api/managementListings.js'
import { fetchKits } from '../api/managementKits.js'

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
  operation_id: null,
  product: null,
  image: null,
  items: [],
  created_at: '2026-12-17T12:00:00+00:00',
  updated_at: '2026-12-17T12:00:00+00:00',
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
  fetchListings.mockResolvedValue({
    kind: 'ok',
    status: 200,
    listings: [],
    count: 0,
    page: 1,
    pages: 0,
  })
  fetchKits.mockResolvedValue({
    kind: 'ok',
    status: 200,
    kits: [kit],
    count: 1,
    page: 1,
    pages: 1,
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('ManagementListings kit navigation', () => {
  it('switches to kit management without changing the single listing tabs', async () => {
    const user = userEvent.setup()
    render(<ManagementListings />)

    expect(
      await screen.findByRole('button', { name: 'Novo anúncio' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Publicados' }))
      .toHaveAttribute('aria-selected', 'true')
    const individualTab = screen.getByRole('tab', {
      name: 'Anúncios individuais',
    })
    const kitsTab = screen.getByRole('tab', { name: 'Kits' })
    for (const tab of [individualTab, kitsTab]) {
      const icon = tab.querySelector('svg')
      expect(icon).not.toBeNull()
      expect(icon).toHaveAttribute('aria-hidden', 'true')
      expect(icon).toHaveAttribute('focusable', 'false')
    }
    expect(individualTab.querySelector('svg').innerHTML)
      .not.toBe(kitsTab.querySelector('svg').innerHTML)

    await user.click(kitsTab)
    expect(await screen.findByText('Kit Churrasco')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Novo kit' }),
    ).toBeInTheDocument()
    expect(fetchKits).toHaveBeenCalled()

    await user.click(
      screen.getByRole('tab', { name: 'Anúncios individuais' }),
    )
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Novo anúncio' }),
      ).toBeInTheDocument()
    })
    expect(screen.getByRole('tab', { name: 'Publicados' }))
      .toHaveAttribute('aria-selected', 'true')
  })

  it('clears listing selection when switching to kits and back', async () => {
    const user = userEvent.setup()
    fetchListings.mockResolvedValue({
      kind: 'ok',
      status: 200,
      listings: [{
        id: 1,
        slug: 'faca',
        state: 'draft',
        featured: false,
        sort_order: 0,
        starts_at: null,
        ends_at: null,
        product: {
          id: 1,
          name: 'Faca',
          description: '',
          is_active: true,
          category: {
            id: 1,
            name: 'Facas',
            path: 'Facas',
            effective_active: true,
          },
        },
        variant_count: 1,
        sold_out: false,
        price_from: '10.00',
        version: 0,
        created_at: '2026-12-17T12:00:00+00:00',
        updated_at: '2026-12-17T12:00:00+00:00',
      }],
      count: 1,
      page: 1,
      pages: 1,
    })
    render(<ManagementListings />)

    await user.click(
      await screen.findByRole('checkbox', { name: 'Selecionar Faca' }),
    )
    expect(screen.getByText('1 selecionado(s)')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Kits' }))
    expect(await screen.findByText('Kit Churrasco')).toBeInTheDocument()
    await user.click(
      screen.getByRole('tab', { name: 'Anúncios individuais' }),
    )
    expect(await screen.findByRole('checkbox', { name: 'Selecionar Faca' }))
      .not.toBeChecked()
    expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
  })
})
