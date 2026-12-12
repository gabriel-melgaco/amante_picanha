import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CartDialog from './CartDialog.jsx'
import { CartProvider } from '../lib/CartContext.jsx'
import { CART_STORAGE_KEY } from '../lib/cart.js'
import { PRODUCTS } from '../data/mock-products.js'

const PRODUCT = PRODUCTS[0]

function renderCart({ status = 'success', quantities = { [PRODUCT.slug]: 1 } } = {}) {
  localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  return render(
    <MemoryRouter initialEntries={['/']}>
      <CartProvider products={PRODUCTS} productsLoaded>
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
