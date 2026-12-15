import { describe, expect, it } from 'vitest'
import { validPublicDetail } from './listings.js'

const minimalUnavailable = {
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
