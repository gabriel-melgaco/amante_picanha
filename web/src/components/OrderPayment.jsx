import { useEffect, useId, useRef, useState } from 'react'
import {
  createPaymentAttempt,
  fetchPaymentAttempt,
  fetchPaymentConfig,
  fetchPaymentOptions,
  newPaymentOperationId,
} from '../api/payments.js'
import { formatBRL } from '../lib/cart.js'
import AuthAlert from './AuthAlert.jsx'

const POLL_MS = 5000
const ACTIVE_ATTEMPT_STATUSES = new Set([
  'preparing',
  'pending',
  'action_required',
  'uncertain',
])
const BLOCKED_MESSAGES = {
  seller_installment_interest_unverified:
    'Parcelas com juros do Mercado Pago não estão liberadas até a loja confirmar que absorve o financiamento.',
  amount_limit: 'Esta parcela excede o limite de valor permitido.',
}

let sdkPromise = null

function loadMercadoPagoSdk() {
  if (typeof window === 'undefined') return Promise.reject(new Error('window'))
  if (window.MercadoPago) return Promise.resolve(window.MercadoPago)
  if (sdkPromise) return sdkPromise
  sdkPromise = new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = 'https://sdk.mercadopago.com/js/v2'
    script.async = true
    script.onload = () => {
      if (window.MercadoPago) resolve(window.MercadoPago)
      else reject(new Error('sdk'))
    }
    script.onerror = () => {
      sdkPromise = null
      reject(new Error('sdk'))
    }
    document.head.appendChild(script)
  })
  return sdkPromise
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

function formatRate(value) {
  const parsed = Number(value)
  if (!Number.isFinite(parsed)) return value
  return parsed.toLocaleString('pt-BR', {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  })
}

function paymentErrorMessage(result) {
  switch (result?.kind) {
    case 'options_changed':
      return 'As condições de pagamento mudaram. Confira os novos valores antes de tentar novamente.'
    case 'in_progress':
      return 'Já existe uma cobrança ativa para este pedido. Aguarde a confirmação.'
    case 'review_required':
      return 'Há uma cobrança em análise. O pedido não foi liberado.'
    case 'order_expired':
      return 'A reserva deste pedido expirou. Crie um novo pedido.'
    case 'order_paid':
      return 'Este pedido já foi pago.'
    case 'method_unavailable':
      return 'Este meio de pagamento não está habilitado no momento.'
    case 'installment_unavailable':
      return 'Escolha uma quantidade de parcelas disponível.'
    case 'installment_interest_unverified':
      return 'As parcelas com juros do Mercado Pago não estão confirmadas como absorvidas pela loja.'
    case 'operation_conflict':
      return 'Esta operação já foi usada com outra intenção.'
    case 'rate_limited':
      return 'Muitas tentativas de pagamento. Aguarde alguns instantes e tente novamente.'
    case 'provider_unavailable':
      return 'O provedor de pagamento está indisponível no momento. Nenhuma nova cobrança foi criada.'
    case 'anonymous':
      return 'Sua sessão expirou. Entre novamente para pagar.'
    case 'verification_required':
      return 'Confirme seu e-mail para pagar.'
    case 'csrf':
      return 'A sessão de segurança expirou. Recarregue a página e tente novamente.'
    case 'network':
    case 'timeout':
      return 'Não foi possível confirmar a comunicação. Não gere outra cobrança antes de verificar o estado atual.'
    case 'validation':
      return 'Dados de pagamento inválidos.'
    default:
      return 'Não foi possível iniciar o pagamento. Tente novamente.'
  }
}

