import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AccountSignup from './AccountSignup.jsx'
import {
  PRECHECKOUT_INTENT_KEY,
  clearPrecheckoutIntent,
} from '../lib/precheckoutIntent.js'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

function renderSignup() {
  return render(
    <MemoryRouter initialEntries={['/account/signup']}>
      <Routes>
        <Route path="/account/signup" element={<AccountSignup />} />
        <Route path="/account" element={<p>Conta</p>} />
        <Route path="/account/login" element={<p>Entrar</p>} />
        <Route path="/account/verify-email" element={<p>Confirme seu e-mail</p>} />
        <Route path="/pre-checkout" element={<p>Pré-checkout</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

async function fillSignup(user, {
  email = 'new@example.com',
  password = 'StrongPass-123',
  confirmation = 'StrongPass-123',
} = {}) {
  await user.type(screen.getByLabelText('E-mail'), email)
  await user.type(screen.getByLabelText('Senha'), password)
  await user.type(screen.getByLabelText('Confirmar senha'), confirmation)
}

beforeEach(() => {
  clearPrecheckoutIntent()
  sessionStorage.clear()
  auth = {
    status: 'anonymous',
    googleEnabled: false,
    signup: vi.fn(),
    rememberPendingEmail: vi.fn(),
  }
})

describe('AccountSignup', () => {
  it('sends only email and password', async () => {
    const user = userEvent.setup()
    auth.signup.mockResolvedValue({ kind: 'pending', status: 401 })
    renderSignup()

    await fillSignup(user, { email: ' New@Example.com ' })
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))

    expect(auth.signup).toHaveBeenCalledWith(
      {
        email: 'New@Example.com',
        password: 'StrongPass-123',
      },
      expect.anything(),
    )
  })

  it('blocks submit when password confirmation differs', async () => {
    const user = userEvent.setup()
    renderSignup()

    await fillSignup(user, { confirmation: 'OtherPass-456' })
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))

    expect(auth.signup).not.toHaveBeenCalled()
    expect(screen.getByText('As senhas não conferem.')).toBeInTheDocument()
  })

  it('navigates to verify-email on pending 401', async () => {
    const user = userEvent.setup()
    auth.signup.mockResolvedValue({ kind: 'pending', status: 401 })
    renderSignup()

    await fillSignup(user)
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))

    await screen.findByText('Confirme seu e-mail')
    expect(auth.rememberPendingEmail).toHaveBeenCalledWith('new@example.com')
  })

  it('keeps the intent through verification and returns to pre-checkout after signup', async () => {
    const user = userEvent.setup()
    sessionStorage.setItem(PRECHECKOUT_INTENT_KEY, 'precheckout')
    auth.signup.mockResolvedValueOnce({ kind: 'pending', status: 401 })
    renderSignup()

    await fillSignup(user)
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))
    await screen.findByText('Confirme seu e-mail')
    expect(sessionStorage.getItem(PRECHECKOUT_INTENT_KEY)).toBe('precheckout')
  })

  it('returns to pre-checkout after an authenticated signup with intent', async () => {
    const user = userEvent.setup()
    sessionStorage.setItem(PRECHECKOUT_INTENT_KEY, 'precheckout')
    auth.signup.mockResolvedValueOnce({ kind: 'authenticated', status: 200 })
    renderSignup()

    await fillSignup(user)
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))

    expect(await screen.findByText('Pré-checkout')).toBeInTheDocument()
  })

  it('maps password validation errors to the password field', async () => {
    const user = userEvent.setup()
    auth.signup.mockResolvedValue({
      kind: 'invalid',
      status: 400,
      fields: { password: 'Esta senha é muito curta.' },
    })
    renderSignup()

    await fillSignup(user)
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))

    expect(await screen.findByText('Esta senha é muito curta.')).toBeInTheDocument()
    expect(screen.getByLabelText('Senha')).toHaveAttribute('aria-invalid', 'true')
  })

  it.each(['network', 'timeout', 'server'])(
    'shows an ambiguous signup message on %s',
    async (kind) => {
      const user = userEvent.setup()
      auth.signup.mockResolvedValue({ kind, status: 0 })
      renderSignup()

      await fillSignup(user)
      await user.click(screen.getByRole('button', { name: 'Criar conta' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(/Não sabemos se o cadastro/i)
      expect(auth.signup).toHaveBeenCalledTimes(1)
    },
  )

  it('shows 429/503 without creating an account twice', async () => {
    const user = userEvent.setup()
    auth.signup.mockResolvedValueOnce({ kind: 'rate_limited', status: 429 })
    renderSignup()

    await fillSignup(user)
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Muitas tentativas')
    expect(auth.signup).toHaveBeenCalledTimes(1)

    auth.signup.mockResolvedValueOnce({ kind: 'disabled', status: 503 })
    await user.click(screen.getByRole('button', { name: 'Criar conta' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('indisponível')
    expect(auth.signup).toHaveBeenCalledTimes(2)
  })

  it('adds the Google option only when the backend advertises it', () => {
    const { unmount } = renderSignup()
    expect(screen.queryByRole('button', { name: /Google/i })).not.toBeInTheDocument()
    unmount()

    auth.googleEnabled = true
    renderSignup()
    expect(
      screen.getByRole('button', { name: 'Criar conta com Google' }),
    ).toBeInTheDocument()
  })
})
