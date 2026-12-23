import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ListingDetail from './ListingDetail.jsx'
import { CartProvider } from '../lib/CartContext.jsx'
import { CART_V2_KEY } from '../lib/cart.js'

vi.mock('../api/listings.js', () => ({
  fetchPublicListing: vi.fn(),
  fetchPublicListingById: vi.fn(),
}))
vi.mock('../auth/useAuth.js', () => ({ useAuth: vi.fn() }))
vi.mock('../api/clients.js', () => ({ fetchAddresses: vi.fn() }))
vi.mock('../api/shippingQuotes.js', () => ({ estimateShippingQuote: vi.fn() }))

import { fetchPublicListing, fetchPublicListingById } from '../api/listings.js'
import { useAuth } from '../auth/useAuth.js'
import { fetchAddresses } from '../api/clients.js'
import { estimateShippingQuote } from '../api/shippingQuotes.js'

const styles = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf8')

function listing(overrides = {}) {
  return {
    id: 10,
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
        id: 1,
        name: 'Tamanho',
        kind: 'single_choice',
        required: false,
        max_length: null,
        choices: [
          { id: 11, label: 'Grande' },
          { id: 12, label: 'Média' },
        ],
      },
      {
        id: 2,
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

function HomeProbe() {
  const location = useLocation()
  return (
    <p data-testid="home-location">
      {location.pathname}|{location.hash}|{JSON.stringify(location.state)}
    </p>
  )
}

function kitListing(overrides = {}) {
  return {
    id: 20,
    kind: 'kit',
    slug: 'kit-churrasco',
    notice: null,
    featured: false,
    sort_order: 1,
    starts_at: '2026-12-15T12:00:00+00:00',
    ends_at: null,
    title: 'Kit Churrasco',
    description: 'Faca e tábua para o churrasco',
    category: { id: 2, name: 'Kits', slug: 'kits', path: 'Kits' },
    image: { url: '/api/listings/kit-churrasco/image/?v=7', width: 10, height: 10 },
    product: null,
    price_from: '199.90',
    base_price_from: null,
    discount_percent: null,
    sold_out: false,
    items: [
      {
        product: { id: 1, name: 'Faca' },
        variant: { id: 10, label: '9 polegadas', attributes: {} },
        quantity: 2,
      },
      {
        product: { id: 2, name: 'Tábua' },
        variant: { id: 11, label: 'Grande', attributes: {} },
        quantity: 1,
      },
    ],
    ...overrides,
  }
}

function renderWithCart(tree) {
  return render(
    <CartProvider products={[]} productsLoaded={false}>
      {tree}
    </CartProvider>,
  )
}

function renderPage() {
  return renderWithCart(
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
  localStorage.clear()
  fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: listing() })
  fetchPublicListingById.mockImplementation(async id => (
    id === 20
      ? { kind: 'ok', listing: kitListing() }
      : { kind: 'ok', listing: listing() }
  ))
  useAuth.mockReturnValue({
    status: 'anonymous',
    user: null,
    verificationRequired: false,
  })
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
    estimate: {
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
    },
  })
})

