import { expect, it } from 'vitest'
import { groupProducts } from './categories.js'

const categories = [
  { id: 1, slug: 'facas', name: 'Facas', path: 'Facas', parent_id: null },
  { id: 2, slug: 'tabuas', name: 'Tábuas', path: 'Tábuas', parent_id: null },
  { id: 3, slug: 'diversos', name: 'Diversos', path: 'Diversos', parent_id: null },
  { id: 4, slug: 'caca', name: 'Caça', path: 'Facas / Caça', parent_id: 1 },
]

it('uses the API order and drops unknown or inactive product slugs', () => {
  const products = [
    { slug: 'c', category: 'diversos' },
    { slug: 'b', category: 'facas' },
    { slug: 'd', category: 'outra' },
    { slug: 'a', category: 'facas' },
    { slug: 'e', category: 'caca' },
  ]
  const groups = groupProducts(products, categories)

  expect(groups.map(g => g.slug)).toEqual(['facas', 'tabuas', 'diversos', 'caca'])
  expect(groups[0].title).toBe('Facas')
  expect(groups[0].products.map(p => p.slug)).toEqual(['b', 'a'])
  expect(groups[1].products).toEqual([])
  expect(groups[2].title).toBe('Diversos')
  expect(groups[3].title).toBe('Facas / Caça')
  expect(groups.flatMap(g => g.products.map(p => p.slug))).not.toContain('d')
})

it('does not invent a category for an unknown slug', () => {
  const groups = groupProducts(
    [{ slug: 'x', category: 'desconhecida' }],
    categories,
  )

  expect(groups.map(g => g.slug)).toEqual(['facas', 'tabuas', 'diversos'])
  expect(groups.flatMap(g => g.products)).toEqual([])
})
