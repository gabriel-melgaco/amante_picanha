import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CartDialog from './CartDialog.jsx'
import { CartProvider } from '../lib/CartContext.jsx'
import { CART_LISTINGS_KEY, CART_STORAGE_KEY } from '../lib/cart.js'
import { CHECKOUT_INTENT_KEY } from '../lib/checkoutIntent.js'
import { PRODUCTS } from '../data/mock-products.js'

vi.mock('../api/listings.js', () => ({
  fetchPublicListing: vi.fn(),
}))

import { fetchPublicListing } from '../api/listings.js'

const PRODUCT = PRODUCTS[0]

const LISTING = {
  ...PRODUCT,
  slug: 'faca-heineken',
  name: 'Faca Heineken',
  price: '299.90',
  listing: true,
}

const SINGLE_DETAIL = {
  kind: 'single',
  slug: 'faca-heineken',
  notice: null,
  sold_out: false,
  product: { name: 'Faca Heineken' },
  variants: [{
    id: 3,
    label: '9 polegadas',
    available: true,
    sold_out: false,
    effective_price: '299.90',
    purchase_limit: 2,
  }],
}

const KIT_DETAIL = {
  kind: 'kit',
  slug: 'kit-churrasco',
  notice: null,
  title: 'Kit Churrasco',
  sold_out: false,
  price_from: '199.90',
  items: [
    { product: { name: 'Faca' }, quantity: 2 },
    { product: { name: 'Tábua' }, quantity: 1 },
  ],
}

function renderCart({
  status = 'success',
  quantities = { [PRODUCT.slug]: 1 },
  products = PRODUCTS,
  productsLoaded = true,
  listingItems = null,
  onRetry = vi.fn(),
} = {}) {
  if (listingItems !== null) {
    localStorage.setItem(CART_LISTINGS_KEY, JSON.stringify(listingItems))
  }
  localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  return render(
    <MemoryRouter initialEntries={['/']}>
      <CartProvider products={products} productsLoaded={productsLoaded}>
        <Routes>
          <Route
            path="/"
            element={<CartDialog status={status} onRetry={onRetry} />}
          />
          <Route path="/checkout" element={<p>Checkout aberto</p>} />
        </Routes>
      </CartProvider>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  fetchPublicListing.mockImplementation(async slug => (
    slug === 'kit-churrasco'
      ? { kind: 'ok', listing: KIT_DETAIL }
      : { kind: 'ok', listing: SINGLE_DETAIL }
  ))
})

afterEach(() => {
  localStorage.clear()
})

