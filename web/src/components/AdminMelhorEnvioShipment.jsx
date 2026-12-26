import { useEffect, useId, useRef, useState } from 'react'
import {
  addManagedOrderToMelhorEnvioCart,
  discardManagedOrderMelhorEnvioUncertain,
  generateManagedOrderMelhorEnvioLabel,
  printManagedOrderMelhorEnvioLabel,
  purchaseManagedOrderMelhorEnvio,
  syncManagedOrderMelhorEnvio,
} from '../api/orders.js'
import { formatBRL, priceCents } from '../lib/cart.js'
import AuthAlert from './AuthAlert.jsx'

const BLOCKED_MESSAGES = {
  order_not_paid: 'Disponível após a confirmação do pagamento.',
  connection_unavailable: 'Conecte uma conta do Melhor Envio para habilitar o envio.',
  scope_reauthorization_required: 'Reautorize a conta do Melhor Envio para habilitar o envio.',
  cart_uncertain: 'Confira o carrinho no Melhor Envio antes de liberar uma nova tentativa.',
  purchase_uncertain: 'A compra do frete está incerta. Atualize o status antes de tentar novamente.',
  generate_uncertain: 'A geração da etiqueta está incerta. Atualize o status antes de tentar novamente.',
  shipment_unavailable: 'O envio não está disponível para este pedido no momento.',
  origin_incomplete: 'Complete os dados de origem para habilitar o envio.',
  no_shipment: 'Nenhum envio iniciado para este pedido.',
}

const SHIPMENT_STATUS_MESSAGES = {
  cart_uncertain: 'Confira o carrinho no Melhor Envio antes de liberar uma nova tentativa.',
  purchase_uncertain: 'A compra do frete está incerta. Atualize o status antes de tentar novamente.',
  generate_uncertain: 'A geração da etiqueta está incerta. Atualize o status antes de tentar novamente.',
}

const ACTION_ERROR_MESSAGES = {
  anonymous: 'Sua sessão expirou. Entre novamente para continuar.',
  denied: 'Acesso administrativo negado.',
  forbidden: 'Acesso administrativo negado.',
  verification_required: 'Confirme seu e-mail para continuar.',
  inactive: 'Sua conta está inativa.',
  csrf: 'A sessão de segurança expirou. Recarregue a página e tente de novo.',
  network: 'Não foi possível conectar ao Melhor Envio. Tente novamente.',
  timeout: 'O Melhor Envio demorou para responder. Tente novamente.',
  provider_timeout: 'O Melhor Envio demorou para responder. Tente novamente.',
  provider_unavailable: 'O Melhor Envio está indisponível no momento. Tente novamente.',
  provider_invalid_response: 'O Melhor Envio retornou uma resposta inválida.',
  provider_network: 'Não foi possível conectar ao Melhor Envio. Tente novamente.',
  invalid_response: 'O Melhor Envio retornou uma resposta inválida.',
  rate_limited: 'O Melhor Envio limitou as requisições. Tente novamente em instantes.',
  disabled: 'A integração com o Melhor Envio está desativada.',
  not_configured: 'A integração com o Melhor Envio não está configurada no servidor.',
  not_connected: 'Nenhuma conta do Melhor Envio está conectada.',
  already_connected: 'Já existe uma conta do Melhor Envio conectada.',
  reauthorization_required: 'É necessário reautorizar a conta no Melhor Envio.',
  order_not_paid: 'O envio fica disponível após a confirmação do pagamento.',
  order_paid: 'O pedido já está pago.',
  amount_unavailable: 'Não foi possível confirmar o valor do pedido.',
  origin_incomplete: 'Complete os dados de origem do envio antes de continuar.',
  state_register_required: 'Informe a inscrição estadual na origem de envio.',
  service_not_found: 'O serviço de frete contratado não está disponível no Melhor Envio.',
  service_unavailable: 'O serviço de frete contratado está indisponível no Melhor Envio.',
  cart_already_exists: 'Já existe um carrinho para este pedido. Atualize o status.',
  cart_uncertain: 'Há uma tentativa de carrinho incerta. Confira o carrinho no Melhor Envio antes de liberar uma nova tentativa.',
  cart_not_found: 'Carrinho do Melhor Envio não encontrado. Atualize o status.',
  volume_mapping_unavailable: 'Não foi possível mapear os volumes do envio.',
  purchase_not_ready: 'O envio ainda não está pronto para compra. Atualize o status.',
  purchase_uncertain: 'A compra do frete está incerta. Atualize o status antes de tentar novamente.',
  generate_not_ready: 'A etiqueta ainda não está pronta para geração. Atualize o status.',
  generate_uncertain: 'A geração da etiqueta está incerta. Atualize o status antes de tentar novamente.',
  generate_failed: 'Não foi possível gerar a etiqueta. Tente novamente.',
  print_not_ready: 'A etiqueta ainda não está pronta para impressão.',
  status_invalid: 'O status do envio não pôde ser atualizado.',
  validation: 'Verifique os dados informados e tente novamente.',
  invalid: 'Não foi possível concluir a operação.',
  not_found: 'Pedido não encontrado. Atualize a página.',
  conflict: 'Os dados do pedido mudaram. Atualize o status e tente novamente.',
  version_conflict: 'Os dados do envio mudaram. Atualize o status e tente novamente.',
  operation_conflict: 'Já existe uma operação em andamento para este pedido.',
  operation_in_progress: 'Já existe uma operação em andamento para este pedido. Aguarde e tente novamente.',
  review_required: 'O pagamento está em revisão. Resolva a revisão antes de enviar.',
  profile_required: 'Complete seu perfil para continuar.',
  profile_incomplete: 'Complete seus dados de perfil para continuar.',
  address_incomplete: 'Complete o endereço de entrega para continuar.',
  too_large: 'A requisição é muito grande.',
  server: 'O serviço está temporariamente indisponível. Tente novamente.',
}

