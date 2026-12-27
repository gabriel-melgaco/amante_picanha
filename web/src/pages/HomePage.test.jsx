import { render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { CartProvider } from '../lib/CartContext.jsx'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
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

function renderHome(homeContent) {
  const homeProducts = [
    listingProduct({
      id: 9,
      slug: 'faca-destaque',
      name: 'Faca Destaque',
      featured: true,
    }),
  ]
  return render(
    <MemoryRouter>
      <CartProvider products={homeProducts} productsLoaded>
        <HomePage
          products={homeProducts}
          status="success"
          retry={() => {}}
          search={null}
          categories={categories}
          categoriesStatus="success"
          retryCategories={() => {}}
          homeContent={homeContent}
        />
      </CartProvider>
    </MemoryRouter>,
  )
}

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

  it('renders custom home texts from the provided content', () => {
    const content = {
      ...DEFAULT_HOME_CONTENT,
      hero_eyebrow: 'Topo novo',
      hero_title_line1: 'Linha 1',
      hero_title_line2: 'Linha 2',
      cut_title: 'Título do corte',
      scroll_cue: 'Desça',
      featured_title: 'Selecionados',
      collection_note: 'Nota nova',
      custom_order_title: 'Título CTA',
      custom_order_body: 'Texto CTA',
      custom_order_cta_label: 'Botão CTA',
      custom_order_url: 'https://example.com/pedido',
      footer_brand: '© Loja',
      footer_document: 'CNPJ 00',
      footer_about_prefix: 'Sobre',
      footer_about_link_label: 'Site',
      footer_about_url: 'https://example.com',
      footer_about_suffix: '. Fim',
      footer_contact_prefix: 'Fale',
      footer_whatsapp_label: 'Zap',
      footer_whatsapp_url: 'https://wa.example/1',
      footer_contact_email_prefix: 'ou',
      footer_email: 'loja@example.com',
      social_instagram_url: 'https://instagram.example/a',
      social_facebook_url: 'https://facebook.example/a',
      social_whatsapp_url: 'https://wa.example/2',
    }
    const { container } = renderHome(content)

    expect(screen.getByText('Topo novo')).toBeInTheDocument()
    const title = screen.getByRole('heading', { level: 1 })
    expect(title).toHaveTextContent('Linha 1')
    expect(title).toHaveTextContent('Linha 2')
    expect(screen.getByText('Título do corte')).toBeInTheDocument()
    expect(screen.getByText('Desça')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Selecionados' }),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Nota nova').length).toBeGreaterThan(0)

    expect(
      screen.getByRole('heading', { name: 'Título CTA' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Texto CTA')).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Botão CTA' }),
    ).toHaveAttribute('href', 'https://example.com/pedido')

    const socials = screen.getByRole('group', {
      name: 'Redes sociais da Amante da Picanha',
    })
    expect(
      within(socials).getAllByRole('link').map(link => link.getAttribute('href')),
    ).toEqual([
      'https://instagram.example/a',
      'https://facebook.example/a',
      'https://wa.example/2',
    ])

    const footer = container.querySelector('footer')
    expect(footer).toHaveTextContent('© Loja')
    expect(footer).toHaveTextContent('CNPJ 00')
    expect(footer).toHaveTextContent('. Fim')
    expect(
      within(footer).getByRole('link', { name: 'Site' }),
    ).toHaveAttribute('href', 'https://example.com')
    expect(
      within(footer).getByRole('link', { name: 'Zap' }),
    ).toHaveAttribute('href', 'https://wa.example/1')
    expect(
      within(footer).getByRole('link', { name: 'loja@example.com' }),
    ).toHaveAttribute('href', 'mailto:loja@example.com')
  })

  it('keeps the current texts as defaults when no content is provided', () => {
    renderHome(undefined)

    expect(
      screen.getByText('Amante da Picanha', { selector: '.eyebrow' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
      'Acessórios personalizados',
    )
    expect(screen.getByText('O fio da lâmina.')).toBeInTheDocument()
    expect(screen.getByText('Role para explorar')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Destaques' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Encomendar faca personalizada' }),
    ).toBeInTheDocument()
    expect(screen.getByText('© Amante da Picanha')).toBeInTheDocument()
  })
})
