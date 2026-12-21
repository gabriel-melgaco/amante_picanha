import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
  disconnectMelhorEnvio,
  fetchDispatchBoxes,
  fetchMelhorEnvioConnection,
  fetchMelhorEnvioServices,
  fetchShippingOrigin,
  fetchShippingSettings,
  startMelhorEnvioAuthorization,
  syncMelhorEnvio,
  updateMelhorEnvioService,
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

const connection = {
  enabled: true,
  configured: true,
  environment: 'sandbox',
  status: 'connected',
  account: {
    id: 'account-1',
    name: 'Conta Teste',
    email: 'conta@example.com',
  },
  granted_scopes: ['users-read', 'shipping-companies'],
  access_token_expires_at: '2027-01-20T12:00:00+00:00',
  refresh_token_expires_at: '2027-02-04T12:00:00+00:00',
  connected_at: '2026-12-20T12:00:00+00:00',
  disconnected_at: null,
  last_refresh_at: null,
  last_sync_at: '2026-12-21T12:00:00+00:00',
  last_error_code: null,
  last_error_at: null,
  version: 4,
}

const companyCorreios = {
  id: 1,
  external_id: 1,
  name: 'Correios',
  picture: 'https://example.com/correios.png',
  is_available: true,
}

const companyJadlog = {
  id: 2,
  external_id: 2,
  name: 'Jadlog',
  picture: null,
  is_available: true,
}

const servicePac = {
  id: 11,
  external_id: 10,
  name: 'PAC',
  type: 'normal',
  range: 'interstate',
  is_available: true,
  is_enabled: false,
  version: 0,
  company: companyCorreios,
  first_seen_at: '2026-12-20T12:00:00+00:00',
  last_seen_at: '2026-12-21T12:00:00+00:00',
  updated_at: '2026-12-21T12:00:00+00:00',
}

const serviceSedex = {
  ...servicePac,
  id: 12,
  external_id: 11,
  name: 'SEDEX',
  type: 'express',
  is_enabled: true,
  version: 2,
}

const servicePackage = {
  ...servicePac,
  id: 21,
  external_id: 20,
  name: '.Package',
  company: companyJadlog,
  is_available: false,
  is_enabled: false,
}

function okConnection(overrides = {}) {
  return { kind: 'ok', status: 200, connection: { ...connection, ...overrides } }
}

function okServices(services = [servicePac, serviceSedex, servicePackage]) {
  return { kind: 'ok', status: 200, services }
}

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState({}, '', '/management/shipping')
  auth = {
    refresh: vi.fn(),
    user: { id: 1, email: 'admin@example.com', display_name: 'Admin' },
  }
  fetchShippingSettings.mockResolvedValue({ kind: 'ok', status: 200, settings })
  fetchShippingOrigin.mockResolvedValue({ kind: 'ok', status: 200, origin: null })
  fetchDispatchBoxes.mockResolvedValue({ kind: 'ok', status: 200, boxes: [] })
  fetchMelhorEnvioConnection.mockResolvedValue(okConnection())
  fetchMelhorEnvioServices.mockResolvedValue(okServices())
})

afterEach(() => {
  window.history.replaceState({}, '', '/')
})

async function renderPage(props = {}) {
  render(<ManagementShipping {...props} />)
  await screen.findByRole('heading', { name: 'Melhor Envio' })
}

