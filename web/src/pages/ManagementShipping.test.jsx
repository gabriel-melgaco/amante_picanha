import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ManagementShipping from './ManagementShipping.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/managementShipping.js', () => ({
  fetchShippingSettings: vi.fn(),
  updateShippingSettings: vi.fn(),
  fetchShippingOrigin: vi.fn(),
  saveShippingOrigin: vi.fn(),
  fetchDispatchBoxes: vi.fn(),
  createDispatchBox: vi.fn(),
  updateDispatchBox: vi.fn(),
  fetchMelhorEnvioConnection: vi.fn(),
  fetchMelhorEnvioServices: vi.fn(),
  startMelhorEnvioAuthorization: vi.fn(),
  disconnectMelhorEnvio: vi.fn(),
  syncMelhorEnvio: vi.fn(),
  updateMelhorEnvioService: vi.fn(),
}))

import {
  createDispatchBox,
  fetchDispatchBoxes,
  fetchMelhorEnvioConnection,
  fetchMelhorEnvioServices,
  fetchShippingOrigin,
  fetchShippingSettings,
  saveShippingOrigin,
  updateDispatchBox,
  updateShippingSettings,
} from '../api/managementShipping.js'

const styles = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf8')

const settings = {
  id: 1,
  reservation_minutes: 30,
  quote_ttl_minutes: 15,
  packing_algorithm_version: 'v1',
  version: 0,
  created_at: '2026-12-19T12:00:00+00:00',
  updated_at: '2026-12-19T12:00:00+00:00',
}

const origin = {
  id: 1,
  sender_name: 'Amante da Picanha',
  postal_code: '01310100',
  street: 'Avenida Paulista',
  number: '1000',
  complement: 'Loja 1',
  district: 'Bela Vista',
  city: 'São Paulo',
  state: 'SP',
  phone: '(11) 99999-9999',
  email: 'expedicao@example.com',
  document: '52998224725',
  state_register: 'ISENTO',
  economic_activity_code: '4687701',
  version: 2,
  created_at: '2026-12-19T12:00:00+00:00',
  updated_at: '2026-12-19T12:00:00+00:00',
}

const box = {
  id: 3,
  name: 'Caixa pequena',
  inner_length_cm: '30.00',
  inner_width_cm: '20.00',
  inner_height_cm: '10.00',
  tare_weight_kg: '0.200',
  max_gross_weight_kg: '5.000',
  is_active: true,
  sort_order: 1,
  version: 0,
  created_at: '2026-12-19T12:00:00+00:00',
  updated_at: '2026-12-19T12:00:00+00:00',
}

const disabledConnection = {
  enabled: false,
  configured: false,
  environment: 'sandbox',
  status: 'disconnected',
  account: null,
  granted_scopes: [],
  access_token_expires_at: null,
  refresh_token_expires_at: null,
  connected_at: null,
  disconnected_at: null,
  last_refresh_at: null,
  last_sync_at: null,
  last_error_code: null,
  last_error_at: null,
  version: 0,
}

function okSettings(overrides = {}) {
  return { kind: 'ok', status: 200, settings: { ...settings, ...overrides } }
}

function okOrigin(overrides = {}) {
  return { kind: 'ok', status: 200, origin: { ...origin, ...overrides } }
}

function okBox(overrides = {}) {
  return { kind: 'ok', status: 200, box: { ...box, ...overrides } }
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = {
    refresh: vi.fn(),
    user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
  }
  fetchShippingSettings.mockResolvedValue(okSettings())
  fetchShippingOrigin.mockResolvedValue({ kind: 'ok', status: 200, origin: null })
  fetchDispatchBoxes.mockResolvedValue({ kind: 'ok', status: 200, boxes: [] })
  fetchMelhorEnvioConnection.mockResolvedValue({
    kind: 'ok',
    status: 200,
    connection: disabledConnection,
  })
  fetchMelhorEnvioServices.mockResolvedValue({
    kind: 'ok',
    status: 200,
    services: [],
  })
})

