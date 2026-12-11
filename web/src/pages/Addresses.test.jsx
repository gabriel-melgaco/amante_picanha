import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Addresses from './Addresses.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/clients.js', () => ({
  createAddress: vi.fn(),
  fetchAddresses: vi.fn(),
  fetchClientProfile: vi.fn(),
  fetchReadiness: vi.fn(),
  updateAddress: vi.fn(),
}))

import {
  createAddress,
  fetchAddresses,
  fetchClientProfile,
  fetchReadiness,
  updateAddress,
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

const HOME = {
  id: 3,
  label: 'Casa',
  postal_code: '01310100',
  street: 'Avenida Exemplo',
  number: '1000',
  no_number: false,
  complement: '',
  district: 'Centro',
  city: 'São Paulo',
  state: 'SP',
  created_at: '2026-12-11T12:00:00+00:00',
  updated_at: '2026-12-11T12:00:00+00:00',
}

const WORK = {
  ...HOME,
  id: 4,
  label: 'Trabalho',
  street: 'Rua Dois',
  number: '',
  no_number: true,
  complement: 'Sala 2',
  district: 'Bela Vista',
  city: 'Campinas',
}

function listResponse(results, page = 1, hasMore = false) {
  return {
    kind: 'ok',
    status: 200,
    results,
    page,
    pageSize: 20,
    hasMore,
  }
}

function renderAddresses() {
  return render(
    <MemoryRouter initialEntries={['/account/addresses']}>
      <Routes>
        <Route path="/account/addresses" element={<Addresses />} />
        <Route path="/account/customer" element={<p>Tela de dados</p>} />
        <Route path="/account" element={<p>Minha conta</p>} />
        <Route path="/account/login" element={<p>Tela de entrar</p>} />
        <Route path="/" element={<p>Catálogo</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

async function openCreate(user) {
  await user.click(screen.getByRole('button', { name: 'Adicionar endereço' }))
  return screen.getByRole('heading', { name: 'Novo endereço' })
}

async function fillAddress(user, overrides = {}) {
  if (overrides.label !== undefined) await user.type(screen.getByLabelText('Rótulo (opcional)'), overrides.label)
  await user.type(screen.getByLabelText('CEP'), overrides.postalCode ?? '01310-100')
  await user.type(screen.getByLabelText('Logradouro'), overrides.street ?? 'Avenida Exemplo')
  if (overrides.noNumber) {
    await user.click(screen.getByLabelText('Sem número'))
  } else {
    await user.type(screen.getByLabelText('Número'), overrides.number ?? '1000')
  }
  if (overrides.complement) {
    await user.type(screen.getByLabelText('Complemento (opcional)'), overrides.complement)
  }
  await user.type(screen.getByLabelText('Bairro'), overrides.district ?? 'Centro')
  await user.type(screen.getByLabelText('Cidade'), overrides.city ?? 'São Paulo')
  await user.selectOptions(screen.getByLabelText('UF'), overrides.state ?? 'SP')
}

beforeEach(() => {
  vi.clearAllMocks()
  auth = {
    status: 'authenticated',
    user: {
      id: 1,
      email: 'ana@example.invalid',
      display_name: 'Ana Exemplo',
    },
    capabilities: {},
    verificationRequired: false,
    refresh: vi.fn().mockResolvedValue({ status: 'authenticated' }),
  }
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
  fetchAddresses.mockResolvedValue(listResponse([]))
  fetchReadiness.mockResolvedValue({
    kind: 'ok',
    status: 200,
    ready: true,
    missing: [],
  })
  createAddress.mockResolvedValue({ kind: 'ok', status: 201, address: WORK })
  updateAddress.mockResolvedValue({ kind: 'ok', status: 200, address: HOME })
})

describe('Addresses access and dependency', () => {
  it('offers login when the session is absent', () => {
    auth.status = 'anonymous'
    renderAddresses()

    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(fetchAddresses).not.toHaveBeenCalled()
  })

  it('explains the profile dependency and does not try to save into a missing profile', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: null })
    renderAddresses()

    expect(await screen.findByText(/Confirme seu cadastro comercial primeiro/i)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Dados para compra' }))
      .toHaveAttribute('href', '/account/customer')
    expect(fetchAddresses).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Adicionar endereço' })).not.toBeInTheDocument()
  })
})

describe('Addresses list', () => {
  it('uses real pagination and previous/next controls', async () => {
    const user = userEvent.setup()
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([WORK], 2, false))
    renderAddresses()

    expect(await screen.findByText(/Avenida Exemplo/)).toBeInTheDocument()
    expect(screen.getByText('Página 1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Próxima' }))

    expect(await screen.findByText(/Rua Dois/)).toBeInTheDocument()
    expect(screen.getByText('Página 2')).toBeInTheDocument()
    expect(fetchAddresses).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 2, pageSize: 20 }),
    )
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled()
  })

  it('shows the empty state without inventing a default address or deletion', async () => {
    renderAddresses()

    expect(await screen.findByText('Você ainda não tem endereços.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar endereço' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Excluir|Remover|Principal|definir principal/i })).not.toBeInTheDocument()
  })

  it('shows the persisted no-number address without a number', async () => {
    fetchAddresses.mockResolvedValue(listResponse([WORK]))
    renderAddresses()

    expect(await screen.findByText('Rua Dois, s/n — Sala 2')).toBeInTheDocument()
    expect(screen.getByText('Bela Vista · Campinas - SP')).toBeInTheDocument()
    expect(screen.getByText('CEP 01310-100')).toBeInTheDocument()
  })
})

