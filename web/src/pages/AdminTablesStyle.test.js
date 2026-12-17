import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const styles = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf8')

describe('white admin tables', () => {
  it('gives every admin table a warm white surface with dark ink', () => {
    expect(styles).toMatch(
      /\.category-table,\.product-table,\.variant-table,\.stock-history-wrap\{[^}]*--fg:#16242f;--mut:#586875;--line:rgba\(21,34,46,\.14\);--accent:#0e5f8e;color-scheme:light/,
    )
    expect(styles).toMatch(
      /\.category-table,\.product-table,\.variant-table,\.stock-history-wrap\{[^}]*background:linear-gradient\(180deg,#fffdf8 0%,#f6f1e8 100%\)/,
    )
    expect(styles).toMatch(
      /\.category-table,\.product-table,\.variant-table,\.stock-history-wrap\{[^}]*border-color:rgba\(21,34,46,\.14\)/,
    )
  })

  it('uses warm light headers and soft row separators', () => {
    expect(styles).toMatch(
      /\.category-table-header,\.product-table-header,\.variant-table-header\{[^}]*background:linear-gradient\(180deg,#f8f2e8 0%,#efe5d7 100%\)[^}]*color:#4f5f6d[^}]*border-bottom:1px solid rgba\(21,34,46,\.12\)/,
    )
    expect(styles).toMatch(
      /\.category-row,\.product-row,\.variant-row\{[^}]*border-bottom:1px solid rgba\(21,34,46,\.1\)/,
    )
    expect(styles).toMatch(
      /\.category-row:hover,\.product-row:hover,\.variant-row:hover\{[^}]*background:rgba\(21,34,46,\.035\)/,
    )
  })

  it('keeps badges, buttons and stock history readable on white', () => {
    expect(styles).toMatch(
      /\.category-table \.category-badge--inactive,\.product-table \.category-badge--inactive,\.variant-table \.category-badge--inactive,\.category-table \.category-badge--blocked\{[^}]*color:#8c2f2f/,
    )
    expect(styles).toMatch(
      /\.listing-table \.listing-badge--published\{[^}]*color:#1f6d3a/,
    )
    expect(styles).toMatch(
      /\.category-table \.account-secondary,\.product-table \.account-secondary,\.variant-table \.account-secondary\{[^}]*background:#fff[^}]*color:#16242f/,
    )
    expect(styles).toMatch(
      /\.stock-history th,\.stock-history td\{[^}]*border-bottom:1px solid rgba\(21,34,46,\.11\)/,
    )
  })
})
