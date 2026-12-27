import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import ManagementClients from './ManagementClients.jsx'

const { fetchManagedClients, refresh } = vi.hoisted(() => ({
  fetchManagedClients: vi.fn(),
  refresh: vi.fn(),
}))
vi.mock('../api/managementClients.js', () => ({ fetchManagedClients }))
vi.mock('../auth/useAuth.js', () => ({ useAuth: () => ({ refresh }) }))

beforeEach(() => fetchManagedClients.mockReset())

it('shows client information and loads the next page', async () => {
  fetchManagedClients.mockImplementation(async ({ page = 1 } = {}) => ({
    kind: 'ok', page, count: 2, pages: 2,
    results: [{
      id: page,
      email: page === 1 ? 'ana@example.com' : 'bruno@example.com',
      is_active: true,
      date_joined: '2026-12-01T12:00:00Z',
      profile: page === 1 ? {
        person_type: 'PF', name: 'Ana Silva', trade_name: '',
        responsible_name: '', document_masked: '***.***.***-25', phone: '11912345678',
      } : null,
    }],
  }))

  render(<ManagementClients />)
  expect(await screen.findByText('Ana Silva')).toBeInTheDocument()
  expect(screen.getByText('Documento: ***.***.***-25')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Próxima' }))
  expect(await screen.findByRole('heading', { name: 'bruno@example.com' })).toBeInTheDocument()
  expect(screen.getByText('Dados não confirmados')).toBeInTheDocument()
  expect(fetchManagedClients).toHaveBeenCalledWith(expect.objectContaining({ page: 2 }))
})
