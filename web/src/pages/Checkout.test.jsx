import { useState } from 'react'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AccountPanel from '../components/AccountPanel.jsx'
import Checkout, { CheckoutRedirect } from './Checkout.jsx'
import {
  CHECKOUT_INTENT_KEY,
  clearCheckoutIntent,
} from '../lib/checkoutIntent.js'

let auth
let cart

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../lib/CartContext.jsx', () => ({
  useCart: () => cart,
}))

vi.mock('../api/clients.js', () => ({
  confirmClientProfile: vi.fn(),
  createAddress: vi.fn(),
  fetchAddress: vi.fn(),
  fetchAddresses: vi.fn(),
  fetchClientProfile: vi.fn(),
  fetchReadiness: vi.fn(),
  lookupPostalCode: vi.fn(),
  reviewCheckout: vi.fn(),
  updateAddress: vi.fn(),
  updateClientProfile: vi.fn(),
}))

vi.mock('../api/shippingQuotes.js', () => ({
  calculateShippingQuote: vi.fn(),
  fetchShippingQuote: vi.fn(),
}))

vi.mock('../api/orders.js', () => ({
  createOrder: vi.fn(),
  fetchOrders: vi.fn(),
  fetchOrder: vi.fn(),
  cancelOrder: vi.fn(),
  fetchManagedOrders: vi.fn(),
  fetchManagedOrder: vi.fn(),
  cancelManagedOrder: vi.fn(),
}))

import {
  createAddress,
  fetchAddress,
  fetchAddresses,
  fetchClientProfile,
  fetchReadiness,
  lookupPostalCode,
  reviewCheckout,
  updateAddress,
  updateClientProfile,
} from '../api/clients.js'
import { calculateShippingQuote } from '../api/shippingQuotes.js'
import { createOrder } from '../api/orders.js'
import { CLIENTS_CHANGED_EVENT } from '../lib/clientEvents.js'
import { ORDER_INTENT_KEY, saveOrderIntent } from '../lib/orderIntent.js'

const PRODUCT = {
  id: 1,
  slug: 'faca-teste',
  name: 'Faca Teste',
  detail: '8″ · Teste',
  price: '100.00',
  image: '',
  category: 'facas',
}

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
  district: 'Bela Vista',
  city: 'Campinas',
}

const NEW_ADDRESS = {
  ...HOME,
  id: 9,
  label: 'Novo',
  street: 'Rua Nova',
}

function makeCart(quantities = { [PRODUCT.slug]: 2 }, overrides = {}) {
  const productBySlug = new Map([[PRODUCT.slug, PRODUCT]])
  const keys = Object.keys(quantities)
  const count = quantities[PRODUCT.slug]
  const defaultActive = keys.length === 1 && Number.isInteger(count) && count > 0
  const mockLegacy = keys
    .filter(slug => slug !== PRODUCT.slug)
    .map(slug => ({ slug, count: quantities[slug], product: null }))
  const defaultItem = {
    key: 'single:10:3:[]',
    listingId: 10,
    kind: 'single',
    variantId: 3,
    quantity: defaultActive ? count : 1,
    options: [],
  }
  const defaultLine = singleLine({
    name: PRODUCT.name,
    detail: PRODUCT.detail,
    unitPrice: PRODUCT.price,
    unitTotalCents: 10000 * (defaultActive ? count : 1),
    quantity: defaultActive ? count : 1,
    purchaseLimit: null,
    optionLabels: [],
  })
  const listingItems = overrides.listingItems
    ?? overrides.items
    ?? (defaultActive ? [defaultItem] : [])
  const listingLines = overrides.listingLines
    ?? (defaultActive ? [defaultLine] : [])
  const listingStatus = overrides.listingStatus
    ?? (listingItems.length > 0 ? 'ready' : 'idle')
  const blocked = overrides.blocked
    ?? (keys.length > 0 && !defaultActive)
  return {
    productBySlug,
    quantities,
    purchasable: [],
    legacy: mockLegacy,
    legacyMockItems: mockLegacy,
    legacyListingItems: [],
    units: keys.length > 0 ? Object.values(quantities).reduce((sum, value) => sum + value, 0) : 0,
    subtotalCents: defaultActive ? 10000 * count : 0,
    add: vi.fn(),
    change: vi.fn(),
    remove: vi.fn(),
    addListing: vi.fn(),
    changeListing: vi.fn(),
    removeListing: vi.fn(),
    clearListingCart: vi.fn(),
    removeLegacyMock: vi.fn(),
    removeLegacyListing: vi.fn(),
    retryListingItems: vi.fn(),
    ...overrides,
    items: overrides.items ?? listingItems,
    listingItems,
    listingLines,
    listingStatus,
    blocked,
  }
}

function singleLine(overrides = {}) {
  return {
    key: 'single:10:3:[]',
    listingId: 10,
    kind: 'single',
    slug: 'faca-heineken',
    variantId: 3,
    quantity: 1,
    options: [],
    optionLabels: [],
    status: 'ok',
    reason: null,
    notice: null,
    name: 'Faca Heineken',
    detail: '9 polegadas',
    unitPrice: '299.90',
    unitTotalCents: 29990,
    purchaseLimit: 2,
    image: null,
    ...overrides,
  }
}

function kitLine(overrides = {}) {
  return {
    key: 'kit:20:[]',
    listingId: 20,
    kind: 'kit',
    slug: 'kit-churrasco',
    variantId: null,
    quantity: 1,
    options: [],
    optionLabels: [],
    status: 'ok',
    reason: null,
    notice: null,
    name: 'Kit Churrasco',
    detail: '2 itens',
    unitPrice: '199.90',
    unitTotalCents: 19990,
    purchaseLimit: null,
    image: null,
    ...overrides,
  }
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

function OrderDetailProbe() {
  const { orderId } = useParams()
  const location = useLocation()
  return (
    <p>
      Detalhe do pedido {orderId}
      <span data-testid="order-detail-path">{location.pathname}</span>
    </p>
  )
}

function pageTree(props, onRetryCatalog) {
  return (
    <MemoryRouter initialEntries={['/checkout']}>
      <Routes>
        <Route
          path="/checkout"
          element={(
            <Checkout
              catalogStatus="success"
              onRetryCatalog={onRetryCatalog}
              {...props}
            />
          )}
        />
        <Route path="/" element={<p>Catálogo</p>} />
        <Route path="/account" element={<p>Minha conta</p>} />
        <Route path="/account/login" element={<p>Tela de entrar</p>} />
        <Route path="/account/signup" element={<p>Criar conta</p>} />
        <Route path="/account/verify-email" element={<p>Confirmar e-mail</p>} />
        <Route path="/account/orders/:orderId" element={<OrderDetailProbe />} />
      </Routes>
    </MemoryRouter>
  )
}

function renderPage(props = {}) {
  const onRetryCatalog = vi.fn()
  const result = render(pageTree(props, onRetryCatalog))
  return {
    ...result,
    onRetryCatalog,
    rerenderPage: nextProps => result.rerender(
      pageTree({ ...props, ...nextProps }, onRetryCatalog),
    ),
  }
}

function renderPageWithCart(props = {}) {
  const onRetryCatalog = vi.fn()
  const result = render(pageTree(props, onRetryCatalog))
  return {
    ...result,
    onRetryCatalog,
    rerenderPage: nextProps => result.rerender(
      pageTree({ ...props, ...nextProps }, onRetryCatalog),
    ),
  }
}

function PanelHarness() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>abrir painel</button>
      <AccountPanel open={open} onClose={() => setOpen(false)} />
    </>
  )
}

function renderWithPanel() {
  return render(
    <MemoryRouter initialEntries={['/checkout']}>
      <Routes>
        <Route
          path="/checkout"
          element={<Checkout catalogStatus="success" onRetryCatalog={vi.fn()} />}
        />
        <Route path="/" element={<p>Catálogo</p>} />
      </Routes>
      <PanelHarness />
    </MemoryRouter>,
  )
}

function notifyProfileChanged(uncertain = false) {
  window.dispatchEvent(new CustomEvent(CLIENTS_CHANGED_EVENT, {
    detail: { kind: 'profile', id: null, uncertain },
  }))
}

async function selectAddress(user, label = 'Casa') {
  await user.click(screen.getByRole('button', { name: `Selecionar endereço ${label}` }))
}

async function requestReview(user) {
  await user.click(screen.getByRole('button', { name: 'Revisar dados' }))
}

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

async function fillManualAddress(user) {
  await user.type(screen.getByLabelText('Logradouro'), 'Rua Nova')
  await user.type(screen.getByLabelText('Número'), '10')
  await user.type(screen.getByLabelText('Bairro'), 'Centro')
  await user.type(screen.getByLabelText('Cidade'), 'São Paulo')
  await user.selectOptions(screen.getByLabelText('UF'), 'SP')
}

