import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  ENDPOINTS,
  fetchHomeContent,
  fetchManagedHomeContent,
  updateManagedHomeContent,
} from './homeContent.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'

function publicContent(overrides = {}) {
  return { ...DEFAULT_HOME_CONTENT, ...overrides }
}

function managedContent(overrides = {}) {
  return {
    ...DEFAULT_HOME_CONTENT,
    version: 0,
    updated_at: null,
    ...overrides,
  }
}

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

let fetchMock

beforeEach(() => {
  resetAuthApiForTests()
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('fetchHomeContent', () => {
  it('fetches and validates the public content', async () => {
    const content = publicContent({ hero_eyebrow: 'Topo público' })
    fetchMock.mockResolvedValue(jsonResponse({ content }))

    const result = await fetchHomeContent()

    expect(result).toEqual({ kind: 'ok', status: 200, content })
    expect(fetchMock).toHaveBeenCalledWith(
      ENDPOINTS.publicContent,
      expect.objectContaining({ method: 'GET' }),
    )
  })

  it('accepts boundary values that the server may store', async () => {
    const content = publicContent({
      hero_eyebrow: '😀'.repeat(40),
      custom_order_url: 'HTTPS://example.com/x',
      footer_email: 'user+tag@example.com.br',
    })
    fetchMock.mockResolvedValue(jsonResponse({ content }))

    const result = await fetchHomeContent()

    expect(result).toEqual({ kind: 'ok', status: 200, content })
  })

  it.each([
    ['missing key', (() => {
      const content = publicContent()
      delete content.hero_eyebrow
      return content
    })()],
    ['extra key', publicContent({ extra: 'x' })],
    ['non-string', publicContent({ hero_eyebrow: 123 })],
    ['empty text', publicContent({ hero_eyebrow: '' })],
    ['whitespace text', publicContent({ hero_eyebrow: '   ' })],
    ['control character', publicContent({ hero_eyebrow: 'Linha\nquebrada' })],
    ['over limit', publicContent({ hero_eyebrow: 'x'.repeat(81) })],
    ['http url', publicContent({ custom_order_url: 'http://example.com' })],
    [
      'javascript url',
      publicContent({ custom_order_url: 'javascript:alert(1)' }),
    ],
    [
      'url with credentials',
      publicContent({ footer_about_url: 'https://user:pass@example.com/' }),
    ],
    ['invalid email', publicContent({ footer_email: 'sem-arroba' })],
    ['localhost email', publicContent({ footer_email: 'user@localhost' })],
    ['short tld email', publicContent({ footer_email: 'a@b.c' })],
    ['over-limit emoji', publicContent({ hero_eyebrow: '😀'.repeat(41) })],
    ['leading bom', publicContent({ hero_eyebrow: '\ufeffTexto' })],
    [
      'url without slashes',
      publicContent({ custom_order_url: 'https:example.com' }),
    ],
  ])('rejects invalid payloads: %s', async (_label, content) => {
    fetchMock.mockResolvedValue(jsonResponse({ content }))

    const result = await fetchHomeContent()

    expect(result.kind).toBe('invalid_response')
  })

  it('maps HTTP and network failures', async () => {
    const cases = [
      [400, { code: 'invalid_payload' }, 'invalid'],
      [401, { code: 'authentication_required' }, 'anonymous'],
      [403, { code: 'csrf_failed' }, 'csrf'],
      [405, { code: 'method_not_allowed' }, 'method'],
      [409, { code: 'home_content_conflict' }, 'version_conflict'],
      [409, { code: 'other_conflict' }, 'conflict'],
      [413, { code: 'payload_too_large' }, 'payload_too_large'],
      [415, { code: 'unsupported_media_type' }, 'unsupported_media_type'],
      [500, { code: 'server_error' }, 'uncertain'],
    ]
    for (const [status, body, kind] of cases) {
      fetchMock.mockResolvedValueOnce(jsonResponse(body, status))
      const result = await fetchHomeContent()
      expect(result.kind).toBe(kind)
    }

    fetchMock.mockRejectedValueOnce(new TypeError('offline'))
    expect((await fetchHomeContent()).kind).toBe('network')
  })

  it('maps aborted requests to aborted', async () => {
    const controller = new AbortController()
    fetchMock.mockImplementation((_url, { signal }) => (
      new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => {
          const error = new Error('aborted')
          error.name = 'AbortError'
          reject(error)
        })
      })
    ))

    const promise = fetchHomeContent({ signal: controller.signal })
    controller.abort()

    expect((await promise).kind).toBe('aborted')
  })

  it('maps timeouts to timeout', async () => {
    vi.useFakeTimers()
    fetchMock.mockImplementation((_url, { signal }) => (
      new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => {
          const error = new Error('aborted')
          error.name = 'AbortError'
          reject(error)
        })
      })
    ))

    const promise = fetchHomeContent()
    await vi.advanceTimersByTimeAsync(10000)

    expect((await promise).kind).toBe('timeout')
  })
})

