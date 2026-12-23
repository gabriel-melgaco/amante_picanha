import { expect, it } from 'vitest'
import { carouselPosition, wrapIndex } from './carousel.js'

it('wraps the carousel index in both directions', () => {
  expect(wrapIndex(-1, 5)).toBe(4)
  expect(wrapIndex(5, 5)).toBe(0)
  expect(wrapIndex(7, 5)).toBe(2)
})

it('maps relative offsets to five visible carousel positions', () => {
  expect(carouselPosition(0, 0, 5)).toBe('center')
  expect(carouselPosition(1, 0, 5)).toBe('right')
  expect(carouselPosition(4, 0, 5)).toBe('left')
  expect(carouselPosition(2, 0, 5)).toBe('right-far')
  expect(carouselPosition(3, 0, 5)).toBe('left-far')
  expect(carouselPosition(0, 4, 5)).toBe('right')
  expect(carouselPosition(3, 4, 5)).toBe('left')
  expect(carouselPosition(3, 0, 6)).toBe('back')
  expect(carouselPosition(2, 0, 4)).toBe('right-far')
})
