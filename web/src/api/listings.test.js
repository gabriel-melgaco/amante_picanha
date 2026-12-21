import { describe, expect, it } from 'vitest'
import { validPublicDetail, validPublicSummary } from './listings.js'

const kitItems = [
  {
    product: { id: 1, name: 'Faca' },
    variant: { id: 10, label: '9 polegadas', attributes: { aco: 'carbono' } },
    quantity: 2,
  },
  {
    product: { id: 2, name: 'Tábua' },
    variant: { id: 11, label: 'Grande', attributes: {} },
    quantity: 1,
  },
]

const kitSummary = {
  id: 10,
  kind: 'kit',
  slug: 'kit-churrasco',
  featured: false,
  sort_order: 0,
  starts_at: null,
  ends_at: null,
  title: 'Kit Churrasco',
  description: 'Faca e tábua',
  category: { id: 2, name: 'Kits', slug: 'kits', path: 'Kits' },
  image: { url: '/api/listings/kit-churrasco/image/?v=7', width: 10, height: 10 },
  product: null,
  price_from: '199.90',
  base_price_from: null,
  discount_percent: null,
  sold_out: false,
  available: true,
  unavailable_reason: null,
  items: kitItems,
}

const kitMinimalUnavailable = {
  ...kitSummary,
  description: '',
  image: null,
  price_from: null,
  sold_out: true,
  available: false,
  unavailable_reason: 'notice',
  items: [],
  notice: 'ended',
}

const minimalUnavailable = {
  id: 11,
  slug: 'faca-historica',
  featured: false,
  sort_order: 0,
  starts_at: '2026-12-15T12:00:00+00:00',
  ends_at: null,
  product: {
    id: 1,
    name: 'Faca Heineken',
    description: '',
    category: { id: 1, name: 'Facas', slug: 'facas', path: 'Facas' },
    image: null,
  },
  variant_count: 0,
  sold_out: true,
  available: false,
  unavailable_reason: 'notice',
  price_from: null,
  base_price_from: null,
  discount_percent: null,
  notice: 'unavailable',
  variants: [],
  options: [],
}

describe('public listing contract', () => {
  it('accepts an unavailable minimal historical response', () => {
    expect(validPublicDetail(minimalUnavailable)).toBe(true)
  })

  it('accepts kit summary and detail including kit savings over the normal sum', () => {
    expect(validPublicSummary(kitSummary)).toBe(true)
    expect(validPublicDetail({ ...kitSummary, notice: null })).toBe(true)
    expect(validPublicDetail({ ...kitSummary, notice: 'paused' })).toBe(true)
    expect(validPublicDetail({
      ...kitSummary,
      notice: 'paused',
      sold_out: true,
    })).toBe(true)
    expect(validPublicDetail(kitMinimalUnavailable)).toBe(true)
    expect(validPublicSummary({
      ...kitSummary,
      base_price_from: '280.00',
      discount_percent: '28.61',
    })).toBe(true)
    expect(validPublicSummary({
      ...kitSummary,
      base_price_from: [],
    })).toBe(false)
    expect(validPublicSummary({
      ...kitSummary,
      discount_percent: {},
    })).toBe(false)
    expect(validPublicSummary({
      ...kitSummary,
      items: [{ product: { id: 1, name: 'Faca' } }],
    })).toBe(false)
    expect(validPublicDetail({
      ...kitMinimalUnavailable,
      discount_percent: '28.61',
    })).toBe(false)
    expect(validPublicDetail({
      ...kitMinimalUnavailable,
      price_from: '10.00',
    })).toBe(false)
    expect(validPublicDetail({
      ...kitMinimalUnavailable,
      items: kitItems,
    })).toBe(false)
    expect(validPublicDetail({
      ...kitMinimalUnavailable,
      image: kitSummary.image,
    })).toBe(false)
  })

  it('rejects an unknown notice', () => {
    expect(validPublicDetail({
      ...minimalUnavailable,
      notice: 'unknown',
    })).toBe(false)
  })

  it('rejects private data or prices inside a minimal historical response', () => {
    expect(validPublicDetail({
      ...minimalUnavailable,
      price_from: '10.00',
    })).toBe(false)
    expect(validPublicDetail({
      ...minimalUnavailable,
      variants: [{
        id: 1,
        label: 'x',
        attributes: {},
        image: null,
        base_price: '10.00',
        offer_price: null,
        effective_price: '10.00',
        discount_percent: null,
        available: false,
        sold_out: true,
        purchase_limit: null,
      }],
    })).toBe(false)
    expect(validPublicDetail({
      ...minimalUnavailable,
      product: { ...minimalUnavailable.product, description: 'vazou' },
    })).toBe(false)
  })
})