describe('Addresses creation and editing', () => {
  it('creates an address manually with no number and no external CEP lookup', async () => {
    const user = userEvent.setup()
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([WORK]))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)

    expect(screen.queryByRole('button', { name: /Buscar CEP|Consultar CEP/i })).not.toBeInTheDocument()
    await fillAddress(user, {
      label: 'Trabalho',
      noNumber: true,
      complement: 'Sala 2',
      district: 'Bela Vista',
      city: 'Campinas',
    })
    expect(screen.getByLabelText('Número')).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(createAddress).toHaveBeenCalledTimes(1))
    expect(createAddress).toHaveBeenCalledWith(
      {
        label: 'Trabalho',
        postal_code: '01310100',
        street: 'Avenida Exemplo',
        number: '',
        no_number: true,
        complement: 'Sala 2',
        district: 'Bela Vista',
        city: 'Campinas',
        state: 'SP',
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(await screen.findByText('Endereço adicionado.')).toBeInTheDocument()
    expect(await screen.findByText('Rua Dois, s/n — Sala 2')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Excluir|Remover|Principal/i })).not.toBeInTheDocument()
  })

  it('edits only the changed fields and reloads the list', async () => {
    const user = userEvent.setup()
    const updated = { ...HOME, city: 'Campinas' }
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME]))
      .mockResolvedValueOnce(listResponse([updated]))
    updateAddress.mockResolvedValue({ kind: 'ok', status: 200, address: updated })
    renderAddresses()
    await screen.findByText(/Avenida Exemplo/)

    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Cidade')).toHaveValue('São Paulo')
    expect(screen.getByLabelText('UF')).toHaveValue('SP')

    const city = screen.getByLabelText('Cidade')
    await user.clear(city)
    await user.type(city, 'Campinas')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(updateAddress).toHaveBeenCalledTimes(1))
    expect(updateAddress).toHaveBeenCalledWith(
      3,
      { city: 'Campinas' },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(await screen.findByText('Endereço atualizado.')).toBeInTheDocument()
    expect(fetchAddresses).toHaveBeenCalledTimes(2)
  })

  it('reloads the list after an edit conflict and asks the user to review it', async () => {
    const user = userEvent.setup()
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME]))
      .mockResolvedValueOnce(listResponse([{ ...HOME, city: 'Campinas' }]))
    updateAddress.mockResolvedValue({ kind: 'conflict', status: 409 })
    renderAddresses()
    await screen.findByText(/Avenida Exemplo/)

    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    const city = screen.getByLabelText('Cidade')
    await user.clear(city)
    await user.type(city, 'Campinas')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/Os dados do endereço mudaram/i)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Editar endereço' })).not.toBeInTheDocument()
    expect(fetchAddresses).toHaveBeenCalledTimes(2)
    expect(await screen.findByText('Centro · Campinas - SP')).toBeInTheDocument()
  })

  it('validates the manual address before calling the API', async () => {
    const user = userEvent.setup()
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)

    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText('Informe o CEP.')).toBeInTheDocument()
    expect(screen.getByText('Informe o logradouro.')).toBeInTheDocument()
    expect(screen.getByText('Informe o número ou marque “Sem número”.')).toBeInTheDocument()
    expect(screen.getByLabelText('CEP')).toHaveFocus()
    expect(createAddress).not.toHaveBeenCalled()
  })

  it('cancels without writing and returns focus to the list heading', async () => {
    const user = userEvent.setup()
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('CEP'), '01310-100')

    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(screen.queryByRole('heading', { name: 'Novo endereço' })).not.toBeInTheDocument()
    expect(createAddress).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { name: 'Seus endereços' })).toHaveFocus()
  })

  it('clears the number error when Sem número is selected', async () => {
    const user = userEvent.setup()
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText('Informe o número ou marque “Sem número”.')).toBeInTheDocument()
    await user.click(screen.getByLabelText('Sem número', { exact: true }))

    expect(screen.queryByText('Informe o número ou marque “Sem número”.')).not.toBeInTheDocument()
  })

  it('renders known server address errors and a general message', async () => {
    const user = userEvent.setup()
    createAddress.mockResolvedValue({
      kind: 'validation',
      status: 400,
      fields: {
        postal_code: ['CEP inválido no servidor.'],
        non_field_errors: ['Campo desconhecido.'],
      },
    })
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText('CEP inválido no servidor.')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Campo desconhecido.')
    expect(screen.getByLabelText('CEP', { exact: true })).toHaveFocus()
    expect(createAddress).toHaveBeenCalledTimes(1)
  })
})