function PaymentStatusAlert({ attempt }) {
  if (!attempt) return null
  if (attempt.status === 'action_required') {
    return (
      <AuthAlert tone="info">
        <strong>Autenticação 3DS necessária.</strong>{' '}
        Conclua o desafio abaixo. A confirmação só ocorre depois da verificação do Mercado Pago.
      </AuthAlert>
    )
  }
  if (attempt.status === 'approved') {
    return (
      <AuthAlert tone="info">
        <strong>Pagamento identificado.</strong> O pedido aguarda revisão financeira
        antes de ser marcado como pago.
      </AuthAlert>
    )
  }
  if (attempt.status === 'declined') {
    return (
      <AuthAlert tone="error">
        <strong>Pagamento recusado.</strong>{' '}
        Nenhum valor foi confirmado neste pedido. Você pode tentar novamente.
      </AuthAlert>
    )
  }
  if (attempt.status === 'expired' || attempt.status === 'cancelled') {
    return (
      <AuthAlert tone="error">
        <strong>Cobrança encerrada.</strong>{' '}
        Gere uma nova cobrança para tentar novamente.
      </AuthAlert>
    )
  }
  if (attempt.status === 'uncertain' || attempt.status === 'preparing') {
    return (
      <AuthAlert tone="info">
        <strong>Pagamento em análise.</strong>{' '}
        Estamos verificando a cobrança no Mercado Pago. Não gere outra cobrança.
      </AuthAlert>
    )
  }
  if (attempt.status === 'pending') {
    return (
      <AuthAlert tone="info">
        <strong>Aguardando pagamento.</strong>{' '}
        O pedido só será marcado como pago após a confirmação do Mercado Pago.
      </AuthAlert>
    )
  }
  return null
}

function PixPanel({ attempt, syncing, onRetry, onCopy }) {
  if (!attempt.pix) {
    return (
      <div className="payment-pix" aria-label="Pix gerado">
        <p className="account-pending" role="status">
          {attempt.sync_error
            ? 'Não foi possível ler o QR Code agora. A mesma cobrança será reutilizada.'
            : 'Gerando QR Code Pix…'}
        </p>
        {attempt.sync_error && (
          <button
            className="account-secondary"
            type="button"
            onClick={onRetry}
            disabled={syncing}
          >
            {syncing ? 'Consultando…' : 'Consultar novamente'}
          </button>
        )}
      </div>
    )
  }
  return (
    <div className="payment-pix" aria-label="Pix gerado">
      <img
        className="payment-pix-qr"
        src={`data:image/png;base64,${attempt.pix.qr_code_base64}`}
        alt="QR Code Pix"
      />
      <label className="payment-pix-code">
        <span>Pix copia e cola</span>
        <textarea
          readOnly
          value={attempt.pix.qr_code}
          rows={3}
          onFocus={event => event.target.select()}
        />
      </label>
      <div className="account-actions">
        <button
          className="account-secondary"
          type="button"
          onClick={() => onCopy(attempt.pix.qr_code)}
        >
          Copiar código Pix
        </button>
        {attempt.pix.ticket_url && (
          <a
            className="account-link"
            href={attempt.pix.ticket_url}
            target="_blank"
            rel="noreferrer"
          >
            Abrir instruções do Pix
          </a>
        )}
      </div>
      <p className="order-detail-meta">
        Válido até {formatDateTime(attempt.remote_expires_at || attempt.hold_expires_at)}.
      </p>
    </div>
  )
}

function ChallengePanel({ attempt, onRefresh, syncing }) {
  const url = attempt.three_ds?.challenge_url
  useEffect(() => {
    if (!url || typeof window === 'undefined') return undefined
    const expectedOrigin = new URL(url).origin
    function handleMessage(event) {
      if (event.origin !== expectedOrigin) return
      if (event.data?.status === 'COMPLETE') {
        // The iframe event never approves locally; re-read verified state.
        onRefresh()
      }
    }
    window.addEventListener('message', handleMessage)
    return () => window.removeEventListener('message', handleMessage)
  }, [url, onRefresh])
  if (!url) {
    return (
      <div className="payment-challenge">
        <p className="account-pending" role="status">
          {attempt.sync_error
            ? 'Não foi possível carregar o desafio 3DS agora.'
            : 'Carregando desafio 3DS…'}
        </p>
        <button
          className="account-secondary"
          type="button"
          onClick={onRefresh}
          disabled={syncing}
        >
          {syncing ? 'Consultando…' : 'Consultar novamente'}
        </button>
      </div>
    )
  }
  return (
    <div className="payment-challenge">
      <iframe
        title="Autenticação 3DS Mercado Pago"
        src={url}
        className="payment-challenge-frame"
        sandbox="allow-scripts allow-forms allow-same-origin allow-popups"
        referrerPolicy="no-referrer"
      />
      <div className="account-actions">
        <button
          className="account-secondary"
          type="button"
          onClick={onRefresh}
          disabled={syncing}
        >
          {syncing ? 'Verificando…' : 'Verificar pagamento'}
        </button>
      </div>
    </div>
  )
}

