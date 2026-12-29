import { StrictMode } from 'react'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Management from './Management.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/accounts.js', () => ({
  fetchAdminAccess: vi.fn(),
}))

vi.mock('../api/categories.js', () => ({
  createCategory: vi.fn(),
  fetchManagedCategories: vi.fn(),
  updateCategory: vi.fn(),
}))

vi.mock('../api/managementProducts.js', () => ({
  fetchProducts: vi.fn(),
  fetchProduct: vi.fn(),
  createProduct: vi.fn(),
  updateProduct: vi.fn(),
  createVariant: vi.fn(),
  updateVariant: vi.fn(),
  fetchMovements: vi.fn(),
  recordMovement: vi.fn(),
  uploadProductImage: vi.fn(),
  uploadVariantImage: vi.fn(),
  newOperationId: vi.fn(() => '11111111-1111-4111-8111-111111111111'),
}))

vi.mock('../api/orders.js', () => ({
  fetchManagedOrders: vi.fn(),
  fetchManagedOrder: vi.fn(),
  cancelManagedOrder: vi.fn(),
  addManagedOrderToMelhorEnvioCart: vi.fn(),
  discardManagedOrderMelhorEnvioUncertain: vi.fn(),
  purchaseManagedOrderMelhorEnvio: vi.fn(),
  generateManagedOrderMelhorEnvioLabel: vi.fn(),
  printManagedOrderMelhorEnvioLabel: vi.fn(),
  syncManagedOrderMelhorEnvio: vi.fn(),
  fetchOrders: vi.fn(),
  fetchOrder: vi.fn(),
  createOrder: vi.fn(),
  cancelOrder: vi.fn(),
}))

vi.mock('../api/payments.js', () => ({
  fetchManagedPaymentSettings: vi.fn(),
  updateManagedPaymentSettings: vi.fn(),
  fetchManagedPaymentAttempts: vi.fn(),
  fetchManagedPaymentIncidents: vi.fn(),
}))

vi.mock('../api/dashboard.js', () => ({
  fetchManagementDashboard: vi.fn(),
}))