describe('ManagementShipping Melhor Envio states', () => {
  it('shows disabled and incomplete-configuration states without actions', async () => {
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({
      enabled: false,
      configured: false,
      status: 'disconnected',
    }))
    const { unmount } = render(<ManagementShipping />)
    expect(await screen.findByText(/Integração com o Melhor Envio desativada/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Conectar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Serviços do Melhor Envio' })).not.toBeInTheDocument()
    unmount()

    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({
      enabled: true,
      configured: false,
      status: 'disconnected',
    }))
    render(<ManagementShipping />)
    expect(await screen.findByText(/configuração do servidor está incompleta/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Conectar' })).not.toBeInTheDocument()
  })

  it('connects from disconnected state by navigating to server authorization URL', async () => {
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({
      status: 'disconnected',
      account: null,
      granted_scopes: [],
      access_token_expires_at: null,
      refresh_token_expires_at: null,
      last_sync_at: null,
      version: 0,
    }))
    const authorization_url = 'https://sandbox.melhorenvio.com.br/oauth/authorize?state=abc&client_id=id'
    startMelhorEnvioAuthorization.mockResolvedValue({
      kind: 'ok',
      status: 200,
      authorization_url,
    })
    const navigate = vi.fn()
    const user = userEvent.setup()
    await renderPage({ navigate: navigate })
    await user.click(screen.getByRole('button', { name: 'Conectar' }))
    await waitFor(() => expect(startMelhorEnvioAuthorization).toHaveBeenCalledTimes(1))
    expect(navigate).toHaveBeenCalledWith(authorization_url)
  })

  it('renders connected account details, production badge and sanitized error code', async () => {
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({
      environment: 'production',
      last_error_code: 'melhor_envio_provider_timeout',
      last_error_at: '2026-12-21T12:30:00+00:00',
    }))
    await renderPage()
    const card = screen.getByRole('heading', { name: 'Melhor Envio' }).closest('section')
    expect(within(card).getAllByText('Produção').length).toBeGreaterThan(0)
    expect(within(card).getByText(/Conta Teste/)).toHaveTextContent('conta@example.com')
    expect(within(card).getByText('users-read, shipping-companies')).toBeInTheDocument()
    expect(within(card).getByText('melhor_envio_provider_timeout')).toBeInTheDocument()
    expect(card.textContent).not.toContain('account-1')
    expect(within(card).getByRole('button', { name: 'Sincronizar' })).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Reautorizar' })).not.toBeInTheDocument()
  })

  it('shows reauthorization state and allows reauthorizing', async () => {
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({
      status: 'reauthorization_required',
      access_token_expires_at: null,
      refresh_token_expires_at: null,
      last_error_code: 'melhor_envio_reauthorization_required',
    }))
    const navigate = vi.fn()
    startMelhorEnvioAuthorization.mockResolvedValue({
      kind: 'ok',
      status: 200,
      authorization_url: 'https://sandbox.melhorenvio.com.br/oauth/authorize?state=x',
    })
    const user = userEvent.setup()
    await renderPage({ navigate })
    expect(screen.getByText(/Reautorize a conta/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sincronizar' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reautorizar' }))
    await waitFor(() => expect(startMelhorEnvioAuthorization).toHaveBeenCalledTimes(1))
    expect(navigate).toHaveBeenCalled()
  })

  it('renders services grouped by company with accessible controls and unavailable rules', async () => {
    await renderPage()
    expect(screen.getByRole('heading', { name: 'Serviços do Melhor Envio' })).toBeInTheDocument()
    const correios = screen.getByRole('region', { name: 'Correios' })
    const jadlog = screen.getByRole('region', { name: 'Jadlog' })
    expect(within(correios).getByText('PAC')).toBeInTheDocument()
    expect(within(correios).getByText('SEDEX')).toBeInTheDocument()
    expect(within(correios).getByText(/ID externo 10/)).toBeInTheDocument()
    const pac = screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })
    const sedex = screen.getByRole('checkbox', { name: 'Habilitar SEDEX em Correios' })
    const jadlogService = screen.getByRole('checkbox', { name: 'Habilitar .Package em Jadlog' })
    expect(pac).not.toBeChecked()
    expect(sedex).toBeChecked()
    expect(jadlogService).toBeDisabled()
    expect(within(jadlog).getByText('Indisponível')).toBeInTheDocument()
    expect(styles).toMatch(/\.shipping-service\{display:grid/)
  })

  it('cleans enumerated callback query parameter and never renders arbitrary codes', async () => {
    window.history.replaceState({}, '', '/management/shipping?other=1&melhor_envio=oauth_denied')
    const { unmount } = render(<ManagementShipping />)
    expect(await screen.findByText('A autorização no Melhor Envio foi recusada.')).toBeInTheDocument()
    expect(window.location.search).toBe('?other=1')
    expect(window.location.search).not.toContain('melhor_envio')
    unmount()

    window.history.replaceState(
      {},
      '',
      '/management/shipping?melhor_envio=<img src=x onerror=alert(1)>',
    )
    render(<ManagementShipping />)
    expect(await screen.findByText(/Não foi possível concluir a conexão com o Melhor Envio/)).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('onerror')
    expect(document.body.textContent).not.toContain('<img')
    expect(window.location.search).toBe('')
  })
})

