import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AccountHome from './AccountHome.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/accounts.js', async () => {
  const actual = await vi.importActual('../api/accounts.js')
  return {
    ...actual,
    fetchGoogleLink: vi.fn(),
  }
})

import { fetchGoogleLink } from '../api/accounts.js'

function renderAccount() {
  return render(
    <MemoryRouter initialEntries={['/account']}>
      <Routes>
        <Route path="/account" element={<AccountHome />} />
        <Route path="/" element={<p>Home</p>} />
        <Route path="/account/login" element={<p>Entrar</p>} />
        <Route path="/account/verify-email" element={<p>Confirmação</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  fetchGoogleLink.mockResolvedValue({
    kind: 'ok',
    linked: true,
    can_connect: false,
    reauthenticated: true,
  })
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'user@example.com', display_name: 'User' },
    capabilities: { can_access_admin: false },
    verificationRequired: false,
    googleEnabled: false,
    refresh: vi.fn(),
    logout: vi.fn(),
    reauthenticate: vi.fn(),
  }
})

describe('AccountHome', () => {
  it('shows loading, anonymous and unavailable states', async () => {
    auth.status = 'loading'
    const loading = renderAccount()
    expect(screen.getByRole('status')).toHaveTextContent(/Carregando/i)
    loading.unmount()

    auth.status = 'anonymous'
    const anonymous = renderAccount()
    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    anonymous.unmount()

    auth.status = 'unavailable'
    renderAccount()
    expect(screen.getByRole('alert')).toHaveTextContent(/indisponível/i)

    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(auth.refresh).toHaveBeenCalled()
  })

  it('shows display_name/email and the admin capability as text without a link', () => {
    auth.capabilities = { can_access_admin: true }
    renderAccount()

    expect(screen.getByText('User')).toBeInTheDocument()
    expect(screen.getByText('user@example.com')).toBeInTheDocument()
    expect(screen.getByText(/acesso administrativo/i)).toBeInTheDocument()
    expect(document.querySelector('a[href*="admin"]')).toBeNull()
  })

  it('shows the authorized Google link state when enabled', async () => {
    auth.googleEnabled = true
    renderAccount()

    expect(await screen.findByText(/Google vinculado/i)).toBeInTheDocument()
    expect(fetchGoogleLink).toHaveBeenCalledTimes(1)
  })

  it('logs out on explicit action', async () => {
    const user = userEvent.setup()
    auth.logout.mockResolvedValue({ kind: 'logged_out', status: 401 })
    renderAccount()

    await user.click(screen.getByRole('button', { name: 'Sair' }))

    expect(auth.logout).toHaveBeenCalledTimes(1)
    await screen.findByText('Home')
  })

  it('shows an ambiguous logout without claiming success', async () => {
    const user = userEvent.setup()
    auth.logout.mockResolvedValue({ kind: 'ambiguous', status: 0 })
    renderAccount()

    await user.click(screen.getByRole('button', { name: 'Sair' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível confirmar a saída/i)
    expect(screen.queryByText('Home')).not.toBeInTheDocument()
  })
})
