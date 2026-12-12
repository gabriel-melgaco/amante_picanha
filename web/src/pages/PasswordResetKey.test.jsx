import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PasswordResetKey from './PasswordResetKey.jsx'
import {
  clearPrecheckoutIntent,
  markPrecheckoutIntent,
} from '../lib/precheckoutIntent.js'
import { resetPassword, validateResetKey } from '../api/accounts.js'

vi.mock('../api/accounts.js', () => ({
  resetPassword: vi.fn(),
  validateResetKey: vi.fn(),
}))

let replaceState

beforeEach(() => {
  vi.clearAllMocks()
  clearPrecheckoutIntent()
  sessionStorage.clear()
  validateResetKey.mockResolvedValue({
    kind: 'valid',
    user: { email: 'user@example.com', display: 'user@example.com' },
  })
  resetPassword.mockResolvedValue({ kind: 'reset', status: 401 })
  replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {})
})

afterEach(() => {
  replaceState.mockRestore()
})

function LocationProbe() {
  const location = useLocation()
  return <p>precheckout:{String(location.state?.precheckout === true)}</p>
}

function renderResetKey(path = '/account/password/reset/key/reset-key') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/account/password/reset/key/:key" element={<PasswordResetKey />} />
        <Route path="/account/password/reset" element={<p>Pedir novo link</p>} />
        <Route path="/account/login" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  )
}

async function fillPasswords(user, password = 'NewStrongPass-456', confirmation = password) {
  await user.type(screen.getByLabelText('Nova senha'), password)
  await user.type(screen.getByLabelText('Confirmar nova senha'), confirmation)
}

describe('PasswordResetKey', () => {
  it('validates the key without changing the password', async () => {
    renderResetKey()

    expect(await screen.findByRole('button', { name: 'Redefinir senha' })).toBeInTheDocument()
    expect(validateResetKey).toHaveBeenCalledWith('reset-key', expect.anything())
    expect(resetPassword).not.toHaveBeenCalled()
    expect(screen.getByText('user@example.com')).toBeInTheDocument()
  })

  it('requires matching new passwords before submitting', async () => {
    const user = userEvent.setup()
    renderResetKey()

    await screen.findByRole('button', { name: 'Redefinir senha' })
    await fillPasswords(user, 'NewStrongPass-456', 'OtherStrongPass-789')
    await user.click(screen.getByRole('button', { name: 'Redefinir senha' }))

    expect(resetPassword).not.toHaveBeenCalled()
    expect(screen.getByText('As senhas não conferem.')).toBeInTheDocument()
  })

  it('treats reset 401 as success and clears password/key', async () => {
    const user = userEvent.setup()
    renderResetKey()

    await screen.findByRole('button', { name: 'Redefinir senha' })
    await fillPasswords(user)
    await user.click(screen.getByRole('button', { name: 'Redefinir senha' }))

    expect(resetPassword).toHaveBeenCalledWith(
      { key: 'reset-key', password: 'NewStrongPass-456' },
      expect.anything(),
    )
    expect(await screen.findByRole('status')).toHaveTextContent(/Senha redefinida/i)
    expect(screen.queryByLabelText('Nova senha')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(screen.getByRole('link', { name: 'Continuar para o pré-checkout' }))
      .toHaveAttribute('href', '/pre-checkout')
  })

  it('preserves the internal intent through the post-reset login link', async () => {
    const user = userEvent.setup()
    markPrecheckoutIntent()
    renderResetKey()

    await screen.findByRole('button', { name: 'Redefinir senha' })
    await fillPasswords(user)
    await user.click(screen.getByRole('button', { name: 'Redefinir senha' }))
    await screen.findByRole('status')
    await user.click(screen.getByRole('link', { name: 'Entrar' }))

    expect(await screen.findByText('precheckout:true')).toBeInTheDocument()
  })

  it('shows invalid or expired key guidance', async () => {
    validateResetKey.mockResolvedValue({
      kind: 'invalid',
      status: 400,
      code: 'invalid_or_expired_key',
    })
    renderResetKey()

    expect(await screen.findByRole('alert')).toHaveTextContent(/inválido ou expirou/i)
    expect(screen.getByRole('link', { name: 'Pedir novo link' })).toHaveAttribute('href', '/account/password/reset')
  })

  it('does not auto-repeat after network ambiguity', async () => {
    const user = userEvent.setup()
    resetPassword.mockResolvedValue({ kind: 'ambiguous', status: 0 })
    renderResetKey()

    await screen.findByRole('button', { name: 'Redefinir senha' })
    await fillPasswords(user)
    await user.click(screen.getByRole('button', { name: 'Redefinir senha' }))

    expect(resetPassword).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não sabemos se a senha/i)
    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
  })
})