const SHIPMENT_ERROR_MESSAGES = {
  melhor_envio_provider_timeout: 'O Melhor Envio demorou para responder. Tente novamente.',
  melhor_envio_provider_network: 'Não foi possível conectar ao Melhor Envio. Tente novamente.',
  melhor_envio_provider_unavailable: 'O Melhor Envio está indisponível no momento. Tente novamente.',
  melhor_envio_provider_server_error: 'O Melhor Envio retornou um erro interno. Atualize o status antes de tentar novamente.',
  melhor_envio_invalid_response: 'O Melhor Envio retornou uma resposta inválida.',
  melhor_envio_rate_limited: 'O Melhor Envio limitou as requisições. Tente novamente em instantes.',
  melhor_envio_reauthorization_required: 'É necessário reautorizar a conta no Melhor Envio.',
  melhor_envio_service_not_found: 'O serviço de frete não está disponível no Melhor Envio.',
  melhor_envio_service_unavailable: 'O serviço de frete está indisponível no Melhor Envio.',
  melhor_envio_origin_incomplete: 'Complete os dados de origem do envio.',
  melhor_envio_state_register_required: 'Informe a inscrição estadual na origem de envio.',
  melhor_envio_cart_uncertain: 'A tentativa de carrinho ficou incerta.',
  melhor_envio_purchase_uncertain: 'A compra do frete ficou incerta.',
  melhor_envio_generate_uncertain: 'A geração da etiqueta ficou incerta.',
  melhor_envio_generate_failed: 'O Melhor Envio recusou a geração da etiqueta.',
  melhor_envio_generate_not_ready: 'A etiqueta ainda não está pronta para geração.',
  melhor_envio_purchase_not_ready: 'O envio ainda não está pronto para compra.',
  melhor_envio_cart_already_exists: 'Já existe um carrinho para este pedido.',
  melhor_envio_volume_mapping_unavailable: 'Não foi possível mapear os volumes do envio.',
}

function safeHttpUrl(value) {
  if (
    typeof value !== 'string'
    || value.length === 0
    || value.length > 2000
    || /\s/.test(value)
  ) {
    return null
  }
  try {
    const parsed = new URL(value)
    if (
      !['http:', 'https:'].includes(parsed.protocol)
      || !parsed.hostname
      || parsed.username
      || parsed.password
    ) {
      return null
    }
    return value
  } catch {
    return null
  }
}

function formatMoney(value) {
  if (typeof value !== 'string' || !/^(?:0|[1-9][0-9]{0,9})\.[0-9]{2}$/.test(value)) {
    return '—'
  }
  return formatBRL(value)
}

function cartTotalLabel(shipments) {
  let cents = 0
  for (const shipment of shipments) {
    const value = shipment?.cart_price
    if (typeof value === 'string' && /^(?:0|[1-9][0-9]{0,9})\.[0-9]{2}$/.test(value)) {
      cents += priceCents(value)
    }
  }
  return formatBRL((cents / 100).toFixed(2))
}