vi.mock('../api/homeContent.js', () => ({
  fetchManagedHomeContent: vi.fn(),
  updateManagedHomeContent: vi.fn(),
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

import { fetchAdminAccess } from '../api/accounts.js'
import { fetchManagedCategories } from '../api/categories.js'
import { fetchManagementDashboard } from '../api/dashboard.js'
import { fetchManagedHomeContent } from '../api/homeContent.js'
import { fetchProducts } from '../api/managementProducts.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import { fetchManagedOrders } from '../api/orders.js'
import {
  fetchDispatchBoxes,
  fetchMelhorEnvioConnection,
  fetchMelhorEnvioServices,
  fetchShippingOrigin,
  fetchShippingSettings,
} from '../api/managementShipping.js'
import {
  fetchManagedPaymentAttempts,
  fetchManagedPaymentIncidents,
  fetchManagedPaymentSettings,
} from '../api/payments.js'

function page(path = '/management') {
  return (
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/management" element={<Management />} />
        <Route path="/management/categories" element={<Management />} />
        <Route path="/management/products" element={<Management />} />
        <Route path="/management/listings" element={<Management />} />
        <Route path="/management/shipping" element={<Management />} />
        <Route path="/management/orders" element={<Management />} />
        <Route path="/management/payments" element={<Management />} />
        <Route path="/management/home" element={<Management />} />
        <Route path="/account/login" element={<p>Login</p>} />
        <Route path="/account" element={<p>Conta</p>} />
        <Route path="/account/verify-email" element={<p>Verificação</p>} />
        <Route path="/" element={<p>Catálogo</p>} />
      </Routes>
    </MemoryRouter>
  )
}

function renderPage(path = '/management') {
  return render(page(path))
}

function managedCategory(overrides) {
  return {
    id: 1,
    name: 'Categoria secreta A',
    description: 'Rascunho privado da conta A',
    slug: 'categoria-secreta-a',
    parent_id: null,
    sort_order: 0,
    is_active: true,
    effective_active: true,
    blocked_by: null,
    path: 'Categoria secreta A',
    depth: 0,
    created_at: '2026-12-13T12:00:00+00:00',
    updated_at: '2026-12-13T12:00:00+00:00',
    ...overrides,
  }
}

function dashboardFixture() {
  return {
    environment: 'sandbox',
    is_sandbox: true,
    financial_scope: 'commercial_revenue',
    generated_at: '2026-12-27T15:00:00+00:00',
    timezone: 'America/Sao_Paulo',
    period: {
      key: '7d',
      start: '2026-12-21',
      end: '2026-12-27',
      days: 7,
    },
    audience: {
      enabled: true,
      visits: 10,
      estimated_daily_unique_sum: 8,
      series: [
        '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24',
        '2026-12-25', '2026-12-26', '2026-12-27',
      ].map((date, index) => ({
        date,
        visits: index === 0 ? 10 : 0,
        estimated_daily_unique: index === 0 ? 8 : 0,
      })),
    },
    sales: {
      reference: 'paid_at',
      paid_orders: 2,
      revenue: '290.00',
      average_ticket: '145.00',
      product_subtotal: '250.00',
      contracted_shipping: '40.00',
      series: [
        '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24',
        '2026-12-25', '2026-12-26', '2026-12-27',
      ].map((date, index) => ({
        date,
        paid_orders: index === 1 ? 2 : 0,
        revenue: index === 1 ? '290.00' : '0.00',
      })),
    },
    orders: {
      reference: 'created_at',
      statuses: {
        awaiting_payment: 1,
        paid: 2,
        cancelled: 1,
        expired: 1,
      },
    },
    shipping: {
      reference: 'paid_at',
      stages: {
        not_started: 1,
        cart: 0,
        purchased: 0,
        label_generated: 1,
        partially_posted: 0,
        posted: 0,
        delivered: 0,
        attention: 0,
        review: 0,
      },
      posted_or_delivered: 0,
      awaiting_action_or_shipment: 2,
    },
    pending_classification: { paid_orders: 0, total: '0.00' },
    financial_review: { paid_orders: 0, total: '0.00' },
  }
}

function deferred() {
  let resolve
  let reject
  const promise = new Promise((resolveFn, rejectFn) => {
    resolve = resolveFn
    reject = rejectFn
  })
  return { promise, resolve, reject }
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'user@example.com', display_name: 'User' },
    capabilities: { can_access_admin: true },
    verificationRequired: false,
    refresh: vi.fn(),
    logout: vi.fn(),
  }
  fetchAdminAccess.mockResolvedValue({ kind: 'allowed', status: 200 })
  fetchManagedCategories.mockResolvedValue({
    kind: 'ok',
    status: 200,
    categories: [],
  })
  fetchProducts.mockResolvedValue({
    kind: 'ok',
    status: 200,
    products: [],
    count: 0,
    page: 1,
    pages: 0,
  })
  fetchManagementDashboard.mockResolvedValue({
    kind: 'ok',
    status: 200,
    dashboard: dashboardFixture(),
  })
  fetchManagedHomeContent.mockResolvedValue({
    kind: 'ok',
    status: 200,
    content: {
      ...DEFAULT_HOME_CONTENT,
      version: 0,
      updated_at: null,
    },
  })
  fetchShippingSettings.mockResolvedValue({
    kind: 'ok',
    status: 200,
    settings: {
      id: 1,
      reservation_minutes: 30,
      quote_ttl_minutes: 15,
      packing_algorithm_version: 'v1',
      version: 0,
      created_at: '2026-12-19T12:00:00+00:00',
      updated_at: '2026-12-19T12:00:00+00:00',
    },
  })
  fetchShippingOrigin.mockResolvedValue({ kind: 'ok', status: 200, origin: null })
  fetchDispatchBoxes.mockResolvedValue({ kind: 'ok', status: 200, boxes: [] })
  fetchMelhorEnvioConnection.mockResolvedValue({
    kind: 'ok',
    status: 200,
    connection: {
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
    },
  })
  fetchMelhorEnvioServices.mockResolvedValue({ kind: 'ok', status: 200, services: [] })
  fetchManagedOrders.mockResolvedValue({
    kind: 'ok',
    status: 200,
    count: 0,
    page: 1,
    pageSize: 20,
    pages: 0,
    results: [],
  })
  fetchManagedPaymentSettings.mockResolvedValue({
    kind: 'ok',
    status: 200,
    settings: {
      id: 1,
      card_enabled: false,
      pix_enabled: false,
      pix_discount_percent: '0.0000',
      max_installments: 0,
      seller_absorbs_installments: false,
      store_surcharge_enabled: false,
      rates: [],
      version: 0,
      created_at: '2026-12-23T12:00:00+00:00',
      updated_at: '2026-12-23T12:00:00+00:00',
    },
  })
  fetchManagedPaymentAttempts.mockResolvedValue({
    kind: 'ok',
    status: 200,
    count: 0,
    page: 1,
    pageSize: 20,
    pages: 0,
    results: [],
  })
  fetchManagedPaymentIncidents.mockResolvedValue({
    kind: 'ok',
    status: 200,
    count: 0,
    page: 1,
    pageSize: 20,
    pages: 0,
    results: [],
  })
})

