import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { CartProvider } from '../lib/CartContext.jsx'
import { featuredProducts } from '../lib/catalog.js'
import Collection from './Collection.jsx'

const styles = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf8')

function listingProduct(overrides = {}) {
  return {
    id: 1,
    slug: 'faca-heineken',
    name: 'Faca Heineken',
    detail: '2 opções',
    price: '299.90',
    image: null,
    category: 'facas',
    listing: true,
    featured: true,
    sortOrder: 2,
    soldOut: false,
    variantCount: 2,
    discountPercent: '9.09',
    basePrice: '329.90',
    ...overrides,
  }
}

function CurrentPath() {
  return <span data-testid="current-path">{useLocation().pathname}</span>
}

function renderCollection(products) {
  return render(
    <MemoryRouter>
      <CurrentPath />
      <CartProvider products={products} productsLoaded>
        <Collection
          slug="facas"
          title="Facas"
          products={products}
          searchHit={null}
        />
      </CartProvider>
    </MemoryRouter>,
  )
}

describe('listing catalog', () => {
  it('renders one card per listing with two variants and no mock purchase', () => {
    renderCollection([listingProduct()])

    expect(screen.getAllByRole('article')).toHaveLength(1)
    expect(screen.getByText('2 opções')).toBeInTheDocument()
    expect(screen.getByText('-9.09%')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /carrinho/i }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ver opções' })).toHaveAttribute(
      'href', '/produto/faca-heineken',
    )
    expect(
      screen.getByText('Preços e disponibilidade sujeitos a confirmação.'),
    ).toBeInTheDocument()
  })

  it('styles listing cards white with 3D depth and keeps line items distinct', () => {
    const { container } = renderCollection([listingProduct()])
    const card = container.querySelector('article.card')

    expect(card).toHaveClass('card--listing')
    expect(card).not.toHaveClass('card--mock')
    expect(screen.getByText('Sem foto')).toBeInTheDocument()

    expect(styles).toMatch(
      /\.card\.card--listing\{[^}]*linear-gradient\(150deg,#fff/,
    )
    expect(styles).toMatch(
      /\.card\.card--listing\{[^}]*box-shadow:[^}]*rgba/,
    )
    expect(styles).toMatch(
      /@media\(prefers-reduced-motion:no-preference\)\{\s*\.card\.card--listing:not\(\[data-position="left"\]\):not\(\[data-position="right"\]\):hover\{[^}]*perspective\(/,
    )
    expect(styles).toMatch(
      /#destaques\{[^}]*width:min\(1380px,calc\(100% - 12vw\)\)[^}]*margin-inline:auto/,
    )
  })

  it('does not lift lateral carousel cards on hover', () => {
    expect(styles).not.toMatch(/\.card\.card--listing:hover\{/)
    expect(styles).not.toMatch(/\.card--listing:hover \.card-media img\{/)
    expect(styles).toMatch(
      /\.card--listing:not\(\[data-position="left"\]\):not\(\[data-position="right"\]\):hover \.card-media img\{/,
    )
  })

  it('uses CSS elevation instead of SVG filter on 3D listing images', () => {
    renderCollection([listingProduct({ image: '/media/faca.jpg' })])

    expect(styles).toMatch(
      /\.card--listing \.card-media img\{[^}]*filter:none[^}]*box-shadow:/,
    )
    expect(styles).not.toMatch(
      /\.card--listing \.card-media img\{[^}]*url\(#recorte-catalogo\)/,
    )
    expect(styles).not.toMatch(
      /\.card--listing:hover \.card-media img\{[^}]*url\(#recorte-catalogo\)/,
    )
  })

  it('shows a shimmer until the listing image loads', () => {
    const { container } = renderCollection([
      listingProduct({ image: '/media/faca-times.png' }),
    ])
    const media = container.querySelector('.card-media')
    const img = media.querySelector('img')

    expect(media.querySelector('.card-media__loading')).toBeInTheDocument()
    expect(screen.queryByText('Sem foto')).not.toBeInTheDocument()

    fireEvent.load(img)

    expect(media.querySelector('.card-media__loading')).not.toBeInTheDocument()
    expect(img).toHaveAttribute('src', '/media/faca-times.png')
    expect(styles).toMatch(/\.card-media__loading\{[^}]*background:linear-gradient\(100deg/)
    expect(styles).toMatch(
      /@media \(prefers-reduced-motion:no-preference\)\{\s*\.card-media__loading\{animation:product-thumb-shimmer/,
    )
  })

  it('falls back to Sem foto when the listing image fails', () => {
    const { container } = renderCollection([
      listingProduct({ image: '/media/broken.png' }),
    ])
    const img = container.querySelector('.card-media img')

    fireEvent.error(img)

    const media = container.querySelector('.card-media')
    expect(media).toHaveTextContent('Sem foto')
    expect(media.querySelector('img')).toBeNull()
    expect(media.querySelector('.card-media__loading')).toBeNull()
  })

  it('keeps the legacy catalog card without listing 3D styling', () => {
    renderCollection([
      listingProduct({
        listing: false,
        image: null,
        detail: 'Unidade',
        discountPercent: null,
        basePrice: null,
        variantCount: 1,
      }),
    ])

    expect(screen.getByRole('article')).not.toHaveClass('card--listing')
  })

  it('marks a sold out listing without a purchase path', () => {
    renderCollection([listingProduct({ soldOut: true })])

    expect(screen.getByText('Esgotado')).toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: 'Ver opções' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /carrinho/i }),
    ).not.toBeInTheDocument()
  })

  it('rotates the carousel to a side card when it is clicked', async () => {
    const user = userEvent.setup()
    renderCollection([
      listingProduct({ id: 1, slug: 'faca-a', name: 'Faca A' }),
      listingProduct({ id: 2, slug: 'faca-b', name: 'Faca B' }),
      listingProduct({ id: 3, slug: 'faca-c', name: 'Faca C' }),
    ])
    const cards = screen.getAllByRole('article')

    expect(cards[1]).toHaveAttribute('data-position', 'right')
    expect(screen.getByRole('status')).toHaveTextContent('1 de 3')

    await user.click(within(cards[1]).getByRole('link', { name: 'Ver opções' }))

    expect(cards[1]).toHaveAttribute('data-position', 'center')
    expect(screen.getByRole('status')).toHaveTextContent('2 de 3')
    expect(screen.getByTestId('current-path')).toHaveTextContent('/')
  })

  it('orders only the featured section by editorial sort order', () => {
    const products = [
      listingProduct({ slug: 'b', name: 'B', sortOrder: 2 }),
      listingProduct({ slug: 'a', name: 'A', sortOrder: 1 }),
      listingProduct({ slug: 'c', name: 'C', featured: false, sortOrder: 0 }),
    ]
    expect(featuredProducts(products).map(product => product.slug)).toEqual([
      'a',
      'b',
    ])
  })
})
