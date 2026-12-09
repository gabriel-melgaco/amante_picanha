import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { CartProvider, useCart } from './CartContext.jsx'
import { CART_STORAGE_KEY } from './cart.js'

function CartProbe() {
  const { quantities, units } = useCart()
  return <p data-testid="cart">{units}:{JSON.stringify(quantities)}</p>
}

function renderCart(products, productsLoaded) {
  return render(
    <CartProvider products={products} productsLoaded={productsLoaded}>
      <CartProbe />
    </CartProvider>,
  )
}

beforeEach(() => {
  localStorage.clear()
})

describe('CartProvider pruning', () => {
  it('does not prune stored quantities when a successful load is empty', () => {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify({ known: 2 }))

    renderCart([], true)

    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ known: 2 })
    expect(screen.getByTestId('cart')).toHaveTextContent('2:{"known":2}')
  })

  it('still prunes unknown slugs after a non-empty successful load', () => {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify({ known: 2, gone: 1 }))

    renderCart([{ slug: 'known', price: '10.00' }], true)

    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ known: 2 })
    expect(screen.getByTestId('cart')).toHaveTextContent('2:{"known":2}')
  })

  it('does not prune while products are loading', () => {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify({ known: 2 }))

    renderCart([], false)

    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ known: 2 })
  })
})
