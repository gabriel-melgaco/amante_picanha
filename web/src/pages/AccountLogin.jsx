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
import FormField from '../components/FormField.jsx'
import GoogleButton from '../components/GoogleButton.jsx'
import PasswordField from '../components/PasswordField.jsx'

export default function AccountLogin() {
  const { status, googleEnabled, login, rememberPendingEmail } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const mounted = useRef(true)
  const request = useRef(null)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [alert, setAlert] = useState('')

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
    if (pending) return
    setPending(true)
    setAlert('')

    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const result = await login(
      { email: email.trim(), password },
      { signal: controller.signal },
    )
    if (!mounted.current) return

    if (result.kind === 'authenticated') {
      setPassword('')
      navigate(precheckoutDestination(location), { replace: true })
      return
    }
    if (result.kind === 'pending') {
      rememberPendingEmail(email.trim())
      setPassword('')
      navigate('/account/verify-email', {
        state: precheckoutState(location),
      })
      return
    }

    setAlert(loginMessage(result))
    setPending(false)
  }

  return (
    <AccountLayout
      title="Entrar"
      intro="Acesse sua conta para acompanhar seus pedidos."
      footer={(
        <>
          <p>
            Ainda não tem conta?{' '}
            <Link
              className="account-link"
              to="/account/signup"
              state={precheckoutState(location)}
            >
              Criar conta
            </Link>
          </p>
          <p>
            <Link
              className="account-link"
              to="/account/password/reset"
              state={precheckoutState(location)}
            >
              Esqueci minha senha
            </Link>
          </p>
        </>
      )}
    >
      <AuthAlert tone="error" autoFocus>{alert}</AuthAlert>
      <form className="account-form" onSubmit={handleSubmit} noValidate>
        <FormField
          id="login-email"
          label="E-mail"
          name="email"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={event => setEmail(event.target.value)}
        />
        <PasswordField
          id="login-password"
          label="Senha"
          name="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={event => setPassword(event.target.value)}
        />
        <div className="account-actions">
          <button className="account-submit" type="submit" disabled={pending}>
            {pending ? 'Entrando…' : 'Entrar'}
          </button>
        </div>
      </form>
      {googleEnabled && (
        <div className="account-social">
          <p className="account-divider"><span>ou</span></p>
          <GoogleButton
            enabled={googleEnabled}
            process="login"
            onError={setAlert}
          />
        </div>
      )}
    </AccountLayout>
  )
}
