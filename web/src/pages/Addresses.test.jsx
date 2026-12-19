import { StrictMode } from 'react'
import { useState } from 'react'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Addresses, { AddressBook } from './Addresses.jsx'
import { CLIENTS_CHANGED_EVENT } from '../lib/clientEvents.js'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/clients.js', () => ({
  createAddress: vi.fn(),
  fetchAddress: vi.fn(),
  fetchAddresses: vi.fn(),
  fetchClientProfile: vi.fn(),
  fetchReadiness: vi.fn(),
  lookupPostalCode: vi.fn(),
  updateAddress: vi.fn(),
}))

import {
  createAddress,
  fetchAddress,
  fetchAddresses,
  fetchClientProfile,
  fetchReadiness,
  lookupPostalCode,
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

const OTHER = {
  ...HOME,
  id: 9,
  label: 'Outro',
  street: 'Rua B',
  number: '900',
  no_number: false,
  district: 'Bairro B',
  city: 'Santos',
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

function renderAddresses(props = {}) {
  return render(
    <MemoryRouter initialEntries={['/account/addresses']}>
      <Routes>
        <Route path="/account/addresses" element={<Addresses {...props} />} />
        <Route path="/account/customer" element={<p>Tela de dados</p>} />
        <Route path="/account" element={<p>Minha conta</p>} />
        <Route path="/account/login" element={<p>Tela de entrar</p>} />
        <Route path="/" element={<p>Catálogo</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

function renderBook(props = {}) {
  const onNotice = vi.fn()
  const onReload = vi.fn()
  const result = render(
    <AddressBook
      profile={PROFILE}
      onNotice={onNotice}
      onReload={onReload}
      {...props}
    />,
  )
  return { ...result, onNotice, onReload }
}

const noop = () => {}

function SelectableBook({ onSelect }) {
  const [selectedId, setSelectedId] = useState(null)
  return (
    <AddressBook
      profile={PROFILE}
      onNotice={noop}
      onReload={noop}
      selectable
      selectedId={selectedId}
      onSelect={address => {
        setSelectedId(address.id)
        onSelect(address)
      }}
    />
  )
}

async function openCreate(user) {
  await user.click(screen.getByRole('button', { name: 'Adicionar endereço' }))
  return screen.getByRole('heading', { name: 'Novo endereço' })
}

async function fillAddress(user, overrides = {}) {
  if (overrides.label !== undefined) await user.type(screen.getByLabelText('Rótulo (opcional)'), overrides.label)
  const postalCode = overrides.postalCode ?? '01310-100'
  if (postalCode) await user.type(screen.getByLabelText('CEP'), postalCode)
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
  vi.resetAllMocks()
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
  fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: HOME })
  lookupPostalCode.mockResolvedValue({ kind: 'unavailable', status: 503 })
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
  it('creates an address manually with no number while the CEP lookup is unavailable', async () => {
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
    expect(await screen.findByText(/Não foi possível consultar o CEP agora/i))
      .toBeInTheDocument()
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

  it('does not send two POSTs on a repeated save click', async () => {
    const user = userEvent.setup()
    let resolveCreate
    createAddress.mockReturnValue(new Promise(done => { resolveCreate = done }))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    const save = screen.getByRole('button', { name: 'Salvar endereço' })

    fireEvent.click(save)
    fireEvent.click(save)

    expect(createAddress).toHaveBeenCalledTimes(1)
    resolveCreate({ kind: 'ok', status: 201, address: WORK })
    expect(await screen.findByText('Endereço adicionado.')).toBeInTheDocument()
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
  it('recovers an off-page created address without resending the POST', async () => {
    const user = userEvent.setup()
    const created = { ...WORK, id: 21, street: 'Avenida Exemplo' }
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([created], 2, false))
    renderAddresses()
    await screen.findByText(/Avenida Exemplo/)
    await openCreate(user)
    await fillAddress(user, {
      label: 'Trabalho',
      noNumber: true,
      complement: 'Sala 2',
      district: 'Bela Vista',
      city: 'Campinas',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/Ainda não encontramos um endereço com todos os dados enviados/i))
      .toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Adicionar endereço' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Verificar próxima página' }))

    expect(await screen.findByText(/Encontramos um endereço com os mesmos dados enviados/i))
      .toBeInTheDocument()
    expect(screen.getByText('Avenida Exemplo, s/n — Sala 2')).toBeInTheDocument()
    expect(screen.getByText(/não comprova que este envio criou o registro/i)).toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
    expect(fetchAddresses).toHaveBeenNthCalledWith(2, expect.objectContaining({ page: 1, pageSize: 20 }))
    expect(fetchAddresses).toHaveBeenNthCalledWith(3, expect.objectContaining({ page: 2, pageSize: 20 }))

    await user.click(screen.getByRole('button', { name: 'Encerrar verificação' }))

    expect(await screen.findByText(/pode ter gravado ou alterado um endereço/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar endereço' })).toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
  })

  it('ends a create verification without claiming failure or retrying the POST', async () => {
    const user = userEvent.setup()
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/A ausência não prova que o envio pendente não será gravado/i))
      .toBeInTheDocument()
    expect(screen.queryByText(/não foi salvo/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Adicionar endereço' })).not.toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Encerrar verificação' }))

    expect(await screen.findByText(/pode ter gravado ou alterado um endereço/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar endereço' })).toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
  })

  it('clears a previous success notice when a later save becomes uncertain', async () => {
    const user = userEvent.setup()
    createAddress
      .mockResolvedValueOnce({ kind: 'ok', status: 201, address: WORK })
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([WORK]))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')

    await openCreate(user)
    await fillAddress(user, {
      label: 'Trabalho',
      noNumber: true,
      complement: 'Sala 2',
      district: 'Bela Vista',
      city: 'Campinas',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))
    expect(await screen.findByText('Endereço adicionado.')).toBeInTheDocument()

    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/A ausência não prova que o envio pendente não será gravado/i))
      .toBeInTheDocument()
    expect(screen.queryByText('Endereço adicionado.')).not.toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(2)
  })

  it('does not treat a preexisting identical address as proof that the POST succeeded', async () => {
    const user = userEvent.setup()
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([HOME]))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user, { label: 'Casa' })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/Encontramos um endereço com os mesmos dados enviados/i))
      .toBeInTheDocument()
    expect(screen.getByText(/pode ser um endereço que já existia/i)).toBeInTheDocument()
    expect(screen.getByText('Avenida Exemplo, 1000')).toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Adicionar endereço' })).not.toBeInTheDocument()
  })

  it('rejects a candidate that differs in a single normalized field', async () => {
    const user = userEvent.setup()
    const nearMatch = { ...WORK, id: 22, street: 'Avenida Exemplo', complement: 'Apto 99' }
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([nearMatch]))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user, {
      label: 'Trabalho',
      noNumber: true,
      complement: 'Sala 2',
      district: 'Bela Vista',
      city: 'Campinas',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/A ausência não prova que o envio pendente não será gravado/i))
      .toBeInTheDocument()
    expect(screen.queryByText(/Encontramos um endereço com os mesmos dados enviados/i))
      .not.toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
  })

  it('shows a retry when an intermediate recovery page fails', async () => {
    const user = userEvent.setup()
    const created = { ...WORK, id: 21, street: 'Avenida Exemplo' }
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce(listResponse([created], 2, false))
    renderAddresses()
    await screen.findByText(/Avenida Exemplo/)
    await openCreate(user)
    await fillAddress(user, {
      label: 'Trabalho',
      noNumber: true,
      complement: 'Sala 2',
      district: 'Bela Vista',
      city: 'Campinas',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))
    await screen.findByText(/Ainda não encontramos um endereço com todos os dados enviados/i)

    await user.click(screen.getByRole('button', { name: 'Verificar próxima página' }))

    expect(await screen.findByText(/Não foi possível concluir a consulta/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tentar consulta novamente' })).toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
    expect(fetchAddresses).toHaveBeenNthCalledWith(3, expect.objectContaining({ page: 2, pageSize: 20 }))

    await user.click(screen.getByRole('button', { name: 'Tentar consulta novamente' }))

    expect(await screen.findByText(/Encontramos um endereço com os mesmos dados enviados/i))
      .toBeInTheDocument()
    expect(screen.getByText('Avenida Exemplo, s/n — Sala 2')).toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)
    expect(fetchAddresses).toHaveBeenNthCalledWith(4, expect.objectContaining({ page: 2, pageSize: 20 }))
  })

  it('reads an off-page edited address by id before presenting it again', async () => {
    const user = userEvent.setup()
    const recovered = { ...WORK, city: 'Santos' }
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([WORK], 2, false))
    updateAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: recovered })
    renderAddresses()
    await screen.findByText(/Avenida Exemplo/)

    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    await screen.findByText(/Rua Dois/)
    await user.click(screen.getByRole('button', { name: 'Editar endereço Trabalho' }))
    const city = screen.getByLabelText('Cidade')
    await user.clear(city)
    await user.type(city, 'Santos')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/A consulta mostra o estado persistido do endereço/i))
      .toBeInTheDocument()
    expect(fetchAddress).toHaveBeenCalledWith(
      4,
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(screen.getByText('Bela Vista · Santos - SP')).toBeInTheDocument()
    expect(updateAddress).toHaveBeenCalledTimes(1)
    expect(updateAddress).toHaveBeenCalledWith(4, { city: 'Santos' }, expect.any(Object))

    await user.click(screen.getByRole('button', { name: 'Editar novamente' }))

    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Cidade')).toHaveValue('Santos')
    expect(updateAddress).toHaveBeenCalledTimes(1)
  })

  it('drops a recovery response from the previous account', async () => {
    const user = userEvent.setup()
    let resolveRecovery
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(new Promise(done => { resolveRecovery = done }))
    const view = renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))
    expect(await screen.findByText(/Consultando os endereços/i)).toBeInTheDocument()

    auth = {
      ...auth,
      user: { id: 2, email: 'bia@example.invalid', display_name: 'Bia' },
    }
    fetchClientProfile.mockResolvedValue({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, id: 9, full_name: 'Bia' },
    })
    fetchAddresses.mockResolvedValueOnce(listResponse([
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

    resolveRecovery(listResponse([HOME], 1, false))

    await waitFor(() => {
      expect(screen.queryByText(/Encontramos um endereço com os mesmos dados enviados/i))
        .not.toBeInTheDocument()
    })
    expect(screen.queryByText(/Avenida Exemplo, 1000/)).not.toBeInTheDocument()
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

  it('keeps an uncertain create when the recovery read is temporarily disabled', async () => {
    const user = userEvent.setup()
    let resolveProfile
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce({ kind: 'disabled', status: 503 })
      .mockResolvedValueOnce(listResponse([]))
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
      .mockReturnValueOnce(new Promise(done => { resolveProfile = done }))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/Não foi possível concluir a consulta/i)).toBeInTheDocument()
    expect(fetchClientProfile).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Adicionar endereço' })).not.toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Tentar consulta novamente' }))

    expect(await screen.findByText(/A ausência não prova que o envio pendente não será gravado/i))
      .toBeInTheDocument()
    expect(fetchClientProfile).toHaveBeenCalledTimes(1)
    expect(createAddress).toHaveBeenCalledTimes(1)
    resolveProfile?.({ kind: 'ok', status: 200, profile: PROFILE })
  })

  it('keeps an uncertain edit and retries the same resource when the recovery read is disabled', async () => {
    const user = userEvent.setup()
    let resolveProfile
    const recovered = { ...WORK, city: 'Santos' }
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([WORK], 2, false))
    updateAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddress
      .mockResolvedValueOnce({ kind: 'disabled', status: 503 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, address: recovered })
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
      .mockReturnValueOnce(new Promise(done => { resolveProfile = done }))
    renderAddresses()
    await screen.findByText(/Avenida Exemplo/)
    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    await screen.findByText(/Rua Dois/)
    await user.click(screen.getByRole('button', { name: 'Editar endereço Trabalho' }))
    const city = screen.getByLabelText('Cidade')
    await user.clear(city)
    await user.type(city, 'Santos')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText(/Não foi possível concluir a consulta/i)).toBeInTheDocument()
    expect(fetchClientProfile).toHaveBeenCalledTimes(1)
    expect(fetchAddress).toHaveBeenCalledTimes(1)
    expect(fetchAddress).toHaveBeenLastCalledWith(4, expect.any(Object))
    expect(updateAddress).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Adicionar endereço' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Tentar consulta novamente' }))

    expect(await screen.findByText(/A consulta mostra o estado persistido do endereço/i))
      .toBeInTheDocument()
    expect(screen.getByText('Bela Vista · Santos - SP')).toBeInTheDocument()
    expect(fetchAddress).toHaveBeenCalledTimes(2)
    expect(fetchAddress).toHaveBeenLastCalledWith(4, expect.any(Object))
    expect(fetchClientProfile).toHaveBeenCalledTimes(1)
    expect(updateAddress).toHaveBeenCalledTimes(1)
    resolveProfile?.({ kind: 'ok', status: 200, profile: PROFILE })
  })

  it('continues past a candidate, retains it on a page error, and shows both by id', async () => {
    const user = userEvent.setup()
    const oldCandidate = { ...HOME, id: 22, label: '' }
    const newCandidate = { ...HOME, id: 23, label: '' }
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([oldCandidate], 1, true))
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce(listResponse([newCandidate], 2, false))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    const recovery = document.getElementById('address-recovery-title').closest('section')
    expect(await within(recovery).findByText('Avenida Exemplo, 1000')).toBeInTheDocument()
    expect(within(recovery).getByRole('button', { name: 'Verificar próxima página' })).toBeInTheDocument()
    expect(createAddress).toHaveBeenCalledTimes(1)

    await user.click(within(recovery).getByRole('button', { name: 'Verificar próxima página' }))

    expect(await screen.findByText(/Não foi possível concluir a consulta/i)).toBeInTheDocument()
    expect(within(recovery).getByText('Avenida Exemplo, 1000')).toBeInTheDocument()
    expect(within(recovery).queryByRole('button', { name: 'Verificar próxima página' }))
      .not.toBeInTheDocument()
    expect(fetchAddresses).toHaveBeenNthCalledWith(3, expect.objectContaining({ page: 2 }))

    await user.click(within(recovery).getByRole('button', { name: 'Tentar consulta novamente' }))

    await waitFor(() => {
      expect(within(recovery).getAllByText('Avenida Exemplo, 1000')).toHaveLength(2)
    })
    const ids = [...recovery.querySelectorAll('li[data-address-id]')]
      .map(item => item.getAttribute('data-address-id'))
    expect(ids).toEqual(['22', '23'])
    expect(fetchAddresses).toHaveBeenNthCalledWith(4, expect.objectContaining({ page: 2 }))
    expect(createAddress).toHaveBeenCalledTimes(1)
  })

  it('restarts a candidate verification explicitly and replaces old results', async () => {
    const user = userEvent.setup()
    const oldCandidate = { ...HOME, id: 22, label: '' }
    const newCandidate = { ...HOME, id: 23, label: '' }
    const refreshedCandidate = { ...HOME, id: 24, label: '' }
    let resolveRestart
    createAddress.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([oldCandidate], 1, true))
      .mockResolvedValueOnce(listResponse([newCandidate], 2, false))
      .mockReturnValueOnce(new Promise(done => { resolveRestart = done }))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await fillAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    const recovery = document.getElementById('address-recovery-title').closest('section')
    expect(await within(recovery).findByText('Avenida Exemplo, 1000')).toBeInTheDocument()
    await user.click(within(recovery).getByRole('button', { name: 'Verificar próxima página' }))
    await waitFor(() => {
      expect(within(recovery).getAllByText('Avenida Exemplo, 1000')).toHaveLength(2)
    })

    await user.click(within(recovery).getByRole('button', { name: 'Verificar novamente' }))

    expect(await within(recovery).findByText('Consultando os endereços…')).toBeInTheDocument()
    expect(within(recovery).queryByText('Avenida Exemplo, 1000')).not.toBeInTheDocument()
    expect(fetchAddresses).toHaveBeenCalledTimes(4)

    resolveRestart(listResponse([refreshedCandidate], 1, false))

    await waitFor(() => {
      expect(within(recovery).getAllByText('Avenida Exemplo, 1000')).toHaveLength(1)
    })
    expect(recovery.querySelectorAll('li[data-address-id]')).toHaveLength(1)
    expect(recovery.querySelector('li[data-address-id]').getAttribute('data-address-id')).toBe('24')
    expect(createAddress).toHaveBeenCalledTimes(1)
  })
})