export default function OrderPayment({
  order,
  user,
  onOrderRefresh,
  onAvailabilityChange,
}) {
  const [optionsState, setOptionsState] = useState({
    phase: 'loading',
    options: null,
    error: null,
  })
  const [configState, setConfigState] = useState({
    phase: 'idle',
    config: null,
  })
  const [method, setMethod] = useState('pix')
  const [attempt, setAttempt] = useState(null)
  const [attemptLoading, setAttemptLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [selectedInstallments, setSelectedInstallments] = useState(null)
  const [acknowledged, setAcknowledged] = useState(false)
  const [brickReady, setBrickReady] = useState(false)
  const [brickError, setBrickError] = useState('')
  const [brickEpoch, setBrickEpoch] = useState(0)
  const mounted = useRef(true)
  const brickController = useRef(null)
  const submitCardRef = useRef(null)
  const orderId = order.order_id
  const containerId = `card-payment-brick-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  async function reloadOptions() {
    const result = await fetchPaymentOptions(orderId)
    if (!mounted.current) return null
    if (result.kind !== 'ok') {
      setOptionsState({ phase: 'error', options: null, error: result })
      return null
    }
    setOptionsState({ phase: 'ready', options: result.options, error: null })
    setSelectedInstallments(current => (
      result.options.card.installments.some(row => row.installments === current)
        ? current
        : result.options.card.installments[0]?.installments ?? null
    ))
    if (
      result.options.card.enabled
      && (configState.phase === 'idle' || configState.config === null)
    ) {
      const config = await fetchPaymentConfig()
      if (mounted.current && config.kind === 'ok') {
        setConfigState({ phase: 'ready', config: config.config })
      } else if (mounted.current) {
        setConfigState({ phase: 'error', config: null })
      }
    }
    return result.options
  }

  useEffect(() => {
    if (order.status !== 'awaiting_payment') return undefined
    const controller = new AbortController()
    setOptionsState({ phase: 'loading', options: null, error: null })
    setActionError('')
    fetchPaymentOptions(orderId, { signal: controller.signal }).then(
      async result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'aborted') return
        if (result.kind !== 'ok') {
          setOptionsState({ phase: 'error', options: null, error: result })
          return
        }
        setOptionsState({ phase: 'ready', options: result.options, error: null })
        setSelectedInstallments(
          result.options.card.installments[0]?.installments ?? null,
        )
        if (result.options.card.enabled) {
          const config = await fetchPaymentConfig({ signal: controller.signal })
          if (mounted.current && !controller.signal.aborted) {
            if (config.kind === 'ok') {
              setConfigState({ phase: 'ready', config: config.config })
            } else {
              setConfigState({ phase: 'error', config: null })
            }
          }
        }
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setOptionsState({
          phase: 'error',
          options: null,
          error: { kind: 'network' },
        })
      },
    )
    return () => controller.abort()
  }, [orderId, order.status])

  useEffect(() => {
    if (order.status !== 'awaiting_payment') {
      onAvailabilityChange?.(null)
      return
    }
    if (optionsState.phase === 'ready' && optionsState.options) {
      onAvailabilityChange?.(
        optionsState.options.pix.enabled || optionsState.options.card.enabled,
      )
      if (
        method === 'pix'
        && !optionsState.options.pix.enabled
        && optionsState.options.card.enabled
      ) {
        setMethod('card')
      } else if (
        method === 'card'
        && !optionsState.options.card.enabled
        && optionsState.options.pix.enabled
      ) {
        setMethod('pix')
      }
    } else if (optionsState.phase === 'error') {
      onAvailabilityChange?.(false)
    }
  }, [
    order.status,
    optionsState.phase,
    optionsState.options,
    onAvailabilityChange,
    method,
  ])

  useEffect(() => {
    if (order.status !== 'awaiting_payment' || !order.payment?.attempt_id) {
      setAttempt(null)
      return undefined
    }
    const controller = new AbortController()
    setAttemptLoading(true)
    fetchPaymentAttempt(orderId, order.payment.attempt_id, {
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        setAttemptLoading(false)
        if (result.kind === 'aborted') return
        if (result.kind === 'ok') {
          setAttempt(result.attempt)
          if (result.attempt.status === 'approved') onOrderRefresh()
        }
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setAttemptLoading(false)
      },
    )
    return () => controller.abort()
  }, [orderId, order.status, order.payment?.attempt_id, onOrderRefresh])

  const shouldPoll = Boolean(
    order.status === 'awaiting_payment'
    && attempt
    && ACTIVE_ATTEMPT_STATUSES.has(attempt.status),
  )

  useEffect(() => {
    if (!shouldPoll) return undefined
    let cancelled = false
    async function poll() {
      if (!mounted.current || cancelled) return
      setSyncing(true)
      const result = await fetchPaymentAttempt(orderId, attempt.attempt_id)
      if (!mounted.current || cancelled) return
      setSyncing(false)
      if (result.kind === 'ok') {
        setAttempt(result.attempt)
        if (result.attempt.status === 'approved') {
          onOrderRefresh()
        }
      }
    }
    const timer = setInterval(poll, POLL_MS)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [shouldPoll, orderId, attempt?.attempt_id, onOrderRefresh])

  async function refreshAttempt(attemptId = attempt?.attempt_id) {
    if (!attemptId || syncing) return
    setSyncing(true)
    const result = await fetchPaymentAttempt(orderId, attemptId)
    if (!mounted.current) return
    setSyncing(false)
    if (result.kind === 'ok') {
      setAttempt(result.attempt)
      if (result.attempt.status === 'approved') {
        onOrderRefresh()
      } else if (result.attempt.status === 'declined') {
        setBrickEpoch(value => value + 1)
      }
    } else if (result.kind !== 'aborted') {
      setActionError(paymentErrorMessage(result))
    }
  }

  async function applyAttemptResult(result, fallbackAttempt = null) {
    if (result.kind === 'ok') {
      setActionError('')
      setNotice('')
      setAttempt(result.attempt)
      const detail = await fetchPaymentAttempt(
        orderId,
        result.attempt.attempt_id,
      )
      if (!mounted.current) return
      if (detail.kind === 'ok') {
        setAttempt(detail.attempt)
        if (detail.attempt.status === 'approved') {
          onOrderRefresh()
        } else if (detail.attempt.status === 'declined') {
          setBrickEpoch(value => value + 1)
        }
      } else if (detail.kind === 'not_found') {
        setActionError(paymentErrorMessage(detail))
      }
      return
    }
    if (result.kind === 'options_changed') {
      setOptionsState({ phase: 'ready', options: result.options, error: null })
      setSelectedInstallments(
        result.options.card.installments[0]?.installments ?? null,
      )
      setAcknowledged(false)
      setActionError(paymentErrorMessage(result))
      return
    }
    if (result.kind === 'order_paid') {
      setNotice('Este pedido já foi pago.')
      onOrderRefresh()
      return
    }
    if (result.kind === 'in_progress' && result.attempt) {
      setAttempt(fallbackAttempt)
      const detail = await fetchPaymentAttempt(orderId, result.attempt.attempt_id)
      if (mounted.current && detail.kind === 'ok') {
        setAttempt(detail.attempt)
      }
      setActionError(paymentErrorMessage(result))
      return
    }
    setActionError(paymentErrorMessage(result))
  }

  async function startPix() {
    if (submitting || !optionsState.options) return
    setSubmitting(true)
    setActionError('')
    setNotice('')
    let result
    try {
      result = await createPaymentAttempt(orderId, {
        operation_id: newPaymentOperationId(),
        method: 'pix',
        settings_version: optionsState.options.settings_version,
      })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setSubmitting(false)
    const fallback = result.kind === 'ok' ? { ...result.attempt, pix: null, three_ds: null, sync_error: '' } : null
    await applyAttemptResult(result, fallback)
  }

  async function submitCard(formData) {
    if (submitting || !optionsState.options || selectedInstallments === null) return
    const plan = optionsState.options.card.installments.find(
      row => row.installments === selectedInstallments,
    )
    if (!plan) {
      setActionError('Escolha uma parcela disponível.')
      return
    }
    if (formData.installments && formData.installments !== plan.installments) {
      setActionError('As parcelas mudaram. Confira o plano antes de confirmar.')
      return
    }
    const token = formData.token
    const paymentMethodId = formData.payment_method_id
    if (typeof token !== 'string' || token.length < 32 || token.length > 33) {
      setActionError('Não foi possível gerar o token do cartão. Tente novamente.')
      return
    }
    setSubmitting(true)
    setActionError('')
    setNotice('')
    let result
    try {
      result = await createPaymentAttempt(orderId, {
        operation_id: newPaymentOperationId(),
        method: 'card',
        installments: plan.installments,
        card_token: token,
        payment_method_id: paymentMethodId,
        settings_version: optionsState.options.settings_version,
      })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setSubmitting(false)
    const fallback = result.kind === 'ok' ? { ...result.attempt, pix: null, three_ds: null, sync_error: '' } : null
    await applyAttemptResult(result, fallback)
    if (result.kind !== 'ok' || result.attempt?.status === 'declined') {
      setBrickEpoch(value => value + 1)
    }
  }

  useEffect(() => {
    submitCardRef.current = submitCard
  })

  const options = optionsState.options
  const card = options?.card
  const selectedPlan = card?.installments.find(
    row => row.installments === selectedInstallments,
  ) ?? null
  const hasBlockingAttempt = Boolean(
    attempt && ACTIVE_ATTEMPT_STATUSES.has(attempt.status),
  )

  useEffect(() => {
    if (
      !card?.enabled
      || method !== 'card'
      || !selectedPlan
      || !acknowledged
      || !configState.config?.public_key
      || hasBlockingAttempt
      || order.status !== 'awaiting_payment'
    ) {
      return undefined
    }
    let cancelled = false
    setBrickReady(false)
    setBrickError('')
    async function mountBrick() {
      try {
        const MercadoPago = await loadMercadoPagoSdk()
        if (cancelled || !mounted.current) return
        if (brickController.current) {
          await brickController.current.unmount?.()
          brickController.current = null
        }
        const mp = new MercadoPago(configState.config.public_key, {
          locale: 'pt-BR',
        })
        const bricksBuilder = mp.bricks()
        const controller = await bricksBuilder.create(
          'cardPayment',
          containerId,
          {
            initialization: {
              amount: Number(selectedPlan.total_amount),
              payer: {
                email: user?.email ?? '',
                identification: {
                  type: order.buyer.person_type === 'PF' ? 'CPF' : 'CNPJ',
                  number: order.buyer.document,
                },
              },
            },
            customization: {
              paymentMethods: {
                types: { excluded: ['debit_card', 'prepaid_card'] },
                minInstallments: selectedPlan.installments,
                maxInstallments: selectedPlan.installments,
              },
            },
            callbacks: {
              onReady: () => {
                if (!cancelled && mounted.current) setBrickReady(true)
              },
              onError: () => {
                if (!cancelled && mounted.current) {
                  setBrickError('Não foi possível carregar o formulário do cartão.')
                }
              },
              onSubmit: formData => {
                if (cancelled) return Promise.resolve()
                return submitCardRef.current(formData)
              },
            },
          },
        )
        if (cancelled) {
          await controller?.unmount?.()
          return
        }
        brickController.current = controller
      } catch {
        if (!cancelled && mounted.current) {
          setBrickError('Não foi possível carregar o formulário do cartão.')
        }
      }
    }
    mountBrick()
    return () => {
      cancelled = true
      const controller = brickController.current
      brickController.current = null
      if (controller?.unmount) {
        Promise.resolve(controller.unmount()).catch(() => {})
      }
    }
  }, [
    card?.enabled,
    method,
    selectedPlan?.installments,
    selectedPlan?.total_amount,
    acknowledged,
    configState.config?.public_key,
    hasBlockingAttempt,
    order.status,
    brickEpoch,
    containerId,
    user?.email,
    order.buyer?.person_type,
    order.buyer?.document,
  ])

  async function handleCopy(text) {
    try {
      await navigator.clipboard.writeText(text)
      if (mounted.current) setNotice('Código Pix copiado.')
    } catch {
      if (mounted.current) setNotice('Selecione o código Pix e copie manualmente.')
    }
  }

  if (order.status !== 'awaiting_payment') return null

  if (optionsState.phase === 'loading' || attemptLoading) {
    return (
      <section className="order-detail-section" aria-labelledby="payment-title">
        <h3 id="payment-title">Pagamento</h3>
        <p className="account-pending" role="status">Carregando meios de pagamento…</p>
      </section>
    )
  }

  if (optionsState.phase === 'error' || !options) {
    return (
      <section className="order-detail-section" aria-labelledby="payment-title">
        <h3 id="payment-title">Pagamento</h3>
        <AuthAlert tone="error">
          Não foi possível carregar os meios de pagamento.{' '}
          <button
            className="account-inline"
            type="button"
            onClick={reloadOptions}
          >
            Tentar novamente
          </button>
        </AuthAlert>
      </section>
    )
  }

  const pixEnabled = options.pix.enabled
  const cardEnabled = card.enabled
  const anyMethod = pixEnabled || cardEnabled

  if (!anyMethod && !attempt) {
    return null
  }

  return (
    <section className="order-detail-section payment-section" aria-labelledby="payment-title">
      <h3 id="payment-title">Pagamento</h3>
      {order.payment_review_required && (
        <AuthAlert tone="info">
          <strong>Pagamento em revisão.</strong>{' '}
          O pedido permanece reservado enquanto a cobrança é verificada. Não gere outra cobrança.
        </AuthAlert>
      )}
      {actionError && <AuthAlert tone="error" autoFocus>{actionError}</AuthAlert>}
      {notice && <AuthAlert tone="info">{notice}</AuthAlert>}
      {brickError && <AuthAlert tone="error">{brickError}</AuthAlert>}
      <PaymentStatusAlert attempt={attempt} />

      {attempt && ACTIVE_ATTEMPT_STATUSES.has(attempt.status) && (
        <div className="payment-active">
          <p className="payment-summary">
            {attempt.method === 'pix' ? 'Pix' : 'Cartão de crédito'} ·{' '}
            {attempt.installments}x · Total{' '}
            <strong>{formatBRL(attempt.total_amount)}</strong>
            {Number(attempt.surcharge_amount) > 0 && (
              <> (acréscimo {formatBRL(attempt.surcharge_amount)})</>
            )}
          </p>
          {attempt.method === 'pix' && (
            <PixPanel
              attempt={attempt}
              syncing={syncing}
              onRetry={() => refreshAttempt()}
              onCopy={handleCopy}
            />
          )}
          {attempt.method === 'card' && attempt.status === 'action_required' && (
            <ChallengePanel
              attempt={attempt}
              syncing={syncing}
              onRefresh={() => refreshAttempt()}
            />
          )}
          <div className="account-actions">
            <button
              className="account-secondary"
              type="button"
              onClick={() => refreshAttempt()}
              disabled={syncing}
            >
              {syncing ? 'Verificando…' : 'Verificar pagamento'}
            </button>
          </div>
        </div>
      )}

      {!hasBlockingAttempt && anyMethod && !attempt?.status?.match(/^(approved)$/) && (
        <div className="payment-methods">
          {order.payment_review_required && (
            <p className="account-pending">
              Novas cobranças ficam bloqueadas enquanto a revisão estiver aberta.
            </p>
          )}
          {!order.payment_review_required && (
            <>
              <div className="payment-method-tabs" role="tablist" aria-label="Meio de pagamento">
                {pixEnabled && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={method === 'pix'}
                    className={method === 'pix' ? 'account-submit' : 'account-secondary'}
                    onClick={() => {
                      setMethod('pix')
                      setActionError('')
                    }}
                  >
                    Pix
                  </button>
                )}
                {cardEnabled && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={method === 'card'}
                    className={method === 'card' ? 'account-submit' : 'account-secondary'}
                    onClick={() => {
                      setMethod('card')
                      setActionError('')
                    }}
                  >
                    Cartão de crédito
                  </button>
                )}
              </div>

              {attempt && ['declined', 'expired', 'cancelled'].includes(attempt.status) && (
                <p className="order-detail-meta">
                  A tentativa anterior foi encerrada. Uma nova tentativa criará uma nova cobrança.
                </p>
              )}

              {method === 'pix' && pixEnabled && (
                <div className="payment-pix-start">
                  <p>
                    Valor via Pix: <strong>{formatBRL(options.pix.amount)}</strong>.
                    O QR Code será válido por {options.pix.expires_minutes} minutos após a geração.
                  </p>
                  <button
                    className="account-submit"
                    type="button"
                    onClick={startPix}
                    disabled={submitting}
                  >
                    {submitting ? 'Gerando Pix…' : 'Gerar QR Code Pix'}
                  </button>
                </div>
              )}

              {method === 'card' && cardEnabled && (
                <div className="payment-card">
                  <fieldset className="payment-installments">
                    <legend>Parcelas e acréscimos</legend>
                    {card.installments.map(row => (
                      <label key={row.installments} className="payment-installment">
                        <input
                          type="radio"
                          name="payment-installments"
                          value={row.installments}
                          checked={selectedInstallments === row.installments}
                          onChange={() => {
                            setSelectedInstallments(row.installments)
                            setAcknowledged(false)
                            setActionError('')
                          }}
                        />
                        <span>
                          <strong>{row.installments}x de {formatBRL(row.installment_amount)}</strong>
                          {' · '}Total {formatBRL(row.total_amount)}
                          {' · '}Taxa {formatRate(row.rate_percent)}%
                          {' · '}Acréscimo {formatBRL(row.surcharge_amount)}
                        </span>
                      </label>
                    ))}
                  </fieldset>
                  {card.blocked_installments.length > 0 && (
                    <div className="payment-blocked">
                      <strong>Parcelas bloqueadas:</strong>
                      <ul>
                        {card.blocked_installments.map(row => (
                          <li key={row.installments}>
                            {row.installments}x: {BLOCKED_MESSAGES[row.reason] ?? 'Indisponível no momento.'}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {selectedPlan && (
                    <>
                      <label className="payment-ack">
                        <input
                          type="checkbox"
                          checked={acknowledged}
                          onChange={event => setAcknowledged(event.target.checked)}
                        />
                        <span>
                          Confirmo o total de <strong>{formatBRL(selectedPlan.total_amount)}</strong>
                          {' '}em {selectedPlan.installments}x de {formatBRL(selectedPlan.installment_amount)},
                          com acréscimo de {formatBRL(selectedPlan.surcharge_amount)}.
                        </span>
                      </label>
                      {acknowledged && (
                        <div className="payment-card-brick">
                          {!brickReady && !brickError && (
                            <p className="account-pending" role="status">
                              Carregando formulário do cartão…
                            </p>
                          )}
                          <div id={containerId} />
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </section>
  )
}
