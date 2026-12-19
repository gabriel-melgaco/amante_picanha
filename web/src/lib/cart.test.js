import { expect, it } from 'vitest'
import {
  CART_LISTINGS_KEY,
  cartLineUnavailableMessage,
  formatBRL,
  listingItemKey,
  parseListingCart,
  parseStoredCart,
  priceCents,
  serializeListingCart,
  subtotalCents,
} from './cart.js'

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

it('parses only valid listing references and keeps the last duplicate', () => {
  expect(CART_LISTINGS_KEY).toBe('amante-da-picanha.cart.listings.v1')
  const raw = JSON.stringify([
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 5 },
    { kind: 'kit', slug: 'kit-churrasco', quantity: 1 },
    { kind: 'kit', slug: 'kit-com-variante', variantId: 4, quantity: 1 },
    { kind: 'single', slug: 'faca', variantId: 0, quantity: 1 },
    { kind: 'single', slug: '', variantId: 3, quantity: 1 },
    { kind: 'single', slug: 'x'.repeat(161), variantId: 3, quantity: 1 },
    { kind: 'single', slug: 'faca', variantId: '3', quantity: 1 },
    { kind: 'kit', slug: 'kit-zero', quantity: 0 },
    { kind: 'kit', slug: 'kit-float', quantity: 1.5 },
    { kind: 'caixa', slug: 'faca', quantity: 1 },
    null,
  ])
  expect(parseListingCart(raw)).toEqual([
    { key: 'single:faca:3', kind: 'single', slug: 'faca', variantId: 3, quantity: 5 },
    { key: 'kit:kit-churrasco', kind: 'kit', slug: 'kit-churrasco', variantId: null, quantity: 1 },
  ])
  expect(parseListingCart('{"kind":"kit"}')).toEqual([])
  expect(parseListingCart('not json')).toEqual([])
})

it('serializes listing references without derived keys or kit variant ids', () => {
  const items = parseListingCart(JSON.stringify([
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
    { kind: 'kit', slug: 'kit', quantity: 1 },
  ]))
  expect(JSON.parse(serializeListingCart(items))).toEqual([
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
    { kind: 'kit', slug: 'kit', quantity: 1 },
  ])
  expect(listingItemKey({ kind: 'single', slug: 'faca', variantId: 3 })).toBe('single:faca:3')
  expect(listingItemKey({ kind: 'kit', slug: 'kit' })).toBe('kit:kit')
})

it('maps unavailable reasons to fixed Portuguese messages', () => {
  expect(cartLineUnavailableMessage({ reason: 'not_found' })).toBe('Anúncio não encontrado.')
  expect(cartLineUnavailableMessage({ reason: 'notice', notice: 'paused' })).toBe('Anúncio pausado.')
  expect(cartLineUnavailableMessage({ reason: 'notice', notice: 'ended' })).toBe('Anúncio encerrado.')
  expect(cartLineUnavailableMessage({ reason: 'notice', notice: 'unavailable' })).toBe('Anúncio indisponível.')
  expect(cartLineUnavailableMessage({ reason: 'sold_out' })).toBe('Esgotado.')
  expect(cartLineUnavailableMessage({ reason: 'variant_missing' })).toBe('Variante indisponível.')
  expect(cartLineUnavailableMessage({ reason: 'price_unavailable' })).toBe('Preço indisponível.')
  expect(cartLineUnavailableMessage({ reason: 'limit_exceeded', purchaseLimit: 2 }))
    .toBe('Quantidade acima do limite de 2 unidade(s).')
})