describe('ManagementShipping Melhor Envio actions', () => {
  it('syncs from the server response, blocks controls while pending and recovers on failure', async () => {
    let resolveSync
    syncMelhorEnvio.mockReturnValueOnce(new Promise(resolve => { resolveSync = resolve }))
    const user = userEvent.setup()
    await renderPage()
    const syncButton = screen.getByRole('button', { name: 'Sincronizar' })
    await user.click(syncButton)
    expect(screen.getByRole('button', { name: 'Sincronizando…' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Desconectar' })).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).toBeDisabled()
    resolveSync({
      kind: 'ok',
      status: 200,
      connection: {
        ...connection,
        last_sync_at: '2026-12-22T12:00:00+00:00',
        version: 5,
      },
      services: [{ ...servicePac, is_enabled: true, version: 1 }],
    })
    expect(await screen.findByText('Catálogo do Melhor Envio sincronizado.')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).toBeChecked()
    expect(screen.queryByText('SEDEX')).not.toBeInTheDocument()
    expect(syncMelhorEnvio).toHaveBeenCalledTimes(1)

    syncMelhorEnvio.mockResolvedValueOnce({
      kind: 'uncertain',
      status: 0,
      error: 'timeout',
    })
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({ last_sync_at: '2026-12-23T12:00:00+00:00' }))
    fetchMelhorEnvioServices.mockResolvedValueOnce(okServices([servicePac]))
    await user.click(screen.getByRole('button', { name: 'Sincronizar' }))
    expect(await screen.findByText(/Não foi possível confirmar a sincronização/)).toBeInTheDocument()
    await waitFor(() => expect(fetchMelhorEnvioConnection).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).not.toBeChecked()
  })

  it('toggles services without optimistic update and handles conflict/timeout/auth', async () => {
    let resolveToggle
    updateMelhorEnvioService.mockReturnValueOnce(new Promise(resolve => { resolveToggle = resolve }))
    const user = userEvent.setup()
    await renderPage()
    const pac = screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })
    await user.click(pac)
    expect(pac).not.toBeChecked()
    expect(pac).toBeDisabled()
    expect(updateMelhorEnvioService).toHaveBeenCalledWith(11, {
      is_enabled: true,
      expected_version: 0,
    })
    resolveToggle({
      kind: 'ok',
      status: 200,
      service: { ...servicePac, is_enabled: true, version: 1 },
    })
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).toBeChecked())
    expect(screen.getByText('Serviço habilitado localmente.')).toBeInTheDocument()

    // Conflict reloads authoritative server state.
    updateMelhorEnvioService.mockResolvedValueOnce({
      kind: 'version_conflict',
      status: 409,
      code: 'melhor_envio_version_conflict',
      detail: 'Conflito.',
    })
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({ version: 5 }))
    fetchMelhorEnvioServices.mockResolvedValueOnce(okServices([
      { ...servicePac, is_enabled: false, version: 2 },
    ]))
    const sedex = screen.getByRole('checkbox', { name: 'Habilitar SEDEX em Correios' })
    await user.click(sedex)
    expect(await screen.findByText(/mudaram em outra sessão/i)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).not.toBeChecked())
    expect(screen.queryByText('SEDEX')).not.toBeInTheDocument()

    // Timeout/uncertain reloads truth and does not keep optimistic change.
    updateMelhorEnvioService.mockResolvedValueOnce({
      kind: 'uncertain',
      status: 0,
      error: 'timeout',
    })
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({ version: 6 }))
    fetchMelhorEnvioServices.mockResolvedValueOnce(okServices([servicePac]))
    await user.click(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' }))
    expect(await screen.findByText(/Não foi possível confirmar a alteração do serviço/)).toBeInTheDocument()
    await waitFor(() => expect(fetchMelhorEnvioServices).toHaveBeenCalledTimes(3))
    expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).not.toBeChecked()

    // 401 triggers session refresh and friendly message without mutating.
    updateMelhorEnvioService.mockResolvedValueOnce({ kind: 'anonymous', status: 401 })
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection())
    fetchMelhorEnvioServices.mockResolvedValueOnce(okServices([servicePac]))
    await user.click(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' }))
    expect(await screen.findByText(/sessão expirou/i)).toBeInTheDocument()
    expect(auth.refresh).toHaveBeenCalledWith({ quiet: true })
    expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).not.toBeChecked()

    // 403 denied.
    updateMelhorEnvioService.mockResolvedValueOnce({ kind: 'denied', status: 403 })
    await user.click(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' }))
    expect(await screen.findByText('Acesso administrativo negado.')).toBeInTheDocument()
  })

  it('requires explicit confirmation before disconnecting and refreshes services', async () => {
    disconnectMelhorEnvio.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      connection: {
        ...connection,
        status: 'disconnected',
        account: null,
        granted_scopes: [],
        access_token_expires_at: null,
        refresh_token_expires_at: null,
        last_sync_at: null,
        connected_at: null,
        disconnected_at: '2026-12-22T12:00:00+00:00',
        version: 5,
      },
    })
    const user = userEvent.setup()
    await renderPage()
    fetchMelhorEnvioServices.mockResolvedValueOnce(okServices([
      { ...servicePac, is_available: false },
    ]))
    await user.click(screen.getByRole('button', { name: 'Desconectar' }))
    expect(disconnectMelhorEnvio).not.toHaveBeenCalled()
    expect(screen.getByRole('group', { name: 'Confirmar desconexão' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('group', { name: 'Confirmar desconexão' })).not.toBeInTheDocument()
    expect(disconnectMelhorEnvio).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Desconectar' }))
    await user.click(screen.getByRole('button', { name: 'Confirmar desconexão' }))
    await waitFor(() => expect(disconnectMelhorEnvio).toHaveBeenCalledWith({
      confirm: true,
      expected_version: 4,
    }))
    expect(await screen.findByText('Conta do Melhor Envio desconectada.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Conectar' })).toBeInTheDocument()
    await waitFor(() => expect(fetchMelhorEnvioServices).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('checkbox', { name: 'Habilitar PAC em Correios' })).toBeDisabled()
  })

  it('reports sanitized provider failure on connect and reloads truth', async () => {
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({
      status: 'disconnected',
      account: null,
      granted_scopes: [],
      access_token_expires_at: null,
      refresh_token_expires_at: null,
      last_sync_at: null,
    }))
    startMelhorEnvioAuthorization.mockResolvedValueOnce({
      kind: 'disabled',
      status: 503,
      code: 'melhor_envio_disabled',
      detail: 'raw provider body',
    })
    fetchMelhorEnvioConnection.mockResolvedValueOnce(okConnection({
      enabled: false,
      configured: false,
      status: 'disconnected',
    }))
    const user = userEvent.setup()
    await renderPage()
    await user.click(screen.getByRole('button', { name: 'Conectar' }))
    expect(await screen.findByText('A integração com o Melhor Envio está desativada.')).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('raw provider body')
  })
})
