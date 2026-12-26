import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import GoogleButton from './GoogleButton.jsx'

vi.mock('../api/accounts.js', async () => {
  const actual = await vi.importActual('../api/accounts.js')
  return {
    ...actual,
    ensureCsrfToken: vi.fn(),
  }
})

import { ensureCsrfToken } from '../api/accounts.js'

let submitSpy

beforeEach(() => {
  ensureCsrfToken.mockResolvedValue({ ok: true, token: 'csrf-token' })
  submitSpy = vi.spyOn(HTMLFormElement.prototype, 'submit').mockImplementation(() => {})
})

afterEach(() => {
  submitSpy.mockRestore()
})

describe('GoogleButton', () => {
  it('renders nothing when Google is not advertised by the backend', () => {
    const { container } = render(<GoogleButton enabled={false} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('posts provider, process and callback_url as a real same-origin form', () => {
    render(<GoogleButton enabled process="login" />)

    const button = screen.getByRole('button', { name: 'Continuar com Google' })
    const icon = button.querySelector('svg')
    expect(icon).toHaveAttribute('aria-hidden', 'true')
    expect([...icon.querySelectorAll('path')].map(path => path.getAttribute('fill'))).toEqual([
      '#4285F4',
      '#34A853',
      '#FBBC05',
      '#EA4335',
    ])
    const form = button.closest('form')
    expect(form).toHaveAttribute('method', 'post')
    expect(form).toHaveAttribute('action', '/api/auth/browser/v1/auth/provider/redirect')
    expect(form.querySelector('input[name="provider"]').value).toBe('google')
    expect(form.querySelector('input[name="process"]').value).toBe('login')
    expect(form.querySelector('input[name="callback_url"]').value).toBe(
      `${window.location.origin}/account/google/return/login`,
    )
  })

  it('does not use fetch for the provider redirect and sets the CSRF form field', async () => {
    const user = userEvent.setup()
    render(<GoogleButton enabled process="connect" label="Vincular Google" />)

    await user.click(screen.getByRole('button', { name: 'Vincular Google' }))

    await waitFor(() => expect(submitSpy).toHaveBeenCalledTimes(1))
    const form = screen.getByRole('button', { name: 'Redirecionando…' }).closest('form')
    expect(form.querySelector('input[name="csrfmiddlewaretoken"]').value).toBe('csrf-token')
    expect(form.querySelector('input[name="process"]').value).toBe('connect')
    expect(form.querySelector('input[name="callback_url"]').value).toBe(
      `${window.location.origin}/account/google/return/connect`,
    )
  })

  it('blocks a double submit while the CSRF request is pending', async () => {
    const user = userEvent.setup()
    let resolveCsrf
    ensureCsrfToken.mockReturnValue(new Promise((resolve) => { resolveCsrf = resolve }))
    render(<GoogleButton enabled />)

    const button = screen.getByRole('button', { name: 'Continuar com Google' })
    await user.click(button)
    await user.click(button)

    expect(ensureCsrfToken).toHaveBeenCalledTimes(1)
    expect(button).toBeDisabled()

    resolveCsrf({ ok: true, token: 'csrf-token' })
    await waitFor(() => expect(submitSpy).toHaveBeenCalledTimes(1))
  })

  it('shows a safe error and preserves the page when CSRF fails', async () => {
    const user = userEvent.setup()
    const onError = vi.fn()
    ensureCsrfToken.mockResolvedValue({ kind: 'csrf', status: 403 })
    render(<GoogleButton enabled onError={onError} />)

    await user.click(screen.getByRole('button', { name: 'Continuar com Google' }))

    await waitFor(() => expect(onError).toHaveBeenCalledWith(
      'Não foi possível iniciar o Google. Tente novamente.',
    ))
    expect(submitSpy).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Continuar com Google' })).toBeEnabled()
  })
})