async function fillOrigin(user, {
  document = '52998224725',
  stateRegister = '',
  economicActivityCode = '',
} = {}) {
  await user.type(screen.getByLabelText('Nome do remetente'), 'Amante da Picanha')
  await user.type(screen.getByLabelText('CEP'), '01310-100')
  await user.type(screen.getByLabelText('Logradouro'), 'Avenida Paulista')
  await user.type(screen.getByLabelText('Número'), '1000')
  await user.type(screen.getByLabelText('Complemento'), 'Loja 1')
  await user.type(screen.getByLabelText('Bairro'), 'Bela Vista')
  await user.type(screen.getByLabelText('Cidade'), 'São Paulo')
  await user.type(screen.getByLabelText('UF'), 'sp')
  await user.type(screen.getByLabelText('Telefone'), '(11) 99999-9999')
  await user.type(screen.getByLabelText('E-mail'), 'expedicao@example.com')
  if (document) {
    await user.type(screen.getByLabelText('Documento (CPF/CNPJ)'), document)
  }
  if (stateRegister) {
    await user.type(
      screen.getByLabelText('Inscrição estadual (opcional)'),
      stateRegister,
    )
  }
  if (economicActivityCode) {
    await user.type(screen.getByLabelText('CNAE (opcional)'), economicActivityCode)
  }
}

async function fillNewBox(user) {
  await user.click(screen.getByRole('button', { name: 'Nova caixa' }))
  await user.type(screen.getByLabelText('Nome da caixa'), 'Caixa média')
  await user.type(screen.getByLabelText('Comprimento interno (cm)'), '40')
  await user.type(screen.getByLabelText('Largura interna (cm)'), '30')
  await user.type(screen.getByLabelText('Altura interna (cm)'), '15')
  await user.type(screen.getByLabelText('Tara (kg)'), '0,4')
  await user.type(screen.getByLabelText('Peso bruto máximo (kg)'), '10')
  await user.clear(screen.getByLabelText('Ordem'))
  await user.type(screen.getByLabelText('Ordem'), '2')
}

