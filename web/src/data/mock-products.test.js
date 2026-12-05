import { describe, expect, it } from 'vitest'
import { mockProductsPage } from './mock-products.js'

const LEGACY = [
  't%C3%A1bua-boi',
  't%C3%A1bua-de-corte-picanheira',
  't%C3%A1bua-de-corte-praia-azedinha',
  't-abua-picanheira-roxa',
  'avental-couro-ecol%C3%B3gico-preto-baixo-relevo',
  'bon%C3%A9-amante-da-picanha-preto',
]

describe('mockProductsPage', () => {
  const page = mockProductsPage()

  it('returns 13 unique products', () => {
    expect(page.count).toBe(13)
    expect(page.results).toHaveLength(13)
    expect(new Set(page.results.map(p => p.slug)).size).toBe(13)
  })

  it('keeps the legacy cart keys byte-for-byte', () => {
    for (const slug of LEGACY) expect(page.results.map(p => p.slug)).toContain(slug)
  })

  it('has the contract fields and all three categories', () => {
    for (const p of page.results) {
      expect(typeof p.id).toBe('number')
      expect(typeof p.name).toBe('string')
      expect(typeof p.detail).toBe('string')
      expect(typeof p.price).toBe('string')
      expect(p.price).toMatch(/^\d+\.\d{2}$/)
      expect(typeof p.image).toBe('string')
      expect(['facas', 'tabuas', 'diversos']).toContain(p.category)
    }
    expect(page.results.filter(p => p.category === 'facas')).toHaveLength(5)
    expect(page.results.filter(p => p.category === 'tabuas')).toHaveLength(4)
    expect(page.results.filter(p => p.category === 'diversos')).toHaveLength(4)
  })
})
