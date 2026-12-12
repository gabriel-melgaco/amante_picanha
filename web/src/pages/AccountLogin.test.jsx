import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AccountLogin from './AccountLogin.jsx'
import {
  PRECHECKOUT_INTENT_KEY,
  clearPrecheckoutIntent,
} from '../lib/precheckoutIntent.js'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

function renderLogin(path = '/account/login') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/account/login" element={<AccountLogin />} />
        <Route path="/account" element={<p>Conta</p>} />
        <Route path="/account/verify-email" element={<p>Confirme seu e-mail</p>} />
        <Route path="/account/signup" element={<p>Cadastro</p>} />
        <Route path="/account/password/reset" element={<p>Recuperação</p>} />
        <Route path="/pre-checkout" element={<p>Pré-checkout</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

async function fillLogin(user, email = 'user@example.com', password = 'StrongPass-123') {
  await user.type(screen.getByLabelText('E-mail'), email)
  await user.type(screen.getByLabelText('Senha'), password)
}

beforeEach(() => {
  clearPrecheckoutIntent()
  sessionStorage.clear()
  auth = {
    status: 'anonymous',
    googleEnabled: false,
    login: vi.fn(),
    rememberPendingEmail: vi.fn(),
  }
})

describe('AccountLogin', () => {
  it('submits with Enter and blocks a double submit', async () => {
    const user = userEvent.setup()
    let resolveLogin
    auth.login.mockReturnValue(new Promise((resolve) => { resolveLogin = resolve }))
    renderLogin()

    await fillLogin(user)
    await user.keyboard('{Enter}')

    expect(auth.login).toHaveBeenCalledTimes(1)
    expect(auth.login).toHaveBeenCalledWith(
      {
        email: 'user@example.com',
        password: 'StrongPass-123',
      },
      expect.anything(),
    )
    expect(screen.getByRole('button', { name: 'Entrando…' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Entrando…' }))
    expect(auth.login).toHaveBeenCalledTimes(1)

    resolveLogin({ kind: 'authenticated', status: 200 })
    await screen.findByText('Conta')
  })

  it('navigates to verify-email on a pending 401', async () => {
    const user = userEvent.setup()
    auth.login.mockResolvedValue({ kind: 'pending', status: 401 })
    renderLogin()

    await fillLogin(user, 'Pending@Example.com')
    await user.click(screen.getByRole('button', { name: 'Entrar' }))

    await screen.findByText('Confirme seu e-mail')
    expect(auth.rememberPendingEmail).toHaveBeenCalledWith('Pending@Example.com')
  })

  it('shows a generic invalid-credentials message on 400', async () => {
    const user = userEvent.setup()
    auth.login.mockResolvedValue({
      kind: 'invalid',
      status: 400,
      code: 'email_password_mismatch',
    })
    renderLogin()

    await fillLogin(user)
    await user.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('E-mail ou senha não conferem.')
  })

  it('shows rate-limit and disabled messages without pretending wrong password', async () => {
    const user = userEvent.setup()
    renderLogin()
    await fillLogin(user)

    auth.login.mockResolvedValueOnce({ kind: 'rate_limited', status: 429 })
    await user.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Muitas tentativas')

    auth.login.mockResolvedValueOnce({ kind: 'disabled', status: 503 })
    await user.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('indisponível')
  })

  it.each(['network', 'timeout', 'server'])(
    'shows an ambiguous message on %s instead of inviting a blind retry',
    async (kind) => {
      const user = userEvent.setup()
      auth.login.mockResolvedValue({ kind, status: 0 })
      renderLogin()

      await fillLogin(user)
      await user.click(screen.getByRole('button', { name: 'Entrar' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(/Não sabemos se o acesso/i)
      expect(auth.login).toHaveBeenCalledTimes(1)
    },
  )

  it('redirects an already authenticated user to /account', async () => {
    auth.status = 'authenticated'
    renderLogin()

    await waitFor(() => expect(screen.getByText('Conta')).toBeInTheDocument())
  })

  it('returns to the pre-checkout after login only with the internal intent', async () => {
    const user = userEvent.setup()
    sessionStorage.setItem(PRECHECKOUT_INTENT_KEY, 'precheckout')
    auth.login.mockResolvedValue({ kind: 'authenticated', status: 200 })
    renderLogin()

    await fillLogin(user)
    await user.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByText('Pré-checkout')).toBeInTheDocument()
  })

  it('ignores hostile query destinations and keeps the normal account destination', async () => {
    const user = userEvent.setup()
    auth.login.mockResolvedValue({ kind: 'authenticated', status: 200 })
    renderLogin('/account/login?next=https%3A%2F%2Fevil.example')

    await fillLogin(user)
    await user.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByText('Conta')).toBeInTheDocument()
    expect(screen.queryByText('Pré-checkout')).not.toBeInTheDocument()
  })

  it('adds the Google option only when the backend advertises it', async () => {
    const { unmount } = renderLogin()
    expect(screen.queryByRole('button', { name: /Google/i })).not.toBeInTheDocument()
    unmount()

    auth.googleEnabled = true
    renderLogin()
    expect(
      screen.getByRole('button', { name: 'Continuar com Google' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Senha')).toBeInTheDocument()
  })
})