describe('ManagementShipping', () => {
  it('shows loading while loading settings, origin and boxes', () => {
    fetchShippingSettings.mockReturnValueOnce(new Promise(() => {}))
    render(<ManagementShipping />)

    expect(
      screen.getByRole('heading', { name: 'Frete' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(
      'Carregando configurações de frete…',
    )
    expect(fetchShippingOrigin).toHaveBeenCalledTimes(1)
    expect(fetchDispatchBoxes).toHaveBeenCalledTimes(1)
  })

  it('renders the Melhor Envio card and keeps existing shipping sections', async () => {
    render(<ManagementShipping />)

    expect(await screen.findByRole('heading', { name: 'Origem' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Caixas' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Política' })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Melhor Envio' })).toBeInTheDocument()
    expect(screen.getByText('Nenhuma origem cadastrada.')).toBeInTheDocument()
    expect(screen.getByText('Nenhuma caixa cadastrada.')).toBeInTheDocument()
    expect(screen.getByText(/Integração com o Melhor Envio desativada/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Conectar' })).not.toBeInTheDocument()
    expect(screen.queryByText(/próxima fase/i)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Reserva de estoque (min)')).toHaveValue('30')
    expect(screen.getByLabelText('Validade da cotação (min)')).toHaveValue('15')
    expect(screen.getByLabelText('Versão do algoritmo')).toHaveValue('v1')
    expect(screen.getByLabelText('Versão do algoritmo')).toHaveAttribute('readonly')
  })

  it('creates an absent origin with canonical values and expected_version zero', async () => {
    saveShippingOrigin.mockResolvedValue(okOrigin({ version: 0 }))
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Origem' })
    await fillOrigin(user)
    await user.click(screen.getByRole('button', { name: 'Salvar origem' }))

    await waitFor(() => expect(saveShippingOrigin).toHaveBeenCalledWith({
      expected_version: 0,
      sender_name: 'Amante da Picanha',
      postal_code: '01310-100',
      street: 'Avenida Paulista',
      number: '1000',
      complement: 'Loja 1',
      district: 'Bela Vista',
      city: 'São Paulo',
      state: 'SP',
      phone: '(11) 99999-9999',
      email: 'expedicao@example.com',
      document: '52998224725',
      state_register: '',
      economic_activity_code: '',
    }))
    expect(await screen.findByText('Origem cadastrada.')).toBeInTheDocument()
    expect(screen.getByLabelText('CEP')).toHaveValue('01310100')
    expect(screen.queryByText('Nenhuma origem cadastrada.')).not.toBeInTheDocument()
  })

  it('saves sender document and optional registration fields', async () => {
    saveShippingOrigin.mockResolvedValue(okOrigin({
      version: 0,
      document: '12345678901234',
      state_register: '123456789-0',
      economic_activity_code: '4687701',
    }))
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Origem' })
    expect(screen.getByText(/necessário para emitir envio/i)).toBeInTheDocument()
    await fillOrigin(user, {
      document: '12345678901234',
      stateRegister: '123456789-0',
      economicActivityCode: '4687701',
    })
    await user.click(screen.getByRole('button', { name: 'Salvar origem' }))

    await waitFor(() => expect(saveShippingOrigin).toHaveBeenCalledWith(
      expect.objectContaining({
        document: '12345678901234',
        state_register: '123456789-0',
        economic_activity_code: '4687701',
      }),
    ))
  })

  it('rejects locally invalid document lengths and keeps optional fields blank', async () => {
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Origem' })
    await fillOrigin(user, { document: '123' })
    expect(screen.getByLabelText('Inscrição estadual (opcional)')).toHaveValue('')
    expect(screen.getByLabelText('CNAE (opcional)')).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'Salvar origem' }))

    expect(await screen.findByText(
      'Informe CPF (11 dígitos) ou CNPJ (14 dígitos), somente números.',
    )).toBeInTheDocument()
    expect(saveShippingOrigin).not.toHaveBeenCalled()
  })

  it('updates an existing origin using its current version', async () => {
    fetchShippingOrigin.mockResolvedValue(okOrigin())
    saveShippingOrigin.mockResolvedValue(okOrigin({ version: 3, city: 'Campinas' }))
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Origem' })
    expect(screen.getByLabelText('Nome do remetente')).toHaveValue(
      'Amante da Picanha',
    )
    await user.clear(screen.getByLabelText('Cidade'))
    await user.type(screen.getByLabelText('Cidade'), 'Campinas')
    await user.click(screen.getByRole('button', { name: 'Salvar origem' }))

    await waitFor(() => expect(saveShippingOrigin).toHaveBeenCalledWith(
      expect.objectContaining({
        expected_version: 2,
        city: 'Campinas',
        state: 'SP',
      }),
    ))
    expect(await screen.findByText('Origem atualizada.')).toBeInTheDocument()
  })

  it('validates and saves policy fields with expected_version', async () => {
    updateShippingSettings.mockResolvedValue(okSettings({
      reservation_minutes: 45,
      quote_ttl_minutes: 20,
      version: 1,
    }))
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Política' })

    const reservation = screen.getByLabelText('Reserva de estoque (min)')
    await user.clear(reservation)
    await user.type(reservation, '0')
    await user.click(screen.getByRole('button', { name: 'Salvar política' }))
    expect(await screen.findByText(/entre 1 e 10080/)).toBeInTheDocument()
    expect(updateShippingSettings).not.toHaveBeenCalled()

    await user.clear(reservation)
    await user.type(reservation, '45')
    const quote = screen.getByLabelText('Validade da cotação (min)')
    await user.clear(quote)
    await user.type(quote, '20')
    await user.click(screen.getByRole('button', { name: 'Salvar política' }))

    await waitFor(() => expect(updateShippingSettings).toHaveBeenCalledWith({
      expected_version: 0,
      reservation_minutes: 45,
      quote_ttl_minutes: 20,
    }))
    expect(await screen.findByText('Política de frete atualizada.')).toBeInTheDocument()
  })

  it('creates a box with canonical pt-BR decimal input', async () => {
    createDispatchBox.mockResolvedValue({
      kind: 'ok',
      status: 201,
      box: {
        ...box,
        id: 4,
        name: 'Caixa média',
        inner_length_cm: '40.00',
        inner_width_cm: '30.00',
        inner_height_cm: '15.00',
        tare_weight_kg: '0.400',
        max_gross_weight_kg: '10.000',
        sort_order: 2,
      },
    })
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Caixas' })
    await fillNewBox(user)
    await user.click(screen.getByRole('button', { name: 'Criar caixa' }))

    await waitFor(() => expect(createDispatchBox).toHaveBeenCalledWith({
      name: 'Caixa média',
      inner_length_cm: '40.00',
      inner_width_cm: '30.00',
      inner_height_cm: '15.00',
      tare_weight_kg: '0.400',
      max_gross_weight_kg: '10.000',
      is_active: true,
      sort_order: 2,
    }))
    expect(await screen.findByText('Caixa criada.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Caixa média' })).toBeInTheDocument()
  })

  it('edits and deactivates a box using its current version', async () => {
    fetchDispatchBoxes.mockResolvedValue({ kind: 'ok', status: 200, boxes: [box] })
    updateDispatchBox
      .mockResolvedValueOnce(okBox({
        inner_width_cm: '22.50',
        version: 1,
      }))
      .mockResolvedValueOnce(okBox({
        inner_width_cm: '22.50',
        is_active: false,
        version: 2,
      }))
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Caixa pequena' })
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    expect(screen.getByLabelText('Largura interna (cm)')).toHaveValue('20,00')
    await user.clear(screen.getByLabelText('Largura interna (cm)'))
    await user.type(screen.getByLabelText('Largura interna (cm)'), '22,5')
    await user.click(screen.getByRole('button', { name: 'Salvar caixa' }))

    await waitFor(() => expect(updateDispatchBox).toHaveBeenCalledWith(
      3,
      expect.objectContaining({
        expected_version: 0,
        inner_width_cm: '22.50',
      }),
    ))
    expect(await screen.findByText('Caixa atualizada.')).toBeInTheDocument()

    const boxCard = screen.getByRole('article', { name: 'Caixa pequena' })
    expect(within(boxCard).getByText('Ativa')).toBeInTheDocument()
    await user.click(within(boxCard).getByRole('button', { name: 'Desativar' }))
    await waitFor(() => expect(updateDispatchBox).toHaveBeenLastCalledWith(
      3,
      { expected_version: 1, is_active: false },
    ))
    expect(await screen.findByText('Caixa desativada.')).toBeInTheDocument()
    expect(
      within(screen.getByRole('article', { name: 'Caixa pequena' }))
        .getByText('Inativa'),
    ).toBeInTheDocument()
  })

  it('shows version conflicts and keeps the typed policy value', async () => {
    updateShippingSettings.mockResolvedValue({
      kind: 'version_conflict',
      status: 409,
      code: 'shipping_version_conflict',
      detail: 'Conflito.',
      fields: null,
    })
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Política' })
    const reservation = screen.getByLabelText('Reserva de estoque (min)')
    await user.clear(reservation)
    await user.type(reservation, '45')
    await user.click(screen.getByRole('button', { name: 'Salvar política' }))

    expect(await screen.findByText(/mudou em outra sessão/i)).toBeInTheDocument()
    expect(reservation).toHaveValue('45')
    expect(updateShippingSettings).toHaveBeenCalledTimes(1)
  })

  it('reports uncertain box mutation without resending automatically', async () => {
    fetchDispatchBoxes.mockResolvedValue({ kind: 'ok', status: 200, boxes: [box] })
    updateDispatchBox.mockResolvedValue({ kind: 'uncertain', status: 0, error: 'timeout' })
    const user = userEvent.setup()
    render(<ManagementShipping />)
    await screen.findByRole('heading', { name: 'Caixa pequena' })
    await user.click(screen.getByRole('button', { name: 'Desativar' }))

    expect(await screen.findByText(/Não foi possível confirmar/i)).toBeInTheDocument()
    expect(updateDispatchBox).toHaveBeenCalledTimes(1)
    expect(
      within(screen.getByRole('article', { name: 'Caixa pequena' }))
        .getByText('Ativa'),
    ).toBeInTheDocument()
  })

  it('reloads after a load error', async () => {
    fetchDispatchBoxes.mockResolvedValueOnce({ kind: 'network', status: 0 })
    const user = userEvent.setup()
    render(<ManagementShipping />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /serviço de frete/i,
    )
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByRole('heading', { name: 'Origem' })).toBeInTheDocument()
    expect(fetchShippingSettings).toHaveBeenCalledTimes(2)
  })

  it('provides responsive box/form styles for mobile', () => {
    expect(styles).toMatch(
      /\.shipping-grid\{[^}]*grid-template-columns:repeat\(auto-fit,minmax\(min\(100%,14rem\),1fr\)\)/,
    )
    expect(styles).toMatch(
      /@media\(max-width:700px\)\{[\s\S]*\.shipping-box\{grid-template-columns:1fr/,
    )
  })
})
