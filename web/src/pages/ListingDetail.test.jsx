import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ListingDetail from './ListingDetail.jsx'

vi.mock('../api/listings.js', () => ({
  fetchPublicListing: vi.fn(),
}))

import { fetchPublicListing } from '../api/listings.js'

function listing(overrides = {}) {
  return {
    slug: 'faca-heineken',
    notice: null,
    featured: true,
    sort_order: 2,
    starts_at: '2026-12-15T12:00:00+00:00',
    ends_at: null,
    product: {
      id: 1,
      name: 'Faca Heineken',
      description: 'Cabo de madeira',
      category: { id: 1, name: 'Facas', slug: 'facas', path: 'Facas' },
    },
    variant_count: 2,
    sold_out: false,
    price_from: '299.90',
    base_price_from: '329.90',
    discount_percent: '9.09',
    variants: [
      {
        id: 3,
        label: '9 polegadas',
        attributes: { aco: 'carbono' },
        base_price: '329.90',
        offer_price: '299.90',
        effective_price: '299.90',
        discount_percent: '9.09',
        available: true,
        sold_out: false,
        purchase_limit: 2,
      },
      {
        id: 4,
        label: '10 polegadas',
        attributes: {},
        base_price: '399.90',
        offer_price: null,
        effective_price: '399.90',
        discount_percent: null,
        available: false,
        sold_out: true,
        purchase_limit: null,
      },
    ],
    options: [
      {
        name: 'Tamanho',
        kind: 'single_choice',
        required: true,
        max_length: null,
        choices: [{ label: 'Grande' }, { label: 'Média' }],
      },
      {
        name: 'Observação',
        kind: 'free_text',
        required: false,
        max_length: 120,
        choices: [],
      },
    ],
    ...overrides,
  }
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/produto/faca-heineken']}>
      <Routes>
        <Route path="/produto/:slug" element={<ListingDetail />} />
        <Route path="/" element={<p>Catálogo</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: listing() })
})

describe('ListingDetail', () => {
  it('shows variants, prices, discount and informative options without purchase', async () => {
    const user = userEvent.setup()
    renderPage()

    expect(
      await screen.findByRole('heading', { name: 'Faca Heineken' }),
    ).toBeInTheDocument()
    expect(screen.getByText('-9.09%')).toBeInTheDocument()
    expect(screen.getAllByText('R$ 329,90').length).toBeGreaterThan(0)
    expect(screen.getByText('Disponível')).toBeInTheDocument()
    expect(screen.getByText(/Limite comercial de 2 unidade/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /10 polegadas/ }))
    expect(screen.getAllByText('Esgotado').length).toBeGreaterThan(0)

    expect(screen.getByText(/Tamanho/)).toBeInTheDocument()
    expect(screen.getByLabelText('Grande')).toBeInTheDocument()
    expect(screen.getByLabelText('Observação')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /comprar|carrinho/i }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByText('Compra online ainda não disponível para este anúncio.'),
    ).toBeInTheDocument()
  })

  it('shows the historical notice for a paused campaign', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({ notice: 'paused' }),
    })
    renderPage()
    expect(
      await screen.findByText(/Este anúncio está pausado/),
    ).toBeInTheDocument()
  })

  it('selects the first available variant while keeping sold out ones visible', async () => {
    const base = listing().variants[0]
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        variants: [
          { ...base, id: 3, label: '9 polegadas', available: false, sold_out: true },
          {
            ...base,
            id: 4,
            label: '10 polegadas',
            base_price: '399.90',
            offer_price: null,
            effective_price: '399.90',
            discount_percent: null,
            available: true,
            sold_out: false,
          },
        ],
      }),
    })
    renderPage()

    const second = await screen.findByRole('button', { name: /10 polegadas/ })
    expect(second).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /9 polegadas/ })).toBeInTheDocument()
  })

  it('marks a paused campaign as unavailable even with stock', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({ notice: 'paused' }),
    })
    renderPage()

    expect(await screen.findByText('Indisponível')).toBeInTheDocument()
    expect(screen.queryByText('Disponível')).not.toBeInTheDocument()
  })

  it('renders the minimal unavailable historical page without prices or options', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        notice: 'unavailable',
        sold_out: true,
        variant_count: 0,
        price_from: null,
        base_price_from: null,
        discount_percent: null,
        variants: [],
        options: [],
        product: {
          ...listing().product,
          description: '',
          image: null,
        },
      }),
    })
    renderPage()

    expect(
      await screen.findByText(/indisponível no momento/i),
    ).toBeInTheDocument()
    expect(screen.queryByText(/R\$/, { selector: 'strong' })).not.toBeInTheDocument()
    expect(screen.queryByText(/Escolha a variante/)).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /comprar|carrinho/i }),
    ).not.toBeInTheDocument()
  })

  it('reports a missing listing', async () => {
    fetchPublicListing.mockResolvedValue({ kind: 'not_found', status: 404 })
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Anúncio não encontrado.',
    )
  })
})
