import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import EditableText from './EditableText.jsx'
import { HomeContentEditorProvider } from './HomeContentEditor.jsx'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'

function deferred() {
  let resolve
  const promise = new Promise(resolveFn => { resolve = resolveFn })
  return { promise, resolve }
}

function Harness({
  canEdit = true,
  version = 0,
  status = 'success',
  errorKind = null,
  saving = false,
  identity = 'admin-a',
  content = DEFAULT_HOME_CONTENT,
  saveFields = vi.fn(),
  reload = vi.fn(),
  onSessionExpired = vi.fn(),
  onLinkClick = vi.fn(),
}) {
  return (
    <HomeContentEditorProvider
      canEdit={canEdit}
      version={version}
      status={status}
      errorKind={errorKind}
      saving={saving}
      identity={identity}
      content={content}
      saveFields={saveFields}
      reload={reload}
      onSessionExpired={onSessionExpired}
    >
      <p><EditableText field="hero_eyebrow" value={content.hero_eyebrow} /></p>
      <EditableText
        as="a"
        field="custom_order_cta_label"
        related={['custom_order_url']}
        href="#destino"
        value={content.custom_order_cta_label}
        onClick={onLinkClick}
      />
      <EditableText as="a" field="social_instagram_url" href="#instagram">
        <img src="instagram.png" alt="Instagram" />
      </EditableText>
      <button type="button">
        <EditableText field="scroll_cue" value={content.scroll_cue} />
      </button>
      <p><EditableText field="cut_body" value={content.cut_body} /></p>
    </HomeContentEditorProvider>
  )
}

function renderHarness(props = {}) {
  const saveFields = props.saveFields ?? vi.fn()
  const reload = props.reload ?? vi.fn()
  const onSessionExpired = props.onSessionExpired ?? vi.fn()
  const onLinkClick = props.onLinkClick ?? vi.fn()
  const view = render(
    <Harness
      {...props}
      saveFields={saveFields}
      reload={reload}
      onSessionExpired={onSessionExpired}
      onLinkClick={onLinkClick}
    />,
  )
  return {
    ...view,
    user: userEvent.setup(),
    saveFields,
    reload,
    onSessionExpired,
    onLinkClick,
  }
}

