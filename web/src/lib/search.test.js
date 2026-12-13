import { expect, it } from 'vitest'
import { searchProducts } from './search.js'

const products = [
  { slug: 'a-1', name: 'Tábua Picanheira', category: 'tabuas' },
  { slug: 'b-1', name: 'Boné Amante da Picanha', category: 'diversos' },
  { slug: 'c-1', name: 'Peça oculta', category: 'inativa' },
  { slug: 'd-1', name: 'Faca de caça', category: 'caca' },
]

const categories = [
  { id: 1, slug: 'facas', name: 'Facas', path: 'Facas', parent_id: null },
  { id: 2, slug: 'tabuas', name: 'Tábuas', path: 'Tábuas', parent_id: null },
  { id: 3, slug: 'diversos', name: 'Diversos', path: 'Diversos', parent_id: null },
  { id: 4, slug: 'caca', name: 'Caça', path: 'Facas / Caça', parent_id: 1 },
]

it('finds a product ignoring case and accents, both directions', () => {
  expect(searchProducts(products, categories, 'tAbUa')).toEqual({
    slug: 'tabuas',
    productSlug: 'a-1',
  })
  expect(searchProducts(products, categories, 'bone')).toEqual({
    slug: 'diversos',
    productSlug: 'b-1',
  })
})

it('matches a category title or its path, without productSlug', () => {
  expect(searchProducts(products, categories, 'DIVERSOS')).toEqual({
    slug: 'diversos',
  })
  expect(searchProducts(products, categories, 'facas / caca')).toEqual({
    slug: 'caca',
  })
})

it('prefers the first product match over a category match', () => {
  expect(searchProducts(products, categories, 'picanheira')).toEqual({
    slug: 'tabuas',
    productSlug: 'a-1',
  })
})

it('does not find products or categories outside the public projection', () => {
  expect(searchProducts(products, categories, 'oculta')).toBeNull()
  expect(searchProducts(products, categories, 'inativa')).toBeNull()
})

it('returns null when nothing matches', () => {
  expect(searchProducts(products, categories, 'pizza')).toBeNull()
})

it('treats empty or whitespace-only query as null', () => {
  expect(searchProducts(products, categories, '   ')).toBeNull()
  expect(searchProducts(products, categories, '')).toBeNull()
})
