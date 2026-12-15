import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProducts } from './useProducts.js'

vi.mock('../api/products.js', () => ({ listProducts: vi.fn() }))

import { listProducts } from '../api/products.js'

function Probe() {
  const { products, status, retry } = useProducts()
  return (
    <>
      <p>{status}</p>
      <p>{products.map(item => item.slug).join(',')}</p>
      <button type="button" onClick={retry}>Retry</button>
    </>
  )
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('useProducts', () => {
  it('loads the listing catalog', async () => {
    listProducts.mockResolvedValue([{ slug: 'a' }, { slug: 'b' }])
    render(<Probe />)

    expect(await screen.findByText('a,b')).toBeInTheDocument()
    expect(screen.getByText('success')).toBeInTheDocument()
  })

  it('reports an error and retries', async () => {
    const user = userEvent.setup()
    listProducts
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce([{ slug: 'c' }])
    render(<Probe />)

    expect(await screen.findByText('error')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('c')).toBeInTheDocument()
    expect(screen.getByText('success')).toBeInTheDocument()
  })
})