const SUGGESTION = {
  kind: 'ok',
  status: 200,
  postalCode: '01310100',
  street: 'Avenida Paulista',
  district: 'Bela Vista',
  city: 'São Paulo',
  state: 'SP',
}

describe('Addresses postal code lookup', () => {
  it('debounces, does not repeat on focus or blur, and shows progress', async () => {
    const user = userEvent.setup()
    let resolveLookup
    lookupPostalCode.mockReturnValue(new Promise(done => { resolveLookup = done }))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)

    await user.type(screen.getByLabelText('CEP'), '01310-100')

    expect(await screen.findByText('Consultando CEP…')).toBeInTheDocument()
    expect(screen.getByText('Consultando CEP…').closest('[aria-live]'))
      .toHaveAttribute('aria-live', 'polite')
    expect(lookupPostalCode).toHaveBeenCalledTimes(1)
    expect(lookupPostalCode).toHaveBeenCalledWith(
      '01310100',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )

    fireEvent.focus(screen.getByLabelText('CEP'))
    fireEvent.blur(screen.getByLabelText('CEP'))
    fireEvent.change(screen.getByLabelText('CEP'), { target: { value: '01310-100' } })
    await new Promise(resolve => setTimeout(resolve, 500))

    expect(lookupPostalCode).toHaveBeenCalledTimes(1)
    resolveLookup(SUGGESTION)
  })

  it('performs a single lookup under StrictMode', async () => {
    const user = userEvent.setup()
    lookupPostalCode.mockResolvedValue(SUGGESTION)
    render(
      <StrictMode>
        <MemoryRouter initialEntries={['/account/addresses']}>
          <Routes>
            <Route path="/account/addresses" element={<Addresses />} />
          </Routes>
        </MemoryRouter>
      </StrictMode>,
    )
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('CEP'), '01310-100')

    expect(await screen.findByText(/CEP encontrado/i)).toBeInTheDocument()
    expect(lookupPostalCode).toHaveBeenCalledTimes(1)
  })

  it('autofills empty suggestion fields and preserves number and complement', async () => {
    const user = userEvent.setup()
    lookupPostalCode.mockResolvedValue(SUGGESTION)
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)

    await user.type(screen.getByLabelText('Número'), '99')
    await user.type(screen.getByLabelText('Complemento (opcional)'), 'Apto 1')
    await user.type(screen.getByLabelText('CEP'), '01310-100')

    expect(await screen.findByText(/CEP encontrado/i)).toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Avenida Paulista')
    expect(screen.getByLabelText('Bairro')).toHaveValue('Bela Vista')
    expect(screen.getByLabelText('Cidade')).toHaveValue('São Paulo')
    expect(screen.getByLabelText('UF')).toHaveValue('SP')
    expect(screen.getByLabelText('Número')).toHaveValue('99')
    expect(screen.getByLabelText('Complemento (opcional)')).toHaveValue('Apto 1')
    expect(createAddress).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(createAddress).toHaveBeenCalledTimes(1))
    expect(createAddress).toHaveBeenCalledWith(
      expect.objectContaining({
        postal_code: '01310100',
        street: 'Avenida Paulista',
        number: '99',
        complement: 'Apto 1',
        district: 'Bela Vista',
        city: 'São Paulo',
        state: 'SP',
      }),
      expect.any(Object),
    )
  })

  it('allows manual completion when the provider returns only part of the address', async () => {
    const user = userEvent.setup()
    lookupPostalCode.mockResolvedValue({
      ...SUGGESTION,
      street: '',
      district: '',
    })
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('CEP'), '01310-100')

    expect(await screen.findByText(/sem logradouro ou bairro/i)).toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('')
    expect(screen.getByLabelText('Bairro')).toHaveValue('')
    expect(screen.getByLabelText('Cidade')).toHaveValue('São Paulo')
    expect(screen.getByLabelText('UF')).toHaveValue('SP')

    await user.type(screen.getByLabelText('Logradouro'), 'Rua Manual')
    await user.type(screen.getByLabelText('Número'), '10')
    await user.type(screen.getByLabelText('Bairro'), 'Centro')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(createAddress).toHaveBeenCalledTimes(1))
    expect(createAddress).toHaveBeenCalledWith(
      expect.objectContaining({
        street: 'Rua Manual',
        district: 'Centro',
        city: 'São Paulo',
        state: 'SP',
      }),
      expect.any(Object),
    )
  })

  it.each([
    [
      { kind: 'not_found', status: 404 },
      /CEP não encontrado/i,
    ],
    [
      { kind: 'rate_limited', status: 429 },
      /Muitas consultas de CEP/i,
    ],
    [
      { kind: 'timeout', status: 0 },
      /demorou demais/i,
    ],
    [
      { kind: 'unavailable', status: 503, code: 'postal_lookup_unavailable' },
      /Não foi possível consultar o CEP agora/i,
    ],
  ])('keeps the form usable after %o', async (failure, message) => {
    const user = userEvent.setup()
    lookupPostalCode.mockResolvedValue(failure)
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('CEP'), '01310-100')

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Novo endereço' })).toBeInTheDocument()
    expect(fetchClientProfile).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('Verificação pendente')).not.toBeInTheDocument()

    await fillAddress(user, {
      postalCode: '',
      street: 'Rua Manual',
      number: '10',
      district: 'Centro',
      city: 'São Paulo',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(createAddress).toHaveBeenCalledTimes(1))
    expect(fetchClientProfile).toHaveBeenCalledTimes(1)
  })

  it('does not call the provider while the CEP is incomplete or invalid', async () => {
    const user = userEvent.setup()
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)

    await user.type(screen.getByLabelText('CEP'), '0131010')
    await new Promise(resolve => setTimeout(resolve, 500))
    expect(lookupPostalCode).not.toHaveBeenCalled()

    await user.type(screen.getByLabelText('CEP'), 'a')
    await new Promise(resolve => setTimeout(resolve, 500))
    expect(lookupPostalCode).not.toHaveBeenCalled()
  })

  it('never lets a slow response for CEP A change the form for CEP B', async () => {
    const user = userEvent.setup()
    let resolveA
    let resolveB
    lookupPostalCode.mockImplementation(postalCode => {
      if (postalCode === '01001000') {
        return new Promise(done => { resolveA = done })
      }
      return new Promise(done => { resolveB = done })
    })
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)

    await user.type(screen.getByLabelText('CEP'), '01001-000')
    await waitFor(() => expect(lookupPostalCode).toHaveBeenCalledWith(
      '01001000',
      expect.any(Object),
    ))
    await user.clear(screen.getByLabelText('CEP'))
    await user.type(screen.getByLabelText('CEP'), '02002-000')
    await waitFor(() => expect(lookupPostalCode).toHaveBeenCalledWith(
      '02002000',
      expect.any(Object),
    ))

    resolveA({
      ...SUGGESTION,
      postalCode: '01001000',
      street: 'Rua A',
      district: 'Bairro A',
      city: 'Cidade A',
    })
    await waitFor(() => {
      expect(screen.getByLabelText('Logradouro')).toHaveValue('')
    })

    resolveB({
      ...SUGGESTION,
      postalCode: '02002000',
      street: 'Rua B',
      district: 'Bairro B',
      city: 'Cidade B',
    })
    expect(await screen.findByText(/CEP encontrado/i)).toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Rua B')
    expect(screen.getByLabelText('Bairro')).toHaveValue('Bairro B')
    expect(screen.getByLabelText('Cidade')).toHaveValue('Cidade B')
  })

  it('preserves a field typed during the lookup and applies the current suggestion only on demand', async () => {
    const user = userEvent.setup()
    let resolveLookup
    lookupPostalCode.mockReturnValue(new Promise(done => { resolveLookup = done }))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await screen.findByText('Consultando CEP…')

    await user.type(screen.getByLabelText('Logradouro'), 'Minha Rua')
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Minha Rua')
    resolveLookup(SUGGESTION)

    expect(await screen.findByText(/Alguns campos já preenchidos foram preservados/i))
      .toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Minha Rua')
    expect(screen.getByLabelText('Bairro')).toHaveValue('Bela Vista')
    expect(screen.getByLabelText('Cidade')).toHaveValue('São Paulo')
    expect(screen.getByRole('button', { name: 'Aplicar sugestão' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Aplicar sugestão' }))

    expect(await screen.findByText(/Sugestão aplicada/i)).toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Avenida Paulista')
    expect(screen.queryByRole('button', { name: 'Aplicar sugestão' })).not.toBeInTheDocument()
  })

  it('does not overwrite an edited address and requires an explicit apply', async () => {
    const user = userEvent.setup()
    lookupPostalCode.mockResolvedValue({
      ...SUGGESTION,
      postalCode: '02002000',
      street: 'Rua Nova',
      district: 'Centro Novo',
      city: 'Campinas',
    })
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderAddresses()
    await screen.findByText(/Avenida Exemplo/)
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))

    const cep = screen.getByLabelText('CEP')
    await user.clear(cep)
    await user.type(cep, '02002-000')

    expect(await screen.findByText(/Alguns campos já preenchidos foram preservados/i))
      .toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Avenida Exemplo')
    expect(screen.getByLabelText('Cidade')).toHaveValue('São Paulo')
    expect(screen.getByLabelText('Número')).toHaveValue('1000')

    await user.click(screen.getByRole('button', { name: 'Aplicar sugestão' }))

    expect(screen.getByLabelText('Logradouro')).toHaveValue('Rua Nova')
    expect(screen.getByLabelText('Cidade')).toHaveValue('Campinas')
    expect(screen.getByLabelText('Número')).toHaveValue('1000')
  })

  it('drops an obsolete suggestion when the CEP changes', async () => {
    const user = userEvent.setup()
    lookupPostalCode
      .mockResolvedValueOnce(SUGGESTION)
      .mockResolvedValueOnce({ kind: 'not_found', status: 404 })
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('Logradouro'), 'Minha Rua')
    await user.type(screen.getByLabelText('CEP'), '01310-100')

    expect(await screen.findByRole('button', { name: 'Aplicar sugestão' })).toBeInTheDocument()

    const cep = screen.getByLabelText('CEP')
    await user.clear(cep)
    await user.type(cep, '02002-000')

    expect(screen.queryByRole('button', { name: 'Aplicar sugestão' })).not.toBeInTheDocument()
    expect(await screen.findByText(/CEP não encontrado/i)).toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Minha Rua')
  })

  it('cancels a pending lookup when saving and ignores the late response', async () => {
    const user = userEvent.setup()
    let resolveLookup
    lookupPostalCode.mockReturnValue(new Promise(done => { resolveLookup = done }))
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValueOnce(listResponse([WORK]))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await screen.findByText('Consultando CEP…')

    await fillAddress(user, {
      postalCode: '',
      street: 'Rua Manual',
      number: '10',
      district: 'Centro',
      city: 'São Paulo',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(createAddress).toHaveBeenCalledTimes(1))
    expect(createAddress).toHaveBeenCalledWith(
      expect.objectContaining({ street: 'Rua Manual', number: '10' }),
      expect.any(Object),
    )
    resolveLookup(SUGGESTION)
    await screen.findByText('Endereço adicionado.')
    expect(screen.queryByText('Avenida Paulista')).not.toBeInTheDocument()
  })

  it('cancels a pending lookup when the form is cancelled', async () => {
    const user = userEvent.setup()
    let resolveLookup
    lookupPostalCode.mockReturnValue(new Promise(done => { resolveLookup = done }))
    renderAddresses()
    await screen.findByText('Você ainda não tem endereços.')
    await openCreate(user)
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await screen.findByText('Consultando CEP…')

    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    resolveLookup(SUGGESTION)

    expect(screen.queryByRole('heading', { name: 'Novo endereço' })).not.toBeInTheDocument()
    expect(createAddress).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { name: 'Seus endereços' })).toHaveFocus()
  })
})

