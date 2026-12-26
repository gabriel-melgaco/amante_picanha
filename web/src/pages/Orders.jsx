import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { fetchOrders } from '../api/orders.js'
import { formatBRL } from '../lib/cart.js'
import { paymentMethodLabel } from '../lib/paymentMessages.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'

const PAGE_SIZE = 10

function formatDateTime(value) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('pt-BR', {
    dateStyle: 'short',
    timeStyle: 'short',
  })
}

function authMessage(error) {
  if (error?.kind === 'verification_required') {
    return 'Confirme seu e-mail para ver seus pedidos.'
  }
  if (error?.kind === 'inactive') {
    return 'Esta conta está inativa. Não é possível acessar os pedidos.'
  }
  if (error?.kind === 'anonymous') {
    return 'Sua sessão expirou. Entre novamente para ver seus pedidos.'
  }
  return 'Não foi possível carregar seus pedidos.'
}

export default function Orders() {
  const { status, user, verificationRequired, refresh } = useAuth()
  const [page, setPage] = useState(1)
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState({
    phase: 'loading',
    results: [],
    count: 0,
    pages: 0,
    error: null,
  })
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    if (status !== 'authenticated' || !user?.id) return undefined
    const controller = new AbortController()
    setState(current => ({ ...current, phase: 'loading', error: null }))
    fetchOrders({ page, pageSize: PAGE_SIZE, signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'aborted') return
        if (result.kind === 'ok') {
          setState({
            phase: 'ready',
            results: result.results,
            count: result.count,
            pages: result.pages,
            error: null,
          })
          return
        }
        setState({
          phase: 'error',
          results: [],
          count: 0,
          pages: 0,
          error: result,
        })
        if (result.kind === 'anonymous') refresh({ quiet: true })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setState({
          phase: 'error',
          results: [],
          count: 0,
          pages: 0,
          error: { kind: 'network' },
        })
      },
    )
    return () => controller.abort()
  }, [status, user?.id, page, attempt, refresh])

  if (status === 'loading') {
    return (
      <AccountLayout title="Meus pedidos">
        <p className="account-pending" role="status">Carregando sua conta…</p>
      </AccountLayout>
    )
  }

  if (status === 'unavailable') {
    return (
      <AccountLayout title="Meus pedidos">
        <AuthAlert tone="error" autoFocus>
          A autenticação está indisponível no momento.
        </AuthAlert>
      </AccountLayout>
    )
  }

  if (status === 'anonymous') {
    return (
      <AccountLayout
        title="Meus pedidos"
        intro={verificationRequired
          ? 'Confirme seu e-mail para continuar.'
          : 'Entre para ver seus pedidos.'}
        footer={(
          <p><Link className="account-link" to="/account">Minha conta</Link></p>
        )}
      >
        <p className="account-pending">
          {verificationRequired ? (
            <Link className="account-link" to="/account/verify-email">
              Ver instruções de confirmação
            </Link>
          ) : (
            <>
              <Link className="account-link" to="/account/login">Entrar</Link>
              {' · '}
              <Link className="account-link" to="/account/signup">Criar conta</Link>
            </>
          )}
        </p>
      </AccountLayout>
    )
  }

  return (
    <AccountLayout
      title="Meus pedidos"
      intro="Acompanhe os pedidos criados na sua conta e o estado de cada pagamento."
      wide
      footer={(
        <p>
          <Link className="account-link" to="/account">Minha conta</Link>
          {' · '}
          <Link className="account-link" to="/">Catálogo</Link>
        </p>
      )}
    >
      {state.phase === 'loading' && (
        <p className="account-pending" role="status">Carregando pedidos…</p>
      )}
      {state.phase === 'error' && (
        <AuthAlert tone="error" autoFocus>
          {authMessage(state.error)}{' '}
          {state.error?.kind === 'verification_required' && (
            <Link className="account-link" to="/account/verify-email">
              Ver instruções de confirmação
            </Link>
          )}
          {state.error?.kind === 'anonymous' && (
            <Link className="account-link" to="/account/login">Entrar</Link>
          )}
          {state.error?.kind !== 'verification_required'
            && state.error?.kind !== 'anonymous' && (
              <button
                className="account-inline"
                type="button"
                onClick={() => setAttempt(value => value + 1)}
              >
                Tentar novamente
              </button>
            )}
        </AuthAlert>
      )}
      {state.phase === 'ready' && state.results.length === 0 && (
        <p className="account-pending">
          Você ainda não tem pedidos.{' '}
          <Link className="account-link" to="/">Ir ao catálogo</Link>
        </p>
      )}
      {state.phase === 'ready' && state.results.length > 0 && (
        <>
          <ul className="orders-list">
            {state.results.map(order => (
              <li key={order.order_id} className="order-card">
                <header className="order-card-header">
                  <h2>Pedido {order.order_id.slice(0, 8)}</h2>
                  <span className={`order-status order-status--${order.status}`}>
                    {order.status_label}
                  </span>
                </header>
                <p className="order-card-total">
                  Total <strong>{formatBRL(order.total)}</strong>
                </p>
                <p className="order-card-meta">
                  {order.item_count} {order.item_count === 1 ? 'item' : 'itens'}
                  {' · '}
                  Criado em {formatDateTime(order.created_at)}
                </p>
                <p className="order-card-meta order-card-payment">
                  Pagamento:{' '}
                  {order.payment ? (
                    <>
                      <strong>{paymentMethodLabel(order.payment)}</strong>
                      {' · '}
                      {order.payment.status_label}
                    </>
                  ) : (
                    order.status === 'awaiting_payment'
                      ? 'ainda não iniciado'
                      : 'sem pagamento registrado'
                  )}
                </p>
                <Link
                  className="account-link"
                  to={`/account/orders/${order.order_id}`}
                  aria-label={`Ver detalhe do pedido ${order.order_id}`}
                >
                  Ver detalhe
                </Link>
              </li>
            ))}
          </ul>
          {state.pages > 1 && (
            <div className="orders-pagination" role="navigation" aria-label="Paginação dos pedidos">
              <button
                className="account-secondary"
                type="button"
                disabled={page <= 1}
                onClick={() => setPage(current => Math.max(1, current - 1))}
              >
                Anterior
              </button>
              <span>Página {page} de {state.pages}</span>
              <button
                className="account-secondary"
                type="button"
                disabled={page >= state.pages}
                onClick={() => setPage(current => current + 1)}
              >
                Próxima
              </button>
            </div>
          )}
        </>
      )}
    </AccountLayout>
  )
}