describe('Management', () => {
  it('shows loading without protected content', () => {
    auth.status = 'loading'
    renderPage()

    expect(screen.getByRole('status')).toHaveTextContent(/Verificando acesso/i)
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
    expect(fetchAdminAccess).not.toHaveBeenCalled()
  })

  it('redirects an anonymous session to the fixed login route', async () => {
    auth.status = 'anonymous'
    renderPage()

    expect(await screen.findByText('Login')).toBeInTheDocument()
    expect(fetchAdminAccess).not.toHaveBeenCalled()
  })

  it('shows verification instructions for a pending e-mail', () => {
    auth.status = 'anonymous'
    auth.verificationRequired = true
    renderPage()

    expect(
      screen.getByRole('link', { name: /instruções de confirmação/i }),
    ).toHaveAttribute('href', '/account/verify-email')
    expect(screen.queryByText('Login')).not.toBeInTheDocument()
  })

  it('renders the authorized panel with user identification and navigation', async () => {
    renderPage()

    expect(await screen.findByText('user@example.com')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Administração' }),
    ).toBeInTheDocument()
    expect(screen.getByText('User')).toBeInTheDocument()
    expect(screen.getByText('user@example.com')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Minha conta' })).toHaveAttribute(
      'href',
      '/account',
    )
    expect(screen.getByRole('link', { name: 'Voltar ao catálogo' })).toHaveAttribute(
      'href',
      '/',
    )
    expect(screen.getByRole('link', { name: 'Categorias' })).toHaveAttribute(
      'href',
      '/management/categories',
    )
    expect(fetchAdminAccess).toHaveBeenCalledTimes(1)
  })

  it('keeps the access grant stable under StrictMode', async () => {
    render(<StrictMode>{page('/management/categories')}</StrictMode>)

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { name: 'Categorias' }),
      ).toBeInTheDocument()
    })
    await waitFor(() => expect(fetchManagedCategories).toHaveBeenCalled())
    await act(async () => {})
    const calls = fetchAdminAccess.mock.calls.length
    expect(calls).toBeGreaterThan(0)
    expect(calls).toBeLessThanOrEqual(2)

    await act(async () => {})
    expect(fetchAdminAccess).toHaveBeenCalledTimes(calls)
  })

  it('keeps the access gate on the categories route and renders its section', async () => {
    renderPage('/management/categories')

    expect(await screen.findByText('user@example.com')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Administração' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Categorias' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(screen.getByRole('heading', { name: 'Categorias' })).toBeInTheDocument()
    expect(fetchAdminAccess).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(fetchManagedCategories).toHaveBeenCalledTimes(1))
  })

  it('does not render categories content for an anonymous direct visit', async () => {
    auth.status = 'anonymous'
    renderPage('/management/categories')

    expect(await screen.findByText('Login')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Categorias' })).not.toBeInTheDocument()
    expect(fetchAdminAccess).not.toHaveBeenCalled()
  })

  it('keeps the access gate on the shipping route and renders the Frete menu entry', async () => {
    renderPage('/management/shipping')

    expect(await screen.findByText('user@example.com')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'Frete' })
    expect(link).toHaveAttribute('href', '/management/shipping')
    expect(link).toHaveAttribute('aria-current', 'page')
    expect(
      await screen.findByRole('heading', { name: 'Origem' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Caixas' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Política' })).toBeInTheDocument()
    expect(fetchShippingSettings).toHaveBeenCalledTimes(1)
    expect(fetchShippingOrigin).toHaveBeenCalledTimes(1)
    expect(fetchDispatchBoxes).toHaveBeenCalledTimes(1)
  })

  it('keeps the access gate on the home content route and renders the Página inicial menu entry', async () => {
    renderPage('/management/home')

    expect(await screen.findByText('user@example.com')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'Página inicial' })
    expect(link).toHaveAttribute('href', '/management/home')
    expect(link).toHaveAttribute('aria-current', 'page')
    expect(
      await screen.findByRole('heading', { name: 'Página inicial' }),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(fetchManagedHomeContent).toHaveBeenCalledTimes(1)
    })
    expect(await screen.findByText('Versão 0')).toBeInTheDocument()
  })

  it('keeps the access gate on the payments route and renders the Pagamentos menu entry', async () => {
    renderPage('/management/payments')

    expect(await screen.findByText('user@example.com')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'Pagamentos' })
    expect(link).toHaveAttribute('href', '/management/payments')
    expect(link).toHaveAttribute('aria-current', 'page')
    expect(
      await screen.findByRole('heading', { name: 'Pagamentos' }),
    ).toBeInTheDocument()
    expect(fetchManagedPaymentSettings).toHaveBeenCalledTimes(1)
  })

  it('keeps the access gate on the products route and drops the draft on identity change', async () => {
    const { rerender } = renderPage('/management/products')
    const user = userEvent.setup()

    expect(
      await screen.findByRole('heading', { name: 'Produtos' }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Novo produto' }))
    await user.type(screen.getByLabelText('Nome'), 'Rascunho privado A')
    expect(screen.getByLabelText('Nome')).toHaveValue('Rascunho privado A')

    fetchAdminAccess.mockResolvedValueOnce({ kind: 'denied', status: 403 })
    auth = {
      ...auth,
      user: { id: 2, email: 'b@example.com', display_name: 'B' },
      capabilities: { can_access_admin: false },
    }
    rerender(page('/management/products'))

    expect(await screen.findByRole('alert')).toHaveTextContent(/Acesso negado/i)
    expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
    expect(fetchProducts).toHaveBeenCalled()
  })

  it('opens another administrator on the products route and revokes the capability', async () => {
    const { rerender } = renderPage('/management/products')
    const user = userEvent.setup()

    await screen.findByRole('heading', { name: 'Produtos' })
    await user.click(screen.getByRole('button', { name: 'Novo produto' }))
    await user.type(screen.getByLabelText('Nome'), 'Rascunho privado A')

    auth = {
      ...auth,
      user: { id: 3, email: 'c@example.com', display_name: 'C' },
    }
    rerender(page('/management/products'))

    expect(await screen.findByText('c@example.com')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
    })
    expect(
      await screen.findByRole('heading', { name: 'Produtos' }),
    ).toBeInTheDocument()

    fetchAdminAccess.mockResolvedValueOnce({ kind: 'denied', status: 403 })
    auth = {
      ...auth,
      capabilities: { can_access_admin: false },
    }
    rerender(page('/management/products'))

    expect(await screen.findByRole('alert')).toHaveTextContent(/Acesso negado/i)
    expect(screen.queryByRole('heading', { name: 'Produtos' })).not.toBeInTheDocument()
  })

  it('hides the previous account list and draft as soon as another account takes over', async () => {
    fetchManagedCategories.mockResolvedValue({
      kind: 'ok',
      status: 200,
      categories: [managedCategory()],
    })
    const { rerender } = renderPage('/management/categories')
    const user = userEvent.setup()

    expect(await screen.findByRole('heading', { name: 'Categoria secreta A' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await user.clear(screen.getByLabelText('Nome'))
    await user.type(screen.getByLabelText('Nome'), 'Rascunho privado da A')

    fetchAdminAccess.mockResolvedValueOnce({ kind: 'denied', status: 403 })
    auth = {
      ...auth,
      user: { id: 2, email: 'bia@example.com', display_name: 'Bia' },
      capabilities: {},
    }
    rerender(page('/management/categories'))

    expect(screen.queryByRole('heading', { name: 'Categoria secreta A' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
    expect(await screen.findByRole('alert')).toHaveTextContent(/Acesso negado/i)
    expect(fetchAdminAccess).toHaveBeenCalledTimes(2)
  })

  it('opens another administrator without the previous draft and ignores its stale list', async () => {
    const staleList = deferred()
    fetchManagedCategories
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        categories: [managedCategory()],
      })
      .mockImplementationOnce(() => staleList.promise)
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        categories: [
          managedCategory({
            id: 7,
            name: 'Categoria B',
            slug: 'categoria-b',
            path: 'Categoria B',
          }),
        ],
      })
    const { rerender } = renderPage('/management/categories')
    const user = userEvent.setup()

    expect(await screen.findByRole('heading', { name: 'Categoria secreta A' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await user.type(screen.getByLabelText('Nome'), ' (rascunho privado)')
    await user.click(screen.getByRole('button', { name: 'Atualizar lista' }))

    auth = {
      ...auth,
      user: {
        id: 3,
        email: 'outro-admin@example.com',
        display_name: 'Outro admin',
      },
    }
    rerender(page('/management/categories'))

    expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
    expect(await screen.findByText('outro-admin@example.com')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Categoria B' })).toBeInTheDocument()

    await act(async () => {
      staleList.resolve({
        kind: 'ok',
        status: 200,
        categories: [managedCategory()],
      })
    })

    expect(screen.queryByRole('heading', { name: 'Categoria secreta A' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Categoria B' })).toBeInTheDocument()
    expect(fetchAdminAccess).toHaveBeenCalledTimes(2)
  })

  it('revalidates and hides private state when the same account loses admin capability', async () => {
    fetchManagedCategories.mockResolvedValue({
      kind: 'ok',
      status: 200,
      categories: [managedCategory()],
    })
    const { rerender } = renderPage('/management/categories')
    const user = userEvent.setup()

    expect(await screen.findByRole('heading', { name: 'Categoria secreta A' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Editar' }))
    await user.type(screen.getByLabelText('Nome'), ' (rascunho privado)')

    fetchAdminAccess.mockResolvedValueOnce({ kind: 'denied', status: 403 })
    auth = { ...auth, capabilities: {} }
    rerender(page('/management/categories'))

    expect(screen.queryByRole('heading', { name: 'Categoria secreta A' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Nome')).not.toBeInTheDocument()
    expect(await screen.findByRole('alert')).toHaveTextContent(/Acesso negado/i)
    expect(fetchAdminAccess).toHaveBeenCalledTimes(2)
  })

  it('ignores a late access grant from the previous account', async () => {
    const previousAccess = deferred()
    fetchAdminAccess
      .mockImplementationOnce(() => previousAccess.promise)
      .mockResolvedValueOnce({ kind: 'denied', status: 403 })
    const { rerender } = renderPage('/management/categories')

    auth = {
      ...auth,
      user: { id: 2, email: 'bia@example.com', display_name: 'Bia' },
      capabilities: {},
    }
    rerender(page('/management/categories'))

    expect(await screen.findByRole('alert')).toHaveTextContent(/Acesso negado/i)
    await act(async () => {
      previousAccess.resolve({ kind: 'allowed', status: 200 })
    })

    expect(screen.getByRole('alert')).toHaveTextContent(/Acesso negado/i)
    expect(screen.queryByText('User')).not.toBeInTheDocument()
  })

  it('opens and closes the mobile menu with Escape', async () => {
    renderPage()
    await screen.findByText('user@example.com')
    const user = userEvent.setup()
    const button = screen.getByRole('button', { name: 'Abrir menu' })

    await user.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    expect(document.querySelector('.admin-layout')).toHaveClass('is-menu-open')
    expect(document.body).toHaveClass('admin-menu-open')

    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(button).toHaveAttribute('aria-expanded', 'false')
    })
    expect(document.querySelector('.admin-layout')).not.toHaveClass('is-menu-open')
    expect(document.body).not.toHaveClass('admin-menu-open')
  })

  it('shows access denied without the protected content', async () => {
    fetchAdminAccess.mockResolvedValue({ kind: 'denied', status: 403 })
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent(/Acesso negado/i)
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
    expect(screen.queryByText('Área administrativa')).not.toBeInTheDocument()
  })

  it('shows the endpoint verification requirement without granting access', async () => {
    fetchAdminAccess.mockResolvedValue({
      kind: 'verification_required',
      status: 403,
    })
    renderPage()

    expect(
      await screen.findByRole('link', { name: /Ver instruções de confirmação/i }),
    ).toHaveAttribute('href', '/account/verify-email')
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
  })

  it('treats a network failure as unavailable and retries without logout', async () => {
    fetchAdminAccess.mockResolvedValue({ kind: 'network', status: 0 })
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Não foi possível confirmar o acesso/i,
    )
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
    expect(auth.logout).not.toHaveBeenCalled()

    fetchAdminAccess.mockResolvedValue({ kind: 'allowed', status: 200 })
    await userEvent.setup().click(
      screen.getByRole('button', { name: 'Tentar de novo' }),
    )

    expect(fetchAdminAccess).toHaveBeenCalledTimes(2)
    expect(
      await screen.findByRole('heading', { name: 'Administração' }),
    ).toBeInTheDocument()
  })

  it('shows an expired session from the access endpoint separately', async () => {
    fetchAdminAccess.mockResolvedValue({ kind: 'anonymous', status: 401 })
    renderPage()

    expect(await screen.findByText('Sua sessão expirou.')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(/Verificando sua sessão/i)
    expect(
      screen.getByRole('link', { name: 'Entrar novamente' }),
    ).toHaveAttribute('href', '/account/login')
    expect(auth.refresh).toHaveBeenCalled()
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument()
  })

  it('shows authentication unavailability separately', () => {
    auth.status = 'unavailable'
    renderPage()

    expect(screen.getByRole('alert')).toHaveTextContent(/indisponível/i)
    expect(fetchAdminAccess).not.toHaveBeenCalled()
  })

  it('renders order management inside the existing admin layout with active navigation', async () => {
    fetchManagedOrders.mockResolvedValue({
      kind: 'ok',
      status: 200,
      count: 1,
      page: 1,
      pageSize: 20,
      pages: 1,
      results: [{
        order_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        status: 'awaiting_payment',
        status_label: 'Aguardando pagamento',
        fulfillment_method: 'carrier_delivery',
        subtotal: '100.00',
        shipping_amount: '20.00',
        total: '120.00',
        item_count: 1,
        created_at: '2026-12-21T22:00:00+00:00',
        reservation_expires_at: '2026-12-21T22:30:00+00:00',
        shipping_progress: {
          stage: 'not_paid',
          label: 'Pagamento não confirmado',
          alert: '',
        },
      }],
    })
    renderPage('/management/orders')

    expect(await screen.findByRole('heading', { name: 'Pedidos' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Pedidos' })).toHaveAttribute(
      'href',
      '/management/orders',
    )
    expect(screen.getByRole('link', { name: 'Pedidos' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(await screen.findByRole('button', {
      name: 'Ver detalhe do pedido aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    })).toBeInTheDocument()
    expect(screen.getAllByText('Aguardando pagamento').length).toBeGreaterThan(0)
    expect(screen.queryByText('52998224725')).not.toBeInTheDocument()
  })
})
