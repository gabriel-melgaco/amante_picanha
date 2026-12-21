import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AccountPanel from './AccountPanel.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({ useAuth: () => auth }))
vi.mock('../api/clients.js', () => ({
  confirmClientProfile: vi.fn(),
  createAddress: vi.fn(),
  fetchAddress: vi.fn(),
  fetchAddresses: vi.fn(),
  fetchClientProfile: vi.fn(),
  fetchReadiness: vi.fn(),
  lookupPostalCode: vi.fn(),
  updateAddress: vi.fn(),
  updateClientProfile: vi.fn(),
}))

import {
  createAddress,
  fetchAddresses,
  fetchClientProfile,
  fetchReadiness,
  lookupPostalCode,
} from '../api/clients.js'

const PROFILE = {
  id: 7,
  person_type: 'PF',
  document_masked: '***.***.***-25',
  identity_locked: true,
  full_name: 'Ana Exemplo',
  phone: '11912345678',
  created_at: '2026-12-11T12:00:00+00:00',
  updated_at: '2026-12-11T12:00:00+00:00',
}

function LocationProbe() {
  const { pathname } = useLocation()
  return <p data-testid="path">{pathname}</p>
}

function PathJump() {
  const navigate = useNavigate()
  return <button type="button" onClick={() => navigate('/account/customer')}>mudar rota</button>
}

function Harness({ initialPath = '/', defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <MemoryRouter initialEntries={[initialPath]}>
      <button id="account-nav" type="button" onClick={() => setOpen(true)}>abrir conta</button>
      <PathJump />
      <LocationProbe />
      <AccountPanel open={open} onClose={() => setOpen(false)} />
    </MemoryRouter>
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'ana@example.invalid', display_name: 'Ana Exemplo' },
    capabilities: {},
    verificationRequired: false,
    logout: vi.fn().mockResolvedValue({ kind: 'logged_out' }),
    refresh: vi.fn(),
  }
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: null })
  fetchAddresses.mockResolvedValue({
    kind: 'ok', status: 200, results: [], page: 1, pageSize: 20, hasMore: false,
  })
  fetchReadiness.mockResolvedValue({ kind: 'ok', status: 200, ready: false, missing: [] })
  lookupPostalCode.mockResolvedValue({ kind: 'unavailable', status: 503 })
})