function sumMoneyLabel(shipments, field) {
  let cents = 0
  let found = false
  for (const shipment of shipments) {
    const value = shipment?.[field]
    if (typeof value === 'string' && /^(?:0|[1-9][0-9]{0,9})\.[0-9]{2}$/.test(value)) {
      cents += priceCents(value)
      found = true
    }
  }
  return found ? formatBRL((cents / 100).toFixed(2)) : '—'
}

function actionErrorMessage(result) {
  const kind = typeof result?.kind === 'string' ? result.kind : ''
  const code = typeof result?.code === 'string' ? result.code : ''
  return (
    ACTION_ERROR_MESSAGES[kind]
    || ACTION_ERROR_MESSAGES[code]
    || 'Não foi possível concluir a ação no Melhor Envio. Tente novamente.'
  )
}

function shipmentErrorMessage(code) {
  return (
    SHIPMENT_ERROR_MESSAGES[code]
    || 'Não foi possível concluir a etapa do envio. Tente novamente.'
  )
}

function blockedMessage(code) {
  if (!code) return ''
  return BLOCKED_MESSAGES[code] || 'O envio está indisponível no momento.'
}

export default function AdminMelhorEnvioShipment({
  order,
  onOrderChange,
  onError,
}) {
  const titleId = useId()
  const invoiceId = useId()
  const mounted = useRef(true)
  const pendingRef = useRef(false)
  const [invoiceKey, setInvoiceKey] = useState('')
  const [invoiceError, setInvoiceError] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(null)
  const [confirmingPurchase, setConfirmingPurchase] = useState(false)
  const [confirmingDiscard, setConfirmingDiscard] = useState(false)
  const [discardConfirmed, setDiscardConfirmed] = useState(false)
  const [printUrl, setPrintUrl] = useState(null)

  const orderId = order?.order_id
  const summary = order?.melhor_envio || {}
  const summaryInvoiceKey = summary.invoice_key || ''

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    setInvoiceKey(summaryInvoiceKey)
    setInvoiceError('')
  }, [orderId, summaryInvoiceKey])

  useEffect(() => {
    setError('')
    setInvoiceError('')
    setConfirmingPurchase(false)
    setConfirmingDiscard(false)
    setDiscardConfirmed(false)
    setPrintUrl(null)
  }, [orderId])

  async function runAction(action, request) {
    if (pendingRef.current) return null
    pendingRef.current = true
    setError('')
    setPending(action)
    let result
    try {
      result = await request()
    } catch {
      result = { kind: 'network', status: 0 }
    }
    pendingRef.current = false
    if (!mounted.current) return result
    setPending(null)
    if (result?.kind === 'ok') {
      if (result.order) onOrderChange?.(result.order)
      return result
    }
    const message = actionErrorMessage(result)
    setError(message)
    onError?.(message)
    return result
  }

  async function handleAddToCart(event) {
    event.preventDefault()
    if (pendingRef.current) return
    const key = invoiceKey.trim()
    if (key !== '' && !/^[0-9]{44}$/.test(key)) {
      setInvoiceError('Informe uma chave de NF-e com 44 dígitos ou deixe em branco.')
      return
    }
    setInvoiceError('')
    await runAction(
      'cart',
      () => addManagedOrderToMelhorEnvioCart(order.order_id, { invoiceKey: key }),
    )
  }

  async function handlePurchase() {
    const result = await runAction(
      'purchase',
      () => purchaseManagedOrderMelhorEnvio(order.order_id),
    )
    if (!mounted.current) return
    if (result?.kind === 'ok') setConfirmingPurchase(false)
  }

  async function handleGenerate() {
    await runAction(
      'generate',
      () => generateManagedOrderMelhorEnvioLabel(order.order_id),
    )
  }

  async function handlePrint() {
    const result = await runAction(
      'print',
      () => printManagedOrderMelhorEnvioLabel(order.order_id),
    )
    if (!mounted.current || result?.kind !== 'ok') return
    const url = safeHttpUrl(result.url)
    if (!url) {
      const message = actionErrorMessage({ kind: 'invalid_response' })
      setError(message)
      onError?.(message)
      return
    }
    setPrintUrl(url)
  }

  async function handleDiscard() {
    const result = await runAction(
      'discard',
      () => discardManagedOrderMelhorEnvioUncertain(order.order_id),
    )
    if (!mounted.current) return
    if (result?.kind === 'ok') {
      setConfirmingDiscard(false)
      setDiscardConfirmed(false)
    }
  }

  async function handleSync() {
    await runAction(
      'sync',
      () => syncManagedOrderMelhorEnvio(order.order_id),
    )
  }

  if (order.status !== 'paid') {
    return (
      <section className="admin-melhor-envio" aria-labelledby={titleId}>
        <h4 id={titleId}>Envio pelo Melhor Envio</h4>
        <p className="admin-melhor-envio__notice">
          Disponível após a confirmação do pagamento.
        </p>
      </section>
    )
  }

  const shipments = Array.isArray(summary.shipments) ? summary.shipments : []
  const hasCartUncertain = (
    summary.blocked_code === 'cart_uncertain'
    || shipments.some(item => item.status === 'cart_uncertain')
  )
  const hasPurchaseUncertain = (
    summary.blocked_code === 'purchase_uncertain'
    || shipments.some(item => item.status === 'purchase_uncertain')
  )
  const hasGenerateUncertain = (
    summary.blocked_code === 'generate_uncertain'
    || shipments.some(item => item.status === 'generate_uncertain')
  )
  const anyUncertain = hasCartUncertain || hasPurchaseUncertain || hasGenerateUncertain
  const busy = pending !== null

  const notices = []
  const blocked = blockedMessage(summary.blocked_code)
  if (blocked) notices.push(blocked)
  for (const shipment of shipments) {
    const statusMessage = SHIPMENT_STATUS_MESSAGES[shipment.status]
    if (statusMessage && !notices.includes(statusMessage)) notices.push(statusMessage)
  }

  const showAdd = Boolean(summary.can_add_to_cart) && !anyUncertain
  const showPurchase = Boolean(summary.can_purchase) && !anyUncertain
  const showGenerate = Boolean(summary.can_generate) && !anyUncertain
  const showPrint = Boolean(summary.can_print)
  const showSync = Boolean(summary.can_sync)
  const showDiscard = Boolean(summary.can_discard_uncertain)
  const totalLabel = cartTotalLabel(shipments)

  return (
    <section className="admin-melhor-envio" aria-labelledby={titleId}>
      <h4 id={titleId}>Envio pelo Melhor Envio</h4>

      {notices.length > 0 && (
        <div className="admin-melhor-envio__notices">
          {notices.map(notice => (
            <p key={notice} className="admin-melhor-envio__notice">
              {notice}
            </p>
          ))}
        </div>
      )}

      {summary.price_mismatch && (
        <div className="admin-melhor-envio__mismatch">
          <p>O valor cobrado na compra difere do valor do carrinho.</p>
          <p className="admin-melhor-envio__prices">
            <span>Valor do carrinho: {sumMoneyLabel(shipments, 'cart_price')}</span>
            {' · '}
            <span>Valor cobrado: {sumMoneyLabel(shipments, 'purchase_price')}</span>
          </p>
        </div>
      )}

      {showAdd && (
        <form className="admin-melhor-envio__cart" onSubmit={handleAddToCart} noValidate>
          <div className="field">
            <label htmlFor={invoiceId}>Chave da NF-e (opcional, 44 dígitos)</label>
            <input
              id={invoiceId}
              type="text"
              inputMode="numeric"
              maxLength={44}
              autoComplete="off"
              value={invoiceKey}
              onChange={event => {
                setInvoiceKey(event.target.value)
                setInvoiceError('')
              }}
              disabled={busy}
            />
            <p className="field-hint">Sem NF-e será usada declaração de conteúdo.</p>
            {invoiceError && (
              <p className="field-error" role="alert">{invoiceError}</p>
            )}
          </div>
          <div className="account-actions">
            <button className="account-submit" type="submit" disabled={busy}>
              Adicionar ao carrinho
            </button>
          </div>
        </form>
      )}

      {shipments.length > 0 && (
        <ul className="shipment-list">
          {shipments.map(shipment => {
            const trackingUrl = safeHttpUrl(shipment.tracking_url)
            return (
              <li key={shipment.id} className="shipment-item">
                <dl className="shipping-details">
                  <div>
                    <dt>Volume</dt>
                    <dd>
                      {Number.isInteger(shipment.volume_index)
                        ? shipment.volume_index + 1
                        : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>Status</dt>
                    <dd>{shipment.status_label}</dd>
                  </div>
                  {shipment.protocol && (
                    <div>
                      <dt>Protocolo</dt>
                      <dd>{shipment.protocol}</dd>
                    </div>
                  )}
                  <div>
                    <dt>Preço</dt>
                    <dd>{formatMoney(shipment.cart_price)}</dd>
                  </div>
                  {shipment.purchase_price !== null
                    && shipment.purchase_price !== undefined && (
                    <div>
                      <dt>Valor cobrado</dt>
                      <dd>{formatMoney(shipment.purchase_price)}</dd>
                    </div>
                  )}
                  {(shipment.tracking_code || trackingUrl) && (
                    <div>
                      <dt>Rastreio</dt>
                      <dd>
                        {shipment.tracking_code || '—'}
                        {trackingUrl && (
                          <>
                            {' '}
                            <a
                              href={trackingUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              Rastrear
                            </a>
                          </>
                        )}
                      </dd>
                    </div>
                  )}
                </dl>
                {shipment.last_error_code && (
                  <p className="field-error">
                    {shipment.status === 'cart_failed'
                      ? `Não foi possível adicionar ao carrinho: ${shipmentErrorMessage(shipment.last_error_code)}`
                      : shipmentErrorMessage(shipment.last_error_code)}
                  </p>
                )}
              </li>
            )
          })}
        </ul>
      )}

      {showPurchase && (
        confirmingPurchase ? (
          <div className="admin-melhor-envio__confirm">
            <p>{`Total: ${totalLabel}`}</p>
            <p>O valor será debitado da carteira do Melhor Envio.</p>
            <div className="account-actions">
              <button
                className="account-submit"
                type="button"
                onClick={handlePurchase}
                disabled={busy}
              >
                Confirmar compra
              </button>
              <button
                className="account-secondary"
                type="button"
                onClick={() => setConfirmingPurchase(false)}
                disabled={busy}
              >
                Cancelar
              </button>
            </div>
          </div>
        ) : (
          <div className="account-actions">
            <button
              className="account-secondary"
              type="button"
              onClick={() => {
                setError('')
                setConfirmingPurchase(true)
              }}
              disabled={busy}
            >
              Comprar frete
            </button>
          </div>
        )
      )}

      {(showGenerate || showPrint || showSync || showDiscard) && (
        <div className="account-actions">
          {showGenerate && (
            <button
              className="account-secondary"
              type="button"
              onClick={handleGenerate}
              disabled={busy}
            >
              Gerar etiqueta
            </button>
          )}
          {showPrint && (
            <button
              className="account-secondary"
              type="button"
              onClick={handlePrint}
              disabled={busy}
            >
              Obter link de impressão
            </button>
          )}
          {showSync && (
            <button
              className="account-secondary"
              type="button"
              onClick={handleSync}
              disabled={busy}
            >
              Atualizar status
            </button>
          )}
          {showDiscard && !confirmingDiscard && (
            <button
              className="account-secondary"
              type="button"
              onClick={() => {
                setError('')
                setDiscardConfirmed(false)
                setConfirmingDiscard(true)
              }}
              disabled={busy}
            >
              Liberar nova tentativa
            </button>
          )}
        </div>
      )}

      {printUrl && (
        <p className="admin-melhor-envio__link">
          <a href={printUrl} target="_blank" rel="noopener noreferrer">
            Abrir etiqueta
          </a>
        </p>
      )}

      {showDiscard && confirmingDiscard && (
        <div className="admin-melhor-envio__confirm">
          <label>
            <input
              type="checkbox"
              checked={discardConfirmed}
              onChange={event => setDiscardConfirmed(event.target.checked)}
              disabled={busy}
            />
            {' '}Confirmei que não há envio no carrinho
          </label>
          <div className="account-actions">
            <button
              className="account-secondary"
              type="button"
              onClick={handleDiscard}
              disabled={busy || !discardConfirmed}
            >
              Confirmar
            </button>
            <button
              className="account-secondary"
              type="button"
              onClick={() => {
                setConfirmingDiscard(false)
                setDiscardConfirmed(false)
              }}
              disabled={busy}
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      {busy && (
        <p className="account-pending" role="status">Processando ação…</p>
      )}

      {error && <AuthAlert tone="error">{error}</AuthAlert>}
    </section>
  )
}
