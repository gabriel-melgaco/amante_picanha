import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import ClientPageLayout from './ClientPageLayout.jsx'

function renderLayout(props = {}) {
  return render(
    <MemoryRouter>
      <ClientPageLayout title="Dados para compra" view="ready" {...props}>
        <p>Conteúdo</p>
      </ClientPageLayout>
    </MemoryRouter>,
  )
}

describe('ClientPageLayout', () => {
  it('keeps the page layout by default', () => {
    renderLayout()

    expect(screen.getByRole('main')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Dados para compra', level: 1 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voltar a Minha conta' }))
      .toHaveAttribute('href', '/account')
  })

  it('renders a compact section without page chrome when embedded', () => {
    renderLayout({ embedded: true })

    expect(screen.queryByRole('main')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Dados para compra', level: 2 })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Voltar a Minha conta' })).not.toBeInTheDocument()
    expect(screen.getByText('Conteúdo')).toBeInTheDocument()
  })

  it('keeps access states inside the embedded section', () => {
    renderLayout({ embedded: true, view: 'anonymous' })

    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(screen.queryByRole('main')).not.toBeInTheDocument()
  })

  it('marks the internal auth intent without changing the login destination', async () => {
    const user = userEvent.setup()
    const onAuthIntent = vi.fn()
    renderLayout({
      view: 'anonymous',
      authState: { precheckout: true },
      onAuthIntent,
    })

    const login = screen.getByRole('link', { name: 'Entrar' })
    expect(login).toHaveAttribute('href', '/account/login')
    await user.click(login)

    expect(onAuthIntent).toHaveBeenCalledTimes(1)
  })
})
