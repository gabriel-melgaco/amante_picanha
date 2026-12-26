import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import useClientPage from '../hooks/useClientPage.js'
import { fetchAddress, reviewCheckout } from '../api/clients.js'
import { calculateShippingQuote } from '../api/shippingQuotes.js'
import { quoteErrorMessage } from '../lib/shippingQuoteMessages.js'
import { createOrder } from '../api/orders.js'
import {
  clearOrderIntent,
  newOrderOperationId,
  readOrderIntent,
  saveOrderIntent,
} from '../lib/orderIntent.js'
import { useCart } from '../lib/CartContext.jsx'
import { cartLineUnavailableMessage, formatBRL, formatCents } from '../lib/cart.js'
import { CLIENTS_CHANGED_EVENT } from '../lib/clientEvents.js'
import {
  clearCheckoutIntent,
  markCheckoutIntent,
  checkoutState,
} from '../lib/checkoutIntent.js'
import AuthAlert from '../components/AuthAlert.jsx'
import ClientPageLayout from '../components/ClientPageLayout.jsx'
import {
  AddressBook,
  AddressLines,
} from './Addresses.jsx'
import {
  ConfirmProfile,
  EditProfile,
} from './CustomerData.jsx'

const TYPE_LABELS = {
  PF: 'Pessoa física (PF)',
  PJ: 'Pessoa jurídica (PJ)',
}

const STEPS = ['Carrinho', 'Identificação', 'Dados', 'Endereço', 'Revisão']
const STEP_ICONS = ['cart', 'user', 'document', 'pin', 'check']

const ICON_PATHS = {
  cart: 'M3 4h2l2 11h12l2-8H6M9 20h.01M18 20h.01',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21v-2a8 8 0 0 1 16 0v2',
  document: 'M6 3h9l4 4v14H6zM15 3v5h4M9 12h7M9 16h7',
  pin: 'M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0ZM12 10h.01',
  check: 'M4 12l5 5L20 6',
  bag: 'M4 8h16l-1 13H5L4 8ZM9 9V6a3 3 0 0 1 6 0v3',
  truck: 'M3 6h11v10H3zM14 9h4l3 3v4h-7zM8 19h.01M18 19h.01',
  card: 'M3 6h18v12H3zM3 10h18M7 15h4',
}

function CheckoutIcon({ name }) {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d={ICON_PATHS[name]} />
    </svg>
  )
}

function Steps({ current, onNavigate }) {
  const currentIndex = STEPS.indexOf(current)
  return (
    <ol className="checkout-steps" aria-label="Etapas do checkout">
      {STEPS.map((step, index) => {
        const isCurrent = step === current
        const canGoBack = index < currentIndex
        return (
          <li key={step} aria-current={isCurrent ? 'step' : undefined}>
            {canGoBack ? (
              <button
                type="button"
                className="checkout-step-button"
                onClick={() => onNavigate(step)}
              >
                <span className="checkout-step-icon"><CheckoutIcon name={STEP_ICONS[index]} /></span>
                <span>{step}</span>
              </button>
            ) : (
              <span className="checkout-step-label">
                <span className="checkout-step-icon"><CheckoutIcon name={STEP_ICONS[index]} /></span>
                <span>{step}</span>
              </span>
            )}
          </li>
        )
      })}
    </ol>
  )
}

function ProfileSummary({ profile, onEdit }) {
  const names = profile.person_type === 'PF'
    ? [['Nome', profile.full_name]]
    : [
        ['Razão social', profile.legal_name],
        ['Nome fantasia', profile.trade_name],
        ['Responsável', profile.responsible_name],
      ]
  return (
    <section className="account-section" aria-labelledby="checkout-profile-title">
      <div className="account-toolbar">
        <h2 id="checkout-profile-title" className="checkout-icon-heading"><CheckoutIcon name="user" />Dados do comprador</h2>
        <button className="account-secondary" type="button" onClick={onEdit}>
          Editar dados
        </button>
      </div>
      <div className="customer-identity">
        <p>
          <span className="identity-label">Tipo de pessoa</span>
          <strong>{TYPE_LABELS[profile.person_type]}</strong>
        </p>
        {names.map(([label, value]) => value ? (
          <p key={label}>
            <span className="identity-label">{label}</span>
            <strong>{value}</strong>
          </p>
        ) : null)}
        <p>
          <span className="identity-label">Documento</span>
          <strong>{profile.document_masked}</strong>
        </p>
        <p>
          <span className="identity-label">Telefone</span>
          <strong>{profile.phone}</strong>
        </p>
      </div>
    </section>
  )
}

function addressLabel(address) {
  return address.label || address.street
}

function RecentAddress({ address, onSelect }) {
  return (
    <section className="account-section" aria-labelledby="checkout-recent-title">
      <div className="account-toolbar">
        <h2 id="checkout-recent-title" className="checkout-icon-heading"><CheckoutIcon name="pin" />Adicionado agora</h2>
        <button
          className="account-secondary"
          type="button"
          aria-label={`Selecionar endereço recém-adicionado ${addressLabel(address)}`}
          onClick={() => onSelect(address)}
        >
          Selecionar
        </button>
      </div>
      <div className="address-card">
        <h3>{address.label || 'Endereço'}</h3>
        <AddressLines address={address} />
      </div>
    </section>
  )
}

function isProviderInvalidResponse(result) {
  return (
    result?.kind === 'provider_invalid_response'
    || (
      result?.kind === 'invalid_response'
      && result?.code === 'melhor_envio_invalid_response'
    )
  )
}

