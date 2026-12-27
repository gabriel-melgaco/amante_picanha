import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AudienceTracker from './AudienceTracker.jsx'

vi.mock('../api/audience.js', () => ({
  fetchAudienceConfig: vi.fn(),
  trackAudienceVisit: vi.fn(),
}))

import { fetchAudienceConfig, trackAudienceVisit } from '../api/audience.js'

function Navigation() {
  const navigate = useNavigate()
  return (
    <nav>
      <button type="button" onClick={() => navigate('/')}>home</button>
      <button type="button" onClick={() => navigate('/produto/faca')}>produto</button>
      <button type="button" onClick={() => navigate('/account')}>conta</button>
      <button type="button" onClick={() => navigate('/management')}>admin</button>
    </nav>
  )
}

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AudienceTracker />
      <Navigation />
      <Routes>
        <Route path="*" element={<p>página</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  fetchAudienceConfig.mockResolvedValue({ kind: 'ok', enabled: true })
})

describe('AudienceTracker', () => {
  it('sends one beacon per public route change and never from private pages', async () => {
    const user = userEvent.setup()
    renderAt('/')
    await waitFor(() => expect(trackAudienceVisit).toHaveBeenCalledTimes(1))

    await user.click(screen.getByRole('button', { name: 'produto' }))
    await waitFor(() => expect(trackAudienceVisit).toHaveBeenCalledTimes(2))

    await user.click(screen.getByRole('button', { name: 'conta' }))
    await user.click(screen.getByRole('button', { name: 'admin' }))
    await user.click(screen.getByRole('button', { name: 'home' }))
    await waitFor(() => expect(trackAudienceVisit).toHaveBeenCalledTimes(3))
  })

  it('stays silent when collection is disabled', async () => {
    fetchAudienceConfig.mockResolvedValue({ kind: 'ok', enabled: false })
    renderAt('/')
    await waitFor(() => expect(fetchAudienceConfig).toHaveBeenCalledTimes(1))
    expect(trackAudienceVisit).not.toHaveBeenCalled()
  })

  it('does not even request config on admin routes', async () => {
    renderAt('/management')
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(fetchAudienceConfig).not.toHaveBeenCalled()
    expect(trackAudienceVisit).not.toHaveBeenCalled()
  })

  it('requests config later when navigating from admin to a public page', async () => {
    const user = userEvent.setup()
    renderAt('/management')
    expect(fetchAudienceConfig).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'home' }))
    await waitFor(() => expect(fetchAudienceConfig).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(trackAudienceVisit).toHaveBeenCalledTimes(1))
  })
})