beforeEach(() => {
  vi.resetAllMocks()
  clearCheckoutIntent()
  sessionStorage.clear()
  localStorage.removeItem(ORDER_INTENT_KEY)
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
  cart = makeCart()
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
  fetchAddresses.mockResolvedValue(listResponse([]))
  fetchReadiness.mockResolvedValue({
    kind: 'ok',
    status: 200,
    ready: true,
    missing: [],
  })
  lookupPostalCode.mockResolvedValue({ kind: 'unavailable', status: 503 })
  createAddress.mockResolvedValue({
    kind: 'ok',
    status: 201,
    address: NEW_ADDRESS,
  })
  updateAddress.mockResolvedValue({ kind: 'ok', status: 200, address: HOME })
  updateClientProfile.mockResolvedValue({
    kind: 'ok',
    status: 200,
    profile: { ...PROFILE, phone: '1132345678' },
  })
  fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: HOME })
  reviewCheckout.mockResolvedValue({
    kind: 'ok',
    status: 200,
    ready: true,
    profile: PROFILE,
    address: HOME,
  })
  calculateShippingQuote.mockResolvedValue({
    kind: 'ok',
    status: 201,
    quote: {
      quote_id: '123e4567-e89b-12d3-a456-426614174000',
      expires_at: '2099-01-01T12:00:00+00:00',
      subtotal: '200.00',
      options: [{
        service_id: 10,
        company_name: 'Correios',
        service_name: 'PAC',
        custom_price: '20.00',
        custom_delivery_time: 4,
        total_estimated: '220.00',
      }],
    },
  })
  createOrder.mockResolvedValue({
    kind: 'ok',
    status: 201,
    replayed: false,
    order: {
      order_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    },
  })
})

describe('Checkout cart and catalog states', () => {
  it('shows empty-cart guidance and a catalog link without login', async () => {
    cart = makeCart({})
    renderPage()

    expect(await screen.findByText('Seu carrinho está vazio.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voltar ao catálogo' })).toHaveAttribute('href', '/')
    expect(screen.queryByRole('link', { name: 'Entrar' })).not.toBeInTheDocument()
  })

  it('does not treat catalog loading or error as a valid empty cart', async () => {
    const loading = renderPage({ catalogStatus: 'loading' })
    expect(screen.getByText('Carregando o catálogo…')).toBeInTheDocument()
    expect(screen.queryByText('Seu carrinho está vazio.')).not.toBeInTheDocument()
    expect(cart.quantities).toEqual({ [PRODUCT.slug]: 2 })
    loading.unmount()

    const error = renderPage({ catalogStatus: 'error' })
    expect(screen.getByText('Não foi possível carregar o catálogo.')).toBeInTheDocument()
    expect(screen.queryByText('Seu carrinho está vazio.')).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(error.onRetryCatalog).toHaveBeenCalledTimes(1)
    expect(cart.quantities).toEqual({ [PRODUCT.slug]: 2 })
  })
})

describe('Checkout identification and buyer data', () => {
  it('marks the fixed intent and shows the existing login/signup links when anonymous', async () => {
    auth.status = 'anonymous'
    renderPage()

    expect(await screen.findByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(screen.getByRole('link', { name: 'Criar conta' })).toHaveAttribute('href', '/account/signup')
    await waitFor(() => {
      expect(sessionStorage.getItem(CHECKOUT_INTENT_KEY)).toBe('checkout')
    })
  })

  it('keeps the existing email-confirmation route when verification is required', async () => {
    auth.status = 'anonymous'
    auth.verificationRequired = true
    renderPage()

    expect(await screen.findByRole('link', { name: 'Ver instruções de confirmação' }))
      .toHaveAttribute('href', '/account/verify-email')
  })

  it('renders the existing profile form when the buyer has no profile', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: null })
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Confirme seu cadastro comercial' })).toBeInTheDocument()
    expect(screen.queryByText('Dados revisados')).not.toBeInTheDocument()
  })

  it('shows masked buyer data without asking a complete buyer to fill the form again', async () => {
    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByText('Pessoa física (PF)')).toBeInTheDocument()
    expect(screen.getByText('***.***.***-25')).toBeInTheDocument()
    expect(screen.getByText('11912345678')).toBeInTheDocument()
    expect(screen.queryByLabelText('Nome completo')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Editar dados' }))
    expect(await screen.findByRole('heading', { name: 'Dados confirmados' })).toBeInTheDocument()
    expect(screen.getByLabelText('Nome completo')).toHaveValue('Ana Exemplo')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
  })
})

describe('Checkout address shell', () => {
  it('does not select the first address and exposes real pagination', async () => {
    const user = userEvent.setup()
    fetchAddresses
      .mockResolvedValueOnce(listResponse([HOME], 1, true))
      .mockResolvedValueOnce(listResponse([WORK], 2, false))
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Endereço' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Selecionar endereço Casa' }))
      .toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    expect(await screen.findByRole('button', { name: 'Selecionar endereço Trabalho' })).toBeInTheDocument()
    expect(screen.getByText('Página 2')).toBeInTheDocument()
  })

  it('shows a newly created address for explicit selection without auto-selecting it', async () => {
    const user = userEvent.setup()
    fetchAddresses
      .mockResolvedValueOnce(listResponse([]))
      .mockResolvedValue(listResponse([NEW_ADDRESS]))
    renderPage()

    expect(await screen.findByText('Você ainda não tem endereços.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Adicionar endereço' }))
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await fillManualAddress(user)
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText('Adicionado agora')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Selecionar endereço recém-adicionado Novo' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
  })
})

