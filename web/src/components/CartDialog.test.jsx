import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CartDialog from './CartDialog.jsx'
import { CartProvider } from '../lib/CartContext.jsx'
import {
  CART_LISTINGS_KEY,
  CART_STORAGE_KEY,
  CART_V2_KEY,
  cartItemKey,
} from '../lib/cart.js'
import { CHECKOUT_INTENT_KEY } from '../lib/checkoutIntent.js'
import { PRODUCTS } from '../data/mock-products.js'

vi.mock('../api/listings.js', () => ({
  fetchPublicListing: vi.fn(),
  fetchPublicListingById: vi.fn(),
}))

import { fetchPublicListingById } from '../api/listings.js'

const PRODUCT = PRODUCTS[0]

const SINGLE_DETAIL = {
  id: 10,
  kind: 'single',
  slug: 'faca-heineken',
  notice: null,
  sold_out: false,
  product: {
    name: 'Faca Heineken',
    image: null,
  },
  images: [],
  variants: [{
    id: 3,
    label: '9 polegadas',
    available: true,
    sold_out: false,
    effective_price: '299.90',
    purchase_limit: 2,
    image: null,
  }],
  options: [],
}

const KIT_DETAIL = {
  id: 20,
  kind: 'kit',
  slug: 'kit-churrasco',
  notice: null,
  title: 'Kit Churrasco',
  sold_out: false,
  price_from: '199.90',
  image: null,
  images: [],
  items: [
    { product: { name: 'Faca' }, quantity: 2 },
    { product: { name: 'Tábua' }, quantity: 1 },
  ],
}

function v2Item(overrides = {}) {
  const base = {
    listingId: 10,
    kind: 'single',
    variantId: 3,
    quantity: 1,
    options: [],
  }
  const merged = { ...base, ...overrides }
  return { ...merged, key: cartItemKey(merged) }
}

const singleItem = v2Item()
const kitItem = v2Item({
  listingId: 20,
  kind: 'kit',
  variantId: null,
  quantity: 1,
  options: [],
})

function renderCart({
  status = 'success',
  quantities = {},
  products = [],
  productsLoaded = false,
  legacyV1 = null,
  items = null,
  onRetry = vi.fn(),
} = {}) {
  if (legacyV1 !== null) {
    localStorage.setItem(CART_LISTINGS_KEY, JSON.stringify(legacyV1))
  }
  if (items !== null) {
    localStorage.setItem(CART_V2_KEY, JSON.stringify({
      version: 2,
      items: items.map(({ key: _key, ...item }) => item),
    }))
  }
  if (Object.keys(quantities).length > 0) {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  }
  return render(
    <MemoryRouter initialEntries={['/']}>
      <CartProvider products={products} productsLoaded={productsLoaded}>
        <Routes>
          <Route
            path="/"
            element={<CartDialog status={status} onRetry={onRetry} />}
          />
          <Route path="/checkout" element={<p>Checkout aberto</p>} />
          <Route path="/produto/:slug" element={<p>Detalhe do anúncio</p>} />
        </Routes>
      </CartProvider>
    </MemoryRouter>,
  )
}

function openCart() {
  document.getElementById('cart').showModal()
}

beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  fetchPublicListingById.mockImplementation(async id => (
    id === 20
      ? { kind: 'ok', listing: KIT_DETAIL }
      : { kind: 'ok', listing: SINGLE_DETAIL }
  ))
})

afterEach(() => {
  localStorage.clear()
})

