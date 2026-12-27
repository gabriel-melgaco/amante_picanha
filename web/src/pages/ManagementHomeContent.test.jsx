import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { refreshMock } = vi.hoisted(() => ({ refreshMock: vi.fn() }))

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => ({ refresh: refreshMock }),
}))

vi.mock('../api/homeContent.js', () => ({
  fetchManagedHomeContent: vi.fn(),
  updateManagedHomeContent: vi.fn(),
}))

import {
  fetchManagedHomeContent,
  updateManagedHomeContent,
} from '../api/homeContent.js'
import { DEFAULT_HOME_CONTENT, HOME_CONTENT_FIELDS } from '../lib/homeContent.js'
import ManagementHomeContent from './ManagementHomeContent.jsx'

function content(overrides = {}) {
  return {
    ...DEFAULT_HOME_CONTENT,
    version: 0,
    updated_at: null,
    ...overrides,
  }
}

function ok(value) {
  return { kind: 'ok', status: 200, content: value }
}

function deferred() {
  let resolve
  const promise = new Promise(resolveFn => { resolve = resolveFn })
  return { promise, resolve }
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('ManagementHomeContent', () => {
  it('loads the server content into the grouped form', async () => {
    fetchManagedHomeContent.mockResolvedValue(
      ok(content({ hero_eyebrow: 'Topo do servidor' })),
    )
    render(<ManagementHomeContent />)

    expect(
      screen.getByRole('heading', { name: 'Página inicial' }),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(
        document.getElementById('home-content-hero_eyebrow'),
      ).toHaveValue('Topo do servidor')
    })
    for (const section of [
      'Topo e capítulos',
      'Destaques e catálogo',
      'Encomenda personalizada',
      'Rodapé',
      'Redes sociais',
    ]) {
      expect(screen.getByRole('group', { name: section })).toBeInTheDocument()
    }
    for (const field of HOME_CONTENT_FIELDS) {
      expect(
        document.getElementById(`home-content-${field.key}`),
      ).toBeInTheDocument()
    }
    expect(screen.getByText('Versão 0')).toBeInTheDocument()
  })

  it('shows a retry action when loading fails', async () => {
    fetchManagedHomeContent
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce(ok(content({ hero_eyebrow: 'Recarregado' })))
    const user = userEvent.setup()
    render(<ManagementHomeContent />)

    expect(
      await screen.findByText(
        'Não foi possível carregar os textos da página inicial.',
      ),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))

    await waitFor(() => {
      expect(
        document.getElementById('home-content-hero_eyebrow'),
      ).toHaveValue('Recarregado')
    })
    expect(fetchManagedHomeContent).toHaveBeenCalledTimes(2)
  })

  it('refreshes the session when loading answers anonymously', async () => {
    fetchManagedHomeContent.mockResolvedValue({
      kind: 'anonymous',
      status: 401,
    })
    render(<ManagementHomeContent />)

    await waitFor(() => {
      expect(refreshMock).toHaveBeenCalledWith({ quiet: true })
    })
    expect(
      await screen.findByText(
        'Não foi possível carregar os textos da página inicial.',
      ),
    ).toBeInTheDocument()
  })

  it('saves all fields with expected_version and shows saving state', async () => {
    fetchManagedHomeContent.mockResolvedValue(ok(content()))
    const pending = deferred()
    updateManagedHomeContent.mockReturnValue(pending.promise)
    const user = userEvent.setup()
    render(<ManagementHomeContent />)

    const heroInput = await waitFor(() => {
      const element = document.getElementById('home-content-hero_eyebrow')
      expect(element).toBeInTheDocument()
      return element
    })
    const emailInput = document.getElementById('home-content-footer_email')
    await user.clear(heroInput)
    await user.type(heroInput, 'Topo novo')
    await user.clear(emailInput)
    await user.type(emailInput, 'novo@example.com')
    await user.click(screen.getByRole('button', { name: 'Salvar textos' }))

    await waitFor(() => {
      expect(updateManagedHomeContent).toHaveBeenCalledTimes(1)
    })
    const [payload] = updateManagedHomeContent.mock.calls[0]
    expect(payload.expected_version).toBe(0)
    expect(payload.hero_eyebrow).toBe('Topo novo')
    expect(payload.footer_email).toBe('novo@example.com')
    expect(payload.updated_at).toBeUndefined()
    expect(Object.keys(payload)).toHaveLength(40)
    for (const field of HOME_CONTENT_FIELDS) {
      expect(payload).toHaveProperty(field.key)
    }
    const saving = screen.getByRole('button', { name: 'Salvando…' })
    expect(saving).toBeDisabled()

    pending.resolve(ok(content({
      hero_eyebrow: 'Topo novo',
      footer_email: 'novo@example.com',
      version: 1,
      updated_at: '2026-12-27T15:00:00+00:00',
    })))
    expect(
      await screen.findByText('Textos da página inicial salvos.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Versão 1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Salvar textos' }))
      .toBeEnabled()
    expect(heroInput).toHaveValue('Topo novo')
  })

  it('shows field validation errors and clears them after a later success', async () => {
    fetchManagedHomeContent.mockResolvedValue(ok(content()))
    updateManagedHomeContent
      .mockResolvedValueOnce({
        kind: 'validation',
        status: 400,
        fields: {
          footer_email: ['Informe um e-mail válido.'],
          non_field_errors: ['Erro geral'],
        },
      })
      .mockResolvedValueOnce(ok(content({
        version: 1,
        footer_email: 'ok@example.com',
        updated_at: '2026-12-27T15:00:00+00:00',
      })))
    const user = userEvent.setup()
    render(<ManagementHomeContent />)

    const emailInput = await waitFor(() => {
      const element = document.getElementById('home-content-footer_email')
      expect(element).toBeInTheDocument()
      return element
    })
    await user.clear(emailInput)
    await user.type(emailInput, 'sem-arroba')
    await user.click(screen.getByRole('button', { name: 'Salvar textos' }))

    await waitFor(() => {
      expect(emailInput).toHaveAttribute('aria-invalid', 'true')
    })
    expect(
      document.getElementById('home-content-footer_email-error'),
    ).toHaveTextContent('Informe um e-mail válido.')
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Informe um e-mail válido.',
    )
    expect(
      screen.queryByText('Textos da página inicial salvos.'),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Salvar textos' }))

    expect(
      await screen.findByText('Textos da página inicial salvos.'),
    ).toBeInTheDocument()
    expect(emailInput).not.toHaveAttribute('aria-invalid', 'true')
    expect(
      document.getElementById('home-content-footer_email-error'),
    ).not.toBeInTheDocument()
  })

  it('reloads the content and shows a conflict message on 409', async () => {
    fetchManagedHomeContent
      .mockResolvedValueOnce(ok(content({ hero_eyebrow: 'Antigo' })))
      .mockResolvedValueOnce(ok(content({
        hero_eyebrow: 'Valor novo do servidor',
        version: 1,
        updated_at: '2026-12-27T15:00:00+00:00',
      })))
    updateManagedHomeContent.mockResolvedValue({
      kind: 'version_conflict',
      status: 409,
      code: 'home_content_conflict',
    })
    const user = userEvent.setup()
    render(<ManagementHomeContent />)

    const heroInput = await waitFor(() => {
      const element = document.getElementById('home-content-hero_eyebrow')
      expect(element).toBeInTheDocument()
      return element
    })
    await user.clear(heroInput)
    await user.type(heroInput, 'Meu texto')
    await user.click(screen.getByRole('button', { name: 'Salvar textos' }))

    expect(
      await screen.findByText(
        'Os textos mudaram em outra sessão. Recarregue antes de salvar.',
      ),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(fetchManagedHomeContent).toHaveBeenCalledTimes(2)
    })
    await waitFor(() => {
      expect(
        document.getElementById('home-content-hero_eyebrow'),
      ).toHaveValue('Valor novo do servidor')
    })
    expect(screen.getByText('Versão 1')).toBeInTheDocument()
  })

  it('reloads the content and warns on an uncertain save result', async () => {
    fetchManagedHomeContent
      .mockResolvedValueOnce(ok(content({ hero_eyebrow: 'Antigo' })))
      .mockResolvedValueOnce(ok(content({
        hero_eyebrow: 'Recarregado',
        version: 1,
        updated_at: '2026-12-27T15:00:00+00:00',
      })))
    updateManagedHomeContent.mockResolvedValue({ kind: 'uncertain', status: 0 })
    const user = userEvent.setup()
    render(<ManagementHomeContent />)

    await waitFor(() => {
      expect(
        document.getElementById('home-content-hero_eyebrow'),
      ).toBeInTheDocument()
    })
    await user.click(screen.getByRole('button', { name: 'Salvar textos' }))

    expect(
      await screen.findByText(
        'Não foi possível confirmar o salvamento. Os dados foram recarregados; confira antes de tentar de novo.',
      ),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(fetchManagedHomeContent).toHaveBeenCalledTimes(2)
    })
    await waitFor(() => {
      expect(
        document.getElementById('home-content-hero_eyebrow'),
      ).toHaveValue('Recarregado')
    })
  })

  it('keeps the conflict warning visible when the reload fails', async () => {
    fetchManagedHomeContent
      .mockResolvedValueOnce(ok(content({ hero_eyebrow: 'Antigo' })))
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
    updateManagedHomeContent.mockResolvedValue({
      kind: 'version_conflict',
      status: 409,
      code: 'home_content_conflict',
    })
    const user = userEvent.setup()
    render(<ManagementHomeContent />)

    await waitFor(() => {
      expect(
        document.getElementById('home-content-hero_eyebrow'),
      ).toBeInTheDocument()
    })
    await user.click(screen.getByRole('button', { name: 'Salvar textos' }))

    expect(
      await screen.findByText(
        'Os textos mudaram em outra sessão. Recarregue antes de salvar.',
      ),
    ).toBeInTheDocument()
    expect(
      await screen.findByText(
        'Não foi possível carregar os textos da página inicial.',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        'Os textos mudaram em outra sessão. Recarregue antes de salvar.',
      ),
    ).toBeInTheDocument()
  })

  it('shows the access denied message on a denied save', async () => {
    fetchManagedHomeContent.mockResolvedValue(ok(content()))
    updateManagedHomeContent.mockResolvedValue({
      kind: 'denied',
      status: 403,
    })
    const user = userEvent.setup()
    render(<ManagementHomeContent />)

    await waitFor(() => {
      expect(
        document.getElementById('home-content-hero_eyebrow'),
      ).toBeInTheDocument()
    })
    await user.click(screen.getByRole('button', { name: 'Salvar textos' }))

    expect(
      await screen.findByText('Acesso administrativo negado.'),
    ).toBeInTheDocument()
    expect(fetchManagedHomeContent).toHaveBeenCalledTimes(1)
  })
})
