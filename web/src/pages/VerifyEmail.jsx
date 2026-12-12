import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import {
  precheckoutDestination,
  precheckoutState,
} from '../lib/precheckoutIntent.js'
import { loginMessage } from '../auth/messages.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import PasswordField from '../components/PasswordField.jsx'

export default function VerifyEmail() {
  const { status, pendingEmail, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const mounted = useRef(true)
  const request = useRef(null)
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState(null)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  if (status === 'authenticated') {
    return <Navigate to={precheckoutDestination(location)} replace />
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (pending || !pendingEmail) return
    setPending(true)
    setFeedback(null)
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const result = await login(
      { email: pendingEmail, password },
      { signal: controller.signal },
    )
    if (!mounted.current) return

    if (result.kind === 'authenticated') {
      setPassword('')
      navigate(precheckoutDestination(location), { replace: true })
      return
    }
    if (result.kind === 'pending') {
      setPassword('')
      setFeedback({
        tone: 'info',
        message: 'Se o limite permitir, enviaremos outro link. Aguarde cerca de 1 minuto e verifique a caixa de entrada e o spam.',
      })
    } else {
      setFeedback({ tone: 'error', message: loginMessage(result) })
    }
    setPending(false)
  }

  return (
    <AccountLayout
      title="Confirme seu e-mail"
      intro="Enviamos um link de confirmação. Ele vale por 3 dias e pode levar alguns minutos para chegar."
      footer={(
        <>
          <p>
            Já confirmou?{' '}
            <Link
              className="account-link"
              to="/account/login"
              state={precheckoutState(location)}
            >
              Entrar
            </Link>
          </p>
          <p>Não recebeu? Verifique a caixa de spam antes de pedir outro link.</p>
        </>
      )}
    >
      {pendingEmail ? (
        <>
          <p className="account-pending">
            Cadastro pendente para <strong>{pendingEmail}</strong>.
          </p>
          <AuthAlert tone={feedback?.tone ?? 'info'} autoFocus={feedback?.tone === 'error'}>
            {feedback?.message}
          </AuthAlert>
          <form className="account-form" onSubmit={handleSubmit} noValidate>
            <PasswordField
              id="verify-password"
              label="Senha"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={event => setPassword(event.target.value)}
              hint="Usamos a mesma senha do cadastro para confirmar o reenvio."
            />
            <div className="account-actions">
              <button className="account-submit" type="submit" disabled={pending}>
                {pending ? 'Reenviando…' : 'Reenviar confirmação'}
              </button>
            </div>
          </form>
        </>
      ) : (
        <>
          <AuthAlert tone="info">
            Abra o link enviado para o seu e-mail. Se o contexto da confirmação foi perdido, entre com seu e-mail e senha para recuperar o fluxo.
          </AuthAlert>
          <p className="account-pending">
            <Link className="account-link" to="/account/signup">Criar conta</Link>
          </p>
        </>
      )}
    </AccountLayout>
  )
}
