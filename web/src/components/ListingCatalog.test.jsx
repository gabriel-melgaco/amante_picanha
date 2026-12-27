import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { CartProvider } from '../lib/CartContext.jsx'
import { featuredProducts } from '../lib/catalog.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import Collection from './Collection.jsx'

const styles = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf8')
const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8')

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
  const location = useLocation()
  return (
    <>
      <span data-testid="current-path">{location.pathname}</span>
      <span data-testid="current-state">{JSON.stringify(location.state)}</span>
    </>
  )
}

function renderCollection(products, searchHit = null, content = undefined) {
  return render(
    <MemoryRouter>
      <CurrentPath />
      <CartProvider products={products} productsLoaded>
        <Collection
          slug="facas"
          title="Facas"
          products={products}
          searchHit={searchHit}
          content={content}
        />
      </CartProvider>
    </MemoryRouter>,
  )
}

function kitProduct(overrides = {}) {
  return {
    id: 'kit-churrasco',
    slug: 'kit-churrasco',
    name: 'Kit Churrasco',
    detail: '2 itens',
    price: '199.90',
    image: '/api/listings/kit-churrasco/image/?v=7',
    category: 'kits',
    listing: true,
    kind: 'kit',
    featured: false,
    sortOrder: 1,
    soldOut: true,
    variantCount: 2,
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

describe('listing catalog', () => {
  it('renders kit card with own components and no cart button', () => {
    renderCollection([kitProduct()])

    const card = screen.getByRole('article')
    expect(card).toHaveClass('card--listing')
    expect(card).toHaveClass('card--kit')
    expect(screen.getByText('2 itens')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Kit Churrasco' })).toHaveAttribute(
      'href', '/produto/kit-churrasco',
    )
    expect(screen.getByText(/2× Faca/)).toBeInTheDocument()
    expect(screen.getByText(/1× Tábua/)).toBeInTheDocument()
    expect(screen.getByText('Esgotado')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ver opções' })).toHaveAttribute(
      'href', '/produto/kit-churrasco',
    )
    expect(
      screen.queryByRole('button', { name: /carrinho/i }),
    ).not.toBeInTheDocument()
  })

  it('shows unavailable for delivery without calling it sold out', () => {
    renderCollection([
      listingProduct({
        soldOut: false,
        unavailableReason: 'shipping_profile_missing',
      }),
    ])

    expect(screen.getByText('Indisponível para entrega')).toBeInTheDocument()
    expect(screen.queryByText('Esgotado')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ver opções' })).toHaveAttribute(
      'href', '/produto/faca-heineken',
    )
  })

  it('shows A partir de, crossed base price and highlighted price for multiple variants', () => {
    renderCollection([listingProduct()])

    expect(screen.getByText('A partir de')).toBeInTheDocument()
    const oldPrice = screen.getByText(/^R\$\s*329,90$/)
    expect(oldPrice).toHaveClass('product-base-price')
    const newPrice = screen.getByText(/^R\$\s*299,90$/)
    expect(newPrice).toHaveClass('product-price--highlight')
    expect(screen.getByText('-9.09%')).toBeInTheDocument()
    expect(styles).toMatch(
      /\.product-base-price\{[^}]*text-decoration:line-through/,
    )
    expect(styles).toMatch(
      /\.card--listing \.product-action strong\.product-price--highlight\{[^}]*color:#0e5f8e/,
    )
  })

  it('does not show A partir de for a single variant and keeps the plain price', () => {
    renderCollection([
      listingProduct({
        variantCount: 1,
        price: '100.00',
        basePrice: null,
        discountPercent: null,
      }),
    ])

    expect(screen.queryByText('A partir de')).not.toBeInTheDocument()
    expect(screen.queryByText(/R\$\s*329,90/)).not.toBeInTheDocument()
    expect(screen.getByText(/^R\$\s*100,00$/)).toBeInTheDocument()
  })

  it('shows kit item sum crossed and kit price highlighted with discount', () => {
    renderCollection([
      kitProduct({
        soldOut: false,
        price: '199.90',
        basePrice: '280.00',
        discountPercent: '28.61',
      }),
    ])

    expect(screen.queryByText('A partir de')).not.toBeInTheDocument()
    expect(screen.getByText(/^R\$\s*280,00$/)).toHaveClass('product-base-price')
    expect(screen.getByText(/^R\$\s*199,90$/)).toHaveClass(
      'product-price--highlight',
    )
    expect(screen.getByText('-28.61%')).toBeInTheDocument()
  })

  it('uses a custom collection note when content is provided', () => {
    renderCollection([listingProduct()], null, {
      ...DEFAULT_HOME_CONTENT,
      collection_note: 'Nota personalizada.',
    })

    expect(screen.getByText('Nota personalizada.')).toBeInTheDocument()
  })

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
      /@media\(prefers-reduced-motion:no-preference\)\{\s*\.card\.card--listing:is\(\[data-position="center"\],:not\(\[data-position\]\)\):hover\{[^}]*perspective\(/,
    )
    expect(styles).toMatch(
      /#destaques\{[^}]*width:min\(1380px,calc\(100% - 12vw\)\)[^}]*margin-inline:auto/,
    )
  })

  it('does not lift lateral carousel cards on hover', () => {
    expect(styles).not.toMatch(/\.card\.card--listing:hover\{/)
    expect(styles).not.toMatch(/\.card--listing:hover \.card-media img\{/)
    expect(styles).toMatch(
      /\.card--listing:is\(\[data-position="center"\],:not\(\[data-position\]\)\):hover \.card-media img\{/,
    )
  })

  it('keeps the initial hero title compact in two lines', () => {
    expect(styles).toMatch(
      /\.chap h1\{[^}]*font-size:clamp\(1\.5rem,5\.5vw,3\.4rem\)/,
    )
    expect(styles).toMatch(
      /\.chap\.B\{[^}]*max-width:min\(48rem,76vw\)/,
    )
    expect(styles).toMatch(
      /@media\(max-width:700px\)\{[\s\S]*\.chap,\.chap\.B\{[^}]*max-width:none/,
    )
  })

  it('uses rustic slab headings and geometric body typography across the site', () => {
    expect(styles).toMatch(/--font-display:'Roboto Slab',Georgia,serif/)
    expect(styles).toMatch(/--font-body:'DM Sans',system-ui,sans-serif/)
    expect(styles).toMatch(/body\{[^}]*font-family:var\(--font-body\)/)
    expect(styles).toMatch(
      /\.chap h1,\.chap h2,#catalog h2\{[^}]*font-family:var\(--font-display\)/,
    )
    expect(styles).not.toMatch(/Cormorant Garamond|Inter,system-ui/)
    expect(html).toContain('family=DM+Sans:wght@400;500;700')
    expect(html).toContain('family=Roboto+Slab:wght@700')
  })

  it('keeps 3D listing photos clipped inside the white card frame', () => {
    expect(styles).toMatch(/\.card\.card--listing\{[^}]*overflow:hidden/)
    expect(styles).toMatch(
      /\.card--listing \.card-media\{[^}]*margin:[^}]*overflow:hidden[^}]*border-radius:/,
    )
    expect(styles).toMatch(
      /\.card--listing \.card-media img\{[^}]*border-radius:inherit[^}]*transform:perspective\(/,
    )
  })

  it('uses CSS elevation instead of SVG filter on 3D listing images', () => {
    renderCollection([listingProduct({ image: '/media/faca.jpg' })])

    expect(styles).toMatch(
      /\.card--listing \.card-media\{[^}]*box-shadow:/,
    )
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

  it('passes the collection and listing when opening the detail page', async () => {
    const user = userEvent.setup()
    renderCollection([listingProduct()])

    await user.click(screen.getByRole('link', { name: 'Ver opções' }))

    expect(screen.getByTestId('current-path')).toHaveTextContent(
      '/produto/faca-heineken',
    )
    expect(JSON.parse(screen.getByTestId('current-state').textContent)).toEqual({
      catalogHit: { slug: 'facas', productSlug: 'faca-heineken' },
    })
  })

  it('selects and scrolls to the exact listing card when returning from detail', async () => {
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    try {
      renderCollection(
        [
          listingProduct({ id: 1, slug: 'faca-a', name: 'Faca A' }),
          listingProduct({ id: 2, slug: 'faca-b', name: 'Faca B' }),
          listingProduct({ id: 3, slug: 'faca-c', name: 'Faca C' }),
        ],
        { slug: 'facas', productSlug: 'faca-b' },
      )

      await waitFor(() => {
        expect(screen.getByRole('status')).toHaveTextContent('2 de 3')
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

  it('rotates the carousel to a farther visible card when it is clicked', async () => {
    const user = userEvent.setup()
    renderCollection(Array.from({ length: 5 }, (_, index) => listingProduct({
      id: index + 1,
      slug: `faca-${index + 1}`,
      name: `Faca ${index + 1}`,
    })))
    const cards = screen.getAllByRole('article')

    expect(cards.map(card => card.dataset.position)).toEqual([
      'center', 'right', 'right-far', 'left-far', 'left',
    ])
    await user.click(within(cards[2]).getByRole('link', { name: 'Ver opções' }))

    expect(cards[2]).toHaveAttribute('data-position', 'center')
    expect(screen.getByRole('status')).toHaveTextContent('3 de 5')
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