describe('ListingDetail', () => {
  it('renders a kit with own photo, price, components and add to cart', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing(),
    })
    const { container } = renderPage()

    expect(
      await screen.findByRole('heading', { name: 'Kit Churrasco' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Kits')).toBeInTheDocument()
    expect(screen.getByText('R$ 199,90')).toBeInTheDocument()
    expect(screen.getByText('Disponível')).toBeInTheDocument()
    expect(screen.getByText(/2× Faca/)).toBeInTheDocument()
    expect(screen.getByText('9 polegadas')).toBeInTheDocument()
    expect(screen.getByText(/1× Tábua/)).toBeInTheDocument()
    expect(screen.getByText('Grande')).toBeInTheDocument()
    expect(container.querySelector('.listing-media img')).toHaveAttribute(
      'src', '/api/listings/kit-churrasco/image/?v=7',
    )
    expect(screen.queryByText('Escolha a variante')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeEnabled()
    expect(screen.queryByText(/Compra online/)).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /checkout|comprar/i }))
      .not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voltar' })).toHaveAttribute(
      'href', '/#kits',
    )
  })

  it('marks missing shipping profile as unavailable for delivery, not sold out', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        available: false,
        unavailable_reason: 'shipping_profile_missing',
        sold_out: false,
        variants: [{
          ...listing().variants[0],
          available: false,
          sold_out: false,
          unavailable_reason: 'shipping_profile_missing',
        }],
      }),
    })
    const first = renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })
    expect(screen.getByText('Indisponível para entrega')).toBeInTheDocument()
    expect(screen.queryByText('Esgotado')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
    expect(screen.getByLabelText('Quantidade')).toBeDisabled()
    first.unmount()

    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({
        available: false,
        unavailable_reason: 'shipping_profile_missing',
        sold_out: false,
      }),
    })
    renderPage()
    await screen.findByRole('heading', { name: 'Kit Churrasco' })
    expect(screen.getByText('Indisponível para entrega')).toBeInTheDocument()
    expect(screen.queryByText('Esgotado')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
  })

  it('shows kit normal sum crossed with kit discount highlighted', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({
        base_price_from: '280.00',
        discount_percent: '28.61',
      }),
    })
    const { container } = renderPage()
    await screen.findByRole('heading', { name: 'Kit Churrasco' })
    const prices = container.querySelector('.listing-price-values')
    expect(within(prices).getByText(/^R\$\s*280,00$/)).toHaveClass('listing-base')
    expect(within(prices).getByText(/^R\$\s*199,90$/)).toBeInTheDocument()
    expect(within(prices).getByText('-28.61%')).toBeInTheDocument()
  })

  it('shows sold out kit and minimal historical kit without leaks', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({ sold_out: true }),
    })
    const first = renderPage()
    expect(await screen.findByText('Esgotado')).toBeInTheDocument()
    first.unmount()

    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({
        notice: 'ended',
        description: '',
        image: null,
        price_from: null,
        sold_out: true,
        items: [],
      }),
    })
    renderPage()
    expect(
      await screen.findByText(/Este anúncio foi encerrado/),
    ).toBeInTheDocument()
    expect(screen.getByText('Preço indisponível')).toBeInTheDocument()
    expect(screen.getByText('Sem foto')).toBeInTheDocument()
    expect(screen.queryByText(/Faca/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Tábua/)).not.toBeInTheDocument()
    expect(screen.queryByText('R$ 199,90')).not.toBeInTheDocument()
  })

  it('shows variants, prices, discount, informative options and add to cart', async () => {
    const user = userEvent.setup()
    renderPage()

    expect(
      await screen.findByRole('heading', { name: 'Faca Heineken' }),
    ).toBeInTheDocument()
    expect(screen.getByText('-9.09%')).toBeInTheDocument()
    expect(screen.getAllByText('R$ 329,90').length).toBeGreaterThan(0)
    expect(screen.getByText('Disponível')).toBeInTheDocument()
    expect(screen.getByText(/Limite comercial de 2 unidade/)).toBeInTheDocument()
    expect(screen.getByLabelText('Quantidade')).toHaveValue(1)
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: /10 polegadas/ }))
    expect(screen.getAllByText('Esgotado').length).toBeGreaterThan(0)
    expect(screen.getByLabelText('Quantidade')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()

    expect(screen.getByText(/Tamanho/)).toBeInTheDocument()
    expect(screen.getByLabelText('Grande')).toBeInTheDocument()
    expect(screen.getByLabelText('Observação')).toBeInTheDocument()
    expect(screen.queryByText(/Compra online/)).not.toBeInTheDocument()
  })

  it('offers a back button beside the title returning to the exact home card', async () => {
    const user = userEvent.setup()
    renderWithCart(
      <MemoryRouter
        initialEntries={[{
          pathname: '/produto/faca-heineken',
          state: {
            catalogHit: { slug: 'destaques', productSlug: 'faca-heineken' },
          },
        }]}
      >
        <Routes>
          <Route path="/produto/:slug" element={<ListingDetail />} />
          <Route path="/" element={<HomeProbe />} />
        </Routes>
      </MemoryRouter>,
    )

    const title = await screen.findByRole('heading', { name: 'Faca Heineken' })
    const heading = title.parentElement
    expect(heading).toHaveClass('listing-heading')
    const back = within(heading).getByRole('link', { name: 'Voltar' })
    expect(back).toHaveClass('listing-back')
    expect(back.querySelector('svg')).toBeInTheDocument()
    expect(styles).toMatch(
      /\.listing-heading\{[^}]*display:flex[^}]*align-items:center/,
    )
    expect(styles).toMatch(
      /\.listing-back\{[^}]*min-height:44px[^}]*background:linear-gradient\(150deg,#fff/,
    )

    await user.click(back)

    expect(await screen.findByTestId('home-location')).toHaveTextContent(
      '/|#destaques|{"catalogHit":{"slug":"destaques","productSlug":"faca-heineken"}}',
    )
  })

  it('falls back to the category carousel when the listing was opened directly', async () => {
    const user = userEvent.setup()
    renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    const back = screen.getByRole('link', { name: 'Voltar' })
    expect(back).toHaveAttribute('href', '/#facas')
  })

  it('keeps a 1600x1600 image inside the media panel with contained responsive CSS', async () => {
    const image = {
      url: '/media/faca-times-1600.png',
      width: 1600,
      height: 1600,
    }
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        product: { ...listing().product, image },
        variants: listing().variants.map((item, index) => ({
          ...item,
          image: index === 0 ? image : null,
        })),
      }),
    })
    const { container } = renderPage()

    expect(
      await screen.findByRole('heading', { name: 'Faca Heineken' }),
    ).toBeInTheDocument()
    const media = container.querySelector('.listing-media')
    const img = media.querySelector('img')
    expect(img).toHaveAttribute('src', image.url)
    expect(img).toHaveAttribute('width', '1600')
    expect(img).toHaveAttribute('height', '1600')
    expect(media).toContainElement(img)
    expect(media.parentElement).toHaveClass('listing-layout')
    expect(container.querySelector('.listing-info')).toBeInTheDocument()

    expect(styles).toMatch(
      /\.listing-media\{[^}]*aspect-ratio:1;max-height:min\(72vh,32rem\)/,
    )
    expect(styles).toMatch(
      /\.listing-media img\{[^}]*width:100%;height:auto;max-width:100%;max-height:100%;object-fit:contain/,
    )
    expect(styles).toMatch(
      /\.listing-layout\{[^}]*grid-template-columns:minmax\(0,[^)]*\) minmax\(0,[^)]*\)/,
    )
    expect(styles).toMatch(
      /@media\(max-width:820px\)\{\s*\.listing-layout\{grid-template-columns:minmax\(0,1fr\)\}/,
    )
    expect(styles).toMatch(/\.listing-variant-grid button\{[^}]*min-width:0/)
  })

  it('shows shimmers for the listing photo and variant thumbnails until loaded', async () => {
    const image = { url: '/media/faca-shimmer.png', width: 1200, height: 1200 }
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        product: { ...listing().product, image },
        variants: [
          { ...listing().variants[0], image: null },
          listing().variants[1],
        ],
      }),
    })
    const { container } = renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    const media = container.querySelector('.listing-media')
    const mediaImg = media.querySelector('img')
    expect(media.querySelector('.listing-media__loading')).toBeInTheDocument()

    fireEvent.load(mediaImg)
    expect(media.querySelector('.listing-media__loading')).not.toBeInTheDocument()
    expect(mediaImg).toHaveAttribute('src', image.url)

    const thumb = container.querySelector('img.listing-variant-thumb')
    expect(thumb).toHaveClass('is-loading')
    fireEvent.load(thumb)
    expect(thumb).not.toHaveClass('is-loading')
    expect(thumb).toHaveAttribute('src', image.url)

    expect(styles).toMatch(
      /\.listing-media__loading\{[^}]*background:linear-gradient\(100deg/,
    )
    expect(styles).toMatch(
      /@media \(prefers-reduced-motion:no-preference\)\{\s*\.listing-media__loading\{animation:product-thumb-shimmer/,
    )
    expect(styles).toMatch(
      /\.listing-variant-thumb\.is-loading\{[^}]*background:linear-gradient\(100deg/,
    )
  })

  it('falls back to Sem foto when the listing photo or thumbnail fails', async () => {
    const image = { url: '/media/broken.png', width: 800, height: 800 }
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        product: { ...listing().product, image },
        variants: [{ ...listing().variants[0], image }],
      }),
    })
    const { container } = renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    fireEvent.error(container.querySelector('.listing-media img'))
    const media = container.querySelector('.listing-media')
    expect(media).toHaveTextContent('Sem foto')
    expect(media.querySelector('img')).toBeNull()
    expect(media.querySelector('.listing-media__loading')).toBeNull()

    fireEvent.error(container.querySelector('img.listing-variant-thumb'))
    expect(
      container.querySelector('.listing-variant-thumb--empty'),
    ).toBeInTheDocument()
    expect(container.querySelector('img.listing-variant-thumb')).toBeNull()
  })

  it('renders a fallback panel when the listing has no image', async () => {
    const { container } = renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    const media = container.querySelector('.listing-media')
    expect(media).toHaveTextContent('Sem foto')
    expect(media.querySelector('img')).toBeNull()
    expect(container.querySelector('.listing-layout')).toContainElement(media)
    expect(container.querySelector('.listing-info')).toBeInTheDocument()
  })

  it('separates price, discount and availability into aligned accessible groups', async () => {
    const { container } = renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    const price = container.querySelector('.listing-price')
    const values = price.querySelector('.listing-price-values')
    expect(within(values).getByText('R$ 329,90')).toHaveClass('listing-base')
    expect(within(values).getByText('R$ 299,90')).toBeInTheDocument()
    expect(within(values).getByText('-9.09%')).toHaveClass('product-discount')
    const availability = within(price).getByText('Disponível')
    expect(availability).toHaveClass('listing-status--available')
    expect(values).not.toContainElement(availability)
    expect(styles).toMatch(/\.listing-status--available\{/)
    expect(styles).toMatch(/\.listing-status--soldout\{/)
    expect(styles).toMatch(/\.listing-status--unavailable\{/)
  })

  it('shows a thumbnail for each variant photo with product image fallback', async () => {
    const base = listing().variants[0]
    const variantImage = { url: '/media/variant-9.png', width: 900, height: 900 }
    const productImage = { url: '/media/product.png', width: 1200, height: 1200 }
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        product: { ...listing().product, image: productImage },
        variants: [
          { ...base, id: 3, label: '9 polegadas', image: variantImage },
          {
            ...base,
            id: 4,
            label: '10 polegadas',
            image: null,
            available: false,
            sold_out: true,
            base_price: '399.90',
            offer_price: null,
            effective_price: '399.90',
            discount_percent: null,
            purchase_limit: null,
          },
        ],
      }),
    })
    const { container } = renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    const buttons = container.querySelectorAll('.listing-variant-grid button')
    expect(buttons).toHaveLength(2)

    const firstThumb = buttons[0].querySelector('.listing-variant-thumb')
    expect(firstThumb).toHaveAttribute('src', variantImage.url)
    expect(firstThumb).toHaveAttribute('width', '900')
    expect(firstThumb).toHaveAttribute('height', '900')
    expect(firstThumb).toHaveAttribute('alt', '')

    const secondThumb = buttons[1].querySelector('.listing-variant-thumb')
    expect(secondThumb).toHaveAttribute('src', productImage.url)
    expect(secondThumb).toHaveAttribute('width', '1200')
    expect(secondThumb).toHaveAttribute('height', '1200')

    expect(screen.getByRole('button', { name: /10 polegadas/ })).toHaveTextContent(
      'R$ 399,90',
    )
    expect(styles).toMatch(
      /\.listing-variant-thumb\{[^}]*width:2\.75rem;height:2\.75rem;flex:none;object-fit:contain/,
    )
    expect(styles).toMatch(
      /\.listing-variant-grid\{[^}]*minmax\(min\(100%,10\.5rem\),1fr\)/,
    )
  })

  it('marks a sold out variant with a muted red treatment when selected', async () => {
    const user = userEvent.setup()
    renderPage()

    const available = await screen.findByRole('button', { name: /9 polegadas/ })
    const soldOut = screen.getByRole('button', { name: /10 polegadas/ })
    expect(available).not.toHaveClass('is-sold-out')
    expect(soldOut).toHaveClass('is-sold-out')

    await user.click(soldOut)
    expect(soldOut).toHaveClass('is-selected')
    expect(soldOut).toHaveClass('is-sold-out')
    expect(within(soldOut).getByText('Esgotado')).toBeInTheDocument()
    expect(styles).toMatch(
      /\.listing-variant-grid button\.is-sold-out\{[^}]*border-color:rgba\(161,38,38,\.4\)[^}]*background:rgba\(161,38,38,\.06\)/,
    )
    expect(styles).toMatch(
      /\.listing-variant-grid button\.is-sold-out\.is-selected\{[^}]*border-color:#a12626[^}]*background:rgba\(161,38,38,\.14\)/,
    )
    expect(styles).toMatch(
      /\.listing-variant-grid button\.is-sold-out \.listing-variant-thumb\{[^}]*opacity:\.55/,
    )
    expect(styles).toMatch(
      /\.listing-variant-grid button\.is-sold-out small\{[^}]*color:#a12626/,
    )
  })

  it('marks the selected variant visually and accessibly', async () => {
    const user = userEvent.setup()
    renderPage()

    const first = await screen.findByRole('button', { name: /9 polegadas/ })
    const second = screen.getByRole('button', { name: /10 polegadas/ })
    expect(first).toHaveAttribute('aria-pressed', 'true')
    expect(first).toHaveClass('is-selected')
    expect(second).toHaveAttribute('aria-pressed', 'false')
    expect(second).not.toHaveClass('is-selected')

    await user.click(second)
    expect(second).toHaveAttribute('aria-pressed', 'true')
    expect(second).toHaveClass('is-selected')
    expect(first).toHaveAttribute('aria-pressed', 'false')
    expect(first).not.toHaveClass('is-selected')
  })

  it('keeps a sold out listing visible with a disabled add button', async () => {
    const base = listing().variants[0]
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        sold_out: true,
        variants: [
          { ...base, available: false, sold_out: true },
        ],
      }),
    })
    const { container } = renderPage()

    expect(await screen.findAllByText('Esgotado')).not.toHaveLength(0)
    expect(container.querySelector('.listing-status--soldout')).toHaveTextContent('Esgotado')
    expect(screen.getByRole('button', { name: /9 polegadas/ })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
    expect(screen.queryByText(/Compra online/)).not.toBeInTheDocument()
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
    expect(screen.getByText('Indisponível')).toHaveClass('listing-status--unavailable')
    expect(screen.queryByText('Disponível')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
    expect(screen.queryByText(/Compra online/)).not.toBeInTheDocument()
  })

  it('marks a paused kit unavailable without available label or purchase path', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({ notice: 'paused', sold_out: false }),
    })
    const { container } = renderPage()

    expect(
      await screen.findByText(/Este anúncio está pausado/),
    ).toBeInTheDocument()
    expect(screen.getByText('Indisponível')).toHaveClass(
      'listing-status--unavailable',
    )
    expect(screen.queryByText(/\bDisponível\b/i)).not.toBeInTheDocument()
    expect(container.querySelector('.listing-note')).toBeNull()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
    expect(screen.queryByText(/Compra online/)).not.toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: /comprar|carrinho|checkout/i }),
    ).not.toBeInTheDocument()
    expect(screen.getByText('R$ 199,90')).toBeInTheDocument()
    expect(screen.getByText(/2× Faca/)).toBeInTheDocument()
  })

  it('keeps a paused sold out kit editorially unavailable instead of esgotado', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({ notice: 'paused', sold_out: true }),
    })
    renderPage()

    expect(await screen.findByText('Indisponível')).toHaveClass(
      'listing-status--unavailable',
    )
    expect(screen.queryByText('Esgotado')).not.toBeInTheDocument()
  })

  it('shows an ineligible paused kit as minimal unavailable', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({
        notice: 'unavailable',
        description: '',
        image: null,
        price_from: null,
        sold_out: true,
        items: [],
      }),
    })
    renderPage()

    expect(
      await screen.findByText(/indisponível no momento/i),
    ).toBeInTheDocument()
    expect(screen.getByText('Indisponível')).toHaveClass(
      'listing-status--unavailable',
    )
    expect(screen.queryByText(/R\$/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Faca|Tábua/)).not.toBeInTheDocument()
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
    const { container } = renderPage()

    expect(
      await screen.findByText(/indisponível no momento/i),
    ).toBeInTheDocument()
    expect(screen.queryByText(/R\$/, { selector: 'strong' })).not.toBeInTheDocument()
    expect(screen.queryByText(/Escolha a variante/)).not.toBeInTheDocument()
    expect(screen.queryByText('Descrição')).not.toBeInTheDocument()
    expect(container.querySelector('.listing-description-card')).toBeNull()
    expect(container.querySelector('.listing-media img')).toBeNull()
    expect(container.querySelector('.listing-media')).toHaveTextContent('Sem foto')
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
  })

  it('navigates catalog to detail, switches variant and returns without console errors', async () => {
    const user = userEvent.setup()
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})

    try {
      renderWithCart(
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route
              path="/"
              element={(
                <>
                  <h1>Catálogo</h1>
                  <Link to="/produto/faca-times">Abrir anúncio</Link>
                </>
              )}
            />
            <Route path="/produto/:slug" element={<ListingDetail />} />
          </Routes>
        </MemoryRouter>,
      )

      await user.click(screen.getByRole('link', { name: 'Abrir anúncio' }))
      expect(
        await screen.findByRole('heading', { name: 'Faca Heineken' }),
      ).toBeInTheDocument()
      expect(fetchPublicListing).toHaveBeenCalledWith(
        'faca-times',
        expect.anything(),
      )

      await user.click(screen.getByRole('button', { name: /10 polegadas/ }))
      expect(screen.getAllByText('Esgotado').length).toBeGreaterThan(0)

      await user.click(screen.getByRole('link', { name: 'Voltar ao catálogo' }))
      expect(
        await screen.findByRole('heading', { name: 'Catálogo' }),
      ).toBeInTheDocument()
      expect(errorSpy).not.toHaveBeenCalled()
    } finally {
      errorSpy.mockRestore()
    }
  })

  it('renders the product description in a white card below the detail cards', async () => {
    const { container } = renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    const layout = container.querySelector('.listing-layout')
    const descriptionCard = container.querySelector('.listing-description-card')

    expect(descriptionCard).toBeInTheDocument()
    expect(layout.nextElementSibling).toBe(descriptionCard)
    expect(
      within(descriptionCard).getByRole('heading', { name: 'Descrição' }),
    ).toBeInTheDocument()
    expect(
      within(descriptionCard).getByText('Cabo de madeira'),
    ).toHaveClass('listing-description')
    expect(styles).toMatch(
      /\.listing-description-card\{[^}]*background:linear-gradient\(155deg,#fff 0%,#f5f1e8 100%\)/,
    )
    expect(styles).toMatch(
      /\.listing-description-card\{[^}]*box-shadow:[^}]*#d9d2c5/,
    )
    expect(styles).toMatch(/\.listing-description\{[^}]*color:#3d5060/)
  })

  it('preserves line breaks in the product description', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        product: {
          ...listing().product,
          description: 'Primeira linha\nSegunda linha',
        },
      }),
    })
    const { container } = renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    const description = container.querySelector('.listing-description')
    expect(description.textContent).toBe('Primeira linha\nSegunda linha')
    expect(styles).toMatch(/\.listing-description\{[^}]*white-space:pre-line/)
  })

  it('styles detail panels white with 3D depth and readable light-theme controls', async () => {
    renderPage()

    await screen.findByRole('heading', { name: 'Faca Heineken' })
    expect(styles).toMatch(
      /\.listing-media\{[^}]*background:linear-gradient\(150deg,#fff 0%,#f2ede3 100%\)/,
    )
    expect(styles).toMatch(
      /\.listing-media\{[^}]*box-shadow:[^}]*#d9d2c5/,
    )
    expect(styles).toMatch(
      /\.listing-media img\{[^}]*perspective\([^}]*filter:none[^}]*box-shadow:/,
    )
    expect(styles).not.toMatch(
      /\.listing-media img\{[^}]*url\(#recorte-catalogo\)/,
    )
    expect(styles).toMatch(
      /\.listing-info\{[^}]*background:linear-gradient\(155deg,#fff 0%,#f5f1e8 100%\)/,
    )
    expect(styles).toMatch(/\.listing-info\{[^}]*color-scheme:light/)
    expect(styles).toMatch(
      /\.listing-info\{[^}]*box-shadow:[^}]*#d9d2c5/,
    )
    expect(styles).toMatch(
      /\.listing-variant-grid button\{[^}]*background:#fff[^}]*color:#16242f/,
    )
    expect(styles).toMatch(
      /\.listing-variant-grid button\.is-selected\{[^}]*background:#e8f4fb/,
    )
    expect(styles).toMatch(/\.listing-info \.field-hint\{color:#516372\}/)
    expect(styles).toMatch(/\.listing-info \.account-link\{color:#0e5f8e\}/)
    expect(styles).toMatch(
      /\.listing-price-values strong\{[^}]*color:#16242f/,
    )
  })

  it('darkens the shared header while scrolling the listing page', async () => {
    const { unmount } = renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    try {
      expect(document.body).not.toHaveClass('listing-scrolled')

      Object.defineProperty(window, 'scrollY', {
        value: 120,
        configurable: true,
      })
      fireEvent.scroll(window)
      expect(document.body).toHaveClass('listing-scrolled')

      Object.defineProperty(window, 'scrollY', {
        value: 0,
        configurable: true,
      })
      fireEvent.scroll(window)
      expect(document.body).not.toHaveClass('listing-scrolled')

      Object.defineProperty(window, 'scrollY', {
        value: 120,
        configurable: true,
      })
      fireEvent.scroll(window)
      expect(document.body).toHaveClass('listing-scrolled')

      unmount()
      expect(document.body).not.toHaveClass('listing-scrolled')
    } finally {
      Object.defineProperty(window, 'scrollY', {
        value: 0,
        configurable: true,
      })
    }

    expect(styles).toMatch(
      /body\.listing-scrolled nav\{[^}]*background:rgba\(16,28,38,\.96\)/,
    )
  })

  it('reports a missing listing', async () => {
    fetchPublicListing.mockResolvedValue({ kind: 'not_found', status: 404 })
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Anúncio não encontrado.',
    )
  })
})

describe('ListingDetail gallery', () => {
  const photoOne = { url: '/media/kit-1.png', width: 800, height: 800 }
  const photoTwo = { url: '/media/kit-2.png', width: 800, height: 800 }

  it('shows kit gallery thumbnails and switches the main image', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({
        image: photoOne,
        images: [photoOne, photoTwo],
      }),
    })
    const user = userEvent.setup()
    const { container } = renderPage()
    await screen.findByRole('heading', { name: 'Kit Churrasco' })

    expect(container.querySelector('.listing-layout')).toHaveClass('has-gallery')
    expect(container.querySelector('.listing-media img')).toHaveAttribute(
      'src', photoOne.url,
    )
    const buttons = screen.getAllByRole('button', { name: /Ver foto/ })
    expect(buttons).toHaveLength(2)
    expect(buttons[0]).toHaveAttribute('aria-pressed', 'true')
    await user.click(buttons[1])
    expect(container.querySelector('.listing-media img')).toHaveAttribute(
      'src', photoTwo.url,
    )
    expect(buttons[1]).toHaveAttribute('aria-pressed', 'true')

    await user.click(screen.getByRole('button', { name: 'Próxima foto' }))
    expect(container.querySelector('.listing-media img')).toHaveAttribute(
      'src', photoOne.url,
    )
    await user.click(screen.getByRole('button', { name: 'Foto anterior' }))
    expect(container.querySelector('.listing-media img')).toHaveAttribute(
      'src', photoTwo.url,
    )
    expect(container.querySelector('.listing-media')).toContainElement(
      screen.getByRole('button', { name: 'Próxima foto' }),
    )
    expect(styles).toMatch(
      /\.listing-layout\.has-gallery\{[^}]*grid-template-areas:"media info" "thumbs info"/,
    )
    expect(styles).toMatch(
      /@media\(max-width:820px\)\{[\s\S]*\.listing-layout\.has-gallery\{[^}]*grid-template-areas:"media" "thumbs" "info"/,
    )
  })

  it('shows product gallery photos beyond the cover', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        product: { ...listing().product, image: photoOne },
        images: [photoOne, photoTwo],
        variants: listing().variants.map(item => ({ ...item, image: null })),
      }),
    })
    const user = userEvent.setup()
    const { container } = renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    expect(container.querySelector('.listing-media img')).toHaveAttribute(
      'src', photoOne.url,
    )
    const buttons = screen.getAllByRole('button', { name: /Ver foto/ })
    expect(buttons).toHaveLength(2)
    await user.click(buttons[1])
    expect(container.querySelector('.listing-media img')).toHaveAttribute(
      'src', photoTwo.url,
    )
  })

  it('adds one unit with the cart icon button, hides added status and respects the purchase limit', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    const add = screen.getByRole('button', { name: 'Adicionar ao carrinho' })
    expect(add).toBeEnabled()
    expect(add.querySelector('svg')).not.toBeNull()

    await user.click(add)

    expect(screen.queryByText('Adicionado ao carrinho.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Abrir carrinho' })).not.toBeInTheDocument()
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
        version: 2,
        items: [{ listingId: 10, kind: 'single', variantId: 3, quantity: 1, options: [] }],
      })
    })

    await user.click(add)
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
        version: 2,
        items: [{ listingId: 10, kind: 'single', variantId: 3, quantity: 2, options: [] }],
      })
    })

    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
    expect(screen.getByLabelText('Quantidade')).toBeDisabled()
    expect(add).toHaveAttribute('aria-describedby', 'listing-cart-limit')
    expect(document.getElementById('listing-cart-limit')).toHaveTextContent(
      'Limite de 2 unidade(s) no carrinho atingido.',
    )

    await user.click(add)
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
      version: 2,
      items: [{ listingId: 10, kind: 'single', variantId: 3, quantity: 2, options: [] }],
    })
  })

  it('adds the chosen quantity to the cart in one click', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    const quantity = screen.getByLabelText('Quantidade')
    expect(quantity).toHaveValue(1)
    expect(quantity).toHaveAttribute('min', '1')
    expect(quantity).toHaveAttribute('max', '2')

    await user.clear(quantity)
    await user.type(quantity, '2')
    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))

    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
        version: 2,
        items: [{ listingId: 10, kind: 'single', variantId: 3, quantity: 2, options: [] }],
      })
    })
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
  })

  it('resets the chosen quantity when switching variants and never shows added status', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    const quantity = screen.getByLabelText('Quantidade')
    await user.clear(quantity)
    await user.type(quantity, '2')
    expect(quantity).toHaveValue(2)

    await user.click(screen.getByRole('button', { name: /10 polegadas/ }))

    expect(screen.getByLabelText('Quantidade')).toHaveValue(1)
    expect(screen.getByLabelText('Quantidade')).toBeDisabled()
    expect(screen.queryByText('Adicionado ao carrinho.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Abrir carrinho' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
  })

  it('adds a kit and disables unavailable kits', async () => {
    const user = userEvent.setup()
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: kitListing() })
    const first = renderPage()
    await screen.findByRole('heading', { name: 'Kit Churrasco' })

    const add = screen.getByRole('button', { name: 'Adicionar ao carrinho' })
    expect(add).toBeEnabled()
    expect(add.querySelector('svg')).not.toBeNull()
    const quantity = screen.getByLabelText('Quantidade')
    expect(quantity).toHaveValue(1)
    expect(quantity).not.toHaveAttribute('max')
    await user.clear(quantity)
    await user.type(quantity, '3')
    await user.click(add)
    expect(screen.queryByText('Adicionado ao carrinho.')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
        version: 2,
        items: [{ listingId: 20, kind: 'kit', quantity: 3, options: [] }],
      })
    })
    first.unmount()

    localStorage.clear()
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({ sold_out: true }),
    })
    const sold = renderPage()
    await screen.findByRole('heading', { name: 'Kit Churrasco' })
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    sold.unmount()

    localStorage.clear()
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: kitListing({ notice: 'paused' }),
    })
    renderPage()
    await screen.findByRole('heading', { name: 'Kit Churrasco' })
    expect(screen.getByRole('button', { name: 'Adicionar ao carrinho' })).toBeDisabled()
    expect(screen.queryByText('Adicionado ao carrinho.')).not.toBeInTheDocument()
  })

  it('starts disabled when the stored quantity already reached the limit', async () => {
    localStorage.setItem(CART_V2_KEY, JSON.stringify({
      version: 2,
      items: [{ listingId: 10, kind: 'single', variantId: 3, quantity: 2, options: [] }],
    }))
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    const add = screen.getByRole('button', { name: 'Adicionar ao carrinho' })
    expect(add).toBeDisabled()
    expect(screen.getByLabelText('Quantidade')).toBeDisabled()
    expect(add).toHaveAttribute('aria-describedby', 'listing-cart-limit')
    expect(document.getElementById('listing-cart-limit')).toHaveTextContent(
      'Limite de 2 unidade(s) no carrinho atingido.',
    )
  })

})


