/**
 * @param {number} index
 * @param {number} total
 * @returns {number}
 */
export function wrapIndex(index, total) {
  return ((index % total) + total) % total
}

/**
 * @param {number} index
 * @param {number} current
 * @param {number} total
 * @returns {'center'|'right'|'left'|'right-far'|'left-far'|'back'}
 */
export function carouselPosition(index, current, total) {
  const offset = wrapIndex(index - current, total)
  if (offset === 0) return 'center'
  if (offset === 1) return 'right'
  if (offset === total - 1) return 'left'
  if (offset === 2) return 'right-far'
  if (offset === total - 2) return 'left-far'
  return 'back'
}
