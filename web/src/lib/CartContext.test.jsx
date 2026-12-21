import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CartProvider, useCart } from './CartContext.jsx'
import {
  CART_LISTINGS_KEY,
  CART_STORAGE_KEY,
  CART_V2_KEY,
  cartItemKey,
} from './cart.js'

vi.mock('../api/listings.js', () => ({
  fetchPublicListing: vi.fn(),
  fetchPublicListingById: vi.fn(),
}))

import { fetchPublicListingById } from '../api/listings.js'

const SINGLE = {
  id: 10,
  kind: 'single',
  slug: 'faca',
  notice: null,
  sold_out: false,
  product: { name: 'Faca X' },
  variants: [{
    id: 3,
    label: '9 polegadas',
    available: true,
    sold_out: false,
    effective_price: '299.90',
    purchase_limit: 2,
  }],
  options: [],
  images: [],
}

const TWO_VARIANTS = {
  ...SINGLE,
  variants: [
    ...SINGLE.variants,
    {
      id: 4,
      label: '10 polegadas',
      available: true,
      sold_out: false,
      effective_price: '399.90',
      purchase_limit: null,
    },
  ],
}

const OPTIONED = {
  ...SINGLE,
  id: 11,
  slug: 'faca-opcoes',
  product: { name: 'Faca com opções' },
  options: [
    {
      id: 1,
      name: 'Tamanho',
      kind: 'single_choice',
      required: true,
      max_length: null,
      choices: [
        { id: 31, label: 'Grande' },
        { id: 32, label: 'Média' },
      ],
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
}

const KIT = {
  id: 20,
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
  images: [],
}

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

function ListingCartProbe() {
  const cart = useCart()
  const firstKey = cart.items[0]?.key
  return (
    <>
      <p data-testid="legacy-quantities">{JSON.stringify(cart.quantities)}</p>
      <p data-testid="legacy-v1">{JSON.stringify(cart.legacyListingItems)}</p>
      <p data-testid="legacy-mock">{JSON.stringify(cart.legacyMockItems)}</p>
      <p data-testid="blocked">{String(cart.blocked)}</p>
      <p data-testid="items">{JSON.stringify(cart.items)}</p>
      <p data-testid="status">{cart.listingStatus}</p>
      <p data-testid="lines">{JSON.stringify(cart.listingLines)}</p>
      <p data-testid="totals">{cart.units}|{cart.subtotalCents}</p>
      <button type="button" onClick={() => cart.addListing({ listingId: 10, kind: 'single', variantId: 3 })}>
        add-single
      </button>
      <button type="button" onClick={() => cart.addListing({ listingId: 10, kind: 'single', variantId: 3 }, 3)}>
        add-single-three
      </button>
      <button type="button" onClick={() => cart.addListing({ listingId: 20, kind: 'kit' })}>
        add-kit
      </button>
      <button
        type="button"
        onClick={() => cart.addListing({
          listingId: 11,
          kind: 'single',
          variantId: 3,
          options: [
            { optionId: 1, choiceId: 31 },
            { optionId: 2, text: '  Prato   especial ' },
          ],
        })}
      >
        add-optioned
      </button>
      <button
        type="button"
        onClick={() => cart.addListing({
          listingId: 11,
          kind: 'single',
          variantId: 3,
          options: [{ optionId: 1, choiceId: 32 }],
        })}
      >
        add-optioned-other
      </button>
      <button type="button" onClick={() => firstKey && cart.changeListing(firstKey, -1)}>
        minus-first
      </button>
      <button type="button" onClick={() => firstKey && cart.removeListing(firstKey)}>
        remove-first
      </button>
      <button type="button" onClick={() => cart.removeListing('kit:20:[]')}>
        remove-kit
      </button>
      <button type="button" onClick={() => cart.removeLegacyMock('old-mock')}>
        remove-legacy-mock
      </button>
      <button
        type="button"
        onClick={() => {
          const item = cart.legacyListingItems[0]
          if (item) cart.removeLegacyListing(item.key)
        }}
      >
        remove-legacy-listing
      </button>
      <button type="button" onClick={() => cart.retryListingItems()}>
        retry
      </button>
      <button type="button" onClick={() => cart.clearListingCart()}>
        clear-listing-cart
      </button>
    </>
  )
}

function renderListingCart({
  quantities = {},
  legacyV1 = null,
  v2 = null,
  products = [],
  productsLoaded = false,
} = {}) {
  if (legacyV1 !== null) {
    localStorage.setItem(CART_LISTINGS_KEY, JSON.stringify(legacyV1))
  }
  if (v2 !== null) {
    localStorage.setItem(CART_V2_KEY, JSON.stringify({ version: 2, items: v2 }))
  }
  if (Object.keys(quantities).length > 0) {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(quantities))
  }
  return render(
    <CartProvider products={products} productsLoaded={productsLoaded}>
      <ListingCartProbe />
    </CartProvider>,
  )
}

function linesById() {
  return Object.fromEntries(
    JSON.parse(screen.getByTestId('lines').textContent).map(line => [line.listingId, line]),
  )
}

beforeEach(() => {
  localStorage.clear()
  vi.resetAllMocks()
  fetchPublicListingById.mockImplementation(async id => {
    if (id === 10) return { kind: 'ok', listing: SINGLE }
    if (id === 11) return { kind: 'ok', listing: OPTIONED }
    if (id === 20) return { kind: 'ok', listing: KIT }
    return { kind: 'not_found', status: 404 }
  })
})

describe('CartProvider pruning and legacy preservation', () => {
  it('does not prune mock quantities while products are loading or empty', () => {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify({ known: 2 }))
    const loading = renderCart([], false)
    expect(screen.getByTestId('cart')).toHaveTextContent('2:{"known":2}')
    loading.unmount()
  })

  it('keeps mock v1 and listing v1 entries untouched and blocked', async () => {
    const legacyV1 = [{ kind: 'single', slug: 'faca', variantId: 3, quantity: 1 }]
    renderListingCart({
      quantities: { 'old-mock': 2 },
      legacyV1,
    })
    expect(screen.getByTestId('blocked')).toHaveTextContent('true')
    expect(JSON.parse(screen.getByTestId('items').textContent)).toEqual([])
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual(legacyV1)
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ 'old-mock': 2 })
    expect(screen.getByTestId('status')).toHaveTextContent('idle')
  })

  it('never reinterprets a legacy v1 slug as a current listing item', async () => {
    const legacyV1 = [{
      kind: 'single',
      slug: 'faca',
      variantId: 3,
      quantity: 2,
    }]
    renderListingCart({ legacyV1 })
    expect(screen.getByTestId('blocked')).toHaveTextContent('true')
    expect(JSON.parse(screen.getByTestId('items').textContent)).toEqual([])
    expect(fetchPublicListingById).not.toHaveBeenCalled()
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual(legacyV1)
  })

  it('removes legacy entries only through explicit actions', async () => {
    const user = userEvent.setup()
    renderListingCart({
      quantities: { 'old-mock': 2 },
      legacyV1: [{ kind: 'kit', slug: 'kit-antigo', quantity: 1 }],
    })
    expect(screen.getByTestId('blocked')).toHaveTextContent('true')
    await user.click(screen.getByRole('button', { name: 'remove-legacy-listing' }))
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([])
    expect(screen.getByTestId('blocked')).toHaveTextContent('true')
    await user.click(screen.getByRole('button', { name: 'remove-legacy-mock' }))
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({})
    expect(screen.getByTestId('blocked')).toHaveTextContent('false')
  })
})

