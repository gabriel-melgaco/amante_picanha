import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Management from './Management.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/accounts.js', () => ({
  fetchAdminAccess: vi.fn(),
}))

import { fetchAdminAccess } from '../api/accounts.js'

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/management']}>
      <Routes>
        <Route path="/management" element={<Management />} />
        <Route path="/account/login" element={<p>Login</p>} />
        <Route path="/account" element={<p>Conta</p>} />
        <Route path="/account/verify-email" element={<p>Verificação</p>} />
        <Route path="/" element={<p>Catálogo</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'user@example.com', display_name: 'User' },
    capabilities: { can_access_admin: true },
    verificationRequired: false,
    refresh: vi.fn(),
    logout: vi.fn(),
  }
  fetchAdminAccess.mockResolvedValue({ kind: 'allowed', status: 200 })
})

describe('Management', () => {
  it('shows loading without protected content', () => {
    auth.status = 'loading'
    renderPage()

    expect(screen.getByRole('status')).toHaveTextContent(/Verificando acesso/i)
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
    expect(fetchAdminAccess).not.toHaveBeenCalled()
  })

  it('redirects an anonymous session to the fixed login route', async () => {
    auth.status = 'anonymous'
    renderPage()

    expect(await screen.findByText('Login')).toBeInTheDocument()
    expect(fetchAdminAccess).not.toHaveBeenCalled()
  })

  it('shows verification instructions for a pending e-mail', () => {
    auth.status = 'anonymous'
    auth.verificationRequired = true
    renderPage()

    expect(
      screen.getByRole('link', { name: /instruções de confirmação/i }),
    ).toHaveAttribute('href', '/account/verify-email')
    expect(screen.queryByText('Login')).not.toBeInTheDocument()
  })

  it('renders the authorized panel with user identification and navigation', async () => {
    renderPage()

    expect(
      await screen.findByRole('heading', { name: 'Administração' }),
    ).toBeInTheDocument()
    expect(screen.getByText('User')).toBeInTheDocument()
    expect(screen.getByText('user@example.com')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Minha conta' })).toHaveAttribute(
      'href',
      '/account',
    )
    expect(screen.getByRole('link', { name: 'Voltar ao catálogo' })).toHaveAttribute(
      'href',
      '/',
    )
    expect(fetchAdminAccess).toHaveBeenCalledTimes(1)
  })

  it('shows access denied without the protected content', async () => {
    fetchAdminAccess.mockResolvedValue({ kind: 'denied', status: 403 })
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent(/Acesso negado/i)
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
    expect(screen.queryByText('Área administrativa')).not.toBeInTheDocument()
  })

  it('shows the endpoint verification requirement without granting access', async () => {
    fetchAdminAccess.mockResolvedValue({
      kind: 'verification_required',
      status: 403,
    })
    renderPage()

    expect(
      await screen.findByRole('link', { name: /Ver instruções de confirmação/i }),
    ).toHaveAttribute('href', '/account/verify-email')
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
  })

  it('treats a network failure as unavailable and retries without logout', async () => {
    fetchAdminAccess.mockResolvedValue({ kind: 'network', status: 0 })
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Não foi possível confirmar o acesso/i,
    )
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
    expect(auth.logout).not.toHaveBeenCalled()

    fetchAdminAccess.mockResolvedValue({ kind: 'allowed', status: 200 })
    await userEvent.setup().click(
      screen.getByRole('button', { name: 'Tentar de novo' }),
    )

    expect(fetchAdminAccess).toHaveBeenCalledTimes(2)
    expect(
      await screen.findByRole('heading', { name: 'Administração' }),
    ).toBeInTheDocument()
  })

  it('shows an expired session from the access endpoint separately', async () => {
    fetchAdminAccess.mockResolvedValue({ kind: 'anonymous', status: 401 })
    renderPage()

    expect(await screen.findByText('Sua sessão expirou.')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(/Verificando sua sessão/i)
    expect(
      screen.getByRole('link', { name: 'Entrar novamente' }),
    ).toHaveAttribute('href', '/account/login')
    expect(auth.refresh).toHaveBeenCalled()
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
  })

  it('shows authentication unavailability separately', () => {
    auth.status = 'unavailable'
    renderPage()

    expect(screen.getByRole('alert')).toHaveTextContent(/indisponível/i)
    expect(fetchAdminAccess).not.toHaveBeenCalled()
  })
})
