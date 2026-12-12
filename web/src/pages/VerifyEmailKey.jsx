import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { confirmEmail, validateConfirmationKey } from '../api/accounts.js'
import { commonMessage } from '../auth/messages.js'
import { useSensitiveKey } from '../auth/useSensitiveKey.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'

export default function VerifyEmailKey() {
  const [key, clearKey] = useSensitiveKey('/account/verify-email')
  const [phase, setPhase] = useState(key ? 'validating' : 'invalid')
  const [preview, setPreview] = useState(null)
  const [alert, setAlert] = useState('')
  const [attempt, setAttempt] = useState(0)
  const mounted = useRef(true)
  const confirmController = useRef(null)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      confirmController.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (!key) return undefined

    const controller = new AbortController()
    let alive = true
    setPhase('validating')
    setAlert('')

    validateConfirmationKey(key, { signal: controller.signal }).then((result) => {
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

  async function handleConfirm() {
    if (!key || phase === 'confirming' || phase === 'confirmed') return
    setPhase('confirming')
    setAlert('')

    confirmController.current?.abort()
    const controller = new AbortController()
    confirmController.current = controller
    const result = await confirmEmail(key, { signal: controller.signal })
    if (!mounted.current) return

    if (result.kind === 'confirmed') {
      clearKey()
      setPreview(null)
      setPhase('confirmed')
      return
    }
    if (result.kind === 'invalid') {
      setPhase('invalid')
      return
    }
    if (result.kind === 'ambiguous') {
      setPhase('ambiguous')
      return
    }
    setAlert(commonMessage(result, 'Não foi possível confirmar o e-mail. Tente novamente.'))
    setPhase('error')
  }

  if (phase === 'validating') {
    return (
      <AccountLayout title="Validando link" intro="Aguarde um instante enquanto verificamos sua confirmação.">
        <p className="account-pending" role="status">Validando link…</p>
      </AccountLayout>
    )
  }

  if (phase === 'invalid') {
    return (
      <AccountLayout
        title="Link de confirmação"
        footer={(
          <p>
            <Link className="account-link" to="/account/verify-email">Pedir novo e-mail</Link>
            {' · '}
            <Link className="account-link" to="/account/login">Entrar</Link>
          </p>
        )}
      >
        <AuthAlert tone="error" autoFocus>
          Este link é inválido ou expirou. Peça um novo e-mail de confirmação.
        </AuthAlert>
      </AccountLayout>
    )
  }

  if (phase === 'confirmed') {
    return (
      <AccountLayout
        title="E-mail confirmado"
        footer={(
          <p>
            <Link className="account-link" to="/account/login">Entrar</Link>
            {' · '}
            <Link className="account-link" to="/pre-checkout">
              Continuar para o pré-checkout
            </Link>
          </p>
        )}
      >
        <AuthAlert tone="success" autoFocus>
          E-mail confirmado. Entre com sua senha para acessar sua conta.
        </AuthAlert>
      </AccountLayout>
    )
  }

  if (phase === 'ambiguous') {
    return (
      <AccountLayout
        title="Confirmação"
        footer={<p><Link className="account-link" to="/account/login">Entrar</Link></p>}
      >
        <AuthAlert tone="error" autoFocus>
          Não sabemos se a confirmação foi concluída. Você pode tentar entrar; se ainda não estiver confirmado, abra o link novamente.
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={handleConfirm}>
            Tentar confirmar novamente
          </button>
        </div>
      </AccountLayout>
    )
  }

  if (phase === 'error') {
    return (
      <AccountLayout
        title="Link de confirmação"
        footer={<p><Link className="account-link" to="/account/login">Entrar</Link></p>}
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
      title="Confirmar e-mail"
      intro="Confirme que este endereço pertence a você. A confirmação não inicia uma sessão."
      footer={<p><Link className="account-link" to="/account/login">Entrar</Link></p>}
    >
      <p className="account-pending">
        Conta: <strong>{preview?.email}</strong>
      </p>
      <div className="account-actions">
        <button
          className="account-submit"
          type="button"
          onClick={handleConfirm}
          disabled={phase === 'confirming'}
        >
          {phase === 'confirming' ? 'Confirmando…' : 'Confirmar e-mail'}
        </button>
      </div>
    </AccountLayout>
  )
}
