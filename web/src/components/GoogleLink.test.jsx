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
    markGooglePromptSeen: vi.fn(),
  }
})

import { fetchGoogleLink, markGooglePromptSeen } from '../api/accounts.js'

const promptState = {
  kind: 'ok',
  linked: false,
  can_connect: true,
  prompt_required: true,
  reauthenticated: false,
}

const dismissedState = {
  ...promptState,
  prompt_required: false,
}

beforeEach(() => {
  vi.clearAllMocks()
  auth = {
    googleEnabled: true,
    reauthenticate: vi.fn(),
  }
  fetchGoogleLink.mockResolvedValue(promptState)
  markGooglePromptSeen.mockResolvedValue(dismissedState)
})

describe('GoogleLink', () => {
  it('stays hidden when Google is not advertised', () => {
    auth.googleEnabled = false
    const { container } = render(<GoogleLink />)
    expect(container).toBeEmptyDOMElement()
    expect(fetchGoogleLink).not.toHaveBeenCalled()
  })

  it('asks once and dismisses without showing the password form', async () => {
    const user = userEvent.setup()
    render(<GoogleLink />)

    expect(await screen.findByRole('heading', { name: /Vincular conta Google/i })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Agora não' }))

    expect(markGooglePromptSeen).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('button', { name: 'Vincular Google' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /Vincular conta Google/i })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Senha')).not.toBeInTheDocument()
  })

  it('opens the password reauthentication only after choosing to link', async () => {
    const user = userEvent.setup()
    auth.reauthenticate.mockResolvedValue({ kind: 'reauthenticated', status: 200 })
    fetchGoogleLink
      .mockResolvedValueOnce(promptState)
      .mockResolvedValueOnce({ ...promptState, reauthenticated: true, prompt_required: false })
    render(<GoogleLink />)

    await user.click(await screen.findByRole('button', { name: 'Vincular Google' }))
    expect(markGooglePromptSeen).toHaveBeenCalledTimes(1)
    expect(await screen.findByLabelText('Senha')).toBeInTheDocument()

    await user.type(screen.getByLabelText('Senha'), 'StrongPass-123')
    await user.click(screen.getByRole('button', { name: 'Confirmar senha' }))

    expect(auth.reauthenticate).toHaveBeenCalledWith({ password: 'StrongPass-123' })
    expect(await screen.findByRole('button', { name: 'Vincular Google' })).toBeInTheDocument()
  })

  it('shows a manual link option after the prompt was dismissed', async () => {
    const user = userEvent.setup()
    fetchGoogleLink.mockResolvedValue(dismissedState)
    render(<GoogleLink />)

    await user.click(await screen.findByRole('button', { name: 'Vincular Google' }))
    expect(await screen.findByLabelText('Senha')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /Vincular conta Google/i })).not.toBeInTheDocument()
  })

  it('shows the authorized linked state without an unlink control', async () => {
    fetchGoogleLink.mockResolvedValue({
      kind: 'ok',
      linked: true,
      can_connect: false,
      prompt_required: false,
      reauthenticated: true,
    })
    render(<GoogleLink />)

    expect(await screen.findByText(/Google vinculado/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /desvincular/i })).not.toBeInTheDocument()
  })

  it('shows a safe error for a wrong password after the prompt', async () => {
    const user = userEvent.setup()
    auth.reauthenticate.mockResolvedValue({ kind: 'invalid', status: 400 })
    render(<GoogleLink />)

    await user.click(await screen.findByRole('button', { name: 'Vincular Google' }))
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

  it('hides the whole option for a non-Gmail local account', async () => {
    fetchGoogleLink.mockResolvedValue({
      kind: 'ok',
      linked: false,
      can_connect: false,
      prompt_required: false,
      reauthenticated: false,
    })
    const { container } = render(<GoogleLink />)

    await waitFor(() => expect(fetchGoogleLink).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })
})