describe('Checkout navigation shell', () => {
  it('is reachable directly and focuses the page heading with identifiable steps', async () => {
    renderPage()

    const heading = await screen.findByRole('heading', { name: 'Checkout' })
    await waitFor(() => expect(heading).toHaveFocus())
    const steps = screen.getByRole('list', { name: 'Etapas do checkout' })
    const current = within(steps).getAllByRole('listitem').filter(
      item => item.getAttribute('aria-current') === 'step',
    )
    expect(current).toHaveLength(1)
    expect(current[0]).toHaveTextContent('Endereço')
  })

  it('lets the buyer go back through completed steps to change cart, address and data', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    const steps = () => screen.getByRole('list', { name: 'Etapas do checkout' })
    const currentStep = () => within(steps()).getAllByRole('listitem').find(
      item => item.getAttribute('aria-current') === 'step',
    )
    expect(currentStep()).toHaveTextContent('Revisão')

    const dialog = document.createElement('dialog')
    dialog.id = 'cart'
    document.body.append(dialog)
    const show = vi.spyOn(dialog, 'showModal')
    await user.click(within(steps()).getByRole('button', { name: 'Carrinho' }))
    expect(show).toHaveBeenCalledTimes(1)
    dialog.remove()

    await user.click(within(steps()).getByRole('button', { name: 'Endereço' }))
    expect(await screen.findByRole('heading', { name: 'Endereço' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Selecionar endereço Casa' }))
      .toHaveAttribute('aria-pressed', 'true')
    expect(currentStep()).toHaveTextContent('Endereço')
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()

    await user.click(within(steps()).getByRole('button', { name: 'Dados' }))
    expect(await screen.findByRole('heading', { name: 'Dados confirmados' })).toBeInTheDocument()
    expect(currentStep()).toHaveTextContent('Dados')
  })

  it('opens account management from the completed identification step', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    const steps = screen.getByRole('list', { name: 'Etapas do checkout' })

    await user.click(within(steps).getByRole('button', { name: 'Identificação' }))

    expect(await screen.findByText('Minha conta')).toBeInTheDocument()
  })
})

describe('Checkout review', () => {
  async function prepareReview(user) {
    fetchAddresses.mockResolvedValue(listResponse([HOME, WORK]))
    renderPage()
    expect(await screen.findByRole('button', { name: 'Selecionar endereço Casa' })).toBeInTheDocument()
    await selectAddress(user, 'Casa')
    await requestReview(user)
  }

  it('only reviews after an explicit selection', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })

    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
    expect(reviewCheckout).not.toHaveBeenCalled()

    await selectAddress(user)
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeEnabled()
  })

  it('posts the selected id and shows Dados revisados with current items', async () => {
    const user = userEvent.setup()
    await prepareReview(user)

    expect(await screen.findByRole('heading', { name: 'Dados revisados' })).toBeInTheDocument()
    expect(reviewCheckout).toHaveBeenCalledWith(3, expect.anything())
    expect(screen.getByText('Pessoa física (PF)')).toBeInTheDocument()
    expect(screen.getByText('***.***.***-25')).toBeInTheDocument()
    expect(screen.getByText('11912345678')).toBeInTheDocument()
    expect(screen.getByText(/Avenida Exemplo/)).toBeInTheDocument()
    expect(screen.getByText(/Faca Teste/)).toBeInTheDocument()
    expect(screen.getByText('2 un.')).toBeInTheDocument()
    expect(screen.getByText(/o pedido fica aguardando pagamento/i)).toBeInTheDocument()
    const orderSummary = screen.getByRole('complementary', { name: 'Resumo do pedido' })
    expect(within(orderSummary).getByText('Subtotal').parentElement).toHaveTextContent('R$ 200,00')
    expect(within(orderSummary).getByText('Total estimado').parentElement).toHaveTextContent('Após escolher o frete')
    expect(screen.getByRole('heading', { name: 'Frete' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Calcular frete' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Editar dados' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Editar endereço' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Voltar ao carrinho' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Dados' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Endereço' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeDisabled()
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Dados revisados' })).toHaveFocus())
  })

  it('shows the product thumbnail in the order summary', async () => {
    cart = makeCart({ [PRODUCT.slug]: 2 }, {
      listingLines: [singleLine({ quantity: 2, image: '/api/listings/faca-teste/image/' })],
    })
    await prepareReview(userEvent.setup())

    const summary = screen.getByRole('complementary', { name: 'Resumo do pedido' })
    expect(summary.querySelector('img')).toHaveAttribute(
      'src', '/api/listings/faca-teste/image/',
    )
  })

  it('invalidates a ready review when the cart quantity changes', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const view = renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    cart = makeCart({ [PRODUCT.slug]: 4 })
    view.rerenderPage()

    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(screen.getByText(/itens do carrinho mudaram/i)).toBeInTheDocument()
  })

  it('invalidates after a confirmed profile save', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    await user.click(screen.getByRole('button', { name: 'Dados' }))
    const phone = screen.getByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '(11) 3234-5678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(screen.getByText('Dados atualizados.')).toBeInTheDocument()
  })

  it('invalidates after a confirmed selected-address edit', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    updateAddress.mockResolvedValue({
      kind: 'ok',
      status: 200,
      address: { ...HOME, city: 'Campinas' },
    })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    await user.click(screen.getByRole('button', { name: 'Endereço' }))
    await user.click(await screen.findByRole('button', { name: 'Editar endereço Casa' }))
    const city = screen.getByLabelText('Cidade')
    await user.clear(city)
    await user.type(city, 'Campinas')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(screen.getByText('Endereço atualizado.')).toBeInTheDocument()
  })

  it('invalidates and clears selection after an uncertain selected-address edit', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    updateAddress.mockResolvedValue({ kind: 'network', status: 0 })

    await user.click(screen.getByRole('button', { name: 'Endereço' }))
    await user.click(await screen.findByRole('button', { name: 'Editar endereço Casa' }))
    const city = screen.getByLabelText('Cidade')
    await user.clear(city)
    await user.type(city, 'Campinas')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(screen.queryByText(/Endereço selecionado/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
  })

  it('invalidates and blocks review after an uncertain profile edit', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    updateClientProfile.mockResolvedValue({ kind: 'network', status: 0 })

    await user.click(screen.getByRole('button', { name: 'Dados' }))
    const phone = screen.getByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '(11) 3234-5678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()

    updateClientProfile.mockResolvedValue({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, phone: '1132345678' },
    })
    await user.click(screen.getByRole('button', { name: 'Revisar e salvar os dados novamente' }))
    const retryPhone = await screen.findByLabelText('Telefone com DDD')
    await user.clear(retryPhone)
    await user.type(retryPhone, '(11) 3234-5678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    await waitFor(() => expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeEnabled())
  })

  it('does not let a review replace an open address editor', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    let resolveReview
    reviewCheckout.mockReturnValue(new Promise(resolve => { resolveReview = resolve }))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))

    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    resolveReview({
      kind: 'ok',
      status: 200,
      ready: true,
      profile: PROFILE,
      address: HOME,
    })

    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
  })

  it('keeps an open address draft while an external profile change is re-read', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    const number = screen.getByLabelText('Número')
    await user.clear(number)
    await user.type(number, '2000')

    const read = deferred()
    fetchClientProfile.mockReturnValueOnce(read.promise)
    window.dispatchEvent(new CustomEvent(CLIENTS_CHANGED_EVENT, {
      detail: { kind: 'profile', id: null, uncertain: false },
    }))

    expect(await screen.findByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()

    read.resolve({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, phone: '1132345678' },
    })
    await waitFor(() => {
      expect(screen.queryByText(/Atualizando os dados do comprador/i)).not.toBeInTheDocument()
    })
    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
  })

  it('invalidates on a global profile change and reloads account data', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    const reads = fetchClientProfile.mock.calls.length

    window.dispatchEvent(new CustomEvent(CLIENTS_CHANGED_EVENT, {
      detail: { kind: 'profile', id: null, uncertain: false },
    }))

    await waitFor(() => expect(fetchClientProfile).toHaveBeenCalledTimes(reads + 1))
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
  })

  it('re-reads the chosen address and invalidates on a global address change', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    fetchAddress.mockResolvedValue({
      kind: 'ok',
      status: 200,
      address: { ...HOME, street: 'Rua Atualizada' },
    })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    window.dispatchEvent(new CustomEvent(CLIENTS_CHANGED_EVENT, {
      detail: { kind: 'address', id: HOME.id, uncertain: false },
    }))

    await waitFor(() => expect(fetchAddress).toHaveBeenCalledWith(HOME.id))
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(await screen.findByRole('button', { name: 'Selecionar endereço Casa' }))
      .toHaveAttribute('aria-pressed', 'true')
  })

  it('clears the selection on a global uncertain selected-address event', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    window.dispatchEvent(new CustomEvent(CLIENTS_CHANGED_EVENT, {
      detail: { kind: 'address', id: HOME.id, uncertain: true },
    }))

    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument())
    expect(screen.queryByText(/Endereço selecionado/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
  })

  it('ignores a delayed review A after review B', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME, WORK]))
    const pending = new Map()
    reviewCheckout.mockImplementation(id => new Promise(resolve => {
      pending.set(id, resolve)
    }))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })

    await selectAddress(user, 'Casa')
    await requestReview(user)
    await selectAddress(user, 'Trabalho')
    await requestReview(user)

    pending.get(WORK.id)({
      kind: 'ok',
      status: 200,
      ready: true,
      profile: PROFILE,
      address: WORK,
    })
    await screen.findByRole('heading', { name: 'Dados revisados' })
    pending.get(HOME.id)({
      kind: 'ok',
      status: 200,
      ready: true,
      profile: PROFILE,
      address: HOME,
    })

    await waitFor(() => expect(screen.getByText(/Rua Dois/)).toBeInTheDocument())
    expect(screen.queryByText(/Avenida Exemplo/)).not.toBeInTheDocument()
  })

  it('clears selection and reloads the list on review 404', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    reviewCheckout.mockResolvedValue({ kind: 'not_found', status: 404, code: 'not_found' })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)

    expect(await screen.findByText(/endereço escolhido não foi encontrado/i)).toBeInTheDocument()
    expect(screen.queryByText(/Endereço selecionado/)).not.toBeInTheDocument()
    expect(fetchAddresses.mock.calls.length).toBeGreaterThan(1)
  })

  it('shows safe guidance for incomplete profile or address', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    reviewCheckout.mockResolvedValue({
      kind: 'address_incomplete',
      status: 409,
      code: 'address_incomplete',
      fields: { number: ['Dados incompletos.'] },
    })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)

    expect(await screen.findByText(/Complete o endereço escolhido/i)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
  })

  it('shows safe guidance for an incomplete profile', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    reviewCheckout.mockResolvedValue({
      kind: 'profile_incomplete',
      status: 409,
      code: 'profile_incomplete',
      fields: { phone: ['Dados incompletos.'] },
    })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)

    expect(await screen.findByText(/Complete os dados do comprador/i)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
  })

  it('keeps the selection on a review timeout', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    reviewCheckout.mockResolvedValue({ kind: 'timeout', status: 0 })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)

    expect(await screen.findByText(/Não foi possível revisar os dados agora/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Selecionar endereço Casa' }))
      .toHaveAttribute('aria-pressed', 'true')
  })

  it('reloads the session on review 401 without claiming success', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    reviewCheckout.mockResolvedValue({ kind: 'anonymous', status: 401 })
    renderPage()
    const reads = fetchClientProfile.mock.calls.length
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)

    await waitFor(() => expect(fetchClientProfile.mock.calls.length).toBeGreaterThan(reads))
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
  })

  it('shows the security-session message on review CSRF without success', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    reviewCheckout.mockResolvedValue({ kind: 'csrf', status: 403 })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)

    expect(await screen.findByText(/sessão de segurança expirou/i)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
  })

  it('keeps the selection and cart on review 503 and retries only the read', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    reviewCheckout
      .mockResolvedValueOnce({ kind: 'disabled', status: 503 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        ready: true,
        profile: PROFILE,
        address: HOME,
      })
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)

    expect(await screen.findByText(/Não foi possível revisar os dados agora/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Selecionar endereço Casa' })).toHaveAttribute('aria-pressed', 'true')
    expect(createAddress).not.toHaveBeenCalled()
    expect(updateAddress).not.toHaveBeenCalled()
    expect(updateClientProfile).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Tentar revisar novamente' }))
    expect(await screen.findByRole('heading', { name: 'Dados revisados' })).toBeInTheDocument()
  })

  it('opens the existing cart dialog from the reviewed stage', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    const dialog = document.createElement('dialog')
    dialog.id = 'cart'
    document.body.append(dialog)
    const show = vi.spyOn(dialog, 'showModal')

    await user.click(screen.getByRole('button', { name: 'Carrinho' }))

    expect(show).toHaveBeenCalledTimes(1)
    dialog.remove()
  })

  it('clears selection and review on logout', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const view = renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    auth.status = 'anonymous'
    auth.user = null
    view.rerenderPage()

    expect(await screen.findByRole('link', { name: 'Entrar' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
  })

  it('clears selection and review when a different account becomes active', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const view = renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    auth.user = {
      id: 2,
      email: 'other@example.invalid',
      display_name: 'Outra Pessoa',
    }
    view.rerenderPage()

    expect(await screen.findByText('Pessoa física (PF)')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
  })

  it('shows real cart items, freight and payment placeholders and a disabled finalize', async () => {
    const user = userEvent.setup()
    cart = makeCart()
    await prepareReview(user)

    expect(await screen.findByRole('heading', { name: 'Dados revisados' })).toBeInTheDocument()
    expect(screen.getByText(/Faca Teste/)).toBeInTheDocument()
    expect(screen.getByText('2 un.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Frete' })).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Calcular frete' }),
    ).toBeEnabled()
    expect(screen.getByRole('heading', { name: 'Pagamento' })).toBeInTheDocument()
    expect(
      screen.getByText(
        'Após confirmar o pedido, escolha Pix à vista ou cartão de crédito à vista ou parcelado na tela do pedido.',
      ),
    ).toBeInTheDocument()

    const finalize = screen.getByRole('button', { name: 'Confirmar pedido' })
    expect(finalize).toBeDisabled()
    expect(finalize).toHaveAttribute('aria-describedby', 'checkout-finalize-note')
    expect(document.getElementById('checkout-finalize-note')).toHaveTextContent(
      'Calcule o frete e escolha um serviço para continuar.',
    )

    const requests = [
      reviewCheckout,
      updateClientProfile,
      createAddress,
      updateAddress,
      fetchAddresses,
      fetchClientProfile,
      fetchReadiness,
    ]
    const before = requests.map(fn => fn.mock.calls.length)
    await user.click(finalize)
    expect(requests.map(fn => fn.mock.calls.length)).toEqual(before)
  })

  it('shows listing cart loading without empty-cart or login prompts', async () => {
    cart = makeCart({}, {
      listingItems: [{
        key: 'single:faca-heineken:3', kind: 'single', slug: 'faca-heineken',
        variantId: 3, quantity: 1,
      }],
      listingLines: [],
      listingStatus: 'loading',
    })
    renderPage()

    expect(await screen.findByRole('status')).toHaveTextContent('Carregando itens do carrinho…')
    expect(screen.queryByText('Seu carrinho está vazio.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Revisar dados' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Entrar' })).not.toBeInTheDocument()
  })

  it('shows listing cart resolution error and retries only the resolution', async () => {
    const user = userEvent.setup()
    const retryListingItems = vi.fn()
    cart = makeCart({}, {
      listingItems: [{
        key: 'single:faca-heineken:3', kind: 'single', slug: 'faca-heineken',
        variantId: 3, quantity: 1,
      }],
      listingLines: [],
      listingStatus: 'error',
      retryListingItems,
    })
    const { onRetryCatalog } = renderPage()

    expect(
      await screen.findByText('Não foi possível carregar os itens do carrinho.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Seus itens continuam no carrinho. Tente carregar os detalhes novamente.'),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))

    expect(retryListingItems).toHaveBeenCalledTimes(1)
    expect(onRetryCatalog).not.toHaveBeenCalled()
  })

  it('blocks checkout with unavailable items by name and reason without prices', async () => {
    const user = userEvent.setup()
    cart = makeCart({}, {
      listingItems: [
        { key: 'single:faca-x:1', kind: 'single', slug: 'faca-x', variantId: 1, quantity: 1 },
        { key: 'single:slug-antigo:1', kind: 'single', slug: 'slug-antigo', variantId: 1, quantity: 1 },
        { key: 'single:faca-limite:1', kind: 'single', slug: 'faca-limite', variantId: 1, quantity: 1 },
        { key: 'single:faca-ok:1', kind: 'single', slug: 'faca-ok', variantId: 1, quantity: 1 },
      ],
      listingLines: [
        singleLine({
          key: 'single:faca-x:1', slug: 'faca-x', name: 'Faca X',
          status: 'unavailable', reason: 'sold_out', detail: '9 polegadas',
        }),
        singleLine({
          key: 'single:slug-antigo:1', slug: 'slug-antigo', name: 'slug-antigo',
          status: 'unavailable', reason: 'not_found', detail: '', unitPrice: null,
          unitTotalCents: null, purchaseLimit: null,
        }),
        singleLine({
          key: 'single:faca-limite:1', slug: 'faca-limite', name: 'Faca Limite',
          status: 'unavailable', reason: 'limit_exceeded', purchaseLimit: 2,
        }),
        singleLine({
          key: 'single:faca-ok:1', slug: 'faca-ok', name: 'Faca OK',
          unitPrice: '100.00', unitTotalCents: 10000,
        }),
      ],
      listingStatus: 'ready',
      subtotalCents: 10000,
    })
    const { container } = renderPage()

    expect(
      await screen.findByRole('heading', { name: 'Itens indisponíveis no carrinho' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Alguns itens não podem ser comprados agora. Ajuste o carrinho para continuar.',
    )
    const list = container.querySelector('.checkout-unavailable-list')
    expect(list).toHaveTextContent('Faca X — Esgotado.')
    expect(list).toHaveTextContent('slug-antigo — Anúncio não encontrado.')
    expect(list).toHaveTextContent('Faca Limite — Quantidade acima do limite de 2 unidade(s).')
    expect(screen.queryByText('Faca OK')).not.toBeInTheDocument()
    expect(screen.queryByText(/R\$/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Revisar dados' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voltar ao catálogo' })).toHaveAttribute('href', '/')

    const dialog = document.createElement('dialog')
    dialog.id = 'cart'
    document.body.append(dialog)
    const show = vi.spyOn(dialog, 'showModal')
    await user.click(screen.getByRole('button', { name: 'Abrir carrinho' }))
    expect(show).toHaveBeenCalledTimes(1)
    dialog.remove()
  })

  it('invalidates a ready review when a real cart line quantity changes', async () => {
    const user = userEvent.setup()
    cart = makeCart({}, {
      listingItems: [{
        key: 'single:faca-heineken:3', kind: 'single', slug: 'faca-heineken',
        variantId: 3, quantity: 1,
      }],
      listingLines: [singleLine()],
      listingStatus: 'ready',
      subtotalCents: 29990,
    })
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const view = renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    cart = makeCart({}, {
      listingItems: [{
        key: 'single:faca-heineken:3', kind: 'single', slug: 'faca-heineken',
        variantId: 3, quantity: 2,
      }],
      listingLines: [singleLine({ quantity: 2, unitTotalCents: 59980 })],
      listingStatus: 'ready',
      subtotalCents: 59980,
    })
    view.rerenderPage()

    await waitFor(() => {
      expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
    })
    expect(screen.getByText(/itens do carrinho mudaram/i)).toBeInTheDocument()
  })
})