describe('Addresses embedded', () => {
  it('asks the panel to open customer data instead of navigating', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: null })
    const onOpenCustomer = vi.fn()
    renderAddresses({ embedded: true, onOpenCustomer })

    const button = await screen.findByRole('button', { name: 'Dados para compra' })
    await userEvent.setup().click(button)

    expect(onOpenCustomer).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('link', { name: 'Dados para compra' })).not.toBeInTheDocument()
  })
})

describe('AddressBook reusable contract', () => {
  it('does not render selection controls by default', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderBook()

    await screen.findByText(/Avenida Exemplo/)
    expect(screen.queryByRole('button', { name: /Selecionar endereço/ })).not.toBeInTheDocument()
  })

  it('selects only after an explicit click and keeps the selection across pages', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([WORK], 2, false))
    render(<SelectableBook onSelect={onSelect} />)

    await screen.findByText(/Avenida Exemplo/)
    expect(onSelect).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    await screen.findByRole('button', { name: 'Selecionar endereço Trabalho' })
    expect(onSelect).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Selecionar endereço Trabalho' }))
    expect(onSelect).toHaveBeenCalledWith(WORK)
    expect(
      screen.getByRole('button', { name: 'Selecionar endereço Trabalho' }),
    ).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows a check icon and selected card styling after choosing an address', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME, WORK]))
    render(<SelectableBook onSelect={vi.fn()} />)

    const button = await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    expect(button.querySelector('svg')).not.toBeNull()
    await user.click(button)

    const selected = screen.getByRole('button', { name: 'Selecionar endereço Casa' })
    expect(selected).toHaveAttribute('aria-pressed', 'true')
    expect(selected).toHaveClass('is-selected')
    expect(selected.querySelector('svg')).not.toBeNull()
    expect(selected.closest('li')).toHaveClass('is-selected')
  })

  it('opens an edit request for an address outside the current page', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: WORK })
    renderBook({ editRequest: { id: WORK.id, nonce: 1 } })

    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(fetchAddress).toHaveBeenCalledWith(WORK.id, expect.anything())
    expect(screen.getByDisplayValue('Rua Dois')).toBeInTheDocument()
    expect(screen.getByDisplayValue('Bela Vista')).toBeInTheDocument()
  })

  it('does not abort an edit request when the list finishes loading first', async () => {
    let resolveList
    let resolveAddress
    fetchAddresses.mockReturnValue(new Promise(resolve => { resolveList = resolve }))
    fetchAddress.mockReturnValue(new Promise(resolve => { resolveAddress = resolve }))
    renderBook({ editRequest: { id: WORK.id, nonce: 1 } })

    await waitFor(() => expect(fetchAddress).toHaveBeenCalled())
    await act(async () => {
      resolveList(listResponse([HOME]))
    })
    await act(async () => {
      resolveAddress({ kind: 'ok', status: 200, address: WORK })
    })

    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByDisplayValue('Rua Dois')).toBeInTheDocument()
  })

  it('reports confirmed saves and uncertain edits with the global event', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    updateAddress.mockResolvedValue({
      kind: 'ok',
      status: 200,
      address: { ...HOME, city: 'Campinas' },
    })
    const onAddressSaved = vi.fn()
    const events = []
    const listener = event => events.push(event.detail)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)
    try {
      renderBook({ onAddressSaved })
      await screen.findByText(/Avenida Exemplo/)
      await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
      const city = screen.getByLabelText('Cidade')
      await user.clear(city)
      await user.type(city, 'Campinas')
      await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

      await waitFor(() => expect(onAddressSaved).toHaveBeenCalledTimes(1))
      expect(onAddressSaved).toHaveBeenCalledWith(
        expect.objectContaining({ id: HOME.id, city: 'Campinas' }),
        HOME.id,
      )
      expect(events).toContainEqual({
        kind: 'address',
        id: HOME.id,
        uncertain: false,
      })
    } finally {
      window.removeEventListener(CLIENTS_CHANGED_EVENT, listener)
    }
  })

  it('can suppress the global event for an embedded checkout surface', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    updateAddress.mockResolvedValue({
      kind: 'ok',
      status: 200,
      address: { ...HOME, city: 'Campinas' },
    })
    const events = []
    const listener = event => events.push(event.detail)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)
    try {
      renderBook({ notifyChanges: false })
      await screen.findByText(/Avenida Exemplo/)
      await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
      const city = screen.getByLabelText('Cidade')
      await user.clear(city)
      await user.type(city, 'Campinas')
      await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

      await waitFor(() => {
        expect(screen.queryByRole('heading', { name: 'Editar endereço' })).not.toBeInTheDocument()
      })
      expect(events).toEqual([])
    } finally {
      window.removeEventListener(CLIENTS_CHANGED_EVENT, listener)
    }
  })

  it('reports when an editor or recovery is open', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const onEditingChange = vi.fn()
    renderBook({ onEditingChange })
    await screen.findByText(/Avenida Exemplo/)

    await user.click(screen.getByRole('button', { name: 'Adicionar endereço' }))
    expect(onEditingChange).toHaveBeenLastCalledWith(true)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(onEditingChange).toHaveBeenLastCalledWith(false)

    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    expect(onEditingChange).toHaveBeenLastCalledWith(true)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(onEditingChange).toHaveBeenLastCalledWith(false)
  })

  it('reports an uncertain edit before recovery and does not claim a save', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: HOME })
    updateAddress.mockResolvedValue({ kind: 'network', status: 0 })
    const onAddressSaved = vi.fn()
    const onWriteUncertain = vi.fn()
    const events = []
    const listener = event => events.push(event.detail)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)
    try {
      renderBook({ onAddressSaved, onWriteUncertain })
      await screen.findByText(/Avenida Exemplo/)
      await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
      const city = screen.getByLabelText('Cidade')
      await user.clear(city)
      await user.type(city, 'Campinas')
      await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

      await waitFor(() => expect(onWriteUncertain).toHaveBeenCalledTimes(1))
      expect(onWriteUncertain).toHaveBeenCalledWith(
        expect.objectContaining({ kind: 'edit', addressID: HOME.id }),
      )
      expect(events).toContainEqual({
        kind: 'address',
        id: HOME.id,
        uncertain: true,
      })
      expect(onAddressSaved).not.toHaveBeenCalled()
      expect(screen.getByRole('heading', { name: 'Verificação pendente' })).toBeInTheDocument()
    } finally {
      window.removeEventListener(CLIENTS_CHANGED_EVENT, listener)
    }
  })

  it('hides readiness and accepts a custom title when embedded', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderBook({ showReadiness: false, title: 'Escolha o endereço' })

    expect(await screen.findByRole('heading', { name: 'Escolha o endereço' })).toBeInTheDocument()
    expect(fetchReadiness).not.toHaveBeenCalled()
  })
})

