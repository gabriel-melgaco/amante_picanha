import { useCallback, useEffect, useId, useRef, useState } from 'react'
import {
  createPaymentAttempt,
  fetchPaymentAttempt,
  fetchPaymentConfig,
  fetchPaymentOptions,
  newPaymentOperationId,
  recoverPaymentOperation,
} from '../api/payments.js'
import { formatBRL } from '../lib/cart.js'
import { paymentMethodLabel, paymentReviewMessage } from '../lib/paymentMessages.js'
import AuthAlert from './AuthAlert.jsx'

const POLL_MS = 5000
const ACTIVE_ATTEMPT_STATUSES = new Set([
  'preparing',
  'pending',
  'action_required',
  'uncertain',
])
const PAYMENT_ICON_PATHS = {
  pix: 'M12 3 8 7l4 4 4-4-4-4ZM3 12l4-4 4 4-4 4-4-4ZM21 12l-4-4-4 4 4 4 4-4ZM12 21l-4-4 4-4 4 4-4 4Z',
  card: 'M3 6h18v12H3zM3 10h18M7 15h4',
  check: 'M4 12l5 5L20 6',
  error: 'M12 8v5M12 17h.01M12 3 2 21h20L12 3Z',
  bag: 'M4 8h16l-1 13H5L4 8ZM9 9V6a3 3 0 0 1 6 0v3',
}

function PaymentIcon({ name }) {
  return (
    <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d={PAYMENT_ICON_PATHS[name]} />
    </svg>
  )
}
const BLOCKED_MESSAGES = {
  seller_installment_interest_unverified:
    'Parcelas acima de 1x estão suspensas até a loja validar o custo de financiamento e o valor final cobrado pelo Mercado Pago.',
  store_surcharge_disabled:
    'Parcelas acima de 1x estão desabilitadas pela configuração da loja.',
  amount_limit: 'Esta parcela excede o limite de valor permitido.',
}

const PENDING_INTENT_PREFIX = 'amante:payment-intent:'
const PENDING_INTENT_JOURNAL_SEPARATOR = ':'
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

function intentStorageKey(orderId, userId) {
  return `${PENDING_INTENT_PREFIX}${userId ?? 'anonymous'}:${orderId}`
}

function journalStorageKey(key, operationId) {
  return `${key}${PENDING_INTENT_JOURNAL_SEPARATOR}${operationId}`
}

function parseStoredIntent(raw) {
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw)
    if (
      !parsed
      || typeof parsed !== 'object'
      || typeof parsed.operation_id !== 'string'
      || !UUID_PATTERN.test(parsed.operation_id)
      || typeof parsed.order_id !== 'string'
      || !parsed.order_id
      || !['pix', 'card'].includes(parsed.method)
    ) {
      return null
    }
    return parsed
  } catch {
    return null
  }
}

function serializeStoredIntent(intent) {
  // Only the idempotent operation identity is stored; card tokens, PAN,
  // CVV, Device ID and payer data never reach browser storage.
  return JSON.stringify({
    version: 1,
    order_id: intent.order_id,
    operation_id: intent.operation_id,
    method: intent.method,
    installments: intent.installments,
    settings_version: intent.settings_version,
    base_attempt_id: intent.base_attempt_id ?? '',
    created_at: intent.created_at,
  })
}

function readStoredIntent(key) {
  if (typeof window === 'undefined' || !window.localStorage) return null
  try {
    return parseStoredIntent(window.localStorage.getItem(key))
  } catch {
    return null
  }
}

function readStoredIntents(key) {
  if (typeof window === 'undefined' || !window.localStorage) return []
  const intents = new Map()
  const main = readStoredIntent(key)
  if (main) intents.set(main.operation_id, main)
  try {
    const prefix = `${key}${PENDING_INTENT_JOURNAL_SEPARATOR}`
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const storageKey = window.localStorage.key(index)
      if (!storageKey || !storageKey.startsWith(prefix)) continue
      const parsed = parseStoredIntent(window.localStorage.getItem(storageKey))
      if (!parsed) continue
      if (storageKey !== journalStorageKey(key, parsed.operation_id)) continue
      intents.set(parsed.operation_id, parsed)
    }
  } catch {
    return main ? [main] : []
  }
  return [...intents.values()].sort((left, right) => (
    (Number(left.created_at) || 0) - (Number(right.created_at) || 0)
    || left.operation_id.localeCompare(right.operation_id)
  ))
}

function readActiveStoredIntent(key) {
  const main = readStoredIntent(key)
  if (main) return main
  const all = readStoredIntents(key)
  return all.length > 0 ? all[all.length - 1] : null
}

