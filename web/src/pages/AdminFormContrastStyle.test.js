import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const styles = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf8')

describe('admin form contrast on white controls', () => {
  it('uses dark ink on white order filter fields', () => {
    expect(styles).toMatch(
      /\.order-admin-filters input,\.order-admin-filters select\{[^}]*background:#fff[^}]*color:#16242f[^}]*color-scheme:light/,
    )
  })

  it('uses dark ink on white payment settings fields', () => {
    expect(styles).toMatch(
      /\.payment-field input,\.payment-rate-row input\{[^}]*background:#fff[^}]*color:#16242f[^}]*color-scheme:light/,
    )
  })
})
