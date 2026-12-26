import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import GoogleReturn from './GoogleReturn.jsx'
import {
  CHECKOUT_INTENT_KEY,
  clearCheckoutIntent,
} from '../lib/checkoutIntent.js'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/accounts.js', async () => {
  const actual = await vi.importActual('../api/accounts.js')
  return {
    ...actual,
    clearCsrfToken: vi.fn(),
    ensureCsrfToken: vi.fn(),
    fetchGoogleLink: vi.fn(),
  }
})

import { ensureCsrfToken, fetchGoogleLink } from '../api/accounts.js'

function renderReturn(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/account/google/return/login" element={<GoogleReturn flow="login" />} />
        <Route path="/account/google/return/connect" element={<GoogleReturn flow="connect" />} />
        <Route path="/" element={<p>Home</p>} />
        <Route path="/account" element={<p>Minha conta confirmada</p>} />
        <Route path="/checkout" element={<p>Checkout</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  clearCheckoutIntent()
  sessionStorage.clear()
  auth = {
    refresh: vi.fn().mockResolvedValue({ status: 'authenticated' }),
  }
  ensureCsrfToken.mockResolvedValue({ ok: true, token: 'csrf' })
  fetchGoogleLink.mockResolvedValue({
    kind: 'ok',
    linked: true,
    can_connect: false,
    reauthenticated: true,
  })
})

describe('GoogleReturn', () => {
  it('shows a loading state until the session is confirmed', async () => {
    let resolveRefresh
    auth.refresh.mockReturnValue(new Promise((resolve) => { resolveRefresh = resolve }))
    renderReturn('/account/google/return/login')

    expect(screen.getByRole('status')).toHaveTextContent(/Confirmando sua sessão/i)
    resolveRefresh({ status: 'authenticated' })
    await screen.findByText('Home')
  })

  it('navigates home only after me confirms the login session', async () => {
    renderReturn('/account/google/return/login')

    expect(await screen.findByText('Home')).toBeInTheDocument()
    expect(ensureCsrfToken).toHaveBeenCalledWith({ force: true })
  })

  it('returns to checkout after Google login only with intent', async () => {
    sessionStorage.setItem(CHECKOUT_INTENT_KEY, 'checkout')
    renderReturn('/account/google/return/login')

    expect(await screen.findByText('Checkout')).toBeInTheDocument()
  })

  it('never redirects the connect flow to checkout', async () => {
    sessionStorage.setItem(CHECKOUT_INTENT_KEY, 'checkout')
    renderReturn('/account/google/return/connect')

    expect(await screen.findByText('Google vinculado a esta conta.')).toBeInTheDocument()
    expect(screen.queryByText('Checkout')).not.toBeInTheDocument()
  })

  it('does not claim login when me is still anonymous', async () => {
    auth.refresh.mockResolvedValue({ status: 'anonymous' })
    renderReturn('/account/google/return/login')

    expect(await screen.findByRole('alert')).toHaveTextContent(/não foi possível confirmar sua sessão/i)
  })

  it('orienta a pessoa a entrar na conta existente em colisão', async () => {
    renderReturn('/account/google/return/login?error=google_account_exists&error_process=login')

    expect(await screen.findByRole('alert')).toHaveTextContent(/já existe uma conta/i)
    expect(screen.queryByText('Minha conta confirmada')).not.toBeInTheDocument()
    expect(fetchGoogleLink).not.toHaveBeenCalled()
  })

  it('distinguishes cancellation from a technical failure', async () => {
    const { unmount } = renderReturn('/account/google/return/login?error=cancelled')
    expect(await screen.findByRole('alert')).toHaveTextContent(/cancelada/i)
    unmount()

    renderReturn('/account/google/return/login?error=unknown')
    expect(await screen.findByRole('alert')).toHaveTextContent(/não foi possível concluir/i)
  })

  it('confirms a connect only by reading the authorized link state', async () => {
    renderReturn('/account/google/return/connect')

    expect(await screen.findByText('Google vinculado a esta conta.')).toBeInTheDocument()
    expect(fetchGoogleLink).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('link', { name: 'Continuar para o checkout' }))
      .toHaveAttribute('href', '/checkout')
  })

  it('does not claim a link when the status endpoint does not confirm it', async () => {
    fetchGoogleLink.mockResolvedValue({
      kind: 'ok',
      linked: false,
      can_connect: true,
      reauthenticated: true,
    })
    renderReturn('/account/google/return/connect')

    expect(await screen.findByRole('alert')).toHaveTextContent(/não foi possível confirmar o vínculo/i)
    expect(screen.queryByText('Google vinculado a esta conta.')).not.toBeInTheDocument()
  })

  it('surfaces reauthentication and network recovery messages', async () => {
    const { unmount } = renderReturn(
      '/account/google/return/login?error=google_reauthentication_required&error_process=connect',
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(/confirme sua senha/i)
    unmount()

    auth.refresh.mockResolvedValue({ status: 'unavailable' })
    renderReturn('/account/google/return/login')
    expect(await screen.findByRole('alert')).toHaveTextContent(/não foi possível confirmar sua sessão/i)
  })
})