function writeStoredIntent(key, intent) {
  if (typeof window === 'undefined' || !window.localStorage) return
  try {
    const serialized = serializeStoredIntent(intent)
    window.localStorage.setItem(
      journalStorageKey(key, intent.operation_id),
      serialized,
    )
    const existing = readStoredIntent(key)
    if (!existing || existing.operation_id === intent.operation_id) {
      window.localStorage.setItem(key, serialized)
    }
  } catch {
    // Storage can be unavailable in private contexts; backend still blocks.
  }
}

function clearStoredIntent(key, intent) {
  if (
    typeof window === 'undefined'
    || !window.localStorage
    || !intent
    || typeof intent.operation_id !== 'string'
  ) {
    return
  }
  try {
    window.localStorage.removeItem(
      journalStorageKey(key, intent.operation_id),
    )
    const current = parseStoredIntent(window.localStorage.getItem(key))
    if (
      current
      && current.operation_id === intent.operation_id
      && current.order_id === intent.order_id
    ) {
      window.localStorage.removeItem(key)
      const remaining = readStoredIntents(key).filter(
        item => item.operation_id !== intent.operation_id,
      )
      if (remaining.length > 0) {
        window.localStorage.setItem(
          key,
          serializeStoredIntent(remaining[remaining.length - 1]),
        )
      }
    }
  } catch {
    // Ignore storage cleanup failures; the server remains authoritative.
  }
}

function clearAllStoredIntents(key) {
  if (typeof window === 'undefined' || !window.localStorage) return
  try {
    window.localStorage.removeItem(key)
    const prefix = `${key}${PENDING_INTENT_JOURNAL_SEPARATOR}`
    const keys = []
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const storageKey = window.localStorage.key(index)
      if (storageKey && storageKey.startsWith(prefix)) keys.push(storageKey)
    }
    for (const storageKey of keys) window.localStorage.removeItem(storageKey)
  } catch {
    // Ignore storage cleanup failures; the server remains authoritative.
  }
}

async function withPaymentClaimLock(lockName, callback) {
  const locks = typeof navigator !== 'undefined' ? navigator.locks : null
  if (!locks || typeof locks.request !== 'function') return callback()
  let started = false
  try {
    return await locks.request(lockName, async () => {
      started = true
      return callback()
    })
  } catch (error) {
    if (!started) return callback()
    throw error
  }
}

function isOlderAttempt(candidate, current) {
  const candidateRaw = candidate?.created_at || candidate?.updated_at
  const currentRaw = current?.created_at || current?.updated_at
  if (typeof candidateRaw !== 'string' || typeof currentRaw !== 'string') {
    return false
  }
  const candidateTime = Date.parse(candidateRaw)
  const currentTime = Date.parse(currentRaw)
  return Number.isFinite(candidateTime)
    && Number.isFinite(currentTime)
    && candidateTime < currentTime
}

