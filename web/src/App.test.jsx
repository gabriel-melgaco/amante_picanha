import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App.jsx'

vi.mock('./components/KnifeScene.jsx', async () => {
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

function renderApp(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
}

let scrollIntoView

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
    detail: 'Autenticação necessária.',
    code: 'authentication_required',
  }, 401)))
  scrollIntoView = vi.fn()
  Element.prototype.scrollIntoView = scrollIntoView
})

afterEach(() => {
  vi.unstubAllGlobals()
  delete Element.prototype.scrollIntoView
})

describe('App routes', () => {
  it('renders the home catalog, nav, search and cart', async () => {
    renderApp('/')

    expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
    expect(screen.getByRole('searchbox', { name: 'Buscar produtos' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Abrir carrinho/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Facas' })).toHaveAttribute('href', '/#facas')
    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
  })

  it('renders /account/login directly without the 3D loader blocking it', () => {
    renderApp('/account/login')

    expect(screen.getByRole('heading', { name: 'Entrar' })).toBeInTheDocument()
    expect(screen.queryByTestId('scene')).not.toBeInTheDocument()
    expect(document.getElementById('loader')).not.toBeInTheDocument()
  })

  it('navigates from login back to the home category hash', async () => {
    const user = userEvent.setup()
    renderApp('/account/login')

    await user.click(screen.getByRole('link', { name: 'Facas' }))

    expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
    await waitFor(() => {
      expect(scrollIntoView).toHaveBeenCalled()
      expect(scrollIntoView.mock.instances.at(-1).id).toBe('facas')
    })
  })

  it('keeps search working after returning from an account route', async () => {
    const user = userEvent.setup()
    renderApp('/account/login')

    await user.type(screen.getByRole('searchbox', { name: 'Buscar produtos' }), 'pizza{Enter}')

    expect(await screen.findByText('Não encontramos “pizza”')).toBeInTheDocument()
    expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
  })

  it('redirects an anonymous /management visit to the existing login', async () => {
    renderApp('/management')

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument()
  })

  it('renders the customer data route directly with a login offer when anonymous', async () => {
    renderApp('/account/customer')

    expect(await screen.findByRole('heading', { name: 'Dados para compra' })).toBeInTheDocument()
    const main = screen.getByRole('main')
    expect(await within(main).findByRole('link', { name: 'Entrar' }))
      .toHaveAttribute('href', '/account/login')
  })

  it('renders the addresses route directly with a login offer when anonymous', async () => {
    renderApp('/account/addresses')

    expect(await screen.findByRole('heading', { name: 'Meus endereços' })).toBeInTheDocument()
    const main = screen.getByRole('main')
    expect(await within(main).findByRole('link', { name: 'Entrar' }))
      .toHaveAttribute('href', '/account/login')
  })

  it('renders /management only after the access endpoint allows it', async () => {
    fetch.mockImplementation(async (url) => {
      if (url === '/api/accounts/me/') {
        return jsonResponse({
          user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
          capabilities: { can_access_admin: true },
        })
      }
      if (url === '/api/accounts/admin/access/') {
        return jsonResponse({ allowed: true })
      }
      return jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401)
    })

    renderApp('/management')

    expect(await screen.findByText('admin@example.com')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Administração' }),
    ).toBeInTheDocument()
  })

  it('opens Minha conta from the header without leaving the catalog', async () => {
    const user = userEvent.setup()
    fetch.mockImplementation(async (url) => {
      if (url === '/api/accounts/me/') {
        return jsonResponse({
          user: { id: 1, email: 'ana@example.com', display_name: 'Ana' },
          capabilities: {},
        })
      }
      return jsonResponse({
        detail: 'Autenticação necessária.', code: 'authentication_required',
      }, 401)
    })
    renderApp('/')

    expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Minha conta' }))

    expect(screen.getByRole('dialog', { name: 'Minha conta' })).toBeInTheDocument()
    expect(screen.getByText('Faca desossadeira')).toBeInTheDocument()
  })
})
