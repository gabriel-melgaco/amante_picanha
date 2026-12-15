import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { CartProvider } from '../lib/CartContext.jsx'
import { featuredProducts } from '../lib/catalog.js'
import Collection from './Collection.jsx'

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

function renderCollection(products) {
  return render(
    <MemoryRouter>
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
