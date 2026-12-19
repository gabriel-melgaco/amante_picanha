import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CartProvider, useCart } from './CartContext.jsx'
import { CART_LISTINGS_KEY, CART_STORAGE_KEY } from './cart.js'

vi.mock('../api/listings.js', () => ({
  fetchPublicListing: vi.fn(),
}))

import { fetchPublicListing } from '../api/listings.js'

const SINGLE = {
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

const KIT = {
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
  return (
    <>
      <p data-testid="legacy-quantities">{JSON.stringify(cart.quantities)}</p>
      <p data-testid="items">{JSON.stringify(cart.listingItems)}</p>
      <p data-testid="status">{cart.listingStatus}</p>
      <p data-testid="lines">{JSON.stringify(cart.listingLines)}</p>
      <p data-testid="totals">{cart.units}|{cart.subtotalCents}</p>
      <button
        type="button"
        onClick={() => cart.addListing({ kind: 'single', slug: 'faca', variantId: 3 })}
      >
        add-single
      </button>
      <button
        type="button"
        onClick={() => cart.addListing(
          { kind: 'single', slug: 'faca', variantId: 3 },
          3,
        )}
      >
        add-single-three
      </button>
      <button
        type="button"
        onClick={() => cart.addListing({ kind: 'kit', slug: 'kit-churrasco' })}
      >
        add-kit
      </button>
      <button
        type="button"
        onClick={() => cart.changeListing('single:faca:3', -1)}
      >
        minus-single
      </button>
      <button
        type="button"
        onClick={() => cart.removeListing('single:faca:3')}
      >
        remove-single
      </button>
      <button
        type="button"
        onClick={() => cart.removeListing('kit:kit-churrasco')}
      >
        remove-kit
      </button>
      <button type="button" onClick={() => cart.retryListingItems()}>
        retry
      </button>
    </>
  )
}

function renderListingCart({
  quantities = {},
  listingItems = null,
  products = [],
  productsLoaded = false,
} = {}) {
  if (listingItems !== null) {
    localStorage.setItem(CART_LISTINGS_KEY, JSON.stringify(listingItems))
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

function linesBySlug() {
  return Object.fromEntries(
    JSON.parse(screen.getByTestId('lines').textContent).map(line => [line.slug, line]),
  )
}

beforeEach(() => {
  localStorage.clear()
  vi.resetAllMocks()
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

describe('CartProvider real listing cart', () => {
  it('adds, increments, changes and removes listing lines without touching the legacy key', async () => {
    const user = userEvent.setup()
    fetchPublicListing.mockImplementation(async slug => (
      slug === 'kit-churrasco'
        ? { kind: 'ok', listing: KIT }
        : { kind: 'ok', listing: SINGLE }
    ))
    renderListingCart({
      quantities: { mock: 2, legacy: 2 },
      products: [{ slug: 'mock', price: '100.00' }],
    })

    await user.click(screen.getByRole('button', { name: 'add-single' }))
    await user.click(screen.getByRole('button', { name: 'add-single' }))
    await user.click(screen.getByRole('button', { name: 'add-kit' }))
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))

    expect(JSON.parse(screen.getByTestId('items').textContent)).toEqual([
      { key: 'single:faca:3', kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
      { key: 'kit:kit-churrasco', kind: 'kit', slug: 'kit-churrasco', variantId: null, quantity: 1 },
    ])
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([
      { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
      { kind: 'kit', slug: 'kit-churrasco', quantity: 1 },
    ])
    expect(JSON.parse(localStorage.getItem(CART_STORAGE_KEY))).toEqual({ mock: 2, legacy: 2 })
    expect(screen.getByTestId('legacy-quantities')).toHaveTextContent('{"mock":2,"legacy":2}')
    expect(screen.getByTestId('totals')).toHaveTextContent('7|99970')

    await user.click(screen.getByRole('button', { name: 'minus-single' }))
    expect(JSON.parse(screen.getByTestId('items').textContent)[0].quantity).toBe(1)
    expect(screen.getByTestId('totals')).toHaveTextContent('6|69980')

    await user.click(screen.getByRole('button', { name: 'minus-single' }))
    expect(JSON.parse(screen.getByTestId('items').textContent)).toEqual([
      { key: 'kit:kit-churrasco', kind: 'kit', slug: 'kit-churrasco', variantId: null, quantity: 1 },
    ])
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([
      { kind: 'kit', slug: 'kit-churrasco', quantity: 1 },
    ])

    await user.click(screen.getByRole('button', { name: 'remove-kit' }))
    expect(JSON.parse(screen.getByTestId('items').textContent)).toEqual([])
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([])
    expect(screen.getByTestId('status')).toHaveTextContent('idle')
    expect(screen.getByTestId('lines')).toHaveTextContent('[]')
    expect(screen.getByTestId('totals')).toHaveTextContent('4|20000')
  })

  it('adds the requested quantity in one call', async () => {
    const user = userEvent.setup()
    fetchPublicListing.mockResolvedValue({ kind: 'ok', listing: SINGLE })
    renderListingCart()

    await user.click(screen.getByRole('button', { name: 'add-single-three' }))

    expect(JSON.parse(screen.getByTestId('items').textContent)).toEqual([
      {
        key: 'single:faca:3',
        kind: 'single',
        slug: 'faca',
        variantId: 3,
        quantity: 3,
      },
    ])
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([
      { kind: 'single', slug: 'faca', variantId: 3, quantity: 3 },
    ])
  })

  it('fetches each listing slug once and resolves variant and kit lines with subtotal', async () => {
    fetchPublicListing.mockImplementation(async slug => ({
      kind: 'ok',
      listing: slug === 'kit-churrasco' ? KIT : TWO_VARIANTS,
    }))
    renderListingCart({
      listingItems: [
        { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
        { kind: 'single', slug: 'faca', variantId: 4, quantity: 1 },
        { kind: 'kit', slug: 'kit-churrasco', quantity: 1 },
      ],
    })

    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))

    expect(fetchPublicListing).toHaveBeenCalledTimes(2)
    expect(fetchPublicListing.mock.calls.map(([slug]) => slug).sort())
      .toEqual(['faca', 'kit-churrasco'])
    expect(JSON.parse(screen.getByTestId('lines').textContent)).toEqual([
      {
        key: 'single:faca:3', kind: 'single', slug: 'faca', variantId: 3, quantity: 2,
        status: 'ok', reason: null, notice: null, name: 'Faca X', detail: '9 polegadas',
        unitPrice: '299.90', unitTotalCents: 59980, purchaseLimit: 2, image: null,
      },
      {
        key: 'single:faca:4', kind: 'single', slug: 'faca', variantId: 4, quantity: 1,
        status: 'ok', reason: null, notice: null, name: 'Faca X', detail: '10 polegadas',
        unitPrice: '399.90', unitTotalCents: 39990, purchaseLimit: null, image: null,
      },
      {
        key: 'kit:kit-churrasco', kind: 'kit', slug: 'kit-churrasco', variantId: null, quantity: 1,
        status: 'ok', reason: null, notice: null, name: 'Kit Churrasco', detail: '2 itens',
        unitPrice: '199.90', unitTotalCents: 19990, purchaseLimit: null, image: null,
      },
    ])
    expect(screen.getByTestId('totals')).toHaveTextContent('4|119960')
    expect(JSON.parse(localStorage.getItem(CART_LISTINGS_KEY))).toEqual([
      { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
      { kind: 'single', slug: 'faca', variantId: 4, quantity: 1 },
      { kind: 'kit', slug: 'kit-churrasco', quantity: 1 },
    ])
  })

  it('resolves listing line images from variant, product and kit photos', async () => {
    const productImage = { url: '/media/product.png', width: 10, height: 10 }
    const variantImage = { url: '/media/variant.png', width: 10, height: 10 }
    const kitImage = { url: '/media/kit.png', width: 10, height: 10 }
    const withImages = {
      ...TWO_VARIANTS,
      product: { ...TWO_VARIANTS.product, image: productImage },
      variants: [
        { ...TWO_VARIANTS.variants[0], image: variantImage },
        { ...TWO_VARIANTS.variants[1], image: null },
      ],
    }
    fetchPublicListing.mockImplementation(async slug => ({
      kind: 'ok',
      listing: slug === 'kit-churrasco'
        ? { ...KIT, image: kitImage }
        : withImages,
    }))
    renderListingCart({
      listingItems: [
        { kind: 'single', slug: 'faca', variantId: 3, quantity: 1 },
        { kind: 'single', slug: 'faca', variantId: 4, quantity: 1 },
        { kind: 'kit', slug: 'kit-churrasco', quantity: 1 },
      ],
    })

    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))
    const lines = JSON.parse(screen.getByTestId('lines').textContent)
    expect(lines.map(line => line.image)).toEqual([
      variantImage.url,
      productImage.url,
      kitImage.url,
    ])
  })

  it('marks definitive single problems unavailable with slug fallback metadata', async () => {
    const details = {
      sumiu: { kind: 'not_found' },
      'sem-variante': { kind: 'ok', listing: SINGLE },
      'tipo-trocado': { kind: 'ok', listing: KIT },
      esgotado: {
        kind: 'ok',
        listing: {
          ...SINGLE,
          variants: [{ ...SINGLE.variants[0], available: false, sold_out: true }],
        },
      },
      'sem-preco': {
        kind: 'ok',
        listing: {
          ...SINGLE,
          variants: [{ ...SINGLE.variants[0], effective_price: null }],
        },
      },
      limite: { kind: 'ok', listing: SINGLE },
      pausado: { kind: 'ok', listing: { ...SINGLE, notice: 'paused' } },
      encerrado: { kind: 'ok', listing: { ...SINGLE, notice: 'ended' } },
      indisponivel: { kind: 'ok', listing: { ...SINGLE, notice: 'unavailable' } },
    }
    fetchPublicListing.mockImplementation(async slug => details[slug])
    renderListingCart({
      listingItems: [
        { kind: 'single', slug: 'sumiu', variantId: 1, quantity: 1 },
        { kind: 'single', slug: 'sem-variante', variantId: 99, quantity: 1 },
        { kind: 'single', slug: 'tipo-trocado', variantId: 3, quantity: 1 },
        { kind: 'single', slug: 'esgotado', variantId: 3, quantity: 1 },
        { kind: 'single', slug: 'sem-preco', variantId: 3, quantity: 1 },
        { kind: 'single', slug: 'limite', variantId: 3, quantity: 3 },
        { kind: 'single', slug: 'pausado', variantId: 3, quantity: 1 },
        { kind: 'single', slug: 'encerrado', variantId: 3, quantity: 1 },
        { kind: 'single', slug: 'indisponivel', variantId: 3, quantity: 1 },
      ],
    })

    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))

    const lines = linesBySlug()
    expect(lines.sumiu).toMatchObject({
      status: 'unavailable', reason: 'not_found',
      name: 'sumiu', detail: '', unitPrice: null, unitTotalCents: null,
    })
    expect(lines['sem-variante']).toMatchObject({
      status: 'unavailable', reason: 'variant_missing', detail: '',
    })
    expect(lines['tipo-trocado']).toMatchObject({
      status: 'unavailable', reason: 'variant_missing',
      name: 'tipo-trocado', detail: '', unitPrice: null, unitTotalCents: null,
    })
    expect(lines.esgotado).toMatchObject({
      status: 'unavailable', reason: 'sold_out', unitPrice: '299.90',
    })
    expect(lines['sem-preco']).toMatchObject({
      status: 'unavailable', reason: 'price_unavailable',
      unitPrice: null, unitTotalCents: null,
    })
    expect(lines.limite).toMatchObject({
      status: 'unavailable', reason: 'limit_exceeded', purchaseLimit: 2,
      unitPrice: '299.90', unitTotalCents: 89970,
    })
    expect(lines.pausado).toMatchObject({
      status: 'unavailable', reason: 'notice', notice: 'paused', name: 'Faca X',
    })
    expect(lines.encerrado).toMatchObject({
      status: 'unavailable', reason: 'notice', notice: 'ended',
    })
    expect(lines.indisponivel).toMatchObject({
      status: 'unavailable', reason: 'notice', notice: 'unavailable',
    })
    expect(screen.getByTestId('totals')).toHaveTextContent('11|0')
  })

  it('marks unavailable kits without inventing prices', async () => {
    const details = {
      'kit-esgotado': { kind: 'ok', listing: { ...KIT, slug: 'kit-esgotado', sold_out: true } },
      'kit-sem-preco': {
        kind: 'ok',
        listing: { ...KIT, slug: 'kit-sem-preco', price_from: null },
      },
      'kit-pausado': {
        kind: 'ok',
        listing: { ...KIT, slug: 'kit-pausado', notice: 'paused' },
      },
      'kit-sumiu': { kind: 'not_found' },
      'kit-tipo': { kind: 'ok', listing: SINGLE },
    }
    fetchPublicListing.mockImplementation(async slug => details[slug])
    renderListingCart({
      listingItems: [
        { kind: 'kit', slug: 'kit-esgotado', quantity: 1 },
        { kind: 'kit', slug: 'kit-sem-preco', quantity: 1 },
        { kind: 'kit', slug: 'kit-pausado', quantity: 1 },
        { kind: 'kit', slug: 'kit-sumiu', quantity: 1 },
        { kind: 'kit', slug: 'kit-tipo', quantity: 1 },
      ],
    })

    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))

    const lines = linesBySlug()
    expect(lines['kit-esgotado']).toMatchObject({
      status: 'unavailable', reason: 'sold_out', name: 'Kit Churrasco',
      detail: '2 itens', unitPrice: '199.90', unitTotalCents: 19990,
    })
    expect(lines['kit-sem-preco']).toMatchObject({
      status: 'unavailable', reason: 'price_unavailable',
      unitPrice: null, unitTotalCents: null,
    })
    expect(lines['kit-pausado']).toMatchObject({
      status: 'unavailable', reason: 'notice', notice: 'paused',
    })
    expect(lines['kit-sumiu']).toMatchObject({
      status: 'unavailable', reason: 'not_found',
      name: 'kit-sumiu', detail: '', unitPrice: null, unitTotalCents: null,
    })
    expect(lines['kit-tipo']).toMatchObject({
      status: 'unavailable', reason: 'variant_missing',
      name: 'kit-tipo', detail: '', unitPrice: null, unitTotalCents: null,
    })
    expect(screen.getByTestId('totals')).toHaveTextContent('5|0')
  })

  it('retries only transient slug errors and caches success and not_found', async () => {
    const user = userEvent.setup()
    const calls = { ok: 0, bad: 0, gone: 0 }
    fetchPublicListing.mockImplementation(async slug => {
      calls[slug] += 1
      if (slug === 'gone') return { kind: 'not_found' }
      if (slug === 'bad' && calls.bad === 1) return { kind: 'unavailable', status: 503 }
      return { kind: 'ok', listing: { ...SINGLE, slug } }
    })
    renderListingCart({
      listingItems: [
        { kind: 'single', slug: 'ok', variantId: 3, quantity: 1 },
        { kind: 'single', slug: 'bad', variantId: 3, quantity: 2 },
        { kind: 'single', slug: 'gone', variantId: 3, quantity: 1 },
      ],
    })

    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('error'))

    expect(calls).toEqual({ ok: 1, bad: 1, gone: 1 })
    expect(JSON.parse(screen.getByTestId('lines').textContent)).toHaveLength(2)
    expect(linesBySlug().gone).toMatchObject({ status: 'unavailable', reason: 'not_found' })
    expect(JSON.parse(screen.getByTestId('items').textContent)).toHaveLength(3)
    expect(screen.getByTestId('totals')).toHaveTextContent('4|29990')

    await user.click(screen.getByRole('button', { name: 'retry' }))
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('ready'))

    expect(calls).toEqual({ ok: 1, bad: 2, gone: 1 })
    expect(linesBySlug().bad).toMatchObject({
      status: 'ok', name: 'Faca X', unitPrice: '299.90', unitTotalCents: 59980,
    })
    expect(screen.getByTestId('totals')).toHaveTextContent('4|89970')
  })

  it('aborts stale detail reads when the last line is removed', async () => {
    const user = userEvent.setup()
    let resolveFetch
    let signal
    const pending = new Promise(resolve => { resolveFetch = resolve })
    fetchPublicListing.mockImplementation((slug, options) => {
      signal = options?.signal
      return pending
    })
    renderListingCart({
      listingItems: [{ kind: 'single', slug: 'faca', variantId: 3, quantity: 1 }],
    })
    await waitFor(() => expect(fetchPublicListing).toHaveBeenCalledTimes(1))

    await user.click(screen.getByRole('button', { name: 'remove-single' }))

    expect(signal.aborted).toBe(true)
    await act(async () => {
      resolveFetch({ kind: 'ok', listing: SINGLE })
      await pending
    })
    expect(screen.getByTestId('status')).toHaveTextContent('idle')
    expect(screen.getByTestId('lines')).toHaveTextContent('[]')
  })
})
