import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BackToTop from './BackToTop.jsx'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('BackToTop', () => {
  it('stays hidden while the page is at the top', () => {
    render(<BackToTop />)

    expect(screen.queryByRole('button', { name: 'Voltar ao topo' })).not.toBeInTheDocument()
  })

  it('appears after scrolling down and returns to the top', async () => {
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    vi.stubGlobal('scrollY', 500)
    render(<BackToTop />)

    const button = screen.getByRole('button', { name: 'Voltar ao topo' })
    await userEvent.setup().click(button)

    expect(scrollTo).toHaveBeenCalledWith({ top: 0 })
  })
})
