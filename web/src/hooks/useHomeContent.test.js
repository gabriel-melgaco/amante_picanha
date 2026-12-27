import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api/homeContent.js', () => ({
  fetchHomeContent: vi.fn(),
}))

import { fetchHomeContent } from '../api/homeContent.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import { useHomeContent } from './useHomeContent.js'

beforeEach(() => {
  vi.clearAllMocks()
})

describe('useHomeContent', () => {
  it('does not fetch and keeps defaults when refreshKey is null', () => {
    const { result } = renderHook(() => useHomeContent(null))

    expect(fetchHomeContent).not.toHaveBeenCalled()
    expect(result.current).toEqual({
      content: DEFAULT_HOME_CONTENT,
      status: 'idle',
    })
  })

  it('loads custom content when refreshKey is home', async () => {
    const content = { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo novo' }
    fetchHomeContent.mockResolvedValueOnce({ kind: 'ok', status: 200, content })

    const { result } = renderHook(() => useHomeContent('home'))

    await waitFor(() => expect(result.current.status).toBe('success'))
    expect(result.current.content).toEqual(content)
    expect(fetchHomeContent).toHaveBeenCalledTimes(1)
  })

  it('keeps the last loaded content when a refetch fails', async () => {
    const content = { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo novo' }
    fetchHomeContent
      .mockResolvedValueOnce({ kind: 'ok', status: 200, content })
      .mockResolvedValueOnce({ kind: 'network', status: 0 })

    const { result, rerender } = renderHook(
      ({ key }) => useHomeContent(key),
      { initialProps: { key: 'home' } },
    )
    await waitFor(() => expect(result.current.status).toBe('success'))

    rerender({ key: null })
    rerender({ key: 'home' })

    await waitFor(() => expect(result.current.status).toBe('error'))
    expect(result.current.content).toEqual(content)
    expect(fetchHomeContent).toHaveBeenCalledTimes(2)
  })

  it('aborts the running fetch on unmount', async () => {
    let captured
    fetchHomeContent.mockImplementation(({ signal }) => {
      captured = signal
      return new Promise(() => {})
    })

    const { unmount } = renderHook(() => useHomeContent('home'))
    await waitFor(() => expect(fetchHomeContent).toHaveBeenCalledTimes(1))
    expect(captured.aborted).toBe(false)

    act(() => unmount())

    expect(captured.aborted).toBe(true)
  })
})
