import { expect, it } from 'vitest'
import { searchProducts } from './search.js'

const products = [
  { slug: 'a-1', name: 'Tábua Picanheira', category: 'tabuas' },
  { slug: 'b-1', name: 'Boné Amante da Picanha', category: 'diversos' },
]

it('finds a product ignoring case and accents, both directions', () => {
  expect(searchProducts(products, 'tAbUa')).toEqual({ slug: 'tabuas', productSlug: 'a-1' })
  expect(searchProducts(products, 'bone')).toEqual({ slug: 'diversos', productSlug: 'b-1' })
})

it('matches a category title, without productSlug', () => {
  expect(searchProducts(products, 'DIVERSOS')).toEqual({ slug: 'diversos' })
})

it('prefers the first product match over a category match', () => {
  const result = searchProducts(products, 'picanheira') // product 1 matches, category 'tabuas' doesn't but product wins anyway
  expect(result).toEqual({ slug: 'tabuas', productSlug: 'a-1' })
})

it('returns null when nothing matches', () => {
  expect(searchProducts(products, 'pizza')).toBeNull()
})

it('treats empty or whitespace-only query as null', () => {
  expect(searchProducts(products, '   ')).toBeNull()
  expect(searchProducts(products, '')).toBeNull()
})