describe('CartProvider v2 cart', () => {
  it('adds, merges identical option lines, keeps different options separate and persists canonical refs', async () => {
    const user = userEvent.setup()
    renderListingCart()

    await user.click(screen.getByRole('button', { name: 'add-single' }))
    await user.click(screen.getByRole('button', { name: 'add-single' }))
    await user.click(screen.getByRole('button', { name: 'add-kit' }))
    await user.click(screen.getByRole('button', { name: 'add-optioned' }))
    await user.click(screen.getByRole('button', { name: 'add-optioned' }))
    await user.click(screen.getByRole('button', { name: 'add-optioned-other' }))
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))

    const items = JSON.parse(screen.getByTestId('items').textContent)
    expect(items).toHaveLength(4)
    expect(items.map(item => item.key)).toEqual([
      'single:10:3:[]',
      'kit:20:[]',
      cartItemKey({
        listingId: 11,
        kind: 'single',
        variantId: 3,
        options: [
          { optionId: 1, choiceId: 31 },
          { optionId: 2, text: 'Prato especial' },
        ],
      }),
      cartItemKey({
        listingId: 11,
        kind: 'single',
        variantId: 3,
        options: [{ optionId: 1, choiceId: 32 }],
      }),
    ])
    expect(items[0].quantity).toBe(2)
    expect(items[2].quantity).toBe(2)
    expect(items[2].options).toEqual([
      { optionId: 1, choiceId: 31 },
      { optionId: 2, text: 'Prato especial' },
    ])
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
      version: 2,
      items: [
        { listingId: 10, kind: 'single', variantId: 3, quantity: 2, options: [] },
        { listingId: 20, kind: 'kit', quantity: 1, options: [] },
        {
          listingId: 11,
          kind: 'single',
          variantId: 3,
          quantity: 2,
          options: [
            { optionId: 1, choiceId: 31 },
            { optionId: 2, text: 'Prato especial' },
          ],
        },
        {
          listingId: 11,
          kind: 'single',
          variantId: 3,
          quantity: 1,
          options: [{ optionId: 1, choiceId: 32 }],
        },
      ],
    })
    expect(localStorage.getItem(CART_STORAGE_KEY)).toBe(JSON.stringify({}))
    expect(localStorage.getItem(CART_LISTINGS_KEY)).toBeNull()

    const lines = JSON.parse(screen.getByTestId('lines').textContent)
    const optioned = lines.find(line => line.listingId === 11 && line.quantity === 2)
    expect(optioned.status).toBe('ok')
    expect(optioned.optionLabels).toEqual([
      'Tamanho: Grande',
      'Observação: Prato especial',
    ])
    expect(optioned.unitPrice).toBe('299.90')
    expect(screen.getByTestId('totals').textContent).toBe(`6|${5 * 29990 + 19990}`)
  })

  it('adds requested kit quantity and supports decreasing/removing lines', async () => {
    const user = userEvent.setup()
    renderListingCart()
    await user.click(screen.getByRole('button', { name: 'add-single-three' }))
    expect(JSON.parse(screen.getByTestId('items').textContent)[0].quantity).toBe(3)
    await user.click(screen.getByRole('button', { name: 'minus-first' }))
    expect(JSON.parse(screen.getByTestId('items').textContent)[0].quantity).toBe(2)
    await user.click(screen.getByRole('button', { name: 'add-kit' }))
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))
    expect(linesById()[20].detail).toBe('2 itens')
    await user.click(screen.getByRole('button', { name: 'remove-kit' }))
    expect(JSON.parse(screen.getByTestId('items').textContent)).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'remove-first' }))
    expect(JSON.parse(screen.getByTestId('items').textContent)).toEqual([])
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({ version: 2, items: [] })
  })

  it('fetches each listing id once and resolves prices, limits and images', async () => {
    const productImage = { url: '/media/product.png', width: 10, height: 10 }
    const variantImage = { url: '/media/variant.png', width: 10, height: 10 }
    const kitImage = { url: '/media/kit.png', width: 10, height: 10 }
    fetchPublicListingById.mockImplementation(async id => {
      if (id === 10) {
        return {
          kind: 'ok',
          listing: {
            ...TWO_VARIANTS,
            product: { ...TWO_VARIANTS.product, image: productImage },
            variants: [
              { ...TWO_VARIANTS.variants[0], image: variantImage },
              { ...TWO_VARIANTS.variants[1], image: null },
            ],
          },
        }
      }
      if (id === 20) return { kind: 'ok', listing: { ...KIT, image: kitImage } }
      return { kind: 'not_found', status: 404 }
    })
    renderListingCart({
      v2: [
        { listingId: 10, kind: 'single', variantId: 3, quantity: 2, options: [] },
        { listingId: 10, kind: 'single', variantId: 4, quantity: 1, options: [] },
        { listingId: 20, kind: 'kit', quantity: 1, options: [] },
      ],
    })
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))
    expect(fetchPublicListingById).toHaveBeenCalledTimes(2)
    const lines = JSON.parse(screen.getByTestId('lines').textContent)
    expect(lines.map(line => line.image)).toEqual([
      variantImage.url,
      productImage.url,
      kitImage.url,
    ])
    expect(lines[0]).toMatchObject({
      status: 'ok',
      name: 'Faca X',
      detail: '9 polegadas',
      unitPrice: '299.90',
      unitTotalCents: 59980,
      purchaseLimit: 2,
    })
    expect(screen.getByTestId('totals').textContent).toBe(`4|${59980 + 39990 + 19990}`)
  })

  it('marks unavailable v2 lines with stable reasons without inventing prices', async () => {
    const details = {
      10: { kind: 'ok', listing: SINGLE },
      11: { kind: 'ok', listing: OPTIONED },
      16: { kind: 'ok', listing: { ...OPTIONED, id: 16, slug: 'faca-opcoes-2' } },
      17: {
        kind: 'ok',
        listing: {
          ...SINGLE,
          id: 17,
          slug: 'faca-esgotada',
          variants: [{ ...SINGLE.variants[0], available: false, sold_out: true }],
        },
      },
      12: { kind: 'ok', listing: { ...SINGLE, id: 12, notice: 'paused' } },
      13: {
        kind: 'ok',
        listing: {
          ...SINGLE,
          id: 13,
          variants: [{ ...SINGLE.variants[0], effective_price: null }],
        },
      },
      14: { kind: 'not_found' },
    }
    fetchPublicListingById.mockImplementation(async id => details[id] ?? { kind: 'not_found' })
    renderListingCart({
      v2: [
        { listingId: 17, kind: 'single', variantId: 3, quantity: 1, options: [] },
        { listingId: 10, kind: 'single', variantId: 3, quantity: 3, options: [] },
        { listingId: 10, kind: 'single', variantId: 99, quantity: 1, options: [] },
        { listingId: 12, kind: 'single', variantId: 3, quantity: 1, options: [] },
        { listingId: 13, kind: 'single', variantId: 3, quantity: 1, options: [] },
        { listingId: 14, kind: 'single', variantId: 3, quantity: 1, options: [] },
        { listingId: 11, kind: 'single', variantId: 3, quantity: 1, options: [] },
        {
          listingId: 16,
          kind: 'single',
          variantId: 3,
          quantity: 1,
          options: [{ optionId: 1, choiceId: 999 }],
        },
        { listingId: 15, kind: 'kit', quantity: 1, options: [] },
      ],
    })
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))
    const lines = screen.getByTestId('lines').textContent
    const parsed = JSON.parse(lines)
    const byKey = Object.fromEntries(parsed.map(line => [line.key, line]))
    expect(byKey['single:17:3:[]']).toMatchObject({ status: 'unavailable', reason: 'sold_out' })
    expect(byKey['single:11:3:[]']).toMatchObject({ status: 'unavailable', reason: 'option_required' })
    expect(byKey['single:10:3:[]']).toMatchObject({ status: 'unavailable', reason: 'limit_exceeded', purchaseLimit: 2 })
    expect(byKey['single:10:99:[]']).toMatchObject({ status: 'unavailable', reason: 'variant_missing' })
    expect(byKey['single:12:3:[]']).toMatchObject({ status: 'unavailable', reason: 'notice', notice: 'paused' })
    expect(byKey['single:13:3:[]']).toMatchObject({ status: 'unavailable', reason: 'price_unavailable', unitPrice: null })
    expect(byKey['single:14:3:[]']).toMatchObject({ status: 'unavailable', reason: 'not_found' })
    expect(byKey['single:16:3:[{"optionId":1,"choiceId":999}]']).toMatchObject({ status: 'unavailable', reason: 'option_invalid' })
    expect(byKey['kit:15:[]']).toMatchObject({ status: 'unavailable', reason: 'not_found' })
    expect(screen.getByTestId('totals').textContent.endsWith('|0')).toBe(true)
  })

  it('retries only transient detail errors and caches success/not_found', async () => {
    const user = userEvent.setup()
    const calls = { 10: 0, 20: 0, 40: 0 }
    fetchPublicListingById.mockImplementation(async id => {
      calls[id] += 1
      if (id === 40) return { kind: 'not_found', status: 404 }
      if (id === 20 && calls[20] === 1) return { kind: 'unavailable', status: 503 }
      if (id === 20) return { kind: 'ok', listing: KIT }
      return { kind: 'ok', listing: SINGLE }
    })
    renderListingCart({
      v2: [
        { listingId: 10, kind: 'single', variantId: 3, quantity: 1, options: [] },
        { listingId: 20, kind: 'kit', quantity: 1, options: [] },
        { listingId: 40, kind: 'kit', quantity: 1, options: [] },
      ],
    })
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('error'))
    expect(calls).toEqual({ 10: 1, 20: 1, 40: 1 })
    expect(JSON.parse(screen.getByTestId('lines').textContent)).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: 'retry' }))
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))
    expect(calls).toEqual({ 10: 1, 20: 2, 40: 1 })
  })

  it('aborts stale detail reads when the last line is removed', async () => {
    const user = userEvent.setup()
    let resolveFetch
    let signal
    const pending = new Promise(resolve => { resolveFetch = resolve })
    fetchPublicListingById.mockImplementation((id, options) => {
      signal = options?.signal
      return pending
    })
    renderListingCart({
      v2: [{ listingId: 10, kind: 'single', variantId: 3, quantity: 1, options: [] }],
    })
    await waitFor(() => expect(fetchPublicListingById).toHaveBeenCalledTimes(1))
    await user.click(screen.getByRole('button', { name: 'remove-first' }))
    expect(signal.aborted).toBe(true)
    await act(async () => {
      resolveFetch({ kind: 'ok', listing: SINGLE })
      await pending
    })
    expect(screen.getByTestId('status')).toHaveTextContent('idle')
    expect(screen.getByTestId('lines')).toHaveTextContent('[]')
  })

  it('clears only confirmed v2 items and preserves legacy carts', async () => {
    const user = userEvent.setup()
    fetchPublicListingById.mockResolvedValue({ kind: 'ok', listing: SINGLE })
    renderListingCart({
      quantities: { 'old-slug': 1 },
      legacyV1: [{
        kind: 'single', slug: 'slug-v1', variantId: 2, quantity: 1,
      }],
      v2: [{ listingId: 10, kind: 'single', variantId: 3, quantity: 1, options: [] }],
    })
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))

    await user.click(screen.getByRole('button', { name: 'clear-listing-cart' }))

    expect(screen.getByTestId('items')).toHaveTextContent('[]')
    expect(screen.getByTestId('lines')).toHaveTextContent('[]')
    expect(screen.getByTestId('legacy-quantities')).toHaveTextContent('old-slug')
    expect(screen.getByTestId('legacy-v1')).toHaveTextContent('slug-v1')
    expect(JSON.parse(localStorage.getItem(CART_V2_KEY))).toEqual({
      version: 2,
      items: [],
    })
  })
})