describe('Checkout profile synchronization', () => {
  it('keeps an address draft when the account panel saves the profile', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const updated = {
      ...PROFILE,
      phone: '1132345678',
      updated_at: '2026-12-11T12:05:00+00:00',
    }
    let saved = false
    fetchClientProfile.mockImplementation(async () => ({
      kind: 'ok',
      status: 200,
      profile: saved ? updated : PROFILE,
    }))
    updateClientProfile.mockImplementation(async () => {
      saved = true
      return { kind: 'ok', status: 200, profile: updated }
    })
    reviewCheckout.mockResolvedValue({
      kind: 'ok',
      status: 200,
      ready: true,
      profile: updated,
      address: HOME,
    })
    renderWithPanel()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    const number = screen.getByLabelText('Número')
    await user.clear(number)
    await user.type(number, '2000')

    await user.click(screen.getByRole('button', { name: 'abrir painel' }))
    const panel = screen.getByRole('dialog', { name: 'Minha conta' })
    await user.click(within(panel).getByRole('button', { name: 'Informações pessoais' }))
    const phone = await within(panel).findByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '(11) 3234-5678')
    await user.click(within(panel).getByRole('button', { name: 'Salvar alterações' }))

    expect(await within(panel).findByText('Dados atualizados.')).toBeInTheDocument()
    const summary = screen.getByRole('heading', { name: 'Dados do comprador' }).closest('section')
    await waitFor(() => expect(within(summary).getByText('1132345678')).toBeInTheDocument())

    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
    expect(updateClientProfile).toHaveBeenCalledTimes(1)
    expect(updateAddress).not.toHaveBeenCalled()
    expect(createAddress).not.toHaveBeenCalled()

    await user.click(within(panel).getByRole('button', { name: 'Fechar' }))
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(screen.queryByRole('heading', { name: 'Editar endereço' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeEnabled()
    await requestReview(user)

    expect(await screen.findByRole('heading', { name: 'Dados revisados' })).toBeInTheDocument()
    expect(screen.getByText('1132345678')).toBeInTheDocument()
    expect(updateClientProfile).toHaveBeenCalledTimes(1)
    expect(updateAddress).not.toHaveBeenCalled()
    expect(createAddress).not.toHaveBeenCalled()
  })

  it('saves the preserved address once and reviews the new number', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    const number = screen.getByLabelText('Número')
    await user.clear(number)
    await user.type(number, '2000')

    const read = deferred()
    fetchClientProfile.mockReturnValueOnce(read.promise)
    notifyProfileChanged()
    read.resolve({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, phone: '1132345678' },
    })
    await waitFor(() => {
      expect(screen.queryByText(/Atualizando os dados do comprador/i)).not.toBeInTheDocument()
    })

    const savedAddress = {
      ...HOME,
      number: '2000',
      updated_at: '2026-12-11T12:10:00+00:00',
    }
    updateAddress.mockResolvedValue({ kind: 'ok', status: 200, address: savedAddress })
    reviewCheckout.mockResolvedValue({
      kind: 'ok',
      status: 200,
      ready: true,
      profile: { ...PROFILE, phone: '1132345678' },
      address: savedAddress,
    })
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByText('Endereço atualizado.')).toBeInTheDocument()
    expect(updateAddress).toHaveBeenCalledTimes(1)
    expect(updateAddress).toHaveBeenCalledWith(
      HOME.id,
      { number: '2000' },
      expect.anything(),
    )
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeEnabled()

    await requestReview(user)

    expect(await screen.findByRole('heading', { name: 'Dados revisados' })).toBeInTheDocument()
    expect(screen.getByText(/Avenida Exemplo, 2000/)).toBeInTheDocument()
    expect(updateAddress).toHaveBeenCalledTimes(1)
  })

  it('keeps the draft through a failed profile re-read and retries only the read', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    const number = screen.getByLabelText('Número')
    await user.clear(number)
    await user.type(number, '2000')

    const first = deferred()
    fetchClientProfile.mockReturnValueOnce(first.promise)
    notifyProfileChanged()

    expect(await screen.findByText('Atualizando os dados do comprador…')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()

    first.resolve({ kind: 'disabled', status: 503 })

    expect(await screen.findByText(/Não foi possível atualizar os dados do comprador/i))
      .toBeInTheDocument()
    expect(screen.getByText(/O endereço em edição foi mantido/i)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
    expect(updateAddress).not.toHaveBeenCalled()
    expect(createAddress).not.toHaveBeenCalled()
    expect(updateClientProfile).not.toHaveBeenCalled()

    const retry = deferred()
    fetchClientProfile.mockReturnValueOnce(retry.promise)
    await user.click(screen.getByRole('button', { name: 'Tentar atualizar novamente' }))

    expect(await screen.findByText('Atualizando os dados do comprador…')).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
    retry.resolve({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, phone: '1132345678' },
    })
    await waitFor(() => {
      expect(screen.queryByText(/Não foi possível atualizar os dados do comprador/i))
        .not.toBeInTheDocument()
    })
    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeEnabled()
    expect(updateAddress).not.toHaveBeenCalled()
  })

  it('preserves a new-address draft and writes exactly once on save', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([]))
    renderPage()
    expect(await screen.findByText('Você ainda não tem endereços.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Adicionar endereço' }))
    await user.type(screen.getByLabelText('CEP'), '01310-100')
    await fillManualAddress(user)

    const read = deferred()
    fetchClientProfile.mockReturnValueOnce(read.promise)
    notifyProfileChanged()
    read.resolve({ kind: 'ok', status: 200, profile: PROFILE })
    await waitFor(() => {
      expect(screen.queryByText(/Atualizando os dados do comprador/i)).not.toBeInTheDocument()
    })

    expect(screen.getByRole('heading', { name: 'Novo endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Logradouro')).toHaveValue('Rua Nova')
    expect(screen.getByLabelText('Número')).toHaveValue('10')
    expect(createAddress).not.toHaveBeenCalled()
    expect(updateAddress).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    await waitFor(() => expect(createAddress).toHaveBeenCalledTimes(1))
    expect(createAddress).toHaveBeenCalledWith(
      expect.objectContaining({ street: 'Rua Nova', number: '10' }),
      expect.anything(),
    )
    expect(await screen.findByText('Adicionado agora')).toBeInTheDocument()
  })

  it('preserves a second-page edit across a profile re-read', async () => {
    const user = userEvent.setup()
    fetchAddresses
      .mockResolvedValueOnce(listResponse([WORK], 1, true))
      .mockResolvedValueOnce(listResponse([HOME], 2, false))
      .mockResolvedValue(listResponse([HOME], 2, false))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Trabalho' })
    await user.click(screen.getByRole('button', { name: 'Próxima' }))
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    const number = screen.getByLabelText('Número')
    await user.clear(number)
    await user.type(number, '2000')

    const read = deferred()
    fetchClientProfile.mockReturnValueOnce(read.promise)
    notifyProfileChanged()
    read.resolve({ kind: 'ok', status: 200, profile: PROFILE })
    await waitFor(() => {
      expect(screen.queryByText(/Atualizando os dados do comprador/i)).not.toBeInTheDocument()
    })

    expect(screen.getByText('Página 2')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Editar endereço' })).toBeInTheDocument()
    expect(screen.getByLabelText('Número')).toHaveValue('2000')
  })

  it('preserves an uncertain-write recovery across a profile re-read', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    updateAddress.mockResolvedValue({ kind: 'network', status: 0 })
    fetchAddress.mockResolvedValue({ kind: 'ok', status: 200, address: HOME })
    renderPage()
    await screen.findByRole('button', { name: 'Editar endereço Casa' })
    await user.click(screen.getByRole('button', { name: 'Editar endereço Casa' }))
    const number = screen.getByLabelText('Número')
    await user.clear(number)
    await user.type(number, '2000')
    await user.click(screen.getByRole('button', { name: 'Salvar endereço' }))

    expect(await screen.findByRole('heading', { name: 'Verificação pendente' })).toBeInTheDocument()
    expect(await screen.findByText(/A consulta mostra o estado persistido/i)).toBeInTheDocument()

    const read = deferred()
    fetchClientProfile.mockReturnValueOnce(read.promise)
    notifyProfileChanged()
    read.resolve({ kind: 'ok', status: 200, profile: PROFILE })
    await waitFor(() => {
      expect(screen.queryByText(/Atualizando os dados do comprador/i)).not.toBeInTheDocument()
    })

    expect(screen.getByRole('heading', { name: 'Verificação pendente' })).toBeInTheDocument()
    expect(screen.getByText(/A consulta mostra o estado persistido/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Revisar dados' })).toBeDisabled()
    expect(updateAddress).toHaveBeenCalledTimes(1)
  })

  it('clears private state when the session ends during a profile re-read', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const view = renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    const read = deferred()
    fetchClientProfile.mockReturnValueOnce(read.promise)
    notifyProfileChanged()
    expect(await screen.findByText('Atualizando os dados do comprador…')).toBeInTheDocument()

    auth.status = 'anonymous'
    auth.user = null
    view.rerenderPage()
    expect(await screen.findByRole('link', { name: 'Entrar' })).toBeInTheDocument()

    read.resolve({ kind: 'ok', status: 200, profile: PROFILE })
    await waitFor(() => {
      expect(screen.queryByText(/Endereço selecionado/)).not.toBeInTheDocument()
    })
    expect(screen.queryByText(/Avenida Exemplo/)).not.toBeInTheDocument()
    expect(screen.queryByText('11912345678')).not.toBeInTheDocument()
  })

  it('does not restore the previous account from a delayed profile re-read', async () => {
    const user = userEvent.setup()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    const view = renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    const read = deferred()
    fetchClientProfile.mockReturnValueOnce(read.promise)
    notifyProfileChanged()
    expect(await screen.findByText('Atualizando os dados do comprador…')).toBeInTheDocument()

    const other = {
      ...PROFILE,
      id: 9,
      full_name: 'Bia Exemplo',
      document_masked: '***.***.***-35',
      phone: '11999999999',
    }
    fetchClientProfile.mockResolvedValueOnce({ kind: 'ok', status: 200, profile: other })
    auth.user = { id: 2, email: 'bia@example.invalid', display_name: 'Bia Exemplo' }
    view.rerenderPage()

    expect(await screen.findByText('Bia Exemplo')).toBeInTheDocument()
    read.resolve({ kind: 'ok', status: 200, profile: PROFILE })
    await waitFor(() => expect(screen.queryByText('Ana Exemplo')).not.toBeInTheDocument())
    expect(screen.queryByText('***.***.***-25')).not.toBeInTheDocument()
    expect(screen.getByText('Bia Exemplo')).toBeInTheDocument()
  })
})

