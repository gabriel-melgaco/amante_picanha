import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CartDialog from './CartDialog.jsx'
import { CartProvider } from '../lib/CartContext.jsx'
import { CART_STORAGE_KEY } from '../lib/cart.js'
import { PRODUCTS } from '../data/mock-products.js'

const PRODUCT = PRODUCTS[0]

const LISTING = {
  ...PRODUCT,
  slug: 'faca-heineken',
  name: 'Faca Heineken',
  price: '299.90',
  listing: true,
}

function renderCart({
  status = 'success',
  quantities = { [PRODUCT.slug]: 1 },
  products = PRODUCTS,
  productsLoaded = true,
} = {}) {
  localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  return render(
    <MemoryRouter initialEntries={['/']}>
      <CartProvider products={products} productsLoaded={productsLoaded}>
        <Routes>
          <Route
            path="/"
            element={<CartDialog status={status} onRetry={vi.fn()} />}
          />
          <Route path="/pre-checkout" element={<p>Pré-checkout aberto</p>} />
        </Routes>
      </CartProvider>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  localStorage.clear()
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

  it('closes the dialog and navigates to /pre-checkout', async () => {
    const user = userEvent.setup()
    renderCart()
    const dialog = document.getElementById('cart')
    dialog.showModal()
    const close = vi.spyOn(dialog, 'close')
    const button = await screen.findByRole('button', { name: 'Continuar compra' })

    await user.click(button)

    expect(close).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('Pré-checkout aberto')).toBeInTheDocument()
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
