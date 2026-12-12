import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { resetPassword, validateResetKey } from '../api/accounts.js'
import { precheckoutState } from '../lib/precheckoutIntent.js'
import { commonMessage } from '../auth/messages.js'
import { useSensitiveKey } from '../auth/useSensitiveKey.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import PasswordField from '../components/PasswordField.jsx'

export default function PasswordResetKey() {
  const location = useLocation()
  const [key, clearKey] = useSensitiveKey('/account/password/reset')
  const [phase, setPhase] = useState(key ? 'validating' : 'invalid')
  const [preview, setPreview] = useState(null)
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [errors, setErrors] = useState({})
  const [alert, setAlert] = useState('')
  const [attempt, setAttempt] = useState(0)
  const mounted = useRef(true)
  const resetController = useRef(null)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      resetController.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (Object.keys(errors).length === 0) return
    document.querySelector('.account-form [aria-invalid="true"]')?.focus()
  }, [errors])

  useEffect(() => {
    if (!key) return undefined

    const controller = new AbortController()
    let alive = true
    setPhase('validating')
    setAlert('')

    validateResetKey(key, { signal: controller.signal }).then((result) => {
      if (!alive) return
      if (result.kind === 'valid') {
        setPreview(result)
        setPhase('ready')
        return
      }
      if (result.kind === 'invalid') {
        setPhase('invalid')
        return
      }
      setAlert(commonMessage(result, 'Não foi possível validar o link. Tente novamente.'))
      setPhase('error')
    })

    return () => {
      alive = false
      controller.abort()
    }
  }, [key, attempt])

  async function handleSubmit(event) {
    event.preventDefault()
    if (phase === 'resetting' || phase === 'reset') return
    setErrors({})
    setAlert('')

    if (password !== confirmation) {
      setErrors({ confirmation: 'As senhas não conferem.' })
      return
    }

    setPhase('resetting')
    resetController.current?.abort()
    const controller = new AbortController()
    resetController.current = controller
    const result = await resetPassword(
      { key, password },
      { signal: controller.signal },
    )
    if (!mounted.current) return

    if (result.kind === 'reset') {
      clearKey()
      setPassword('')
      setConfirmation('')
      setPreview(null)
      setPhase('reset')
      return
    }
    if (result.kind === 'invalid') {
      if (result.code === 'invalid_or_expired_key' || result.fields?.key) {
        setPhase('invalid')
        return
      }
      if (result.fields?.password) {
        setErrors({ password: result.fields.password })
        setPhase('ready')
        return
      }
      setAlert(result.fields?.general ?? 'Não foi possível redefinir a senha. Tente novamente.')
      setPhase('error')
      return
    }
    if (result.kind === 'ambiguous') {
      setPassword('')
      setConfirmation('')
      setPhase('ambiguous')
      return
    }
    setAlert(commonMessage(result, 'Não foi possível redefinir a senha. Tente novamente.'))
    setPhase('error')
  }

  if (phase === 'validating') {
    return (
      <AccountLayout title="Validando link" intro="Aguarde um instante enquanto verificamos sua recuperação.">
        <p className="account-pending" role="status">Validando link…</p>
      </AccountLayout>
    )
  }

  if (phase === 'invalid') {
    return (
      <AccountLayout
        title="Link de recuperação"
        footer={(
          <p>
            <Link className="account-link" to="/account/password/reset">Pedir novo link</Link>
            {' · '}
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
        <AuthAlert tone="error" autoFocus>
          Este link é inválido ou expirou. Peça uma nova recuperação de senha.
        </AuthAlert>
      </AccountLayout>
    )
  }

  if (phase === 'reset') {
    return (
      <AccountLayout
        title="Senha redefinida"
        footer={(
          <p>
            <Link
              className="account-link"
              to="/account/login"
              state={precheckoutState(location)}
            >
              Entrar
            </Link>
            {' · '}
            <Link className="account-link" to="/pre-checkout">
              Continuar para o pré-checkout
            </Link>
          </p>
        )}
      >
        <AuthAlert tone="success" autoFocus>
          Senha redefinida. Entre com a nova senha para acessar sua conta.
        </AuthAlert>
      </AccountLayout>
    )
  }

  if (phase === 'ambiguous') {
    return (
      <AccountLayout
        title="Redefinição"
        footer={(
          <p>
            <Link className="account-link" to="/account/password/reset">Pedir novo link</Link>
            {' · '}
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
        <AuthAlert tone="error" autoFocus>
          Não sabemos se a senha foi alterada. Tente entrar com a nova senha; se não funcionar, peça outro link.
        </AuthAlert>
      </AccountLayout>
    )
  }

  if (phase === 'error') {
    return (
      <AccountLayout
        title="Redefinir senha"
        footer={<p><Link
              className="account-link"
              to="/account/login"
              state={precheckoutState(location)}
            >
              Entrar
            </Link></p>}
      >
        <AuthAlert tone="error" autoFocus>{alert}</AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={() => setAttempt(value => value + 1)}>
            Tentar de novo
          </button>
        </div>
      </AccountLayout>
    )
  }

  return (
    <AccountLayout
      title="Redefinir senha"
      intro="Escolha uma nova senha. O link é de uso único."
      footer={<p><Link
              className="account-link"
              to="/account/login"
              state={precheckoutState(location)}
            >
              Entrar
            </Link></p>}
    >
      <p className="account-pending">
        Conta: <strong>{preview?.user?.email ?? preview?.user?.display}</strong>
      </p>
      <form className="account-form" onSubmit={handleSubmit} noValidate>
        <PasswordField
          id="reset-password"
          label="Nova senha"
          name="password"
          autoComplete="new-password"
          required
          value={password}
          onChange={event => setPassword(event.target.value)}
          error={errors.password}
        />
        <PasswordField
          id="reset-confirmation"
          label="Confirmar nova senha"
          name="confirmation"
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={event => setConfirmation(event.target.value)}
          error={errors.confirmation}
        />
        <div className="account-actions">
          <button className="account-submit" type="submit" disabled={phase === 'resetting'}>
            {phase === 'resetting' ? 'Redefinindo…' : 'Redefinir senha'}
          </button>
        </div>
      </form>
    </AccountLayout>
  )
}