describe('AddressBook edit request lifecycle', () => {
  it('starts a replacement read after StrictMode aborts the first one', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const reads = []
    fetchAddress.mockImplementation((id, { signal }) => new Promise(resolve => {
      reads.push({ id, signal, resolve })
      signal.addEventListener(
        'abort',
        () => resolve({ kind: 'aborted', status: 0 }),
        { once: true },
      )
    }))
    render(
      <StrictMode>
        <AddressBook
          profile={PROFILE}
          onNotice={noop}
          onReload={noop}
          editRequest={{ id: WORK.id, nonce: 1 }}
        />
      </StrictMode>,
    )

    await waitFor(() => expect(reads.length).toBeGreaterThanOrEqual(2))
    expect(reads[0].id).toBe(WORK.id)
    expect(reads[0].signal.aborted).toBe(true)
    const active = reads[reads.length - 1]
    expect(active.signal.aborted).toBe(false)
    active.resolve({ kind: 'ok', status: 200, address: WORK })

    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByDisplayValue('Rua Dois')).toBeInTheDocument()
  })

  it('uses the loaded list for a new request without a read', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const props = { profile: PROFILE, onNotice: noop, onReload: noop }
    const view = render(<AddressBook {...props} />)
    await screen.findByText(/Avenida Exemplo/)

    view.rerender(<AddressBook {...props} editRequest={{ id: HOME.id, nonce: 1 }} />)

    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByDisplayValue('Avenida Exemplo')).toBeInTheDocument()
    expect(fetchAddress).not.toHaveBeenCalled()
  })

  it('keeps a typed draft across rerenders of the same request', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: WORK })
    const props = {
      profile: PROFILE,
      onNotice: noop,
      onReload: noop,
      editRequest: { id: WORK.id, nonce: 1 },
    }
    const view = render(<AddressBook {...props} />)
    await screen.findByRole('heading', { name: 'Editar endereço' })

    const street = screen.getByLabelText('Logradouro')
    await user.clear(street)
    await user.type(street, 'Rua Digitada')
    view.rerender(<AddressBook {...props} />)

    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Rua Digitada')
    expect(fetchAddress).toHaveBeenCalledTimes(1)
  })

  it('reopens on a new nonce after cancel and writes only on save', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: WORK })
    updateAddress.mockResolvedValue({
      kind: 'ok',
      status: 200,
      address: { ...WORK, city: 'Santos' },
    })
    const props = {
      profile: PROFILE,
      onNotice: noop,
      onReload: noop,
      editRequest: { id: WORK.id, nonce: 1 },
    }
    const view = render(<AddressBook {...props} />)
    await screen.findByRole('heading', { name: 'Editar endereço' })

    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('heading', { name: 'Editar endereço' })).not.toBeInTheDocument()

    view.rerender(<AddressBook {...props} />)
    expect(screen.queryByRole('heading', { name: 'Editar endereço' })).not.toBeInTheDocument()

    view.rerender(<AddressBook {...props} editRequest={{ id: WORK.id, nonce: 2 }} />)
    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()

    const city = screen.getByLabelText('Cidade')
    await user.clear(city)
    await user.type(city, 'Santos')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(updateAddress).toHaveBeenCalledTimes(1))
    expect(updateAddress).toHaveBeenCalledWith(
      WORK.id,
      { city: 'Santos' },
      expect.anything(),
    )
    expect(fetchAddress).toHaveBeenCalledTimes(2)
  })

  it('ignores a late response from a superseded request', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const reads = new Map()
    fetchAddress.mockImplementation((id, { signal }) => new Promise(resolve => {
      reads.set(id, { signal, resolve })
    }))
    const props = {
      profile: PROFILE,
      onNotice: noop,
      onReload: noop,
      editRequest: { id: WORK.id, nonce: 1 },
    }
    const view = render(<AddressBook {...props} />)
    await waitFor(() => expect(reads.has(WORK.id)).toBe(true))

    view.rerender(<AddressBook {...props} editRequest={{ id: OTHER.id, nonce: 2 }} />)
    await waitFor(() => expect(reads.has(OTHER.id)).toBe(true))
    expect(reads.get(WORK.id).signal.aborted).toBe(true)

    reads.get(OTHER.id).resolve({ kind: 'ok', status: 200, address: OTHER })
    expect(await screen.findByDisplayValue('Rua B')).toBeInTheDocument()

    reads.get(WORK.id).resolve({ kind: 'ok', status: 200, address: WORK })
    await act(async () => {})

    expect(screen.getByDisplayValue('Rua B')).toBeInTheDocument()
    expect(screen.queryByDisplayValue('Rua Dois')).not.toBeInTheDocument()
  })

  it('ignores a pending read after unmount', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    let resolveRead
    fetchAddress.mockReturnValue(new Promise(resolve => { resolveRead = resolve }))
    const onEditingChange = vi.fn()
    const view = renderBook({
      editRequest: { id: WORK.id, nonce: 1 },
      onEditingChange,
    })
    await waitFor(() => expect(fetchAddress).toHaveBeenCalled())

    view.unmount()
    await act(async () => {
      resolveRead({ kind: 'ok', status: 200, address: WORK })
    })

    expect(onEditingChange).not.toHaveBeenCalled()
  })

  it('offers an explicit retry after a failed off-page read', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const reads = []
    fetchAddress.mockImplementation((id, { signal }) => new Promise(resolve => {
      reads.push({ id, signal, resolve })
      signal.addEventListener(
        'abort',
        () => resolve({ kind: 'aborted', status: 0 }),
        { once: true },
      )
    }))
    render(
      <StrictMode>
        <AddressBook
          profile={PROFILE}
          onNotice={noop}
          onReload={noop}
          editRequest={{ id: WORK.id, nonce: 1 }}
        />
      </StrictMode>,
    )

    await waitFor(() => expect(reads.length).toBeGreaterThanOrEqual(2))
    reads[1].resolve({ kind: 'network', status: 0 })

    expect(await screen.findByText(/Não foi possível abrir o endereço agora/i))
      .toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tentar abrir novamente' })).toBeInTheDocument()
    expect(updateAddress).not.toHaveBeenCalled()
    expect(createAddress).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Tentar abrir novamente' }))

    await waitFor(() => expect(reads.length).toBeGreaterThanOrEqual(3))
    reads[2].resolve({ kind: 'ok', status: 200, address: WORK })

    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByDisplayValue('Rua Dois')).toBeInTheDocument()
    expect(updateAddress).not.toHaveBeenCalled()
    expect(createAddress).not.toHaveBeenCalled()
  })

  it('does not retry a failed read on rerender', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({ kind: 'network', status: 0 })
    const props = {
      profile: PROFILE,
      onNotice: noop,
      onReload: noop,
      editRequest: { id: WORK.id, nonce: 1 },
    }
    const view = render(<AddressBook {...props} />)

    expect(await screen.findByText(/Não foi possível abrir o endereço agora/i))
      .toBeInTheDocument()
    expect(fetchAddress).toHaveBeenCalledTimes(1)

    view.rerender(<AddressBook {...props} />)

    await waitFor(() => expect(fetchAddress).toHaveBeenCalledTimes(1))
    expect(screen.getByText(/Não foi possível abrir o endereço agora/i)).toBeInTheDocument()
  })

  it('reports a missing address and reloads the list', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({ kind: 'not_found', status: 404 })
    const onEditingChange = vi.fn()
    const view = renderBook({
      editRequest: { id: WORK.id, nonce: 1 },
      onEditingChange,
    })

    await waitFor(() => expect(view.onNotice).toHaveBeenCalledWith(
      'Endereço não encontrado. A lista foi atualizada.',
    ))
    expect(screen.queryByRole('heading', { name: 'Editar endereço' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Tentar abrir novamente' }))
      .not.toBeInTheDocument()
    expect(onEditingChange).not.toHaveBeenCalled()
    await waitFor(() => expect(fetchAddresses.mock.calls.length).toBeGreaterThan(1))
  })

  it('reloads the session on an invalid edit read without opening the editor', async () => {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({ kind: 'anonymous', status: 401 })
    const onEditingChange = vi.fn()
    const view = renderBook({
      editRequest: { id: WORK.id, nonce: 1 },
      onEditingChange,
    })

    await waitFor(() => expect(view.onReload).toHaveBeenCalled())
    expect(screen.queryByRole('heading', { name: 'Editar endereço' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Tentar abrir novamente' }))
      .not.toBeInTheDocument()
    expect(onEditingChange).not.toHaveBeenCalled()
  })
})
