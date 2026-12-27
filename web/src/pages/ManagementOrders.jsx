import { useEffect, useId, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import {
  cancelManagedOrder,
  fetchManagedOrder,
  fetchManagedOrders,
} from '../api/orders.js'
import { formatBRL } from '../lib/cart.js'
import { paymentReviewMessage } from '../lib/paymentMessages.js'
import { shippingProgressFromOrder } from '../lib/shippingProgress.js'
import AdminMelhorEnvioShipment from '../components/AdminMelhorEnvioShipment.jsx'
import AuthAlert from '../components/AuthAlert.jsx'

const PAGE_SIZE = 20
const STATUS_OPTIONS = [
  ['', 'Todos'],
  ['awaiting_payment', 'Aguardando pagamento'],
  ['paid', 'Pago'],
  ['expired', 'Expirado'],
  ['cancelled', 'Cancelado'],
]
const SHIPPING_OPTIONS = [
  ['', 'Todos'],
  ['not_started', 'Não iniciado'],
  ['cart', 'No carrinho'],
  ['purchased', 'Frete comprado'],
  ['label_generated', 'Etiqueta gerada'],
  ['partially_posted', 'Parcialmente enviado'],
  ['posted', 'Enviado'],
  ['delivered', 'Entregue'],
  ['attention', 'Atenção no envio'],
  ['review', 'Revisar envio'],
  ['not_shipped', 'Ainda não enviado (pago)'],
]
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

function optionLabels(options) {
  return (Array.isArray(options) ? options : []).map(option => (
    option.kind === 'single_choice'
      ? `${option.name}: ${option.choice_label}`
      : `${option.name}: ${option.text}`
  ))
}

export default function ManagementOrders() {
  const { refresh } = useAuth()
  const statusId = useId()
  const shippingId = useId()
  const fromId = useId()
  const toId = useId()
  const [filters, setFilters] = useState({
    status: '',
    shipping: '',
    from: '',
    to: '',
  })
  const [applied, setApplied] = useState({
    status: '',
    shipping: '',
    createdFrom: '',
    createdTo: '',
  })
  const [page, setPage] = useState(1)
  const [attempt, setAttempt] = useState(0)
  const [list, setList] = useState({
    phase: 'loading',
    results: [],
    count: 0,
    pages: 0,
    error: null,
  })
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState({
    phase: 'idle',
    order: null,
    error: null,
  })
  const [detailAttempt, setDetailAttempt] = useState(0)
  const [canceling, setCanceling] = useState(false)
  const [actionError, setActionError] = useState('')
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setList(current => ({ ...current, phase: 'loading', error: null }))
    fetchManagedOrders({
      page,
      pageSize: PAGE_SIZE,
      status: applied.status,
      shipping: applied.shipping,
      createdFrom: applied.createdFrom,
      createdTo: applied.createdTo,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'aborted') return
        if (result.kind === 'ok') {
          setList({
            phase: 'ready',
            results: result.results,
            count: result.count,
            pages: result.pages,
            error: null,
          })
          return
        }
        if (result.kind === 'anonymous') refresh({ quiet: true })
        setList({
          phase: 'error',
          results: [],
          count: 0,
          pages: 0,
          error: result,
        })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setList({
          phase: 'error',
          results: [],
          count: 0,
          pages: 0,
          error: { kind: 'network' },
        })
      },
    )
    return () => controller.abort()
  }, [page, applied, attempt, refresh])

  useEffect(() => {
    if (!selectedId) {
      setDetail({ phase: 'idle', order: null, error: null })
      return undefined
    }
    const controller = new AbortController()
    setDetail({ phase: 'loading', order: null, error: null })
    setActionError('')
    fetchManagedOrder(selectedId, { signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'aborted') return
        if (result.kind === 'ok') {
          setDetail({ phase: 'ready', order: result.order, error: null })
          return
        }
        if (result.kind === 'not_found') {
          setDetail({ phase: 'not_found', order: null, error: result })
          return
        }
        setDetail({ phase: 'error', order: null, error: result })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setDetail({
          phase: 'error',
          order: null,
          error: { kind: 'network' },
        })
      },
    )
    return () => controller.abort()
  }, [selectedId, detailAttempt])

  function applyFilters(event) {
    event.preventDefault()
    setPage(1)
    setApplied({
      status: filters.status,
      shipping: filters.shipping,
      createdFrom: filters.from.trim(),
      createdTo: filters.to.trim(),
    })
  }

  function applyPaidNotShipped() {
    setFilters(current => ({
      ...current,
      status: 'paid',
      shipping: 'not_shipped',
    }))
    setPage(1)
    setApplied({
      status: 'paid',
      shipping: 'not_shipped',
      createdFrom: filters.from.trim(),
      createdTo: filters.to.trim(),
    })
  }

  function clearFilters() {
    setFilters({ status: '', shipping: '', from: '', to: '' })
    setPage(1)
    setApplied({
      status: '',
      shipping: '',
      createdFrom: '',
      createdTo: '',
    })
  }

  async function handleCancel() {
    if (!detail.order || canceling) return
    setCanceling(true)
    setActionError('')
    let result
    try {
      result = await cancelManagedOrder(detail.order.order_id)
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setCanceling(false)
    if (result.kind === 'ok') {
      setDetail({ phase: 'ready', order: result.order, error: null })
      setAttempt(value => value + 1)
      return
    }
    if (result.kind === 'not_found') {
      setDetail({ phase: 'not_found', order: null, error: result })
      return
    }
    setActionError('Não foi possível cancelar o pedido. Tente novamente.')
    if (result.kind === 'anonymous') refresh({ quiet: true })
  }

  function handleOrderChange(nextOrder) {
    if (!mounted.current) return
    setDetail({ phase: 'ready', order: nextOrder, error: null })
    setActionError('')
    setAttempt(value => value + 1)
  }

  const detailSummary = detail.order && list.phase === 'ready'
    ? list.results.find(order => order.order_id === detail.order.order_id)
    : null
  const detailProgress = detail.order
    ? (detailSummary?.shipping_progress ?? shippingProgressFromOrder(detail.order))
    : null

  return (
    <section className="account-section admin-orders" aria-labelledby="orders-admin-title">
      <div className="account-toolbar">
        <h2 id="orders-admin-title">Pedidos</h2>
        {selectedId && (
          <button
            className="account-secondary"
            type="button"
            onClick={() => setSelectedId(null)}
          >
            Voltar à lista
          </button>
        )}
      </div>

      {selectedId ? (
        <>
          {detail.phase === 'loading' && (
            <p className="account-pending" role="status">Carregando pedido…</p>
          )}
          {detail.phase === 'not_found' && (
            <AuthAlert tone="error" autoFocus>
              Pedido não encontrado.{' '}
              <button
                className="account-inline"
                type="button"
                onClick={() => setDetailAttempt(value => value + 1)}
              >
                Tentar novamente
              </button>
            </AuthAlert>
          )}
          {detail.phase === 'error' && (
            <AuthAlert tone="error" autoFocus>
              Não foi possível carregar o pedido.{' '}
              <button
                className="account-inline"
                type="button"
                onClick={() => setDetailAttempt(value => value + 1)}
              >
                Tentar novamente
              </button>
            </AuthAlert>
          )}
          {detail.phase === 'ready' && detail.order && (
            <article className="order-admin-detail" aria-label={`Pedido ${detail.order.order_id}`}>
              <header className="order-detail-header">
                <div>
                  <p className="eyebrow">Pedido administrativo</p>
                  <h3>Pedido {detail.order.order_id}</h3>
                </div>
                <div className="order-detail-header__statuses">
                  <span className={`order-status order-status--${detail.order.status}`}>
                    {detail.order.status_label}
                  </span>
                  {detailProgress && (
                    <div className={`order-detail-shipping order-detail-shipping--${detailProgress.stage}`}>
                      <span className="order-detail-shipping__label">Envio</span>
                      <span className={`order-shipping-progress order-shipping-progress--${detailProgress.stage}`}>
                        {detailProgress.label}
                      </span>
                      {detailProgress.alert && (
                        <span className="order-shipping-progress__alert">
                          {detailProgress.alert}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </header>

              <div className="order-admin-snapshots">
                <section aria-label="Comprador">
                  <h4>Comprador</h4>
                  <p><strong>{detail.order.buyer.full_name || detail.order.buyer.legal_name}</strong></p>
                  <p>Documento: {detail.order.buyer.document}</p>
                  <p>Telefone: {detail.order.buyer.phone}</p>
                  {detail.order.buyer.trade_name && (
                    <p>Nome fantasia: {detail.order.buyer.trade_name}</p>
                  )}
                  {detail.order.buyer.responsible_name && (
                    <p>Responsável: {detail.order.buyer.responsible_name}</p>
                  )}
                </section>
                <section aria-label="Endereço de entrega">
                  <h4>Endereço de entrega</h4>
                  <address>
                    <p>{detail.order.delivery_address.label}</p>
                    <p>
                      {detail.order.delivery_address.street},{' '}
                      {detail.order.delivery_address.no_number
                        ? 's/n'
                        : detail.order.delivery_address.number}
                      {detail.order.delivery_address.complement
                        ? ` — ${detail.order.delivery_address.complement}`
                        : ''}
                    </p>
                    <p>
                      {detail.order.delivery_address.district} ·{' '}
                      {detail.order.delivery_address.city} -{' '}
                      {detail.order.delivery_address.state}
                    </p>
                    <p>CEP {detail.order.delivery_address.postal_code}</p>
                  </address>
                </section>
              </div>

              <section aria-labelledby="admin-order-items-title">
                <h4 id="admin-order-items-title">Itens e serviço contratado</h4>
                <p>
                  {detail.order.service.company_name} — {detail.order.service.service_name}{' '}
                  · {formatBRL(detail.order.service.custom_price)} ·{' '}
                  {detail.order.service.custom_delivery_time} dia(s)
                </p>
                <ul className="order-detail-items">
                  {detail.order.items.map(item => (
                    <li key={item.id}>
                      <div>
                        <strong>{item.name}</strong>
                        {item.variant_label && <span> — {item.variant_label}</span>}
                        {item.sku && <small>SKU {item.sku}</small>}
                        {optionLabels(item.options).length > 0 && (
                          <small>{optionLabels(item.options).join(' · ')}</small>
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
                        {item.quantity} × {formatBRL(item.unit_price)} ={' '}
                        {formatBRL(item.total_price)}
                      </span>
                    </li>
                  ))}
                </ul>
                <p>
                  Subtotal {formatBRL(detail.order.subtotal)} · Frete{' '}
                  {formatBRL(detail.order.shipping_amount)} · Total{' '}
                  <strong>{formatBRL(detail.order.total)}</strong>
                </p>
              </section>

              {detail.order.payment && (
                <section aria-label="Última tentativa de pagamento">
                  <h4>Pagamento</h4>
                  <p>
                    {detail.order.payment.method === 'pix' ? 'Pix' : 'Cartão de crédito'} ·{' '}
                    {detail.order.payment.status_label} · {detail.order.payment.installments}x ·{' '}
                    Total cobrado {formatBRL(detail.order.payment.total_amount)}
                    {detail.order.payment.failure_code && (
                      <> · Código {detail.order.payment.failure_code}</>
                    )}
                    {detail.order.payment.provider_order_id && (
                      <> · Pedido MP {detail.order.payment.provider_order_id}</>
                    )}
                  </p>
                  {detail.order.payment_review_required && (
                    <p className="account-pending">
                      <strong>Revisão financeira:</strong>{' '}
                      {paymentReviewMessage(detail.order.payment?.failure_code)}{' '}
                      Confira a cobrança no Mercado Pago pelo ID
                      {detail.order.payment?.provider_order_id
                        ? ` ${detail.order.payment.provider_order_id}`
                        : ' informado'} antes de agir. Não cobre novamente nem cancele automaticamente.
                    </p>
                  )}
                </section>
              )}

              <section aria-labelledby="admin-order-history-title">
                <h4 id="admin-order-history-title">Histórico</h4>
                <ol className="order-timeline">
                  {detail.order.timeline.map((event, index) => (
                    <li key={`${event.type}-${event.at}-${index}`}>
                      <strong>{TIMELINE_LABELS[event.type] ?? event.type}</strong>
                      <span>{formatDateTime(event.at)}</span>
                    </li>
                  ))}
                </ol>
                <p>
                  Criado em {formatDateTime(detail.order.created_at)} · Reserva até{' '}
                  {formatDateTime(detail.order.effective_expires_at || detail.order.reservation_expires_at)}
                  {detail.order.paid_at && <> · Pago em {formatDateTime(detail.order.paid_at)}</>}
                </p>
              </section>

              <AdminMelhorEnvioShipment
                order={detail.order}
                onOrderChange={handleOrderChange}
                onError={() => setActionError('')}
              />

              {actionError && (
                <AuthAlert tone="error" autoFocus>{actionError}</AuthAlert>
              )}
              {detail.order.status === 'awaiting_payment' && (
                <div className="account-actions">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={handleCancel}
                    disabled={canceling}
                  >
                    {canceling ? 'Cancelando…' : 'Cancelar pedido'}
                  </button>
                </div>
              )}
            </article>
          )}
        </>
      ) : (
        <>
          <form className="order-admin-filters" onSubmit={applyFilters}>
            <div>
              <label htmlFor={statusId}>Status</label>
              <select
                id={statusId}
                value={filters.status}
                onChange={event => setFilters(current => ({
                  ...current,
                  status: event.target.value,
                }))}
              >
                {STATUS_OPTIONS.map(([value, label]) => (
                  <option key={value || 'all'} value={value}>{label}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor={shippingId}>Andamento do envio</label>
              <select
                id={shippingId}
                value={filters.shipping}
                onChange={event => setFilters(current => ({
                  ...current,
                  shipping: event.target.value,
                }))}
              >
                {SHIPPING_OPTIONS.map(([value, label]) => (
                  <option key={value || 'all'} value={value}>{label}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor={fromId}>Criados a partir de</label>
              <input
                id={fromId}
                type="date"
                value={filters.from}
                onChange={event => setFilters(current => ({
                  ...current,
                  from: event.target.value,
                }))}
              />
            </div>
            <div>
              <label htmlFor={toId}>Criados até</label>
              <input
                id={toId}
                type="date"
                value={filters.to}
                onChange={event => setFilters(current => ({
                  ...current,
                  to: event.target.value,
                }))}
              />
            </div>
            <div className="account-actions">
              <button className="account-submit" type="submit">Filtrar</button>
              <button
                className="account-secondary"
                type="button"
                onClick={applyPaidNotShipped}
              >
                Pagos e ainda não enviados
              </button>
              <button
                className="account-secondary"
                type="button"
                onClick={clearFilters}
              >
                Limpar filtros
              </button>
            </div>
          </form>

          {list.phase === 'loading' && (
            <p className="account-pending" role="status">Carregando pedidos…</p>
          )}
          {list.phase === 'error' && (
            <AuthAlert tone="error" autoFocus>
              Não foi possível carregar os pedidos.{' '}
              <button
                className="account-inline"
                type="button"
                onClick={() => setAttempt(value => value + 1)}
              >
                Tentar novamente
              </button>
            </AuthAlert>
          )}
          {list.phase === 'ready' && list.results.length === 0 && (
            <p className="account-pending">Nenhum pedido encontrado.</p>
          )}
          {list.phase === 'ready' && list.results.length > 0 && (
            <ul className="orders-list orders-admin-list">
              {list.results.map(order => {
                const progress = order.shipping_progress
                return (
                  <li key={order.order_id} className="order-card order-admin-card">
                    <div className="order-admin-card__identity">
                      <h3>Pedido {order.order_id}</h3>
                      <p className="order-card-meta">
                        {order.item_count} {order.item_count === 1 ? 'item' : 'itens'}
                        {' · '}
                        Criado em {formatDateTime(order.created_at)}
                      </p>
                    </div>
                    <p className="order-card-total order-admin-card__fact">
                      <span className="order-admin-card__label">Total</span>
                      <strong>{formatBRL(order.total)}</strong>
                    </p>
                    <div className="order-admin-card__fact">
                      <span className="order-admin-card__label">Pagamento</span>
                      <span className={`order-status order-status--${order.status}`}>
                        {order.status_label}
                      </span>
                    </div>
                    <div className="order-admin-card__fact order-admin-card__shipping">
                      <span className="order-admin-card__label">Envio</span>
                      <span
                        className={`order-shipping-progress order-shipping-progress--${progress.stage}`}
                      >
                        {progress.label}
                      </span>
                      {progress.alert && (
                        <span className="order-shipping-progress__alert">
                          {progress.alert}
                        </span>
                      )}
                    </div>
                    <button
                      className="account-secondary order-admin-card__action"
                      type="button"
                      aria-label={`Ver detalhe do pedido ${order.order_id}`}
                      onClick={() => setSelectedId(order.order_id)}
                    >
                      Abrir detalhe
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
          {list.phase === 'ready' && list.results.length > 0 && (
            <div className="orders-pagination" role="navigation" aria-label="Paginação administrativa">
              <button
                className="account-secondary"
                type="button"
                disabled={page <= 1}
                onClick={() => setPage(current => Math.max(1, current - 1))}
              >
                Anterior
              </button>
              <span>
                Página {page} de {Math.max(1, list.pages)} · {list.count} pedido(s)
              </span>
              <button
                className="account-secondary"
                type="button"
                disabled={page >= list.pages}
                onClick={() => setPage(current => current + 1)}
              >
                Próxima
              </button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
