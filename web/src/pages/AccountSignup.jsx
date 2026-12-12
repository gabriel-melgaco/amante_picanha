import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import {
  precheckoutDestination,
  precheckoutState,
} from '../lib/precheckoutIntent.js'
import { signupMessage } from '../auth/messages.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import FormField from '../components/FormField.jsx'
import GoogleButton from '../components/GoogleButton.jsx'
import PasswordField from '../components/PasswordField.jsx'

export default function AccountSignup() {
  const { status, googleEnabled, signup, rememberPendingEmail } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const mounted = useRef(true)
  const request = useRef(null)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [errors, setErrors] = useState({})
  const [alert, setAlert] = useState('')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (Object.keys(errors).length === 0) return
    document.querySelector('.account-form [aria-invalid="true"]')?.focus()
  }, [errors])

  if (status === 'authenticated') {
    return <Navigate to={precheckoutDestination(location)} replace />
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (pending) return
    setErrors({})
    setAlert('')

    if (password !== confirmation) {
      setErrors({ confirmation: 'As senhas não conferem.' })
      return
    }

    setPending(true)
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const result = await signup(
      { email: email.trim(), password },
      { signal: controller.signal },
    )
    if (!mounted.current) return

    if (result.kind === 'pending') {
      rememberPendingEmail(email.trim())
      setPassword('')
      setConfirmation('')
      navigate('/account/verify-email', {
        state: precheckoutState(location),
      })
      return
    }
    if (result.kind === 'authenticated') {
      setPassword('')
      setConfirmation('')
      navigate(precheckoutDestination(location), { replace: true })
      return
    }

    if (result.kind === 'invalid') {
      setErrors(result.fields ?? {})
      if (result.fields?.general) setAlert(result.fields.general)
    } else {
      setAlert(signupMessage(result))
    }
    setPending(false)
  }

  return (
    <AccountLayout
      title="Criar conta"
      intro="Cadastre seu e-mail para acompanhar pedidos e novidades."
      footer={(
        <p>
          Já tem conta?{' '}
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
      <AuthAlert tone="error" autoFocus>{alert}</AuthAlert>
      <form className="account-form" onSubmit={handleSubmit} noValidate>
        <FormField
          id="signup-email"
          label="E-mail"
          name="email"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={event => setEmail(event.target.value)}
          error={errors.email}
        />
        <PasswordField
          id="signup-password"
          label="Senha"
          name="password"
          autoComplete="new-password"
          required
          value={password}
          onChange={event => setPassword(event.target.value)}
          error={errors.password}
        />
        <PasswordField
          id="signup-confirmation"
          label="Confirmar senha"
          name="confirmation"
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={event => setConfirmation(event.target.value)}
          error={errors.confirmation}
        />
        <div className="account-actions">
          <button className="account-submit" type="submit" disabled={pending}>
            {pending ? 'Criando conta…' : 'Criar conta'}
          </button>
        </div>
      </form>
      {googleEnabled && (
        <div className="account-social">
          <p className="account-divider"><span>ou</span></p>
          <GoogleButton
            enabled={googleEnabled}
            process="login"
            label="Criar conta com Google"
            onError={setAlert}
          />
        </div>
      )}
    </AccountLayout>
  )
}
