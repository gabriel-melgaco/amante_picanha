import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { requestPasswordReset } from '../api/accounts.js'
import { precheckoutState } from '../lib/precheckoutIntent.js'
import { passwordResetRequestMessage } from '../auth/messages.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import FormField from '../components/FormField.jsx'

export default function PasswordReset() {
  const location = useLocation()
  const mounted = useRef(true)
  const request = useRef(null)
  const [email, setEmail] = useState('')
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState(null)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  async function handleSubmit(event) {
    event.preventDefault()
    if (pending) return
    setPending(true)
    setFeedback(null)
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const result = await requestPasswordReset(email.trim(), { signal: controller.signal })
    if (!mounted.current) return

    if (result.kind === 'sent') {
      setFeedback({
        tone: 'success',
        message: 'Se houver uma conta com este e-mail, enviaremos instruções de recuperação. Verifique a caixa de entrada e o spam.',
      })
    } else {
      setFeedback({
        tone: 'error',
        message: passwordResetRequestMessage(result),
      })
    }
    setPending(false)
  }

  return (
    <AccountLayout
      title="Recuperar senha"
      intro="Informe seu e-mail para receber um link de redefinição. O link vale por 1 hora."
      footer={(
        <p>
          Lembrou a senha?{' '}
          <Link
            className="account-link"
            to="/account/login"
            state={precheckoutState(location)}
          >
            Entrar
          </Link>
        </p>
      )}
    >
      <AuthAlert tone={feedback?.tone ?? 'info'} autoFocus={Boolean(feedback?.tone)}>
        {feedback?.message}
      </AuthAlert>
      <form className="account-form" onSubmit={handleSubmit} noValidate>
        <FormField
          id="reset-email"
          label="E-mail"
          name="email"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={event => setEmail(event.target.value)}
        />
        <div className="account-actions">
          <button className="account-submit" type="submit" disabled={pending}>
            {pending ? 'Enviando…' : 'Enviar instruções'}
          </button>
        </div>
      </form>
    </AccountLayout>
  )
}
