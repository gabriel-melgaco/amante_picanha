import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api/homeContent.js', () => ({
  fetchHomeContent: vi.fn(),
  fetchManagedHomeContent: vi.fn(),
  updateManagedHomeContent: vi.fn(),
}))

import {
  fetchHomeContent,
  fetchManagedHomeContent,
  updateManagedHomeContent,
} from '../api/homeContent.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import { useHomeContent } from './useHomeContent.js'

function managed(overrides = {}) {
  return {
    ...DEFAULT_HOME_CONTENT,
    version: 0,
    updated_at: null,
    ...overrides,
  }
}

function ok(content) {
  return { kind: 'ok', status: 200, content }
}

function deferred() {
  let resolve
  const promise = new Promise(resolveFn => { resolve = resolveFn })
  return { promise, resolve }
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('useHomeContent', () => {
  it('does not fetch and keeps defaults when refreshKey is null', () => {
    const { result } = renderHook(() => useHomeContent(null))

    expect(fetchHomeContent).not.toHaveBeenCalled()
    expect(fetchManagedHomeContent).not.toHaveBeenCalled()
    expect(result.current).toEqual({
      content: DEFAULT_HOME_CONTENT,
      status: 'idle',
      version: null,
      saving: false,
      errorKind: null,
      saveFields: expect.any(Function),
      reload: expect.any(Function),
    })
  })

  it('loads custom public content when refreshKey is home', async () => {
    const content = { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo novo' }
    fetchHomeContent.mockResolvedValueOnce(ok(content))

    const { result } = renderHook(() => useHomeContent('home'))

    await waitFor(() => expect(result.current.status).toBe('success'))
    expect(result.current.content).toEqual(content)
    expect(result.current.version).toBeNull()
    expect(fetchHomeContent).toHaveBeenCalledTimes(1)
  })

  it('loads managed content and version for administrators', async () => {
    fetchManagedHomeContent.mockResolvedValueOnce(ok(managed({
      hero_eyebrow: 'Topo admin',
      version: 3,
      updated_at: '2026-12-29T12:00:00+00:00',
    })))

    const { result } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )

    await waitFor(() => expect(result.current.status).toBe('success'))
    expect(fetchManagedHomeContent).toHaveBeenCalledTimes(1)
    expect(fetchHomeContent).not.toHaveBeenCalled()
    expect(result.current.version).toBe(3)
    expect(result.current.content.hero_eyebrow).toBe('Topo admin')
    expect(result.current.content).not.toHaveProperty('version')
    expect(result.current.content).not.toHaveProperty('updated_at')
  })

  it('refetches the matching endpoint when canEdit changes', async () => {
    fetchHomeContent
      .mockResolvedValueOnce(ok({ ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Público' }))
      .mockResolvedValueOnce(ok({ ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Público 2' }))
    fetchManagedHomeContent.mockResolvedValueOnce(ok(managed({
      hero_eyebrow: 'Administrativo',
      version: 2,
    })))

    const { result, rerender } = renderHook(
      ({ canEdit }) => useHomeContent('home', { canEdit }),
      { initialProps: { canEdit: false } },
    )
    await waitFor(() => {
      expect(result.current.content.hero_eyebrow).toBe('Público')
    })
    expect(result.current.version).toBeNull()

    rerender({ canEdit: true })
    await waitFor(() => {
      expect(result.current.content.hero_eyebrow).toBe('Administrativo')
    })
    expect(result.current.version).toBe(2)
    expect(fetchManagedHomeContent).toHaveBeenCalledTimes(1)

    rerender({ canEdit: false })
    await waitFor(() => {
      expect(result.current.content.hero_eyebrow).toBe('Público 2')
    })
    expect(result.current.version).toBeNull()
    expect(fetchHomeContent).toHaveBeenCalledTimes(2)
  })

  it('keeps the last loaded content when a refetch fails', async () => {
    const content = { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo novo' }
    fetchHomeContent
      .mockResolvedValueOnce(ok(content))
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
    expect(result.current.errorKind).toBe('network')
    expect(fetchHomeContent).toHaveBeenCalledTimes(2)
  })

  it('keeps content and exposes errorKind when the admin load fails, then reload recovers', async () => {
    fetchManagedHomeContent
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce(ok(managed({
        hero_eyebrow: 'Recuperado',
        version: 1,
        updated_at: '2026-12-29T12:00:00+00:00',
      })))

    const { result } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )

    await waitFor(() => expect(result.current.status).toBe('error'))
    expect(result.current.content).toEqual(DEFAULT_HOME_CONTENT)
    expect(result.current.version).toBeNull()
    expect(result.current.errorKind).toBe('network')

    act(() => result.current.reload())

    await waitFor(() => expect(result.current.status).toBe('success'))
    expect(result.current.content.hero_eyebrow).toBe('Recuperado')
    expect(result.current.version).toBe(1)
    expect(result.current.errorKind).toBeNull()
    expect(fetchManagedHomeContent).toHaveBeenCalledTimes(2)
  })

  it('saves only changed fields with expected_version and updates content/version', async () => {
    fetchManagedHomeContent.mockResolvedValueOnce(ok(managed()))
    const pending = deferred()
    updateManagedHomeContent.mockReturnValue(pending.promise)

    const { result } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )
    await waitFor(() => expect(result.current.status).toBe('success'))

    let saving
    act(() => {
      saving = result.current.saveFields({ hero_eyebrow: 'Novo' })
    })

    await waitFor(() => {
      expect(updateManagedHomeContent).toHaveBeenCalledTimes(1)
    })
    expect(updateManagedHomeContent).toHaveBeenCalledWith({
      expected_version: 0,
      hero_eyebrow: 'Novo',
    })
    expect(result.current.saving).toBe(true)

    let saved
    await act(async () => {
      pending.resolve(ok(managed({
        hero_eyebrow: 'Novo',
        version: 1,
        updated_at: '2026-12-29T12:00:00+00:00',
      })))
      saved = await saving
    })

    expect(saved.kind).toBe('ok')
    expect(result.current.saving).toBe(false)
    expect(result.current.content.hero_eyebrow).toBe('Novo')
    expect(result.current.content).not.toHaveProperty('version')
    expect(result.current.content).not.toHaveProperty('updated_at')
    expect(result.current.version).toBe(1)
  })

  it('does not start a second save while one is pending', async () => {
    fetchManagedHomeContent.mockResolvedValueOnce(ok(managed()))
    const pending = deferred()
    updateManagedHomeContent.mockReturnValue(pending.promise)

    const { result } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )
    await waitFor(() => expect(result.current.status).toBe('success'))

    let first
    let second
    act(() => {
      first = result.current.saveFields({ hero_eyebrow: 'Primeiro' })
    })
    await waitFor(() => expect(result.current.saving).toBe(true))
    await act(async () => {
      second = await result.current.saveFields({ hero_eyebrow: 'Segundo' })
    })

    expect(second).toEqual({ kind: 'unavailable', status: 0 })
    expect(updateManagedHomeContent).toHaveBeenCalledTimes(1)
    expect(updateManagedHomeContent).toHaveBeenCalledWith({
      expected_version: 0,
      hero_eyebrow: 'Primeiro',
    })

    await act(async () => {
      pending.resolve(ok(managed({ hero_eyebrow: 'Primeiro', version: 1 })))
      await first
    })
  })

  it('returns unavailable without calling the API when version is unknown', async () => {
    fetchHomeContent.mockResolvedValueOnce(ok(DEFAULT_HOME_CONTENT))
    const { result } = renderHook(() => useHomeContent('home'))
    await waitFor(() => expect(result.current.status).toBe('success'))

    let saved
    await act(async () => {
      saved = await result.current.saveFields({ hero_eyebrow: 'Novo' })
    })

    expect(saved).toEqual({ kind: 'unavailable', status: 0 })
    expect(updateManagedHomeContent).not.toHaveBeenCalled()
  })

  it.each([
    'version_conflict',
    'network',
    'timeout',
    'uncertain',
  ])('reloads managed content after a %s save result', async kind => {
    fetchManagedHomeContent
      .mockResolvedValueOnce(ok(managed({ hero_eyebrow: 'Inicial', version: 0 })))
      .mockResolvedValueOnce(ok(managed({
        hero_eyebrow: 'Recarregado',
        version: 1,
        updated_at: '2026-12-29T12:00:00+00:00',
      })))
    updateManagedHomeContent.mockResolvedValue({
      kind,
      status: kind === 'version_conflict' ? 409 : 0,
    })

    const { result } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )
    await waitFor(() => expect(result.current.status).toBe('success'))

    let saved
    await act(async () => {
      saved = await result.current.saveFields({ hero_eyebrow: 'Tentativa' })
    })
    expect(saved.kind).toBe(kind)

    await waitFor(() => {
      expect(fetchManagedHomeContent).toHaveBeenCalledTimes(2)
    })
    await waitFor(() => {
      expect(result.current.content.hero_eyebrow).toBe('Recarregado')
    })
    expect(result.current.version).toBe(1)
    expect(result.current.status).toBe('success')
    expect(result.current.saving).toBe(false)
  })

  it('reloads managed content when the administrator identity changes', async () => {
    fetchManagedHomeContent
      .mockResolvedValueOnce(ok(managed({ hero_eyebrow: 'Admin A', version: 1 })))
      .mockResolvedValueOnce(ok(managed({ hero_eyebrow: 'Admin B', version: 2 })))

    const { result, rerender } = renderHook(
      ({ identity }) => useHomeContent('home', { canEdit: true, identity }),
      { initialProps: { identity: 'admin-a' } },
    )
    await waitFor(() => {
      expect(result.current.content.hero_eyebrow).toBe('Admin A')
    })
    expect(result.current.version).toBe(1)

    rerender({ identity: 'admin-b' })
    await waitFor(() => {
      expect(result.current.content.hero_eyebrow).toBe('Admin B')
    })
    expect(result.current.version).toBe(2)
    expect(fetchManagedHomeContent).toHaveBeenCalledTimes(2)
  })

  it.each(['anonymous', 'denied'])(
    'keeps content and version after a %s save failure',
    async kind => {
      fetchManagedHomeContent.mockResolvedValueOnce(ok(managed({
        hero_eyebrow: 'Inicial',
        version: 2,
      })))
      updateManagedHomeContent.mockResolvedValue({ kind, status: 403 })

      const { result } = renderHook(
        () => useHomeContent('home', { canEdit: true }),
      )
      await waitFor(() => expect(result.current.status).toBe('success'))

      let saved
      await act(async () => {
        saved = await result.current.saveFields({ hero_eyebrow: 'Tentativa' })
      })

      expect(saved.kind).toBe(kind)
      expect(fetchManagedHomeContent).toHaveBeenCalledTimes(1)
      expect(result.current.version).toBe(2)
      expect(result.current.content.hero_eyebrow).toBe('Inicial')
      expect(result.current.saving).toBe(false)
    },
  )

  it('uses the reloaded version for the next save after a conflict', async () => {
    fetchManagedHomeContent
      .mockResolvedValueOnce(ok(managed({ hero_eyebrow: 'Inicial', version: 0 })))
      .mockResolvedValueOnce(ok(managed({
        hero_eyebrow: 'Do servidor',
        version: 1,
        updated_at: '2026-12-29T12:00:00+00:00',
      })))
    updateManagedHomeContent
      .mockResolvedValueOnce({ kind: 'version_conflict', status: 409 })
      .mockResolvedValueOnce(ok(managed({
        hero_eyebrow: 'Segundo',
        version: 2,
        updated_at: '2026-12-29T12:01:00+00:00',
      })))

    const { result } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )
    await waitFor(() => expect(result.current.status).toBe('success'))

    let first
    await act(async () => {
      first = await result.current.saveFields({ hero_eyebrow: 'Primeiro' })
    })
    expect(first.kind).toBe('version_conflict')
    await waitFor(() => {
      expect(result.current.content.hero_eyebrow).toBe('Do servidor')
    })
    expect(result.current.version).toBe(1)

    let second
    await act(async () => {
      second = await result.current.saveFields({ hero_eyebrow: 'Segundo' })
    })
    expect(second.kind).toBe('ok')
    expect(updateManagedHomeContent).toHaveBeenNthCalledWith(2, {
      expected_version: 1,
      hero_eyebrow: 'Segundo',
    })
    expect(result.current.content.hero_eyebrow).toBe('Segundo')
    expect(result.current.version).toBe(2)
  })

  it('resolves a pending save without updating state after unmount', async () => {
    fetchManagedHomeContent.mockResolvedValueOnce(ok(managed()))
    const pending = deferred()
    updateManagedHomeContent.mockReturnValue(pending.promise)
    const { result, unmount } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )
    await waitFor(() => expect(result.current.status).toBe('success'))

    let saving
    act(() => {
      saving = result.current.saveFields({ hero_eyebrow: 'Novo' })
    })
    await waitFor(() => {
      expect(updateManagedHomeContent).toHaveBeenCalledTimes(1)
    })
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    unmount()
    let saved
    await act(async () => {
      pending.resolve(ok(managed({ hero_eyebrow: 'Novo', version: 1 })))
      saved = await saving
    })

    expect(saved.kind).toBe('ok')
    expect(errorSpy).not.toHaveBeenCalled()
    errorSpy.mockRestore()
  })

  it('does not reload or change version on a validation save result', async () => {
    fetchManagedHomeContent.mockResolvedValueOnce(ok(managed({
      hero_eyebrow: 'Inicial',
      version: 2,
    })))
    updateManagedHomeContent.mockResolvedValue({
      kind: 'validation',
      status: 400,
      fields: { hero_eyebrow: ['Este campo é obrigatório.'] },
    })

    const { result } = renderHook(
      () => useHomeContent('home', { canEdit: true }),
    )
    await waitFor(() => expect(result.current.status).toBe('success'))

    let saved
    await act(async () => {
      saved = await result.current.saveFields({ hero_eyebrow: '' })
    })

    expect(saved.kind).toBe('validation')
    expect(fetchManagedHomeContent).toHaveBeenCalledTimes(1)
    expect(result.current.version).toBe(2)
    expect(result.current.content.hero_eyebrow).toBe('Inicial')
    expect(result.current.saving).toBe(false)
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
