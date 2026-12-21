import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { commonMessage } from '../auth/messages.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import GoogleLink from '../components/GoogleLink.jsx'

export default function AccountHome() {
  const {
    status,
    user,
    capabilities,
    verificationRequired,
    refresh,
    logout,
  } = useAuth()
  const navigate = useNavigate()
  const mounted = useRef(true)
  const request = useRef(null)
  const [pending, setPending] = useState(false)
  const [alert, setAlert] = useState('')

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  async function handleRetry() {
    setPending(true)
    await refresh()
    if (mounted.current) setPending(false)
  }

  async function handleLogout() {
    if (pending) return
    setPending(true)
    setAlert('')
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const result = await logout({ signal: controller.signal })
    if (!mounted.current) return

    if (result.kind === 'logged_out') {
      navigate('/', { replace: true })
      return
    }

    setAlert(
      result.kind === 'ambiguous'
        ? 'Não foi possível confirmar a saída. Verifique sua sessão e tente de novo.'
        : commonMessage(result, 'Não foi possível sair. Tente novamente.'),
    )
    setPending(false)
  }

  if (status === 'loading') {
    return (
      <AccountLayout title="Minha conta">
        <p className="account-pending" role="status">Carregando sua conta…</p>
      </AccountLayout>
    )
  }

  if (status === 'unavailable') {
    return (
      <AccountLayout
        title="Minha conta"
        intro="Não foi possível falar com o serviço de autenticação."
      >
        <AuthAlert tone="error" autoFocus>
          A autenticação está indisponível no momento. O catálogo continua disponível.
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={handleRetry} disabled={pending}>
            {pending ? 'Tentando…' : 'Tentar de novo'}
          </button>
        </div>
      </AccountLayout>
    )
  }

  if (status === 'anonymous') {
    return (
      <AccountLayout
        title="Minha conta"
        intro={verificationRequired
          ? 'Confirme seu e-mail para continuar.'
          : 'Entre para acessar sua conta.'}
        footer={(
          <p>
            <Link className="account-link" to="/account/login">Entrar</Link>
            {' · '}
            <Link className="account-link" to="/account/signup">Criar conta</Link>
          </p>
        )}
      >
        {verificationRequired && (
          <p className="account-pending">
            <Link className="account-link" to="/account/verify-email">Ver instruções de confirmação</Link>
          </p>
        )}
      </AccountLayout>
    )
  }

  return (
    <AccountLayout
      title="Minha conta"
      footer={<p><Link className="account-link" to="/">Voltar ao catálogo</Link></p>}
    >
      <AuthAlert tone="error" autoFocus>{alert}</AuthAlert>
      <div className="account-meta">
        <p><strong>{user?.display_name}</strong></p>
        {user?.display_name !== user?.email && <p>{user?.email}</p>}
        {capabilities?.can_access_admin && (
          <p>
            <Link className="account-link" to="/management">Painel administrativo</Link>
          </p>
        )}
      </div>
      <div className="account-links">
        <Link className="account-link" to="/account/customer">Dados para compra</Link>
        <Link className="account-link" to="/account/addresses">Meus endereços</Link>
        <Link className="account-link" to="/account/orders">Meus pedidos</Link>
      </div>
      <GoogleLink />
      <div className="account-actions">
        <button className="account-submit" type="button" onClick={handleLogout} disabled={pending}>
          {pending ? 'Saindo…' : 'Sair'}
        </button>
      </div>
    </AccountLayout>
  )
}
