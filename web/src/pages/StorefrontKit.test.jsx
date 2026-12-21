import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App.jsx'

vi.mock('../components/KnifeScene.jsx', async () => {
  const React = await import('react')
  return {
    default: function MockKnifeScene({ onReady }) {
      React.useEffect(() => { onReady() }, [onReady])
      return <div data-testid="scene" />
    },
  }
})

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

const categoriesResponse = {
  count: 2,
  results: [
    { id: 1, name: 'Facas', slug: 'facas', parent_id: null, path: 'Facas', depth: 0 },
    { id: 2, name: 'Kits', slug: 'kits', parent_id: null, path: 'Kits', depth: 0 },
  ],
}

const singleSummary = {
  id: 10,
  kind: 'single',
  slug: 'faca-heineken',
  featured: false,
  sort_order: 2,
  starts_at: null,
  ends_at: null,
  product: {
    id: 1,
    name: 'Faca Heineken',
    description: 'Cabo de madeira',
    category: { id: 1, name: 'Facas', slug: 'facas', path: 'Facas' },
    image: null,
  },
  variant_count: 1,
  sold_out: false,
  available: true,
  unavailable_reason: null,
  price_from: '329.90',
  base_price_from: '329.90',
  discount_percent: null,
}

const kitSummary = {
  id: 20,
  kind: 'kit',
  slug: 'kit-churrasco',
  featured: false,
  sort_order: 1,
  starts_at: null,
  ends_at: null,
  title: 'Kit Churrasco',
  description: 'Faca e tábua',
  category: { id: 2, name: 'Kits', slug: 'kits', path: 'Kits' },
  image: { url: '/api/listings/kit-churrasco/image/?v=7', width: 10, height: 10 },
  product: null,
  price_from: '199.90',
  base_price_from: '280.00',
  discount_percent: '28.61',
  sold_out: false,
  available: true,
  unavailable_reason: null,
  items: [
    {
      product: { id: 1, name: 'Faca' },
      variant: { id: 10, label: '9 polegadas', attributes: {} },
      quantity: 2,
    },
    {
      product: { id: 3, name: 'Tábua' },
      variant: { id: 11, label: 'Grande', attributes: {} },
      quantity: 1,
    },
  ],
}

beforeEach(() => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubGlobal('fetch', vi.fn(async url => {
    if (url === '/api/categories/') return jsonResponse(categoriesResponse)
    if (url.startsWith('/api/listings/?')) {
      return jsonResponse({
        count: 2,
        page: 1,
        pages: 1,
        results: [singleSummary, kitSummary],
      })
    }
    if (url === '/api/listings/kit-churrasco/') {
      return jsonResponse({ listing: { ...kitSummary, notice: null } })
    }
    if (url === '/api/listings/by-id/20/') {
      return jsonResponse({ listing: { ...kitSummary, notice: null } })
    }
    if (url.startsWith('/api/listings/kit-churrasco/image/')) {
      return {
        ok: true,
        status: 200,
        headers: new Headers({ 'content-type': 'image/png' }),
        blob: async () => new Blob(['image']),
        json: async () => null,
      }
    }
    return jsonResponse({
      code: 'authentication_required',
      detail: 'Autenticação necessária.',
    }, 401)
  }))
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

describe('storefront kit navigation', () => {
  it('opens a published kit from the real catalog and adds it to the cart', async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter initialEntries={['/']}>
        <App />
      </MemoryRouter>,
    )

    const kitHeading = await screen.findByRole('link', {
      name: 'Kit Churrasco',
    })
    expect(screen.queryByText('Kit Rascunho')).not.toBeInTheDocument()
    expect(kitHeading).toHaveAttribute('href', '/produto/kit-churrasco')

    const catalog = document.getElementById('catalog')
    const kitHeadingInCatalog = within(catalog).getByRole('link', {
      name: 'Kit Churrasco',
    })
    const kitArticle = kitHeadingInCatalog.closest('article')
    expect(kitArticle).not.toBeNull()
    expect(within(kitArticle).getByText(/2× Faca/)).toBeInTheDocument()
    expect(within(kitArticle).getByText(/1× Tábua/)).toBeInTheDocument()
    expect(within(kitArticle).getByText(/^R\$\s*280,00$/)).toHaveClass(
      'product-base-price',
    )
    expect(within(kitArticle).getByText(/^R\$\s*199,90$/)).toHaveClass(
      'product-price--highlight',
    )
    expect(within(kitArticle).getByText('-28.61%')).toBeInTheDocument()
    expect(within(kitArticle).queryByText('A partir de')).not.toBeInTheDocument()
    expect(
      within(kitArticle).queryByRole('button', { name: /Adicionar ao carrinho/i }),
    ).not.toBeInTheDocument()

    await user.click(kitHeading)

    expect(
      await screen.findByRole('heading', { name: 'Kit Churrasco' }),
    ).toBeInTheDocument()
    expect(screen.getByText('R$ 199,90')).toBeInTheDocument()
    expect(screen.getByText(/2× Faca/)).toBeInTheDocument()
    expect(screen.getByText(/1× Tábua/)).toBeInTheDocument()
    const add = screen.getByRole('button', { name: 'Adicionar ao carrinho' })
    expect(add).toBeEnabled()
    expect(screen.queryByText(/Compra online/)).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /checkout|comprar/i }))
      .not.toBeInTheDocument()
    await user.click(add)
    expect(screen.queryByText('Adicionado ao carrinho.')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(document.getElementById('cart-count')).toHaveTextContent('1')
    })
    const cartButton = screen.getByRole('button', { name: 'Abrir carrinho, 1 item' })
    expect(cartButton).toHaveClass('cart-zoom')
    await user.click(cartButton)

    const dialog = document.getElementById('cart')
    expect(await within(dialog).findByText('Kit Churrasco')).toBeInTheDocument()
    expect(
      within(dialog).getByText(/2 itens · R\$\s*199,90 por unidade/),
    ).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Continuar compra' }))
    expect(
      await screen.findByRole('heading', { name: 'Checkout' }),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        '/api/listings/kit-churrasco/',
        expect.objectContaining({ credentials: 'same-origin' }),
      )
    })
  })
})
