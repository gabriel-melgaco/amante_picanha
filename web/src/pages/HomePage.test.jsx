import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { CartProvider } from '../lib/CartContext.jsx'
import HomePage from './HomePage.jsx'

vi.mock('../components/KnifeScene.jsx', async () => {
  const React = await import('react')
  return {
    default: function MockKnifeScene({ onReady }) {
      React.useEffect(() => { onReady() }, [onReady])
      return null
    },
  }
})

function listingProduct(overrides = {}) {
  return {
    id: 1,
    slug: 'faca-a',
    name: 'Faca A',
    detail: '1 opção',
    price: '100.00',
    image: null,
    category: 'facas',
    listing: true,
    featured: false,
    sortOrder: 1,
    soldOut: false,
    variantCount: 1,
    discountPercent: null,
    basePrice: null,
    ...overrides,
  }
}

const products = [
  listingProduct(),
  listingProduct({
    id: 2,
    slug: 'faca-b',
    name: 'Faca B',
    price: '200.00',
    sortOrder: 2,
  }),
]

const categories = [
  { id: 1, name: 'Facas', slug: 'facas', parent_id: null, path: 'Facas' },
]

describe('HomePage', () => {
  it('returns to the exact listing card indicated by the detail back state', async () => {
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    try {
      render(
        <MemoryRouter
          initialEntries={[{
            pathname: '/',
            hash: '#facas',
            state: {
              catalogHit: { slug: 'facas', productSlug: 'faca-b' },
            },
          }]}
        >
          <CartProvider products={products} productsLoaded>
            <HomePage
              products={products}
              status="success"
              retry={() => {}}
              search={null}
              categories={categories}
              categoriesStatus="success"
              retryCategories={() => {}}
            />
          </CartProvider>
        </MemoryRouter>,
      )

      await waitFor(() => {
        expect(screen.getByText('2 de 2')).toBeInTheDocument()
      })
      expect(screen.getAllByRole('article')[1]).toHaveAttribute(
        'data-position',
        'center',
      )
      expect(scrollIntoView).toHaveBeenCalled()
    } finally {
      delete Element.prototype.scrollIntoView
    }
  })
})
