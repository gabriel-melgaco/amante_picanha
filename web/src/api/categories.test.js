import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createCategory,
  fetchManagedCategories,
  fetchPublicCategories,
  updateCategory,
} from './categories.js'

vi.mock('./accounts.js', () => ({
  clearCsrfToken: vi.fn(),
  ensureCsrfToken: vi.fn(),
  requestJson: vi.fn(),
}))

import {
  ensureCsrfToken,
  requestJson,
} from './accounts.js'

const publicCategory = {
  id: 1,
  name: 'Facas',
  slug: 'facas',
  parent_id: null,
  path: 'Facas',
  depth: 0,
}

const managedCategory = {
  ...publicCategory,
  description: 'Facas artesanais',
  sort_order: 0,
  is_active: true,
  effective_active: true,
  blocked_by: null,
  created_at: '2026-12-13T12:00:00+00:00',
  updated_at: '2026-12-13T12:00:00+00:00',
}

function json(status, data) {
  return { ok: status >= 200 && status < 300, status, data }
}

beforeEach(() => {
  vi.clearAllMocks()
  ensureCsrfToken.mockResolvedValue({ ok: true, token: 'csrf-token' })
})

describe('public categories API', () => {
  it('validates the minimal public projection', async () => {
    requestJson.mockResolvedValue(
      json(200, { count: 1, results: [publicCategory] }),
    )

    const result = await fetchPublicCategories()

    expect(result).toEqual({
      kind: 'ok',
      status: 200,
      categories: [publicCategory],
    })
    expect(requestJson).toHaveBeenCalledWith('/api/categories/', {
      signal: undefined,
    })
  })

  it('treats malformed successful responses as unavailable data', async () => {
    requestJson.mockResolvedValue(
      json(200, { count: 1, results: [{ id: 1, name: 'Facas' }] }),
    )

    expect(await fetchPublicCategories()).toEqual({
      kind: 'invalid_response',
      status: 200,
    })
  })

  it('maps network failures to the retryable error kind', async () => {
    requestJson.mockResolvedValue({ ok: false, status: 0, error: 'network' })

    expect(await fetchPublicCategories()).toEqual({ kind: 'error', status: 0 })
  })
})

describe('management categories API', () => {
  it('fetches the complete administrative projection', async () => {
    requestJson.mockResolvedValue(
      json(200, { count: 1, results: [managedCategory] }),
    )

    const result = await fetchManagedCategories({ q: 'fac' })

    expect(result.categories).toEqual([managedCategory])
    expect(requestJson).toHaveBeenCalledWith(
      '/api/management/categories/?q=fac',
      { signal: undefined },
    )
  })

  it('maps denied access without exposing the payload', async () => {
    requestJson.mockResolvedValue(
      json(403, { code: 'admin_access_denied', detail: 'Acesso negado.' }),
    )

    expect(await fetchManagedCategories()).toEqual({
      kind: 'denied',
      status: 403,
      code: 'admin_access_denied',
      detail: 'Acesso negado.',
    })
  })

  it('creates with CSRF and validates the returned row', async () => {
    requestJson.mockResolvedValue(
      json(201, { category: managedCategory }),
    )

    const result = await createCategory({
      name: 'Facas',
      parent: null,
      sort_order: 0,
      is_active: true,
    })

    expect(result.kind).toBe('ok')
    expect(ensureCsrfToken).toHaveBeenCalledTimes(1)
    expect(requestJson).toHaveBeenCalledWith(
      '/api/management/categories/',
      expect.objectContaining({
        method: 'POST',
        headers: { 'X-CSRFToken': 'csrf-token' },
      }),
    )
  })

  it('reports an uncertain write after a network failure', async () => {
    requestJson.mockResolvedValue({ ok: false, status: 0, error: 'timeout' })

    expect(
      await updateCategory(1, { is_active: false }),
    ).toEqual({ kind: 'uncertain', status: 0, error: 'timeout' })
  })

  it('keeps validation fields and slug conflicts distinct', async () => {
    requestJson.mockResolvedValueOnce(
      json(400, {
        code: 'validation_error',
        detail: 'Dados inválidos.',
        fields: { name: ['Este campo é obrigatório.'] },
      }),
    )
    const invalid = await updateCategory(1, { name: '' })
    expect(invalid.kind).toBe('validation')
    expect(invalid.fields.name).toEqual(['Este campo é obrigatório.'])

    requestJson.mockResolvedValueOnce(
      json(409, {
        code: 'slug_conflict',
        detail: 'O slug já está em uso.',
        fields: { slug: ['Este slug já está em uso.'] },
      }),
    )
    const conflict = await createCategory({ name: 'Facas' })
    expect(conflict.kind).toBe('slug_conflict')
    expect(conflict.fields.slug).toEqual(['Este slug já está em uso.'])
  })
})