describe('CartDialog continue action', () => {
  it('shows Continuar compra only with successful catalog and valid v2 items', async () => {
    renderCart({ items: [singleItem] })
    openCart()
    expect(
      await screen.findByRole('button', { name: 'Continuar compra' }),
    ).toBeEnabled()
    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
  })

  it('closes the dialog and navigates to /checkout', async () => {
    const user = userEvent.setup()
    renderCart({ items: [singleItem] })
    openCart()
    const dialog = document.getElementById('cart')
    const close = vi.spyOn(dialog, 'close')
    const button = await screen.findByRole('button', { name: 'Continuar compra' })
    await screen.findByText('Faca Heineken')

    await user.click(button)

    expect(close).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('Checkout aberto')).toBeInTheDocument()
    expect(sessionStorage.getItem(CHECKOUT_INTENT_KEY)).toBe('checkout')
  })

  it('keeps legacy mock and listings.v1 blocked without pruning or reinterpreting slugs', async () => {
    const user = userEvent.setup()
    const legacyV1 = [{
      kind: 'single',
      slug: PRODUCT.slug,
      variantId: 3,
      quantity: 1,
    }]
    renderCart({
      quantities: { 'slug-antigo': 2 },
      legacyV1,
    })
    openCart()

    expect(await screen.findByText(/Itens de um catálogo anterior/)).toBeInTheDocument()
    expect(screen.getByText(/slug-antigo/)).toBeInTheDocument()
    expect(screen.getByText(new RegExp(PRODUCT.slug))).toBeInTheDocument()
    expect(screen.getAllByText(/mesmo identificador não é este item/)).toHaveLength(2)
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 0,00')
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({
      'slug-antigo': 2,
    })
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual(legacyV1)
    expect(fetchPublicListingById).not.toHaveBeenCalled()
    expect(
      screen.getAllByRole('link', { name: 'Recriar na versão nova' })
        .map(link => link.getAttribute('href')),
    ).toContain(`/produto/${PRODUCT.slug}`)

    await user.click(screen.getAllByRole('button', { name: 'Remover' })[0])
    await user.click(screen.getAllByRole('button', { name: 'Remover' })[0])
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({})
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([])
  })

  it('blocks the action when legacy and valid v2 items coexist until removed', async () => {
    const user = userEvent.setup()
    renderCart({
      quantities: { 'slug-antigo': 2 },
      items: [singleItem],
    })
    openCart()

    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(screen.getByText(/Itens de um catálogo anterior/)).toBeInTheDocument()
    const continueButton = screen.getByRole('button', { name: 'Continuar compra' })
    expect(continueButton).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Remover' }))

    await waitFor(() => expect(continueButton).toBeEnabled())
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({})
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY)).items).toHaveLength(1)
  })
})

