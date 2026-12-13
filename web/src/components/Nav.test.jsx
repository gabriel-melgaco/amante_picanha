import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Nav from './Nav.jsx'

let authState

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => authState,
}))

vi.mock('../lib/CartContext.jsx', () => ({
  useCart: () => ({ units: 2 }),
}))

function renderNav(overrides = {}) {
  return render(
    <MemoryRouter>
      <Nav onSearch={() => {}} search={null} {...overrides} />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  authState = { status: 'anonymous' }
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

  it('keeps the cart count, search and category links', () => {
    renderNav()

    expect(screen.getByRole('searchbox', { name: 'Buscar produtos' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Abrir carrinho, 2 itens/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/')
    expect(screen.getByRole('link', { name: 'Facas' })).toHaveAttribute('href', '/#facas')
    expect(screen.getByRole('link', { name: 'Tábuas' })).toHaveAttribute('href', '/#tabuas')
    expect(screen.getByRole('link', { name: 'Diversos' })).toHaveAttribute('href', '/#diversos')
  })
})