describe('HomeContentEditor', () => {
  it('does nothing and hides the bar for non-admins', () => {
    const { container } = renderHarness({ canEdit: false, version: null })

    expect(container.querySelector('.home-edit-bar')).toBeNull()
    expect(container.querySelector('[data-home-edit-field]')).toBeNull()
    expect(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow)).toBeInTheDocument()
    fireEvent.doubleClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
  })

  it('opens on double click and saves only that field', async () => {
    const saveFields = vi.fn().mockResolvedValue({ kind: 'ok', status: 200 })
    const { container, user } = renderHarness({ saveFields })

    expect(screen.getByText('Duplo clique em um texto para editar.')).toBeInTheDocument()
    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    const input = screen.getByLabelText('Topo — linha de apoio')
    expect(input).toHaveValue(DEFAULT_HOME_CONTENT.hero_eyebrow)

    await user.clear(input)
    await user.type(input, 'Topo novo')
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    expect(saveFields).toHaveBeenCalledWith({ hero_eyebrow: 'Topo novo' })
    expect(await screen.findByText('Texto atualizado.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    expect(
      container.querySelector('[data-home-edit-field="hero_eyebrow"]'),
    ).not.toBeNull()
  })

  it('opens with Enter on a focused editable element', async () => {
    const { user } = renderHarness()
    const target = screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow)
    target.focus()
    await user.keyboard('{Enter}')
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()
  })

  it('edits label and URL from a link pair', async () => {
    const saveFields = vi.fn().mockResolvedValue({ kind: 'ok', status: 200 })
    const { user } = renderHarness({ saveFields })

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.custom_order_cta_label))
    const labelInput = screen.getByLabelText('Texto do botão de encomenda')
    const urlInput = screen.getByLabelText('Link do botão de encomenda (URL https)')
    expect(urlInput).toHaveValue(DEFAULT_HOME_CONTENT.custom_order_url)
    expect(screen.getByText('Somente https://')).toBeInTheDocument()

    await user.clear(labelInput)
    await user.type(labelInput, 'Peça agora')
    await user.clear(urlInput)
    await user.type(urlInput, 'https://example.com/encomenda')
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    expect(saveFields).toHaveBeenCalledWith({
      custom_order_cta_label: 'Peça agora',
      custom_order_url: 'https://example.com/encomenda',
    })
  })

  it('opens only the URL field for a social icon', async () => {
    const saveFields = vi.fn().mockResolvedValue({ kind: 'ok', status: 200 })
    const { user } = renderHarness({ saveFields })

    await user.dblClick(screen.getByAltText('Instagram'))
    expect(screen.getByLabelText('Instagram (URL https)')).toBeInTheDocument()
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    expect(screen.getAllByRole('textbox')).toHaveLength(1)

    const input = screen.getByLabelText('Instagram (URL https)')
    await user.clear(input)
    await user.type(input, 'https://instagram.example/novo')
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    expect(saveFields).toHaveBeenCalledWith({
      social_instagram_url: 'https://instagram.example/novo',
    })
  })

  it('blocks single clicks on editable links and scroll cue only in admin mode', async () => {
    const onLinkClick = vi.fn()
    const { user } = renderHarness({ onLinkClick })
    const link = screen.getByRole('link', {
      name: DEFAULT_HOME_CONTENT.custom_order_cta_label,
    })
    const nativeLinkClick = vi.fn()
    link.addEventListener('click', nativeLinkClick)
    await user.click(link)
    expect(onLinkClick).not.toHaveBeenCalled()
    expect(nativeLinkClick).not.toHaveBeenCalled()

    await user.dblClick(link)
    expect(screen.getByLabelText('Texto do botão de encomenda')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    const cue = screen.getByText(DEFAULT_HOME_CONTENT.scroll_cue)
    const button = cue.closest('button')
    const nativeButtonClick = vi.fn()
    button.addEventListener('click', nativeButtonClick)
    await user.click(cue)
    expect(nativeButtonClick).not.toHaveBeenCalled()
    await user.dblClick(cue)
    expect(screen.getByLabelText('Botão “Role para explorar”')).toBeInTheDocument()
  })

  it('keeps normal link clicks for non-admins', async () => {
    const onLinkClick = vi.fn()
    const { user } = renderHarness({
      canEdit: false,
      version: null,
      onLinkClick,
    })
    const link = screen.getByRole('link', {
      name: DEFAULT_HOME_CONTENT.custom_order_cta_label,
    })
    const nativeLinkClick = vi.fn()
    link.addEventListener('click', nativeLinkClick)
    await user.click(link)
    expect(onLinkClick).toHaveBeenCalledTimes(1)
    expect(nativeLinkClick).toHaveBeenCalledTimes(1)
  })

  it('shows field validation and keeps the editor open', async () => {
    const saveFields = vi.fn().mockResolvedValue({
      kind: 'validation',
      status: 400,
      fields: {
        hero_eyebrow: ['Este campo é obrigatório.'],
        non_field_errors: ['Erro geral'],
      },
    })
    const { user } = renderHarness({ saveFields })

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    const input = screen.getByLabelText('Topo — linha de apoio')
    await user.clear(input)
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    await waitFor(() => {
      expect(input).toHaveAttribute('aria-invalid', 'true')
    })
    expect(screen.getByText('Este campo é obrigatório.')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Erro geral')
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()
  })

  it('closes without saving on Cancel and Escape', async () => {
    const saveFields = vi.fn()
    const { user } = renderHarness({ saveFields })
    const target = screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow)

    await user.dblClick(target)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()

    await user.dblClick(target)
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    expect(saveFields).not.toHaveBeenCalled()
  })

  it.each([
    ['version_conflict', 'Os textos mudaram em outra sessão. Recarregue antes de salvar.'],
    ['uncertain', 'Não foi possível confirmar o salvamento. Os dados foram recarregados; confira antes de tentar de novo.'],
    ['network', 'Não foi possível confirmar o salvamento. Os dados foram recarregados; confira antes de tentar de novo.'],
  ])('closes the editor and shows the %s notice', async (kind, message) => {
    const saveFields = vi.fn().mockResolvedValue({ kind, status: 0 })
    const { user } = renderHarness({ saveFields })

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(message)
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
  })

  it.each([
    ['anonymous', 'Sua sessão expirou. Entre novamente para continuar.', 1],
    ['denied', 'Acesso administrativo negado.', 0],
    ['forbidden', 'Acesso administrativo negado.', 0],
    ['csrf', 'A sessão de segurança expirou. Recarregue a página e tente de novo.', 0],
    ['http', 'Não foi possível salvar os textos da página inicial.', 0],
  ])('closes the editor and shows the %s access error', async (kind, message, expired) => {
    const saveFields = vi.fn().mockResolvedValue({ kind, status: 403 })
    const { user, onSessionExpired } = renderHarness({ saveFields })

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    expect(onSessionExpired).toHaveBeenCalledTimes(expired)
  })

  it('shows loading and retry states only for admins', async () => {
    const reload = vi.fn()
    const saveFields = vi.fn()
    const user = userEvent.setup()
    const { rerender } = render(
      <Harness
        canEdit
        version={null}
        status="loading"
        reload={reload}
        saveFields={saveFields}
      />,
    )

    expect(screen.getByText('Carregando textos para edição…')).toBeInTheDocument()
    expect(document.querySelector('[data-home-edit-field]')).toBeNull()

    rerender(
      <Harness
        canEdit
        version={null}
        status="error"
        errorKind="network"
        reload={reload}
        saveFields={saveFields}
      />,
    )
    expect(
      screen.getByText('Não foi possível carregar os textos para edição.'),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(reload).toHaveBeenCalledTimes(1)

    rerender(
      <Harness
        canEdit={false}
        version={null}
        status="error"
        errorKind="network"
        reload={reload}
        saveFields={saveFields}
      />,
    )
    expect(document.querySelector('.home-edit-bar')).toBeNull()
  })

  it('closes the editor when the version becomes null', async () => {
    const saveFields = vi.fn()
    const reload = vi.fn()
    const onSessionExpired = vi.fn()
    const props = { saveFields, reload, onSessionExpired }
    const user = userEvent.setup()
    const { rerender } = render(<Harness {...props} />)

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()

    rerender(<Harness {...props} version={null} status="loading" />)
    await waitFor(() => {
      expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    })
  })

  it('disables actions and ignores Escape while saving', async () => {
    const saveFields = vi.fn()
    const reload = vi.fn()
    const onSessionExpired = vi.fn()
    const props = { saveFields, reload, onSessionExpired }
    const user = userEvent.setup()
    const { rerender } = render(<Harness {...props} />)

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    rerender(<Harness {...props} saving />)
    expect(screen.getByRole('button', { name: 'Salvando…' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Cancelar' })).toBeDisabled()
    await user.keyboard('{Escape}')
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()
  })

  it('uses a textarea with the field limit for long copy', async () => {
    const { user } = renderHarness()
    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.cut_body))
    const input = screen.getByLabelText('Capítulo 1 (O corte) — texto')
    expect(input.tagName).toBe('TEXTAREA')
    expect(input).toHaveAttribute('maxlength', '600')
    expect(input).toHaveAttribute('rows', '3')
  })

  it('closes the editor when the authenticated identity changes', async () => {
    const saveFields = vi.fn()
    const reload = vi.fn()
    const onSessionExpired = vi.fn()
    const props = { saveFields, reload, onSessionExpired }
    const user = userEvent.setup()
    const { rerender } = render(<Harness {...props} identity="admin-a" />)

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()

    rerender(<Harness {...props} identity="admin-b" />)
    await waitFor(() => {
      expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    })
    expect(saveFields).not.toHaveBeenCalled()
  })

  it('closes the editor when editing permission is revoked', async () => {
    const saveFields = vi.fn()
    const reload = vi.fn()
    const onSessionExpired = vi.fn()
    const props = { saveFields, reload, onSessionExpired }
    const user = userEvent.setup()
    const { rerender } = render(<Harness {...props} />)
    const target = screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow)

    await user.dblClick(target)
    expect(screen.getByLabelText('Topo — linha de apoio')).toBeInTheDocument()

    rerender(<Harness {...props} canEdit={false} version={null} />)
    await waitFor(() => {
      expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    })
    fireEvent.doubleClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
    expect(saveFields).not.toHaveBeenCalled()
  })

  it('ignores a pending save after permission is revoked', async () => {
    const pending = deferred()
    const saveFields = vi.fn().mockReturnValue(pending.promise)
    const reload = vi.fn()
    const onSessionExpired = vi.fn()
    const props = { saveFields, reload, onSessionExpired }
    const user = userEvent.setup()
    const { rerender } = render(<Harness {...props} />)

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(saveFields).toHaveBeenCalledTimes(1)

    rerender(<Harness {...props} canEdit={false} version={null} />)
    expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()

    await act(async () => {
      pending.resolve({ kind: 'ok', status: 200 })
      await Promise.resolve()
    })
    rerender(<Harness {...props} />)
    expect(
      screen.getByText('Duplo clique em um texto para editar.'),
    ).toBeInTheDocument()
    expect(screen.queryByText('Texto atualizado.')).toBeNull()
  })

  it('ignores a pending save after unmount', async () => {
    const pending = deferred()
    const saveFields = vi.fn().mockReturnValue(pending.promise)
    const onSessionExpired = vi.fn()
    const { user, unmount } = renderHarness({
      saveFields,
      onSessionExpired,
    })

    await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
    await user.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(saveFields).toHaveBeenCalledTimes(1)
    unmount()

    await act(async () => {
      pending.resolve({ kind: 'anonymous', status: 401 })
      await Promise.resolve()
    })
    expect(onSessionExpired).not.toHaveBeenCalled()
  })

  it('repositions the panel when validation grows it and clamps it to a narrow viewport', async () => {
    const saveFields = vi.fn().mockResolvedValue({
      kind: 'validation',
      status: 400,
      fields: { hero_eyebrow: ['Este campo é obrigatório.'] },
    })
    const { user } = renderHarness({ saveFields })
    const target = screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow)
    const originalRect = HTMLElement.prototype.getBoundingClientRect
    const originalWidth = Object.getOwnPropertyDescriptor(window, 'innerWidth')
    const originalHeight = Object.getOwnPropertyDescriptor(window, 'innerHeight')
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 360 })
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 640 })
    HTMLElement.prototype.getBoundingClientRect = function getRect() {
      if (this === target) {
        return {
          left: 300, top: 500, right: 350, bottom: 530,
          width: 50, height: 30, x: 300, y: 500, toJSON() {},
        }
      }
      if (this.classList?.contains('home-content-editor')) {
        const height = this.querySelector('.field-error') ? 320 : 160
        return {
          left: 8, top: 0, right: 352, bottom: height,
          width: 344, height, x: 8, y: 0, toJSON() {},
        }
      }
      return originalRect.call(this)
    }

    try {
      await user.dblClick(target)
      const panel = document.querySelector('.home-content-editor')
      expect(panel).toHaveStyle({ top: '332px', left: '8px', width: '344px' })

      await user.click(screen.getByRole('button', { name: 'Salvar' }))
      await waitFor(() => {
        expect(panel).toHaveStyle({ top: '172px' })
      })

      await user.click(screen.getByRole('button', { name: 'Cancelar' }))
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: 150 })
      Object.defineProperty(window, 'innerHeight', { configurable: true, value: 400 })
      target.getBoundingClientRect = () => ({
        left: 100, top: 50, right: 130, bottom: 80,
        width: 30, height: 30, x: 100, y: 50, toJSON() {},
      })
      await user.dblClick(target)
      const narrowPanel = document.querySelector('.home-content-editor')
      expect(narrowPanel).toHaveStyle({ left: '8px', width: '134px' })
      expect(narrowPanel.style.top).not.toBe('')
    } finally {
      HTMLElement.prototype.getBoundingClientRect = originalRect
      if (originalWidth) Object.defineProperty(window, 'innerWidth', originalWidth)
      if (originalHeight) Object.defineProperty(window, 'innerHeight', originalHeight)
    }
  })
})