describe('AccountPanel', () => {
  it('opens the menu without changing the route', async () => {
    render(<Harness />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

    const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
    expect(screen.getByTestId('path')).toHaveTextContent('/')
    expect(within(dialog).getByRole('button', { name: 'Informações pessoais' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Meus endereços' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Meus pedidos' })).toBeEnabled()
    expect(within(dialog).queryByText('Em breve')).not.toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Sair' })).toBeInTheDocument()
  })

  it('closes on Fechar and restores focus to the opener', async () => {
    render(<Harness />)
    const opener = screen.getByRole('button', { name: 'abrir conta' })
    const user = userEvent.setup()

    await user.click(opener)
    await user.click(screen.getByRole('button', { name: 'Fechar' }))

    expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
    expect(opener).toHaveFocus()
  })

  it('closes when the backdrop is clicked', async () => {
    render(<Harness />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

    fireEvent.click(screen.getByRole('dialog', { name: 'Minha conta' }), { clientX: 5, clientY: 5 })

    expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
  })

  it('logs out, closes and returns to the catalog', async () => {
    render(<Harness initialPath="/account/addresses" />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Sair' }))

    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/'))
    expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
    expect(document.getElementById('account-panel').open).toBe(false)
  })

  it('shows logout failures without closing the panel', async () => {
    auth.logout.mockResolvedValue({ kind: 'network' })
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Sair' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/não foi possível conectar/i)
    expect(screen.getByRole('button', { name: 'Informações pessoais' })).toBeInTheDocument()
  })

  it('navigates to Meus pedidos from the panel', async () => {
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Meus pedidos' }))

    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/account/orders'))
    expect(document.getElementById('account-panel').open).toBe(false)
  })

  it('closes when the session stops being authenticated', async () => {
    const { rerender } = render(<Harness />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

    auth = { ...auth, status: 'anonymous', user: null }
    rerender(<Harness />)

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
    })
  })

  it('closes when the account changes', async () => {
    const { rerender } = render(<Harness />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

    auth = { ...auth, user: { ...auth.user, id: 2, email: 'bia@example.invalid' } }
    rerender(<Harness />)

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
    })
  })

  it('shows personal data inside the panel and goes back to the menu', async () => {
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Informações pessoais' }))

    const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
    expect(await within(dialog).findByRole('heading', { name: 'Dados para compra' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Revisar cadastro' })).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    expect(within(dialog).getByRole('button', { name: 'Informações pessoais' })).toBeInTheDocument()
  })

  it('shows the address book inside the panel', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Meus endereços' }))

    const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
    expect(await within(dialog).findByRole('heading', { name: 'Seus endereços' })).toBeInTheDocument()
    expect(within(dialog).getByText('Você ainda não tem endereços.')).toBeInTheDocument()
  })

  it('suggests a CEP inside the panel and saves the completed address', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    lookupPostalCode.mockResolvedValue({
      kind: 'ok',
      status: 200,
      postalCode: '01310100',
      street: 'Avenida Paulista',
      district: 'Bela Vista',
      city: 'São Paulo',
      state: 'SP',
    })
    createAddress.mockResolvedValue({ kind: 'ok', status: 201, address: { id: 1 } })
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Meus endereços' }))

    const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
    await within(dialog).findByText('Você ainda não tem endereços.')
    await user.click(within(dialog).getByRole('button', { name: 'Adicionar endereço' }))
    await user.type(within(dialog).getByLabelText('CEP'), '01310-100')

    expect(await within(dialog).findByText(/CEP encontrado/i)).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Logradouro')).toHaveValue('Avenida Paulista')
    expect(within(dialog).getByLabelText('Bairro')).toHaveValue('Bela Vista')
    expect(within(dialog).getByLabelText('Cidade')).toHaveValue('São Paulo')
    expect(within(dialog).getByLabelText('UF')).toHaveValue('SP')

    await user.type(within(dialog).getByLabelText('Número'), '100')
    await user.click(within(dialog).getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(createAddress).toHaveBeenCalledTimes(1))
    expect(createAddress).toHaveBeenCalledWith(
      expect.objectContaining({
        postal_code: '01310100',
        street: 'Avenida Paulista',
        number: '100',
        district: 'Bela Vista',
        city: 'São Paulo',
        state: 'SP',
      }),
      expect.any(Object),
    )
  })

  it('switches to personal data when addresses require a profile', async () => {
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Meus endereços' }))
    await user.click(await screen.findByRole('button', { name: 'Dados para compra' }))

    expect(await screen.findByRole('heading', { name: 'Dados para compra', level: 2 })).toBeInTheDocument()
    expect(screen.getByTestId('path')).toHaveTextContent('/')
  })

  it('closes instead of duplicating the page already open', async () => {
    render(<Harness initialPath="/account/addresses" />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Meus endereços' }))

    expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
    expect(screen.getByTestId('path')).toHaveTextContent('/account/addresses')
  })

  it('keeps the panel open while identity confirmation is showing', async () => {
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Informações pessoais' }))

    const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
    await user.type(within(dialog).getByLabelText('Nome completo'), 'Ana Exemplo')
    await user.type(within(dialog).getByLabelText('CPF'), '529.982.247-25')
    await user.type(within(dialog).getByLabelText('Telefone com DDD'), '(11) 91234-5678')
    await user.click(within(dialog).getByRole('button', { name: 'Revisar cadastro' }))

    expect(await screen.findByRole('dialog', { name: 'Confira seu cadastro' })).toBeInTheDocument()
    fireEvent.click(dialog, { clientX: 5, clientY: 5 })
    expect(screen.getByRole('dialog', { name: 'Minha conta' })).toBeInTheDocument()
  })

  it('closes when the matching page uses a trailing slash', async () => {
    render(<Harness initialPath="/account/addresses/" />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Meus endereços' }))

    expect(document.getElementById('account-panel').open).toBe(false)
    expect(screen.getByTestId('path')).toHaveTextContent('/account/addresses/')
  })

  it('closes when the route changes while open', async () => {
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'mudar rota' }))

    await waitFor(() => {
      expect(document.getElementById('account-panel').open).toBe(false)
    })
  })

  it('restores focus to the header control when the opener was not focused', async () => {
    render(<Harness defaultOpen />)
    const opener = screen.getByRole('button', { name: 'abrir conta' })

    await userEvent.setup().click(screen.getByRole('button', { name: 'Fechar' }))

    expect(opener).toHaveFocus()
  })

  it('keeps the menu inert while logout is pending', async () => {
    auth.logout.mockReturnValue(new Promise(() => {}))
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Sair' }))

    expect(await screen.findByRole('button', { name: 'Saindo…' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Informações pessoais' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Meus endereços' })).toBeDisabled()
  })

  it('shows the admin area only with a true confirmed capability', async () => {
    auth.capabilities = { can_access_admin: false }
    const { rerender } = render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    expect(screen.queryByRole('button', { name: 'Área administrativa' })).not.toBeInTheDocument()

    auth = { ...auth, capabilities: { can_access_admin: 'true' } }
    rerender(<Harness />)
    expect(screen.queryByRole('button', { name: 'Área administrativa' })).not.toBeInTheDocument()

    auth = { ...auth, capabilities: { can_access_admin: true } }
    rerender(<Harness />)
    expect(screen.getByRole('button', { name: 'Área administrativa' })).toBeInTheDocument()
  })

  it('closes the panel and navigates to management from the admin item', async () => {
    auth.capabilities = { can_access_admin: true }
    render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    await user.click(screen.getByRole('button', { name: 'Área administrativa' }))

    await waitFor(() => {
      expect(screen.getByTestId('path')).toHaveTextContent('/management')
    })
    expect(document.getElementById('account-panel').open).toBe(false)
  })

  it('removes the admin item after logout or account change', async () => {
    auth.capabilities = { can_access_admin: true }
    const { rerender } = render(<Harness />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'abrir conta' }))
    expect(screen.getByRole('button', { name: 'Área administrativa' })).toBeInTheDocument()

    auth = { ...auth, capabilities: { can_access_admin: false } }
    rerender(<Harness />)
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Área administrativa' })).not.toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: 'Informações pessoais' })).toBeInTheDocument()

    auth = { ...auth, status: 'anonymous', user: null, capabilities: null }
    rerender(<Harness />)
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Área administrativa' })).not.toBeInTheDocument()
    })
  })
})
