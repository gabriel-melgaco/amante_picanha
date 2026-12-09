import { render, screen } from '@testing-library/react'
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

  it('renders Minha conta for authenticated auth', () => {
    authState = { status: 'authenticated' }
    renderNav()

    expect(screen.getByRole('link', { name: 'Minha conta' })).toHaveAttribute('href', '/account')
  })

  it('keeps the cart count, search and category links', () => {
    renderNav()

    expect(screen.getByRole('searchbox', { name: 'Buscar produtos' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Abrir carrinho, 2 itens/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Facas' })).toHaveAttribute('href', '/#facas')
    expect(screen.getByRole('link', { name: 'Tábuas' })).toHaveAttribute('href', '/#tabuas')
    expect(screen.getByRole('link', { name: 'Diversos' })).toHaveAttribute('href', '/#diversos')
  })
})