describe('Addresses failures and session safety', () => {
  it('treats an uncertain create as pending, reloads the list, and never retries automatically', async () => {
    const user = userEvent.setup()
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([]))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/Não foi possível confirmar se o endereço foi salvo/i))
      .toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
    expect(fetchAddresses).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('button', { name: /Tentar novamente|Repetir/i })).not.toBeInTheDocument()
  })

  it('shows a safe error for a disabled service without losing the page', async () => {
    const user = userEvent.setup()
    createAddress.mockResolvedValue({ kind: 'disabled', status: 503 })
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/serviço de cadastro está indisponível/i)
    expect(screen.getByRole('heading', { name: 'Novo endereço' })).toBeInTheDocument()
  })

  it('reloads the profile state when the list reports an expired session', async () => {
    fetchAddresses.mockResolvedValue({ kind: 'anonymous', status: 401 })
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
      .mockResolvedValueOnce({ kind: 'anonymous', status: 401 })
    renderAddresses()

    expect(await screen.findByRole('link', { name: 'Entrar' })).toBeInTheDocument()
    expect(screen.queryByText('Avenida Exemplo')).not.toBeInTheDocument()
  })

  it('does not keep the previous account addresses after a session switch', async () => {
    fetchAddresses.mockResolvedValue(listResponse([
      { ...HOME, street: 'Rua da Conta Anterior' },
    ]))
    const view = renderAddresses()
    expect(await screen.findByText(/Rua da Conta Anterior/)).toBeInTheDocument()

    auth = {
      ...auth,
      user: { id: 2, email: 'bia@example.invalid', display_name: 'Bia' },
    }
    fetchClientProfile.mockResolvedValue({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, id: 9, full_name: 'Bia' },
    })
    fetchAddresses.mockResolvedValue(listResponse([
      { ...HOME, id: 8, street: 'Rua da Conta Nova' },
    ]))

    view.rerender(
      <MemoryRouter initialEntries={['/account/addresses']}>
        <Routes>
          <Route path="/account/addresses" element={<Addresses />} />
          <Route path="/account/login" element={<p>Tela de entrar</p>} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText(/Rua da Conta Nova/)).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByText(/Rua da Conta Anterior/)).not.toBeInTheDocument()
    })
  })
})
