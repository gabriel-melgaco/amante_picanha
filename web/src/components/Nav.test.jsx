import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Nav from './Nav.jsx'

let authState
let cartUnits

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => authState,
}))

vi.mock('../lib/CartContext.jsx', () => ({
  useCart: () => ({ units: cartUnits }),
}))

const categories = [
  { id: 1, slug: 'facas', name: 'Facas', path: 'Facas', parent_id: null },
  { id: 2, slug: 'tabuas', name: 'Tábuas', path: 'Tábuas', parent_id: null },
  { id: 3, slug: 'diversos', name: 'Diversos', path: 'Diversos', parent_id: null },
  { id: 4, slug: 'caca', name: 'Caça', path: 'Facas / Caça', parent_id: 1 },
]

function navTree(overrides = {}) {
  return (
    <MemoryRouter>
      <Nav
        onSearch={() => {}}
        search={null}
        categories={categories}
        categoriesStatus="success"
        {...overrides}
      />
    </MemoryRouter>
  )
}

function renderNav(overrides = {}) {
  return render(navTree(overrides))
}

beforeEach(() => {
  authState = { status: 'anonymous' }
  cartUnits = 2
})

describe('Nav', () => {
  it('renders Entrar for anonymous auth', () => {
    renderNav()

    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
  })

  it('opens the account panel for authenticated auth', async () => {
    authState = { status: 'authenticated' }
    const onOpenAccount = vi.fn()
    renderNav({ onOpenAccount })

    const button = screen.getByRole('button', { name: 'Minha conta' })
    expect(button).toHaveAttribute('aria-haspopup', 'dialog')
    expect(button).toHaveAttribute('aria-controls', 'account-panel')
    expect(button.querySelector('svg')).not.toBeNull()

    await userEvent.setup().click(button)
    expect(onOpenAccount).toHaveBeenCalledTimes(1)
  })

  it('keeps the cart count and search, and renders root categories from the API', () => {
    renderNav()

    expect(screen.getByRole('searchbox', { name: 'Buscar produtos' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Abrir carrinho, 2 itens/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/')
    expect(screen.getByRole('link', { name: 'Facas' })).toHaveAttribute('href', '/#facas')
    expect(screen.getByRole('link', { name: 'Tábuas' })).toHaveAttribute('href', '/#tabuas')
    expect(screen.getByRole('link', { name: 'Diversos' })).toHaveAttribute('href', '/#diversos')
    expect(screen.queryByRole('link', { name: 'Caça' })).not.toBeInTheDocument()
  })

  it('does not resurrect hardcoded categories when the API is unavailable', () => {
    renderNav({ categories: [], categoriesStatus: 'error' })

    expect(screen.getByRole('link', { name: 'Home' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Facas' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Tábuas' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Diversos' })).not.toBeInTheDocument()
  })

  it('zooms the cart button when added units increase its count', () => {
    const { rerender } = renderNav()
    const button = screen.getByRole('button', { name: 'Abrir carrinho, 2 itens' })
    expect(button).not.toHaveClass('cart-zoom')

    cartUnits = 5
    rerender(navTree())

    expect(screen.getByRole('button', { name: 'Abrir carrinho, 5 itens' }))
      .toHaveClass('cart-zoom')
  })
})