describe('ListingDetail cart options v2', () => {
  const optionedListing = () => listing({
    variants: listing().variants.map(item => (
      item.id === 3 ? { ...item, purchase_limit: 3 } : item
    )),
    options: [
      {
        id: 1,
        name: 'Tamanho',
        kind: 'single_choice',
        required: true,
        max_length: null,
        choices: [
          { id: 11, label: 'Grande' },
          { id: 12, label: 'Média' },
        ],
      },
      {
        id: 2,
        name: 'Observação',
        kind: 'free_text',
        required: false,
        max_length: 20,
        choices: [],
      },
    ],
  })

  it('validates required options before adding and shows an error without writing the cart', async () => {
    const user = userEvent.setup()
    const detail = optionedListing()
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: detail })
    fetchPublicListingById.mockResolvedValue({ kind: 'ok', listing: detail })
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Escolha uma opção para Tamanho.')
    expect(screen.getByText(/Tamanho \(obrigatória\)/)).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({ version: 2, items: [] })
  })

  it('normalizes option text, persists canonical v2 refs and keeps different answers as separate lines', async () => {
    const user = userEvent.setup()
    const detail = optionedListing()
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: detail })
    fetchPublicListingById.mockResolvedValue({ kind: 'ok', listing: detail })
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    await user.click(screen.getByRole('radio', { name: 'Grande' }))
    fireEvent.change(screen.getByLabelText('Observação'), {
      target: { value: '  Prato   especial  ' },
    })
    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
        version: 2,
        items: [{
          listingId: 10,
          kind: 'single',
          variantId: 3,
          quantity: 1,
          options: [
            { optionId: 1, choiceId: 11 },
            { optionId: 2, text: 'Prato especial' },
          ],
        }],
      })
    })

    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))
    await user.click(screen.getByRole('radio', { name: 'Média' }))
    await user.clear(screen.getByLabelText('Observação'))
    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_V2_KEY)).items).toEqual([
        {
          listingId: 10,
          kind: 'single',
          variantId: 3,
          quantity: 2,
          options: [
            { optionId: 1, choiceId: 11 },
            { optionId: 2, text: 'Prato especial' },
          ],
        },
        {
          listingId: 10,
          kind: 'single',
          variantId: 3,
          quantity: 1,
          options: [{ optionId: 1, choiceId: 12 }],
        },
      ])
    })
  })

  it('rejects free text longer than the option limit', async () => {
    const user = userEvent.setup()
    const detail = listing({
      options: [
        {
          id: 1,
          name: 'Tamanho',
          kind: 'single_choice',
          required: false,
          max_length: null,
          choices: [{ id: 11, label: 'Grande' }],
        },
        {
          id: 2,
          name: 'Observação',
          kind: 'free_text',
          required: false,
          max_length: 5,
          choices: [],
        },
      ],
    })
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: detail })
    fetchPublicListingById.mockResolvedValue({ kind: 'ok', listing: detail })
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    fireEvent.change(screen.getByLabelText('Observação'), {
      target: { value: '123456' },
    })
    await user.click(screen.getByRole('button', { name: 'Adicionar ao carrinho' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Use no máximo 5 caracteres em Observação.')
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({ version: 2, items: [] })
  })
})

