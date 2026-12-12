import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PasswordReset from './PasswordReset.jsx'
import {
  clearPrecheckoutIntent,
  markPrecheckoutIntent,
} from '../lib/precheckoutIntent.js'
import { requestPasswordReset } from '../api/accounts.js'

vi.mock('../api/accounts.js', () => ({
  requestPasswordReset: vi.fn(),
}))

beforeEach(() => {
  vi.clearAllMocks()
  clearPrecheckoutIntent()
  sessionStorage.clear()
})

function LocationProbe() {
  const location = useLocation()
  return <p>precheckout:{String(location.state?.precheckout === true)}</p>
}

function renderReset() {
  return render(
    <MemoryRouter initialEntries={['/account/password/reset']}>
      <Routes>
        <Route path="/account/password/reset" element={<PasswordReset />} />
        <Route path="/account/login" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('PasswordReset', () => {
  it('shows the same generic success for known and unknown emails', async () => {
    const user = userEvent.setup()
    requestPasswordReset.mockResolvedValue({ kind: 'sent', status: 200 })
    renderReset()

    await user.type(screen.getByLabelText('E-mail'), 'known@example.com')
    await user.click(screen.getByRole('button', { name: 'Enviar instruções' }))

    expect(await screen.findByRole('status')).toHaveTextContent(/Se houver uma conta/i)
    expect(screen.queryByText(/não encontramos/i)).not.toBeInTheDocument()

    requestPasswordReset.mockResolvedValue({ kind: 'sent', status: 200 })
    await user.clear(screen.getByLabelText('E-mail'))
    await user.type(screen.getByLabelText('E-mail'), 'nobody@example.com')
    await user.click(screen.getByRole('button', { name: 'Enviar instruções' }))

    expect(screen.getByRole('status')).toHaveTextContent(/Se houver uma conta/i)
  })

  it.each(['network', 'timeout', 'server'])(
    'shows an ambiguous reset-request message on %s',
    async (kind) => {
      const user = userEvent.setup()
      requestPasswordReset.mockResolvedValue({ kind, status: 0 })
      renderReset()

      await user.type(screen.getByLabelText('E-mail'), 'user@example.com')
      await user.click(screen.getByRole('button', { name: 'Enviar instruções' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(/Não sabemos se o pedido/i)
      expect(requestPasswordReset).toHaveBeenCalledTimes(1)
    },
  )

  it('preserves the internal pre-checkout intent through the login link', async () => {
    const user = userEvent.setup()
    markPrecheckoutIntent()
    renderReset()

    await user.click(screen.getByRole('link', { name: 'Entrar' }))

    expect(await screen.findByText('precheckout:true')).toBeInTheDocument()
  })

  it('shows rate limit and disabled without revealing account existence', async () => {
    const user = userEvent.setup()
    requestPasswordReset.mockResolvedValueOnce({ kind: 'rate_limited', status: 429 })
    renderReset()

    await user.type(screen.getByLabelText('E-mail'), 'user@example.com')
    await user.click(screen.getByRole('button', { name: 'Enviar instruções' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Muitas tentativas')

    requestPasswordReset.mockResolvedValueOnce({ kind: 'disabled', status: 503 })
    await user.click(screen.getByRole('button', { name: 'Enviar instruções' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('indisponível')
    expect(screen.queryByText(/conta não existe/i)).not.toBeInTheDocument()
  })
})
