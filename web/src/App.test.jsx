import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App.jsx'
import { DEFAULT_HOME_CONTENT } from './lib/homeContent.js'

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

const categoriesResponse = {
  count: 3,
  results: [
    { id: 1, name: 'Facas', slug: 'facas', parent_id: null, path: 'Facas', depth: 0 },
    { id: 2, name: 'Tábuas', slug: 'tabuas', parent_id: null, path: 'Tábuas', depth: 0 },
    { id: 3, name: 'Diversos', slug: 'diversos', parent_id: null, path: 'Diversos', depth: 0 },
  ],
}

beforeEach(() => {
  // These cases exercise the demo catalog and its legacy cart flow.
  vi.stubEnv('VITE_USE_MOCKS', 'true')
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    if (url === '/api/categories/') return jsonResponse(categoriesResponse)
    return jsonResponse({
      detail: 'Autenticação necessária.',
      code: 'authentication_required',
    }, 401)
  }))
  scrollIntoView = vi.fn()
  Element.prototype.scrollIntoView = scrollIntoView
})

afterEach(() => {
  vi.unstubAllEnvs()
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

  it('renders edited home content returned by the public content API', async () => {
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
      if (url === '/api/content/home/') {
        return jsonResponse({
          content: {
            ...DEFAULT_HOME_CONTENT,
            hero_eyebrow: 'Topo editado',
            footer_brand: '© Loja Editada',
          },
        })
      }
      return jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401)
    })

    renderApp('/')
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        '/api/content/home/',
        expect.anything(),
      )
    })
    expect(await screen.findByText('Topo editado')).toBeInTheDocument()
    expect(await screen.findByText('© Loja Editada')).toBeInTheDocument()
  })

  it('keeps default home texts when the public content API fails', async () => {
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
      if (url === '/api/content/home/') {
        return jsonResponse({ code: 'server_error' }, 500)
      }
      return jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401)
    })

    renderApp('/')

    expect(
      await screen.findByText('Amante da Picanha', { selector: '.eyebrow' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
      'Acessórios personalizados',
    )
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

    await user.click(await screen.findByRole('link', { name: 'Facas' }))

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

  it('redirects an anonymous /management/shipping visit to the existing login', async () => {
    renderApp('/management/shipping')

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument()
  })

  it('redirects an anonymous /management/orders visit to the existing login', async () => {
    renderApp('/management/orders')

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument()
  })

  it('redirects /management/home to the home page', async () => {
    renderApp('/management/home')

    expect(
      await screen.findByRole('heading', { level: 1 }),
    ).toHaveTextContent('Acessórios personalizados')
    expect(
      screen.queryByRole('heading', { name: 'Administração' }),
    ).not.toBeInTheDocument()
  })

  it('loads managed content and shows the edit hint for administrators on the home page', async () => {
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
      if (url === '/api/accounts/me/') {
        return jsonResponse({
          user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
          capabilities: { can_access_admin: true },
        })
      }
      if (url === '/api/content/home/') {
        return jsonResponse({ content: DEFAULT_HOME_CONTENT })
      }
      if (url === '/api/management/content/home/') {
        return jsonResponse({
          content: {
            ...DEFAULT_HOME_CONTENT,
            hero_eyebrow: 'Topo admin',
            version: 2,
            updated_at: null,
          },
        })
      }
      return jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401)
    })

    renderApp('/')

    expect(await screen.findByText('Topo admin')).toBeInTheDocument()
    expect(
      await screen.findByText('Duplo clique em um texto para editar.'),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        '/api/management/content/home/',
        expect.anything(),
      )
    })
  })

  it('refreshes auth and falls back to public home when admin content returns 401', async () => {
    let meCalls = 0
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
      if (url === '/api/accounts/me/') {
        meCalls += 1
        if (meCalls === 1) {
          return jsonResponse({
            user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
            capabilities: { can_access_admin: true },
          })
        }
        return jsonResponse({
          detail: 'Autenticação necessária.',
          code: 'authentication_required',
        }, 401)
      }
      if (url === '/api/management/content/home/') {
        return jsonResponse({
          detail: 'Autenticação necessária.',
          code: 'authentication_required',
        }, 401)
      }
      if (url === '/api/content/home/') {
        return jsonResponse({
          content: { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo público' },
        })
      }
      return jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401)
    })

    renderApp('/')

    expect(await screen.findByText('Topo público')).toBeInTheDocument()
    await waitFor(() => expect(meCalls).toBeGreaterThanOrEqual(2))
    await waitFor(() => {
      expect(document.querySelector('.home-edit-bar')).toBeNull()
    })
  })

  it('refreshes auth and falls back to public home when admin content is denied', async () => {
    let meCalls = 0
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
      if (url === '/api/accounts/me/') {
        meCalls += 1
        return jsonResponse({
          user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
          capabilities: meCalls === 1 ? { can_access_admin: true } : {},
        })
      }
      if (url === '/api/management/content/home/') {
        return jsonResponse({
          detail: 'Acesso administrativo negado.',
          code: 'admin_access_denied',
        }, 403)
      }
      if (url === '/api/content/home/') {
        return jsonResponse({
          content: { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo público' },
        })
      }
      return jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401)
    })

    renderApp('/')

    expect(await screen.findByText('Topo público')).toBeInTheDocument()
    await waitFor(() => expect(meCalls).toBeGreaterThanOrEqual(2))
    await waitFor(() => {
      expect(document.querySelector('.home-edit-bar')).toBeNull()
    })
  })

  it('closes the open editor when admin capability is revoked', async () => {
    let meCalls = 0
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
      if (url === '/api/accounts/me/') {
        meCalls += 1
        return jsonResponse({
          user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
          capabilities: meCalls === 1 ? { can_access_admin: true } : {},
        })
      }
      if (url === '/api/content/home/') {
        return jsonResponse({
          content: { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo público' },
        })
      }
      if (url === '/api/management/content/home/') {
        return jsonResponse({
          content: {
            ...DEFAULT_HOME_CONTENT,
            hero_eyebrow: 'Topo admin',
            version: 2,
            updated_at: null,
          },
        })
      }
      return jsonResponse({
        detail: 'Autenticação necessária.',
        code: 'authentication_required',
      }, 401)
    })
    const user = userEvent.setup()
    renderApp('/')

    expect(await screen.findByText('Topo admin')).toBeInTheDocument()
    await user.dblClick(screen.getByText('Topo admin'))
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()

    document.dispatchEvent(new Event('visibilitychange'))

    await waitFor(() => expect(meCalls).toBeGreaterThanOrEqual(2))
    expect(await screen.findByText('Topo público')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    })
    expect(document.querySelector('.home-edit-bar')).toBeNull()
  })

  it('renders the protected /account/orders login prompt without order data', async () => {
    renderApp('/account/orders')

    expect(await screen.findByRole('heading', { name: 'Meus pedidos' })).toBeInTheDocument()
    expect(
      within(screen.getByRole('main')).getByRole('link', { name: 'Entrar' }),
    ).toHaveAttribute('href', '/account/login')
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
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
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
    expect(
      screen.getByRole('navigation', { name: 'Seções administrativas' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('searchbox', { name: 'Buscar produtos' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('navigation', { name: 'Atalhos administrativos' }),
    ).not.toBeInTheDocument()
  })

  it('opens Minha conta from the header without leaving the catalog', async () => {
    const user = userEvent.setup()
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') return jsonResponse(categoriesResponse)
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

  it('shows category unavailability with retry instead of hardcoded links', async () => {
    let categoryAttempt = 0
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') {
        categoryAttempt += 1
        if (categoryAttempt === 1) throw new Error('offline')
        return jsonResponse(categoriesResponse)
      }
      return jsonResponse({ code: 'authentication_required' }, 401)
    })
    renderApp('/')

    expect(await screen.findByRole('alert')).toHaveTextContent(/categorias/i)
    expect(screen.queryByRole('link', { name: 'Facas' })).not.toBeInTheDocument()

    await userEvent.setup().click(
      screen.getByRole('button', { name: 'Tentar de novo' }),
    )

    expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Facas' })).toHaveAttribute('href', '/#facas')
  })

  it('drops products of categories absent from the public projection', async () => {
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') {
        return jsonResponse({
          count: 2,
          results: [
            { id: 1, name: 'Facas', slug: 'facas', parent_id: null, path: 'Facas', depth: 0 },
            { id: 3, name: 'Diversos', slug: 'diversos', parent_id: null, path: 'Diversos', depth: 0 },
          ],
        })
      }
      return jsonResponse({ code: 'authentication_required' }, 401)
    })
    renderApp('/')

    expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
    expect(screen.queryByText('Tábua Boi')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Tábuas' })).not.toBeInTheDocument()
  })

  it('renders a new public root category even when it has no products', async () => {
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') {
        return jsonResponse({
          count: 4,
          results: [
            ...categoriesResponse.results,
            { id: 4, name: 'Novidades', slug: 'novidades', parent_id: null, path: 'Novidades', depth: 0 },
          ],
        })
      }
      return jsonResponse({ code: 'authentication_required' }, 401)
    })
    renderApp('/')

    expect(await screen.findByRole('link', { name: 'Novidades' })).toHaveAttribute(
      'href',
      '/#novidades',
    )
    expect(await screen.findByRole('heading', { name: 'Novidades' })).toBeInTheDocument()
  })

  it('refreshes header and catalog categories when returning to the catalog', async () => {
    let categoryCalls = 0
    fetch.mockImplementation(async (url) => {
      if (url === '/api/categories/') {
        categoryCalls += 1
        const results = categoryCalls === 1
          ? categoriesResponse.results
          : [
              ...categoriesResponse.results,
              { id: 9, name: 'Novidades', slug: 'novidades', parent_id: null, path: 'Novidades', depth: 0 },
            ]
        return jsonResponse({ count: results.length, results })
      }
      return jsonResponse({ code: 'authentication_required' }, 401)
    })
    renderApp('/account/login')

    expect(await screen.findByRole('link', { name: 'Facas' })).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('link', { name: 'Home' }))

    expect(await screen.findByRole('link', { name: 'Novidades' })).toHaveAttribute(
      'href',
      '/#novidades',
    )
    expect(await screen.findByRole('heading', { name: 'Novidades' })).toBeInTheDocument()
    expect(categoryCalls).toBeGreaterThanOrEqual(2)
  })
})