function orderErrorMessage(result) {
  if (isProviderInvalidResponse(result)) {
    return 'O Melhor Envio retornou uma resposta inválida. Tente confirmar novamente.'
  }
  switch (result?.kind) {
    case 'quote_changed':
      return 'Os dados do frete mudaram. Escolha novamente uma opção e confirme o pedido.'
    case 'quote_expired':
      return 'A cotação expirou. Calcule o frete novamente.'
    case 'item_unavailable':
      return 'Um ou mais itens do carrinho ficaram indisponíveis. Revise o carrinho e calcule o frete novamente.'
    case 'packing_unavailable':
      return 'Não foi possível montar os volumes do carrinho para envio.'
    case 'no_options':
      return 'Nenhuma opção de frete está disponível para este endereço.'
    case 'option_unavailable':
      return 'A opção de frete escolhida não está mais disponível. Calcule o frete novamente.'
    case 'origin_unavailable':
      return 'A origem de envio ainda não está configurada.'
    case 'operation_conflict':
      return 'Esta confirmação já foi usada com outros dados. Calcule o frete e tente novamente.'
    case 'operation_in_progress':
      return 'A confirmação deste pedido ainda está em andamento. Tente novamente em instantes.'
    case 'reauthorization_required':
      return 'A conexão com o Melhor Envio precisa ser reautorizada pelo administrador.'
    case 'disabled':
    case 'not_configured':
    case 'not_connected':
      return 'A confirmação de frete não está disponível no momento.'
    case 'provider_timeout':
      return 'O Melhor Envio demorou para responder. Tente confirmar novamente.'
    case 'provider_unavailable':
      return 'O serviço de frete está indisponível no momento. Tente novamente.'
    case 'rate_limited':
      return 'Muitas tentativas em pouco tempo. Aguarde antes de tentar novamente.'
    case 'profile_required':
    case 'profile_incomplete':
    case 'address_incomplete':
      return 'Revise o cadastro e o endereço antes de confirmar o pedido.'
    case 'timeout':
    case 'network':
    case 'server':
      return 'Não foi possível confirmar se o pedido foi criado. Tente confirmar novamente; o carrinho foi mantido.'
    case 'invalid_response':
      return 'Não foi possível confirmar se o pedido foi criado. Recarregue a página e verifique o pedido pendente; o carrinho foi mantido.'
    case 'csrf':
      return 'Sua sessão de segurança expirou. Tente confirmar novamente.'
    case 'anonymous':
    case 'inactive':
    case 'verification_required':
      return 'Sua sessão mudou. Entre novamente para confirmar o pedido.'
    case 'amount_unavailable':
      return 'O valor deste pedido excede o limite permitido.'
    case 'conflict':
    case 'validation':
    case 'invalid':
    case 'too_large':
    default:
      return 'Não foi possível confirmar o pedido agora. O carrinho foi mantido.'
  }
}

function isUncertainOrderFailure(result) {
  if (isProviderInvalidResponse(result)) return false
  return [
    'timeout',
    'network',
    'server',
    'invalid_response',
    'operation_in_progress',
  ].includes(result?.kind)
}

function toQuoteItem(item) {
  const payload = {
    listing_id: item.listingId,
    kind: item.kind,
    quantity: item.quantity,
  }
  if (item.kind === 'single') {
    payload.variant_id = item.variantId
    payload.options = (item.options ?? []).map(answer => (
      Object.hasOwn(answer, 'choiceId')
        ? { option_id: answer.optionId, choice_id: answer.choiceId }
        : { option_id: answer.optionId, text: answer.text }
    ))
  }
  return payload
}

