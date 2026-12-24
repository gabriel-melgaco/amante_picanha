import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { fetchAdminAccess } from '../api/accounts.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AdminLayout from '../components/AdminLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import ManagementCategories from './ManagementCategories.jsx'
import ManagementListings from './ManagementListings.jsx'
import ManagementProducts from './ManagementProducts.jsx'
import ManagementShipping from './ManagementShipping.jsx'
import ManagementOrders from './ManagementOrders.jsx'
import ManagementPayments from './ManagementPayments.jsx'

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
  const {
    status,
    user,
    capabilities,
    verificationRequired,
    refresh,
  } = useAuth()
  const { pathname } = useLocation()
  const normalizedPath = pathname.replace(/\/+$/, '')
  const showCategories = normalizedPath === '/management/categories'
  const showProducts = normalizedPath === '/management/products'
  const showListings = normalizedPath === '/management/listings'
  const showShipping = normalizedPath === '/management/shipping'
  const showOrders = normalizedPath === '/management/orders'
  const showPayments = normalizedPath === '/management/payments'
  const [access, setAccess] = useState({ state: 'loading', key: null })
  const [attempt, setAttempt] = useState(0)
  const [pending, setPending] = useState(false)
  const request = useRef(null)
  const mounted = useRef(true)

  const ownerId = status === 'authenticated' ? user?.id ?? null : null
  const canAccessAdmin = (
    status === 'authenticated'
    && capabilities?.can_access_admin === true
  )
  const accessKey = status === 'authenticated'
    ? `${ownerId}:${canAccessAdmin}`
    : status
  const currentAccess = access.key === accessKey ? access.state : 'loading'

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (status !== 'authenticated') return undefined

    const controller = new AbortController()
    const key = accessKey
    request.current?.abort()
    request.current = controller
    setAccess({ state: 'loading', key })

    fetchAdminAccess({ signal: controller.signal }).then(
      result => {
        if (
          !mounted.current
          || controller.signal.aborted
          || request.current !== controller
        ) return

        let state = 'unavailable'
        if (result.kind === 'allowed') state = 'allowed'
        else if (result.kind === 'anonymous') state = 'expired'
        else if (result.kind === 'denied') state = 'denied'
        else if (result.kind === 'verification_required') state = 'verification'
        setAccess({ state, key })
      },
      () => {
        if (
          !mounted.current
          || controller.signal.aborted
          || request.current !== controller
        ) return
        setAccess({ state: 'unavailable', key })
      },
    )

    return () => controller.abort()
  }, [status, accessKey, attempt])

  useEffect(() => {
    if (currentAccess === 'expired') refresh({ quiet: true })
  }, [currentAccess, refresh])

  async function handleRetry() {
    if (pending) return
    if (status === 'authenticated') {
      setAttempt(value => value + 1)
      return
    }
    setPending(true)
    await refresh()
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

  if (currentAccess === 'expired') {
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

  if (currentAccess === 'verification') {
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

  if (currentAccess === 'denied') {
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

  if (currentAccess === 'unavailable') {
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

  if (currentAccess !== 'allowed') {
    return (
      <AccountLayout title="Administração">
        <p className="account-pending" role="status">
          Verificando acesso administrativo…
        </p>
      </AccountLayout>
    )
  }

  return (
    <AdminLayout
      user={user}
      section={
        showCategories
          ? 'categories'
          : showProducts
            ? 'products'
            : showListings
              ? 'listings'
              : showShipping
                ? 'shipping'
                : showOrders
                  ? 'orders'
                  : showPayments
                    ? 'payments'
                    : 'overview'
      }
    >
      {showCategories ? (
        // key: a new authorization context must never reuse the previous private state.
        <ManagementCategories key={accessKey} />
      ) : showProducts ? (
        <ManagementProducts key={accessKey} />
      ) : showListings ? (
        <ManagementListings key={accessKey} />
      ) : showShipping ? (
        <ManagementShipping key={accessKey} />
      ) : showOrders ? (
        <ManagementOrders key={accessKey} />
      ) : showPayments ? (
        <ManagementPayments key={accessKey} />
      ) : (
        <section className="admin-overview" aria-labelledby="admin-overview-title">
          <p className="eyebrow">Painel administrativo</p>
          <h2 id="admin-overview-title">Visão geral</h2>
          <p>
            Administre a árvore de categorias e o cadastro de produtos com
            variantes e saldo individual. Criar um produto não o publica nem o
            torna comprável.
          </p>
          <div className="account-actions">
            <Link className="account-submit account-submit--link" to="/management/categories">
              Gerenciar categorias
            </Link>
            <Link className="account-submit account-submit--link" to="/management/products">
              Gerenciar produtos
            </Link>
            <Link className="account-submit account-submit--link" to="/management/listings">
              Gerenciar anúncios
            </Link>
            <Link className="account-submit account-submit--link" to="/management/orders">
              Gerenciar pedidos
            </Link>
            <Link className="account-submit account-submit--link" to="/management/payments">
              Gerenciar pagamentos
            </Link>
          </div>
        </section>
      )}
    </AdminLayout>
  )
}
