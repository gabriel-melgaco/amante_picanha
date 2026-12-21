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
import {
  CART_V2_KEY,
  cartItemKey,
  normalizeCartOptions,
  normalizeOptionText,
  parseCartV2,
  serializeCartV2,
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


it('keeps v2 entries in a new storage key with canonical normalized options', () => {
  expect(CART_V2_KEY).toBe('amante-da-picanha.cart.listings.v2')
  expect(CART_V2_KEY).not.toBe(CART_LISTINGS_KEY)
  expect(normalizeOptionText('  Prato\u00a0  especial \n')).toBe('Prato especial')
  expect(normalizeOptionText('Cafe\u0301')).toBe('Café')
  expect(normalizeCartOptions([
    { optionId: 2, choiceId: 9 },
    { optionId: 1, text: '  Prato   especial ' },
    { optionId: 3, text: '   ' },
  ])).toEqual([
    { optionId: 1, text: 'Prato especial' },
    { optionId: 2, choiceId: 9 },
  ])
  expect(normalizeCartOptions([{ optionId: 1, text: 'a', extra: 1 }])).toBeNull()
  expect(normalizeCartOptions([{ optionId: 1, choiceId: 2, text: 'a' }])).toBeNull()
  expect(normalizeCartOptions([
    { optionId: 1, choiceId: 2 },
    { optionId: 1, choiceId: 3 },
  ])).toBeNull()
  expect(normalizeCartOptions([{ optionId: 0, choiceId: 2 }])).toBeNull()
})

it('builds line identity from listing, variant and normalized options', () => {
  const base = {
    listingId: 10,
    kind: 'single',
    variantId: 3,
    options: [
      { optionId: 2, text: 'Prato  especial' },
      { optionId: 1, choiceId: 5 },
    ],
  }
  const same = {
    ...base,
    options: [
      { optionId: 1, choiceId: 5 },
      { optionId: 2, text: 'Prato especial' },
    ],
  }
  const different = {
    ...base,
    options: [{ optionId: 1, choiceId: 6 }],
  }
  expect(cartItemKey(base)).toBe(cartItemKey(same))
  expect(cartItemKey(base)).not.toBe(cartItemKey(different))
  expect(cartItemKey(base)).toContain('single:10:3:')
  expect(cartItemKey({ listingId: 20, kind: 'kit', options: [] })).toBe('kit:20:[]')
  expect(cartItemKey({ listingId: 20, kind: 'kit', options: [{ optionId: 1, choiceId: 2 }] })).toBeNull()
})

it('parses and serializes only canonical v2 refs and merges identical lines', () => {
  const raw = JSON.stringify({
    version: 2,
    items: [
      {
        listingId: 10,
        kind: 'single',
        variantId: 3,
        quantity: 1,
        options: [
          { optionId: 2, text: '  Prato   especial ' },
          { optionId: 1, choiceId: 5 },
        ],
        price: '0.01',
        stock: 999,
      },
      {
        listingId: 10,
        kind: 'single',
        variantId: 3,
        quantity: 2,
        options: [
          { optionId: 1, choiceId: 5 },
          { optionId: 2, text: 'Prato especial' },
        ],
      },
      {
        listingId: 10,
        kind: 'single',
        variantId: 3,
        quantity: 1,
        options: [{ optionId: 1, choiceId: 6 }],
      },
      {
        listingId: 20,
        kind: 'kit',
        quantity: 1,
        options: [],
      },
      { listingId: 20, kind: 'kit', quantity: 1, options: [{ optionId: 1, choiceId: 2 }] },
      { listingId: 0, kind: 'single', variantId: 3, quantity: 1, options: [] },
      { listingId: 10, kind: 'single', variantId: 3, quantity: 0, options: [] },
      null,
    ],
  })
  const items = parseCartV2(raw)
  expect(items).toHaveLength(3)
  expect(items[0]).toMatchObject({ listingId: 10, kind: 'single', variantId: 3, quantity: 3 })
  expect(items[0].options).toEqual([
    { optionId: 1, choiceId: 5 },
    { optionId: 2, text: 'Prato especial' },
  ])
  expect(items[1]).toMatchObject({ quantity: 1, options: [{ optionId: 1, choiceId: 6 }] })
  expect(items[2]).toMatchObject({ listingId: 20, kind: 'kit', variantId: null, quantity: 1, options: [] })

  const serialized = JSON.parse(serializeCartV2(items))
  expect(serialized).toEqual({
    version: 2,
    items: [
      {
        listingId: 10,
        kind: 'single',
        variantId: 3,
        quantity: 3,
        options: [{ optionId: 1, choiceId: 5 }, { optionId: 2, text: 'Prato especial' }],
      },
      {
        listingId: 10,
        kind: 'single',
        variantId: 3,
        quantity: 1,
        options: [{ optionId: 1, choiceId: 6 }],
      },
      { listingId: 20, kind: 'kit', quantity: 1, options: [] },
    ],
  })
  expect(parseCartV2(JSON.stringify([{ kind: 'single', slug: 'faca', variantId: 3, quantity: 1 }]))).toEqual([])
  expect(parseCartV2('{"version":1,"items":[]}')).toEqual([])
  expect(parseCartV2('not json')).toEqual([])
  expect(cartLineUnavailableMessage({ reason: 'option_required' })).toBe('Preencha as opções obrigatórias do anúncio.')
  expect(cartLineUnavailableMessage({ reason: 'option_invalid' })).toMatch(/^Opções/)
})