function ReviewedData({
  profile,
  address,
  lines,
  quote,
  selectedServiceId,
  onSelectService,
  onCalculateQuote,
  onConfirmOrder,
  canConfirmOrder,
  orderSubmission,
}) {
  const names = profile.person_type === 'PF'
    ? [['Nome', profile.full_name]]
    : [
        ['Razão social', profile.legal_name],
        ['Nome fantasia', profile.trade_name],
        ['Responsável', profile.responsible_name],
      ]
  const selectedOption = quote.phase === 'ready' && quote.quote
    ? quote.quote.options.find(option => option.service_id === selectedServiceId) ?? null
    : null
  return (
    <section
      className="checkout-review-card"
      aria-labelledby="checkout-reviewed-title"
    >
      <h2 id="checkout-reviewed-title" tabIndex={-1} className="checkout-icon-heading">
        <CheckoutIcon name="check" />Dados revisados
      </h2>
      <p className="checkout-review-intro">
        Confira o pedido e escolha o frete. Após confirmar, o pedido fica aguardando pagamento.
      </p>

      <div className="checkout-review-grid">
        <aside className="checkout-review-aside" aria-label="Resumo do pedido">
          <div className="checkout-review-items">
            <h3 className="checkout-icon-heading"><CheckoutIcon name="bag" />Resumo do pedido</h3>
            <ul>
              {lines.map(line => {
                const optionLabels = Array.isArray(line.optionLabels) ? line.optionLabels : []
                return (
                  <li key={line.key}>
                    <span className="checkout-item-thumb" aria-hidden="true">
                      {line.image ? <img src={line.image} alt="" loading="lazy" /> : <CheckoutIcon name="bag" />}
                    </span>
                    <span className="checkout-item-name">
                      {line.name}{line.detail ? ` — ${line.detail}` : ''}
                      {optionLabels.length > 0 && (
                        <small className="checkout-item-options">
                          {optionLabels.join(' · ')}
                        </small>
                      )}
                    </span>
                    <span className="checkout-item-quantity">{line.quantity} un.</span>
                  </li>
                )
              })}
            </ul>
            <div className="checkout-quote-summary" aria-live="polite">
              <p>
                <span>Subtotal</span>
                <strong>{quote.phase === 'ready' && quote.quote
                  ? formatBRL(quote.quote.subtotal)
                  : formatCents(lines.reduce((total, line) => total + line.unitTotalCents, 0))}</strong>
              </p>
              <p>
                <span>Frete</span>
                <strong>{selectedOption ? formatBRL(selectedOption.custom_price) : 'A calcular'}</strong>
              </p>
              <p className="checkout-total">
                <span>Total estimado</span>
                <strong>{selectedOption ? formatBRL(selectedOption.total_estimated) : 'Após escolher o frete'}</strong>
              </p>
            </div>
          </div>
        </aside>

        <div className="checkout-review-main">
          <h3 className="checkout-review-buyer-title checkout-icon-heading"><CheckoutIcon name="user" />Dados do comprador</h3>
          <div className="customer-identity">
            <p>
              <span className="identity-label">Tipo de pessoa</span>
              <strong>{TYPE_LABELS[profile.person_type]}</strong>
            </p>
            {names.map(([label, value]) => value ? (
              <p key={label}>
                <span className="identity-label">{label}</span>
                <strong>{value}</strong>
              </p>
            ) : null)}
            <p>
              <span className="identity-label">Documento</span>
              <strong>{profile.document_masked}</strong>
            </p>
            <p>
              <span className="identity-label">Telefone</span>
              <strong>{profile.phone}</strong>
            </p>
          </div>

          <div className="checkout-review-address">
            <h3 className="checkout-icon-heading"><CheckoutIcon name="pin" />Endereço escolhido</h3>
            <AddressLines address={address} />
          </div>

          <section className="checkout-freight" aria-labelledby="checkout-freight-title">
            <h3 id="checkout-freight-title" className="checkout-icon-heading"><CheckoutIcon name="truck" />Frete</h3>
            {quote.phase === 'idle' && (
              <>
                <p>Calcule o frete para ver as opções disponíveis para este endereço.</p>
                <div className="account-actions">
                  <button
                    className="account-submit"
                    type="button"
                    onClick={onCalculateQuote}
                  >
                    Calcular frete
                  </button>
                </div>
              </>
            )}
            {quote.phase === 'loading' && (
              <>
                <p className="account-pending" role="status">Calculando frete…</p>
                <div className="account-actions">
                  <button className="account-submit" type="button" disabled>
                    Calculando…
                  </button>
                </div>
              </>
            )}
            {quote.phase === 'expired' && (
              <>
                <p className="field-error" role="alert">
                  {quote.message || 'A cotação expirou. Calcule o frete novamente.'}
                </p>
                <div className="account-actions">
                  <button
                    className="account-submit"
                    type="button"
                    onClick={onCalculateQuote}
                  >
                    Calcular frete novamente
                  </button>
                </div>
              </>
            )}
            {quote.phase === 'error' && (
              <>
                <p className="field-error" role="alert">{quote.message}</p>
                <div className="account-actions">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={onCalculateQuote}
                  >
                    Tentar calcular novamente
                  </button>
                </div>
              </>
            )}
            {quote.phase === 'ready' && quote.quote && (
              <div className="checkout-quote">
                <fieldset className="checkout-quote-options">
                  <legend>Escolha o serviço de frete</legend>
                  {quote.quote.options.map(option => {
                    const checked = selectedServiceId === option.service_id
                    return (
                      <label
                        key={option.service_id}
                        className={`checkout-quote-option${checked ? ' is-selected' : ''}`}
                      >
                        <input
                          type="radio"
                          name="shipping-quote-option"
                          value={option.service_id}
                          checked={checked}
                          disabled={orderSubmission.phase === 'submitting'}
                          onChange={() => onSelectService(option.service_id)}
                        />
                        <span className="checkout-quote-option-body">
                          <strong>{option.company_name} — {option.service_name}</strong>
                          <span>
                            {formatBRL(option.custom_price)} · Prazo estimado:{' '}
                            {option.custom_delivery_time} dia(s)
                          </span>
                        </span>
                      </label>
                    )
                  })}
                </fieldset>
                {!selectedOption && (
                  <p className="account-pending">
                    Selecione um serviço de frete para ver o total estimado.
                  </p>
                )}
                <p className="field-hint">
                  O frete será recalculado ao confirmar o pedido.
                </p>
              </div>
            )}
          </section>

          <div className="checkout-placeholder">
            <h3 className="checkout-icon-heading"><CheckoutIcon name="card" />Pagamento</h3>
            <p>
              Após confirmar o pedido, escolha Pix à vista ou cartão de crédito
              à vista ou parcelado na tela do pedido.
            </p>
          </div>

          <div className="checkout-finalize">
            {(orderSubmission.phase === 'error' || orderSubmission.phase === 'uncertain') && orderSubmission.message && (
              <p className="field-error" role="alert">{orderSubmission.message}</p>
            )}
            <button
              className="account-submit"
              type="button"
              disabled={!canConfirmOrder}
              onClick={onConfirmOrder}
              aria-describedby={canConfirmOrder ? undefined : 'checkout-finalize-note'}
            >
              {orderSubmission.phase === 'submitting'
                ? 'Confirmando pedido…'
                : orderSubmission.phase === 'uncertain'
                  ? 'Tentar confirmar novamente'
                  : 'Confirmar pedido'}
            </button>
            {!canConfirmOrder && (
              <p id="checkout-finalize-note" className="account-pending">
                Calcule o frete e escolha um serviço para continuar.
              </p>
            )}
          </div>
        </div>
      </div>
    </section>
  )
}

export function CheckoutRedirect() {
  const location = useLocation()
  return <Navigate to="/checkout" replace state={location.state} />
}