function isAmbiguousCreateResult(result) {
  if (!result) return true
  if (
    result.kind === 'network'
    || result.kind === 'timeout'
    || result.kind === 'aborted'
    || result.kind === 'invalid_response'
    || result.kind === 'server'
    || result.kind === 'http'
    || result.kind === 'csrf'
  ) {
    return true
  }
  return result.kind === 'conflict'
    && (!result.code || result.code === 'request_conflict')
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
      return 'Parcelas acima de 1x estão suspensas até a loja validar o custo de financiamento e o valor final cobrado pelo Mercado Pago.'
    case 'store_surcharge_disabled':
      return 'Parcelas acima de 1x estão desabilitadas pela configuração da loja.'
    case 'operation_conflict':
      return 'Esta operação já foi usada com outra intenção.'
    case 'rate_limited':
      return 'Muitas tentativas de pagamento. Aguarde alguns instantes e tente novamente.'
    case 'operation_closed':
      return 'Esta operação foi encerrada sem cobrança. Tente novamente.'
    case 'provider_unavailable':
      return 'O provedor de pagamento está indisponível no momento. Nenhuma nova cobrança foi criada.'
    case 'not_sent':
      return 'Não foi possível preparar o envio do pagamento. Nenhuma cobrança foi enviada. Tente novamente.'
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
  if (attempt.status === 'uncertain' || attempt.status === 'preparing') {
    return (
      <AuthAlert tone="info">
        <strong>Pagamento em revisão.</strong>{' '}
        {paymentReviewMessage(attempt.failure_code)}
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
  const [dismissedResultId, setDismissedResultId] = useState(null)
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [selectedInstallments, setSelectedInstallments] = useState(null)
  const [acknowledged, setAcknowledged] = useState(false)
  const [brickReady, setBrickReady] = useState(false)
  const [brickError, setBrickError] = useState('')
  const [brickEpoch, setBrickEpoch] = useState(0)
  const [pendingIntent, setPendingIntent] = useState(null)
  const [recoveryChecking, setRecoveryChecking] = useState(false)
  const [recoveryMessage, setRecoveryMessage] = useState('')
  const mounted = useRef(true)
  const brickController = useRef(null)
  const submitCardRef = useRef(null)
  const pendingIntentRef = useRef(null)
  const submitLockRef = useRef(false)
  const attemptSeqRef = useRef(0)
  const currentAttemptRef = useRef(null)
  const supersededAttemptIdsRef = useRef(new Set())
  const orderStatusRef = useRef(order.status)
  const manualRefreshRef = useRef(false)
  const orderId = order.order_id
  const intentKey = intentStorageKey(orderId, user?.id)
  const containerId = `card-payment-brick-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    orderStatusRef.current = order.status
  }, [order.status])

  useEffect(() => {
    currentAttemptRef.current = null
    supersededAttemptIdsRef.current = new Set()
  }, [orderId])

  const isValidAttemptIdentity = useCallback(candidate => Boolean(
    candidate
    && typeof candidate.attempt_id === 'string'
    && String(candidate.order_id) === String(orderId),
  ), [orderId])

  const isAttemptCurrent = useCallback(attemptId => {
    const current = currentAttemptRef.current
    return Boolean(
      mounted.current
      && orderStatusRef.current === 'awaiting_payment'
      && attemptId
      && current
      && current.attempt_id === attemptId
      && String(current.order_id) === String(orderId)
      && !supersededAttemptIdsRef.current.has(attemptId),
    )
  }, [orderId])

  const commitAttempt = useCallback(next => {
    const previous = currentAttemptRef.current
    if (
      previous?.attempt_id
      && next?.attempt_id
      && previous.attempt_id !== next.attempt_id
    ) {
      supersededAttemptIdsRef.current.add(previous.attempt_id)
    }
    currentAttemptRef.current = next ?? null
    if (mounted.current) {
      setAttempt(next ?? null)
      setAttemptLoading(false)
    }
  }, [])

  const clearPendingIntent = useCallback(target => {
    if (target) {
      if (String(target.order_id) !== String(orderId)) return
      clearStoredIntent(intentKey, target)
      const next = readActiveStoredIntent(intentKey)
      pendingIntentRef.current = next
      if (mounted.current) {
        setPendingIntent(next)
        if (!next) setRecoveryMessage('')
      }
      return
    }
    pendingIntentRef.current = null
    clearAllStoredIntents(intentKey)
    if (mounted.current) {
      setPendingIntent(null)
      setRecoveryMessage('')
    }
  }, [intentKey, orderId])

  const persistPendingIntent = useCallback(intent => {
    pendingIntentRef.current = intent
    writeStoredIntent(intentKey, intent)
    if (mounted.current) setPendingIntent(intent)
  }, [intentKey])

  useEffect(() => {
    if (order.status !== 'awaiting_payment') {
      clearPendingIntent()
      return
    }
    const stored = readActiveStoredIntent(intentKey)
    pendingIntentRef.current = stored
    if (mounted.current) setPendingIntent(stored)
  }, [
    intentKey,
    order.status,
    clearPendingIntent,
  ])

  useEffect(() => {
    function handleStorage(event) {
      if (
        event.key !== null
        && event.key !== intentKey
        && !event.key?.startsWith(`${intentKey}${PENDING_INTENT_JOURNAL_SEPARATOR}`)
      ) {
        return
      }
      const stored = readActiveStoredIntent(intentKey)
      const previous = pendingIntentRef.current
      pendingIntentRef.current = stored
      if (
        !stored
        || previous?.operation_id !== stored.operation_id
      ) {
        setRecoveryMessage('')
      }
      if (mounted.current) setPendingIntent(stored)
    }
    window.addEventListener('storage', handleStorage)
    return () => window.removeEventListener('storage', handleStorage)
  }, [intentKey])

  const isOperationActive = useCallback(target => {
    if (!target) return false
    const active = readActiveStoredIntent(intentKey)
    const current = active || pendingIntentRef.current
    return Boolean(
      current
      && current.operation_id === target.operation_id
      && String(current.order_id) === String(orderId)
      && String(target.order_id) === String(orderId),
    )
  }, [intentKey, orderId])

  const requestAttemptDetail = useCallback(async (
    attemptId,
    {
      signal,
      showErrors = false,
      isCurrent,
      apply = true,
      trackSequence = true,
    } = {},
  ) => {
    if (!attemptId) return undefined
    const seq = trackSequence ? ++attemptSeqRef.current : null
    let result
    try {
      result = await fetchPaymentAttempt(orderId, attemptId, { signal })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current || signal?.aborted) return undefined
    if (seq !== null && seq !== attemptSeqRef.current) return undefined
    if (
      result?.kind === 'ok'
      && (
        !result.attempt
        || result.attempt.attempt_id !== attemptId
        || String(result.attempt.order_id) !== String(orderId)
      )
    ) {
      return undefined
    }
    if (isCurrent) {
      let current = false
      try {
        current = Boolean(isCurrent())
      } catch {
        current = false
      }
      if (!current) return undefined
    }
    if (!apply) return result
    if (!isAttemptCurrent(attemptId)) return undefined
    if (result.kind === 'ok') {
      commitAttempt(result.attempt)
      if (result.attempt.status === 'approved') {
        onOrderRefresh?.()
      } else if (result.attempt.status === 'declined') {
        setBrickEpoch(value => value + 1)
      }
      return result.attempt
    }
    if (showErrors && result.kind !== 'aborted') {
      setActionError(paymentErrorMessage(result))
    }
    return null
  }, [
    orderId,
    onOrderRefresh,
    commitAttempt,
    isAttemptCurrent,
  ])

  async function recoverPendingIntent() {
    if (recoveryChecking) return
    const current = readActiveStoredIntent(intentKey) || pendingIntentRef.current
    if (!current) {
      onOrderRefresh?.()
      return
    }
    pendingIntentRef.current = current
    setPendingIntent(current)
    setRecoveryChecking(true)
    setRecoveryMessage('')
    try {
      const stored = readStoredIntents(intentKey)
      const targets = [
        current,
        ...stored.filter(
          item => item.operation_id !== current.operation_id,
        ),
      ]
      for (const target of targets) {
        if (!mounted.current) return
        if (!isOperationActive(target)) {
          if (target.operation_id === current.operation_id) return
          continue
        }
        let result
        try {
          result = await recoverPaymentOperation(
            orderId,
            target.operation_id,
          )
        } catch {
          result = { kind: 'network', status: 0 }
        }
        if (!mounted.current) return
        if (!isOperationActive(target)) {
          // Discard a response for an operation that is no longer active;
          // it must never clear another tab's persisted intent.
          return
        }
        if (result.kind !== 'ok') {
          setRecoveryMessage(
            result.kind === 'not_found'
              ? 'Não foi possível localizar esta operação neste pedido. Não gere outra cobrança; atualize o pedido antes de tentar novamente.'
              : result.kind === 'rate_limited'
                ? paymentErrorMessage(result)
                : 'Não foi possível confirmar o estado da operação agora. Não gere outra cobrança; use "Verificar situação" novamente. Se persistir, será necessária revisão financeira.',
          )
          return
        }
        const { recovery } = result
        if (
          recovery.operation_id !== target.operation_id
          || String(recovery.order_id) !== String(orderId)
        ) {
          setRecoveryMessage(
            'Não foi possível confirmar a operação original. Não gere outra cobrança; consulte novamente.',
          )
          return
        }
        if (recovery.state === 'absence_confirmed') {
          if (!isOperationActive(target)) return
          clearPendingIntent(target)
          const next = readActiveStoredIntent(intentKey)
          if (next) {
            pendingIntentRef.current = next
            if (mounted.current) setPendingIntent(next)
            setRecoveryMessage('')
            return
          }
          setActionError('')
          setNotice(
            'A operação anterior foi encerrada sem cobrança registrada. Você pode tentar novamente.',
          )
          onOrderRefresh?.()
          return
        }
        if (recovery.state === 'order_not_payable') {
          if (!isOperationActive(target)) return
          clearPendingIntent(target)
          setActionError('')
          onOrderRefresh?.()
          if (!readActiveStoredIntent(intentKey)) return
          continue
        }
        if (recovery.attempt) {
          if (!isValidAttemptIdentity(recovery.attempt)) {
            setRecoveryMessage(
              'Não foi possível confirmar a operação original. Não gere outra cobrança; consulte novamente.',
            )
            return
          }
          const foundAttemptId = recovery.attempt.attempt_id
          const found = {
            ...recovery.attempt,
            pix: null,
            three_ds: null,
            sync_error: '',
          }
          const detailResult = await requestAttemptDetail(
            foundAttemptId,
            {
              apply: false,
              isCurrent: () => isOperationActive(target),
            },
          )
          if (!mounted.current) return
          if (!isOperationActive(target)) return
          if (detailResult === undefined) return
          if (supersededAttemptIdsRef.current.has(foundAttemptId)) return
          clearPendingIntent(target)
          setActionError('')
          if (detailResult.kind === 'ok') {
            commitAttempt(detailResult.attempt)
            if (detailResult.attempt.status === 'declined') {
              setBrickEpoch(value => value + 1)
            }
          } else {
            commitAttempt(found)
          }
          onOrderRefresh?.()
          return
        }
        setActionError('')
        setRecoveryMessage(
          'Não foi possível confirmar se a operação anterior foi recebida. Não gere outra cobrança; aguarde e use "Verificar situação" novamente. Se persistir, será necessária revisão financeira.',
        )
        onOrderRefresh?.()
        return
      }
    } finally {
      if (mounted.current) setRecoveryChecking(false)
    }
  }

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
      onAvailabilityChange?.('unknown')
    }
  }, [
    order.status,
    optionsState.phase,
    optionsState.options,
    onAvailabilityChange,
    method,
  ])

  useEffect(() => {
    if (order.status !== 'awaiting_payment') {
      setAttemptLoading(false)
      return undefined
    }
    const payment = order.payment
    const attemptId = payment?.attempt_id
    if (!attemptId) {
      // A stale order snapshot without payment must not clear a recovered attempt.
      if (!currentAttemptRef.current && mounted.current) {
        setAttempt(null)
        setAttemptLoading(false)
      }
      return undefined
    }
    if (String(payment.order_id) !== String(orderId)) {
      return undefined
    }
    const controller = new AbortController()
    const current = currentAttemptRef.current
    const sameAttempt = Boolean(
      current && current.attempt_id === attemptId,
    )
    const currentActive = Boolean(
      current && ACTIVE_ATTEMPT_STATUSES.has(current.status),
    )
    const pendingActive = Boolean(
      readActiveStoredIntent(intentKey) || pendingIntentRef.current,
    )
    const superseded = supersededAttemptIdsRef.current.has(attemptId)
    const conflictsWithCurrent = Boolean(current && !sameAttempt)
    const staleSnapshot = Boolean(
      superseded
      || (conflictsWithCurrent && (
        currentActive
        || pendingActive
        || isOlderAttempt(payment, current)
      ))
      || (!current && pendingActive),
    )
    if (staleSnapshot) {
      if (
        conflictsWithCurrent
        && (
          !ACTIVE_ATTEMPT_STATUSES.has(payment.status)
          || isOlderAttempt(payment, current)
        )
      ) {
        supersededAttemptIdsRef.current.add(attemptId)
      }
      void requestAttemptDetail(attemptId, {
        signal: controller.signal,
        apply: false,
        trackSequence: false,
        isCurrent: () => false,
      })
      return () => controller.abort()
    }
    if (!sameAttempt) {
      if (current) {
        supersededAttemptIdsRef.current.add(current.attempt_id)
      }
      currentAttemptRef.current = payment
    }
    setAttemptLoading(true)
    requestAttemptDetail(attemptId, {
      signal: controller.signal,
      isCurrent: () => isAttemptCurrent(attemptId),
    }).finally(() => {
      if (
        mounted.current
        && !controller.signal.aborted
        && currentAttemptRef.current?.attempt_id === attemptId
      ) {
        setAttemptLoading(false)
      }
    })
    return () => controller.abort()
  }, [
    orderId,
    order.status,
    order.payment,
    intentKey,
    requestAttemptDetail,
    isAttemptCurrent,
  ])

  const shouldPoll = Boolean(
    order.status === 'awaiting_payment'
    && attempt
    && ACTIVE_ATTEMPT_STATUSES.has(attempt.status),
  )

  useEffect(() => {
    if (!shouldPoll) return undefined
    let cancelled = false
    let inFlight = false
    function isHidden() {
      return typeof document !== 'undefined'
        && (document.hidden || document.visibilityState === 'hidden')
    }
    async function poll() {
      if (!mounted.current || cancelled || inFlight || manualRefreshRef.current) {
        return
      }
      if (isHidden()) return
      inFlight = true
      try {
        await requestAttemptDetail(attempt.attempt_id, {
          isCurrent: () => isAttemptCurrent(attempt.attempt_id),
        })
      } finally {
        inFlight = false
      }
    }
    const timer = setInterval(poll, POLL_MS)
    function handleVisibility() {
      if (typeof document !== 'undefined' && !isHidden()) poll()
    }
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', handleVisibility)
    }
    return () => {
      cancelled = true
      clearInterval(timer)
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', handleVisibility)
      }
    }
  }, [
    shouldPoll,
    attempt?.attempt_id,
    requestAttemptDetail,
    isAttemptCurrent,
  ])

  async function refreshAttempt(attemptId = attempt?.attempt_id) {
    if (
      !attemptId
      || manualRefreshRef.current
      || !isAttemptCurrent(attemptId)
    ) {
      return null
    }
    manualRefreshRef.current = true
    setSyncing(true)
    try {
      return await requestAttemptDetail(attemptId, {
        showErrors: true,
        isCurrent: () => isAttemptCurrent(attemptId),
      })
    } finally {
      manualRefreshRef.current = false
      if (mounted.current) setSyncing(false)
    }
  }

  async function applyAttemptResult(result, fallbackAttempt = null) {
    if (result.kind === 'ok') {
      if (!isValidAttemptIdentity(result.attempt)) {
        setActionError(paymentErrorMessage({ kind: 'invalid_response' }))
        return
      }
      setActionError('')
      setNotice('')
      commitAttempt(result.attempt)
      const attemptId = result.attempt.attempt_id
      const detailAttempt = await requestAttemptDetail(attemptId, {
        isCurrent: () => isAttemptCurrent(attemptId),
      })
      if (!mounted.current) return
      if (
        detailAttempt === null
        && fallbackAttempt
        && isValidAttemptIdentity(fallbackAttempt)
        && isAttemptCurrent(attemptId)
      ) {
        commitAttempt(fallbackAttempt)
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
      onOrderRefresh?.()
      return
    }
    if (
      (result.kind === 'in_progress' || result.kind === 'review_required')
      && result.attempt
    ) {
      if (!isValidAttemptIdentity(result.attempt)) {
        setActionError(paymentErrorMessage(result))
        return
      }
      const candidate = fallbackAttempt && isValidAttemptIdentity(fallbackAttempt)
        ? fallbackAttempt
        : result.attempt
      commitAttempt(candidate)
      const attemptId = result.attempt.attempt_id
      const detailAttempt = await requestAttemptDetail(attemptId, {
        isCurrent: () => isAttemptCurrent(attemptId),
      })
      if (!mounted.current) return
      if (
        !detailAttempt
        && fallbackAttempt
        && isValidAttemptIdentity(fallbackAttempt)
        && isAttemptCurrent(attemptId)
      ) {
        commitAttempt(fallbackAttempt)
      }
      if (isAttemptCurrent(attemptId)) {
        setActionError(paymentErrorMessage(result))
      }
      return
    }
    setActionError(paymentErrorMessage(result))
  }

  function guardExistingIntent() {
    const existing = readActiveStoredIntent(intentKey) || pendingIntentRef.current
    if (!existing) return false
    pendingIntentRef.current = existing
    setPendingIntent(existing)
    setActionError(
      'Já existe uma cobrança aguardando confirmação. Verifique o estado antes de iniciar outra.',
    )
    onOrderRefresh?.()
    return true
  }

  async function startPix() {
    if (submitLockRef.current || submitting || !optionsState.options) return
    if (guardExistingIntent()) return
    submitLockRef.current = true
    setSubmitting(true)
    setActionError('')
    setNotice('')
    let intent = null
    const claimed = await withPaymentClaimLock(
      `amante:payment-claim:${intentKey}`,
      () => {
        if (guardExistingIntent()) return false
        intent = {
          order_id: orderId,
          operation_id: newPaymentOperationId(),
          method: 'pix',
          installments: 1,
          settings_version: optionsState.options.settings_version,
          base_attempt_id: order.payment?.attempt_id ?? '',
          created_at: Date.now(),
        }
        persistPendingIntent(intent)
        return true
      },
    )
    if (!mounted.current) return
    if (!claimed || !intent) {
      submitLockRef.current = false
      setSubmitting(false)
      return
    }
    let result
    try {
      result = await createPaymentAttempt(orderId, {
        operation_id: intent.operation_id,
        method: 'pix',
        settings_version: optionsState.options.settings_version,
      })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    submitLockRef.current = false
    if (isAmbiguousCreateResult(result)) {
      setSubmitting(false)
      setActionError(paymentErrorMessage({ kind: 'network', status: 0 }))
      onOrderRefresh?.()
      return
    }
    clearPendingIntent(intent)
    const fallback = result.kind === 'ok'
      ? { ...result.attempt, pix: null, three_ds: null, sync_error: '' }
      : null
    await applyAttemptResult(result, fallback)
    if (mounted.current) setSubmitting(false)
  }

  async function submitCard(formData) {
    if (
      submitLockRef.current
      || submitting
      || !optionsState.options
      || selectedInstallments === null
    ) {
      return
    }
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
    if (guardExistingIntent()) return
    submitLockRef.current = true
    setSubmitting(true)
    setActionError('')
    setNotice('')
    let intent = null
    const claimed = await withPaymentClaimLock(
      `amante:payment-claim:${intentKey}`,
      () => {
        if (guardExistingIntent()) return false
        intent = {
          order_id: orderId,
          operation_id: newPaymentOperationId(),
          method: 'card',
          installments: plan.installments,
          settings_version: optionsState.options.settings_version,
          base_attempt_id: order.payment?.attempt_id ?? '',
          created_at: Date.now(),
        }
        persistPendingIntent(intent)
        return true
      },
    )
    if (!mounted.current) return
    if (!claimed || !intent) {
      submitLockRef.current = false
      setSubmitting(false)
      return
    }
    let result
    try {
      result = await createPaymentAttempt(orderId, {
        operation_id: intent.operation_id,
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
    submitLockRef.current = false
    if (isAmbiguousCreateResult(result)) {
      setSubmitting(false)
      setActionError(paymentErrorMessage({ kind: 'network', status: 0 }))
      setBrickEpoch(value => value + 1)
      onOrderRefresh?.()
      return
    }
    clearPendingIntent(intent)
    const fallback = result.kind === 'ok'
      ? { ...result.attempt, pix: null, three_ds: null, sync_error: '' }
      : null
    await applyAttemptResult(result, fallback)
    if (mounted.current) setSubmitting(false)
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
  const effectiveAttemptStatus = attempt?.status ?? order.payment?.status
  const hasServerBlockingAttempt = Boolean(
    effectiveAttemptStatus
    && ACTIVE_ATTEMPT_STATUSES.has(effectiveAttemptStatus),
  )
  const hasBlockingAttempt = Boolean(
    pendingIntent || hasServerBlockingAttempt,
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
      <section className="order-detail-section payment-section" aria-labelledby="payment-title">
        <h3 id="payment-title" className="payment-heading"><PaymentIcon name="card" />Pagamento</h3>
        <p className="payment-loading" role="status"><span className="payment-spinner" />Carregando meios de pagamento…</p>
      </section>
    )
  }

  const pendingAlert = pendingIntent ? (
    <AuthAlert tone="info">
      <strong>Cobrança em confirmação.</strong>{' '}
      {recoveryMessage || 'Não gere outra cobrança até confirmar o estado no servidor.'}{' '}
      <button
        className="account-inline"
        type="button"
        onClick={recoverPendingIntent}
        disabled={recoveryChecking}
      >
        {recoveryChecking ? 'Verificando…' : 'Verificar situação'}
      </button>
    </AuthAlert>
  ) : null

  if (optionsState.phase === 'error' || !options) {
    return (
      <section className="order-detail-section" aria-labelledby="payment-title">
        <h3 id="payment-title">Pagamento</h3>
        {pendingAlert}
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
  const failedAttempt = attempt && ['declined', 'expired', 'cancelled'].includes(attempt.status)
  const showFailure = failedAttempt && dismissedResultId !== attempt.attempt_id

  if (!anyMethod && !attempt && !pendingIntent) {
    return null
  }

  return (
    <section className="order-detail-section payment-section" aria-labelledby="payment-title">
      <h3 id="payment-title" className="payment-heading"><PaymentIcon name="card" />Pagamento</h3>
      <p className="payment-intro">Escolha como pagar e confira os itens deste pedido.</p>
      {order.items?.length > 0 && (
        <div className="payment-order-preview" role="group" aria-label="Itens deste pagamento">
          <ul>
            {order.items.map(item => (
              <li key={item.id}>
                <span className="payment-item-thumb" aria-hidden="true">
                  {item.image?.url
                    ? <img src={item.image.url} alt="" loading="lazy" />
                    : <PaymentIcon name="bag" />}
                </span>
                <span className="payment-item-name"><strong>{item.name}</strong><small>{item.quantity} un.</small></span>
                <strong>{formatBRL(item.total_price)}</strong>
              </li>
            ))}
          </ul>
          <p>Total do pedido <strong>{formatBRL(order.total)}</strong></p>
        </div>
      )}
      {submitting && (
        <div className="payment-processing" role="status" aria-live="polite">
          <span className="payment-spinner" />
          <strong>Processando pagamento…</strong>
          <span>Aguarde enquanto verificamos a cobrança.</span>
        </div>
      )}
      {order.payment_review_required && (
        <AuthAlert tone="info">
          <strong>Pagamento em revisão.</strong>{' '}
          {paymentReviewMessage(order.payment?.failure_code)}
        </AuthAlert>
      )}
      {pendingAlert}
      {actionError && <AuthAlert tone="error" autoFocus>{actionError}</AuthAlert>}
      {notice && <AuthAlert tone="info">{notice}</AuthAlert>}
      {brickError && <AuthAlert tone="error">{brickError}</AuthAlert>}
      <PaymentStatusAlert attempt={attempt} />

      {attempt?.status === 'approved' && (
        <div className="payment-outcome payment-outcome--success" role="status">
          <span className="payment-outcome-icon"><PaymentIcon name="check" /></span>
          <h4>Pagamento identificado.</h4>
          <p>O pedido aguarda revisão financeira antes de ser marcado como pago.</p>
          <button className="account-secondary" type="button" onClick={onOrderRefresh}>Verificar pedido</button>
        </div>
      )}
      {showFailure && (
        <div className="payment-outcome payment-outcome--error" role="alert">
          <span className="payment-outcome-icon"><PaymentIcon name="error" /></span>
          <h4>{attempt.status === 'declined' ? 'Pagamento recusado.' : 'Cobrança encerrada.'}</h4>
          <p>{attempt.status === 'declined'
            ? 'Nenhum valor foi confirmado neste pedido. Você pode tentar novamente.'
            : 'Gere uma nova cobrança para tentar novamente.'}</p>
          {anyMethod && (
            <button className="account-secondary" type="button" onClick={() => setDismissedResultId(attempt.attempt_id)}>
              Tentar novamente
            </button>
          )}
        </div>
      )}

      {attempt && ACTIVE_ATTEMPT_STATUSES.has(attempt.status) && (
        <div className="payment-active">
          <p className="payment-summary">
            {paymentMethodLabel(attempt)} · Total{' '}
            <strong>{formatBRL(attempt.total_amount)}</strong>
            {Number(attempt.surcharge_amount) > 0 && (
              <> (acréscimo da loja {formatBRL(attempt.surcharge_amount)})</>
            )}
            {attempt.method === 'pix' && Number(attempt.surcharge_amount) < 0 && (
              <> (desconto Pix de {formatBRL(String(-Number(attempt.surcharge_amount)))})</>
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
              disabled={syncing || submitting}
            >
              {syncing ? 'Verificando…' : 'Verificar pagamento'}
            </button>
          </div>
        </div>
      )}

      {!hasServerBlockingAttempt && anyMethod && effectiveAttemptStatus !== 'approved' && !showFailure && (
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
                    aria-label="Pix"
                    aria-describedby={Number(options.pix.discount_percent) > 0 ? 'pix-discount-description' : undefined}
                    aria-selected={method === 'pix'}
                    disabled={submitting}
                    className={`payment-method-tab ${method === 'pix' ? 'account-submit' : 'account-secondary'}`}
                    onClick={() => {
                      setMethod('pix')
                      setActionError('')
                    }}
                  >
                    <PaymentIcon name="pix" />
                    <span>Pix <small id={Number(options.pix.discount_percent) > 0 ? 'pix-discount-description' : undefined}>{Number(options.pix.discount_percent) > 0
                      ? `${Number(options.pix.discount_percent)}% de desconto · ${formatBRL(options.pix.amount)}`
                      : 'QR Code ou copia e cola'}</small></span>
                  </button>
                )}
                {cardEnabled && (
                  <button
                    type="button"
                    role="tab"
                    aria-label="Cartão de crédito"
                    aria-selected={method === 'card'}
                    disabled={submitting}
                    className={`payment-method-tab ${method === 'card' ? 'account-submit' : 'account-secondary'}`}
                    onClick={() => {
                      setMethod('card')
                      setActionError('')
                    }}
                  >
                    <PaymentIcon name="card" />
                    <span>Cartão de crédito <small>Escolha as parcelas</small></span>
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
                    Valor via Pix: <strong>{formatBRL(options.pix.amount)}</strong>
                    {Number(options.pix.discount_percent) > 0 && (
                      <> com {Number(options.pix.discount_percent)}% de desconto no total do pedido</>
                    )}.
                    O QR Code será válido por {options.pix.expires_minutes} minutos após a geração.
                  </p>
                  <button
                    className="account-submit"
                    type="button"
                    onClick={startPix}
                    disabled={submitting || Boolean(pendingIntent)}
                  >
                    {submitting ? 'Gerando Pix…' : 'Gerar QR Code Pix'}
                  </button>
                </div>
              )}

              {method === 'card' && cardEnabled && (
                <div className="payment-card">
                  <fieldset className="payment-installments">
                    <legend>{card.store_surcharge_enabled ? 'Parcelas e acréscimo da loja' : 'Parcelas'}</legend>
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
                          {Number(row.surcharge_amount) > 0 && (
                            <>
                              {' · '}Acréscimo da loja {formatBRL(row.surcharge_amount)}
                              {' '}({formatRate(row.rate_percent)}%)
                            </>
                          )}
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
                          {' '}em {selectedPlan.installments}x de {formatBRL(selectedPlan.installment_amount)}
                          {Number(selectedPlan.surcharge_amount) > 0
                            ? `, com acréscimo da loja de ${formatBRL(selectedPlan.surcharge_amount)}.`
                            : ', sem acréscimo da loja.'}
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