describe('CartDialog continue action', () => {
  it('shows Continuar compra only with successful catalog and valid items', async () => {
    renderCart()
    document.getElementById('cart').showModal()

    expect(await screen.findByRole('button', { name: 'Continuar compra' })).toBeInTheDocument()
  })

  it('closes the dialog and navigates to /checkout', async () => {
    const user = userEvent.setup()
    renderCart()
    const dialog = document.getElementById('cart')
    dialog.showModal()
    const close = vi.spyOn(dialog, 'close')
    const button = await screen.findByRole('button', { name: 'Continuar compra' })

    await user.click(button)

    expect(close).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('Checkout aberto')).toBeInTheDocument()
  })

  it('keeps legacy items blocked in the real catalog without pruning', async () => {
    renderCart({
      products: [LISTING],
      productsLoaded: false,
      quantities: { 'slug-antigo': 2 },
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText(/Itens de um catálogo anterior/)).toBeInTheDocument()
    expect(screen.getByText(/slug-antigo/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 0,00')
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({
      'slug-antigo': 2,
    })
  })

  it('never reinterprets a legacy slug that collides with a listing', async () => {
    renderCart({
      products: [LISTING],
      productsLoaded: false,
      quantities: { [LISTING.slug]: 3 },
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText(/Itens de um catálogo anterior/)).toBeInTheDocument()
    expect(
      screen.getByText(/há um anúncio com o mesmo identificador, mas ele não é este item/),
    ).toBeInTheDocument()
    expect(screen.queryByText('Faca Heineken')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 0,00')
  })

  it('blocks the action when legacy and purchasable items coexist', async () => {
    renderCart({
      products: [PRODUCTS[0], LISTING],
      productsLoaded: false,
      quantities: { [PRODUCTS[0].slug]: 1, [LISTING.slug]: 2 },
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText(/Itens de um catálogo anterior/)).toBeInTheDocument()
    expect(screen.getByText(PRODUCTS[0].name)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()
  })

  it('switches from demo to real mode without migrating the stored cart', async () => {
    const stored = { [PRODUCT.slug]: 2 }
    const demo = renderCart({ quantities: stored })
    document.getElementById('cart').showModal()
    expect(await screen.findByRole('button', { name: 'Continuar compra' })).toBeEnabled()
    demo.unmount()

    renderCart({
      products: [{ ...LISTING, slug: PRODUCT.slug }],
      productsLoaded: false,
      quantities: stored,
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText(/Itens de um catálogo anterior/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual(stored)
  })

  it('does not show the action for loading, error or unknown-only cart', async () => {
    const loading = renderCart({ status: 'loading' })
    document.getElementById('cart').showModal()
    expect(screen.queryByRole('button', { name: 'Continuar compra' })).not.toBeInTheDocument()
    loading.unmount()

    const error = renderCart({ status: 'error' })
    document.getElementById('cart').showModal()
    expect(screen.queryByRole('button', { name: 'Continuar compra' })).not.toBeInTheDocument()
    error.unmount()

    renderCart({ quantities: { 'slug-que-nao-existe': 1 } })
    document.getElementById('cart').showModal()
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Continuar compra' })).not.toBeInTheDocument()
    })
  })
})

describe('CartDialog real listing cart', () => {
  const singleItem = { kind: 'single', slug: 'faca-heineken', variantId: 3, quantity: 1 }
  const kitItem = { kind: 'kit', slug: 'kit-churrasco', quantity: 1 }

  it('renders real single and kit lines with prices, totals and navigates to /checkout', async () => {
    const user = userEvent.setup()
    renderCart({
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [
        { ...singleItem, quantity: 2 },
        kitItem,
      ],
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(screen.getByText(/9 polegadas · R\$\s*299,90 por unidade/)).toBeInTheDocument()
    expect(screen.getByText('R$ 599,80')).toBeInTheDocument()
    expect(screen.getByText('Kit Churrasco')).toBeInTheDocument()
    expect(screen.getByText(/2 itens · R\$\s*199,90 por unidade/)).toBeInTheDocument()
    expect(screen.getByText('R$ 199,90')).toBeInTheDocument()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 799,70')

    const continueButton = screen.getByRole('button', { name: 'Continuar compra' })
    expect(continueButton).toBeEnabled()
    await user.click(continueButton)

    expect(await screen.findByText('Checkout aberto')).toBeInTheDocument()
    expect(sessionStorage.getItem(CHECKOUT_INTENT_KEY)).toBe('checkout')
  })

  it('renders thumbnails for mock and real listing cart lines', async () => {
    const variantImage = { url: '/media/faca.png', width: 10, height: 10 }
    const kitImage = { url: '/media/kit.png', width: 10, height: 10 }
    fetchPublicListing.mockImplementation(async slug => (
      slug === 'kit-churrasco'
        ? { kind: 'ok', listing: { ...KIT_DETAIL, image: kitImage } }
        : {
            kind: 'ok',
            listing: {
              ...SINGLE_DETAIL,
              variants: [{ ...SINGLE_DETAIL.variants[0], image: variantImage }],
            },
          }
    ))
    renderCart({
      quantities: { [PRODUCT.slug]: 1 },
      listingItems: [
        singleItem,
        kitItem,
      ],
    })
    document.getElementById('cart').showModal()

    const mockRow = (await screen.findByText(PRODUCT.name)).closest('li')
    expect(mockRow.querySelector('img')).toHaveAttribute('src', PRODUCT.image)
    const singleRow = (await screen.findByText('Faca Heineken')).closest('li')
    expect(singleRow.querySelector('img')).toHaveAttribute('src', variantImage.url)
    const kitRow = (await screen.findByText('Kit Churrasco')).closest('li')
    expect(kitRow.querySelector('img')).toHaveAttribute('src', kitImage.url)
  })

  it('shows loading while listing details resolve, then the line', async () => {
    let resolveDetail
    const pending = new Promise(resolve => { resolveDetail = resolve })
    fetchPublicListing.mockReturnValue(pending)
    renderCart({
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [singleItem],
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Carregando detalhes do carrinho…',
    )
    expect(screen.queryByRole('button', { name: 'Continuar compra' })).not.toBeInTheDocument()

    await act(async () => {
      resolveDetail({ kind: 'ok', listing: SINGLE_DETAIL })
      await pending
    })

    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeEnabled()
  })

  it('shows a transient error and retries only the failed read', async () => {
    const user = userEvent.setup()
    fetchPublicListing
      .mockResolvedValueOnce({ kind: 'unavailable', status: 503 })
      .mockResolvedValueOnce({ kind: 'ok', listing: SINGLE_DETAIL })
    renderCart({
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [singleItem],
    })
    document.getElementById('cart').showModal()

    expect(
      await screen.findByRole('alert'),
    ).toHaveTextContent('Não foi possível carregar os detalhes do carrinho.')
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))

    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(fetchPublicListing).toHaveBeenCalledTimes(2)
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([singleItem])
  })

  it('renders unavailable lines with name fallback, reason and without subtotal contribution', async () => {
    fetchPublicListing.mockImplementation(async slug => (
      slug === 'sumiu'
        ? { kind: 'not_found' }
        : { kind: 'ok', listing: SINGLE_DETAIL }
    ))
    renderCart({
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [
        { kind: 'single', slug: 'sumiu', variantId: 1, quantity: 1 },
        singleItem,
      ],
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText('sumiu')).toBeInTheDocument()
    expect(screen.getByText('Anúncio não encontrado.')).toBeInTheDocument()
    const unavailableRow = document.querySelector('[data-cart-key="single:sumiu:1"]')
    expect(unavailableRow).not.toBeNull()
    expect(within(unavailableRow).queryByText(/R\$/)).not.toBeInTheDocument()
    expect(
      within(unavailableRow).getByRole('button', { name: 'Aumentar quantidade — sumiu' }),
    ).toBeDisabled()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 299,90')
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()
  })

  it('explains when quantity exceeds the purchase limit and unblocks after decreasing', async () => {
    const user = userEvent.setup()
    renderCart({
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [{ ...singleItem, quantity: 3 }],
    })
    document.getElementById('cart').showModal()

    expect(
      await screen.findByText('Quantidade acima do limite de 2 unidade(s).'),
    ).toBeInTheDocument()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 0,00')
    const continueButton = screen.getByRole('button', { name: 'Continuar compra' })
    expect(continueButton).toBeDisabled()

    await user.click(
      screen.getByRole('button', { name: 'Diminuir quantidade — Faca Heineken, 9 polegadas' }),
    )

    await waitFor(() => {
      expect(
        screen.queryByText('Quantidade acima do limite de 2 unidade(s).'),
      ).not.toBeInTheDocument()
    })
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 599,80')
    expect(continueButton).toBeEnabled()
  })

  it('disables + at the purchase limit and updates quantities/removal in storage', async () => {
    const user = userEvent.setup()
    renderCart({
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [{ ...singleItem, quantity: 2 }],
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    const plus = screen.getByRole('button', {
      name: 'Aumentar quantidade — Faca Heineken, 9 polegadas',
    })
    expect(plus).toBeDisabled()
    expect(
      screen.getByRole('button', { name: 'Diminuir quantidade — Faca Heineken, 9 polegadas' }),
    ).toBeEnabled()

    await user.click(
      screen.getByRole('button', { name: 'Diminuir quantidade — Faca Heineken, 9 polegadas' }),
    )
    await waitFor(() => {
      expect(plus).toBeEnabled()
    })
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([
      { kind: 'single', slug: 'faca-heineken', variantId: 3, quantity: 1 },
    ])

    await user.click(
      screen.getByRole('button', { name: 'Remover — Faca Heineken, 9 polegadas' }),
    )
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([])
    })
    expect(screen.queryByText('Faca Heineken')).not.toBeInTheDocument()
    expect(screen.getByText('Seu carrinho está vazio.')).not.toHaveAttribute('hidden')
    expect(screen.queryByRole('button', { name: 'Continuar compra' })).not.toBeInTheDocument()
  })

  it('keeps legacy items blocked beside valid listing lines', async () => {
    const user = userEvent.setup()
    renderCart({
      quantities: { 'slug-antigo': 2 },
      products: [LISTING],
      productsLoaded: false,
      listingItems: [singleItem],
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByText(/Itens de um catálogo anterior/)).toBeInTheDocument()
    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(screen.getByText(/slug-antigo/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ 'slug-antigo': 2 })

    await user.click(screen.getByRole('button', { name: 'Remover' }))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeEnabled()
    })
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({})
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([singleItem])
  })

  it('keeps focus inside the cart when the increment reaches the purchase limit', async () => {
    const user = userEvent.setup()
    renderCart({
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [{ ...singleItem, quantity: 1 }],
    })
    document.getElementById('cart').showModal()
    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()

    const plus = screen.getByRole('button', {
      name: 'Aumentar quantidade — Faca Heineken, 9 polegadas',
    })
    await user.click(plus)

    await waitFor(() => expect(plus).toBeDisabled())
    expect(
      screen.getByRole('button', { name: 'Diminuir quantidade — Faca Heineken, 9 polegadas' }),
    ).toHaveFocus()
  })

  it('shows only the error state when catalog and listing states conflict', async () => {
    const user = userEvent.setup()
    const onRetry = vi.fn()
    const pending = new Promise(() => {})
    fetchPublicListing.mockReturnValue(pending)
    const first = renderCart({
      status: 'error',
      onRetry,
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [singleItem],
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar os detalhes do carrinho.',
    )
    expect(screen.queryByText('Carregando detalhes do carrinho…')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
    expect(fetchPublicListing).toHaveBeenCalledTimes(2)
    first.unmount()

    localStorage.clear()
    fetchPublicListing.mockResolvedValue({ kind: 'unavailable', status: 503 })
    renderCart({
      status: 'loading',
      quantities: {},
      products: [LISTING],
      productsLoaded: false,
      listingItems: [singleItem],
    })
    document.getElementById('cart').showModal()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar os detalhes do carrinho.',
    )
    expect(screen.queryByText('Carregando detalhes do carrinho…')).not.toBeInTheDocument()
  })
})
