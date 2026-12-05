import { expect, it } from 'vitest'
import { groupProducts } from './categories.js'

it('uses the fixed category order and puts unknown slugs last', () => {
  const products = [
    { slug: 'c', category: 'diversos' },
    { slug: 'b', category: 'facas' },
    { slug: 'd', category: 'outra' },
    { slug: 'a', category: 'facas' },
  ]
  const groups = groupProducts(products)
  expect(groups.map(g => g.slug)).toEqual(['facas', 'diversos', 'outra'])
  expect(groups[0].title).toBe('Facas')
  expect(groups[0].products.map(p => p.slug)).toEqual(['b', 'a'])
  expect(groups[2].title).toBe('outra')
})
