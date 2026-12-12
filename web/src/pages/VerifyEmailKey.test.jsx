import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import VerifyEmailKey from './VerifyEmailKey.jsx'
import { confirmEmail, validateConfirmationKey } from '../api/accounts.js'

vi.mock('../api/accounts.js', () => ({
  confirmEmail: vi.fn(),
  validateConfirmationKey: vi.fn(),
}))

let replaceState

beforeEach(() => {
  vi.clearAllMocks()
  validateConfirmationKey.mockResolvedValue({
    kind: 'valid',
    email: 'confirm@example.com',
    user: { display: 'confirm@example.com' },
  })
  confirmEmail.mockResolvedValue({ kind: 'confirmed', status: 401 })
  replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {})
})

afterEach(() => {
  replaceState.mockRestore()
})

function renderKey(path = '/account/verify-email/key%3Aabc') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/account/verify-email/:key" element={<VerifyEmailKey />} />
        <Route path="/account/verify-email" element={<p>Orientação</p>} />
        <Route path="/account/login" element={<p>Entrar</p>} />
        <Route path="/pre-checkout" element={<p>Pré-checkout</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('VerifyEmailKey', () => {
  it('validates the key with GET and does not confirm on mount', async () => {
    renderKey()

    expect(await screen.findByRole('button', { name: 'Confirmar e-mail' })).toBeInTheDocument()
    expect(validateConfirmationKey).toHaveBeenCalledWith('key:abc', expect.anything())
    expect(confirmEmail).not.toHaveBeenCalled()
    expect(screen.getByText('confirm@example.com')).toBeInTheDocument()
  })

  it('confirms only after the explicit button and treats 401 meta false as success', async () => {
    const user = userEvent.setup()
    renderKey()

    await user.click(await screen.findByRole('button', { name: 'Confirmar e-mail' }))

    expect(confirmEmail).toHaveBeenCalledWith('key:abc', expect.anything())
    expect(await screen.findByRole('status')).toHaveTextContent(/E-mail confirmado/i)
    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(screen.getByRole('link', { name: 'Continuar para o pré-checkout' }))
      .toHaveAttribute('href', '/pre-checkout')
  })

  it('decodes a percent-encoded key once', async () => {
    renderKey('/account/verify-email/key%253Aabc')

    await waitFor(() => expect(validateConfirmationKey).toHaveBeenCalled())
    expect(validateConfirmationKey).toHaveBeenCalledWith('key%3Aabc', expect.anything())
  })

  it('removes the key from the URL without losing the confirmation UI', async () => {
    renderKey()

    await screen.findByRole('button', { name: 'Confirmar e-mail' })
    expect(replaceState).toHaveBeenCalledWith(
      window.history.state,
      '',
      '/account/verify-email',
    )
    expect(screen.getByRole('button', { name: 'Confirmar e-mail' })).toBeInTheDocument()
  })

  it('shows invalid or expired guidance on 400', async () => {
    validateConfirmationKey.mockResolvedValue({
      kind: 'invalid',
      status: 400,
      code: 'invalid_or_expired_key',
    })
    renderKey()

    expect(await screen.findByRole('alert')).toHaveTextContent(/inválido ou expirou/i)
  })

  it('does not auto-repeat the POST after network failure and offers login', async () => {
    const user = userEvent.setup()
    confirmEmail.mockResolvedValue({ kind: 'ambiguous', status: 0 })
    renderKey()

    await user.click(await screen.findByRole('button', { name: 'Confirmar e-mail' }))

    expect(confirmEmail).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('alert')).toHaveTextContent(/Não sabemos se a confirmação/i)
    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
  })
})
