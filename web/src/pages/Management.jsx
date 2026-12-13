import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { fetchAdminAccess } from '../api/accounts.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import ManagementCategories from './ManagementCategories.jsx'

function VerificationMessage() {
  return (
    <p className="account-pending">
      <Link className="account-link" to="/account/verify-email">
        Ver instruções de confirmação
      </Link>
    </p>
  )
}

export default function Management() {
  const { status, user, verificationRequired, refresh } = useAuth()
  const { pathname } = useLocation()
  const showCategories = pathname.replace(/\/+$/, '') === '/management/categories'
  const [access, setAccess] = useState({ state: 'loading' })
  const [pending, setPending] = useState(false)
  const request = useRef(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  const check = useCallback(async () => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setAccess({ state: 'loading' })

    const result = await fetchAdminAccess({ signal: controller.signal })
    if (!mounted.current || controller.signal.aborted) return

    if (result.kind === 'allowed') {
      setAccess({ state: 'allowed' })
    } else if (result.kind === 'anonymous') {
      setAccess({ state: 'expired' })
    } else if (result.kind === 'denied') {
      setAccess({ state: 'denied' })
    } else if (result.kind === 'verification_required') {
      setAccess({ state: 'verification' })
    } else {
      setAccess({ state: 'unavailable' })
    }
  }, [])

  useEffect(() => {
    if (status === 'authenticated') check()
    return () => request.current?.abort()
  }, [status, check])

  useEffect(() => {
    if (access.state === 'expired') refresh({ quiet: true })
  }, [access.state, refresh])

  async function handleRetry() {
    if (pending) return
    setPending(true)
    if (status === 'authenticated') {
      await check()
    } else {
      await refresh()
    }
    if (mounted.current) setPending(false)
  }

  if (status === 'loading') {
    return (
      <AccountLayout title="Administração">
        <p className="account-pending" role="status">Verificando acesso…</p>
      </AccountLayout>
    )
  }

  if (status === 'unavailable') {
    return (
      <AccountLayout
        title="Administração"
        intro="Não foi possível falar com o serviço de autenticação."
      >
        <AuthAlert tone="error" autoFocus>
          A autenticação está indisponível no momento. Nenhum acesso foi concedido.
        </AuthAlert>
        <div className="account-actions">
          <button
            className="account-submit"
            type="button"
            onClick={handleRetry}
            disabled={pending}
          >
            {pending ? 'Tentando…' : 'Tentar de novo'}
          </button>
        </div>
      </AccountLayout>
    )
  }

  if (status === 'anonymous') {
    if (!verificationRequired) return <Navigate to="/account/login" replace />
    return (
      <AccountLayout
        title="Administração"
        intro="Confirme seu e-mail para continuar."
        footer={<p><Link className="account-link" to="/account">Minha conta</Link></p>}
      >
        <VerificationMessage />
      </AccountLayout>
    )
  }

  if (access.state === 'expired') {
    return (
      <AccountLayout
        title="Administração"
        intro="Sua sessão expirou."
        footer={(
          <p>
            <Link className="account-link" to="/account/login">Entrar novamente</Link>
          </p>
        )}
      >
        <p className="account-pending" role="status">
          Verificando sua sessão para continuar…
        </p>
      </AccountLayout>
    )
  }

  if (access.state === 'verification') {
    return (
      <AccountLayout
        title="Administração"
        intro="Confirme seu e-mail para continuar."
        footer={<p><Link className="account-link" to="/account">Minha conta</Link></p>}
      >
        <VerificationMessage />
      </AccountLayout>
    )
  }

  if (access.state === 'denied') {
    return (
      <AccountLayout
        title="Administração"
        intro="Acesso negado."
        footer={(
          <p>
            <Link className="account-link" to="/account">Minha conta</Link>
            {' · '}
            <Link className="account-link" to="/">Voltar ao catálogo</Link>
          </p>
        )}
      >
        <AuthAlert tone="error" autoFocus>
          Acesso negado: sua conta não tem autorização para o painel
          administrativo.
        </AuthAlert>
      </AccountLayout>
    )
  }

  if (access.state === 'unavailable') {
    return (
      <AccountLayout
        title="Administração"
        intro="Não foi possível confirmar o acesso administrativo."
        footer={<p><Link className="account-link" to="/account">Minha conta</Link></p>}
      >
        <AuthAlert tone="error" autoFocus>
          Não foi possível confirmar o acesso agora. Nenhuma permissão foi
          concedida. Verifique sua conexão e tente de novo.
        </AuthAlert>
        <div className="account-actions">
          <button
            className="account-submit"
            type="button"
            onClick={handleRetry}
            disabled={pending}
          >
            {pending ? 'Tentando…' : 'Tentar de novo'}
          </button>
        </div>
      </AccountLayout>
    )
  }

  if (access.state !== 'allowed') {
    return (
      <AccountLayout title="Administração">
        <p className="account-pending" role="status">
          Verificando acesso administrativo…
        </p>
      </AccountLayout>
    )
  }

  return (
    <AccountLayout
      title="Administração"
      intro="Área administrativa da Amante Picanha."
      wide
      footer={(
        <p>
          <Link className="account-link" to="/account">Minha conta</Link>
          {' · '}
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      )}
    >
      <div className="account-meta">
        <p><strong>{user?.display_name}</strong></p>
        {user?.display_name !== user?.email && <p>{user?.email}</p>}
      </div>
      <nav className="management-nav" aria-label="Seções administrativas">
        <Link
          className="account-link"
          to="/management"
          aria-current={showCategories ? undefined : 'page'}
        >
          Visão geral
        </Link>
        <Link
          className="account-link"
          to="/management/categories"
          aria-current={showCategories ? 'page' : undefined}
        >
          Categorias
        </Link>
      </nav>
      {showCategories && <ManagementCategories />}
    </AccountLayout>
  )
}