export default function Checkout({ catalogStatus, onRetryCatalog }) {
  const cart = useCart()
  const client = useClientPage()
  const reloadClient = client.reload
  const location = useLocation()
  const navigate = useNavigate()
  const [selected, setSelected] = useState(null)
  const [addressStep, setAddressStep] = useState(false)
  const [recentAddress, setRecentAddress] = useState(null)
  const [editingProfile, setEditingProfile] = useState(false)
  const [notice, setNotice] = useState(null)
  const [review, setReview] = useState({ phase: 'idle' })
  const [reviewMessage, setReviewMessage] = useState('')
  const [profileWriteUncertain, setProfileWriteUncertain] = useState(false)
  const [profileSync, setProfileSync] = useState({ phase: 'idle' })
  const [editingAddress, setEditingAddress] = useState(false)
  const [addressRevision, setAddressRevision] = useState(0)
  const [editRequest, setEditRequest] = useState(null)
  const [quote, setQuote] = useState({
    phase: 'idle',
    quote: null,
    kind: null,
    code: null,
    message: '',
  })
  const [selectedServiceId, setSelectedServiceId] = useState(null)
  const [orderSubmission, setOrderSubmission] = useState({
    phase: 'idle',
    kind: null,
    message: '',
  })
  const [pendingOperation, setPendingOperation] = useState(null)
  const ownerId = client.user?.id ?? null
  const ownerIdRef = useRef(ownerId)
  const previousOwner = useRef(ownerId)
  const wasReady = useRef(false)
  const mounted = useRef(true)
  const reviewEpoch = useRef(0)
  const reviewController = useRef(null)
  const profileSyncEpoch = useRef(0)
  const quoteEpoch = useRef(0)
  const quoteController = useRef(null)
  const quoteTimer = useRef(null)
  const quoteContextRef = useRef(null)
  const submittingOrder = useRef(false)
  const orderEpoch = useRef(0)
  const orderController = useRef(null)
  const cartItems = Array.isArray(cart.items)
    ? cart.items
    : (cart.listingItems ?? [])
  const {
    listingLines = [],
    listingStatus = 'idle',
    retryListingItems,
  } = cart
  const cartKey = [
    cart.blocked ? 'legacy' : 'clean',
    ...cartItems.map(({ key, quantity }) => `${key}:${quantity}`),
  ].sort().join('|')
  const previousCartKey = useRef(cartKey)

  // Legacy mock/v1 items are kept in storage but never enter the review or a quote.
  const unavailableLines = listingLines.filter(line => line.status !== 'ok')
  const cartReady = !cart.blocked && (
    cartItems.length === 0
    || (
      listingStatus === 'ready'
      && unavailableLines.length === 0
      && listingLines.length === cartItems.length
    )
  )
  const hasValidCart = !cart.blocked
    && cartItems.length > 0
    && listingStatus === 'ready'
    && unavailableLines.length === 0
    && listingLines.length === cartItems.length

  const clearQuoteTimer = useCallback(() => {
    if (quoteTimer.current !== null) {
      clearTimeout(quoteTimer.current)
      quoteTimer.current = null
    }
  }, [])

  const invalidateQuote = useCallback((message = '', phase = 'idle') => {
    quoteEpoch.current += 1
    quoteController.current?.abort()
    quoteController.current = null
    clearQuoteTimer()
    setSelectedServiceId(null)
    setQuote({ phase, quote: null, kind: null, code: null, message })
  }, [clearQuoteTimer])

  const applyReadyQuote = useCallback((nextQuote) => {
    clearQuoteTimer()
    setSelectedServiceId(null)
    const expiresMs = Date.parse(nextQuote.expires_at)
    const delay = expiresMs - Date.now()
    if (!Number.isFinite(expiresMs) || delay <= 0) {
      setQuote({
        phase: 'expired',
        quote: null,
        kind: null,
        code: null,
        message: 'A cotação expirou. Calcule o frete novamente.',
      })
      return
    }
    setQuote({
      phase: 'ready',
      quote: nextQuote,
      kind: null,
      code: null,
      message: '',
    })
    quoteTimer.current = setTimeout(() => {
      if (!mounted.current) return
      invalidateQuote(
        'A cotação expirou. Calcule o frete novamente.',
        'expired',
      )
    }, Math.min(delay, 2147483647))
  }, [clearQuoteTimer, invalidateQuote])

  const invalidateReview = useCallback((message = '') => {
    reviewEpoch.current += 1
    reviewController.current?.abort()
    reviewController.current = null
    invalidateQuote()
    setReview({ phase: 'idle' })
    setReviewMessage(message)
  }, [invalidateQuote])

  const syncProfile = useCallback(async () => {
    const version = ++profileSyncEpoch.current
    const syncOwner = ownerIdRef.current
    const syncProfileId = client.profile?.id ?? null
    setProfileSync({ phase: 'checking' })
    const result = await reloadClient({ quiet: true })
    if (
      !mounted.current
      || version !== profileSyncEpoch.current
      || ownerIdRef.current !== syncOwner
    ) {
      return
    }
    if (result.kind === 'ok') {
      if (result.profile === null || result.profile.id !== syncProfileId) {
        setEditingAddress(false)
        setEditRequest(null)
        setProfileWriteUncertain(false)
      }
      setProfileSync({ phase: 'idle' })
      return
    }
    // A superseded read means another load now owns the profile state.
    setProfileSync({
      phase: result.kind === 'stale' || result.kind === 'aborted' ? 'idle' : 'error',
    })
  }, [reloadClient, client.profile?.id])

  useEffect(() => {
    mounted.current = true
    document.getElementById('account-title')?.focus()
    return () => {
      mounted.current = false
      reviewEpoch.current += 1
      reviewController.current?.abort()
      quoteEpoch.current += 1
      quoteController.current?.abort()
      orderEpoch.current += 1
      orderController.current?.abort()
      submittingOrder.current = false
      clearQuoteTimer()
    }
  }, [clearQuoteTimer])

  useEffect(() => {
    if (client.view === 'anonymous' || client.view === 'verification') {
      markCheckoutIntent()
    }
  }, [client.view])

  useEffect(() => {
    if (client.view === 'ready') clearCheckoutIntent()
  }, [client.view])

  useEffect(() => {
    ownerIdRef.current = ownerId
  }, [ownerId])

  useEffect(() => {
    if (previousOwner.current === ownerId) return
    previousOwner.current = ownerId
    profileSyncEpoch.current += 1
    setProfileSync({ phase: 'idle' })
    setSelected(null)
    setAddressStep(false)
    setRecentAddress(null)
    setEditingProfile(false)
    setNotice(null)
    setProfileWriteUncertain(false)
    setEditingAddress(false)
    setEditRequest(null)
    setOrderSubmission({ phase: 'idle', kind: null, message: '' })
    invalidateReview('')
  }, [ownerId, invalidateReview])

  useEffect(() => {
    orderEpoch.current += 1
    orderController.current?.abort()
    orderController.current = null
    setPendingOperation(ownerId ? readOrderIntent(ownerId) : null)
    setOrderSubmission({ phase: 'idle', kind: null, message: '' })
    submittingOrder.current = false
  }, [ownerId])

  useEffect(() => {
    if (client.view === 'ready') {
      wasReady.current = true
      return
    }
    if (!wasReady.current) return
    // The page left its confirmed state (logout, account change, revoked
    // access or a failed reload): private state must not survive it.
    wasReady.current = false
    profileSyncEpoch.current += 1
    setProfileSync({ phase: 'idle' })
    setSelected(null)
    setAddressStep(false)
    setRecentAddress(null)
    setEditingProfile(false)
    setNotice(null)
    setProfileWriteUncertain(false)
    setEditingAddress(false)
    setEditRequest(null)
    invalidateReview('')
  }, [client.view, invalidateReview])

  useEffect(() => {
    if (previousCartKey.current === cartKey) return
    previousCartKey.current = cartKey
    if (review.phase === 'ready' || review.phase === 'loading') {
      invalidateReview('Os itens do carrinho mudaram. Revise os dados novamente.')
    }
  }, [cartKey, review.phase, invalidateReview])

  useEffect(() => {
    function handleExternalChange(event) {
      const detail = event.detail ?? {}
      if (detail.kind === 'profile') {
        setProfileWriteUncertain(detail.uncertain === true)
        invalidateReview('Os dados do comprador mudaram. Revise os dados novamente.')
        syncProfile()
        return
      }
      if (detail.kind !== 'address') return

      setAddressRevision(current => current + 1)
      invalidateReview('Os endereços da conta mudaram. Revise os dados novamente.')
      if (detail.id !== selected?.address.id) return
      if (detail.uncertain === true) {
        setSelected(null)
        setEditRequest(null)
        return
      }
      const fetchOwner = ownerId
      fetchAddress(detail.id).then(result => {
        if (!mounted.current || ownerIdRef.current !== fetchOwner) return
        if (result.kind === 'ok') {
          setSelected(current => (
            current?.address.id === detail.id
              ? { ownerId: fetchOwner, address: result.address }
              : current
          ))
        } else if (result.kind === 'not_found') {
          setSelected(current => (
            current?.address.id === detail.id ? null : current
          ))
        }
      })
    }

    window.addEventListener(CLIENTS_CHANGED_EVENT, handleExternalChange)
    return () => window.removeEventListener(CLIENTS_CHANGED_EVENT, handleExternalChange)
  }, [selected?.address.id, ownerId, syncProfile, invalidateReview])

  useEffect(() => {
    if (review.phase !== 'ready') return
    document.getElementById('checkout-reviewed-title')?.focus()
  }, [review.phase])

  function handleProfileSaved(profile, message, tone = 'success') {
    const hadReview = review.phase === 'ready' || review.phase === 'loading'
    profileSyncEpoch.current += 1
    setProfileSync({ phase: 'idle' })
    client.setProfile(profile)
    setEditingProfile(false)
    setEditRequest(null)
    setNotice(message ? { message, tone } : null)
    invalidateReview(
      hadReview
        ? 'Os dados do comprador mudaram. Revise os dados novamente.'
        : '',
    )
    if (tone !== 'error') setProfileWriteUncertain(false)
  }

  function handleProfileWriteUncertain() {
    setProfileWriteUncertain(true)
    invalidateReview('A alteração do cadastro está pendente de verificação. Aguarde para revisar novamente.')
  }

  function handleNotice(message, tone = 'success') {
    setNotice(message ? { message, tone } : null)
  }

  function handleAddressSaved(address, editedId) {
    setEditRequest(null)
    if (editedId === null) {
      setRecentAddress(address)
      return
    }
    if (selected?.address.id === editedId) {
      setSelected({ ownerId, address })
      invalidateReview('O endereço escolhido foi alterado. Revise os dados novamente.')
    }
  }

  function handleAddressWritingChange(active) {
    setEditingAddress(active)
    if (active) {
      invalidateReview('Conclua a edição do endereço antes de revisar os dados.')
    } else {
      setReviewMessage('')
    }
  }

  function handleAddressWriteUncertain(operation) {
    setEditRequest(null)
    const selectedEdit = (
      operation.kind === 'edit'
      && operation.addressID === selected?.address.id
    )
    if (selectedEdit) {
      setSelected(null)
      invalidateReview('A edição do endereço está pendente de verificação. Selecione-o novamente depois.')
      return
    }
    invalidateReview('A gravação de um endereço está pendente de verificação. Aguarde antes de revisar.')
  }

  function selectAddress(address) {
    if (!ownerId) return
    setSelected({ ownerId, address })
    setAddressStep(false)
    setRecentAddress(null)
    setEditRequest(null)
    invalidateReview('')
  }

  async function requestReview() {
    if (
      !selected
      || selected.ownerId !== ownerId
      || profileWriteUncertain
      || profileSync.phase !== 'idle'
      || editingProfile
      || editingAddress
      || !cartReady
      || review.phase === 'loading'
    ) {
      return
    }
    const addressId = selected.address.id
    const version = ++reviewEpoch.current
    reviewController.current?.abort()
    const controller = new AbortController()
    reviewController.current = controller
    invalidateQuote()
    setAddressStep(false)
    setEditRequest(null)
    setReview({ phase: 'loading' })
    setReviewMessage('')

    let result
    try {
      result = await reviewCheckout(addressId, { signal: controller.signal })
    } catch {
      result = { kind: 'invalid_response', status: 0 }
    }
    if (!mounted.current || version !== reviewEpoch.current) return
    reviewController.current = null

    if (result.kind === 'ok') {
      if (result.address.id !== addressId || selected.ownerId !== ownerId) {
        invalidateReview('A seleção mudou. Revise os dados novamente.')
        return
      }
      setReview({
        phase: 'ready',
        profile: result.profile,
        address: result.address,
      })
      return
    }
    if (result.kind === 'aborted') return

    if (result.kind === 'not_found') {
      setSelected(null)
      setAddressRevision(current => current + 1)
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('O endereço escolhido não foi encontrado. Selecione outro endereço.')
      return
    }
    if (result.kind === 'profile_required') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Confirme o cadastro comercial antes de revisar os dados.')
      await client.reload()
      return
    }
    if (result.kind === 'profile_incomplete') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Complete os dados do comprador para revisar os dados.')
      return
    }
    if (result.kind === 'address_incomplete') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Complete o endereço escolhido para revisar os dados.')
      return
    }
    if (['anonymous', 'verification_required', 'inactive', 'forbidden'].includes(result.kind)) {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Sua sessão mudou. Entre novamente para revisar os dados.')
      await client.reload()
      return
    }
    if (result.kind === 'csrf') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Sua sessão de segurança expirou. Tente revisar novamente.')
      return
    }
    setReview({ phase: 'error', kind: result.kind })
    if (['disabled', 'timeout', 'network', 'server', 'invalid_response', 'http'].includes(result.kind)) {
      setReviewMessage('Não foi possível revisar os dados agora. Seu carrinho e a seleção foram mantidos.')
      return
    }
    setReviewMessage('Não foi possível revisar os dados. Tente novamente.')
  }

  useEffect(() => {
    quoteContextRef.current = {
      ownerId,
      addressId: selected && selected.ownerId === ownerId ? selected.address.id : null,
      cartKey,
      reviewPhase: review.phase,
      reviewAddressId: review.address?.id ?? null,
    }
  }, [ownerId, selected, cartKey, review])

  async function requestQuote() {
    if (
      !selected
      || selected.ownerId !== ownerId
      || review.phase !== 'ready'
      || selected.address.id !== review.address.id
      || profileWriteUncertain
      || profileSync.phase !== 'idle'
      || editingProfile
      || editingAddress
      || cart.blocked
      || !cartReady
      || cartItems.length === 0
      || quote.phase === 'loading'
    ) {
      return
    }
    const addressId = selected.address.id
    const snapshot = {
      ownerId,
      addressId,
      cartKey,
      reviewPhase: review.phase,
      reviewAddressId: review.address.id,
    }
    const version = ++quoteEpoch.current
    quoteController.current?.abort()
    const controller = new AbortController()
    quoteController.current = controller
    clearQuoteTimer()
    setSelectedServiceId(null)
    setQuote({ phase: 'loading', quote: null, kind: null, code: null, message: '' })

    let result
    try {
      result = await calculateShippingQuote({
        address_id: addressId,
        items: cartItems.map(toQuoteItem),
      }, { signal: controller.signal })
    } catch {
      result = { kind: 'invalid_response', status: 0 }
    }
    if (!mounted.current || version !== quoteEpoch.current) return
    quoteController.current = null
    const current = quoteContextRef.current
    if (
      result.kind === 'aborted'
      || !current
      || current.ownerId !== snapshot.ownerId
      || current.addressId !== snapshot.addressId
      || current.cartKey !== snapshot.cartKey
      || current.reviewPhase !== 'ready'
      || current.reviewAddressId !== snapshot.addressId
    ) {
      return
    }
    if (result.kind === 'ok') {
      applyReadyQuote(result.quote)
      return
    }
    const message = quoteErrorMessage(result)
    setQuote({
      phase: 'error',
      quote: null,
      kind: result.kind ?? null,
      code: result.code ?? null,
      message,
    })
    if (['anonymous', 'inactive', 'verification_required'].includes(result.kind)) {
      await client.reload()
    }
  }

  function selectQuoteService(serviceId) {
    if (quote.phase !== 'ready' || !quote.quote) return
    if (!quote.quote.options.some(option => option.service_id === serviceId)) return
    setSelectedServiceId(serviceId)
  }

  async function submitOrderIntent(intent, { recovery = false } = {}) {
    if (submittingOrder.current) return
    submittingOrder.current = true
    const version = ++orderEpoch.current
    orderController.current?.abort()
    const controller = new AbortController()
    orderController.current = controller
    setOrderSubmission({
      phase: 'submitting',
      kind: null,
      message: '',
      recovery,
    })
    let result
    try {
      result = await createOrder({
        quote_id: intent.quote_id,
        service_id: intent.service_id,
        operation_id: intent.operation_id,
      }, { signal: controller.signal })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current || version !== orderEpoch.current) {
      submittingOrder.current = false
      return
    }
    orderController.current = null
    submittingOrder.current = false
    if (result.kind === 'aborted') {
      setOrderSubmission({ phase: 'idle', kind: null, message: '' })
      return
    }
    if (result.kind === 'ok') {
      orderEpoch.current += 1
      clearOrderIntent()
      setPendingOperation(null)
      setOrderSubmission({ phase: 'success', kind: null, message: '' })
      cart.clearListingCart?.()
      window.scrollTo({ top: 0 })
      navigate(`/account/orders/${result.order.order_id}`, { replace: true })
      return
    }
    if (result.kind === 'quote_changed') {
      clearOrderIntent()
      setPendingOperation(null)
      quoteEpoch.current += 1
      quoteController.current?.abort()
      quoteController.current = null
      applyReadyQuote(result.quote)
      setOrderSubmission({
        phase: 'error',
        kind: 'quote_changed',
        message: orderErrorMessage(result),
      })
      return
    }
    if (result.kind === 'quote_expired') {
      clearOrderIntent()
      setPendingOperation(null)
      invalidateQuote(
        'A cotação expirou. Calcule o frete novamente.',
        'expired',
      )
      setOrderSubmission({
        phase: 'error',
        kind: 'quote_expired',
        message: orderErrorMessage(result),
      })
      return
    }
    const uncertain = isUncertainOrderFailure(result)
    if (!uncertain) {
      clearOrderIntent()
      setPendingOperation(null)
    } else {
      setPendingOperation(intent)
    }
    setOrderSubmission({
      phase: uncertain ? 'uncertain' : 'error',
      kind: result.kind ?? null,
      message: orderErrorMessage(result),
    })
    if (['anonymous', 'inactive', 'verification_required'].includes(result.kind)) {
      await client.reload()
    }
  }

  async function confirmOrder() {
    if (
      quote.phase === 'ready'
      && quote.quote
      && Date.parse(quote.quote.expires_at) <= Date.now()
    ) {
      invalidateQuote(
        'A cotação expirou. Calcule o frete novamente.',
        'expired',
      )
      return
    }
    if (
      submittingOrder.current
      || !ownerId
      || !selected
      || selected.ownerId !== ownerId
      || review.phase !== 'ready'
      || review.address?.id !== selected.address.id
      || quote.phase !== 'ready'
      || !quote.quote
      || !quote.quote.options.some(option => option.service_id === selectedServiceId)
      || Date.parse(quote.quote.expires_at) <= Date.now()
      || profileWriteUncertain
      || profileSync.phase !== 'idle'
      || editingProfile
      || editingAddress
      || cart.blocked
      || !cartReady
      || cartItems.length === 0
    ) {
      return
    }
    const quoteId = quote.quote.quote_id
    const matchesPending = (
      pendingOperation
      && pendingOperation.userId === ownerId
      && pendingOperation.quote_id === quoteId
      && pendingOperation.service_id === selectedServiceId
    )
    if (pendingOperation && !matchesPending) return
    const operationId = matchesPending
      ? pendingOperation.operation_id
      : newOrderOperationId()
    const fallbackIntent = {
      version: 1,
      userId: ownerId,
      quote_id: quoteId,
      service_id: selectedServiceId,
      operation_id: operationId,
    }
    const intent = saveOrderIntent({
      userId: ownerId,
      quoteId,
      serviceId: selectedServiceId,
      operationId,
    }) ?? fallbackIntent
    setPendingOperation(intent)
    await submitOrderIntent(intent)
  }

  async function resumePendingOrder() {
    if (submittingOrder.current || !ownerId) return
    const intent = pendingOperation && pendingOperation.userId === ownerId
      ? pendingOperation
      : readOrderIntent(ownerId)
    if (!intent) {
      setPendingOperation(null)
      return
    }
    setPendingOperation(intent)
    await submitOrderIntent(intent, { recovery: true })
  }

  function canConfirmCurrentOrder() {
    return Boolean(
      orderSubmission.phase !== 'submitting'
      && ownerId
      && selected
      && selected.ownerId === ownerId
      && review.phase === 'ready'
      && review.address?.id === selected.address.id
      && quote.phase === 'ready'
      && quote.quote
      && quote.quote.options.some(option => option.service_id === selectedServiceId)
      && (
        !pendingOperation
        || (
          pendingOperation.userId === ownerId
          && pendingOperation.quote_id === quote.quote.quote_id
          && pendingOperation.service_id === selectedServiceId
        )
      )
      && !profileWriteUncertain
      && profileSync.phase === 'idle'
      && !editingProfile
      && !editingAddress
      && !cart.blocked
      && cartReady
      && cartItems.length > 0
    )
  }

  const canConfirmOrder = canConfirmCurrentOrder()

  function editProfileFromReview() {
    invalidateReview('Revise os dados depois da edição.')
    setEditRequest(null)
    setAddressStep(false)
    setEditingProfile(true)
  }

  function backToCart() {
    document.getElementById('cart')?.showModal()
  }

  function goToStep(step) {
    if (step === 'Carrinho') {
      backToCart()
      return
    }
    if (step === 'Identificação') {
      navigate('/account')
      return
    }
    if (client.view !== 'ready' || !client.profile) return
    if (step === 'Dados') {
      editProfileFromReview()
      return
    }
    if (step === 'Endereço') {
      invalidateReview('')
      setEditingProfile(false)
      setAddressStep(true)
    }
  }

  let body
  let view = client.view

  if (catalogStatus === 'loading') {
    view = 'ready'
    body = <p className="account-pending" role="status">Carregando o catálogo…</p>
  } else if (catalogStatus === 'error') {
    view = 'ready'
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          Não foi possível carregar o catálogo.
        </AuthAlert>
        <p className="account-pending">
          Seus itens continuam no carrinho. Tente carregar os detalhes novamente.
        </p>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={onRetryCatalog}>
            Tentar de novo
          </button>
        </div>
      </>
    )
  } else if (cart.blocked) {
    view = 'ready'
    body = (
      <section className="account-section" aria-labelledby="checkout-legacy-title">
        <h2 id="checkout-legacy-title">
          Há itens antigos no carrinho
        </h2>
        <AuthAlert tone="error" autoFocus>
          Itens de um catálogo anterior não podem ser cotados nem comprados,
          mesmo quando o identificador coincide com um anúncio atual. Remova-os
          ou recrie o item pelo anúncio atual no carrinho para continuar; eles
          não são migrados automaticamente.
        </AuthAlert>
        <p>
          <button
            className="account-secondary"
            type="button"
            onClick={backToCart}
          >
            Abrir carrinho
          </button>
          {' '}
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      </section>
    )
  } else if (cartItems.length > 0 && listingStatus === 'loading') {
    view = 'ready'
    body = (
      <p className="account-pending" role="status">Carregando itens do carrinho…</p>
    )
  } else if (listingStatus === 'error') {
    view = 'ready'
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          Não foi possível carregar os itens do carrinho.
        </AuthAlert>
        <p className="account-pending">
          Seus itens continuam no carrinho. Tente carregar os detalhes novamente.
        </p>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={retryListingItems}>
            Tentar de novo
          </button>
        </div>
      </>
    )
  } else if (cartItems.length === 0) {
    view = 'ready'
    body = (
      <section className="account-section" aria-labelledby="checkout-empty-title">
        <h2 id="checkout-empty-title">Seu carrinho está vazio.</h2>
        <p className="account-pending">
          Adicione uma faca ou outro item ao carrinho para continuar.
        </p>
        <p>
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      </section>
    )
  } else if (unavailableLines.length > 0) {
    view = 'ready'
    body = (
      <section className="account-section" aria-labelledby="checkout-unavailable-title">
        <h2 id="checkout-unavailable-title">Itens indisponíveis no carrinho</h2>
        <AuthAlert tone="error" autoFocus>
          Alguns itens não podem ser comprados agora. Ajuste o carrinho para continuar.
        </AuthAlert>
        <ul className="checkout-unavailable-list">
          {unavailableLines.map(line => (
            <li key={line.key}>
              <strong>{line.name}</strong> — {cartLineUnavailableMessage(line)}
            </li>
          ))}
        </ul>
        <p>
          <button className="account-secondary" type="button" onClick={backToCart}>
            Abrir carrinho
          </button>
          {' '}
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      </section>
    )
  } else if (client.view === 'ready') {
    body = (
      <>
        {notice && <AuthAlert tone={notice.tone ?? 'success'} autoFocus>{notice.message}</AuthAlert>}
        {pendingOperation && (
          <section className="checkout-recovery" aria-labelledby="checkout-recovery-title">
            <h2 id="checkout-recovery-title">Pedido pendente de confirmação</h2>
            <p className="account-pending">
              Há uma tentativa de pedido salva neste navegador. O carrinho foi
              mantido; verifique a confirmação antes de tentar novamente.
            </p>
            <div className="account-actions">
              <button
                className="account-secondary"
                type="button"
                onClick={resumePendingOrder}
                disabled={orderSubmission.phase === 'submitting'}
              >
                {orderSubmission.phase === 'submitting' && orderSubmission.recovery
                  ? 'Verificando…'
                  : 'Verificar pedido pendente'}
              </button>
            </div>
          </section>
        )}
        {client.profile === null ? (
          <ConfirmProfile
            key={client.user?.id}
            user={client.user}
            onConfirmed={handleProfileSaved}
            onNotice={message => handleNotice(message)}
            onReload={client.reload}
          />
        ) : review.phase === 'ready' ? (
          <ReviewedData
            profile={review.profile}
            address={review.address}
            lines={listingLines}
            quote={quote}
            selectedServiceId={selectedServiceId}
            onSelectService={selectQuoteService}
            onCalculateQuote={requestQuote}
            onConfirmOrder={confirmOrder}
            canConfirmOrder={canConfirmOrder}
            orderSubmission={orderSubmission}
          />
        ) : (
          <>
            {profileSync.phase === 'checking' && (
              <p className="account-pending" role="status">Atualizando os dados do comprador…</p>
            )}
            {profileSync.phase === 'error' && (
              <AuthAlert tone="error">
                Não foi possível atualizar os dados do comprador; a revisão está bloqueada até a leitura ser concluída. Os dados abaixo são da última leitura confirmada; o endereço em edição foi mantido.{' '}
                <button className="account-inline" type="button" onClick={syncProfile}>
                  Tentar atualizar novamente
                </button>
              </AuthAlert>
            )}
            {profileWriteUncertain && (
              <AuthAlert tone="error" autoFocus>
                A alteração do cadastro não foi confirmada e pode ainda ser aplicada.
                {!editingProfile && (
                  <>
                    {' '}
                    <button
                      className="account-inline"
                      type="button"
                      onClick={() => setEditingProfile(true)}
                    >
                      Revisar e salvar os dados novamente
                    </button>
                  </>
                )}
              </AuthAlert>
            )}
            {editingProfile ? (
              <section className="account-section" aria-labelledby="checkout-edit-title">
                <div className="account-toolbar">
                  <h2 id="checkout-edit-title" className="checkout-icon-heading"><CheckoutIcon name="user" />Editar dados</h2>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setEditingProfile(false)}
                    disabled={profileWriteUncertain}
                  >
                    Cancelar edição
                  </button>
                </div>
                <EditProfile
                  key={`${client.user?.id}-${client.profile.id}-${client.profile.updated_at}`}
                  profile={client.profile}
                  onSaved={handleProfileSaved}
                  onReload={client.reload}
                  onWriteUncertain={handleProfileWriteUncertain}
                  notifyChanges={false}
                />
              </section>
            ) : (
              <ProfileSummary
                profile={client.profile}
                onEdit={() => {
                  invalidateReview('Revise os dados depois da edição.')
                  setEditingProfile(true)
                }}
              />
            )}

            <AddressBook
              key={`${client.user?.id}-${client.profile.id}`}
              profile={client.profile}
              title="Endereço"
              onNotice={message => handleNotice(message)}
              onReload={client.reload}
              selectable
              selectedId={selected?.address.id ?? null}
              onSelect={selectAddress}
              onAddressSaved={handleAddressSaved}
              onWriteUncertain={handleAddressWriteUncertain}
              onEditingChange={handleAddressWritingChange}
              editRequest={editRequest}
              revision={addressRevision}
              notifyChanges={false}
              showReadiness={false}
            />

            {selected && (
              <p className="checkout-selected" role="status">
                Endereço selecionado: {addressLabel(selected.address)}. A revisão será feita abaixo.
              </p>
            )}

            {recentAddress && (
              <RecentAddress address={recentAddress} onSelect={selectAddress} />
            )}

            <section className="account-section" aria-labelledby="checkout-review-title">
              <h2 id="checkout-review-title" className="checkout-icon-heading"><CheckoutIcon name="check" />Revisão</h2>
              <p className="account-pending">
                Confira os dados do comprador e o endereço escolhido antes de continuar.
              </p>
              {profileSync.phase !== 'idle' && (
                <p className="account-pending">
                  {profileSync.phase === 'checking'
                    ? 'Aguarde a atualização dos dados do comprador.'
                    : 'Atualize os dados do comprador antes de revisar.'}
                </p>
              )}
              {review.phase === 'error' && reviewMessage && (
                <AuthAlert tone="error" autoFocus>{reviewMessage}</AuthAlert>
              )}
              {review.phase !== 'error' && reviewMessage && (
                <p className="account-pending" role="status">{reviewMessage}</p>
              )}
              {review.phase === 'loading' && (
                <p className="account-pending" role="status">Revisando dados…</p>
              )}
              <div className="account-actions">
                <button
                  className="account-submit"
                  type="button"
                  onClick={requestReview}
                  disabled={
                    !selected
                    || review.phase === 'loading'
                    || profileWriteUncertain
                    || profileSync.phase !== 'idle'
                    || editingProfile
                    || editingAddress
                    || !cartReady
                  }
                >
                  {review.phase === 'loading'
                    ? 'Revisando…'
                    : review.phase === 'error'
                      ? 'Tentar revisar novamente'
                      : 'Revisar dados'}
                </button>
              </div>
            </section>
          </>
        )}
      </>
    )
  }

  let current = 'Carrinho'
  if (catalogStatus === 'success' && hasValidCart && !cart.blocked) {
    current = 'Identificação'
    if (client.view === 'ready') {
      if (client.profile === null || editingProfile) current = 'Dados'
      else if (!selected || addressStep) current = 'Endereço'
      else current = 'Revisão'
    }
  }

  return (
    <ClientPageLayout
      title="Checkout"
      intro="Confirme seus dados e endereço, escolha o frete e revise o pedido. O pagamento é feito na próxima etapa."
      view={view}
      error={client.error}
      onRetry={client.retry}
      before={<Steps current={current} onNavigate={goToStep} />}
      authState={checkoutState(location)}
      onAuthIntent={markCheckoutIntent}
    >
      {body}
    </ClientPageLayout>
  )
}
