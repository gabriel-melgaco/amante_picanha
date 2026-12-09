import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import GoogleLink from './GoogleLink.jsx'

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

beforeEach(() => {
  vi.clearAllMocks()
  auth = {
    googleEnabled: true,
    reauthenticate: vi.fn(),
  }
  fetchGoogleLink.mockResolvedValue({
    kind: 'ok',
    linked: false,
    can_connect: true,
    reauthenticated: false,
  })
})

describe('GoogleLink', () => {
  it('stays hidden when Google is not advertised', () => {
    auth.googleEnabled = false
    const { container } = render(<GoogleLink />)
    expect(container).toBeEmptyDOMElement()
    expect(fetchGoogleLink).not.toHaveBeenCalled()
  })

  it('shows the authorized linked state without an unlink control', async () => {
    fetchGoogleLink.mockResolvedValue({
      kind: 'ok',
      linked: true,
      can_connect: false,
      reauthenticated: true,
    })
    render(<GoogleLink />)

    expect(await screen.findByText(/Google vinculado/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /desvincular/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /vincular google/i })).not.toBeInTheDocument()
  })

  it('requires a recent password reauthentication before offering connect', async () => {
    const user = userEvent.setup()
    auth.reauthenticate.mockResolvedValue({ kind: 'reauthenticated', status: 200 })
    fetchGoogleLink
      .mockResolvedValueOnce({
        kind: 'ok',
        linked: false,
        can_connect: true,
        reauthenticated: false,
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        linked: false,
        can_connect: true,
        reauthenticated: true,
      })
    render(<GoogleLink />)

    expect(await screen.findByRole('button', { name: 'Confirmar senha' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Senha'), 'StrongPass-123')
    await user.click(screen.getByRole('button', { name: 'Confirmar senha' }))

    expect(auth.reauthenticate).toHaveBeenCalledWith({ password: 'StrongPass-123' })
    expect(await screen.findByRole('button', { name: 'Vincular Google' })).toBeInTheDocument()
  })

  it('shows a safe error for a wrong password and keeps the form usable', async () => {
    const user = userEvent.setup()
    auth.reauthenticate.mockResolvedValue({ kind: 'invalid', status: 400 })
    render(<GoogleLink />)

    await user.type(await screen.findByLabelText('Senha'), 'wrong')
    await user.click(screen.getByRole('button', { name: 'Confirmar senha' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Senha não confere.')
    expect(screen.getByRole('button', { name: 'Confirmar senha' })).toBeEnabled()
  })

  it('offers recovery when the link state cannot be read', async () => {
    fetchGoogleLink.mockResolvedValue({ kind: 'network', status: 0 })
    render(<GoogleLink />)

    expect(await screen.findByRole('alert')).toHaveTextContent(/Não foi possível conectar/i)
    expect(screen.getByRole('button', { name: 'Tentar de novo' })).toBeInTheDocument()
  })

  it('does not offer connect for a Google-only account without a usable password', async () => {
    fetchGoogleLink.mockResolvedValue({
      kind: 'ok',
      linked: false,
      can_connect: false,
      reauthenticated: true,
    })
    render(<GoogleLink />)

    await waitFor(() => expect(fetchGoogleLink).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: 'Vincular Google' })).not.toBeInTheDocument()
  })
})
