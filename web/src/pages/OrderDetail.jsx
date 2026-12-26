import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { cancelOrder, fetchOrder } from '../api/orders.js'
import { formatBRL } from '../lib/cart.js'
import { paymentMethodLabel, paymentReviewMessage } from '../lib/paymentMessages.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'
import OrderPayment from '../components/OrderPayment.jsx'

const TIMELINE_LABELS = {
  created: 'Pedido criado',
  paid: 'Pagamento confirmado',
  expired: 'Reserva expirada',
  cancelled: 'Pedido cancelado',
}

function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('pt-BR', {
    dateStyle: 'short',
    timeStyle: 'short',
  })
}

function itemOptionLabels(options) {
  return (Array.isArray(options) ? options : []).map(option => (
    option.kind === 'single_choice'
      ? `${option.name}: ${option.choice_label}`
      : `${option.name}: ${option.text}`
  ))
}

function OrderContent({
  order,
  onCancel,
  canceling,
  cancelError,
  paymentEnabled,
  onPaymentAvailabilityChange,
  onOrderRefresh,
  user,
}) {
  const buyer = order.buyer
  const address = order.delivery_address
  const buyerName = buyer.person_type === 'PF'
    ? buyer.full_name
    : buyer.legal_name
  return (
    <article className="order-detail" aria-labelledby="order-detail-title">
      <header className="order-detail-header">
        <div>
          <p className="eyebrow">Detalhe do pedido</p>
          <h2 id="order-detail-title">Pedido {order.order_id}</h2>
        </div>
        <span className={`order-status order-status--${order.status}`}>
          {order.status_label}
        </span>
      </header>

      {order.status === 'awaiting_payment' && !order.payment_review_required && (
        <AuthAlert tone="info">
          <strong>Pedido criado; ainda não pago.</strong>{' '}
          {paymentEnabled === false
            ? 'O pagamento ainda não está disponível. Nenhuma nova cobrança será iniciada por esta tela.'
            : paymentEnabled === true
              ? 'Escolha o meio de pagamento abaixo e confirme o total antes de pagar.'
              : paymentEnabled === 'unknown'
                ? order.payment
                  ? 'Não foi possível confirmar a disponibilidade do pagamento agora. Consulte o estado da cobrança antes de tentar novamente.'
                  : 'Não foi possível verificar os meios de pagamento agora. Recarregue ou tente novamente antes de concluir.'
                : 'Verificando os meios de pagamento disponíveis.'}
        </AuthAlert>
      )}
      {order.status === 'awaiting_payment' && order.payment_review_required && (
        <AuthAlert tone="info">
          <strong>Pagamento em revisão.</strong>{' '}
          {paymentReviewMessage(order.payment?.failure_code)}
        </AuthAlert>
      )}
      {order.status === 'paid' && (
        <div className="payment-outcome payment-outcome--success" role="status">
          <span className="payment-outcome-icon" aria-hidden="true">✓</span>
          <h3>Pagamento confirmado.</h3>
          <p>Este pedido foi pago.</p>
        </div>
      )}
      {order.status === 'expired' && (
        <AuthAlert tone="error">
          A reserva deste pedido expirou. Os itens voltaram a ficar disponíveis.
        </AuthAlert>
      )}
      {order.status === 'cancelled' && (
        <AuthAlert tone="info">
          Este pedido foi cancelado e não será cobrado.
        </AuthAlert>
      )}

      <section className="order-detail-totals" aria-label="Valores do pedido">
        <p><span>Subtotal</span><strong>{formatBRL(order.subtotal)}</strong></p>
        <p>
          <span>Frete</span>
          <strong>{formatBRL(order.shipping_amount)}</strong>
        </p>
        <p><span>Total</span><strong>{formatBRL(order.total)}</strong></p>
      </section>

      {order.status !== 'awaiting_payment' && order.payment && (
        <section className="order-detail-section" aria-labelledby="order-payment-title">
          <h3 id="order-payment-title">Pagamento</h3>
          <div className="order-detail-totals">
            <p>
              <span>Forma</span>
              <strong>{paymentMethodLabel(order.payment)}</strong>
            </p>
            {order.payment.installments > 1 && (
              <p>
                <span>Parcelas</span>
                <strong>
                  {order.payment.installments}x de {formatBRL(order.payment.installment_amount)}
                </strong>
              </p>
            )}
            <p>
              <span>Status</span>
              <strong>{order.payment.status_label}</strong>
            </p>
            <p>
              <span>Total cobrado</span>
              <strong>{formatBRL(order.payment.total_amount)}</strong>
            </p>
          </div>
        </section>
      )}

      {order.status === 'awaiting_payment' && (
        <OrderPayment
          order={order}
          user={user}
          onOrderRefresh={onOrderRefresh}
          onAvailabilityChange={onPaymentAvailabilityChange}
        />
      )}

      <section className="order-detail-section" aria-labelledby="order-items-title">
        <h3 id="order-items-title">Itens</h3>
        <ul className="order-detail-items">
          {order.items.map(item => {
            const labels = itemOptionLabels(item.options)
            return (
              <li key={item.id}>
                <div>
                  <strong>{item.name}</strong>
                  {item.variant_label && <span> — {item.variant_label}</span>}
                  {item.sku && <small>SKU {item.sku}</small>}
                  {labels.length > 0 && (
                    <small>{labels.join(' · ')}</small>
                  )}
                  {item.components.length > 0 && (
                    <ul className="order-detail-components">
                      {item.components.map(component => (
                        <li key={`${item.id}-${component.variant_id}`}>
                          {component.product_name} ({component.sku}) —{' '}
                          {component.quantity} un. por kit
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <span>
                  {item.quantity} × {formatBRL(item.unit_price)}
                  {' = '}
                  <strong>{formatBRL(item.total_price)}</strong>
                </span>
              </li>
            )
          })}
        </ul>
      </section>

      <section className="order-detail-section" aria-labelledby="order-delivery-title">
        <h3 id="order-delivery-title">Entrega</h3>
        <p className="order-detail-recipient">
          {buyerName} · {buyer.phone}
        </p>
        <address className="order-detail-address">
          {address.label && <strong>{address.label}</strong>}
          <span>
            {address.street}, {address.no_number ? 's/n' : address.number}
            {address.complement ? ` — ${address.complement}` : ''}
          </span>
          <span>
            {address.district} · {address.city} - {address.state}
          </span>
          <span>CEP {address.postal_code}</span>
        </address>
      </section>

      <section className="order-detail-section" aria-labelledby="order-service-title">
        <h3 id="order-service-title">Frete contratado</h3>
        <p>
          {order.service.company_name} — {order.service.service_name}
        </p>
        <p className="order-detail-meta">
          {formatBRL(order.service.custom_price)} · Prazo estimado:{' '}
          {order.service.custom_delivery_time} dia(s)
        </p>
      </section>

      <section className="order-detail-section" aria-labelledby="order-history-title">
        <h3 id="order-history-title">Histórico</h3>
        <ol className="order-timeline">
          {order.timeline.map((event, index) => (
            <li key={`${event.type}-${event.at}-${index}`}>
              <strong>{TIMELINE_LABELS[event.type] ?? event.type}</strong>
              <span>{formatDateTime(event.at)}</span>
            </li>
          ))}
        </ol>
        {order.status === 'awaiting_payment' && (
          <p className="order-detail-meta">
            Reserva válida até{' '}
            {formatDateTime(order.effective_expires_at || order.reservation_expires_at)}.
          </p>
        )}
      </section>

      {cancelError && (
        <AuthAlert tone="error" autoFocus>
          {cancelError}
        </AuthAlert>
      )}
      <div className="account-actions">
        {order.status === 'awaiting_payment' && (
          <button
            className="account-secondary"
            type="button"
            onClick={onCancel}
            disabled={canceling}
          >
            {canceling ? 'Cancelando…' : 'Cancelar pedido'}
          </button>
        )}
        <Link className="account-link" to="/account/orders">
          Voltar a Meus pedidos
        </Link>
      </div>
    </article>
  )
}

export default function OrderDetail() {
  const { orderId } = useParams()
  const { status, user, verificationRequired } = useAuth()
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState({
    phase: 'loading',
    order: null,
    kind: null,
  })
  const [canceling, setCanceling] = useState(false)
  const [cancelError, setCancelError] = useState('')
  const [paymentEnabled, setPaymentEnabled] = useState(null)
  const mounted = useRef(true)
  const previousPaymentSucceeded = useRef(false)
  const paymentSucceeded = Boolean(
    state.order
    && (
      state.order.status === 'paid'
      || state.order.payment?.status === 'approved'
      || state.order.payment_review_required
    ),
  )

  useEffect(() => {
    if (paymentSucceeded && !previousPaymentSucceeded.current) {
      window.scrollTo({ top: 0 })
    }
    previousPaymentSucceeded.current = paymentSucceeded
  }, [paymentSucceeded])

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const handlePaymentAvailability = useCallback(value => {
    if (mounted.current) setPaymentEnabled(value)
  }, [])

  const reloadOrder = useCallback(async () => {
    try {
      const result = await fetchOrder(orderId)
      if (!mounted.current || result.kind === 'aborted') return null
      if (result.kind === 'ok') {
        setState({ phase: 'ready', order: result.order, kind: null })
        return result.order
      }
    } catch {
      // Keep the visible order; polling will try again.
    }
    return null
  }, [orderId])

  useEffect(() => {
    if (status !== 'authenticated' || !user?.id) return undefined
    const controller = new AbortController()
    setState({ phase: 'loading', order: null, kind: null })
    setCancelError('')
    setPaymentEnabled(null)
    fetchOrder(orderId, { signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'aborted') return
        if (result.kind === 'ok') {
          setState({ phase: 'ready', order: result.order, kind: null })
          return
        }
        if (result.kind === 'not_found') {
          setState({ phase: 'not_found', order: null, kind: 'not_found' })
          return
        }
        setState({
          phase: 'error',
          order: null,
          kind: result.kind ?? 'error',
        })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setState({ phase: 'error', order: null, kind: 'network' })
      },
    )
    return () => controller.abort()
  }, [status, user?.id, orderId, attempt])

  async function handleCancel() {
    if (canceling) return
    setCanceling(true)
    setCancelError('')
    const controller = new AbortController()
    let result
    try {
      result = await cancelOrder(orderId, { signal: controller.signal })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setCanceling(false)
    if (result.kind === 'ok') {
      setState({ phase: 'ready', order: result.order, kind: null })
      return
    }
    if (result.kind === 'not_found') {
      setState({ phase: 'not_found', order: null, kind: 'not_found' })
      return
    }
    if (result.kind === 'anonymous') {
      setCancelError('Sua sessão expirou. Entre novamente para cancelar o pedido.')
      return
    }
    setCancelError('Não foi possível cancelar o pedido. Tente novamente.')
  }

  if (status === 'loading') {
    return (
      <AccountLayout title="Detalhe do pedido">
        <p className="account-pending" role="status">Carregando sua conta…</p>
      </AccountLayout>
    )
  }

  if (status === 'anonymous') {
    return (
      <AccountLayout
        title="Detalhe do pedido"
        intro={verificationRequired
          ? 'Confirme seu e-mail para continuar.'
          : 'Entre para ver este pedido.'}
        footer={(
          <p><Link className="account-link" to="/account/orders">Meus pedidos</Link></p>
        )}
      >
        <p className="account-pending">
          {verificationRequired ? (
            <Link className="account-link" to="/account/verify-email">
              Ver instruções de confirmação
            </Link>
          ) : (
            <Link className="account-link" to="/account/login">Entrar</Link>
          )}
        </p>
      </AccountLayout>
    )
  }

  return (
    <AccountLayout
      title="Detalhe do pedido"
      wide
      footer={(
        <p>
          <Link className="account-link" to="/account/orders">Meus pedidos</Link>
          {' · '}
          <Link className="account-link" to="/account">Minha conta</Link>
        </p>
      )}
    >
      {state.phase === 'loading' && (
        <p className="account-pending" role="status">Carregando pedido…</p>
      )}
      {state.phase === 'not_found' && (
        <AuthAlert tone="error" autoFocus>
          Pedido não encontrado.{' '}
          <Link className="account-link" to="/account/orders">
            Voltar a Meus pedidos
          </Link>
        </AuthAlert>
      )}
      {state.phase === 'error' && (
        <AuthAlert tone="error" autoFocus>
          {state.kind === 'verification_required'
            ? 'Confirme seu e-mail para ver este pedido. '
            : state.kind === 'inactive'
              ? 'Esta conta está inativa. '
              : 'Não foi possível carregar este pedido. '}
          {state.kind === 'verification_required' ? (
            <Link className="account-link" to="/account/verify-email">
              Ver instruções de confirmação
            </Link>
          ) : (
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
      {state.phase === 'ready' && state.order && (
        <OrderContent
          order={state.order}
          canceling={canceling}
          cancelError={cancelError}
          onCancel={handleCancel}
          paymentEnabled={paymentEnabled}
          onPaymentAvailabilityChange={handlePaymentAvailability}
          onOrderRefresh={reloadOrder}
          user={user}
        />
      )}
    </AccountLayout>
  )
}