describe('CartDialog v2 cart lines', () => {
  it('renders single and kit lines with preview prices, options, subtotal and navigation', async () => {
    const user = userEvent.setup()
    const optioned = v2Item({
      listingId: 11,
      options: [
        { optionId: 1, choiceId: 11 },
        { optionId: 2, text: 'Prato especial' },
      ],
    })
    fetchPublicListingById.mockImplementation(async id => {
      if (id === 20) return { kind: 'ok', listing: KIT_DETAIL }
      if (id === 11) {
        return {
          kind: 'ok',
          listing: {
            ...SINGLE_DETAIL,
            id: 11,
            slug: 'faca-opcoes',
            options: [
              {
                id: 1,
                name: 'Tamanho',
                kind: 'single_choice',
                required: true,
                max_length: null,
                choices: [{ id: 11, label: 'Grande' }],
              },
              {
                id: 2,
                name: 'Observação',
                kind: 'free_text',
                required: false,
                max_length: 20,
                choices: [],
              },
            ],
          },
        }
      }
      return { kind: 'ok', listing: SINGLE_DETAIL }
    })
    renderCart({
      items: [
        optioned,
        { ...singleItem, quantity: 2 },
        kitItem,
      ],
    })
    openCart()

    expect((await screen.findAllByText('Faca Heineken')).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/9 polegadas · R\$\s*299,90 por unidade/).length).toBeGreaterThan(0)
    expect(screen.getByText(/Tamanho: Grande · Observação: Prato especial/)).toBeInTheDocument()
    expect(screen.getByText('Kit Churrasco')).toBeInTheDocument()
    expect(screen.getByText(/2 itens · R\$\s*199,90 por unidade/)).toBeInTheDocument()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 1.099,60')
    expect(screen.getByText('Subtotal ilustrativo')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Continuar compra' }))
    expect(await screen.findByText('Checkout aberto')).toBeInTheDocument()
  })

  it('renders thumbnails from variant, product and kit photos', async () => {
    const variantImage = { url: '/media/faca.png', width: 10, height: 10 }
    const kitImage = { url: '/media/kit.png', width: 10, height: 10 }
    fetchPublicListingById.mockImplementation(async id => (
      id === 20
        ? { kind: 'ok', listing: { ...KIT_DETAIL, image: kitImage } }
        : {
            kind: 'ok',
            listing: {
              ...SINGLE_DETAIL,
              variants: [{ ...SINGLE_DETAIL.variants[0], image: variantImage }],
            },
          }
    ))
    renderCart({ items: [singleItem, kitItem] })
    openCart()

    const singleRow = (await screen.findByText('Faca Heineken')).closest('li')
    expect(singleRow.querySelector('img')).toHaveAttribute('src', variantImage.url)
    const kitRow = (await screen.findByText('Kit Churrasco')).closest('li')
    expect(kitRow.querySelector('img')).toHaveAttribute('src', kitImage.url)
  })

  it('shows loading while details resolve, errors on failure and retries only the failed read', async () => {
    const user = userEvent.setup()
    let resolveDetail
    const pending = new Promise(resolve => { resolveDetail = resolve })
    fetchPublicListingById.mockReturnValueOnce(pending)
    renderCart({ items: [singleItem] })
    openCart()

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Carregando detalhes do carrinho…',
    )
    expect(screen.queryByRole('button', { name: 'Continuar compra' })).not.toBeInTheDocument()

    await act(async () => {
      resolveDetail({ kind: 'unavailable', status: 503 })
      await pending
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar os detalhes do carrinho.',
    )
    fetchPublicListingById.mockResolvedValueOnce({ kind: 'ok', listing: SINGLE_DETAIL })
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()
    expect(fetchPublicListingById).toHaveBeenCalledTimes(2)
  })

  it('shows unavailable lines without subtotal contribution and blocks continue', async () => {
    fetchPublicListingById.mockImplementation(async id => {
      if (id === 30) return { kind: 'not_found', status: 404 }
      if (id === 31) {
        return {
          kind: 'ok',
          listing: {
            ...SINGLE_DETAIL,
            id: 31,
            variants: [{ ...SINGLE_DETAIL.variants[0], available: false, sold_out: true }],
          },
        }
      }
      return { kind: 'ok', listing: SINGLE_DETAIL }
    })
    renderCart({
      items: [
        v2Item({ listingId: 30 }),
        v2Item({ listingId: 31 }),
        { ...singleItem, quantity: 3 },
      ],
    })
    openCart()

    expect(await screen.findByText('Anúncio não encontrado.')).toBeInTheDocument()
    expect(screen.getByText('Esgotado.')).toBeInTheDocument()
    expect(screen.getByText('Quantidade acima do limite de 2 unidade(s).')).toBeInTheDocument()
    expect(document.getElementById('cart-total')).toHaveTextContent('R$ 0,00')
    expect(screen.getByRole('button', { name: 'Continuar compra' })).toBeDisabled()

    const notFoundRow = document.querySelector('[data-cart-key="single:30:3:[]"]')
    expect(within(notFoundRow).queryByText(/R\$/)).not.toBeInTheDocument()
    expect(
      within(notFoundRow).getByRole('button', { name: /Aumentar quantidade/ }),
    ).toBeDisabled()
  })

  it('updates quantity, disables + at the purchase limit and keeps focus', async () => {
    const user = userEvent.setup()
    renderCart({ items: [{ ...singleItem, quantity: 2 }] })
    openCart()
    expect(await screen.findByText('Faca Heineken')).toBeInTheDocument()

    const plus = screen.getByRole('button', {
      name: 'Aumentar quantidade — Faca Heineken, 9 polegadas',
    })
    expect(plus).toBeDisabled()
    const minus = screen.getByRole('button', {
      name: 'Diminuir quantidade — Faca Heineken, 9 polegadas',
    })
    await user.click(minus)
    await waitFor(() => expect(plus).toBeEnabled())
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY)).items[0].quantity).toBe(1)

    await user.click(plus)
    await waitFor(() => expect(plus).toBeDisabled())
    expect(minus).toHaveFocus()
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY)).items[0].quantity).toBe(2)

    await user.click(screen.getByRole('button', {
      name: 'Remover — Faca Heineken, 9 polegadas',
    }))
    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(CART_V2_KEY)).items).toEqual([])
    })
    expect(screen.getByText('Seu carrinho está vazio.')).not.toHaveAttribute('hidden')
  })

  it('does not allow continuing when catalog or detail loading/error conflicts', async () => {
    const onRetry = vi.fn()
    const pending = new Promise(() => {})
    fetchPublicListingById.mockReturnValue(pending)
    const first = renderCart({ status: 'error', items: [singleItem], onRetry })
    openCart()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível carregar os detalhes do carrinho.',
    )
    expect(screen.queryByText('Carregando detalhes do carrinho…')).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
    first.unmount()
    expect(fetchPublicListingById).toHaveBeenCalled()
  })
})
