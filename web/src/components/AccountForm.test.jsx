import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import AuthAlert from './AuthAlert.jsx'
import FormField from './FormField.jsx'
import PasswordField from './PasswordField.jsx'

function PasswordHarness() {
  const [value, setValue] = useState('')
  return (
    <PasswordField
      id="password"
      label="Senha"
      value={value}
      onChange={event => setValue(event.target.value)}
    />
  )
}

describe('FormField', () => {
  it('associates a field error with the input', () => {
    render(
      <FormField
        id="email"
        label="E-mail"
        type="email"
        value=""
        onChange={() => {}}
        error="Informe um e-mail válido."
      />,
    )

    const input = screen.getByLabelText('E-mail')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAccessibleDescription('Informe um e-mail válido.')
  })
})

describe('PasswordField', () => {
  it('toggles password visibility with an accessible button', async () => {
    const user = userEvent.setup()
    render(<PasswordHarness />)

    const input = screen.getByLabelText('Senha')
    expect(input).toHaveAttribute('type', 'password')

    await user.click(screen.getByRole('button', { name: 'Mostrar senha' }))
    expect(input).toHaveAttribute('type', 'text')
    expect(screen.getByRole('button', { name: 'Ocultar senha' })).toHaveAttribute('aria-pressed', 'true')

    await user.click(screen.getByRole('button', { name: 'Ocultar senha' }))
    expect(input).toHaveAttribute('type', 'password')
  })

  it('does not block pasting into the password field', async () => {
    const user = userEvent.setup()
    render(<PasswordHarness />)

    const input = screen.getByLabelText('Senha')
    await user.click(input)
    await user.paste('StrongPass-123')

    expect(input).toHaveValue('StrongPass-123')
  })
})

describe('AuthAlert', () => {
  it('announces an error and can receive focus', () => {
    render(<AuthAlert tone="error" autoFocus>E-mail ou senha não conferem.</AuthAlert>)

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('E-mail ou senha não conferem.')
    expect(alert).toHaveFocus()
  })
})