function RedirectProbe() {
  const location = useLocation()
  return <p data-testid="redirect-target">{location.pathname}|{String(location.state?.checkout === true)}</p>
}

describe('Checkout legacy redirect', () => {
  it('redirects the legacy /pre-checkout route to /checkout preserving state', async () => {
    render(
      <MemoryRouter initialEntries={[{ pathname: '/pre-checkout', state: { checkout: true } }]}>
        <Routes>
          <Route path="/pre-checkout" element={<CheckoutRedirect />} />
          <Route path="/checkout" element={<RedirectProbe />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByTestId('redirect-target')).toHaveTextContent('/checkout|true')
  })
})


describe('Checkout shipping quote', () => {
  async function prepareReviewedCart(user) {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
  }

  function quoteFixture(overrides = {}) {
    return {
      quote_id: '123e4567-e89b-12d3-a456-426614174000',
      expires_at: '2099-01-01T12:00:00+00:00',
      subtotal: '200.00',
      options: [
        {
          service_id: 10,
          company_name: 'Correios',
          service_name: 'PAC',
          custom_price: '20.00',
          custom_delivery_time: 4,
          total_estimated: '220.00',
        },
        {
          service_id: 20,
          company_name: 'Jadlog',
          service_name: '.Package',
          custom_price: '15.50',
          custom_delivery_time: 6,
          total_estimated: '215.50',
        },
      ],
      ...overrides,
    }
  }

  it('calculates on click, shows backend prices, no preselection, explicit selection and disabled finalize', async () => {
    const user = userEvent.setup()
    calculateShippingQuote.mockResolvedValue({
      kind: 'ok',
      status: 201,
      quote: quoteFixture(),
    })
    await prepareReviewedCart(user)
    expect(calculateShippingQuote).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await waitFor(() => expect(calculateShippingQuote).toHaveBeenCalledTimes(1))
    expect(calculateShippingQuote.mock.calls[0][0]).toEqual({
      address_id: HOME.id,
      items: [{
        listing_id: 10,
        kind: 'single',
        variant_id: 3,
        quantity: 2,
        options: [],
      }],
    })

    expect(await screen.findByText('Escolha o serviço de frete')).toBeInTheDocument()
    expect(screen.getByText('Subtotal').parentElement).toHaveTextContent('R$ 200,00')
    const radios = screen.getAllByRole('radio')
    expect(radios).toHaveLength(2)
    expect(radios[0]).not.toBeChecked()
    expect(radios[1]).not.toBeChecked()
    expect(screen.getByText(/Correios — PAC/)).toBeInTheDocument()
    expect(screen.getByText(/R\$\s*20,00 · Prazo estimado: 4 dia\(s\)/)).toBeInTheDocument()
    expect(screen.getByText(/Jadlog — \.Package/)).toBeInTheDocument()
    expect(screen.getByText('Total estimado').parentElement).toHaveTextContent('Após escolher o frete')
    expect(screen.getByText(/Selecione um serviço de frete/)).toBeInTheDocument()

    await user.click(radios[0])
    expect(radios[0]).toBeChecked()
    expect(radios[1]).not.toBeChecked()
    expect(screen.getByText('Total estimado').parentElement).toHaveTextContent('R$ 220,00')
    const orderSummary = screen.getByRole('complementary', { name: 'Resumo do pedido' })
    expect(within(orderSummary).getByText('Frete').parentElement).toHaveTextContent('R$ 20,00')
    expect(screen.getByText(/O frete será recalculado ao confirmar/)).toBeInTheDocument()

    const finalize = screen.getByRole('button', { name: 'Confirmar pedido' })
    expect(finalize).toBeEnabled()
    expect(finalize).not.toHaveAttribute('aria-describedby')
    expect(document.getElementById('checkout-finalize-note')).not.toBeInTheDocument()
    expect(screen.queryByText(
      'O pedido será criado como Aguardando pagamento, ainda não pago.',
    )).not.toBeInTheDocument()
    expect(createOrder).not.toHaveBeenCalled()
    expect(calculateShippingQuote).toHaveBeenCalledTimes(1)

    await user.click(radios[1])
    expect(screen.getByText('Total estimado').parentElement).toHaveTextContent('R$ 215,50')
  })

  it('sends canonical item options and kit references without inventing ids', async () => {
    const user = userEvent.setup()
    cart = makeCart({}, {
      items: [
        {
          key: 'single:10:3:[{"optionId":1,"choiceId":2},{"optionId":2,"text":"Prato"}]',
          listingId: 10,
          kind: 'single',
          variantId: 3,
          quantity: 1,
          options: [
            { optionId: 1, choiceId: 2 },
            { optionId: 2, text: 'Prato' },
          ],
        },
        {
          key: 'kit:20:[]',
          listingId: 20,
          kind: 'kit',
          variantId: null,
          quantity: 1,
          options: [],
        },
      ],
      listingLines: [
        singleLine({
          key: 'single:10:3:[{"optionId":1,"choiceId":2},{"optionId":2,"text":"Prato"}]',
          optionLabels: ['Tamanho: Grande', 'Observação: Prato'],
        }),
        kitLine(),
      ],
      listingStatus: 'ready',
      blocked: false,
    })
    calculateShippingQuote.mockResolvedValue({
      kind: 'ok',
      status: 201,
      quote: quoteFixture(),
    })
    await prepareReviewedCart(user)
    expect(screen.getByText(/Tamanho: Grande/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await waitFor(() => expect(calculateShippingQuote).toHaveBeenCalledTimes(1))
    expect(calculateShippingQuote.mock.calls[0][0].items).toEqual([
      {
        listing_id: 10,
        kind: 'single',
        variant_id: 3,
        quantity: 1,
        options: [
          { option_id: 1, choice_id: 2 },
          { option_id: 2, text: 'Prato' },
        ],
      },
      { listing_id: 20, kind: 'kit', quantity: 1 },
    ])
  })

  it('shows loading, keeps cart and selection on error, and retries only the quote', async () => {
    const user = userEvent.setup()
    let resolveFirst
    const pending = new Promise(resolve => { resolveFirst = resolve })
    calculateShippingQuote
      .mockReturnValueOnce(pending)
      .mockResolvedValueOnce({ kind: 'ok', status: 201, quote: quoteFixture() })
    await prepareReviewedCart(user)

    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    expect(screen.getByRole('status')).toHaveTextContent('Calculando frete…')
    expect(screen.getByRole('button', { name: 'Calculando…' })).toBeDisabled()

    resolveFirst({
      kind: 'reauthorization_required',
      status: 409,
      code: 'melhor_envio_reauthorization_required',
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(/reautorizada/)
    expect(screen.getByText(/Faca Teste/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeDisabled()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Tentar calcular novamente' }))
    expect(await screen.findByText(/Correios — PAC/)).toBeInTheDocument()
    expect(calculateShippingQuote).toHaveBeenCalledTimes(2)
  })

  it('invalidates quote and selection when cart changes, and ignores a stale response', async () => {
    const user = userEvent.setup()
    let resolveQuote
    const pending = new Promise(resolve => { resolveQuote = resolve })
    calculateShippingQuote.mockReturnValueOnce(pending)
    const view = renderPageWithCart()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })

    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    const signal = calculateShippingQuote.mock.calls[0][1].signal
    expect(signal.aborted).toBe(false)

    cart = makeCart({}, {
      items: [{
        key: 'single:10:3:[]', listingId: 10, kind: 'single', variantId: 3, quantity: 3, options: [],
      }],
      listingLines: [singleLine({ quantity: 3, unitTotalCents: 30000 })],
      listingStatus: 'ready',
      blocked: false,
    })
    view.rerenderPage()
    expect(signal.aborted).toBe(true)
    await waitFor(() => {
      expect(screen.queryByRole('heading', { name: 'Dados revisados' })).not.toBeInTheDocument()
    })
    expect(screen.getByText(/itens do carrinho mudaram/i)).toBeInTheDocument()
    await act(async () => {
      resolveQuote({ kind: 'ok', status: 201, quote: quoteFixture() })
      await pending
    })
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    expect(screen.queryByText(/Correios — PAC/)).not.toBeInTheDocument()
  })

  it('invalidates quote on address edit, account change and expired quote', async () => {
    const user = userEvent.setup()
    calculateShippingQuote.mockResolvedValueOnce({
      kind: 'ok',
      status: 201,
      quote: quoteFixture(),
    })
    const view = renderPageWithCart()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await screen.findByText(/Correios — PAC/)
    await user.click(screen.getAllByRole('radio')[0])
    expect(screen.getAllByRole('radio')[0]).toBeChecked()

    auth.user = { id: 2, email: 'other@example.invalid', display_name: 'Outra' }
    view.rerenderPage()
    await waitFor(() => {
      expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    })
  })

  it('expires a quote immediately and allows calculating again', async () => {
    const user = userEvent.setup()
    calculateShippingQuote
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        quote: quoteFixture({ expires_at: '2000-01-01T00:00:00+00:00' }),
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        quote: quoteFixture(),
      })
    await prepareReviewedCart(user)
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('A cotação expirou. Calcule o frete novamente.')
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Calcular frete novamente' }))
    expect(await screen.findByText(/Correios — PAC/)).toBeInTheDocument()
  })

  it('expires an active quote when its TTL elapses and clears selection', async () => {
    const user = userEvent.setup()
    const expiresAt = new Date(Date.now() + 300).toISOString()
    calculateShippingQuote.mockResolvedValueOnce({
      kind: 'ok',
      status: 201,
      quote: quoteFixture({ expires_at: expiresAt }),
    })
    await prepareReviewedCart(user)
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    expect(await screen.findByText(/Correios — PAC/)).toBeInTheDocument()
    await user.click(screen.getAllByRole('radio')[0])
    expect(screen.getAllByRole('radio')[0]).toBeChecked()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A cotação expirou. Calcule o frete novamente.',
    )
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Calcular frete novamente' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeDisabled()
  })

  it('blocks legacy mock and v1 carts from quoting', async () => {
    cart = makeCart({ [PRODUCT.slug]: 2 }, { blocked: true })
    renderPage()
    expect(await screen.findByRole('heading', { name: 'Há itens antigos no carrinho' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Calcular frete' })).not.toBeInTheDocument()
    expect(calculateShippingQuote).not.toHaveBeenCalled()
  })
})

describe('Checkout order confirmation', () => {
  const CONFIRM_QUOTE_ID = '123e4567-e89b-12d3-a456-426614174000'
  const ORDER_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'

  async function prepareConfirmableCart(user) {
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await screen.findByText(/Correios — PAC/)
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeDisabled()
    await user.click(screen.getAllByRole('radio')[0])
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeEnabled()
  }

  function changedQuote() {
    return {
      quote_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
      expires_at: '2099-01-01T12:00:00+00:00',
      subtotal: '200.00',
      options: [{
        service_id: 20,
        company_name: 'Jadlog',
        service_name: '.Package',
        custom_price: '25.00',
        custom_delivery_time: 6,
        total_estimated: '225.00',
      }],
    }
  }

  it('persists intent before POST, confirms once, clears only v2 cart and navigates to own detail', async () => {
    const user = userEvent.setup()
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    let storedBeforePost = null
    createOrder.mockImplementationOnce(async () => {
      storedBeforePost = JSON.parse(localStorage.getItem(ORDER_INTENT_KEY))
      return {
        kind: 'ok',
        status: 201,
        replayed: false,
        order: { order_id: ORDER_ID },
      }
    })
    await prepareConfirmableCart(user)

    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(screen.getByTestId('order-detail-path')).toHaveTextContent(
      `/account/orders/${ORDER_ID}`,
    )
    expect(createOrder).toHaveBeenCalledTimes(1)
    const payload = createOrder.mock.calls[0][0]
    expect(payload.quote_id).toBe(CONFIRM_QUOTE_ID)
    expect(payload.service_id).toBe(10)
    expect(payload.operation_id).toMatch(/^[0-9a-f-]{36}$/i)
    expect(Object.keys(payload).sort()).toEqual([
      'operation_id',
      'quote_id',
      'service_id',
    ])
    expect(storedBeforePost).toEqual({
      version: 1,
      userId: 1,
      quote_id: CONFIRM_QUOTE_ID,
      service_id: 10,
      operation_id: payload.operation_id,
    })
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(scrollTo).toHaveBeenCalledWith({ top: 0 })
    expect(screen.queryByRole('button', { name: /pagar/i })).not.toBeInTheDocument()
    scrollTo.mockRestore()
  })

  it('blocks double confirmation while the request is pending', async () => {
    const user = userEvent.setup()
    const pending = deferred()
    createOrder.mockReturnValueOnce(pending.promise)
    await prepareConfirmableCart(user)

    const button = screen.getByRole('button', { name: 'Confirmar pedido' })
    await user.click(button)
    expect(createOrder).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: 'Confirmando pedido…' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Confirmando pedido…' }))
    expect(createOrder).toHaveBeenCalledTimes(1)

    await act(async () => {
      pending.resolve({
        kind: 'ok',
        status: 201,
        replayed: false,
        order: { order_id: ORDER_ID },
      })
      await pending.promise
    })
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
  })

  it('keeps cart and pending operation on an uncertain response and retries the same operation_id', async () => {
    const user = userEvent.setup()
    createOrder
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        replayed: false,
        order: { order_id: ORDER_ID },
      })
    await prepareConfirmableCart(user)

    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))
    const firstPayload = createOrder.mock.calls[0][0]
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Não foi possível confirmar se o pedido foi criado/,
    )
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(screen.getByText(/Faca Teste/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Pedido pendente de confirmação' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Verificar pedido pendente' })).toBeEnabled()
    expect(JSON.parse(localStorage.getItem(ORDER_INTENT_KEY)).operation_id).toBe(
      firstPayload.operation_id,
    )

    await user.click(screen.getByRole('button', { name: 'Tentar confirmar novamente' }))
    expect(createOrder).toHaveBeenCalledTimes(2)
    expect(createOrder.mock.calls[1][0]).toEqual(firstPayload)
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it('treats a provider invalid response as definitive and clears the pending intent', async () => {
    const user = userEvent.setup()
    createOrder.mockResolvedValueOnce({
      kind: 'provider_invalid_response',
      status: 502,
      code: 'melhor_envio_invalid_response',
    })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /O Melhor Envio retornou uma resposta inválida/,
    )
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(
      screen.queryByRole('heading', { name: 'Pedido pendente de confirmação' }),
    ).not.toBeInTheDocument()
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeEnabled()
  })

  it('recovers a persisted pending intent after reload using the original operation_id', async () => {
    const user = userEvent.setup()
    const persisted = saveOrderIntent({
      userId: 1,
      quoteId: CONFIRM_QUOTE_ID,
      serviceId: 10,
      operationId: '11111111-1111-4111-8111-111111111111',
    })
    expect(persisted).not.toBeNull()
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Pedido pendente de confirmação' })).toBeInTheDocument()
    expect(cart.listingItems).toHaveLength(1)
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Verificar pedido pendente' }))

    expect(createOrder).toHaveBeenCalledWith({
      quote_id: CONFIRM_QUOTE_ID,
      service_id: 10,
      operation_id: '11111111-1111-4111-8111-111111111111',
    }, expect.anything())
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it('blocks a second confirmation with a new quote while a pending intent exists and recovers the original intent', async () => {
    const user = userEvent.setup()
    const pendingQuoteId = '99999999-9999-4999-8999-999999999999'
    const pendingOperationId = '22222222-2222-4222-8222-222222222222'
    saveOrderIntent({
      userId: 1,
      quoteId: pendingQuoteId,
      serviceId: 10,
      operationId: pendingOperationId,
    })
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Pedido pendente de confirmação' })).toBeInTheDocument()
    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await screen.findByText(/Correios — PAC/)
    await user.click(screen.getAllByRole('radio')[0])

    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeDisabled()
    expect(createOrder).not.toHaveBeenCalled()

    createOrder.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      replayed: true,
      order: { order_id: ORDER_ID },
    })
    await user.click(screen.getByRole('button', { name: 'Verificar pedido pendente' }))

    expect(createOrder).toHaveBeenCalledTimes(1)
    expect(createOrder).toHaveBeenCalledWith({
      quote_id: pendingQuoteId,
      service_id: 10,
      operation_id: pendingOperationId,
    }, expect.anything())
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it('keeps pending intent after an invalid 2xx response body and recovers with the same operation_id', async () => {
    const user = userEvent.setup()
    createOrder
      .mockResolvedValueOnce({ kind: 'invalid_response', status: 200 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        replayed: true,
        order: { order_id: ORDER_ID },
      })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    const firstPayload = createOrder.mock.calls[0][0]
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Recarregue a página e verifique o pedido pendente/,
    )
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(screen.getByText(/Faca Teste/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Pedido pendente de confirmação' })).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(ORDER_INTENT_KEY)).operation_id).toBe(
      firstPayload.operation_id,
    )
    expect(screen.queryByText(/Detalhe do pedido/)).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Verificar pedido pendente' }))

    expect(createOrder).toHaveBeenCalledTimes(2)
    expect(createOrder.mock.calls[1][0]).toEqual(firstPayload)
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it('keeps pending intent on network loss and recovers on replay 200 with the same operation_id', async () => {
    const user = userEvent.setup()
    createOrder
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        replayed: true,
        order: { order_id: ORDER_ID },
      })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    const firstPayload = createOrder.mock.calls[0][0]
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Não foi possível confirmar se o pedido foi criado/,
    )
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { name: 'Pedido pendente de confirmação' })).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(ORDER_INTENT_KEY)).operation_id).toBe(
      firstPayload.operation_id,
    )

    await user.click(screen.getByRole('button', { name: 'Verificar pedido pendente' }))

    expect(createOrder).toHaveBeenCalledTimes(2)
    expect(createOrder.mock.calls[1][0]).toEqual(firstPayload)
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it.each([
    [
      { kind: 'anonymous', status: 401 },
      'Sua sessão mudou. Entre novamente para confirmar o pedido.',
    ],
    [
      { kind: 'csrf', status: 403 },
      'Sua sessão de segurança expirou. Tente confirmar novamente.',
    ],
  ])('keeps the cart on definitive 401/403 refusal without leaving a pending order', async (failure, message) => {
    const user = userEvent.setup()
    createOrder.mockResolvedValueOnce(failure)
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(screen.getByText(/Faca Teste/)).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Pedido pendente de confirmação' }),
    ).not.toBeInTheDocument()
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
    expect(screen.queryByText(/Detalhe do pedido/)).not.toBeInTheDocument()
  })

  it('keeps pending intent on 409 in-progress and retries with the same operation_id', async () => {
    const user = userEvent.setup()
    createOrder
      .mockResolvedValueOnce({
        kind: 'operation_in_progress',
        status: 409,
        code: 'order_operation_in_progress',
        retryAfter: 1,
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        replayed: true,
        order: { order_id: ORDER_ID },
      })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    const firstPayload = createOrder.mock.calls[0][0]
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A confirmação deste pedido ainda está em andamento. Tente novamente em instantes.',
    )
    expect(screen.getByRole('heading', { name: 'Pedido pendente de confirmação' })).toBeInTheDocument()
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(JSON.parse(localStorage.getItem(ORDER_INTENT_KEY)).operation_id).toBe(
      firstPayload.operation_id,
    )

    await user.click(screen.getByRole('button', { name: 'Tentar confirmar novamente' }))

    expect(createOrder).toHaveBeenCalledTimes(2)
    expect(createOrder.mock.calls[1][0]).toEqual(firstPayload)
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it('clears pending intent and allows a new quote after definitive quote expiration', async () => {
    const user = userEvent.setup()
    createOrder.mockResolvedValueOnce({
      kind: 'quote_expired',
      status: 409,
      code: 'shipping_quote_expired',
    })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    const alerts = await screen.findAllByRole('alert')
    expect(alerts.some(alert => /A cotação expirou/.test(alert.textContent))).toBe(true)
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(
      screen.queryByRole('heading', { name: 'Pedido pendente de confirmação' }),
    ).not.toBeInTheDocument()
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
    expect(screen.getByRole('button', { name: 'Calcular frete novamente' })).toBeEnabled()
    expect(createOrder).toHaveBeenCalledTimes(1)
  })

  it('does not expose or replay another user pending intent', async () => {
    const user = userEvent.setup()
    auth.user = { id: 2, email: 'bia@example.invalid', display_name: 'Bia Exemplo' }
    saveOrderIntent({
      userId: 1,
      quoteId: '99999999-9999-4999-8999-999999999999',
      serviceId: 10,
      operationId: '11111111-1111-4111-8111-111111111111',
    })
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()

    await screen.findByRole('button', { name: 'Selecionar endereço Casa' })
    expect(
      screen.queryByRole('heading', { name: 'Pedido pendente de confirmação' }),
    ).not.toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(ORDER_INTENT_KEY))).toMatchObject({
      userId: 1,
      operation_id: '11111111-1111-4111-8111-111111111111',
    })

    await selectAddress(user)
    await requestReview(user)
    await screen.findByRole('heading', { name: 'Dados revisados' })
    await user.click(screen.getByRole('button', { name: 'Calcular frete' }))
    await screen.findByText(/Correios — PAC/)
    await user.click(screen.getAllByRole('radio')[0])
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(createOrder).toHaveBeenCalledTimes(1)
    expect(createOrder.mock.calls[0][0]).toMatchObject({
      quote_id: CONFIRM_QUOTE_ID,
      service_id: 10,
    })
    expect(createOrder.mock.calls[0][0].operation_id).not.toBe(
      '11111111-1111-4111-8111-111111111111',
    )
  })

  it('ignores concurrent pending-recovery clicks and sends a single POST', async () => {
    saveOrderIntent({
      userId: 1,
      quoteId: '99999999-9999-4999-8999-999999999999',
      serviceId: 10,
      operationId: '22222222-2222-4222-8222-222222222222',
    })
    fetchAddresses.mockResolvedValue(listResponse([HOME]))
    renderPage()
    const button = await screen.findByRole('button', { name: 'Verificar pedido pendente' })
    const pending = deferred()
    createOrder.mockReturnValueOnce(pending.promise)

    fireEvent.click(button)
    fireEvent.click(button)
    expect(createOrder).toHaveBeenCalledTimes(1)

    await act(async () => {
      pending.resolve({
        kind: 'ok',
        status: 200,
        replayed: true,
        order: { order_id: ORDER_ID },
      })
      await pending.promise
    })
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(cart.clearListingCart).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it('recovers the in-memory pending intent when storage is unavailable', async () => {
    const user = userEvent.setup()
    createOrder
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        replayed: true,
        order: { order_id: ORDER_ID },
      })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))
    const firstPayload = createOrder.mock.calls[0][0]
    expect(await screen.findByRole('heading', { name: 'Pedido pendente de confirmação' })).toBeInTheDocument()
    localStorage.removeItem(ORDER_INTENT_KEY)

    await user.click(screen.getByRole('button', { name: 'Verificar pedido pendente' }))

    expect(createOrder).toHaveBeenCalledTimes(2)
    expect(createOrder.mock.calls[1][0]).toEqual(firstPayload)
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })

  it('on shipping_quote_changed clears selection, shows the new quote and never auto-submits', async () => {
    const user = userEvent.setup()
    const newQuote = changedQuote()
    createOrder
      .mockResolvedValueOnce({
        kind: 'quote_changed',
        status: 409,
        code: 'shipping_quote_changed',
        detail: 'mudou',
        quote: newQuote,
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 201,
        replayed: false,
        order: { order_id: ORDER_ID },
      })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Os dados do frete mudaram. Escolha novamente uma opção e confirme o pedido.',
    )
    expect(createOrder).toHaveBeenCalledTimes(1)
    const firstPayload = createOrder.mock.calls[0][0]
    const radios = screen.getAllByRole('radio')
    expect(radios).toHaveLength(1)
    expect(radios[0]).not.toBeChecked()
    expect(screen.getByText(/Jadlog — \.Package/)).toBeInTheDocument()
    expect(screen.getByText(/R\$\s*25,00/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeDisabled()
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
    expect(createOrder).toHaveBeenCalledTimes(1)

    await user.click(screen.getAllByRole('radio')[0])
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))
    expect(createOrder).toHaveBeenCalledTimes(2)
    const secondPayload = createOrder.mock.calls[1][0]
    expect(secondPayload.quote_id).toBe(newQuote.quote_id)
    expect(secondPayload.service_id).toBe(20)
    expect(secondPayload.operation_id).not.toBe(firstPayload.operation_id)
    expect(await screen.findByText(/Detalhe do pedido/)).toBeInTheDocument()
  })

  it('keeps the v2 cart on a definitive failure and shows a safe message', async () => {
    const user = userEvent.setup()
    createOrder.mockResolvedValueOnce({
      kind: 'item_unavailable',
      status: 409,
      code: 'shipping_quote_item_unavailable',
    })
    await prepareConfirmableCart(user)
    await user.click(screen.getByRole('button', { name: 'Confirmar pedido' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /itens do carrinho ficaram indisponíveis/,
    )
    expect(cart.clearListingCart).not.toHaveBeenCalled()
    expect(screen.getByText(/Faca Teste/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirmar pedido' })).toBeEnabled()
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
  })
})
