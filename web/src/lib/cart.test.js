import { expect, it } from 'vitest'
import { formatBRL, parseStoredCart, priceCents, subtotalCents } from './cart.js'

it('converts decimal strings to cents without float drift', () => {
  expect(priceCents('329.00')).toBe(32900)
  expect(priceCents('59.90')).toBe(5990)
})

it('formats BRL and subtotals', () => {
  expect(formatBRL('329.00')).toMatch(/R\$\s?329,00/)
  const products = [
    { slug: 'a', price: '10.00' },
    { slug: 'b', price: '2.50' },
  ]
  expect(subtotalCents(products, { a: 2, b: 3, missing: 9 })).toBe(2750)
})

it('keeps only positive safe integers from storage', () => {
  expect(parseStoredCart('{"a":2,"b":0,"c":-1,"d":1.5,"e":"3"}')).toEqual({ a: 2 })
  expect(parseStoredCart('not json')).toEqual({})
  expect(parseStoredCart(null)).toEqual({})
})