describe('fetchManagedHomeContent', () => {
  it('accepts initial and updated version payloads', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ content: managedContent() }),
    )
    expect(await fetchManagedHomeContent()).toEqual({
      kind: 'ok',
      status: 200,
      content: managedContent(),
    })

    const updated = managedContent({
      version: 2,
      updated_at: '2026-12-27T15:00:00+00:00',
    })
    fetchMock.mockResolvedValueOnce(jsonResponse({ content: updated }))
    expect(await fetchManagedHomeContent()).toEqual({
      kind: 'ok',
      status: 200,
      content: updated,
    })
  })

  it.each([
    ['negative version', managedContent({ version: -1, updated_at: null })],
    ['non-integer version', managedContent({ version: 1.5, updated_at: null })],
    ['string version', managedContent({ version: '0', updated_at: null })],
    ['invalid updated_at', managedContent({ updated_at: 'not-a-date' })],
    ['numeric updated_at', managedContent({ updated_at: 123 })],
    ['extra key', managedContent({ extra: 'x' })],
    ['missing field', (() => {
      const content = managedContent()
      delete content.footer_email
      return content
    })()],
  ])('rejects invalid managed payloads: %s', async (_label, content) => {
    fetchMock.mockResolvedValue(jsonResponse({ content }))

    const result = await fetchManagedHomeContent()

    expect(result.kind).toBe('invalid_response')
  })
})

describe('updateManagedHomeContent', () => {
  it('sends CSRF token, expected_version and changed fields via PATCH', async () => {
    const updated = managedContent({
      hero_eyebrow: 'Novo topo',
      version: 1,
      updated_at: '2026-12-27T15:00:00+00:00',
    })
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'csrf-token' }))
      .mockResolvedValueOnce(jsonResponse({ content: updated }))

    const result = await updateManagedHomeContent({
      expected_version: 0,
      hero_eyebrow: 'Novo topo',
    })

    expect(result).toEqual({
      kind: 'ok',
      status: 200,
      content: updated,
    })
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      '/api/accounts/csrf/',
      expect.objectContaining({ method: 'GET' }),
    )
    const [url, options] = fetchMock.mock.calls[1]
    expect(url).toBe(ENDPOINTS.managementContent)
    expect(options.method).toBe('PATCH')
    expect(options.headers['X-CSRFToken']).toBe('csrf-token')
    expect(options.headers['Content-Type']).toBe('application/json')
    expect(JSON.parse(options.body)).toEqual({
      expected_version: 0,
      hero_eyebrow: 'Novo topo',
    })
  })

  it('maps version conflicts', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'csrf-token' }))
      .mockResolvedValueOnce(
        jsonResponse(
          {
            code: 'home_content_conflict',
            detail: 'Os textos mudaram em outra sessão. Recarregue antes de salvar.',
          },
          409,
        ),
      )

    const result = await updateManagedHomeContent({
      expected_version: 0,
      hero_eyebrow: 'Novo topo',
    })

    expect(result.kind).toBe('version_conflict')
    expect(result.status).toBe(409)
  })

  it('maps validation errors with fields', async () => {
    const fields = {
      footer_email: ['Informe um e-mail válido.'],
      non_field_errors: ['Campo desconhecido.'],
    }
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'csrf-token' }))
      .mockResolvedValueOnce(
        jsonResponse(
          { code: 'validation_error', detail: 'Dados inválidos.', fields },
          400,
        ),
      )

    const result = await updateManagedHomeContent({
      expected_version: 0,
      footer_email: 'sem-arroba',
    })

    expect(result.kind).toBe('validation')
    expect(result.fields).toEqual(fields)
  })

  it('rejects invalid successful responses', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ csrfToken: 'csrf-token' }))
      .mockResolvedValueOnce(
        jsonResponse({
          content: managedContent({ hero_eyebrow: '' }),
        }),
      )

    const result = await updateManagedHomeContent({
      expected_version: 0,
      hero_eyebrow: 'Novo topo',
    })

    expect(result.kind).toBe('invalid_response')
  })
})