describe('public shipping availability contract', () => {
  it('accepts the finite unavailable reasons and rejects unknown values', () => {
    expect(validPublicSummary({
      ...kitSummary,
      available: false,
      unavailable_reason: 'shipping_profile_missing',
    })).toBe(true)
    expect(validPublicSummary({
      ...kitSummary,
      available: false,
      unavailable_reason: 'out_of_stock',
    })).toBe(true)
    expect(validPublicSummary({
      ...kitSummary,
      available: true,
      unavailable_reason: null,
    })).toBe(true)
    expect(validPublicSummary({
      ...kitSummary,
      available: false,
      unavailable_reason: 'secret_reason',
    })).toBe(false)
    expect(validPublicSummary({
      ...kitSummary,
      available: 'false',
      unavailable_reason: null,
    })).toBe(false)
    expect(validPublicSummary({
      ...kitSummary,
      available: false,
      unavailable_reason: undefined,
    })).toBe(false)
  })
})

describe('public gallery contract', () => {
  it('accepts images and rejects a malformed images list', () => {
    const galleryImage = { url: '/api/listings/kit-churrasco/image/?v=8', width: 10, height: 10 }
    expect(validPublicSummary({
      ...kitSummary,
      images: [kitSummary.image, galleryImage],
    })).toBe(true)
    expect(validPublicSummary({
      ...kitSummary,
      images: 'bad',
    })).toBe(false)
    expect(validPublicSummary({
      ...kitSummary,
      images: [{ url: '/x' }],
    })).toBe(false)
  })
})


describe('public cart option contract', () => {
  const base = {
    ...minimalUnavailable,
    id: 12,
    slug: 'faca-opcoes',
    notice: null,
    variants: [{
      id: 3,
      label: '9 polegadas',
      attributes: {},
      image: null,
      base_price: '199.90',
      offer_price: null,
      effective_price: '199.90',
      discount_percent: null,
      available: true,
      sold_out: false,
      purchase_limit: null,
      unavailable_reason: null,
    }],
    options: [{
      id: 7,
      name: 'Tamanho',
      kind: 'single_choice',
      required: true,
      max_length: null,
      choices: [{ id: 11, label: 'Grande' }, { id: 12, label: 'Média' }],
    }],
    notice: null,
    product: {
      id: 1,
      name: 'Faca Heineken',
      description: 'Cabo',
      category: { id: 1, name: 'Facas', slug: 'facas', path: 'Facas' },
      image: null,
    },
    variant_count: 1,
    sold_out: false,
    available: true,
    unavailable_reason: null,
    price_from: '199.90',
    base_price_from: null,
    discount_percent: null,
  }

  it('requires stable option and choice ids', () => {
    expect(validPublicDetail(base)).toBe(true)
    expect(validPublicDetail({
      ...base,
      options: [{ ...base.options[0], id: undefined }],
    })).toBe(false)
    expect(validPublicDetail({
      ...base,
      options: [{
        ...base.options[0],
        choices: [{ label: 'Grande' }],
      }],
    })).toBe(false)
    expect(validPublicSummary({ ...base, id: null })).toBe(false)
  })
})
