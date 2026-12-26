import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App.jsx'
import { CART_STORAGE_KEY } from './lib/cart.js'

vi.mock('./components/KnifeScene.jsx', async () => {
  const React = await import('react')
  return {
    default: function MockKnifeScene({ onReady }) {
      React.useEffect(() => { onReady() }, [onReady])
      return <div data-testid="scene" />
    },
  }
})

const userResponse = {
  user: { id: 1, email: 'user@example.com', display_name: 'User' },
  capabilities: { can_access_admin: false },
}

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

let authenticated
let fetchMock

beforeEach(() => {
  // The cart regression flow is the legacy demo catalog.
  vi.stubEnv('VITE_USE_MOCKS', 'true')
  localStorage.clear()
  authenticated = false
  fetchMock = vi.fn(async (url, options = {}) => {
    if (url === '/api/categories/') {
      return jsonResponse({
        count: 3,
        results: [
          { id: 1, name: 'Facas', slug: 'facas', parent_id: null, path: 'Facas', depth: 0 },
          { id: 2, name: 'Tábuas', slug: 'tabuas', parent_id: null, path: 'Tábuas', depth: 0 },
          { id: 3, name: 'Diversos', slug: 'diversos', parent_id: null, path: 'Diversos', depth: 0 },
        ],
      })
    }
    if (url === '/api/accounts/me/') {
      return authenticated
        ? jsonResponse(userResponse)
        : jsonResponse({ detail: 'Autenticação necessária.', code: 'authentication_required' }, 401)
    }
    if (url === '/api/accounts/csrf/') return jsonResponse({ csrfToken: 'csrf-token' })
    if (url === '/api/auth/browser/v1/auth/login') {
      authenticated = true
      return jsonResponse({
        status: 200,
        data: { user: { id: 1, email: 'user@example.com', display: 'User' } },
        meta: { is_authenticated: true },
      })
    }
    if (url === '/api/auth/browser/v1/auth/session' && options.method === 'DELETE') {
      authenticated = false
      return jsonResponse({
        status: 401,
        data: { flows: [{ id: 'login' }, { id: 'signup' }] },
        meta: { is_authenticated: false },
      }, 401)
    }
    return jsonResponse({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  Element.prototype.scrollIntoView = vi.fn()
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  delete Element.prototype.scrollIntoView
})

function renderApp(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
}

function footerLink(name) {
  return screen.getAllByRole('link', { name }).find(link => link.closest('.account-footer'))
}

describe('cart regression', () => {
  it('keeps the cart when the public category API is unavailable', async () => {
    const key = 'faca-9-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur'
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify({ [key]: 2 }))
    fetchMock.mockImplementation(async (url) => {
      if (url === '/api/categories/') {
        return jsonResponse({ code: 'unavailable' }, 503)
      }
      if (url === '/api/accounts/me/') {
        return jsonResponse({ code: 'authentication_required' }, 401)
      }
      return jsonResponse({}, 404)
    })

    renderApp('/')

    expect(await screen.findByRole('alert')).toHaveTextContent(/categorias/i)
    expect(await screen.findByRole('button', { name: 'Abrir carrinho, 2 itens' })).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ [key]: 2 })
    expect(screen.queryByRole('link', { name: 'Facas' })).not.toBeInTheDocument()
  })

  it('keeps the cart when landing back from a Google redirect', async () => {
    const key = 'faca-9-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur'
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify({ [key]: 2 }))

    renderApp('/account/google/return/login?error=cancelled')

    expect(await screen.findByRole('button', { name: 'Abrir carrinho, 2 itens' })).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ [key]: 2 })
    expect(await screen.findByRole('alert')).toHaveTextContent(/cancelada/i)
  })

  it('keeps quantities through login, signup, reset, authentication and logout', async () => {
    const user = userEvent.setup()
    renderApp()

    await screen.findByText('Faca desossadeira')
    const addButton = screen.getByRole('button', {
      name: 'Adicionar ao carrinho — Heineken com abridor, 9″ · Com estojo',
    })
    await user.click(addButton)
    await user.click(addButton)

    expect(screen.getByRole('button', { name: 'Abrir carrinho, 2 itens' })).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({
      'faca-9-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur': 2,
    })

    await user.click(screen.getByRole('link', { name: 'Entrar' }))
    expect(screen.getByRole('heading', { name: 'Entrar' })).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Criar conta' }))
    expect(screen.getByRole('heading', { name: 'Criar conta' })).toBeInTheDocument()
    await user.click(footerLink('Entrar'))

    await user.click(screen.getByRole('link', { name: 'Esqueci minha senha' }))
    expect(screen.getByRole('heading', { name: 'Recuperar senha' })).toBeInTheDocument()
    await user.click(footerLink('Entrar'))

    expect(screen.getByRole('button', { name: 'Abrir carrinho, 2 itens' })).toBeInTheDocument()

    await user.type(screen.getByLabelText('E-mail'), 'user@example.com')
    await user.type(screen.getByLabelText('Senha'), 'StrongPass-123')
    await user.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Minha conta' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Abrir carrinho, 2 itens' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Minha conta' }))
    await user.click(screen.getByRole('button', { name: 'Sair' }))

    await screen.findByText('Faca desossadeira')
    expect(screen.getByRole('button', { name: 'Abrir carrinho, 2 itens' })).toBeInTheDocument()
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({
        'faca-9-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur': 2,
      })
    })
  })
})