describe('ListingDetail shipping quote', () => {
  const optionedDetail = () => listing({
    options: [{
      id: 1,
      name: 'Tamanho',
      kind: 'single_choice',
      required: true,
      max_length: null,
      choices: [
        { id: 11, label: 'Grande' },
        { id: 12, label: 'Média' },
      ],
    }],
  })

  it('calculates shipping for an available single with selected options', async () => {
    const user = userEvent.setup()
    const detail = optionedDetail()
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: detail })
    fetchPublicListingById.mockResolvedValue({ kind: 'ok', listing: detail })
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    expect(screen.getByRole('heading', { name: 'Calcular frete' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))

    expect(screen.getByRole('alert')).toHaveTextContent('Escolha uma opção para Tamanho.')
    expect(estimateShippingQuote).not.toHaveBeenCalled()

    await user.click(screen.getByRole('radio', { name: 'Grande' }))
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await waitFor(() => expect(estimateShippingQuote).toHaveBeenCalledTimes(1))
    expect(estimateShippingQuote.mock.calls[0][0]).toEqual({
      postal_code: '01310100',
      items: [{
        listing_id: 10,
        kind: 'single',
        variant_id: 3,
        quantity: 1,
        options: [{ option_id: 1, choice_id: 11 }],
      }],
    })
    expect(await screen.findByText('Correios — PAC')).toBeInTheDocument()
  })

  it('calculates shipping for an available kit without variant or options', async () => {
    const user = userEvent.setup()
    const detail = kitListing()
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: detail })
    fetchPublicListingById.mockResolvedValue({ kind: 'ok', listing: detail })
    renderPage()
    await screen.findByRole('heading', { name: 'Kit Churrasco' })

    expect(screen.getByRole('heading', { name: 'Calcular frete' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await waitFor(() => expect(estimateShippingQuote).toHaveBeenCalledTimes(1))
    expect(estimateShippingQuote.mock.calls[0][0]).toEqual({
      postal_code: '01310100',
      items: [{ listing_id: 20, kind: 'kit', quantity: 1 }],
    })
  })

  it('does not render shipping quote for blocked or missing-profile listings', async () => {
    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({ notice: 'paused' }),
    })
    const paused = renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })
    expect(screen.queryByRole('heading', { name: 'Calcular frete' })).not.toBeInTheDocument()
    paused.unmount()

    fetchPublicListing.mockResolvedValue({
      kind: 'ok',
      listing: listing({
        available: false,
        unavailable_reason: 'shipping_profile_missing',
        sold_out: false,
        variants: [{
          ...listing().variants[0],
          available: false,
          sold_out: false,
          unavailable_reason: 'shipping_profile_missing',
        }],
      }),
    })
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })
    expect(screen.queryByRole('heading', { name: 'Calcular frete' })).not.toBeInTheDocument()
  })

  it('invalidates the displayed estimate when options or quantity change', async () => {
    const user = userEvent.setup()
    const detail = optionedDetail()
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: detail })
    fetchPublicListingById.mockResolvedValue({ kind: 'ok', listing: detail })
    renderPage()
    await screen.findByRole('heading', { name: 'Faca Heineken' })

    await user.click(screen.getByRole('radio', { name: 'Grande' }))
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    expect(await screen.findByText('Correios — PAC')).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: 'Média' }))
    await waitFor(() => {
      expect(screen.queryByText('Correios — PAC')).not.toBeInTheDocument()
    })

    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    expect(await screen.findByText('Correios — PAC')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Quantidade'), { target: { value: '2' } })
    await waitFor(() => {
      expect(screen.queryByText('Correios — PAC')).not.toBeInTheDocument()
    })
  })
})
