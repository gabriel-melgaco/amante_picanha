import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import VerifyEmail from './VerifyEmail.jsx'
import {
  CHECKOUT_INTENT_KEY,
  clearCheckoutIntent,
} from '../lib/checkoutIntent.js'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

function renderVerify() {
  return render(
    <MemoryRouter initialEntries={['/account/verify-email']}>
      <Routes>
        <Route path="/account/verify-email" element={<VerifyEmail />} />
        <Route path="/" element={<p>Home</p>} />
        <Route path="/account" element={<p>Conta</p>} />
        <Route path="/account/login" element={<p>Entrar</p>} />
        <Route path="/checkout" element={<p>Checkout</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  clearCheckoutIntent()
  sessionStorage.clear()
  auth = {
    status: 'anonymous',
    pendingEmail: 'pending@example.com',
    login: vi.fn(),
  }
})

describe('VerifyEmail', () => {
  it('shows pending guidance and the known email', () => {
    renderVerify()

    expect(screen.getByText(/confirme seu e-mail/i)).toBeInTheDocument()
    expect(screen.getByText('pending@example.com')).toBeInTheDocument()
    expect(screen.getByText(/3 dias/i)).toBeInTheDocument()
  })

  it('resends by calling login with the pending email and password', async () => {
    const user = userEvent.setup()
    auth.login.mockResolvedValue({ kind: 'pending', status: 401 })
    renderVerify()

    await user.type(screen.getByLabelText('Senha'), 'StrongPass-123')
    await user.click(screen.getByRole('button', { name: 'Reenviar confirmação' }))

    expect(auth.login).toHaveBeenCalledWith(
      {
        email: 'pending@example.com',
        password: 'StrongPass-123',
      },
      expect.anything(),
    )
  })

  it('shows cooldown guidance on pending without promising delivery', async () => {
    const user = userEvent.setup()
    auth.login.mockResolvedValue({ kind: 'pending', status: 401 })
    renderVerify()

    await user.type(screen.getByLabelText('Senha'), 'StrongPass-123')
    await user.click(screen.getByRole('button', { name: 'Reenviar confirmação' }))

    expect(await screen.findByRole('status')).toHaveTextContent(/Se o limite permitir/i)
    expect(screen.getByRole('status')).not.toHaveTextContent(/enviado com sucesso/i)
  })

  it('shows login recovery when there is no pending email', () => {
    auth.pendingEmail = ''
    renderVerify()

    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(screen.queryByLabelText('Senha')).not.toBeInTheDocument()
  })

  it('navigates home if the resend login returns authenticated', async () => {
    const user = userEvent.setup()
    auth.login.mockResolvedValue({ kind: 'authenticated', status: 200 })
    renderVerify()

    await user.type(screen.getByLabelText('Senha'), 'StrongPass-123')
    await user.click(screen.getByRole('button', { name: 'Reenviar confirmação' }))

    await screen.findByText('Home')
  })

  it('returns to checkout after login when the intent exists', async () => {
    const user = userEvent.setup()
    sessionStorage.setItem(CHECKOUT_INTENT_KEY, 'checkout')
    auth.login.mockResolvedValue({ kind: 'authenticated', status: 200 })
    renderVerify()

    await user.type(screen.getByLabelText('Senha'), 'StrongPass-123')
    await user.click(screen.getByRole('button', { name: 'Reenviar confirmação' }))

    expect(await screen.findByText('Checkout')).toBeInTheDocument()
  })
})
